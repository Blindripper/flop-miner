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
5. Copy all five reader modules listed in the README into `/opt/flop-testnet`. Preserve the canonical SQLite cache and miner identity when updating the integration.

The readers reject the wrong genesis, syncing/peerless nodes, more than 30 blocks of finality lag, block time older than 90 seconds, or more than 15 seconds in the future. Unavailable historical channel state, gaps or conflicting hashes fail the scan instead of skipping evidence.

The cache is local `/opt/flop-testnet/model-market-cache.sqlite3`, owner-only, schema/genesis bound, with a rolling 24-hour retention window. Its checkpoints survive restarts. A batch covers at most 2,048 finalized blocks, in read-only RPC batches of 32 with at most two concurrent requests and bounded timeouts. Catch-up continues after one second; a caught-up scanner waits five minutes. There is no fixed total receipt-count cap.

In Windows/WSL deployments, leave the FLOP service units disabled for ordinary WSL boot; the Windows controller starts them only after an explicit miner start. See [WINDOWS-CONTROL.md](WINDOWS-CONTROL.md).
