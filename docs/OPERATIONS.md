# Local Operations and Recovery

## Safe startup

Use these defaults:

```text
LIVE_TRADING_ENABLED=false
DELTA_ENVIRONMENT=testnet
ALLOW_REMOTE_TRADING_API=false
```

Start the backend only on loopback, then start either dashboard on its documented local port.

## Kill switch

The live-trading kill switch is fail-closed:

- Missing state: engaged
- Corrupt state: engaged
- Unreadable state: engaged
- Explicit healthy state: determined by the persisted operator action and remaining live guards

A passing UI or test suite does not disarm the kill switch.

## Operational backup

Run:

```bash
python tools/create_backup.py
```

The backup process:

- Includes operational JSON and SQLite state required for recovery
- Uses SQLite's backup mechanism for a consistent database snapshot
- Excludes credentials, raw historical datasets, live tick streams, logs, PID files, and temporary files
- Writes `backup_manifest.json` with hashes and sizes
- Runs SQLite integrity checks during snapshot creation

Keep generated backups outside the repository and protect them as sensitive operational data.

## Restore drill

A release is not operationally ready until a restore drill succeeds:

1. Stop local writers.
2. Copy the selected backup to a clean recovery directory.
3. Verify every manifest hash.
4. Run SQLite integrity checks.
5. Start the application in paper/testnet mode.
6. Reconcile positions, journal entries, approvals, and strategy revisions.
7. Confirm live execution remains locked.

Automated tests cover snapshot consistency and manifest integrity, but operators must still perform periodic end-to-end restore drills.
