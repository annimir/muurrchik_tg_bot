import hashlib
import re
import secrets

from database.auth import revoke_all_sessions
from database.password_auth import (
    clear_login_failures, password_hasher, validate_password,
)
from database.queries import db


def normalize_email(email):
    return email.strip().casefold()


def validate_email(email):
    email = email.strip()
    if len(email) > 254 or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
        raise ValueError('Укажите корректный email')
    return email


def _token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _new_token(user_id, purpose, email, lifetime):
    token = secrets.token_urlsafe(48)
    db(
        '''
        INSERT INTO auth_email_tokens (user_id, purpose, token_hash, email, expires_at)
        VALUES (%s, %s, %s, %s, now() + %s::interval)
        ''',
        (user_id, purpose, _token_hash(token), email, lifetime),
    ).close()
    return token


def get_recovery_email(user_id):
    return db(
        '''
        SELECT recovery_email, recovery_email_normalized, recovery_email_verified_at
        FROM users WHERE id = %s
        ''',
        (user_id,),
    ).one()


def create_email_verification(user_id, email):
    email = validate_email(email)
    normalized = normalize_email(email)
    duplicate = db(
        'SELECT id FROM users WHERE recovery_email_normalized = %s AND id <> %s',
        (normalized, user_id),
    ).one()
    if duplicate:
        raise ValueError('Этот email уже привязан к другому аккаунту')
    db(
        '''
        UPDATE auth_email_tokens SET consumed_at = now()
        WHERE user_id = %s AND purpose = 'email_verify' AND consumed_at IS NULL
        ''',
        (user_id,),
    ).close()
    return email, _new_token(user_id, 'email_verify', email, '1 hour')


def confirm_email_verification(token):
    row = db(
        '''
        UPDATE auth_email_tokens SET consumed_at = now()
        WHERE token_hash = %s AND purpose = 'email_verify'
          AND consumed_at IS NULL AND expires_at > now()
        RETURNING user_id, email
        ''',
        (_token_hash(token),),
    ).one()
    if not row:
        return False
    normalized = normalize_email(row['email'])
    duplicate = db(
        'SELECT id FROM users WHERE recovery_email_normalized = %s AND id <> %s',
        (normalized, row['user_id']),
    ).one()
    if duplicate:
        return False
    db(
        '''
        UPDATE users SET recovery_email = %s, recovery_email_normalized = %s,
            recovery_email_verified_at = now()
        WHERE id = %s
        ''',
        (row['email'], normalized, row['user_id']),
    ).close()
    db(
        '''
        UPDATE auth_email_tokens SET consumed_at = now()
        WHERE user_id = %s AND purpose IN ('email_verify', 'password_reset')
          AND consumed_at IS NULL
        ''',
        (row['user_id'],),
    ).close()
    return True


def remove_recovery_email(user_id):
    db(
        '''
        UPDATE users SET recovery_email = NULL, recovery_email_normalized = NULL,
            recovery_email_verified_at = NULL
        WHERE id = %s
        ''',
        (user_id,),
    ).close()
    db(
        '''
        UPDATE auth_email_tokens SET consumed_at = now()
        WHERE user_id = %s AND consumed_at IS NULL
        ''',
        (user_id,),
    ).close()


def create_password_reset(login):
    row = db(
        '''
        SELECT c.user_id, c.login, u.recovery_email
        FROM user_password_credentials c
        JOIN users u ON u.id = c.user_id
        WHERE c.login_normalized = %s AND u.recovery_email_verified_at IS NOT NULL
        ''',
        (login.strip().casefold(),),
    ).one()
    if not row:
        return None
    recent = db(
        '''
        SELECT id FROM auth_email_tokens
        WHERE user_id = %s AND purpose = 'password_reset'
          AND created_at > now() - interval '1 minute'
        LIMIT 1
        ''',
        (row['user_id'],),
    ).one()
    if recent:
        return None
    token = _new_token(row['user_id'], 'password_reset', row['recovery_email'], '30 minutes')
    return {'token': token, 'email': row['recovery_email']}


def get_password_reset(token):
    return db(
        '''
        SELECT t.user_id, t.email, c.login
        FROM auth_email_tokens t
        JOIN user_password_credentials c ON c.user_id = t.user_id
        WHERE t.token_hash = %s AND t.purpose = 'password_reset'
          AND t.consumed_at IS NULL AND t.expires_at > now()
        ''',
        (_token_hash(token),),
    ).one()


def reset_password_with_email(token, new_password):
    row = get_password_reset(token)
    if not row:
        return False
    validate_password(new_password, row['login'])
    new_hash = password_hasher.hash(new_password)
    consumed = db(
        '''
        UPDATE auth_email_tokens SET consumed_at = now()
        WHERE token_hash = %s AND purpose = 'password_reset'
          AND consumed_at IS NULL AND expires_at > now()
        RETURNING id
        ''',
        (_token_hash(token),),
    ).one()
    if not consumed:
        return False
    db(
        '''
        UPDATE user_password_credentials
        SET password_hash = %s, password_changed_at = now()
        WHERE user_id = %s
        ''',
        (new_hash, row['user_id']),
    ).close()
    db(
        '''
        UPDATE auth_email_tokens SET consumed_at = now()
        WHERE user_id = %s AND purpose = 'password_reset' AND consumed_at IS NULL
        ''',
        (row['user_id'],),
    ).close()
    revoke_all_sessions(row['user_id'])
    clear_login_failures(row['login'], None)
    return True
