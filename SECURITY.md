# Security Policy

TradingProject is a paper-first research and execution-simulation platform. Real-money execution must remain disabled unless every promotion, broker, operator, reconciliation, and live-guard requirement is satisfied.

## Supported security posture

- Bind local services to `127.0.0.1` by default.
- Keep `LIVE_TRADING_ENABLED=false` and `DELTA_ENVIRONMENT=testnet` for normal development.
- Never commit broker credentials, passwords, OTP seeds, MPINs, access tokens, API secrets, or private keys.
- Keep withdrawal permission disabled.
- Treat a missing, corrupt, or unreadable kill-switch state as engaged.
- Store operational state in recoverable persistence and test restore procedures.

## Local API protection

Mutation endpoints reject unknown browser origins. Configure allowed local UI origins with:

```text
TRADING_UI_ORIGINS=http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:5174,http://localhost:5174
```

Optional mutation-token protection can be enabled with:

```text
TRADING_API_TOKEN=<strong-random-local-value>
```

When enabled, place the same value in `dashboard/.env.local` and/or `nse-dashboard/.env.local`:

```text
VITE_TRADING_API_TOKEN=<same-value>
```

Do not expose the local API on a non-loopback address. `ALLOW_REMOTE_TRADING_API=true` is an exceptional override and is not a substitute for authenticated reverse-proxy controls, TLS, network segmentation, and operator authorization.

## Credential incident response

If a credential appears in source control:

1. Revoke or rotate it immediately.
2. Remove it from the current tree.
3. Rewrite or recreate repository history so the value no longer exists in Git objects.
4. Invalidate related sessions and audit account activity.
5. Add secret scanning and push protection before publishing again.

## Reporting a vulnerability

Do not open a public issue containing exploit details or secrets. Report the issue privately to the repository owner with affected versions, reproduction steps, impact, and a suggested mitigation when possible.
