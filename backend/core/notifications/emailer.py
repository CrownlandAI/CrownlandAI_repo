from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from typing import Iterable, Sequence

import logging

log = logging.getLogger("crownland.notifications.email")


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def send_email(
    *,
    subject: str,
    body: str,
    to_addrs: Sequence[str],
    from_addr: str | None = None,
    bcc: Sequence[str] | None = None,
    smtp_host: str | None = None,
    smtp_port: int | None = None,
    smtp_user: str | None = None,
    smtp_password: str | None = None,
    use_starttls: bool | None = None,
) -> bool:
    """
    Best-effort SMTP sender for plaintext mails.
    Returns True on success, False on misconfiguration or send failure.
    """
    host = smtp_host or os.getenv("SMTP_HOST")
    user = smtp_user or os.getenv("SMTP_USER")
    password = smtp_password or os.getenv("SMTP_PASSWORD") or os.getenv("SMTP_PASS")
    port = smtp_port or int(os.getenv("SMTP_PORT", "587") or 587)
    starttls = use_starttls if use_starttls is not None else _bool_env("SMTP_STARTTLS", True)

    recipients = [addr.strip() for addr in (to_addrs or []) if addr and addr.strip()]
    bcc_list = [addr.strip() for addr in (bcc or []) if addr and addr.strip()]

    sender = (from_addr or os.getenv("SMTP_FROM") or user or "").strip()

    if not host or not user or not password or not sender or not recipients:
        log.warning(
            "email send skipped due to missing config",
            extra={
                "host": bool(host),
                "user": bool(user),
                "password": bool(password),
                "sender": bool(sender),
                "recipients": bool(recipients),
            },
        )
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    if bcc_list:
        msg["Bcc"] = ", ".join(bcc_list)
    msg.set_content(body)

    try:
        with smtplib.SMTP(host, port, timeout=20) as server:
            if starttls:
                server.starttls()
            server.login(user, password)
            server.send_message(msg)
        log.info(
            "email sent",
            extra={
                "host": host,
                "port": port,
                "sender": sender,
                "recipients": recipients,
                "bcc": bcc_list,
            },
        )
        return True
    except Exception as exc:
        log.warning(
            "email send failed",
            extra={
                "host": host,
                "port": port,
                "sender": sender,
                "recipients": recipients,
                "bcc": bcc_list,
                "error": str(exc),
            },
        )
        return False
