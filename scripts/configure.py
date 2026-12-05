"""Generate credentials once for this local Compose project."""

from pathlib import Path
import os
import secrets
import subprocess

os.umask(0o077)
state = Path(".local")
state.mkdir(exist_ok=True)
(state / "collector-live").mkdir(exist_ok=True)
(state / "collector-verify").mkdir(exist_ok=True)
if not Path(".env").exists():
    names = (
        "PG_ADMIN",
        "PG_READER",
        "PG_WRITER",
        "REDIS_PASS",
        "SIGNING_KEY",
        "A_PASSWORD",
        "B_PASSWORD",
        "A_KEY",
        "B_KEY",
    )
    with open(".env", "x") as f:
        print(f"LOCAL_UID={os.getuid()}\nLOCAL_GID={os.getgid()}", file=f)
        for name in names:
            print(f"{name}={secrets.token_hex(32)}", file=f)
if not (state / "cert.pem").exists():
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "365",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost,DNS:api,IP:127.0.0.1",
            "-keyout",
            str(state / "key.pem"),
            "-out",
            str(state / "cert.pem"),
        ],
        check=True,
    )
    (state / "cert.pem").chmod(0o644)
