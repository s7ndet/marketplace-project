"""Отправка писем по SMTP. Без SMTP_HOST письмо только пишется в лог."""
import logging
import os
import smtplib
import threading
from email.message import EmailMessage

def send(to: str | None, subject: str, body: str) -> None:
    if not to:
        return
    threading.Thread(target=_send, args=(to, subject, body), daemon=True).start()

def _send(to: str, subject: str, body: str) -> None:
    host = os.environ.get("SMTP_HOST", "")
    if not host:
        logging.info("email not sent (SMTP is not configured): to=%s subject=%s", to, subject)
        return
    port = int(os.environ.get("SMTP_PORT", "465"))
    user = os.environ.get("SMTP_USER", "")
    sender = os.environ.get("MAIL_FROM") or user
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, to, subject
    msg.set_content(body)
    try:
        if port == 465:
            smtp = smtplib.SMTP_SSL(host, port, timeout=15)
        else:
            smtp = smtplib.SMTP(host, port, timeout=15)
            if port == 587:
                smtp.starttls()
        with smtp:
            if user:
                smtp.login(user, os.environ.get("SMTP_PASSWORD", ""))
            smtp.send_message(msg)
        logging.info("email sent: to=%s subject=%s", to, subject)
    except Exception as e:  # noqa: BLE001 — письмо не должно ронять запрос
        logging.error("email failed: to=%s err=%s", to, e)
