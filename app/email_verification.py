"""Email verification token and SMTP delivery helpers."""
from email.message import EmailMessage
import smtplib
import ssl
import secrets

from app.config import Settings


def create_verification_token() -> str:
    return secrets.token_urlsafe(32)


def send_verification_email(settings: Settings, address: str, token: str) -> None:
    if not settings.smtp_host or not settings.smtp_from:
        raise RuntimeError("Email verification is enabled but SMTP is not configured.")
    message = EmailMessage()
    message["Subject"] = "Verify your DocuIntel workspace email"
    message["From"] = settings.smtp_from
    message["To"] = address
    # Keep the single-use token in the fragment so it is not sent in server access logs.
    link = f"{settings.public_base_url}/#verify={token}"
    message.set_content(f"Verify your email address to activate your DocuIntel account:\n\n{link}\n\nThis link expires in 24 hours.")
    context = ssl.create_default_context()
    if settings.smtp_use_ssl:
        client_context = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15, context=context)
    else:
        client_context = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15)
    with client_context as client:
        if not settings.smtp_use_ssl:
            client.ehlo()
            if settings.smtp_starttls:
                client.starttls(context=context)
                client.ehlo()
        if settings.smtp_user:
            client.login(settings.smtp_user, settings.smtp_password or "")
        client.send_message(message)
