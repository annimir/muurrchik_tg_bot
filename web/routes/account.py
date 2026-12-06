from fastapi import APIRouter, Depends, Form, HTTPException, Request

from database.queries import get_user_by_tg_id
from web.auth import (
    create_logout_response, csrf_protect, read_admin_session, require_user,
)
from web.profile import build_profile_context
from web.rendering import templates

router = APIRouter()


def _account_user(request: Request):
    session = read_admin_session(request)
    if not session:
        raise HTTPException(
            status_code=303, headers={'Location': '/tierlists/login?next=/account'},
        )
    user = get_user_by_tg_id(session['tg_id'])
    if not user:
        raise HTTPException(status_code=404, detail='Игрок не найден')
    return session, user


@router.get('/account', name='account_page')
async def account_page(request: Request):
    session, user = _account_user(request)
    context = build_profile_context(user['id'], session)
    return templates.TemplateResponse(
        request=request,
        name='user_detail.html',
        context={**context, 'active_page': 'account'},
    )


def _security_page(request, session, recovery_codes=None, error=None):
    from database.password_auth import get_password_credentials
    from database.passkeys import list_passkeys

    return templates.TemplateResponse(
        request=request, name='account_security.html',
        context={
            'credentials': get_password_credentials(session['user_id']),
            'recovery_codes': recovery_codes,
            'passkeys': list_passkeys(session['user_id']),
            'error': error,
            'csrf_token': session['csrf'],
            'active_page': 'account',
        },
    )


@router.get('/account/security', name='account_security')
async def account_security(request: Request, session=Depends(require_user)):
    return _security_page(request, session)


@router.post('/account/security/password', name='account_set_password')
async def account_set_password(
    request: Request,
    login: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    current_password: str = Form(default=''),
    session=Depends(require_user),
    _=Depends(csrf_protect),
):
    from database.auth import revoke_other_sessions
    from database.password_auth import InvalidCredentialsError, set_user_password

    if new_password != confirm_password:
        return _security_page(request, session, error='Пароли не совпадают')
    try:
        recovery_codes = set_user_password(
            session['user_id'], login, new_password, current_password,
        )
    except (ValueError, InvalidCredentialsError) as exc:
        return _security_page(request, session, error=str(exc))
    revoke_other_sessions(session['user_id'], session['id'])
    return _security_page(request, session, recovery_codes=recovery_codes)


@router.post('/account/security/recovery-codes', name='account_regenerate_recovery_codes')
async def account_regenerate_recovery_codes(
    request: Request,
    current_password: str = Form(...),
    session=Depends(require_user),
    _=Depends(csrf_protect),
):
    from database.password_auth import InvalidCredentialsError, regenerate_recovery_codes

    try:
        recovery_codes = regenerate_recovery_codes(session['user_id'], current_password)
    except InvalidCredentialsError as exc:
        return _security_page(request, session, error=str(exc))
    return _security_page(request, session, recovery_codes=recovery_codes)


@router.post('/account/logout', name='account_logout')
async def account_logout(request: Request, _=Depends(require_user), __=Depends(csrf_protect)):
    return create_logout_response(request, '/')


@router.post('/account/sessions/revoke-all', name='account_revoke_all_sessions')
async def account_revoke_all_sessions(
    request: Request, session=Depends(require_user), _=Depends(csrf_protect),
):
    from database.auth import revoke_all_sessions

    revoke_all_sessions(session['user_id'])
    return create_logout_response(request, '/')
