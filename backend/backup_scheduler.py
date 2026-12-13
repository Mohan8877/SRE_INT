"""Scheduled encrypted backup runner for PostgreSQL and ML model artifacts."""

import argparse
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import time


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _encrypt_file(src: Path, dst: Path, key_env: str) -> None:
    subprocess.run(
        [
            "openssl",
            "enc",
            "-aes-256-cbc",
            "-pbkdf2",
            "-salt",
            "-in",
            str(src),
            "-out",
            str(dst),
            "-pass",
            f"env:{key_env}",
        ],
        check=True,
        env=os.environ,
    )
    os.chmod(dst, 0o600)


def _git_revision() -> str:
    env_rev = os.getenv("SOURCE_REVISION", "").strip()
    if env_rev:
        return env_rev
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    except (FileNotFoundError, subprocess.CalledProcessError):
        return "unknown"


def run_backup_once(
    dest_dir: Path,
    compose_project: str | None = None,
    model_dirs: tuple[Path, ...] = (Path(".local/metrics_phase4_v2"),),
    key_env: str = "BACKUP_KEY",
    key_id: str = "separate-offline-key",
    erasure_checkpoint: Path | None = None,
) -> dict:
    """Create one encrypted DB + model backup and recovery manifest without storing the decryption key."""
    if not os.getenv(key_env):
        raise RuntimeError(f"Missing encryption key in environment variable {key_env}")

    dest_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(dest_dir, 0o700)
    backup_dt = datetime.now(timezone.utc)
    backup_time = backup_dt.isoformat()
    backup_id = f"backup-{backup_dt.strftime('%Y%m%dT%H%M%SZ')}-{backup_dt.microsecond:06d}"
    run_dir = dest_dir / backup_id
    run_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(run_dir, 0o700)

    db_enc = run_dir / "db.dump.enc"
    models_enc = run_dir / "models.tar.gz.enc"

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        db_raw = tmp / "db.dump"
        if compose_project:
            dump_out = subprocess.check_output(
                ["docker", "compose", "-p", compose_project, "exec", "-T", "db", "pg_dump", "-U", "postgres", "-Fc", "sre"]
            )
            db_raw.write_bytes(dump_out)
        else:
            subprocess.run(
                ["pg_dump", "-U", os.getenv("PGUSER", "postgres"), "-Fc", os.getenv("PGDATABASE", "sre"), "-f", str(db_raw)],
                check=True,
            )
        _encrypt_file(db_raw, db_enc, key_env)

        model_file_hashes: dict[str, str] = {}
        model_tar = tmp / "models.tar.gz"
        with tarfile.open(model_tar, "w:gz") as tf:
            for mdir in model_dirs:
                if not mdir.exists():
                    continue
                for fpath in sorted(p for p in mdir.rglob("*") if p.is_file()):
                    rel = f"{mdir.name}/{fpath.relative_to(mdir)}"
                    model_file_hashes[rel] = sha256_file(fpath)
                    tf.add(fpath, arcname=rel)
        _encrypt_file(model_tar, models_enc, key_env)

    ckpt_snapshot = None
    if erasure_checkpoint and erasure_checkpoint.exists():
        ckpt_snapshot = json.loads(erasure_checkpoint.read_text(encoding="utf-8"))

    manifest = {
        "backup_id": backup_id,
        "backup_time": backup_time,
        "source_revision": _git_revision(),
        "key_id": key_id,
        "key_recovery": "Stored separately from backup destination; required out-of-band for restore.",
        "erasure_checkpoint_at_backup": ckpt_snapshot,
        "artifact_hashes": {
            "db_dump_enc_sha256": sha256_file(db_enc),
            "models_tar_enc_sha256": sha256_file(models_enc),
            "model_files": model_file_hashes,
        },
        "files": {
            "db": db_enc.name,
            "models": models_enc.name,
        },
    }
    manifest_path = run_dir / "backup_manifest.json"
    manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    manifest_path.write_bytes(manifest_bytes)
    os.chmod(manifest_path, 0o600)

    signing_key = os.getenv("BACKUP_SIGNING_KEY", "")
    if not signing_key:
        raise RuntimeError("Missing BACKUP_SIGNING_KEY for manifest authentication")
    sig_hex = hmac.new(signing_key.encode("utf-8"), manifest_bytes, hashlib.sha256).hexdigest()
    sig_path = run_dir / "backup_manifest.sig"
    sig_path.write_text(sig_hex + "\n", encoding="utf-8")
    os.chmod(sig_path, 0o600)

    (dest_dir / "latest.json").write_text(
        json.dumps({"backup_id": backup_id, "manifest": f"{backup_id}/backup_manifest.json"}, indent=2) + "\n",
        encoding="utf-8",
    )
    return {"run_dir": str(run_dir), "manifest": manifest}


def verify_backup(run_dir: Path, signing_key_env: str = "BACKUP_SIGNING_KEY") -> dict:
    """Authenticate backup_manifest.json via HMAC-SHA256 and verify ciphertext hashes before decryption."""
    signing_key = os.getenv(signing_key_env, "")
    if not signing_key:
        raise RuntimeError(f"Missing {signing_key_env} for backup manifest verification")
    manifest_path = run_dir / "backup_manifest.json"
    sig_path = run_dir / "backup_manifest.sig"
    if not manifest_path.exists() or not sig_path.exists():
        raise RuntimeError(f"Backup manifest or signature missing in {run_dir}")
    manifest_bytes = manifest_path.read_bytes()
    expected_sig = hmac.new(signing_key.encode("utf-8"), manifest_bytes, hashlib.sha256).hexdigest()
    actual_sig = sig_path.read_text(encoding="utf-8").strip()
    if not hmac.compare_digest(expected_sig, actual_sig):
        raise RuntimeError("Refusing restore: backup_manifest.json HMAC-SHA256 signature verification failed")

    manifest = json.loads(manifest_bytes.decode("utf-8"))
    db_enc = run_dir / manifest["files"]["db"]
    models_enc = run_dir / manifest["files"]["models"]
    if not db_enc.exists() or sha256_file(db_enc) != manifest["artifact_hashes"]["db_dump_enc_sha256"]:
        raise RuntimeError("Refusing restore: db.dump.enc ciphertext hash mismatch")
    if not models_enc.exists() or sha256_file(models_enc) != manifest["artifact_hashes"]["models_tar_enc_sha256"]:
        raise RuntimeError("Refusing restore: models.tar.gz.enc ciphertext hash mismatch")
    return manifest


def run_scheduler(
    dest_dir: Path,
    interval_seconds: float = 3600.0,
    max_runs: int | None = 1,
    compose_project: str | None = None,
    model_dirs: tuple[Path, ...] = (Path(".local/metrics_phase4_v2"),),
    key_env: str = "BACKUP_KEY",
    key_id: str = "separate-offline-key",
    erasure_checkpoint: Path | None = None,
) -> list[dict]:
    results = []
    count = 0
    while max_runs is None or count < max_runs:
        res = run_backup_once(
            dest_dir=dest_dir,
            compose_project=compose_project,
            model_dirs=model_dirs,
            key_env=key_env,
            key_id=key_id,
            erasure_checkpoint=erasure_checkpoint,
        )
        results.append(res)
        print(json.dumps(res["manifest"], indent=2), flush=True)
        count += 1
        if max_runs is None or count < max_runs:
            time.sleep(interval_seconds)
    return results


def main():
    parser = argparse.ArgumentParser(description="Scheduled encrypted backup runner")
    parser.add_argument("--dest", type=Path, default=None)
    parser.add_argument("--verify", type=Path, default=None)
    parser.add_argument("--compose-project", default=None)
    parser.add_argument("--interval-seconds", type=float, default=3600.0)
    parser.add_argument("--max-runs", type=int, default=1)
    parser.add_argument("--key-env", default="BACKUP_KEY")
    parser.add_argument("--signing-key-env", default="BACKUP_SIGNING_KEY")
    parser.add_argument("--key-id", default="separate-offline-key")
    parser.add_argument("--erasure-checkpoint", type=Path, default=None)
    args = parser.parse_args()
    if args.verify is not None:
        manifest = verify_backup(args.verify, signing_key_env=args.signing_key_env)
        print(json.dumps({"verified": True, "backup_id": manifest["backup_id"]}, indent=2))
        return
    if args.dest is None:
        parser.error("--dest is required unless --verify is used")
    run_scheduler(
        dest_dir=args.dest,
        interval_seconds=args.interval_seconds,
        max_runs=args.max_runs if args.max_runs > 0 else None,
        compose_project=args.compose_project,
        key_env=args.key_env,
        key_id=args.key_id,
        erasure_checkpoint=args.erasure_checkpoint,
    )


if __name__ == "__main__":
    main()
