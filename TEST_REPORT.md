# TradingProject Verification Report

**Verification date:** 14 July 2026
**Release:** 0.2.0 no-scroll workstation release
**Local verification platform:** Linux x86_64, Python 3.13.5, Node.js 22.16.0, npm 10.9.2, Google Chrome 145.0.7632.159

## Final results

| Layer | Command | Result |
|---|---|---:|
| Python backend and coverage | `python -W error::ResourceWarning -m pytest --cov=trading_ai --cov-report=term --cov-fail-under=80 -q` | **488 passed, 2 skipped; 84.28%** |
| Python dependency consistency | `python -m pip check` | **Passed** |
| Crypto unit tests | `npm test` | **18 passed** |
| Crypto production build | `npm run build` | **Passed** |
| Crypto npm audit | `npm audit --audit-level=high` | **0 vulnerabilities** |
| Crypto browser matrix | `npm run test:e2e` | **7 passed** |
| NSE unit tests | `npm test` | **10 passed** |
| NSE production build | `npm run build` | **Passed** |
| NSE npm audit | `npm audit --audit-level=high` | **0 vulnerabilities** |
| NSE browser matrix | `npm run test:e2e` | **2 passed** |
| Real UI-to-backend journey | `npm run test:fullstack` | **1 passed** |

The local Python package audit could not reach the public package index because DNS access to PyPI was unavailable in the execution environment. CI installs and runs `pip-audit` on Python 3.12 where network access is available. No claim of a completed local Python vulnerability audit is made.

## No-scroll browser gate

Playwright exercises every primary route, every local tab, all six Strategy Studio steps, and representative pagination/detail interactions at:

- Desktop: 1366 × 768
- Mobile: 430 × 900

The browser gate verifies:

- Document height equals viewport height
- Document width equals viewport width
- Structural workspaces do not introduce unexpected scroll containers
- Interactive controls are not clipped outside the viewport
- Desktop and mobile navigation remain usable

## Real full-stack journey

The full-stack Playwright test starts the real local Python service and Crypto workstation, then verifies:

1. Backend health responds.
2. Strategy Builder state loads from the backend.
3. The Strategy Studio renders the backend strategy.
4. A real preview request reaches the Python API.
5. Evidence-unavailable or stale states remain blocked.
6. Live execution remains fail-closed.

Representative evidence:

![Strategy Studio using the real backend](docs/screenshots/strategy-studio-real-backend.png)

## Security and recovery checks

The release includes tests for:

- Missing and corrupt kill-switch state engaging the switch
- Browser-origin restrictions on mutation requests
- Optional local API token enforcement
- Remote API bind refusal without an explicit override
- Request-size limits
- SQLite transaction cleanup
- Consistent SQLite backup snapshots
- Backup manifest hashes and integrity checks
- Placeholder-only credential examples

## CI release gates

GitHub Actions is configured for:

- Backend tests on Python 3.11, 3.12, and 3.13
- 80% backend coverage minimum
- Resource warnings promoted to errors
- `pip check` and `pip-audit`
- Both frontend unit suites, builds, npm audits, and Playwright suites
- Real UI-to-backend Playwright journey

## Safety statement

This report verifies local software behavior. It does not certify profitability, regulatory suitability, broker availability, market-data accuracy, or real-money readiness. TradingProject remains paper-first and live execution remains fail-closed.
