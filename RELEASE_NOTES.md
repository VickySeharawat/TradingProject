# TradingProject No-Scroll Workstation Release

## Product experience

- Rebuilt the Crypto and NSE dashboards as fixed-viewport workstations.
- Added six primary application tabs: Overview, Strategies, Test Lab, Paper Trading, Decisions, and Positions.
- Replaced the legacy scrolling Strategy Builder wrapper with a purpose-built Strategy Studio.
- Added bounded Builder tabs: Basics, Filters, Entry, Risk, Exit, and Review.
- Added paginated rule, evidence, decision, and position views.
- Added mobile-specific navigation and one-panel-at-a-time behavior.
- Added exhaustive Playwright no-scroll and clipped-control checks at desktop and mobile reference viewports.

## Backend safety and recovery

- Kill switch now fails closed when state is missing, corrupt, or unreadable.
- Example credential file contains placeholders only.
- Mutation endpoints restrict browser origins and support an optional local API token.
- Remote API binding is blocked unless explicitly overridden.
- Request bodies have a configurable size limit.
- SQLite connections use explicit transaction and close behavior.
- Operational backups now include recoverable state, consistent SQLite snapshots, integrity checks, and a SHA-256 manifest.
- FastAPI WebSocket registration is compatible with Python 3.13.

## Quality gates

- Backend coverage floor: 80%.
- CI matrix: Python 3.11, 3.12, and 3.13.
- Both dashboards run unit, production-build, browser, and npm security checks.
- Real UI-to-backend Playwright journey remains part of CI.

## Production boundary

This remains a paper-first release. Software verification does not prove strategy profitability, broker reliability, market-data accuracy, regulatory suitability, or real-money readiness.
