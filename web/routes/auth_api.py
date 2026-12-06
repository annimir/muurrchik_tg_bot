import asyncio
import hmac
import secrets

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse

from config.config import config
from database.auth import revoke_all_sessions, revoke_other_sessions, revoke_session
from database.password_auth import (
    InvalidCredentialsError, TooManyAttemptsError, authenticate_password,
    check_login_throttle, get_password_credentials, record_login_failure,
    set_user_password, validate_password, verify_password_if_required,
)
from database.queries import get_all_admin_ids, get_user_by_tg_id
from services.account_email import send_email_verification, send_password_reset
from web.auth import (
    SESSION_COOKIE, create_admin_session, csrf_protect_json, read_admin_session,
    set_session_cookie,
)
from web.login_pages import PREAUTH_COOKIE, safe_login_target

router = APIRouter()


def _preauth_token(request, payload):
    cookie = request.cookies.get(PREAUTH_COOKIE, '')
    if not cookie or not hmac.compare_digest(cookie, str(payload.get('preauth_token', ''))):
        raise HTTPException(status_code=403, detail='Обновите страницу входа и повторите попытку')


def _no_store(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


def _session_payload(session):
    user = get_user_by_tg_id(session['tg_id'])
    credentials = get_password_credentials(session['user_id'])
    email_verified = user['recovery_email_verified_at'] is not None
    return {
        'authenticated': True,
        'user': {
            'id': str(user['id']),
            'slug': str(user['id']),
            'tag': user['tag'],
            'isAdmin': session['tg_id'] in get_all_admin_ids(),
        },
        'csrfToken': session['csrf'],
        'methods': {
            'telegram': True,
            'password': bool(credentials),
            'login': credentials['login'] if credentials else None,
            'recoveryEmail': user['recovery_email'] if email_verified else None,
            'emailVerified': email_verified,
        },
    }


@router.post('/api/auth/preauth')
async def api_preauth():
    token = secrets.token_urlsafe(32)
    response = JSONResponse({'preauthToken': token})
    response.set_cookie(
        PREAUTH_COOKIE, token, max_age=600, httponly=True,
        secure=config.web_secure_cookies, samesite='lax', path='/',
    )
    return _no_store(response)


@router.get('/api/auth/session')
async def api_session(request: Request):
    session = read_admin_session(request)
    if not session:
        return _no_store(JSONResponse({'authenticated': False}))
    response = JSONResponse(_session_payload(session))
    set_session_cookie(response, request.cookies.get(SESSION_COOKIE))
    return _no_store(response)


@router.post('/api/auth/password')
async def api_password_login(request: Request):
    payload = await request.json()
    _preauth_token(request, payload)
    admin_only = payload.get('admin_only') is True
    target = safe_login_target(payload.get('next'), admin_only)
    login = str(payload.get('login', '')).strip()
    password = str(payload.get('password', ''))
    ip_address = request.client.host if request.client else None
    try:
        user = authenticate_password(login, password, ip_address)
        if admin_only and user['tg_id'] not in get_all_admin_ids():
            raise InvalidCredentialsError('Неверный логин или пароль')
    except InvalidCredentialsError:
        raise HTTPException(status_code=401, detail='Неверный логин или пароль') from None
    except TooManyAttemptsError as exc:
        raise HTTPException(
            status_code=429, detail=f'Слишком много попыток. Повторите через {exc.retry_after} сек.',
        ) from None
    token, _ = create_admin_session(user['tg_id'], auth_method='password')
    response = JSONResponse({'redirect': target})
    set_session_cookie(response, token)
    response.delete_cookie(PREAUTH_COOKIE, path='/')
    return _no_store(response)


@router.post('/api/auth/logout')
async def api_logout(request: Request):
    session = read_admin_session(request)
    if not session:
        return JSONResponse({'authenticated': False})
    await csrf_protect_json(request)
    revoke_session(request.cookies.get(SESSION_COOKIE, ''))
    request.state.skip_session_refresh = True
    response = JSONResponse({'authenticated': False})
    response.delete_cookie(SESSION_COOKIE, path='/')
    return _no_store(response)


@router.post('/api/auth/sessions/revoke-all')
async def api_revoke_all(request: Request):
    session = read_admin_session(request)
    if not session:
        raise HTTPException(status_code=401, detail='Требуется вход')
    await csrf_protect_json(request)
    revoke_all_sessions(session['user_id'])
    response = JSONResponse({'authenticated': False})
    response.delete_cookie(SESSION_COOKIE, path='/')
    return _no_store(response)


@router.post('/api/auth/password/set')
async def api_set_password(request: Request):
    session = read_admin_session(request)
    if not session:
        raise HTTPException(status_code=401, detail='Требуется вход')
    await csrf_protect_json(request)
    payload = await request.json()
    password = str(payload.get('new_password', ''))
    if password != str(payload.get('confirm_password', '')):
        raise HTTPException(status_code=400, detail='Пароли не совпадают')
    try:
        set_user_password(
            session['user_id'], str(payload.get('login', '')), password,
            str(payload.get('current_password', '')),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    revoke_other_sessions(session['user_id'], session['id'])
    return {'session': _session_payload(session)}


@router.post('/api/auth/email')
async def api_add_email(request: Request):
    from database.email_auth import create_email_verification

    session = read_admin_session(request)
    if not session:
        raise HTTPException(status_code=401, detail='Требуется вход')
    await csrf_protect_json(request)
    payload = await request.json()
    try:
        verify_password_if_required(session['user_id'], str(payload.get('current_password', '')))
        email, token = create_email_verification(session['user_id'], str(payload.get('email', '')))
        await asyncio.to_thread(send_email_verification, email, token)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception:
        raise HTTPException(
            status_code=503, detail='Не удалось отправить письмо. Повторите попытку позже.',
        ) from None
    return {'sent': True}


@router.post('/api/auth/email/remove')
async def api_remove_email(request: Request):
    from database.email_auth import remove_recovery_email

    session = read_admin_session(request)
    if not session:
        raise HTTPException(status_code=401, detail='Требуется вход')
    await csrf_protect_json(request)
    payload = await request.json()
    try:
        verify_password_if_required(session['user_id'], str(payload.get('current_password', '')))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    remove_recovery_email(session['user_id'])
    return {'removed': True, 'session': _session_payload(session)}


@router.post('/api/auth/recovery')
async def api_recovery(request: Request, background: BackgroundTasks):
    from database.email_auth import create_password_reset

    payload = await request.json()
    _preauth_token(request, payload)
    login = str(payload.get('login', '')).strip()
    throttle_key = f'recovery:{login.casefold()}'
    ip_address = request.client.host if request.client else None
    try:
        check_login_throttle(throttle_key, ip_address)
    except TooManyAttemptsError as exc:
        raise HTTPException(
            status_code=429, detail=f'Слишком много запросов. Повторите через {exc.retry_after} сек.',
        ) from None
    reset = create_password_reset(login)
    record_login_failure(throttle_key, ip_address)
    if reset:
        background.add_task(send_password_reset, reset['email'], reset['token'])
    return {'sent': True}


@router.post('/api/auth/recovery/reset')
async def api_recovery_reset(request: Request):
    from database.email_auth import reset_password_with_email

    payload = await request.json()
    _preauth_token(request, payload)
    password = str(payload.get('new_password', ''))
    if password != str(payload.get('confirm_password', '')):
        raise HTTPException(status_code=400, detail='Пароли не совпадают')
    try:
        validate_password(password)
        recovered = reset_password_with_email(str(payload.get('token', '')), password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if not recovered:
        raise HTTPException(status_code=400, detail='Ссылка недействительна или истекла')
    return {'recovered': True}
