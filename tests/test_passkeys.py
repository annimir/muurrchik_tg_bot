import re
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from webauthn.helpers import bytes_to_base64url

from tests.postgres_support import TEST_POSTGRES_DSN, PostgresTestCase, queries


@unittest.skipUnless(TEST_POSTGRES_DSN, 'Требуется TEST_POSTGRES_DSN')
class PasskeyIntegrationTests(PostgresTestCase):
    def setUp(self):
        super().setUp()
        from web.app import create_app
        from web.auth import SESSION_COOKIE, create_admin_session

        self.user = queries.ensure_user(100, 'player')
        token, self.csrf = create_admin_session(100)
        self.client = TestClient(create_app())
        self.client.cookies.set(SESSION_COOKIE, token)

    def tearDown(self):
        self.client.close()

    def register_passkey(self):
        credential_id = bytes_to_base64url(b'credential-1')
        options = self.client.post(
            '/account/security/passkeys/register/options',
            headers={'X-CSRF-Token': self.csrf},
        )
        self.assertEqual(options.status_code, 200, options.text)
        payload = options.json()
        self.assertEqual(payload['publicKey']['authenticatorSelection']['residentKey'], 'required')
        self.assertEqual(payload['publicKey']['authenticatorSelection']['userVerification'], 'required')
        verification = SimpleNamespace(
            credential_id=b'credential-1', credential_public_key=b'public-key',
            sign_count=0, credential_backed_up=True,
        )
        with patch(
            'web.routes.passkeys.webauthn.verify_registration_response', return_value=verification,
        ) as verify:
            response = self.client.post(
                '/account/security/passkeys/register/verify',
                headers={'X-CSRF-Token': self.csrf},
                json={'state': payload['state'], 'credential': {'id': credential_id}, 'nickname': 'Телефон'},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(verify.call_args.kwargs['require_user_verification'])
        replay = self.client.post(
            '/account/security/passkeys/register/verify',
            headers={'X-CSRF-Token': self.csrf},
            json={'state': payload['state'], 'credential': {'id': credential_id}},
        )
        self.assertEqual(replay.status_code, 400)
        return credential_id

    def test_registration_is_bound_to_user_and_challenge_is_single_use(self):
        credential_id = self.register_passkey()
        stored = queries.db('SELECT * FROM auth_passkey_credentials').one()
        self.assertEqual(stored['user_id'], self.user['id'])
        self.assertEqual(stored['credential_id'], credential_id)
        self.assertTrue(stored['backed_up'])
        self.assertIn('Телефон', self.client.get('/account/security').text)
        denied = self.client.post('/account/security/passkeys/register/options')
        self.assertEqual(denied.status_code, 403)

    def test_passkey_login_creates_persistent_session_and_updates_counter(self):
        credential_id = self.register_passkey()
        self.client.cookies.clear()
        page = self.client.get('/login?next=/account')
        preauth_token = re.search(r'name="preauth_token" value="([^"]+)"', page.text).group(1)
        preauth_cookie = self.client.cookies.get('paimon_login_csrf')
        common = {'preauth_token': preauth_token, 'next': '/account', 'admin_only': False}
        options = self.client.post('/login/passkey/options', json=common)
        self.assertEqual(options.status_code, 200, options.text)
        self.assertEqual(options.json()['publicKey']['allowCredentials'], [])
        self.assertEqual(options.json()['publicKey']['userVerification'], 'required')
        with patch(
            'web.routes.passkeys.webauthn.verify_authentication_response',
            return_value=SimpleNamespace(new_sign_count=7),
        ) as verify:
            response = self.client.post('/login/passkey/verify', json={
                **common, 'state': options.json()['state'], 'credential': {'id': credential_id},
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['redirect'], '/account')
        self.assertTrue(verify.call_args.kwargs['require_user_verification'])
        self.assertIn('Max-Age=34560000', response.headers['set-cookie'])
        self.assertEqual(self.client.get('/account').status_code, 200)
        stored = queries.db('SELECT sign_count FROM auth_passkey_credentials').one()
        self.assertEqual(stored['sign_count'], 7)
        session = queries.db(
            'SELECT auth_method FROM auth_sessions ORDER BY id DESC LIMIT 1',
        ).one()
        self.assertEqual(session['auth_method'], 'passkey')
        self.client.cookies.set('paimon_login_csrf', preauth_cookie)
        replay = self.client.post('/login/passkey/verify', json={
            **common, 'state': options.json()['state'], 'credential': {'id': credential_id},
        })
        self.assertEqual(replay.status_code, 400)

    def test_api_session_serializes_passkey_dates(self):
        self.register_passkey()

        response = self.client.get('/api/auth/session')

        self.assertEqual(response.status_code, 200, response.text)
        passkey = response.json()['methods']['passkeys'][0]
        self.assertIsInstance(passkey['createdAt'], str)
        self.assertIsNone(passkey['lastUsedAt'])
        self.assertNotIn('tg_id', response.text)

    def test_user_deletes_only_own_passkey(self):
        credential_id = self.register_passkey()
        other = queries.ensure_user(200, 'other')
        from web.auth import create_admin_session

        other_client = TestClient(self.client.app)
        token, csrf = create_admin_session(200)
        other_client.cookies.set('paimon_admin_session', token)
        denied = other_client.post(
            '/account/security/passkeys/delete', headers={'X-CSRF-Token': csrf},
            json={'credential_id': credential_id},
        )
        self.assertEqual(denied.status_code, 404)
        other_client.close()
        deleted = self.client.post(
            '/account/security/passkeys/delete', headers={'X-CSRF-Token': self.csrf},
            json={'credential_id': credential_id},
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertIsNotNone(other)
        self.assertEqual(deleted.json()['passkeys'], [])
