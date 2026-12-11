# Development

## Setup

Install Python 3.11+, `uv`, and Go 1.26+.

```bash
cp .env.example .env
uv sync
uv run --locked --env-file .env uvicorn server.app:app --host 127.0.0.1 --port 8000
```

The application is available at `http://127.0.0.1:8000`.

## Model configuration

```dotenv
DEEPSEEK_API_KEY=your-key
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
```

The model API key is read only by the server. It is never included in a Runner package or exposed to the browser.

## Tests

```bash
uv run --locked python -m unittest discover -s tests -p '*.py'
node --test tests/runner-download.cjs
(cd runner && go test ./...)
uv run --locked python tests/smoke.py
```

The smoke test launches a temporary FastAPI server and a real local Runner. It covers download, enrollment, reconnection, diagnostics, cancellation, timeout, result correlation, and offline state.

Code execution tests can be enabled with:

```bash
PERSONALAGENT_TEST_NATIVE_CODE=1 uv run --locked --env-file .env python tests/smoke.py
```

Without `DEEPSEEK_API_KEY`, the test uses model substitutes. Real model interaction and script generation require the key.

## Build Runner binaries

```bash
./build-runners.sh linux/amd64 linux/arm64 darwin/arm64 darwin/amd64 windows/amd64 windows/arm64
```

Built binaries are written to `dist/`, which is excluded from Git.

## Package a macOS app

The macOS app bundles the Go Runner and a server-generated `runner-bootstrap.json`.

```bash
./build-runner-dmg.sh arm64 /path/to/runner-bootstrap.json
./build-runner-dmg.sh amd64 /path/to/runner-bootstrap.json
```

Requirements:

- Xcode command-line tools
- A Runner bootstrap file generated for the target server URL and enrollment secret

The generated DMG uses an ad-hoc development signature. Configure a Developer ID identity and notarization before distributing it to other users.

## Test a Runner manually

1. Start the server.
2. Use the web download endpoint to obtain a package.
3. Extract it to a writable directory outside `~/.seven`.
4. Start the Runner.
5. Confirm that the device appears online in the web interface.
6. Submit a diagnostic or chat request.

The Runner creates and uses `~/.seven` for code tasks.
