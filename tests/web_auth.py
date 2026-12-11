import json
import secrets
import unittest
from collections import deque
from unittest.mock import patch

from fastapi.testclient import TestClient

from server import web_auth
from server.app import app


class WebAuthTest(unittest.TestCase):
    def test_password_session_and_origin_checks(self):
        salt = secrets.token_bytes(16)
        password = 'test password for Personal Agent'
        origin = 'https://agent.example.test'
        headers = {'Origin': origin}

        with (
            patch.multiple(
                web_auth, LOGIN_USER='owner', LOCAL=False, ADMIN='', ORIGIN=origin,
                PASSWORD_RECORD=(salt, web_auth.password_digest(password, salt)),
                login_attempts=deque(), sessions={},
            ),
            TestClient(app, base_url=origin, follow_redirects=False) as client,
        ):
            self.assertEqual(client.get('/api/devices').status_code, 401)
            self.assertEqual(client.get('/auth/callback').status_code, 404)
            self.assertEqual(client.get('/api/session').json(), {'signed_in': False, 'login_available': True})
            credentials = {'username': 'owner', 'password': password}
            self.assertEqual(client.post('/auth/login', json=credentials).status_code, 403)
            self.assertEqual(client.post('/auth/login', headers=headers,
                                         json={**credentials, 'username': 'another'}).status_code, 401)
            self.assertEqual(client.post('/auth/login', headers=headers,
                                         json={**credentials, 'password': 'wrong password'}).status_code, 401)
            signed_in = client.post('/auth/login', headers=headers, json=credentials)
            self.assertEqual(signed_in.status_code, 204, signed_in.text)
            self.assertIn('HttpOnly', signed_in.headers['set-cookie'])
            self.assertEqual(client.get('/api/devices').status_code, 200)
            self.assertEqual(client.post('/api/task', headers={'Origin': 'https://other.test'},
                                         json={'device_id': 'unknown', 'message': 'system'}).status_code, 403)
            with client.websocket_connect('/ws', headers={
                'Origin': origin, 'Cookie': f'{web_auth.SESSION}={client.cookies[web_auth.SESSION]}'
            }) as ws:
                self.assertIn('devices', json.loads(ws.receive_text()))
            self.assertEqual(client.post('/auth/logout', headers=headers).status_code, 204)
            self.assertEqual(client.get('/api/devices').status_code, 401)

    def test_login_rate_limit(self):
        origin = 'https://agent.example.test'
        with (
            patch.multiple(web_auth, LOCAL=False, ORIGIN=origin, LOGIN_USER='owner',
                           PASSWORD_RECORD=(b'salt', b'expected'), LOGIN_LIMIT=1, login_attempts=deque()),
            patch.object(web_auth, 'password_digest', return_value=b'not the password') as digest,
            TestClient(app, base_url=origin) as client,
        ):
            body = {'username': 'owner', 'password': 'wrong'}
            self.assertEqual(client.post('/auth/login', headers={'Origin': origin}, json=body).status_code, 401)
            response = client.post('/auth/login', headers={'Origin': origin}, json=body)
            self.assertEqual(response.status_code, 429)
            self.assertIn('retry-after', response.headers)
            digest.assert_called_once()

    def test_loopback_browser_gets_session_without_input(self):
        with (
            patch.multiple(web_auth, LOCAL=True, PASSWORD_RECORD=None, ADMIN=''),
            TestClient(app, base_url='http://127.0.0.1:8000',
                       client=('127.0.0.1', 40000)) as client,
        ):
            self.assertEqual(client.get('/api/devices').status_code, 401)
            session = client.get('/api/session', headers={'Sec-Fetch-Site': 'same-origin'})
            self.assertEqual(session.json(), {'signed_in': True, 'login_available': False})
            self.assertEqual(client.get('/api/devices').status_code, 200)
