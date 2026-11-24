"""Cloud Sync device agent (S5c). Desktop mode `sync` only (MEDVERSE_SYNC_CAPTURE=1 turns the capture on for tests).

capture.py  writes sync_outbox rows in the SAME transaction as the business rows (session hooks, like app.core.ledger)
apply.py    applies pulled events idempotently (sync_inbox) and recomputes the stock counters from the ledger
agent.py    register / heartbeat / push / pull loops with back-off; token from the licence manager
snapshot.py first-time snapshot of a device that already has data
status.py   read-only status for the UI (S5e) and for tests
Nothing in this package is imported in cloud, single, lan_server or lan_client mode.
"""
