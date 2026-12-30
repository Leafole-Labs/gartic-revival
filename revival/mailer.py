import smtplib
from email.message import EmailMessage

from .util import now


def send_link(settings, address, purpose, raw, expires):
    reset = purpose == "reset"
    minutes = max(1, (expires - now()) // 60000)
    link = f"{settings.origin}/#{purpose}={raw}"
    subject = "Redefinição de senha" if reset else "Confirmação de conta"
    if reset:
        body = (
            "Olá,\n\n"
            "Recebemos um pedido para redefinir a senha da sua conta no Gartic Revival.\n\n"
            f"Acesse o link abaixo para criar uma nova senha (válido por {minutes} minutos):\n\n"
            f"{link}\n\n"
            "Se você não solicitou esta alteração, ignore este e-mail.\n"
        )
    else:
        body = (
            "Olá,\n\n"
            "Use o link abaixo para confirmar sua conta no Gartic Revival "
            f"(válido por {minutes} minutos):\n\n"
            f"{link}\n\n"
            "Se você não solicitou este cadastro, ignore este e-mail.\n"
        )
    message = EmailMessage()
    message["Subject"] = f"Gartic Revival - {subject}"
    message["From"] = settings.smtp_login
    message["To"] = address
    message.set_content(body)
    if settings.smtp_port == 465:
        server = smtplib.SMTP_SSL(settings.smtp_server, settings.smtp_port, timeout=10)
    else:
        server = smtplib.SMTP(settings.smtp_server, settings.smtp_port, timeout=10)
    try:
        server.ehlo()
        if settings.smtp_port != 465 and server.has_extn("starttls"):
            server.starttls()
            server.ehlo()
        server.login(settings.smtp_login, settings.smtp_password)
        server.send_message(message)
    finally:
        try:
            server.quit()
        except Exception:
            try:
                server.close()
            except Exception:
                pass
