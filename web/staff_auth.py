import hmac
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from config.config import config
from database.staff_auth import get_staff_session, role_permissions

STAFF_SESSION_COOKIE = 'murrlestia_staff_session'
STAFF_PREAUTH_COOKIE = 'murrlestia_staff_login_csrf'
STAFF_ROUTE_SECTIONS = {
    '', 'account', 'accounts', 'affiliations', 'assistance', 'audit', 'calendar', 'characters',
    'games', 'media', 'news', 'players', 'settings', 'tags', 'tierlist-catalog', 'wishes',
}


def set_staff_session_cookie(response, token):
    response.set_cookie(
        STAFF_SESSION_COOKIE, token, max_age=config.web_session_cookie_max_age_seconds,
        httponly=True, secure=config.web_secure_cookies, samesite='lax', path='/',
    )


def require_staff_host(request: Request):
    staff_host = urlsplit(config.web_staff_base_url).hostname
    if request.url.hostname != staff_host:
        raise HTTPException(status_code=404, detail='Страница не найдена')


def read_staff_session(request: Request):
    if getattr(request.state, 'staff_auth_checked', False):
        return request.state.staff_auth_session
    request.state.staff_auth_checked = True
    request.state.staff_auth_session = None
    token = request.cookies.get(STAFF_SESSION_COOKIE)
    if token:
        request.state.staff_auth_session = get_staff_session(
            token, config.web_session_touch_interval_seconds,
        )
    return request.state.staff_auth_session


def require_staff_account(request: Request):
    require_staff_host(request)
    session = read_staff_session(request)
    if not session:
        raise HTTPException(status_code=401, detail='Требуется вход через рабочий аккаунт')
    request.state.staff_session = session
    return session


def require_staff_permission(permission):
    def dependency(request: Request):
        session = require_staff_account(request)
        if permission not in role_permissions(session['role']):
            raise HTTPException(status_code=403, detail='Недостаточно прав')
        return session
    return dependency


async def staff_csrf_protect(request: Request):
    session = read_staff_session(request)
    token = request.headers.get('x-csrf-token', '')
    if not session or not hmac.compare_digest(token, session['csrf']):
        raise HTTPException(status_code=403, detail='Недействительный CSRF-токен')


def staff_preauth_valid(request: Request, payload):
    cookie = request.cookies.get(STAFF_PREAUTH_COOKIE, '')
    token = str(payload.get('preauth_token', ''))
    return cookie and hmac.compare_digest(cookie, token)


def safe_staff_login_target(value):
    candidate = str(value or '/')
    parsed = urlsplit(candidate)
    section = parsed.path.removeprefix('/').split('/', 1)[0]
    if (
        parsed.scheme or parsed.netloc or not parsed.path.startswith('/')
        or parsed.path.startswith('//') or '\\' in candidate
        or section not in STAFF_ROUTE_SECTIONS
    ):
        return '/'
    return parsed.path + (f'?{parsed.query}' if parsed.query else '')


def staff_session_payload(session):
    return {
        'authenticated': True,
        'account': {
            'id': str(session['account_id']),
            'login': session['login'],
            'displayName': session['display_name'],
            'role': session['role'],
        },
        'permissions': role_permissions(session['role']),
        'csrfToken': session['csrf'],
    }


def staff_account_payload(account):
    return {
        'id': str(account['id']),
        'login': account['login'],
        'displayName': account['display_name'],
        'role': account['role'],
        'isActive': account['is_active'],
        'createdAt': account['created_at'].isoformat(),
        'updatedAt': account['updated_at'].isoformat(),
        'lastLoginAt': account['last_login_at'].isoformat() if account['last_login_at'] else None,
    }
