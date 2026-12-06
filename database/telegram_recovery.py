import hashlib
import secrets

from database.auth import revoke_all_sessions
from database.password_auth import (
    clear_login_failures, password_hasher, validate_password,
)
from database.queries import db


def _token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_telegram_recovery(login):
    row = db(
        '''
        SELECT c.user_id
        FROM user_password_credentials c
        WHERE c.login_normalized = %s
        ''',
        (login.strip().casefold(),),
    ).one()
    user_id = row['user_id'] if row else None
    if user_id:
        db(
            '''
            UPDATE auth_telegram_recovery SET consumed_at = now()
            WHERE user_id = %s AND consumed_at IS NULL
            ''',
            (user_id,),
        ).close()
    db('DELETE FROM auth_telegram_recovery WHERE created_at < now() - interval \'1 day\'').close()
    token = secrets.token_urlsafe(32)
    db(
        '''
        INSERT INTO auth_telegram_recovery (user_id, token_hash, expires_at)
        VALUES (%s, %s, now() + interval '15 minutes')
        ''',
        (user_id, _token_hash(token)),
    ).close()
    return token


def confirm_telegram_recovery(token, tg_id):
    confirmed = db(
        '''
        UPDATE auth_telegram_recovery SET verified_at = now(), verified_tg_id = %s
        WHERE token_hash = %s AND verified_at IS NULL AND consumed_at IS NULL
          AND expires_at > now()
          AND user_id = (SELECT id FROM users WHERE tg_id = %s)
        RETURNING user_id
        ''',
        (tg_id, _token_hash(token), tg_id),
    ).one()
    if confirmed:
        return True
    repeated = db(
        '''
        SELECT user_id FROM auth_telegram_recovery
        WHERE token_hash = %s AND verified_tg_id = %s
          AND consumed_at IS NULL AND expires_at > now()
        ''',
        (_token_hash(token), tg_id),
    ).one()
    return repeated is not None


def get_telegram_recovery_status(token):
    row = db(
        '''
        SELECT verified_at FROM auth_telegram_recovery
        WHERE token_hash = %s AND consumed_at IS NULL AND expires_at > now()
        ''',
        (_token_hash(token),),
    ).one()
    if not row:
        return 'invalid'
    return 'verified' if row['verified_at'] else 'pending'


def reset_password_with_telegram(token, new_password):
    row = db(
        '''
        SELECT t.user_id, c.login
        FROM auth_telegram_recovery t
        JOIN user_password_credentials c ON c.user_id = t.user_id
        WHERE t.token_hash = %s AND t.verified_at IS NOT NULL
          AND t.consumed_at IS NULL AND t.expires_at > now()
        ''',
        (_token_hash(token),),
    ).one()
    if not row:
        return False
    validate_password(new_password, row['login'])
    new_hash = password_hasher.hash(new_password)
    consumed = db(
        '''
        UPDATE auth_telegram_recovery SET consumed_at = now()
        WHERE token_hash = %s AND verified_at IS NOT NULL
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
        UPDATE auth_telegram_recovery SET consumed_at = now()
        WHERE user_id = %s AND consumed_at IS NULL
        ''',
        (row['user_id'],),
    ).close()
    revoke_all_sessions(row['user_id'])
    clear_login_failures(row['login'], None)
    return True
