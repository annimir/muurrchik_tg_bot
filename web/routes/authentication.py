import secrets

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from config.config import config
from database.password_auth import (
    InvalidCredentialsError, TooManyAttemptsError, authenticate_password,
    check_login_throttle, record_login_failure, validate_password,
)
from database.queries import get_all_admin_ids
from web.auth import create_admin_session, create_telegram_login_response, set_session_cookie
from web.login_pages import (
    PREAUTH_COOKIE, render_login_page, safe_login_target, verify_preauth,
)
from web.rendering import templates

router = APIRouter()


def _active_page(target):
    return 'wishes' if target == '/wishes' else 'tierlists' if target.startswith('/tierlists') else 'account'


def _render_recovery(request, error=None, success=None, status_code=200):
    preauth_token = secrets.token_urlsafe(32)
    response = templates.TemplateResponse(
        request=request, name='account_recovery_request.html', status_code=status_code,
        context={
            'preauth_token': preauth_token, 'error': error, 'success': success,
            'active_page': 'account',
        },
    )
    response.set_cookie(
        PREAUTH_COOKIE, preauth_token, max_age=600, httponly=True,
        secure=config.web_secure_cookies, samesite='lax', path='/',
    )
    return response


def _render_confirmation(request, token, error=None, status_code=200):
    preauth_token = secrets.token_urlsafe(32)
    response = templates.TemplateResponse(
        request=request, name='telegram_recovery_confirm.html', status_code=status_code,
        context={
            'preauth_token': preauth_token, 'token': token, 'error': error,
            'bot_url': f'https://t.me/{config.web_telegram_bot_username}?start=restore_{token}',
            'active_page': 'account',
        },
    )
    response.set_cookie(
        PREAUTH_COOKIE, preauth_token, max_age=600, httponly=True,
        secure=config.web_secure_cookies, samesite='lax', path='/',
    )
    return response


def _render_reset(request, token, error=None, valid=True, status_code=200):
    preauth_token = secrets.token_urlsafe(32)
    response = templates.TemplateResponse(
        request=request, name='account_recovery_reset.html', status_code=status_code,
        context={
            'preauth_token': preauth_token, 'token': token, 'error': error,
            'valid': valid, 'active_page': 'account',
        },
    )
    response.set_cookie(
        PREAUTH_COOKIE, preauth_token, max_age=600, httponly=True,
        secure=config.web_secure_cookies, samesite='lax', path='/',
    )
    return response


@router.get('/login', name='unified_login')
async def unified_login(request: Request, next: str = '/account', admin: str = ''):
    admin_only = admin == '1'
    target = safe_login_target(next, admin_only)
    from web.auth import read_admin_session

    if read_admin_session(request):
        return RedirectResponse(target, status_code=303)
    return render_login_page(request, target, _active_page(target), admin_only)


@router.get('/login/telegram', name='unified_login_telegram')
async def unified_login_telegram(request: Request, next: str = '/account', admin: str = ''):
    admin_only = admin == '1'
    target = safe_login_target(next, admin_only)
    response = create_telegram_login_response(
        request.query_params, config.bot_token, target, admin_only=admin_only,
    )
    response.delete_cookie(PREAUTH_COOKIE, path='/')
    return response


@router.post('/login/password', name='password_login')
async def password_login(request: Request):
    form = await request.form()
    verify_preauth(request, form)
    admin_only = form.get('admin_only') == '1'
    target = safe_login_target(form.get('next'), admin_only)
    login = str(form.get('login', '')).strip()
    password = str(form.get('password', ''))
    ip_address = request.client.host if request.client else None
    try:
        user = authenticate_password(login, password, ip_address)
        if admin_only and user['tg_id'] not in get_all_admin_ids():
            raise InvalidCredentialsError('Неверный логин или пароль')
    except InvalidCredentialsError:
        return render_login_page(
            request, target, _active_page(target), admin_only,
            error='Неверный логин или пароль', status_code=200,
        )
    except TooManyAttemptsError as exc:
        return render_login_page(
            request, target, _active_page(target), admin_only,
            error=f'Слишком много попыток. Повторите через {exc.retry_after} сек.',
            status_code=429,
        )
    token, _ = create_admin_session(user['tg_id'], auth_method='password')
    response = RedirectResponse(target, status_code=303)
    set_session_cookie(response, token)
    response.delete_cookie(PREAUTH_COOKIE, path='/')
    return response


@router.get('/login/recovery', name='account_recovery')
async def account_recovery(request: Request):
    return _render_recovery(request)


@router.post('/login/recovery', name='account_recovery_submit')
async def account_recovery_submit(request: Request):
    from database.telegram_recovery import create_telegram_recovery

    form = await request.form()
    verify_preauth(request, form)
    login = str(form.get('login', '')).strip()
    throttle_key = f'recovery:{login.casefold()}'
    ip_address = request.client.host if request.client else None
    try:
        check_login_throttle(throttle_key, ip_address)
    except TooManyAttemptsError as exc:
        return _render_recovery(
            request, error=f'Слишком много запросов. Повторите через {exc.retry_after} сек.',
            status_code=429,
        )
    token = create_telegram_recovery(login)
    record_login_failure(throttle_key, ip_address)
    return _render_confirmation(request, token)


@router.get('/login/recovery/reset', name='account_recovery_reset')
async def account_recovery_reset(request: Request, token: str = ''):
    from database.telegram_recovery import get_telegram_recovery_status

    status = get_telegram_recovery_status(token) if token else 'invalid'
    if status == 'verified':
        return _render_reset(request, token)
    if status == 'pending':
        return _render_confirmation(
            request, token, error='Telegram ещё не подтверждён. Откройте бота, затем повторите проверку.',
        )
    return _render_recovery(
        request, error='Запрос недействителен или истёк. Создайте новое подтверждение.',
        status_code=400,
    )


@router.post('/login/recovery/reset', name='account_recovery_reset_submit')
async def account_recovery_reset_submit(request: Request):
    from database.telegram_recovery import reset_password_with_telegram

    form = await request.form()
    verify_preauth(request, form)
    token = str(form.get('token', ''))
    new_password = str(form.get('new_password', ''))
    if new_password != str(form.get('confirm_password', '')):
        return _render_reset(request, token, error='Пароли не совпадают')
    try:
        validate_password(new_password)
        recovered = reset_password_with_telegram(token, new_password)
    except ValueError as exc:
        return _render_reset(request, token, error=str(exc))
    if not recovered:
        return _render_reset(
            request, token, error='Подтверждение недействительно или истекло. Начните заново.',
            valid=False, status_code=400,
        )
    return render_login_page(
        request, '/account', success='Пароль обновлён. Войдите с новым паролем.',
    )
