# TradingProject

TradingProject is a paper-first strategy research, backtesting, and execution-simulation platform for Crypto/Delta and NSE/Kotak workflows. It combines a Python trading domain backend with two fixed-viewport React workstations.

## User experience

The dashboards use a no-scroll, tab-driven workstation model. At supported desktop and mobile viewports, users switch tasks through tabs, pagination, record selection, and focused editors rather than scrolling through long pages.

Primary areas:

```text
Overview | Strategies | Test Lab | Paper Trading | Decisions | Positions
```

Strategy Studio:

```text
Basics | Filters | Entry | Risk | Exit | Review
```

The Crypto and NSE workstations share the same navigation and layout principles while retaining market-specific data and controls.

## Safety boundary

- Paper/testnet first
- Live execution fail-closed
- Missing or corrupt kill-switch state is engaged
- Local API binds to loopback by default
- Browser mutation requests are origin restricted
- Optional local mutation-token protection
- Withdrawal permission disabled by default
- Credentials excluded from examples and Git

Passing software tests does not establish profitability or production readiness.

## Requirements

- Python 3.11, 3.12, or 3.13
- Node.js 22
- npm 10 or newer
- Chromium for Playwright

## Backend setup

```bash
python -m venv .venv
```

Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e . pytest pytest-cov
```

Linux/macOS:

```bash
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e . pytest pytest-cov
```

Run the backend verification:

```bash
python -W error::ResourceWarning -m pytest \
  --cov=trading_ai \
  --cov-report=term-missing \
  --cov-fail-under=80 \
  -q
```

## Crypto workstation

```bash
cd dashboard
npm ci
npm test
npm run build
npx playwright install chromium
npm run test:e2e
npm run dev -- --port 5173
```

## NSE workstation

```bash
cd nse-dashboard
npm ci
npm test
npm run build
npx playwright install chromium
npm run test:e2e
npm run dev -- --port 5174
```

## Real UI-to-backend journey

From `dashboard` after backend and npm installation:

```bash
npm run test:fullstack
```

This launches the real local Python service and React UI, loads Strategy Builder state, executes a real preview request, and verifies that live execution remains locked.

## Optional local API token

Set a strong local value:

```text
TRADING_API_TOKEN=<value>
```

Use the same value in a dashboard `.env.local` file:

```text
VITE_TRADING_API_TOKEN=<same-value>
```

Allowed UI origins and request-size limits can be configured using `.env.example` as a reference.

## Backup

```bash
python tools/create_backup.py
```

The backup includes recoverable operational state, consistent SQLite snapshots, and a hash manifest. See [`docs/OPERATIONS.md`](docs/OPERATIONS.md).

## Project layout

```text
trading_ai/       Python backend and trading domain modules
tests/            Backend and safety tests
dashboard/        Crypto/Delta no-scroll workstation
nse-dashboard/    NSE/Kotak no-scroll workstation
tools/            Runners, reports, imports, and maintenance tools
data/             Safe defaults and ignored runtime state
docs/             UI, operations, and release documentation
```

## Documentation

- [`TEST_REPORT.md`](TEST_REPORT.md)
- [`SECURITY.md`](SECURITY.md)
- [`docs/UI_ARCHITECTURE.md`](docs/UI_ARCHITECTURE.md)
- [`docs/OPERATIONS.md`](docs/OPERATIONS.md)
- [`architecture.md`](architecture.md)
- [`PUBLISH_TO_GITHUB.md`](PUBLISH_TO_GITHUB.md)
