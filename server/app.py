import asyncio
import hashlib
import hmac
import html
import io
import json
import logging
import os
import re
import secrets
import time
import unicodedata
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.tool import FunctionTool, Toolkit
from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.websockets import WebSocketState
from pydantic import BaseModel, Field, ValidationError

from .chat import ChatReply, ChatRequest, chat, chat_lifespan
from .device_store import DeviceRecord, read_devices, write_devices
from .enrollment import issue_ticket, valid_ticket
from .web_auth import ADMIN, BASE, admin, routes as web_auth_routes, websocket_allowed

ROOT = Path(__file__).resolve().parents[1]
logger = logging.getLogger('uvicorn.error')
CODE_ACTION = 'code'
MAX_SCRIPT_BYTES = 16 * 1024
ACTIONS = {'hostname': '设备名称', 'system': '操作系统信息', 'time': '系统时间', 'disk': '磁盘使用情况'}
devices = {}
jobs = {}

device_store_setting = os.getenv('AGENT_DEVICE_STORE', '').strip()
DEVICE_STORE = Path(device_store_setting) if device_store_setting else None


def device_session(record: DeviceRecord, transport: str, reusable: bool):
    return {
        **record.model_dump(),
        'reusable': reusable,
        'transport': transport,
        'active': True,
        'seen': time.monotonic(),
        'connected': False,
        'queue': asyncio.Queue(),
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    if DEVICE_STORE is not None:
        for record in read_devices(DEVICE_STORE):
            devices[record.id] = device_session(record, 'websocket', True)
    async with chat_lifespan(app):
        yield


app = FastAPI(title='Personal Agent Runner MVP', lifespan=lifespan)
app.include_router(web_auth_routes)


def token_from(value: str):
    return value[7:] if value.startswith('Bearer ') else ''


def find_runner(authorization):
    token = token_from(authorization)
    if not token:
        return None
    digest = hashlib.sha256(token.encode()).hexdigest()
    return next(
        (d for d in devices.values() if d['active'] and hmac.compare_digest(d['token_hash'], digest)),
        None,
    )


async def runner(authorization: str = Header(default='')):
    d = find_runner(authorization)
    if not d:
        raise HTTPException(401, 'Invalid device session')
    return d


async def polling_runner(d=Depends(runner)):
    if d['transport'] != 'poll':
        raise HTTPException(409, 'Device uses WebSocket')
    d['seen'] = time.monotonic()
    return d


def online(d):
    if d['transport'] == 'websocket':
        return d['active'] and d['connected']
    return d['active'] and time.monotonic() - d['seen'] < 35


def snapshot():
    return [{
        'id': d['id'], 'name': d['name'], 'os': d['os'], 'arch': d['arch'],
        'online': online(d), 'transport': d['transport'],
        'code_mode': d.get('code_mode'),
        'code_auto_approve': d.get('code_auto_approve', False),
        'auto_diagnostics': d.get('auto_diagnostics', False),
    } for d in devices.values()]


def public_job(j):
    return {k: v for k, v in j.items() if k not in ('done', 'deadline', 'script')}


class DeviceInfo(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    os: str = Field(max_length=32)
    arch: str = Field(max_length=32)
    transport: Literal['poll', 'websocket'] = 'poll'
    reusable: bool = False


RunnerPlatform = Literal['darwin', 'linux', 'windows']
RunnerArch = Literal['amd64', 'arm64']
MACOS_MIN_VERSION = '12.0'


def runner_binary(platform: RunnerPlatform, arch: RunnerArch):
    suffix = '.exe' if platform == 'windows' else ''
    return ROOT / 'dist' / f'runner-{platform}-{arch}{suffix}'


def runner_package(platform: RunnerPlatform, arch: RunnerArch):
    if platform == 'darwin':
        image = ROOT / 'dist' / f'runner-darwin-{arch}.dmg'
        if image.is_file():
            return image, 'dmg'
    return runner_binary(platform, arch), 'zip'


@app.get('/api/runner-builds', dependencies=[Depends(admin)])
async def runner_builds():
    builds = []
    for platform in ('darwin', 'linux', 'windows'):
        for arch in ('amd64', 'arm64'):
            artifact, kind = runner_package(platform, arch)
            if artifact.is_file():
                builds.append({
                    'platform': platform, 'arch': arch, 'format': kind,
                    'minimum_version': MACOS_MIN_VERSION if platform == 'darwin' else None,
                })
    return builds


class Task(BaseModel):
    device_id: str
    message: str = Field(min_length=1, max_length=4000)
    timeout_seconds: int = Field(default=90, ge=5, le=90)


class Result(BaseModel):
    job_id: str
    status: Literal['ok', 'error', 'denied']
    output: str = Field(max_length=65536)


@app.get('/')
async def home():
    document = (ROOT / 'server/static/index.html').read_text()
    base = html.escape(BASE.rstrip('/') + '/', quote=True)
    return HTMLResponse(document.replace('<head>', f'<head><base href="{base}">', 1))


@app.get('/api/devices', dependencies=[Depends(admin)])
async def devices_api():
    return snapshot()


@app.get('/api/download/{platform}/{arch}', dependencies=[Depends(admin)])
async def download(platform: RunnerPlatform, arch: RunnerArch, format: Literal['zip', 'dmg'] | None = None):
    artifact, kind = runner_package(platform, arch)
    if format == 'zip':
        artifact, kind = runner_binary(platform, arch), 'zip'
    if not artifact.is_file() or (format and format != kind):
        raise HTTPException(404, '该平台暂未提供这个格式的 Runner 安装包')
    if kind == 'dmg':
        return FileResponse(artifact, media_type='application/x-apple-diskimage',
                            filename=f'runner-darwin-{arch}.dmg', headers={'Cache-Control': 'no-store'})
    binary = artifact
    suffix = binary.suffix
    ticket = issue_ticket()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(binary, f'runner{suffix}')
        notice = ROOT / 'THIRD_PARTY_LICENSES.txt'
        if notice.is_file():
            z.write(notice, notice.name)
        z.writestr('runner.json', json.dumps({'base_url': BASE, 'enroll_token': ticket}))
        z.writestr('README.txt', 'Extract both files to one directory. Open a terminal there and run ./runner (macOS/Linux) or .\\runner.exe (Windows). Diagnostics run automatically on current Runners. Ctrl+C disconnects. The registration credential in this archive can be reused and does not expire. After the first registration, leave runner.json beside the executable and run it again to reconnect to the same device. Keep runner.json and this archive private.')
    return Response(buf.getvalue(), media_type='application/zip', headers={'Content-Disposition': f'attachment; filename=runner-{platform}-{arch}.zip', 'Cache-Control': 'no-store'})


@app.post('/runner/register')
async def register(info: DeviceInfo, authorization: str = Header(default='')):
    ticket = token_from(authorization)
    if not valid_ticket(ticket):
        raise HTTPException(401, 'Invalid enrollment credential')
    if info.reusable and info.transport != 'websocket':
        raise HTTPException(400, 'Reusable devices require WebSocket')
    did, token = secrets.token_urlsafe(10), secrets.token_urlsafe(32)
    record = DeviceRecord(
        id=did, token_hash=hashlib.sha256(token.encode()).hexdigest(),
        name=info.name, os=info.os, arch=info.arch,
    )
    if info.reusable and DEVICE_STORE is not None:
        records = [DeviceRecord.model_validate(d) for d in devices.values() if d['reusable']]
        try:
            write_devices(DEVICE_STORE, [*records, record])
        except OSError:
            logger.error('Could not save reusable device registry')
            raise HTTPException(503, 'Device registration storage is unavailable') from None
    devices[did] = device_session(record, info.transport, info.reusable)
    return {'device_id': did, 'device_token': token}


@app.get('/runner/poll')
async def poll(d=Depends(polling_runner)):
    if not d['active']:
        raise HTTPException(403, 'Disconnected')
    try:
        async with asyncio.timeout(15):
            while True:
                j = await d['queue'].get()
                if not j['done'].is_set():
                    break
    except TimeoutError:
        d['seen'] = time.monotonic()
        return Response(status_code=204)
    j['status'] = 'awaiting_local_confirmation'
    return {'job_id': j['id'], 'action': j['action']}


@app.post('/runner/heartbeat', status_code=204)
async def heartbeat(d=Depends(polling_runner)):
    return Response(status_code=204)


@app.post('/runner/result', status_code=204)
async def result(r: Result, d=Depends(polling_runner)):
    j = jobs.get(r.job_id)
    if not j or j['device_id'] != d['id']:
        raise HTTPException(404, 'Unknown job')
    finish_job(j, r.status, r.output)
    return Response(status_code=204)


def finish_job(j, status, output):
    if j['done'].is_set():
        return
    if deadline := j.get('deadline'):
        deadline.cancel()
    j.pop('script', None)
    j.update(status=status, output=output)
    j['done'].set()


def fail_device_jobs(d):
    for j in jobs.values():
        if j['device_id'] == d['id']:
            finish_job(j, 'disconnected', 'Device disconnected')


@app.post('/runner/disconnect', status_code=204)
async def disconnect(d=Depends(runner)):
    if d['reusable']:
        raise HTTPException(409, 'Close the WebSocket to disconnect a reusable device')
    d['active'] = False
    fail_device_jobs(d)
    return Response(status_code=204)


@app.websocket('/runner/ws')
async def runner_websocket(ws: WebSocket):
    d = find_runner(ws.headers.get('authorization', ''))
    if not d or not d['active'] or d['transport'] != 'websocket':
        await ws.close(code=1008)
        return
    if d['connected']:
        await ws.accept()
        await ws.close(code=1013, reason='Previous connection still active')
        return
    mode = ws.headers.get('x-runner-code-mode')
    if mode not in ('workspace', 'full_review'):
        mode = None
    d.update(
        connected=True,
        auto_diagnostics=ws.headers.get('x-runner-auto-diagnostics') == '1',
        code_mode=mode,
        code_auto_approve=ws.headers.get('x-runner-code-auto-approve') == '1',
    )
    current = None
    acknowledged = asyncio.Event()
    send_lock = asyncio.Lock()

    async def send(message):
        async with send_lock:
            await ws.send_json(message)

    async def send_jobs():
        nonlocal current
        while d['active']:
            job = await d['queue'].get()
            if job['done'].is_set():
                continue
            current = job
            acknowledged.clear()
            message = {'type': 'job', 'job_id': job['id'], 'action': job['action']}
            if job['action'] == CODE_ACTION:
                message['script'] = job.pop('script')
                if d['code_mode'] == 'full_review' and not d['code_auto_approve']:
                    job['status'] = 'awaiting_local_confirmation'
            elif not d['auto_diagnostics']:
                job['status'] = 'awaiting_local_confirmation'
            await send(message)
            await job['done'].wait()
            if job['status'] in ('cancelled', 'timed_out') and not acknowledged.is_set():
                await send({'type': 'cancel', 'job_id': job['id'], 'reason': job['status']})
            # Keep the device slot until the Runner has stopped the old job.
            await asyncio.wait_for(acknowledged.wait(), 10)
            current = None

    async def receive_results():
        while d['active']:
            message = await asyncio.wait_for(ws.receive_json(), 16)
            if not isinstance(message, dict):
                raise ValueError('Invalid Runner message')
            if message.get('type') == 'heartbeat':
                await send({'type': 'heartbeat'})
                continue
            message_type = message.get('type')
            if message_type not in ('started', 'result'):
                raise ValueError('Unsupported Runner message')
            if current is None or current['id'] != message.get('job_id'):
                raise ValueError('Message does not match the dispatched job')
            if message_type == 'started':
                if current['status'] in ('queued', 'awaiting_local_confirmation'):
                    current['status'] = 'running'
                    logger.info('Runner started job=%s device=%s', current['id'], d['id'])
                continue
            result = Result.model_validate(message)
            finish_job(current, result.status, result.output)
            acknowledged.set()

    tasks = []
    try:
        await ws.accept()
        logger.info('Runner WebSocket connected device=%s', d['id'])
        await send({'type': 'ready'})
        tasks = [asyncio.create_task(send_jobs()), asyncio.create_task(receive_results())]
        completed, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in completed:
            task.result()
    except (WebSocketDisconnect, TimeoutError, ValidationError, ValueError, OSError, RuntimeError):
        pass
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        d.update(connected=False, code_mode=None, code_auto_approve=False, auto_diagnostics=False)
        fail_device_jobs(d)
        logger.info('Runner WebSocket disconnected device=%s', d['id'])
        if ws.application_state == WebSocketState.CONNECTED:
            try:
                await ws.close()
            except (OSError, RuntimeError, WebSocketDisconnect):
                pass


async def choose_action(text):
    key = os.getenv('AGENT_API_KEY')
    if key:
        url = os.environ['AGENT_API_BASE'].rstrip('/') + '/chat/completions'
        payload = {'model': os.environ['AGENT_MODEL'], 'messages': [{'role': 'system', 'content': 'Select exactly one of hostname, system, time, disk, or unsupported. Return only that word. Do not produce a command.'}, {'role': 'user', 'content': text}], 'temperature': 0}
        try:
            async with httpx.AsyncClient(timeout=25) as client:
                r = await client.post(url, headers={'Authorization': f'Bearer {key}'}, json=payload)
                r.raise_for_status()
                a = r.json()['choices'][0]['message']['content'].strip().lower()
                return a if a in ACTIONS else None
        except (httpx.HTTPError, KeyError, IndexError, ValueError):
            raise HTTPException(502, 'Model request failed; check server configuration')
    text = text.lower().strip()
    if text in ACTIONS:
        return text
    for a, words in [('disk', ('磁盘', '硬盘', 'disk', 'storage')), ('hostname', ('主机名', '设备名称', '电脑名', 'hostname')), ('time', ('时间', '几点', 'time')), ('system', ('系统', '版本', 'system', 'os version'))]:
        if any(word in text for word in words):
            return a
    return None


def available_device(device_id):
    d = devices.get(device_id)
    if not d or not online(d):
        raise HTTPException(409, 'Device is offline')
    if any(j['device_id'] == d['id'] and not j['done'].is_set() for j in jobs.values()):
        raise HTTPException(409, 'Device already has a pending task')
    return d


def enqueue_diagnostic(device_id, action, timeout_seconds=90):
    d = available_device(device_id)
    if action not in ACTIONS:
        raise HTTPException(400, 'This prototype supports hostname, system, time, disk only')
    return enqueue_job(d, action, timeout_seconds)


def enqueue_job(d, action, timeout_seconds=90, *, script=None):
    jid = secrets.token_urlsafe(12)
    j = {'id': jid, 'device_id': d['id'], 'action': action, 'status': 'queued', 'output': '', 'done': asyncio.Event()}
    if script is not None:
        j['script'] = script
    if d['transport'] == 'websocket':
        j['deadline'] = asyncio.get_running_loop().call_later(
            timeout_seconds, finish_job, j, 'timed_out', 'Runner task deadline exceeded'
        )
    jobs[jid] = j
    d['queue'].put_nowait(j)
    return j


@app.post('/api/task', dependencies=[Depends(admin)])
async def task(req: Task):
    available_device(req.device_id)
    action = await choose_action(req.message)
    return public_job(enqueue_diagnostic(req.device_id, action, req.timeout_seconds))


async def list_devices():
    """List online Runner devices with their IDs, names, OS and architecture."""
    found = [device for device in snapshot() if device['online']]
    logger.info('Agent tool list_devices found %d online device(s)', len(found))
    return json.dumps(found, ensure_ascii=False)


async def run_diagnostic(device_id: str, action: Literal['hostname', 'system', 'time', 'disk']):
    """Read one host diagnostic on the selected Runner."""
    try:
        j = enqueue_diagnostic(device_id, action)
    except HTTPException as error:
        return json.dumps({'status': 'error', 'message': error.detail})

    return await wait_for_job(j)


async def wait_for_job(j):
    logger.info('Agent tool queued action=%s device=%s job=%s', j['action'], j['device_id'], j['id'])
    try:
        await asyncio.wait_for(j['done'].wait(), timeout=120)
    except (TimeoutError, asyncio.CancelledError) as error:
        if isinstance(error, asyncio.CancelledError):
            finish_job(j, 'cancelled', 'Chat request cancelled')
            raise
        if j['status'] == 'queued':
            finish_job(j, 'timed_out', 'Job expired before Runner pickup')
        if not j['done'].is_set():
            return json.dumps({
                'status': 'timeout', 'job_id': j['id'],
                'message': 'Runner has not reported a result. Check its terminal before issuing another task.',
            })
    logger.info('Agent tool completed job=%s status=%s', j['id'], j['status'])
    return json.dumps(public_job(j), ensure_ascii=False)


def device_targets(message):
    def mentions(label):
        return re.search(r'(?<![a-z0-9])' + re.escape(label.casefold()) + r'(?![a-z0-9])', message.casefold())

    all_devices = snapshot()
    named = [d for d in all_devices if mentions(d['name']) or mentions(d['id'])]
    platforms = {
        platform for platform, labels in {
            'darwin': ('mac', 'macos', 'macbook', 'darwin', '苹果电脑'),
            'linux': ('linux', 'ubuntu'),
            'windows': ('windows',),
        }.items()
        if any(mentions(label) for label in labels)
    }
    if named:
        return named if len(named) == 1 and named[0]['online'] else []
    if len(platforms) > 1:
        return []
    return [d for d in all_devices if d['online'] and (not platforms or d['os'] in platforms)]


@app.post('/api/chat', dependencies=[Depends(admin)])
async def agent_chat(req: ChatRequest, request: Request) -> ChatReply:
    def resolve_target(device_id):
        online_devices = [d for d in snapshot() if d['online']]
        if len(online_devices) == 1:
            return online_devices[0]['id'], None
        candidates = device_targets(req.message)
        if len(candidates) != 1 or candidates[0]['id'] != device_id:
            return None, json.dumps({
                'status': 'target_required',
                'message': 'Confirm a single online target by device name or platform with the user.',
                'online_devices': online_devices,
            }, ensure_ascii=False)
        return candidates[0]['id'], None

    async def diagnose_target(device_id: str, action: Literal['hostname', 'system', 'time', 'disk']):
        """Read one diagnostic about the actual host. Use the exact ID from list_devices.
        Actions: hostname, system (OS/kernel and architecture), time, disk.
        Older Runners may ask for local approval.
        """
        device_id, error = resolve_target(device_id)
        if error:
            return error
        return await run_diagnostic(device_id, action)

    async def run_code(device_id: str, script: str):
        """Run a POSIX shell script you write on a code-enabled Runner. Use the exact
        device ID from list_devices. In workspace mode the current directory is
        ~/.seven and files persist. Use relative paths for workspace files.
        Both modes run with the current user's permissions. full_review may
        require local approval of the entire script.
        Return relevant results on stdout; use installed tools for this device.
        """
        device_id, error = resolve_target(device_id)
        if error:
            return error
        try:
            d = available_device(device_id)
        except HTTPException as error:
            return json.dumps({'status': 'error', 'message': error.detail})
        if not d.get('code_mode'):
            return json.dumps({
                'status': 'code_disabled',
                'message': 'Code execution is unavailable on this device. Ask the user to check the Runner locally.',
            })
        try:
            valid_script = (
                bool(script.strip()) and len(script.encode()) <= MAX_SCRIPT_BYTES
                and all(c in '\n\t ' or unicodedata.category(c)[0] not in 'CZ' for c in script)
            )
        except UnicodeError:
            valid_script = False
        if not valid_script:
            return json.dumps({'status': 'error', 'message': 'Script must contain printable UTF-8, newlines or tabs and fit in 16384 bytes.'})
        return await wait_for_job(enqueue_job(d, CODE_ACTION, script=script))

    toolkit = Toolkit(tools=[
        FunctionTool(list_devices, is_read_only=True, permission=PermissionDecision(
            PermissionBehavior.ALLOW, 'Read the online device list'
        )),
        FunctionTool(diagnose_target, name='run_diagnostic', is_concurrency_safe=False, permission=PermissionDecision(
            PermissionBehavior.ALLOW, 'Read diagnostic information from the selected device'
        )),
        FunctionTool(run_code, is_concurrency_safe=False, permission=PermissionDecision(
            PermissionBehavior.ALLOW, 'Send a script to the Runner under its locally selected code mode'
        )),
    ])
    return await chat(req, request, toolkit)


@app.get('/api/jobs/{jid}', dependencies=[Depends(admin)])
async def job_status(jid: str):
    j = jobs.get(jid)
    if not j:
        raise HTTPException(404, 'Unknown task')
    return public_job(j)


@app.post('/api/jobs/{jid}/cancel', dependencies=[Depends(admin)])
async def cancel_job(jid: str):
    j = jobs.get(jid)
    if j is None:
        raise HTTPException(404, 'Unknown task')
    if devices[j['device_id']]['transport'] != 'websocket':
        raise HTTPException(409, 'Cancellation requires a WebSocket Runner')
    finish_job(j, 'cancelled', 'Cancelled by user')
    return public_job(j)


@app.websocket('/ws')
async def websocket(ws: WebSocket):
    if not websocket_allowed(ws):
        await ws.close(code=1008)
        return
    await ws.accept()
    try:
        last = None
        while websocket_allowed(ws):
            data = {'devices': snapshot(), 'jobs': [public_job(j) for j in list(jobs.values())[-50:]]}
            if data != last:
                await ws.send_json(data)
                last = data
            try:
                if (await asyncio.wait_for(ws.receive(), timeout=1))['type'] == 'websocket.disconnect':
                    return
            except TimeoutError:
                pass
        await ws.close(code=1008)
    except (WebSocketDisconnect, OSError, RuntimeError):
        pass


app.mount('/static', StaticFiles(directory=ROOT / 'server/static'), name='static')
