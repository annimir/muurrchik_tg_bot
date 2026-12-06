import hashlib
import secrets

from database.queries import db


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id, auth_method):
    token = secrets.token_urlsafe(48)
    csrf_token = secrets.token_urlsafe(32)
    db(
        '''
        INSERT INTO auth_sessions (user_id, token_hash, csrf_token, auth_method)
        VALUES (%s, %s, %s, %s)
        ''',
        (user_id, token_digest(token), csrf_token, auth_method),
    ).close()
    return token, csrf_token


def get_session(token, touch_interval_seconds=300):
    session = db(
        '''
        SELECT s.id, s.user_id, s.csrf_token AS csrf, s.auth_method, s.created_at,
               s.last_used_at, u.tg_id
        FROM auth_sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = %s AND s.revoked_at IS NULL
        ''',
        (token_digest(token),),
    ).one()
    if not session:
        return None
    db(
        '''
        UPDATE auth_sessions SET last_used_at = now()
        WHERE id = %s AND last_used_at < now() - make_interval(secs => %s)
        ''',
        (session['id'], touch_interval_seconds),
    ).close()
    return session


def revoke_session(token):
    return db(
        '''
        UPDATE auth_sessions SET revoked_at = now()
        WHERE token_hash = %s AND revoked_at IS NULL
        RETURNING id
        ''',
        (token_digest(token),),
    ).one()


def revoke_other_sessions(user_id, current_session_id):
    db(
        '''
        UPDATE auth_sessions SET revoked_at = now()
        WHERE user_id = %s AND id <> %s AND revoked_at IS NULL
        ''',
        (user_id, current_session_id),
    ).close()


def revoke_all_sessions(user_id):
    db(
        'UPDATE auth_sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL',
        (user_id,),
    ).close()
