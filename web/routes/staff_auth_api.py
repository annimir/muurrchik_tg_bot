import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from config.config import config
from database.password_auth import InvalidCredentialsError, TooManyAttemptsError
from database.staff_auth import (
    authenticate_staff, change_own_staff_password, create_staff_session,
    revoke_other_staff_sessions, revoke_staff_session,
)
from web.staff_auth import (
    STAFF_PREAUTH_COOKIE, STAFF_SESSION_COOKIE, read_staff_session, require_staff_account,
    require_staff_host, safe_staff_login_target, set_staff_session_cookie,
    staff_csrf_protect, staff_preauth_valid, staff_session_payload,
)

router = APIRouter(prefix='/api/staff/auth', dependencies=[Depends(require_staff_host)])


def _no_store(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


@router.post('/preauth')
async def staff_preauth():
    token = secrets.token_urlsafe(32)
    response = JSONResponse({'preauthToken': token})
    response.set_cookie(
        STAFF_PREAUTH_COOKIE, token, max_age=600, httponly=True,
        secure=config.web_secure_cookies, samesite='lax', path='/',
    )
    return _no_store(response)


@router.get('/session')
async def staff_session(request: Request):
    session = read_staff_session(request)
    if not session:
        return _no_store(JSONResponse({'authenticated': False}))
    response = JSONResponse(staff_session_payload(session))
    set_staff_session_cookie(response, request.cookies.get(STAFF_SESSION_COOKIE))
    return _no_store(response)


@router.post('/login')
async def staff_login(request: Request):
    payload = await request.json()
    if not staff_preauth_valid(request, payload):
        raise HTTPException(status_code=403, detail='Обновите страницу входа и повторите попытку')
    login = str(payload.get('login', '')).strip()
    password = str(payload.get('password', ''))
    ip_address = request.client.host if request.client else None
    try:
        account = authenticate_staff(login, password, ip_address)
    except InvalidCredentialsError:
        raise HTTPException(status_code=401, detail='Неверный логин или пароль') from None
    except TooManyAttemptsError as exc:
        raise HTTPException(
            status_code=429, detail=f'Слишком много попыток. Повторите через {exc.retry_after} сек.',
        ) from None
    token, _ = create_staff_session(account['id'])
    response = JSONResponse({'redirect': safe_staff_login_target(payload.get('next'))})
    set_staff_session_cookie(response, token)
    response.delete_cookie(STAFF_PREAUTH_COOKIE, path='/')
    return _no_store(response)


@router.post('/logout')
async def staff_logout(request: Request):
    session = read_staff_session(request)
    if not session:
        return _no_store(JSONResponse({'authenticated': False}))
    await staff_csrf_protect(request)
    revoke_staff_session(request.cookies.get(STAFF_SESSION_COOKIE, ''))
    response = JSONResponse({'authenticated': False})
    response.delete_cookie(STAFF_SESSION_COOKIE, path='/')
    return _no_store(response)


@router.post('/password')
async def staff_change_password(request: Request, session=Depends(require_staff_account)):
    await staff_csrf_protect(request)
    payload = await request.json()
    password = str(payload.get('new_password', ''))
    if password != str(payload.get('confirm_password', '')):
        raise HTTPException(status_code=400, detail='Пароли не совпадают')
    try:
        change_own_staff_password(
            session['account_id'], str(payload.get('current_password', '')), password,
        )
    except InvalidCredentialsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    revoke_other_staff_sessions(session['account_id'], session['id'])
    return _no_store(JSONResponse({'session': staff_session_payload(session)}))
