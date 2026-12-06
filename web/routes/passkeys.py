import json

import webauthn
from fastapi import APIRouter, HTTPException, Request
from psycopg2.errors import UniqueViolation
from webauthn.helpers import base64url_to_bytes, options_to_json
from webauthn.helpers.exceptions import (
    InvalidAuthenticationResponse, InvalidJSONStructure, InvalidRegistrationResponse,
)
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor, ResidentKeyRequirement,
    UserVerificationRequirement,
)

from config.config import config
from database.passkeys import (
    consume_challenge, create_challenge, delete_passkey, get_passkey, list_passkeys,
    record_passkey_login, save_passkey,
)
from database.password_auth import get_password_credentials, password_hasher
from database.queries import get_all_admin_ids, get_user_by_tg_id
from web.auth import (
    create_admin_session, csrf_protect_json, read_admin_session, set_session_cookie,
)
from web.login_pages import PREAUTH_COOKIE, safe_login_target

router = APIRouter()


def _passkey_settings():
    return (
        getattr(config, 'web_passkey_rp_id', 'localhost'),
        getattr(config, 'web_passkey_origins', [config.web_public_base_url.rstrip('/')]),
    )


def _session_or_403(request):
    session = read_admin_session(request)
    if not session:
        raise HTTPException(status_code=401, detail='Требуется вход')
    return session


def _verify_preauth(request, payload):
    import hmac

    cookie = request.cookies.get(PREAUTH_COOKIE, '')
    if not cookie or not hmac.compare_digest(cookie, str(payload.get('preauth_token', ''))):
        raise HTTPException(status_code=403, detail='Обновите страницу входа и повторите попытку')


@router.post('/api/auth/passkeys/register/options')
@router.post('/account/security/passkeys/register/options')
async def passkey_registration_options(request: Request):
    session = _session_or_403(request)
    await csrf_protect_json(request)
    user = get_user_by_tg_id(session['tg_id'])
    rp_id, _ = _passkey_settings()
    state, challenge = create_challenge('register', user_id=session['user_id'])
    credentials = get_password_credentials(session['user_id'])
    options = webauthn.generate_registration_options(
        rp_id=rp_id,
        rp_name='Paimon',
        user_id=str(user['id']).encode(),
        user_name=credentials['login'] if credentials else f'player:{user["id"]}',
        user_display_name=user['tag'] or f'Игрок {user["id"]}',
        challenge=challenge,
        exclude_credentials=[
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(item['credential_id']))
            for item in list_passkeys(user['id'])
        ],
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
    )
    return {'state': state, 'publicKey': json.loads(options_to_json(options))}


@router.post('/api/auth/passkeys/register/verify')
@router.post('/account/security/passkeys/register/verify')
async def passkey_registration_verify(request: Request):
    session = _session_or_403(request)
    await csrf_protect_json(request)
    payload = await request.json()
    challenge = consume_challenge(str(payload.get('state', '')), 'register', session['user_id'])
    if not challenge:
        raise HTTPException(status_code=400, detail='Challenge истёк или уже использован')
    rp_id, origins = _passkey_settings()
    nickname = str(payload.get('nickname', 'Мой passkey')).strip()[:64] or 'Мой passkey'
    try:
        verification = webauthn.verify_registration_response(
            credential=payload.get('credential'),
            expected_challenge=challenge['challenge_bytes'],
            expected_rp_id=rp_id,
            expected_origin=origins,
            require_user_verification=True,
        )
        saved = save_passkey(session['user_id'], verification, nickname)
    except (InvalidRegistrationResponse, InvalidJSONStructure, ValueError, UniqueViolation):
        raise HTTPException(status_code=400, detail='Не удалось зарегистрировать passkey') from None
    return {'credential': saved, 'passkeys': list_passkeys(session['user_id'])}


@router.post('/api/auth/passkeys/delete')
@router.post('/account/security/passkeys/delete')
async def passkey_delete(request: Request):
    session = _session_or_403(request)
    await csrf_protect_json(request)
    payload = await request.json()
    credentials = get_password_credentials(session['user_id'])
    if credentials:
        from argon2.exceptions import InvalidHashError, VerifyMismatchError

        try:
            password_hasher.verify(credentials['password_hash'], str(payload.get('current_password', '')))
        except (InvalidHashError, VerifyMismatchError):
            raise HTTPException(status_code=403, detail='Текущий пароль указан неверно') from None
    deleted = delete_passkey(session['user_id'], str(payload.get('credential_id', '')))
    if not deleted:
        raise HTTPException(status_code=404, detail='Passkey не найден')
    return {'passkeys': list_passkeys(session['user_id'])}


@router.post('/api/auth/passkeys/login/options')
@router.post('/login/passkey/options')
async def passkey_login_options(request: Request):
    payload = await request.json()
    _verify_preauth(request, payload)
    admin_only = payload.get('admin_only') is True
    target = safe_login_target(payload.get('next'), admin_only)
    rp_id, _ = _passkey_settings()
    state, challenge = create_challenge(
        'login', target=target, admin_only=admin_only,
    )
    options = webauthn.generate_authentication_options(
        rp_id=rp_id,
        challenge=challenge,
        allow_credentials=[],
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return {'state': state, 'publicKey': json.loads(options_to_json(options))}


@router.post('/api/auth/passkeys/login/verify')
@router.post('/login/passkey/verify')
async def passkey_login_verify(request: Request):
    payload = await request.json()
    _verify_preauth(request, payload)
    challenge = consume_challenge(str(payload.get('state', '')), 'login')
    if not challenge:
        raise HTTPException(status_code=400, detail='Challenge истёк или уже использован')
    credential = payload.get('credential') or {}
    credential_id = str(credential.get('id', ''))
    stored = get_passkey(credential_id)
    if not stored:
        raise HTTPException(status_code=403, detail='Не удалось подтвердить passkey')
    if challenge['admin_only'] and stored['tg_id'] not in get_all_admin_ids():
        raise HTTPException(status_code=403, detail='Не удалось подтвердить passkey')
    rp_id, origins = _passkey_settings()
    try:
        verification = webauthn.verify_authentication_response(
            credential=credential,
            expected_challenge=challenge['challenge_bytes'],
            expected_rp_id=rp_id,
            expected_origin=origins,
            credential_public_key=bytes(stored['public_key']),
            credential_current_sign_count=stored['sign_count'],
            require_user_verification=True,
        )
    except (InvalidAuthenticationResponse, InvalidJSONStructure, ValueError):
        raise HTTPException(status_code=403, detail='Не удалось подтвердить passkey') from None
    record_passkey_login(credential_id, verification.new_sign_count)
    token, _ = create_admin_session(stored['tg_id'], auth_method='passkey')
    from fastapi.responses import JSONResponse

    response = JSONResponse({'redirect': challenge['target']})
    set_session_cookie(response, token)
    response.delete_cookie(PREAUTH_COOKIE, path='/')
    return response
