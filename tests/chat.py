"""Exercise the chat API and AgentScope with an in-process DeepSeek substitute."""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import openai
from fastapi.testclient import TestClient

from server.app import ADMIN, app, devices, jobs
from server.enrollment import issue_ticket


class ChatTest(unittest.TestCase):
    def test_chat_requires_configuration(self):
        with patch.dict(os.environ, {'DEEPSEEK_API_KEY': ''}), TestClient(app) as client:
            response = client.post('/api/chat', headers={'Authorization': f'Bearer {ADMIN}'},
                                   json={'message': '你好'})
            self.assertEqual(response.status_code, 503)

    def test_follow_up_and_session_isolation(self):
        requests = []

        def respond(request):
            self.assertEqual(request.url.path, '/chat/completions')
            body = json.loads(request.content)
            self.assertEqual(body['model'], 'deepseek-flash')
            self.assertEqual(body['thinking'], {'type': 'disabled'})
            messages = [
                item for item in body['messages']
                if item['role'] != 'system' and not item['content'].startswith('<system-reminder>')
            ]
            requests.append(messages)
            if messages[-1]['content'] == 'simulate failure':
                return httpx.Response(500, json={'error': {'message': 'test failure'}})
            return httpx.Response(200, json={
                'id': 'test', 'object': 'chat.completion', 'created': 0, 'model': 'deepseek-flash',
                'choices': [{'index': 0, 'finish_reason': 'stop',
                             'message': {'role': 'assistant', 'content': '测试回复'}}],
            })

        real_client = openai.AsyncClient

        def mock_client(**kwargs):
            return real_client(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))

        headers = {'Authorization': f'Bearer {ADMIN}'}
        config = {'DEEPSEEK_API_KEY': 'test-key', 'DEEPSEEK_BASE_URL': 'https://model.test',
                  'DEEPSEEK_MODEL': 'deepseek-flash'}
        with patch.dict(os.environ, config), patch.object(openai, 'AsyncClient', mock_client), TestClient(app) as client:
            self.assertEqual(client.post('/api/chat', json={'message': '你好'}).status_code, 401)
            first = client.post('/api/chat', headers=headers, json={'message': '代号是青竹'})
            self.assertEqual(first.status_code, 200, first.text)
            session = first.json()['session_id']
            self.assertEqual(first.json()['reply'], '测试回复')
            failure = client.post('/api/chat', headers=headers,
                                  json={'session_id': session, 'message': 'simulate failure'})
            self.assertEqual(failure.status_code, 502)
            follow_up = client.post('/api/chat', headers=headers,
                                    json={'session_id': session, 'message': '代号是什么？'})
            self.assertEqual(follow_up.status_code, 200, follow_up.text)
            self.assertEqual(follow_up.json()['session_id'], session)
            new_session = client.post('/api/chat', headers=headers, json={'message': '代号是什么？'})
            self.assertEqual(new_session.status_code, 200, new_session.text)
            self.assertNotEqual(new_session.json()['session_id'], session)
            self.assertEqual([msg['content'] for msg in requests[-2]], ['代号是青竹', '测试回复', '代号是什么？'])
            self.assertEqual([msg['content'] for msg in requests[-1]], ['代号是什么？'])

    def test_ambiguous_or_wrong_device_call_never_queues(self):
        inventory = [
            {'id': 'mac-id', 'name': 'my-mac.local', 'os': 'darwin', 'online': True},
            {'id': 'linux-id', 'name': 'cloud-runner', 'os': 'linux', 'online': True},
        ]
        tool_results = []

        def respond(request):
            messages = json.loads(request.content)['messages']
            results = [message for message in messages if message['role'] == 'tool']
            if results:
                tool_results.append(json.loads(results[-1]['content']))
                finish = 'stop'
                message = {'role': 'assistant', 'content': '请明确指定设备'}
            else:
                finish = 'tool_calls'
                message = {'role': 'assistant', 'tool_calls': [{
                    'id': 'choose-wrong', 'type': 'function',
                    'function': {'name': 'run_diagnostic', 'arguments': json.dumps({
                        'device_id': 'linux-id', 'action': 'system'
                    })},
                }]}
            return httpx.Response(200, json={
                'id': 'test', 'object': 'chat.completion', 'created': 0, 'model': 'deepseek-flash',
                'choices': [{'index': 0, 'finish_reason': finish, 'message': message}],
            })

        real_client = openai.AsyncClient

        def mock_client(**kwargs):
            return real_client(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))

        with (
            patch.dict(os.environ, {'DEEPSEEK_API_KEY': 'test-key'}),
            patch.object(openai, 'AsyncClient', mock_client),
            patch('server.app.snapshot', return_value=inventory),
            patch('server.app.enqueue_diagnostic') as enqueue,
            TestClient(app) as client,
        ):
            headers = {'Authorization': f'Bearer {ADMIN}'}
            for message in ('查一下设备的系统版本', '只查询 Mac 的系统版本'):
                with self.subTest(message=message):
                    response = client.post('/api/chat', headers=headers, json={'message': message})
                    self.assertEqual(response.status_code, 200, response.text)
            enqueue.assert_not_called()
            self.assertEqual([result['status'] for result in tool_results], ['target_required'] * 2)

    def test_single_online_device_overrides_a_model_wrong_id(self):
        inventory = [
            {'id': 'mac-id', 'name': 'only-mac.local', 'os': 'darwin', 'online': True},
        ]

        def respond(request):
            messages = json.loads(request.content)['messages']
            if any(message['role'] == 'tool' for message in messages):
                finish = 'stop'
                message = {'role': 'assistant', 'content': '已完成'}
            else:
                finish = 'tool_calls'
                message = {'role': 'assistant', 'tool_calls': [{
                    'id': 'wrong-target', 'type': 'function',
                    'function': {'name': 'run_diagnostic', 'arguments': json.dumps({
                        'device_id': 'wrong-id', 'action': 'system'
                    })},
                }]}
            return httpx.Response(200, json={
                'id': 'test', 'object': 'chat.completion', 'created': 0, 'model': 'deepseek-flash',
                'choices': [{'index': 0, 'finish_reason': finish, 'message': message}],
            })

        real_client = openai.AsyncClient

        def mock_client(**kwargs):
            return real_client(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))

        diagnostic = AsyncMock(return_value=json.dumps({'status': 'ok', 'output': 'Darwin'}))
        with (
            patch.dict(os.environ, {'DEEPSEEK_API_KEY': 'test-key'}),
            patch.object(openai, 'AsyncClient', mock_client),
            patch('server.app.snapshot', return_value=inventory),
            patch('server.app.run_diagnostic', diagnostic),
            TestClient(app) as client,
        ):
            response = client.post('/api/chat', headers={'Authorization': f'Bearer {ADMIN}'},
                                   json={'message': '查看系统信息'})
            self.assertEqual(response.status_code, 200, response.text)
            diagnostic.assert_awaited_once_with('mac-id', 'system')

    def test_model_script_reaches_only_the_authorized_runner_and_output_returns_to_model(self):
        arguments = {'script': 'printf "generated-code\\n"'}
        results = []

        def respond(request):
            messages = json.loads(request.content)['messages']
            returned = [message for message in messages if message['role'] == 'tool']
            if returned:
                results.append(json.loads(returned[-1]['content']))
                finish = 'stop'
                message = {'role': 'assistant', 'content': '执行完成'}
            else:
                finish = 'tool_calls'
                message = {'role': 'assistant', 'tool_calls': [{
                    'id': 'code-call', 'type': 'function',
                    'function': {'name': 'run_code', 'arguments': json.dumps(arguments)},
                }]}
            return httpx.Response(200, json={
                'id': 'test', 'object': 'chat.completion', 'created': 0, 'model': 'deepseek-flash',
                'choices': [{'index': 0, 'finish_reason': finish, 'message': message}],
            })

        real_client = openai.AsyncClient

        def mock_client(**kwargs):
            return real_client(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))

        def auth(token):
            return {'Authorization': f'Bearer {token}'}

        self.addCleanup(jobs.clear)
        self.addCleanup(devices.clear)
        with (
            patch.dict(os.environ, {'DEEPSEEK_API_KEY': 'test-key'}),
            patch.object(openai, 'AsyncClient', mock_client),
            TestClient(app) as client,
            ThreadPoolExecutor(max_workers=1) as executor,
        ):
            def register(name, platform):
                response = client.post('/runner/register', headers=auth(issue_ticket()), json={
                    'name': name, 'os': platform, 'arch': 'arm64', 'transport': 'websocket',
                })
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()

            mac = register('code-mac', 'darwin')
            linux = register('code-linux', 'linux')
            arguments['device_id'] = mac['device_id']

            def chat(message):
                response = client.post('/api/chat', headers=auth(ADMIN), json={'message': message})
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()

            with (
                client.websocket_connect('/runner/ws', headers=auth(linux['device_token'])) as legacy,
                client.websocket_connect('/runner/ws', headers={
                    **auth(mac['device_token']), 'X-Runner-Code-Mode': 'full_review',
                }) as runner,
            ):
                self.assertEqual(legacy.receive_json(), {'type': 'ready'})
                self.assertEqual(runner.receive_json(), {'type': 'ready'})
                chat('写个脚本运行一下')
                self.assertEqual(results[-1]['status'], 'target_required')
                arguments['device_id'] = linux['device_id']
                chat('在 code-linux 写个脚本')
                self.assertEqual(results[-1]['status'], 'code_disabled')
                self.assertFalse(jobs)

                arguments['device_id'] = mac['device_id']
                chat_result = executor.submit(chat, '在 code-mac 写个脚本')
                job = runner.receive_json()
                self.assertEqual(job['type'], 'job')
                self.assertEqual(job['action'], 'code')
                self.assertEqual(job['script'], arguments['script'])
                runner.send_json({'type': 'started', 'job_id': job['job_id']})
                runner.send_json({
                    'type': 'result', 'job_id': job['job_id'], 'status': 'ok', 'output': 'generated-code',
                })
                self.assertEqual(chat_result.result(timeout=5)['reply'], '执行完成')
                self.assertEqual(results[-1]['output'], 'generated-code')
                self.assertNotIn('script', client.get(f"/api/jobs/{job['job_id']}", headers=auth(ADMIN)).json())
                runner.close()
                legacy.close()
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    if all(not d['online'] for d in client.get('/api/devices', headers=auth(ADMIN)).json()):
                        break
                    time.sleep(0.01)
                else:
                    self.fail('Runner sockets did not disconnect')
