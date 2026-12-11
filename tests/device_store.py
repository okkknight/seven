import json
import tempfile
import time
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

server = import_module('server.app')


class DeviceStoreTest(unittest.TestCase):
    def test_device_reconnects_after_server_state_is_recreated(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Path(directory) / 'devices.json'
            headers = {'Authorization': 'Bearer ' + server.ADMIN}
            initial = {'name': 'example-mac', 'os': 'darwin', 'arch': 'arm64',
                       'transport': 'websocket', 'reusable': True}
            ticket = server.issue_ticket()
            registration_headers = {'Authorization': f'Bearer {ticket}'}
            with patch.multiple(server, DEVICE_STORE=store, devices={}):
                with TestClient(server.app) as client:
                    registration = client.post('/runner/register', json=initial,
                                               headers=registration_headers)
                    self.assertEqual(registration.status_code, 200, registration.text)
                    device = registration.json()
            self.assertNotIn(device['device_token'], store.read_text())
            self.assertEqual(store.stat().st_mode & 0o077, 0)
            with patch.multiple(server, DEVICE_STORE=store, devices={}):
                with TestClient(server.app) as client:
                    listed = client.get('/api/devices', headers=headers).json()
                    self.assertEqual([(row['id'], row['online']) for row in listed], [(device['device_id'], False)])
                    with client.websocket_connect('/runner/ws', headers={
                        'Authorization': 'Bearer ' + device['device_token']
                    }) as runner:
                        self.assertEqual(runner.receive_json(), {'type': 'ready'})
                        listed = client.get('/api/devices', headers=headers).json()
                        self.assertEqual([(row['id'], row['online']) for row in listed], [(device['device_id'], True)])
                        runner.close()
                        deadline = time.monotonic() + 2
                        while time.monotonic() < deadline:
                            listed = client.get('/api/devices', headers=headers).json()
                            if not listed[0]['online']:
                                break
                            time.sleep(0.02)
                        self.assertFalse(listed[0]['online'])
                    second = client.post('/runner/register', json=initial, headers=registration_headers)
                    self.assertEqual(second.status_code, 200)
                    self.assertNotEqual(second.json()['device_id'], device['device_id'])
                    self.assertEqual(len(json.loads(store.read_text())), 2)
