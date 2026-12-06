import hashlib
import re
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from database.queries import db

PASSWORD_MIN_LENGTH = 15
PASSWORD_MAX_LENGTH = 128
ATTEMPT_WINDOW = timedelta(minutes=15)
COMMON_PASSWORDS = {
    '123456789012345', 'password123456', 'qwerty123456789', 'пароль123456789',
    'paimon123456789', 'murrlestia12345',
}

password_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
DUMMY_PASSWORD_HASH = password_hasher.hash('dummy-password-for-timing')


class InvalidCredentialsError(ValueError):
    pass


class TooManyAttemptsError(ValueError):
    def __init__(self, retry_after):
        super().__init__('Слишком много попыток входа')
        self.retry_after = retry_after


def normalize_login(login):
    return login.strip().casefold()


def validate_login(login):
    login = login.strip()
    if not re.fullmatch(r'[\w.-]{3,32}', login, re.UNICODE):
        raise ValueError('Логин: 3–32 символа, только буквы, цифры, точка, дефис и подчёркивание')
    return login


def validate_password(password, login=''):
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise ValueError('Пароль должен содержать от 15 до 128 символов')
    if password.casefold() in COMMON_PASSWORDS:
        raise ValueError('Этот пароль слишком распространён')
    if login and normalize_login(login) in password.casefold():
        raise ValueError('Пароль не должен содержать логин')


def get_password_credentials(user_id):
    return db(
        '''
        SELECT c.user_id, c.login, c.login_normalized, c.password_hash,
               c.password_changed_at, u.tg_id
        FROM user_password_credentials c
        JOIN users u ON u.id = c.user_id
        WHERE c.user_id = %s
        ''',
        (user_id,),
    ).one()


def get_credentials_by_login(login):
    return db(
        '''
        SELECT c.user_id, c.login, c.login_normalized, c.password_hash,
               c.password_changed_at, u.tg_id
        FROM user_password_credentials c
        JOIN users u ON u.id = c.user_id
        WHERE c.login_normalized = %s
        ''',
        (normalize_login(login),),
    ).one()


def _attempt_key(kind, value):
    return hashlib.sha256(f'{kind}:{value}'.encode()).hexdigest()


def _attempt_keys(login, ip_address):
    keys = [_attempt_key('login', normalize_login(login))]
    if ip_address:
        keys.append(_attempt_key('ip', ip_address))
    return keys


def check_login_throttle(login, ip_address):
    retry_after = 0
    for key in _attempt_keys(login, ip_address):
        row = db(
            'SELECT locked_until FROM auth_login_attempts WHERE key_hash = %s', (key,),
        ).one()
        if row and row['locked_until']:
            seconds = int((row['locked_until'] - datetime.now(timezone.utc)).total_seconds())
            retry_after = max(retry_after, seconds)
    if retry_after > 0:
        raise TooManyAttemptsError(retry_after)


def record_login_failure(login, ip_address):
    now = datetime.now(timezone.utc)
    for key in _attempt_keys(login, ip_address):
        row = db(
            'SELECT failed_count, window_started_at FROM auth_login_attempts WHERE key_hash = %s',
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
            INSERT INTO auth_login_attempts (key_hash, failed_count, window_started_at, locked_until)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (key_hash) DO UPDATE SET
                failed_count = EXCLUDED.failed_count,
                window_started_at = EXCLUDED.window_started_at,
                locked_until = EXCLUDED.locked_until
            ''',
            (key, failed_count, window_started_at, locked_until),
        ).close()


def clear_login_failures(login, ip_address):
    for key in _attempt_keys(login, ip_address):
        db('DELETE FROM auth_login_attempts WHERE key_hash = %s', (key,)).close()


def authenticate_password(login, password, ip_address=None):
    check_login_throttle(login, ip_address)
    credentials = get_credentials_by_login(login)
    stored_hash = credentials['password_hash'] if credentials else DUMMY_PASSWORD_HASH
    try:
        password_hasher.verify(stored_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        record_login_failure(login, ip_address)
        raise InvalidCredentialsError('Неверный логин или пароль') from None
    if not credentials:
        record_login_failure(login, ip_address)
        raise InvalidCredentialsError('Неверный логин или пароль')
    clear_login_failures(login, ip_address)
    if password_hasher.check_needs_rehash(stored_hash):
        db(
            'UPDATE user_password_credentials SET password_hash = %s WHERE user_id = %s',
            (password_hasher.hash(password), credentials['user_id']),
        ).close()
    return credentials


def set_user_password(user_id, login, password, current_password=None):
    login = validate_login(login)
    validate_password(password, login)
    existing = get_password_credentials(user_id)
    if existing:
        try:
            password_hasher.verify(existing['password_hash'], current_password or '')
        except (VerifyMismatchError, InvalidHashError):
            raise InvalidCredentialsError('Текущий пароль указан неверно') from None
    duplicate = get_credentials_by_login(login)
    if duplicate and duplicate['user_id'] != user_id:
        raise ValueError('Этот логин уже занят')
    db(
        '''
        INSERT INTO user_password_credentials (user_id, login, login_normalized, password_hash)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (user_id) DO UPDATE SET
            login = EXCLUDED.login,
            login_normalized = EXCLUDED.login_normalized,
            password_hash = EXCLUDED.password_hash,
            password_changed_at = now()
        ''',
        (user_id, login, normalize_login(login), password_hasher.hash(password)),
    ).close()


def verify_password_if_required(user_id, current_password):
    credentials = get_password_credentials(user_id)
    if not credentials:
        return
    try:
        password_hasher.verify(credentials['password_hash'], current_password or '')
    except (VerifyMismatchError, InvalidHashError):
        raise InvalidCredentialsError('Текущий пароль указан неверно') from None
