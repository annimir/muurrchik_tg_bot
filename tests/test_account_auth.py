import re
import unittest
from unittest.mock import patch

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

    def add_verified_email(self):
        with patch('services.account_email.send_email_verification') as send:
            response = self.client.post('/account/security/email', data={
                'csrf_token': self.csrf, 'email': 'Player@Example.com',
                'current_password': 'длинная фраза без VPN',
            })
            self.assertEqual(response.status_code, 200, response.text)
            send.assert_called_once()
            token = send.call_args.args[1]
        confirmed = self.client.get(f'/account/security/email/confirm?token={token}')
        self.assertEqual(confirmed.status_code, 200)
        self.assertIn('Email подтверждён', confirmed.text)
        return token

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

    def test_email_verification_is_single_use_and_visible_in_session(self):
        self.create_password()
        token = self.add_verified_email()
        user = queries.get_user_by_id(self.user['id'])
        self.assertEqual(user['recovery_email'], 'Player@Example.com')
        self.assertEqual(user['recovery_email_normalized'], 'player@example.com')
        session = self.client.get('/api/auth/session').json()
        self.assertEqual(session['methods']['recoveryEmail'], 'Player@Example.com')
        self.assertTrue(session['methods']['emailVerified'])
        replay = self.client.get(f'/account/security/email/confirm?token={token}')
        self.assertIn('Ссылка недействительна', replay.text)

    def test_email_reset_is_single_use_and_revokes_sessions(self):
        from web.auth import SESSION_COOKIE

        self.create_password()
        self.add_verified_email()
        self.client.cookies.clear()
        page = self.client.get('/login/recovery')
        with patch('web.routes.authentication.send_password_reset') as send:
            response = self.client.post('/login/recovery', data={
                'preauth_token': form_token(page), 'login': 'reserve_login',
            })
            send.assert_called_once()
            token = send.call_args.args[1]
        self.assertIn('письмо со ссылкой отправлено', response.text)
        stored = queries.db(
            "SELECT token_hash FROM auth_email_tokens WHERE purpose = 'password_reset'",
        ).one()
        self.assertNotEqual(stored['token_hash'], token)

        reset_page = self.client.get('/login/recovery/reset', params={'token': token})
        self.assertEqual(reset_page.status_code, 200)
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
        self.create_password()
        self.add_verified_email()
        self.client.cookies.clear()
        with patch('web.routes.authentication.send_password_reset') as send:
            for login in ('reserve_login', 'unknown_login'):
                page = self.client.get('/login/recovery')
                response = self.client.post('/login/recovery', data={
                    'preauth_token': form_token(page), 'login': login,
                })
                self.assertIn('Если к логину привязан подтверждённый email', response.text)
            send.assert_called_once()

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
