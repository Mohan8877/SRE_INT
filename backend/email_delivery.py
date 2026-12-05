"""Authenticated SMTP delivery for password-reset emails."""

from email.message import EmailMessage
import logging
import os
import smtplib

log = logging.getLogger("sre.email")


def smtp_configured() -> bool:
    return bool(os.getenv("SMTP_HOST", "").strip())


def build_reset_url(raw_token: str) -> str:
    base = (os.getenv("PUBLIC_APP_URL", "").strip() or os.environ["UI_ORIGIN"]).rstrip("/")
    return f"{base}/?reset_token={raw_token}"


def send_password_reset_email(recipient: str, reset_url: str) -> bool:
    """Send password-reset link via configured authenticated SMTP. Returns True if sent, False on outage."""
    host = os.getenv("SMTP_HOST", "").strip()
    if not host:
        return False

    port = int(os.getenv("SMTP_PORT", "587"))
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    sender = os.getenv("SMTP_FROM", "").strip() or user or "no-reply@sre.local"
    tls_mode = os.getenv("SMTP_TLS", "starttls").strip().lower()
    timeout = float(os.getenv("SMTP_TIMEOUT", "10"))

    msg = EmailMessage()
    msg["Subject"] = "Reset your SRE Intelligence password"
    msg["From"] = sender
    msg["To"] = recipient
    msg.set_content(
        "A password reset was requested for your SRE Intelligence account.\n\n"
        f"Reset link (valid for 15 minutes, single use):\n{reset_url}\n\n"
        "If you did not request this, you can ignore this email.\n"
    )

    try:
        if tls_mode == "ssl":
            with smtplib.SMTP_SSL(host, port, timeout=timeout) as srv:
                if user:
                    srv.login(user, password)
                srv.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=timeout) as srv:
                srv.ehlo()
                if tls_mode == "starttls":
                    srv.starttls()
                    srv.ehlo()
                if user:
                    srv.login(user, password)
                srv.send_message(msg)
        log.info("Password reset email delivered via SMTP")
        return True
    except (OSError, smtplib.SMTPException) as exc:
        log.warning("Password reset email delivery failed: %s", type(exc).__name__)
        return False
