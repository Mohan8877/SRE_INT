"""Phase 8 authenticated SMTP password-reset verification on an isolated Compose stack."""

import base64
from email import message_from_string
import json
import os
import re
import shutil
import ssl
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import httpx

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
UI_PORT = "19446"
API_BASE = f"https://localhost:{UI_PORT}"

client = httpx.Client(
    base_url=API_BASE,
    verify=ssl.create_default_context(cafile=".local/cert.pem"),
    timeout=15,
)

SMTP_CAPTURE_SCRIPT = r"""
import base64, json, os, socketserver
from pathlib import Path

EXP_USER = os.environ["EXP_USER"]
EXP_PASS = os.environ["EXP_PASS"]
OUT_FILE = Path("/capture/emails.jsonl")

class Handler(socketserver.StreamRequestHandler):
    def send(self, line):
        self.wfile.write((line + "\r\n").encode("utf-8"))
        self.wfile.flush()

    def handle(self):
        self.send("220 smtp-capture ESMTP")
        authed = False
        mail_from = ""
        rcpt_to = []
        while True:
            raw = self.rfile.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            upper = line.upper()
            if upper.startswith("EHLO") or upper.startswith("HELO"):
                self.send("250-smtp-capture")
                self.send("250 AUTH PLAIN LOGIN")
            elif upper.startswith("AUTH PLAIN "):
                tok = line.split(" ", 2)[2].strip()
                parts = base64.b64decode(tok).decode("utf-8").split("\x00")
                if len(parts) >= 3 and parts[1] == EXP_USER and parts[2] == EXP_PASS:
                    authed = True
                    self.send("235 Authentication successful")
                else:
                    self.send("535 Authentication failed")
            elif upper == "AUTH LOGIN":
                self.send("334 VXNlcm5hbWU6")
                u = base64.b64decode(self.rfile.readline().strip()).decode("utf-8")
                self.send("334 UGFzc3dvcmQ6")
                p = base64.b64decode(self.rfile.readline().strip()).decode("utf-8")
                if u == EXP_USER and p == EXP_PASS:
                    authed = True
                    self.send("235 Authentication successful")
                else:
                    self.send("535 Authentication failed")
            elif upper.startswith("MAIL FROM:"):
                if not authed:
                    self.send("530 Authentication required")
                    continue
                mail_from = line.split(":", 1)[1].strip().strip("<>")
                self.send("250 OK")
            elif upper.startswith("RCPT TO:"):
                rcpt_to.append(line.split(":", 1)[1].strip().strip("<>"))
                self.send("250 OK")
            elif upper == "DATA":
                self.send("354 End data with <CR><LF>.<CR><LF>")
                data_lines = []
                while True:
                    dl = self.rfile.readline().decode("utf-8", errors="replace").rstrip("\r\n")
                    if dl == ".":
                        break
                    data_lines.append(dl)
                with OUT_FILE.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"from": mail_from, "to": rcpt_to, "raw": "\n".join(data_lines)}) + "\n")
                self.send("250 Queued")
            elif upper == "QUIT":
                self.send("221 Bye")
                break
            else:
                self.send("250 OK")

class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True

with Server(("0.0.0.0", 1025), Handler) as srv:
    srv.serve_forever()
"""


def run_compose(env: dict, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", "compose", *args], env=env, capture_output=True, check=check)


def wait_api():
    for _ in range(30):
        try:
            client.get("/api/v1/auth/me")
            return
        except httpx.ConnectError:
            time.sleep(0.5)
    raise AssertionError("API did not become ready")


def main():
    tag = uuid4().hex[:8]
    proj = f"sre-smtp-{tag}"
    smtp_name = f"smtp-capture-{tag}"
    smtp_user = f"smtp-user-{tag}"
    smtp_pass = f"SmtpSecret!{tag}"
    public_url = f"https://app.sre-staging.local:{UI_PORT}"

    capture_dir = Path(f".local/smtp-cap-{tag}").resolve()
    erasure_dir = Path(f".local/smtp-erasure-{tag}").resolve()
    col_dir = Path(f".local/smtp-col-{tag}").resolve()
    for d in (capture_dir, erasure_dir, col_dir):
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o777 if d == capture_dir else 0o700)

    env = os.environ.copy()
    env.update(
        {
            "COMPOSE_PROJECT_NAME": proj,
            "UI_PORT": UI_PORT,
            "CHECKOUT_HOST_PORT": "16053",
            "CART_HOST_PORT": "18073",
            "OWNED_APP_PORT": "18099",
            "ERASURE_DIR": str(erasure_dir),
            "COLLECTOR_STATE": str(col_dir),
            "RESET_OUTBOX_ENABLED": "0",
            "PUBLIC_APP_URL": public_url,
            "SMTP_HOST": smtp_name,
            "SMTP_PORT": "1025",
            "SMTP_USER": smtp_user,
            "SMTP_PASSWORD": smtp_pass,
            "SMTP_FROM": "no-reply@sre-staging.local",
            "SMTP_TLS": "none",
        }
    )

    try:
        run_compose(env, "up", "-d", "--wait", "--wait-timeout", "120", "db", "redis", "seed", "api")
        wait_api()

        # Start local authenticated SMTP capture container on the Compose network
        subprocess.run(
            [
                "docker", "run", "-d", "--name", smtp_name,
                "--network", f"{proj}_default",
                "-e", f"EXP_USER={smtp_user}",
                "-e", f"EXP_PASS={smtp_pass}",
                "-v", f"{capture_dir}:/capture",
                "sre-checkout-app:phase1",
                "python", "-c", SMTP_CAPTURE_SCRIPT,
            ],
            check=True,
        )
        time.sleep(1.0)

        # Create user & confirm initial session works
        email = f"reset-{tag}@sre.local"
        reg = client.post(
            "/api/v1/auth/register-org",
            json={"organization_name": f"SmtpOrg-{tag}", "email": email, "password": "OldStagePass!8"},
        ).json()
        pre_headers = {"Authorization": "Bearer " + reg["access_token"]}
        assert client.get("/api/v1/auth/me", headers=pre_headers).status_code == 200

        # 1. Known vs unknown email parity + RESET_OUTBOX_ENABLED=0 check
        r_known = client.post("/api/v1/auth/password-reset/request", json={"email": email})
        r_unknown = client.post("/api/v1/auth/password-reset/request", json={"email": f"nobody-{tag}@sre.local"})
        assert r_known.status_code == 200 and r_unknown.status_code == 200
        assert r_known.json() == r_unknown.json()

        outbox_len = int(
            run_compose(env, "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", "LLEN", "sre:test:reset_outbox")
            .stdout.decode()
            .strip()
        )
        assert outbox_len == 0, f"Expected empty reset_outbox with RESET_OUTBOX_ENABLED=0, got {outbox_len}"

        # 2. Capture email, extract reset link from PUBLIC_APP_URL, confirm reset & single-use
        cap_file = capture_dir / "emails.jsonl"
        for _ in range(20):
            if cap_file.exists() and len(cap_file.read_text().splitlines()) >= 1:
                break
            time.sleep(0.25)
        captured = [json.loads(line) for line in cap_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert len(captured) == 1
        assert captured[0]["from"] == "no-reply@sre-staging.local"
        assert email in captured[0]["to"]
        decoded_body = message_from_string(captured[0]["raw"]).get_payload(decode=True).decode("utf-8")
        m = re.search(rf"{re.escape(public_url)}/\?reset_token=([A-Za-z0-9_-]+)", decoded_body)
        assert m, f"Reset link with PUBLIC_APP_URL not found in email: {decoded_body}"
        tok1 = m.group(1)

        assert client.post("/api/v1/auth/password-reset/confirm", json={"token": tok1, "new_password": "NewStagePass!9"}).status_code == 200
        assert client.post("/api/v1/auth/login", json={"email": email, "password": "OldStagePass!8"}).status_code == 401
        assert client.get("/api/v1/auth/me", headers=pre_headers).status_code == 401
        assert client.post("/api/v1/auth/login", json={"email": email, "password": "NewStagePass!9"}).status_code == 200
        assert client.post("/api/v1/auth/password-reset/confirm", json={"token": tok1, "new_password": "ReuseFail!10"}).status_code == 400

        # 3. Exercise SMTP outage & retry
        subprocess.run(["docker", "stop", smtp_name], check=True)
        r_outage = client.post("/api/v1/auth/password-reset/request", json={"email": email})
        assert r_outage.status_code == 200 and r_outage.json() == r_known.json()

        api_logs_outage = run_compose(env, "logs", "api").stdout.decode(errors="replace")
        assert "Password reset email delivery failed:" in api_logs_outage
        assert smtp_pass not in api_logs_outage
        assert smtp_user not in api_logs_outage
        assert tok1 not in api_logs_outage
        assert public_url not in api_logs_outage

        # Recover SMTP and retry reset request
        subprocess.run(["docker", "start", smtp_name], check=True)
        time.sleep(1.0)
        assert client.post("/api/v1/auth/password-reset/request", json={"email": email}).status_code == 200
        for _ in range(20):
            if len(cap_file.read_text(encoding="utf-8").splitlines()) >= 2:
                break
            time.sleep(0.25)
        captured2 = [json.loads(line) for line in cap_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert len(captured2) == 2
        decoded_body2 = message_from_string(captured2[1]["raw"]).get_payload(decode=True).decode("utf-8")
        m2 = re.search(rf"{re.escape(public_url)}/\?reset_token=([A-Za-z0-9_-]+)", decoded_body2)
        assert m2
        tok2 = m2.group(1)
        assert client.post("/api/v1/auth/password-reset/confirm", json={"token": tok2, "new_password": "RetryStagePass!10"}).status_code == 200
        assert client.post("/api/v1/auth/login", json={"email": email, "password": "RetryStagePass!10"}).status_code == 200

        api_logs_final = run_compose(env, "logs", "api").stdout.decode(errors="replace")
        assert tok2 not in api_logs_final and smtp_pass not in api_logs_final

        print(json.dumps({
            "known_unknown_parity": True,
            "reset_outbox_empty": True,
            "smtp_delivery_count": len(captured2),
            "public_app_url": public_url,
            "token_reuse_blocked": True,
            "session_invalidated": True,
            "outage_same_public_response": True,
            "outage_logged_sanitized": True,
            "no_secrets_or_tokens_in_logs": True,
            "retry_after_recovery_succeeded": True,
        }, indent=2))
        print("Phase 8 SMTP password-reset verification PASSED")
    finally:
        subprocess.run(["docker", "rm", "-f", smtp_name], capture_output=True, check=False)
        run_compose(env, "down", "--volumes", check=False)
        for d in (capture_dir, erasure_dir, col_dir):
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    main()
