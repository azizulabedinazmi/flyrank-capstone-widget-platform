"""Side effects of a new lead: email the widget owner and/or call their webhook.

Only the worker calls this. Anything here may raise; the worker turns that into a retry, and after the last attempt
into a dead job and an alert. The submission is already stored by then.
"""

import ipaddress
import logging
import smtplib
import socket
from email.message import EmailMessage
from urllib.parse import urlsplit

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Submission, Widget
from app.repositories import flags as flag_repo

log = logging.getLogger("app.notifier")


class InjectedFailure(RuntimeError):
    pass


def _assert_public_host(url: str) -> None:
    """Basic SSRF guard: a tenant must not point our worker at internal services."""
    if get_settings().allow_private_webhooks:
        return  # local demos legitimately post to localhost receivers
    host = urlsplit(url).hostname or ""
    for info in socket.getaddrinfo(host, None):
        addr = ipaddress.ip_address(info[4][0])
        if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved:
            raise RuntimeError(f"webhook host {host} resolves to a non-public address")


def send_email(to: str, subject: str, body: str) -> None:
    s = get_settings()
    if not s.smtp_host:
        log.info("EMAIL (console) to=%s subject=%r\n%s", to, subject, body)
        return
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, subject
    msg.set_content(body)
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=5) as smtp:
        smtp.send_message(msg)


def post_webhook(url: str, payload: dict) -> None:
    _assert_public_host(url)
    r = httpx.post(url, json=payload, timeout=5)
    r.raise_for_status()


def notify_new_submission(db: Session, sub: Submission, widget: Widget) -> None:
    if flag_repo.get(db, "notifier") == "fail":
        raise InjectedFailure("notifier switched to 'fail' via /v1/dev/faults")

    lines = [f"{k}: {v}" for k, v in sub.data.items()]
    where = ", ".join(p for p in (sub.city, sub.country) if p) or "unknown location"
    body = f"New submission on '{widget.title}' from {where}\n\n" + "\n".join(lines)

    if widget.notify_email:
        send_email(widget.notify_email, f"New lead: {widget.title}", body)
    if widget.webhook_url:
        post_webhook(widget.webhook_url, {
            "event": "submission.created", "submission_id": sub.id, "widget_id": widget.id,
            "data": sub.data, "country": sub.country, "city": sub.city,
            "created_at": sub.created_at.isoformat(),
        })
    if not widget.notify_email and not widget.webhook_url:
        log.info("submission %s: widget has no email or webhook configured, nothing to send", sub.id)
