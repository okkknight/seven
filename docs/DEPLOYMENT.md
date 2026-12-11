# Deployment

Seven is a single-user service intended to run behind HTTPS. A reverse proxy must forward normal HTTP and WebSocket traffic to FastAPI.

## Required configuration

Use a private environment file outside the repository.

```dotenv
DEEPSEEK_API_KEY=replace-me
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash

AGENT_PUBLIC_URL=https://example.com/seven
AGENT_ENROLLMENT_SECRET=at-least-32-random-characters
AGENT_DEVICE_STORE=/var/lib/seven/devices.json
AGENT_WEB_LOGIN_USER=admin
AGENT_WEB_PASSWORD_HASH=salt_hex:digest_hex
```

`AGENT_PUBLIC_URL` must include the external path prefix, such as `/seven`. Runner packages use this value when registering.

Keep the environment file readable only by the service account. Do not commit it.

## Generate a password digest

```bash
uv run python - <<'PY'
import getpass
import os

from server.web_auth import password_digest

password = getpass.getpass("Password: ")
salt = os.urandom(16)
print(f"{salt.hex()}:{password_digest(password, salt).hex()}")
PY
```

Place the result in `AGENT_WEB_PASSWORD_HASH`.

## systemd example

```ini
[Unit]
Description=Seven
After=network.target

[Service]
Type=simple
User=seven
Group=seven
WorkingDirectory=/opt/seven
EnvironmentFile=/etc/seven/seven.env
ExecStart=/opt/seven/.venv/bin/python -m uvicorn server.app:app --host 127.0.0.1 --port 8000 --no-access-log
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
```

Create the device registry directory with the same ownership as the service user.

```bash
sudo install -d -o seven -g seven -m 0700 /var/lib/seven
```

## Reverse proxy

The proxy must preserve WebSocket upgrades and remove the configured path prefix before forwarding to FastAPI.

### Caddy example

```caddyfile
example.com {
    handle_path /seven/* {
        reverse_proxy 127.0.0.1:8000
    }
}
```

With this example, set:

```dotenv
AGENT_PUBLIC_URL=https://example.com/seven
```

### nginx example

```nginx
location /seven/ {
    proxy_pass http://127.0.0.1:8000/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
}
```

## Data

- `AGENT_DEVICE_STORE` contains device records and token hashes. Back it up and restrict access.
- Chat sessions and active tasks are in memory and are lost when the service restarts.
- Runner identity and workspace files are stored on each device.

## Scaling limits

The service uses one process and in-memory session/task state. Running multiple server replicas requires shared session storage, device routing, and task coordination. Those components are outside the current design.

## Checklist

- HTTPS is enabled.
- The reverse proxy supports WebSocket upgrades.
- `AGENT_PUBLIC_URL` matches the external URL and path prefix.
- `AGENT_ENROLLMENT_SECRET` is stable and private.
- Web authentication is configured.
- The device registry has private permissions and a backup.
- Runner packages are downloaded only from the trusted deployment.
