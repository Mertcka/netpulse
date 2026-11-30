# NetPulse

**Local-first network monitoring, with a clear distinction between measurements and interpretation.**

NetPulse is a portfolio project that monitors explicitly registered LAN targets through ICMP or TCP checks, persists the observations in SQLite, and presents a dashboard with latency, probe status, observed success ratios and recent failed-probe sequences.

## Features

- Live checks for individually registered private LAN and loopback IP addresses.
- ICMP ping and optional explicitly selected TCP-port connectivity checks.
- Periodic monitoring and a manual check cycle.
- SQLite persistence with a seven-day history retention policy.
- Responsive dashboard with SVG latency charts, target state and failure history.
- A separate, clearly labelled fictional demo dataset for demonstrations.
- REST API, automated tests and a GitHub Actions test workflow.

## Architecture

```mermaid
flowchart LR
    A[Registered LAN targets] --> B[Bounded scheduled worker]
    B --> C[ICMP ping]
    B --> D[TCP connection]
    C --> E[SQLite observations]
    D --> E
    E --> F[Windowed statistics]
    F --> G[FastAPI REST endpoints]
    G --> H[Dashboard and SVG charts]
    I[Simulated fixtures] --> J[Separate demo endpoint]
    J --> H
```

The service uses a bounded four-worker thread pool and runs one monitoring cycle at a time. The scheduler waits 30 seconds by default after the preceding cycle finishes. Each check has a short timeout. A single failed observation is not proof of a complete network or device outage.

## Technology

| Component | Technology |
|---|---|
| API | Python 3.12, FastAPI, Pydantic |
| Network checks | OS ping command, Python sockets |
| Persistence | SQLite, indexed observation history |
| Scheduling | asyncio, bounded ThreadPoolExecutor |
| UI | HTML, CSS, JavaScript, SVG |
| Testing / CI | unittest, TestClient, GitHub Actions |

## Run locally

Clone the repository or extract the source archive:

```bash
git clone https://github.com/Mertcka/netpulse.git
cd netpulse
```

From the project directory:

```bash
python -m venv .venv
```

Activate the environment:

- Windows PowerShell: `.venv\Scripts\Activate.ps1`
- macOS / Linux: `source .venv/bin/activate`

```bash
python -m pip install -r requirements.txt
python -m uvicorn netpulse.main:app --host 127.0.0.1 --port 8000
```

On Windows with Python 3.12 installed, double-click `start-windows.bat` for an automatic local setup.

Open **http://127.0.0.1:8000**. The page initially displays the simulated demo data.

To perform a real check:

1. Choose **Live network**.
2. Register a device you own or are authorized to monitor (for example, loopback address `127.0.0.1`).
3. Choose ICMP or a specific TCP port. A TCP example is port 8000 on loopback while NetPulse is running.
4. Click **Run checks now**, or wait for the scheduler.

The operating system must provide a functioning ping executable for ICMP. TCP does not require it.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| NETPULSE_INTERVAL | 30 | Seconds between completed cycles, bounded to 15–3600 |
| NETPULSE_DB | data/netpulse.sqlite3 | Local database path |

Run a single process (the default Uvicorn configuration) to avoid duplicate scheduling. The demo endpoint does not probe the fictional devices. Registered live targets continue to be checked in the background even if the UI is showing the demo.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /api/status | Monitoring configuration |
| GET | /api/demo?hours=24 | Simulated, read-only dataset |
| GET | /api/snapshot?hours=24 | Live observations and windowed summaries |
| POST | /api/devices | Register one target |
| DELETE | /api/devices/{id} | Remove a target and its history |
| POST | /api/check | Run one monitoring cycle |
| GET | /docs | Interactive API documentation |

Example target registration:

```json
{
  "name": "Local development server",
  "address": "127.0.0.1",
  "method": "tcp",
  "port": 8000
}
```

## Measurement semantics

- **Responding:** the chosen probe succeeded.
- **No response:** the chosen probe failed or timed out. This does not prove the device is offline.
- **Probe error:** a local monitoring failure occurred, such as a missing ping executable.
- **Observed success ratio:** successful samples divided by successful plus failed samples in the time window; probe errors are excluded.
- **Latency:** parsed ICMP round-trip time, or measured TCP connection time. Less-than ICMP reports have no exact observed value and are left blank.
- **Failure sequence:** begins at the first failed observation and ends at the next observed success. Probe errors interrupt the sequence with an unknown end. Actual outage timing cannot be determined from periodic samples.
- Charts show up to the latest 90 samples in the selected window; statistics use all samples in that window.

## Testing

```bash
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

Tests exercise local address validation, ICMP output parsing with mocked operating-system results, a real loopback TCP connection, SQLite persistence, retention and deletion, incident grouping, and API behavior. Actual ICMP connectivity depends on the operating system and network and is not covered by the automated tests.

## Security, privacy and limitations

- For a single user on loopback only: no authentication or multi-user isolation is implemented.
- Register only systems you own or are explicitly authorized to monitor.
- Literal IPv4 private ranges, IPv6 unique-local ranges and loopback addresses are accepted. Public addresses, hostnames, scoped link-local addresses and discovery scans are not supported.
- Up to 24 targets may be registered. There is no port scanning; TCP uses a single explicitly selected port per target.
- Device names, addresses and observations are stored in the local SQLite database. Removing a target deletes its stored observations.
- The app does not measure application-layer health, packet-loss percentages over arbitrary traffic, or continuous uptime.
- The demo uses synthetic data and does not represent a real network.
- This is a learning and portfolio project, not a production-grade infrastructure monitoring product.

## Project structure

```text
netpulse/        Probe engine, SQLite store, scheduler, API
static/          Dashboard and SVG chart rendering
tests/           Automated tests
.github/         GitHub Actions workflow
```

## Author

Mert Cakar · Computer Science / Artificial Intelligence

[GitHub](https://github.com/Mertcka)
