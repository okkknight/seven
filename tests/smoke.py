"""Run from the repository root with uv run python tests/smoke.py."""

import hashlib
import io
import json
import os
import platform
import queue
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import uvicorn
from websockets.exceptions import ConnectionClosedError, InvalidStatus
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[1]


class TestClock:
    offset = 0

    def monotonic(self):
        return time.monotonic() + self.offset


def auth(token):
    return {'Authorization': f'Bearer {token}'}


def wait_for_snapshot(ws, description, predicate):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        try:
            snapshot = json.loads(ws.recv(timeout=max(0, end - time.monotonic())))
        except TimeoutError:
            break
        if match := predicate(snapshot):
            return match
    raise AssertionError(f'Timed out waiting for {description}')


def run_checks(client, url, token, os_name, arch, clock, directory):
    download_path = f'/api/download/{os_name}/{arch}'
    device_info = {'name': 'test-device', 'os': os_name, 'arch': arch}

    def download():
        response = client.get(download_path)
        response.raise_for_status()
        assert response.headers['content-type'] == 'application/zip'
        return zipfile.ZipFile(io.BytesIO(response.content))

    def register(ticket):
        return client.post('/runner/register', headers=auth(ticket), json=device_info)

    home = client.get('/')
    assert home.status_code == 200
    assert f'<base href="{url}/">' in home.text
    assert client.get('/api/devices', headers=auth('wrong-web-token')).status_code == 401
    assert client.get('/api/runner-builds', headers=auth('wrong-web-token')).status_code == 401
    response = client.get('/api/runner-builds')
    response.raise_for_status()
    assert response.json() == [{
        'platform': os_name, 'arch': arch, 'format': 'zip', 'minimum_version': '12.0' if os_name == 'darwin' else None
    }]
    assert client.get('/api/download/windows/arm64').status_code == 404
    print('PASS: Runner catalog lists only downloadable builds')
    assert register('wrong-registration-ticket').status_code == 401
    assert client.post('/runner/heartbeat', headers=auth('wrong-device-token')).status_code == 401
    print('PASS: wrong web, enrollment, and device credentials rejected')

    runner_ws = url.replace('http://', 'ws://', 1) + '/runner/ws'
    try:
        with connect(runner_ws, additional_headers=auth('wrong-device-token'), open_timeout=5):
            raise AssertionError('Invalid Runner token accepted')
    except InvalidStatus as error:
        assert error.response.status_code == 403
    print('PASS: WebSocket upgrade rejects invalid device credentials')

    with download() as package:
        package.extractall(directory)
    config = json.loads((directory / 'runner.json').read_text())
    assert config['base_url'] == url
    binary = directory / 'runner'
    binary.chmod(0o755)

    manual_env = {**os.environ, 'PERSONALAGENT_CONFIRM_DIAGNOSTICS': '1', 'HOME': str(directory)}
    manual_env.pop('DEEPSEEK_API_KEY', None)
    with connect(url.replace('http://', 'ws://', 1) + '/ws',
                 additional_headers=auth(token), open_timeout=5) as ws:
        with subprocess.Popen([str(binary)], cwd=directory, stdin=subprocess.PIPE, text=True,
                              env=manual_env) as runner:
            try:
                device = wait_for_snapshot(
                    ws, 'Runner online', lambda data: next(
                        (device for device in data['devices'] if device['online']), None
                    )
                )
                assert device['os'] == os_name and device['arch'] == arch, device
                assert len(client.get('/api/devices').json()) == 1
                print(f'PASS: browser download endpoint, {os_name}/{arch} Runner auto-enrollment and WebSocket online update')

                clock.offset = 24 * 60 * 60
                try:
                    other_device = register(config['enroll_token'])
                    other_device.raise_for_status()
                finally:
                    clock.offset = 0
                print('PASS: already-used enrollment credential can register again after a simulated day')
                other_token = other_device.json()['device_token']

                def submit(message, **options):
                    response = client.post('/api/task', json={
                        'device_id': device['id'], 'message': message, **options
                    })
                    response.raise_for_status()
                    return response.json()['id']

                def wait_for_job(job_id, status):
                    return wait_for_snapshot(
                        ws, f'job {status}', lambda data: next(
                            (job for job in data['jobs'] if job['id'] == job_id and job['status'] == status), None
                        )
                    )

                job_id = submit('查看系统版本')
                wait_for_job(job_id, 'awaiting_local_confirmation')
                wrong_device_result = client.post(
                    '/runner/result', headers=auth(other_token),
                    json={'job_id': job_id, 'status': 'ok', 'output': 'wrong device'}
                )
                assert wrong_device_result.status_code == 404
                assert client.get(f'/api/jobs/{job_id}').json()['status'] == 'awaiting_local_confirmation'
                runner.stdin.write('y\n')
                runner.stdin.flush()
                job = wait_for_job(job_id, 'ok')
                expected = subprocess.check_output(['uname', '-srm'], text=True).strip()
                assert job['output'].strip() == expected, job
                print(f'PASS: wrong device cannot submit result, local approval, WebSocket result: {expected}')

                job_id = submit('disk')
                wait_for_job(job_id, 'awaiting_local_confirmation')
                runner.stdin.write('n\n')
                runner.stdin.flush()
                job = wait_for_job(job_id, 'denied')
                assert job['output'] == 'Declined or unsupported action', job
                response = client.post('/api/task', json={'device_id': device['id'], 'message': 'arbitrary operation'})
                assert response.status_code == 400
                print('PASS: local denial returned over WebSocket and unsupported request rejected')

                if device['transport'] == 'websocket':
                    timed = submit('system', timeout_seconds=5)
                    wait_for_job(timed, 'awaiting_local_confirmation')
                    wait_for_job(timed, 'timed_out')
                    cancelled = submit('disk')
                    wait_for_job(cancelled, 'awaiting_local_confirmation')
                    client.post(f'/api/jobs/{cancelled}/cancel').raise_for_status()
                    wait_for_job(cancelled, 'cancelled')
                    follow_up = submit('hostname')
                    wait_for_job(follow_up, 'awaiting_local_confirmation')
                    runner.stdin.write('y\n')
                    runner.stdin.flush()
                    assert wait_for_job(follow_up, 'ok')['output'].strip() == socket.gethostname()
                    print('PASS: WebSocket deadline, explicit cancellation, and a fresh confirmation afterward')

                    with download() as package:
                        ticket = json.loads(package.read('runner.json'))['enroll_token']
                    registered = client.post('/runner/register', headers=auth(ticket), json={
                        **device_info, 'transport': 'websocket'
                    })
                    registered.raise_for_status()
                    websocket_headers = auth(registered.json()['device_token'])
                    with connect(runner_ws, additional_headers=websocket_headers, open_timeout=5) as first:
                        assert json.loads(first.recv(timeout=5)) == {'type': 'ready'}
                        with connect(runner_ws, additional_headers=websocket_headers, open_timeout=5) as duplicate:
                            try:
                                duplicate.recv(timeout=5)
                                raise AssertionError('Duplicate socket was accepted')
                            except ConnectionClosedError as error:
                                assert error.rcvd.code == 1013
                        first.send(json.dumps({'type': 'heartbeat'}))
                        assert json.loads(first.recv(timeout=5)) == {'type': 'heartbeat'}
                        progress = client.post('/api/task', json={
                            'device_id': registered.json()['device_id'], 'message': 'system'
                        })
                        progress.raise_for_status()
                        progress_id = progress.json()['id']
                        assert json.loads(first.recv(timeout=5))['job_id'] == progress_id
                        first.send(json.dumps({'type': 'started', 'job_id': progress_id}))
                        wait_for_job(progress_id, 'running')
                        first.send(json.dumps({
                            'type': 'result', 'job_id': progress_id, 'status': 'ok', 'output': 'fixture'
                        }))
                        assert wait_for_job(progress_id, 'ok')['output'] == 'fixture'
                    print('PASS: duplicate WebSocket rejected; browser receives running and final states')

                runner.send_signal(signal.SIGINT)
                assert runner.wait(timeout=5) == 0
                wait_for_snapshot(
                    ws, 'Runner offline', lambda data: next(
                        (entry for entry in data['devices'] if entry['id'] == device['id'] and not entry['online']), None
                    )
                )
                print('PASS: Runner exits and WebSocket shows device offline')
            finally:
                if runner.poll() is None:
                    runner.kill()

        saved = json.loads((directory / 'runner.json').read_text())
        if 'device_token' in saved:
            assert saved['device_id'] == device['id'] and 'enroll_token' not in saved
            assert (directory / 'runner.json').stat().st_mode & 0o077 == 0
            stored = json.loads((directory.parent / 'devices.json').read_text())
            assert len(stored) == 1 and stored[0]['id'] == device['id']
            assert stored[0]['token_hash'] == hashlib.sha256(saved['device_token'].encode()).hexdigest()
            assert 'device_token' not in stored[0]
            before = {item['id'] for item in client.get('/api/devices').json()}
            with subprocess.Popen([str(binary)], cwd=directory, stdin=subprocess.PIPE, text=True, env=manual_env) as restarted:
                try:
                    wait_for_snapshot(ws, 'original Runner online after restart', lambda data: next(
                        (entry for entry in data['devices'] if entry['id'] == device['id'] and entry['online']), None
                    ))
                    assert {item['id'] for item in client.get('/api/devices').json()} == before
                    job_id = submit('system')
                    wait_for_job(job_id, 'awaiting_local_confirmation')
                    restarted.stdin.write('y\n')
                    restarted.stdin.flush()
                    assert wait_for_job(job_id, 'ok')['output'].strip() == expected
                    restarted.send_signal(signal.SIGINT)
                    assert restarted.wait(timeout=5) == 0
                finally:
                    if restarted.poll() is None:
                        restarted.kill()
            print('PASS: same package restarts with matching device ID, private credentials, and a fresh task')

    # Publish a final state change so the v0.1 WebSocket send loop observes closure.
    response = client.post('/runner/disconnect', headers=auth(other_token))
    assert response.status_code == 204


def run_code_checks(client, url, token, directory):
    env = {**os.environ, 'HOME': str(directory.parent)}
    env.pop('PERSONALAGENT_CONFIRM_DIAGNOSTICS', None)
    env.pop('DEEPSEEK_API_KEY', None)
    ws_url = url.replace('http://', 'ws://', 1) + '/ws'
    binary = str(directory / 'runner')

    def device_in_mode(ws, mode):
        return wait_for_snapshot(ws, 'Runner mode '+mode, lambda data: next(
            (d for d in data['devices'] if d['online'] and d['code_mode'] == mode), None,
        ))

    def send_chat(message):
        return client.post('/api/chat', timeout=120, json={'message': message}).raise_for_status().json()['reply']

    def stop(runner):
        if runner.poll() is None:
            runner.send_signal(signal.SIGINT)
            runner.wait(timeout=10)

    with (
        connect(ws_url, additional_headers=auth(token)) as ws,
        subprocess.Popen([binary], cwd=directory, stdin=subprocess.DEVNULL, env=env) as runner,
    ):
        try:
            device = device_in_mode(ws, 'workspace')
            diagnostic = client.post('/api/task', json={'device_id': device['id'], 'message': 'system'})
            job_id = diagnostic.raise_for_status().json()['id']
            wait_for_snapshot(ws, 'automatic diagnostic', lambda data: any(
                j['id'] == job_id and j['status'] == 'ok' for j in data['jobs']
            ))
            print('PASS: automatic diagnostics with no stdin')
            if not os.getenv('DEEPSEEK_API_KEY'):
                print('SKIP: no DEEPSEEK_API_KEY for the real-model code smoke')
                return
            marker = 'workspace-' + secrets.token_hex(4)
            reply = send_chat(
                f'请在 {device["name"]} 的当前工作区实际调用 run_code。临时创建 verify.awk，'
                '用 AWK 代码验证 21 乘以 2 等于 42，然后运行这个文件。必须在当前工作目录保留 verify.awk 供后续任务使用，禁止删除这个文件。'
                f'实际通过后输出 {marker} 和 42。本轮最终回复必须逐字包含“{marker} 42”，'
                '不要只描述任务完成。使用 awk，不用 Python。'
            )
            job = wait_for_snapshot(ws, 'workspace result', lambda data: next(
                (j for j in data['jobs'] if j['action'] == 'code' and j['status'] == 'ok'
                 and marker in j['output']), None,
            ))
            assert job['device_id'] == device['id'] and '42' in job['output'], job
            assert marker in reply and '42' in reply, reply
            assert (directory.parent / '.seven/verify.awk').is_file()
            print(f'PASS: DeepSeek generated code, workspace file persisted, result {marker} 42')
        finally:
            stop(runner)

    with (
        connect(ws_url, additional_headers=auth(token)) as ws,
        subprocess.Popen([binary, '--full-access'], cwd=directory, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True, env={**env, 'PERSONALAGENT_GUI': '1'}) as runner,
        ThreadPoolExecutor(max_workers=1) as requests,
    ):
        try:
            device = device_in_mode(ws, 'full_review')
            events = queue.Queue()

            def capture():
                for line in runner.stdout:
                    if line.startswith('RUNNER_UI '):
                        events.put(json.loads(line[len('RUNNER_UI '):]))

            threading.Thread(target=capture, daemon=True).start()
            for allow in (False, True):
                marker = 'reviewed-' + secrets.token_hex(4)
                outside = directory.parent / marker
                future = requests.submit(send_chat,
                    f'在 {device["name"]} 调用 run_code，写一个简单脚本，向测试文件 {outside} 写入 {marker}，'
                    f'再读取该文件并打印内容。最终说明成功或被拒绝。仅调用一次，不重试。')
                while True:
                    event = events.get(timeout=45)
                    if event['type'] == 'confirm_code':
                        break
                nonce, cwd, script = event['value'].split('\n', 2)
                assert cwd.endswith('/.seven') and str(outside) in script and marker in script, script
                assert not outside.exists()
                wait_for_snapshot(ws, 'waiting for script approval', lambda data: any(
                    j['action'] == 'code' and j['status'] == 'awaiting_local_confirmation' for j in data['jobs']
                ))
                runner.stdin.write(('approve ' if allow else 'deny ') + nonce + '\n')
                runner.stdin.flush()
                reply = future.result(timeout=70)
                if allow:
                    assert marker in reply and outside.read_text().strip() == marker, reply
                else:
                    assert not outside.exists(), 'rejected script ran'
                print(f'PASS: full access script {"ran after approval" if allow else "was declined without writing"}')
        finally:
            stop(runner)

    with (
        connect(ws_url, additional_headers=auth(token)) as ws,
        subprocess.Popen(
            [binary, '--full-access', '--auto-approve-full'], cwd=directory,
            stdin=subprocess.DEVNULL, env=env,
        ) as runner,
    ):
        try:
            device = wait_for_snapshot(ws, 'auto-approved full mode', lambda data: next(
                (d for d in data['devices'] if d['online'] and d['code_mode'] == 'full_review'
                 and d['code_auto_approve']), None,
            ))
            marker = 'automatic-review-' + secrets.token_hex(4)
            outside = directory.parent / marker
            reply = send_chat(
                f'在 {device["name"]} 调用 run_code，向 {outside} 写入 {marker}，读取并打印。'
                '只调用一次，不重试。最终回复原样包含读取结果。'
            )
            job = wait_for_snapshot(ws, 'automatic full-access result', lambda data: next(
                (j for j in data['jobs'] if j['action'] == 'code' and j['status'] == 'ok'
                 and marker in j['output']), None,
            ))
            assert job['device_id'] == device['id']
            assert outside.read_text().strip() == marker
            assert marker in reply, reply
            outside.unlink()
            print('PASS: full access auto-approval ran without stdin or a pending confirmation')
        finally:
            stop(runner)


def main():
    os_name = platform.system().lower()
    arch = {'x86_64': 'amd64', 'arm64': 'arm64', 'aarch64': 'arm64'}.get(platform.machine())
    if os_name not in ('darwin', 'linux') or arch is None:
        raise SystemExit('Smoke test requires macOS or Linux on amd64 or arm64')

    with tempfile.TemporaryDirectory() as temp, socket.socket() as listener:
        directory = Path(temp)
        dist = directory / 'dist'
        dist.mkdir()
        binary = dist / f'runner-{os_name}-{arch}'
        existing = ROOT / 'dist' / binary.name
        fixture = os.getenv('SMOKE_RUNNER')
        if fixture:
            binary.symlink_to(Path(fixture).resolve(strict=True))
        elif os_name == 'linux' and existing.is_file() and not os.getenv('PERSONALAGENT_TEST_NATIVE_CODE'):
            binary.symlink_to(existing)
        else:
            subprocess.run(['go', 'build', '-trimpath', '-o', str(binary), '.'], cwd=ROOT / 'runner', check=True)
        (directory / 'server').symlink_to(ROOT / 'server', target_is_directory=True)

        listener.bind(('127.0.0.1', 0))
        url = f'http://127.0.0.1:{listener.getsockname()[1]}'
        token = secrets.token_urlsafe(24)
        os.environ.update(AGENT_WEB_TOKEN=token, AGENT_PUBLIC_URL=url, AGENT_DEVICE_STORE=str(directory / 'devices.json'))
        os.environ.pop('AGENT_API_KEY', None)
        sys.path.insert(0, str(ROOT))
        from server import app

        clock = TestClock()
        app.ROOT = directory
        app.time = clock
        server = uvicorn.Server(uvicorn.Config(app.app, log_level='warning', timeout_graceful_shutdown=16))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
        thread.start()
        try:
            with httpx.Client(base_url=url, headers=auth(token), timeout=5, trust_env=False) as client:
                end = time.monotonic() + 10
                while not server.started and thread.is_alive() and time.monotonic() < end:
                    time.sleep(0.05)
                assert server.started, 'Test server failed to start'
                extracted = directory / 'download'
                extracted.mkdir()
                run_checks(client, url, token, os_name, arch, clock, extracted)
                if os.getenv('PERSONALAGENT_TEST_NATIVE_CODE') == '1':
                    run_code_checks(client, url, token, extracted)
        finally:
            server.should_exit = True
            # A disconnected Runner may still have a 15-second poll in flight.
            thread.join(timeout=20)
            assert not thread.is_alive(), 'Test server failed to stop'


if __name__ == '__main__':
    main()
