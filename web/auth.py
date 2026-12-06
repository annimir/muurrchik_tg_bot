import hashlib
import hmac
import time
from urllib.parse import urlencode

from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse

from config.config import config

SESSION_COOKIE = 'paimon_admin_session'
SESSION_COOKIE_MAX_AGE = 400 * 24 * 60 * 60


def _cookie_max_age():
    return getattr(config, 'web_session_cookie_max_age_seconds', SESSION_COOKIE_MAX_AGE)


def set_session_cookie(response, token):
    response.set_cookie(
        SESSION_COOKIE, token, max_age=_cookie_max_age(),
        httponly=True, secure=config.web_secure_cookies, samesite='lax', path='/',
    )


def create_admin_session(tg_id, auth_method='telegram'):
    from database.auth import create_session
    from database.queries import ensure_user, get_user_by_tg_id

    user = get_user_by_tg_id(tg_id) or ensure_user(tg_id, str(tg_id))
    return create_session(user['id'], auth_method)


def read_admin_session(request: Request):
    if getattr(request.state, 'auth_session_checked', False):
        return request.state.auth_session
    request.state.auth_session_checked = True
    request.state.auth_session = None
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        from database.auth import get_session

        request.state.auth_session = get_session(
            token, getattr(config, 'web_session_touch_interval_seconds', 300),
        )
    return request.state.auth_session


def require_admin(request: Request):
    from database.queries import get_all_admin_ids

    session = read_admin_session(request)
    if not session or session['tg_id'] not in get_all_admin_ids():
        raise HTTPException(status_code=303, headers={'Location': '/admin/login'})
    request.state.admin_session = session
    return session


def require_user(request: Request):
    session = read_admin_session(request)
    if not session:
        raise HTTPException(status_code=303, headers={'Location': '/wishes/login'})
    request.state.user_session = session
    return session


async def csrf_protect(request: Request):
    session = read_admin_session(request)
    form = await request.form()
    token = form.get('csrf_token', '')
    if not session or not hmac.compare_digest(str(token), session['csrf']):
        raise HTTPException(status_code=403, detail='Недействительный CSRF-токен')


async def csrf_protect_json(request: Request):
    session = read_admin_session(request)
    token = request.headers.get('x-csrf-token', '')
    if not session or not hmac.compare_digest(token, session['csrf']):
        raise HTTPException(status_code=403, detail='Недействительный CSRF-токен')


def verify_telegram_login(data, bot_token, now=None):
    fields = {
        key: value for key, value in data.items()
        if key not in {'hash', 'next', 'admin'}
    }
    received_hash = data.get('hash', '')
    try:
        auth_date = int(fields.get('auth_date', ''))
        int(fields['id'])
    except (KeyError, TypeError, ValueError):
        return False
    current_time = int(time.time()) if now is None else now
    if not 0 <= current_time - auth_date <= 600:
        return False
    check_string = '\n'.join(f'{key}={fields[key]}' for key in sorted(fields))
    secret_key = hashlib.sha256(bot_token.encode()).digest()
    expected_hash = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected_hash, received_hash)


def create_telegram_login_response(data, bot_token, target, admin_only=False):
    from database.queries import ensure_user, get_all_admin_ids, get_user_by_tg_id

    if not verify_telegram_login(data, bot_token):
        raise HTTPException(status_code=403, detail='Не удалось подтвердить вход через Telegram')
    tg_id = int(data['id'])
    if admin_only and tg_id not in get_all_admin_ids():
        raise HTTPException(status_code=403, detail='Эта учётная запись не является администратором')
    if not admin_only and not get_user_by_tg_id(tg_id):
        full_name = ' '.join(filter(None, (
            data.get('first_name', '').strip(),
            data.get('last_name', '').strip(),
        )))
        tag = data.get('username') or full_name or str(tg_id)
        ensure_user(tg_id, tag)
    token, _ = create_admin_session(tg_id)
    from database.password_auth import get_password_credentials

    user = get_user_by_tg_id(tg_id)
    if not get_password_credentials(user['id']):
        target = '/account/security?' + urlencode({'setup': '1', 'next': target})
    response = RedirectResponse(target, status_code=303)
    set_session_cookie(response, token)
    return response


def create_logout_response(request: Request, target):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        from database.auth import revoke_session

        revoke_session(token)
    request.state.auth_session_checked = True
    request.state.auth_session = None
    request.state.skip_session_refresh = True
    response = RedirectResponse(target, status_code=303)
    response.delete_cookie(SESSION_COOKIE, path='/')
    return response
