import re
import unittest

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
        codes = re.findall(r'<code>([A-Z2-9-]+)</code>', response.text)
        self.assertEqual(len(codes), 10)
        return codes

    def password_login(self, login, password, expected=303):
        page = self.client.get('/login?next=/account')
        response = self.client.post('/login/password', data={
            'preauth_token': form_token(page), 'next': '/account', 'admin_only': '',
            'login': login, 'password': password,
        }, follow_redirects=False)
        self.assertEqual(response.status_code, expected, response.text)
        return response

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

    def test_recovery_code_is_single_use_and_revokes_sessions(self):
        from web.auth import SESSION_COOKIE

        codes = self.create_password()
        self.client.cookies.clear()
        page = self.client.get('/login/recovery')
        response = self.client.post('/login/recovery', data={
            'preauth_token': form_token(page), 'login': 'reserve_login',
            'recovery_code': codes[0], 'new_password': 'новая длинная фраза',
            'confirm_password': 'новая длинная фраза',
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('Пароль обновлён', response.text)

        self.client.cookies.set(SESSION_COOKIE, self.token)
        self.assertEqual(
            self.client.get('/account', follow_redirects=False).status_code, 303,
        )
        self.client.cookies.clear()
        self.password_login('reserve_login', 'новая длинная фраза')
        self.assertEqual(self.client.get('/account').status_code, 200)
        self.client.cookies.clear()
        page = self.client.get('/login/recovery')
        reused = self.client.post('/login/recovery', data={
            'preauth_token': form_token(page), 'login': 'reserve_login',
            'recovery_code': codes[0], 'new_password': 'третья длинная фраза',
            'confirm_password': 'третья длинная фраза',
        })
        self.assertIn('Не удалось подтвердить', reused.text)

    def test_json_auth_api_uses_same_session_and_hides_telegram_id(self):
        self.create_password()
        self.client.cookies.clear()
        preauth = self.client.post('/api/auth/preauth')
        self.assertEqual(preauth.status_code, 200)
        response = self.client.post('/api/auth/password', json={
            'preauth_token': preauth.json()['preauthToken'], 'next': '/account',
            'admin_only': False, 'login': 'reserve_login', 'password': 'длинная фраза без VPN',
        })
        self.assertEqual(response.status_code, 200, response.text)
        session = self.client.get('/api/auth/session')
        self.assertEqual(session.headers['cache-control'], 'no-store')
        self.assertTrue(session.json()['authenticated'])
        self.assertEqual(session.json()['user']['id'], str(self.user['id']))
        self.assertNotIn('tg_id', session.text)
        self.assertIn('Max-Age=34560000', session.headers['set-cookie'])
        logout = self.client.post(
            '/api/auth/logout', headers={'X-CSRF-Token': session.json()['csrfToken']},
        )
        self.assertEqual(logout.status_code, 200)
        self.assertFalse(self.client.get('/api/auth/session').json()['authenticated'])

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
