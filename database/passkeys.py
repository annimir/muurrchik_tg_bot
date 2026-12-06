import secrets

from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

from database.queries import db


def create_challenge(purpose, user_id=None, target=None, admin_only=False):
    state = secrets.token_urlsafe(32)
    challenge = secrets.token_bytes(32)
    db('DELETE FROM auth_passkey_challenges WHERE created_at < now() - interval \'1 day\'').close()
    db(
        '''
        INSERT INTO auth_passkey_challenges
            (id, user_id, purpose, challenge, target, admin_only)
        VALUES (%s, %s, %s, %s, %s, %s)
        ''',
        (state, user_id, purpose, bytes_to_base64url(challenge), target, admin_only),
    ).close()
    return state, challenge


def consume_challenge(state, purpose, user_id=None):
    user_condition = 'user_id = %s' if user_id is not None else 'user_id IS NULL'
    params = [state, purpose]
    if user_id is not None:
        params.append(user_id)
    row = db(
        f'''
        UPDATE auth_passkey_challenges SET consumed_at = now()
        WHERE id = %s AND purpose = %s AND {user_condition}
          AND consumed_at IS NULL AND created_at >= now() - interval '5 minutes'
        RETURNING challenge, target, admin_only
        ''',
        tuple(params),
    ).one()
    if not row:
        return None
    return {
        **row,
        'challenge_bytes': base64url_to_bytes(row['challenge']),
    }


def list_passkeys(user_id):
    return db(
        '''
        SELECT id, credential_id, nickname, backed_up, created_at, last_used_at
        FROM auth_passkey_credentials WHERE user_id = %s ORDER BY created_at
        ''',
        (user_id,),
    ).all()


def get_passkey(credential_id):
    return db(
        '''
        SELECT c.id, c.user_id, c.credential_id, c.public_key, c.sign_count,
               c.nickname, u.tg_id
        FROM auth_passkey_credentials c
        JOIN users u ON u.id = c.user_id
        WHERE c.credential_id = %s
        ''',
        (credential_id,),
    ).one()


def save_passkey(user_id, verification, nickname):
    credential_id = bytes_to_base64url(verification.credential_id)
    return db(
        '''
        INSERT INTO auth_passkey_credentials
            (user_id, credential_id, public_key, sign_count, nickname, backed_up)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING id, credential_id, nickname
        ''',
        (
            user_id, credential_id, verification.credential_public_key,
            verification.sign_count, nickname, verification.credential_backed_up,
        ),
    ).one()


def record_passkey_login(credential_id, new_sign_count):
    db(
        '''
        UPDATE auth_passkey_credentials
        SET sign_count = %s, last_used_at = now()
        WHERE credential_id = %s
        ''',
        (new_sign_count, credential_id),
    ).close()


def delete_passkey(user_id, credential_id):
    return db(
        '''
        DELETE FROM auth_passkey_credentials
        WHERE user_id = %s AND credential_id = %s
        RETURNING id
        ''',
        (user_id, credential_id),
    ).one()
