import re
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from tests.postgres_support import TEST_POSTGRES_DSN, PostgresTestCase, queries


def form_token(response):
    match = re.search(r'name="preauth_token" value="([^"]+)"', response.text)
    if not match:
        raise AssertionError(response.text)
    return match.group(1)


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class AccountPasswordIntegrationTests(PostgresTestCase):
    def setUp(self):
        super().setUp()
        from web.app import create_app
        from web.auth import SESSION_COOKIE, create_admin_session

        self.user = queries.ensure_user(100, 'player')
        self.token, self.csrf = create_admin_session(100)
        self.client = TestClient(create_app())
        self.client.cookies.set(SESSION_COOKIE, self.token)

    def tearDown(self):
        self.client.close()

    def create_password(self, login='reserve_login', password='длинная фраза без VPN'):
        response = self.client.post('/account/security/password', data={
            'csrf_token': self.csrf, 'login': login,
            'new_password': password, 'confirm_password': password,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('Пароль сохранён', response.text)

    def request_recovery(self, login='reserve_login'):
        page = self.client.get('/login/recovery')
        response = self.client.post('/login/recovery', data={
            'preauth_token': form_token(page), 'login': login,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('Подтвердите в Telegram', response.text)
        match = re.search(r'/login/recovery/reset\?token=([^"]+)', response.text)
        return match.group(1)

    def password_login(self, login, password, expected=303):
        page = self.client.get('/login?next=/account')
        response = self.client.post('/login/password', data={
            'preauth_token': form_token(page), 'next': '/account', 'admin_only': '',
            'login': login, 'password': password,
        }, follow_redirects=False)
        self.assertEqual(response.status_code, expected, response.text)
        return response

    def test_telegram_onboarding_saves_password_and_returns_to_target(self):
        page = self.client.get('/account/security?setup=1&next=/wishes')
        self.assertIn('Настройте резервный вход', page.text)
        response = self.client.post('/account/security/password', data={
            'csrf_token': self.csrf, 'setup': '1', 'next_page': '/wishes',
            'login': 'reserve_login', 'new_password': 'длинная фраза без VPN',
            'confirm_password': 'длинная фраза без VPN',
        }, follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers['location'], '/wishes')
        with patch('web.auth.verify_telegram_login', return_value=True):
            repeated = self.client.get('/wishes/login/telegram', params={'id': 100}, follow_redirects=False)
        self.assertEqual(repeated.headers['location'], '/wishes')

    def test_password_opens_the_same_account_and_revokes_other_sessions(self):
        from database.auth import token_digest
        from web.auth import SESSION_COOKIE, create_admin_session

        other_token, _ = create_admin_session(100)
        self.create_password()
        session = queries.db(
            'SELECT auth_method FROM auth_sessions WHERE token_hash = %s',
            (token_digest(self.token),),
        ).one()
        self.assertIsNotNone(session)

        other_client = TestClient(self.client.app)
        other_client.cookies.set(SESSION_COOKIE, other_token)
        self.assertEqual(
            other_client.get('/account', follow_redirects=False).status_code, 303,
        )
        other_client.close()

        self.client.post('/account/logout', data={'csrf_token': self.csrf})
        response = self.password_login('RESERVE_LOGIN', 'длинная фраза без VPN')
        self.assertEqual(response.headers['location'], '/account')
        account = self.client.get('/account')
        self.assertEqual(account.status_code, 200)
        self.assertIn('player', account.text)
        auth = queries.db(
            'SELECT auth_method, user_id FROM auth_sessions ORDER BY id DESC LIMIT 1',
        ).one()
        self.assertEqual(auth['auth_method'], 'password')
        self.assertEqual(auth['user_id'], self.user['id'])

    async def test_bot_confirms_only_matching_telegram_user(self):
        from database.telegram_recovery import get_telegram_recovery_status
        from handlers.users.recovery import telegram_recovery_start

        self.create_password()
        token = self.request_recovery()
        update = SimpleNamespace(
            effective_user=SimpleNamespace(id=200),
            effective_message=SimpleNamespace(reply_text=AsyncMock()),
        )
        context = SimpleNamespace(args=[f'restore_{token}'])
        await telegram_recovery_start(update, context)
        self.assertIn('Не удалось подтвердить', update.effective_message.reply_text.await_args.args[0])
        self.assertEqual(get_telegram_recovery_status(token), 'pending')

        update.effective_user.id = 100
        update.effective_message.reply_text.reset_mock()
        await telegram_recovery_start(update, context)
        self.assertIn('Восстановление подтверждено', update.effective_message.reply_text.await_args.args[0])
        self.assertEqual(get_telegram_recovery_status(token), 'verified')

    def test_telegram_reset_is_single_use_and_revokes_sessions(self):
        from database.telegram_recovery import confirm_telegram_recovery
        from web.auth import SESSION_COOKIE

        self.create_password()
        self.client.cookies.clear()
        token = self.request_recovery()
        stored = queries.db('SELECT token_hash FROM auth_telegram_recovery').one()
        self.assertNotEqual(stored['token_hash'], token)
        self.assertFalse(confirm_telegram_recovery(token, 200))
        self.assertTrue(confirm_telegram_recovery(token, 100))

        reset_page = self.client.get('/login/recovery/reset', params={'token': token})
        self.assertEqual(reset_page.status_code, 200, reset_page.text)
        response = self.client.post('/login/recovery/reset', data={
            'preauth_token': form_token(reset_page), 'token': token,
            'new_password': 'новая длинная фраза', 'confirm_password': 'новая длинная фраза',
        })
        self.assertIn('Пароль обновлён', response.text)
        self.client.cookies.set(SESSION_COOKIE, self.token)
        self.assertEqual(
            self.client.get('/account', follow_redirects=False).status_code, 303,
        )
        self.client.cookies.clear()
        self.password_login('reserve_login', 'новая длинная фраза')
        self.assertEqual(self.client.get('/account').status_code, 200)
        self.assertEqual(
            self.client.get('/login/recovery/reset', params={'token': token}).status_code, 400,
        )

    def test_recovery_request_does_not_reveal_account_existence(self):
        from database.telegram_recovery import confirm_telegram_recovery

        self.create_password()
        self.client.cookies.clear()
        known_token = self.request_recovery('reserve_login')
        unknown_token = self.request_recovery('unknown_login')
        self.assertTrue(confirm_telegram_recovery(known_token, 100))
        self.assertFalse(confirm_telegram_recovery(unknown_token, 100))

    def test_json_auth_api_uses_same_session_and_hides_telegram_id(self):
        self.create_password()
        self.client.cookies.clear()
        preauth = self.client.post('/api/auth/preauth')
        self.assertEqual(preauth.status_code, 200)
        response = self.client.post('/api/auth/password', json={
            'preauth_token': preauth.json()['preauthToken'], 'next': f'/users/{self.user["id"]}?from=avatar',
            'admin_only': False, 'login': 'reserve_login', 'password': 'длинная фраза без VPN',
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['redirect'], f'/users/{self.user["id"]}?from=avatar')
        session = self.client.get('/api/auth/session')
        self.assertEqual(session.headers['cache-control'], 'no-store')
        self.assertTrue(session.json()['authenticated'])
        self.assertEqual(session.json()['user']['id'], str(self.user['id']))
        self.assertEqual(
            session.json()['user']['avatarUrl'],
            f'http://testserver/media/users/{self.user["id"]}/avatar',
        )
        self.assertNotIn('tg_id', session.text)
        self.assertIn('Max-Age=34560000', session.headers['set-cookie'])
        logout = self.client.post(
            '/api/auth/logout', headers={'X-CSRF-Token': session.json()['csrfToken']},
        )
        self.assertEqual(logout.status_code, 200)
        self.assertFalse(self.client.get('/api/auth/session').json()['authenticated'])

    def test_login_targets_stay_on_allowed_internal_routes(self):
        from web.login_pages import safe_login_target

        self.assertEqual(safe_login_target('/users/42?from=media#role'), '/users/42?from=media#role')
        self.assertEqual(safe_login_target('/'), '/')
        self.assertEqual(safe_login_target('https://example.com/users/42'), '/account')
        self.assertEqual(safe_login_target('//example.com/users/42'), '/account')
        self.assertEqual(safe_login_target('/users\\example.com'), '/account')
        self.assertEqual(safe_login_target('/unknown'), '/account')
        self.assertEqual(safe_login_target(None), '/account')

    def test_invalid_logins_are_generic_and_throttled(self):
        self.create_password()
        self.client.cookies.clear()
        wrong = self.password_login('reserve_login', 'неправильная фраза', expected=200)
        unknown = self.password_login('unknown_login', 'неправильная фраза', expected=200)
        self.assertIn('Неверный логин или пароль', wrong.text)
        self.assertIn('Неверный логин или пароль', unknown.text)
        queries.db('DELETE FROM auth_login_attempts').close()
        for _ in range(5):
            self.password_login('reserve_login', 'неправильная фраза', expected=200)
        blocked = self.password_login('reserve_login', 'длинная фраза без VPN', expected=429)
        self.assertIn('Слишком много попыток', blocked.text)
