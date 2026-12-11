# Architecture

Seven separates agent reasoning from device execution.

## Components

### Web application

The React interface provides chat, device status, Runner downloads, task progress, and cancellation. FastAPI serves the interface and exposes the HTTP and WebSocket APIs.

### Agent runtime

AgentScope owns message history, model calls, tool invocation, tool results, and session continuity. The agent receives three device-facing capabilities:

- List online devices and their execution modes.
- Read host diagnostics such as system information and disk usage.
- Run a script on a selected device.

The server verifies that the requested device is the intended target before dispatching a task. Ambiguous targets return a clarification request instead of selecting a device automatically.

### Device gateway

The device gateway stores active Runner sessions, queues tasks, validates device credentials, and correlates results with the originating request. A device accepts one task at a time.

### Runner

The Go Runner is a foreground local process. It:

1. Registers with the enrollment credential supplied in its downloaded package.
2. Stores its individual device identity beside `runner.json`.
3. Connects to the server over authenticated WebSocket.
4. Sends heartbeats and receives tasks, cancellation requests, and acknowledgements.
5. Executes diagnostics or a shell script.
6. Returns status and bounded output.

The Runner has no model credentials and makes no model API calls.

## Registration

```mermaid
sequenceDiagram
  participant U as User
  participant S as Server
  participant R as Runner
  U->>S: Download Runner package
  S-->>U: Binary and signed enrollment credential
  U->>R: Start Runner
  R->>S: POST /runner/register
  S-->>R: Device ID and device token
  R->>R: Save identity in runner.json
  R->>S: WebSocket /runner/ws
  S-->>R: ready
```

Enrollment credentials are signed by the server and do not expire. They can create separate device identities on multiple devices. Each identity receives its own private token.

## Task lifecycle

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> running
  queued --> awaiting_local_confirmation
  awaiting_local_confirmation --> running
  awaiting_local_confirmation --> denied
  running --> ok
  running --> error
  running --> cancelled
  running --> timed_out
  running --> disconnected
```

The server removes script bodies from public task snapshots after dispatch. Output is bounded by the Runner before it is stored or returned.

## Execution modes

### Workspace

The Runner changes to `~/.seven` before running each task. Files created there remain available to later tasks. The directory is the default location only. Scripts use the permissions of the current operating-system user.

### Full access

Full access uses the same operating-system permissions and defaults to `~/.seven` as its starting directory. It adds a local approval boundary:

- Manual mode displays the entire script before execution.
- Automatic mode runs scripts without a per-task prompt after the user enables it on the Runner.

The server receives the mode from an authenticated Runner connection and cannot turn automatic approval on.

## Sessions and persistence

- Chat sessions are held in server memory.
- Active tasks and cancellation state are held in server memory.
- Reusable Runner identities can be saved to `AGENT_DEVICE_STORE`.
- Runner workspace files live under `~/.seven` on the device.

Seven uses a single server process. Restarting the server clears active sessions and queued tasks. Persisted device records allow Runners to reconnect without downloading another package.

## Protocol summary

Runner messages include:

| Message | Direction | Purpose |
| --- | --- | --- |
| `ready` | Server to Runner | WebSocket accepted. |
| `heartbeat` | Both | Connection health. |
| `job` | Server to Runner | Diagnostic or code task. |
| `started` | Runner to Server | Execution began. |
| `cancel` | Server to Runner | Stop the current task. |
| `result` | Runner to Server | Final status and output. |

Browser clients receive periodic snapshots containing device state and the most recent tasks.
