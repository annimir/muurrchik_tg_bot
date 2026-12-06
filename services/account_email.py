import smtplib
from email.message import EmailMessage
from email.utils import formataddr

from config.config import config


def _send_email(to_address, subject, text):
    if not config.email_smtp_host:
        raise RuntimeError('SMTP не настроен')
    message = EmailMessage()
    message['From'] = formataddr((config.email_from_name, config.email_from_address))
    message['To'] = to_address
    message['Subject'] = subject
    message.set_content(text)
    smtp_class = smtplib.SMTP_SSL if config.email_smtp_security == 'ssl' else smtplib.SMTP
    with smtp_class(config.email_smtp_host, config.email_smtp_port, timeout=15) as smtp:
        if config.email_smtp_security == 'starttls':
            smtp.starttls()
        if config.email_smtp_username:
            smtp.login(config.email_smtp_username, config.email_smtp_password or '')
        smtp.send_message(message)


def send_email_verification(to_address, token):
    url = f'{config.web_public_base_url}/account/security/email/confirm?token={token}'
    _send_email(
        to_address,
        'Подтверждение почты для Paimon',
        'Подтвердите email для восстановления доступа к аккаунту Paimon.\n\n'
        f'{url}\n\nСсылка действует 1 час. Если вы не запрашивали подтверждение, проигнорируйте письмо.',
    )


def send_password_reset(to_address, token):
    url = f'{config.web_public_base_url}/login/recovery/reset?token={token}'
    _send_email(
        to_address,
        'Восстановление пароля Paimon',
        'Для смены пароля Paimon перейдите по одноразовой ссылке:\n\n'
        f'{url}\n\nСсылка действует 30 минут. После смены пароля все активные сессии завершатся.\n'
        'Если вы не запрашивали восстановление, проигнорируйте письмо.',
    )
