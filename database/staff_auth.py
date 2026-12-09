import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from argon2.exceptions import InvalidHashError, VerifyMismatchError
from psycopg2.errors import UniqueViolation

from database.password_auth import (
    ATTEMPT_WINDOW, DUMMY_PASSWORD_HASH, InvalidCredentialsError, TooManyAttemptsError,
    normalize_login, password_hasher, validate_login, validate_password,
)
from database.queries import db
from database.staff_audit import record_staff_audit

STAFF_ROLES = ('OWNER', 'ADMIN', 'CONTENT')
ROLE_PERMISSIONS = {
    'OWNER': (
        'dashboard:view', 'panel:manage', 'accounts:manage',
        'news:manage', 'media:moderate', 'tierlists:moderate',
    ),
    'ADMIN': (
        'dashboard:view', 'panel:manage',
        'news:manage', 'media:moderate', 'tierlists:moderate',
    ),
    'CONTENT': ('dashboard:view', 'news:manage', 'media:moderate', 'tierlists:moderate'),
}


def role_permissions(role):
    return list(ROLE_PERMISSIONS.get(role, ()))


def _validate_role(role):
    if role not in STAFF_ROLES:
        raise ValueError('Неизвестная роль рабочего аккаунта')
    return role


def _validate_display_name(value):
    value = value.strip()
    if not 1 <= len(value) <= 100:
        raise ValueError('Имя должно содержать от 1 до 100 символов')
    return value


def get_staff_account(account_id):
    return db('SELECT * FROM staff_accounts WHERE id = %s', (account_id,)).one()


def get_staff_account_by_login(login):
    return db(
        'SELECT * FROM staff_accounts WHERE login_normalized = %s',
        (normalize_login(login),),
    ).one()


def list_staff_accounts():
    return db('SELECT * FROM staff_accounts ORDER BY created_at, id').all()


def create_staff_account(login, display_name, role, password, actor_id=None):
    login = validate_login(login)
    display_name = _validate_display_name(display_name)
    _validate_role(role)
    validate_password(password, login)
    if get_staff_account_by_login(login):
        raise ValueError('Этот логин уже занят')
    try:
        with db.transaction() as execute:
            account = execute(
                '''
                INSERT INTO staff_accounts (login, login_normalized, display_name, role, password_hash)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING *
                ''',
                (login, normalize_login(login), display_name, role, password_hasher.hash(password)),
            ).one()
            if actor_id is not None:
                record_staff_audit(execute, actor_id, 'create', 'staff_account', account['id'], {
                    'login': login, 'display_name': display_name, 'role': role, 'is_active': True,
                })
            return account
    except UniqueViolation:
        raise ValueError('Этот логин уже занят') from None


def update_staff_account(actor_id, account_id, login, display_name, role, is_active, password=None):
    login = validate_login(login)
    display_name = _validate_display_name(display_name)
    _validate_role(role)
    if password:
        validate_password(password, login)
    if actor_id == account_id and (role != 'OWNER' or not is_active):
        raise ValueError('Нельзя изменить свою роль или отключить свой аккаунт')
    duplicate = get_staff_account_by_login(login)
    if duplicate and duplicate['id'] != account_id:
        raise ValueError('Этот логин уже занят')
    try:
        with db.transaction() as execute:
            current = execute('SELECT * FROM staff_accounts WHERE id = %s FOR UPDATE', (account_id,)).one()
            if not current:
                raise ValueError('Рабочий аккаунт не найден')
            if current['role'] == 'OWNER' and (role != 'OWNER' or not is_active):
                other_owner = execute(
                    '''
                    SELECT id FROM staff_accounts
                    WHERE role = 'OWNER' AND is_active = TRUE AND id <> %s LIMIT 1
                    ''',
                    (account_id,),
                ).one()
                if not other_owner:
                    raise ValueError('Нельзя изменить последнего главного администратора')
            password_hash = password_hasher.hash(password) if password else current['password_hash']
            updated = execute(
                '''
                UPDATE staff_accounts
                SET login = %s, login_normalized = %s, display_name = %s, role = %s,
                    is_active = %s, password_hash = %s, updated_at = now(),
                    password_changed_at = CASE WHEN %s THEN now() ELSE password_changed_at END
                WHERE id = %s
                RETURNING *
                ''',
                (
                    login, normalize_login(login), display_name, role, is_active, password_hash,
                    bool(password), account_id,
                ),
            ).one()
            if password or role != current['role'] or is_active != current['is_active']:
                execute('UPDATE staff_sessions SET revoked_at = now() WHERE account_id = %s', (account_id,)).close()
            record_staff_audit(execute, actor_id, 'update', 'staff_account', account_id, {
                'from': {
                    'login': current['login'], 'display_name': current['display_name'],
                    'role': current['role'], 'is_active': current['is_active'],
                },
                'to': {
                    'login': login, 'display_name': display_name, 'role': role, 'is_active': is_active,
                },
                'password_changed': bool(password),
            })
            return updated
    except UniqueViolation:
        raise ValueError('Этот логин уже занят') from None


def delete_staff_account(actor_id, account_id):
    if actor_id == account_id:
        raise ValueError('Нельзя удалить свой аккаунт')
    with db.transaction() as execute:
        current = execute('SELECT * FROM staff_accounts WHERE id = %s FOR UPDATE', (account_id,)).one()
        if not current:
            raise ValueError('Рабочий аккаунт не найден')
        if current['role'] == 'OWNER':
            other_owner = execute(
                '''
                SELECT id FROM staff_accounts
                WHERE role = 'OWNER' AND is_active = TRUE AND id <> %s LIMIT 1
                ''',
                (account_id,),
            ).one()
            if not other_owner:
                raise ValueError('Нельзя удалить последнего главного администратора')
        record_staff_audit(execute, actor_id, 'delete', 'staff_account', account_id, {
            'login': current['login'], 'display_name': current['display_name'],
            'role': current['role'], 'is_active': current['is_active'],
        })
        execute('DELETE FROM staff_accounts WHERE id = %s', (account_id,)).close()


def change_own_staff_password(account_id, current_password, new_password):
    account = get_staff_account(account_id)
    if not account:
        raise ValueError('Рабочий аккаунт не найден')
    try:
        password_hasher.verify(account['password_hash'], current_password or '')
    except (VerifyMismatchError, InvalidHashError):
        raise InvalidCredentialsError('Текущий пароль указан неверно') from None
    validate_password(new_password, account['login'])
    db(
        'UPDATE staff_accounts SET password_hash = %s, password_changed_at = now() WHERE id = %s',
        (password_hasher.hash(new_password), account_id),
    ).close()


def _attempt_key(kind, value):
    return hashlib.sha256(f'{kind}:{value}'.encode()).hexdigest()


def _attempt_keys(login, ip_address):
    keys = [_attempt_key('login', normalize_login(login))]
    if ip_address:
        keys.append(_attempt_key('ip', ip_address))
    return keys


def check_staff_login_throttle(login, ip_address):
    retry_after = 0
    for key in _attempt_keys(login, ip_address):
        row = db('SELECT locked_until FROM staff_login_attempts WHERE key_hash = %s', (key,)).one()
        if row and row['locked_until']:
            seconds = int((row['locked_until'] - datetime.now(timezone.utc)).total_seconds())
            retry_after = max(retry_after, seconds)
    if retry_after > 0:
        raise TooManyAttemptsError(retry_after)


def record_staff_login_failure(login, ip_address):
    now = datetime.now(timezone.utc)
    for key in _attempt_keys(login, ip_address):
        row = db(
            'SELECT failed_count, window_started_at FROM staff_login_attempts WHERE key_hash = %s',
            (key,),
        ).one()
        if row and now - row['window_started_at'] < ATTEMPT_WINDOW:
            failed_count = row['failed_count'] + 1
            window_started_at = row['window_started_at']
        else:
            failed_count = 1
            window_started_at = now
        locked_until = None
        if failed_count >= 5:
            delay = min(300, 5 * 2 ** (failed_count - 5))
            locked_until = now + timedelta(seconds=delay)
        db(
            '''
            INSERT INTO staff_login_attempts (key_hash, failed_count, window_started_at, locked_until)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (key_hash) DO UPDATE SET
                failed_count = EXCLUDED.failed_count,
                window_started_at = EXCLUDED.window_started_at,
                locked_until = EXCLUDED.locked_until
            ''',
            (key, failed_count, window_started_at, locked_until),
        ).close()


def clear_staff_login_failures(login, ip_address):
    for key in _attempt_keys(login, ip_address):
        db('DELETE FROM staff_login_attempts WHERE key_hash = %s', (key,)).close()


def authenticate_staff(login, password, ip_address=None):
    check_staff_login_throttle(login, ip_address)
    account = get_staff_account_by_login(login)
    stored_hash = account['password_hash'] if account else DUMMY_PASSWORD_HASH
    try:
        password_hasher.verify(stored_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        record_staff_login_failure(login, ip_address)
        raise InvalidCredentialsError('Неверный логин или пароль') from None
    if not account or not account['is_active']:
        record_staff_login_failure(login, ip_address)
        raise InvalidCredentialsError('Неверный логин или пароль')
    clear_staff_login_failures(login, ip_address)
    if password_hasher.check_needs_rehash(stored_hash):
        db(
            'UPDATE staff_accounts SET password_hash = %s WHERE id = %s',
            (password_hasher.hash(password), account['id']),
        ).close()
    db('UPDATE staff_accounts SET last_login_at = now() WHERE id = %s', (account['id'],)).close()
    return account


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_staff_session(account_id):
    token = secrets.token_urlsafe(48)
    csrf_token = secrets.token_urlsafe(32)
    db(
        '''
        INSERT INTO staff_sessions (account_id, token_hash, csrf_token)
        VALUES (%s, %s, %s)
        ''',
        (account_id, token_digest(token), csrf_token),
    ).close()
    return token, csrf_token


def get_staff_session(token, touch_interval_seconds=300):
    session = db(
        '''
        SELECT s.id, s.account_id, s.csrf_token AS csrf, s.created_at, s.last_used_at,
               a.login, a.display_name, a.role
        FROM staff_sessions s
        JOIN staff_accounts a ON a.id = s.account_id
        WHERE s.token_hash = %s AND s.revoked_at IS NULL AND a.is_active = TRUE
        ''',
        (token_digest(token),),
    ).one()
    if not session:
        return None
    db(
        '''
        UPDATE staff_sessions SET last_used_at = now()
        WHERE id = %s AND last_used_at < now() - make_interval(secs => %s)
        ''',
        (session['id'], touch_interval_seconds),
    ).close()
    return session


def revoke_staff_session(token):
    db(
        'UPDATE staff_sessions SET revoked_at = now() WHERE token_hash = %s AND revoked_at IS NULL',
        (token_digest(token),),
    ).close()


def revoke_other_staff_sessions(account_id, session_id):
    db(
        '''
        UPDATE staff_sessions SET revoked_at = now()
        WHERE account_id = %s AND id <> %s AND revoked_at IS NULL
        ''',
        (account_id, session_id),
    ).close()


def revoke_all_staff_sessions(account_id):
    db(
        'UPDATE staff_sessions SET revoked_at = now() WHERE account_id = %s AND revoked_at IS NULL',
        (account_id,),
    ).close()


if __name__ == '__main__':
    import argparse
    import getpass

    parser = argparse.ArgumentParser(description='Создать независимый рабочий аккаунт')
    parser.add_argument('login')
    parser.add_argument('display_name')
    parser.add_argument('--role', choices=STAFF_ROLES, default='OWNER')
    args = parser.parse_args()
    password = getpass.getpass('Пароль: ')
    confirmation = getpass.getpass('Повторите пароль: ')
    if password != confirmation:
        parser.error('Пароли не совпадают')
    account = create_staff_account(args.login, args.display_name, args.role, password)
    print(f'Создан аккаунт {account["login"]} с ролью {account["role"]}')
