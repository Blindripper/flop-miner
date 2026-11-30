# Private Testnet observer RPC

The current implementation deliberately uses a private synchronized archival observer. It never silently falls back to a public RPC.

| Client | Required route |
| --- | --- |
| Dashboard / agent | `http://127.0.0.1:19944` |
| Read-only CLI containers | `http://host.docker.internal:19944` |
| Miner worker | `ws://host.docker.internal:19944` |

These routes are defined in `dashboard/rpc_config.py`. Loopback refers to each host: an independent dashboard server must also have its own loopback route to the same verified observer. On native Linux, configure the container host gateway explicitly if Docker does not provide `host.docker.internal`; verify reachability from the actual reader and worker networks without changing the approved route.

## Operator-managed setup

1. Obtain and verify the official Testnet node package and raw chain specification. Use genesis `0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800`. Keep an archival database for historical event/channel validation. The observer does not need a miner wallet or validator signer.
2. Bind observer RPC only to loopback. If a WebSocket-capable reverse proxy is needed, bind its listener only to loopback as well. The reference layout uses node port 19944 and proxy port 19945. Do not publish either port through Docker, a public listener or Tailscale Funnel.
3. Provision a separate least-privilege SSH identity restricted to forwarding only to the observer proxy; no shell, password, agent/X11 forwarding, PTY or additional destinations. Pin the host key independently. Keep the private key and known-hosts file outside this repository.
4. Adapt `systemd/flop-rpc-tunnel.service`: replace its `.invalid` example host, install private key/host-key files with suitable ownership and permissions, and test the route. The template is intentionally unusable until configured. The observer itself and its credentials are not installed by this repository.
5. Copy all six reader modules listed in the README into `/opt/flop-testnet`. Preserve the canonical SQLite cache and miner identity when updating the integration.

The readers reject the wrong genesis, syncing/peerless nodes, more than 30 blocks of finality lag, block time older than 90 seconds, or more than 15 seconds in the future. Unavailable historical channel state, gaps or conflicting hashes fail the scan instead of skipping evidence.

The cache is local `/opt/flop-testnet/model-market-cache.sqlite3`, owner-only, schema/genesis bound, with a rolling 24-hour retention window. Its checkpoints survive restarts. A batch covers at most 2,048 finalized blocks, in read-only RPC batches of 32 with at most two concurrent requests and bounded timeouts. Catch-up continues after one second; a caught-up scanner waits five minutes. There is no fixed total receipt-count cap.

In Windows/WSL deployments, leave the FLOP service units disabled for ordinary WSL boot; the Windows controller starts them only after an explicit miner start. See [WINDOWS-CONTROL.md](WINDOWS-CONTROL.md).

## Current observations and optional recovery

The dashboard binds block time to the same finalized hash used for its height and checks local best/finalized lag, peer height and synchronization separately. Explorer requests have bounded retries. A successful Explorer comparison can survive a temporary fetch failure for at most 60 seconds from its source timestamp, explicitly labeled as the last comparison. An Explorer outage alone does not make a current private observer unhealthy.

Optional `rpc/watchdog.py` and the `systemd/flop-rpc-watchdog.*` units distinguish a shared Testnet finality delay from a verified local observer stall. Install them only on the independent observer host, after reviewing the fixed container name `flop-testnet-rpc-observer-1` and the existing loopback RPC route:

```bash
sudo install -m 755 rpc/watchdog.py /opt/flop-testnet-rpc/watchdog.py
sudo cp systemd/flop-rpc-watchdog.service systemd/flop-rpc-watchdog.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now flop-rpc-watchdog.timer
```

The service account must already be able to inspect and restart that Docker container. The template uses root with service hardening and keeps its state in `/var/lib/flop-rpc-watchdog`. Do not change the observer's private listeners or create another observer from this integration.

The watchdog checks every 30 seconds after its preceding run. A healthy local observation generates no public RPC traffic. If local finalized block time is over 90 seconds old, it compares with the genesis-verified official RPC solely for diagnosis. It never supplies that public state to miner readers or replaces their private RPC.

A restart requires the same local finalized hash in the same container run for at least three minutes, a block older than three minutes, and a healthy official reference at least 30 blocks ahead with block age at most 30 seconds. The official canonical hash at the local height must match. A second observation at least 20 seconds later must show further official finality; immediately before restarting, the local container identity and hash must still be unchanged.

Attempts are limited to one per 30 minutes and three per six hours, including failed attempts. Shared pauses, unavailable comparisons, conflicting hashes and manually stopped containers cause no restart. No database deletion, identity regeneration, signing, transactions or public RPC failover occurs.

If dashboard and observer share a host, the dashboard can read `public-status.json` in the watchdog state directory. Its shared-delay caption requires a comparison no older than 60 seconds with the exact same finalized hash, height and block time. If the dashboard runs elsewhere, the caption remains unavailable unless that public status is deliberately mirrored through the operator's private infrastructure. All existing readiness guards remain in force.
