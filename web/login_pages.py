import hmac
import secrets
from urllib.parse import urlencode, urlsplit

from fastapi import HTTPException, Request

from config.config import config
from web.rendering import templates

PREAUTH_COOKIE = 'paimon_login_csrf'
LOGIN_TARGET_PREFIXES = (
    '/account', '/wishes', '/tierlists', '/users', '/characters', '/character-cards',
    '/media', '/calendar', '/news', '/lore', '/insights', '/commands', '/help',
)


def safe_login_target(value, admin_only=False):
    if admin_only:
        return '/admin'
    if not isinstance(value, str) or '\\' in value or any(ord(char) < 32 for char in value):
        return '/account'
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or not parsed.path.startswith('/'):
        return '/account'
    if parsed.path == '/' or any(
        parsed.path == prefix or parsed.path.startswith(prefix + '/')
        for prefix in LOGIN_TARGET_PREFIXES
    ):
        return value
    return '/account'


def render_login_page(
    request: Request, target='/account', active_page='account', admin_only=False,
    error=None, success=None, status_code=200,
):
    target = safe_login_target(target, admin_only)
    preauth_token = secrets.token_urlsafe(32)
    query = urlencode({'next': target, 'admin': '1' if admin_only else ''})
    auth_url = f'{config.web_public_base_url}/login/telegram?{query}'
    telegram_url = (
        f'https://oauth.telegram.org/embed/{config.web_telegram_bot_username}?'
        + urlencode({
            'origin': config.web_public_base_url.rstrip('/'),
            'size': 'large', 'userpic': 'true', 'request_access': 'write',
            'return_to': auth_url,
        })
    )
    response = templates.TemplateResponse(
        request=request,
        name='login.html',
        status_code=status_code,
        context={
            'bot_username': config.web_telegram_bot_username,
            'auth_url': auth_url,
            'telegram_url': telegram_url,
            'next_page': target,
            'admin_only': admin_only,
            'preauth_token': preauth_token,
            'error': error,
            'success': success,
            'active_page': active_page,
        },
    )
    response.set_cookie(
        PREAUTH_COOKIE, preauth_token, max_age=600, httponly=True,
        secure=config.web_secure_cookies, samesite='lax', path='/',
    )
    return response


def verify_preauth(request: Request, form):
    cookie = request.cookies.get(PREAUTH_COOKIE, '')
    token = str(form.get('preauth_token', ''))
    if not cookie or not hmac.compare_digest(cookie, token):
        raise HTTPException(status_code=403, detail='Обновите страницу входа и повторите попытку')
