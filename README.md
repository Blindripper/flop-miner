# FLOP Miner

A private operator dashboard and Linux/WSL hardware agent for the FLOP testnet. Monitor the chain, prepare a GPU miner, track actual operating evidence and discover suitable models from one console.

![FLOP Miner overview](docs/screenshots/overview.png)

*Screenshots use the real English dashboard with synthetic preview data. They contain no operator wallets, private hosts or live earnings.*

## Features

- Testnet identity and finalized block verification through a private observer RPC, with explicit stale-data states and an independent Explorer comparison.
- GPU utilization, memory, temperature, power, sampled energy and observed worker uptime.
- Fixed Start, Stop and Sponsor actions protected by an authenticated agent, an origin check, CSRF validation and a process lock.
- Admission tracking with persisted sponsor cooldowns and finalized registration checks.
- Automatic signer-fence reconciliation for exactly proven successful transactions, with explicit blocked states for uncertain outcomes and no transaction replay.
- Live worker, backend, admission and discovery logs with credential redaction, pause and auto-scroll.
- SQLite operating statistics, exact integer GN/payment totals, receipt deduplication and a Europe/Berlin GN calendar.
- Independent voucher accounting from finalized campaign issuance, with separate lifetime earned totals, current holdings and durable reconciliation checkpoints.
- Lightweight finalized membership polling, paginated full channel checks and an optional observer watchdog that restarts only a verified local stall.
- Model demand rankings from a rolling 24-hour canonical block scan without a fixed receipt-count cap, isolated GPU/TOPLOC qualification and guarded model switching with durable fallback recovery.
- An optional independent Windows supervisor that fully stops the miner, Docker and WSL, verifies runtime process exit, and stays reachable for the next explicit start. Login starts only the small controller, not Docker, WSL or the GPU.
- Live registration/calibration summaries and explicitly historical host statistics when the GPU machine is stopped.

![Model market and guarded selection](docs/screenshots/model-market.png)

The console keeps local GPU qualification, network calibration, gateway listing, worker receipts, finalized settlements and voucher issuance separate. A backend request does not automatically count as paid network work. This English publication tracks the implementation reviewed on 30 November 2026, including the voucher campaign from block 448,897. Test-FLOP has no monetary value; possible Mainnet rewards require separate terms. Verify current operator requirements before use. Screenshots remain synthetic examples and may differ slightly from the latest interface.

**Reading the market figures:** gateway-listed miners are current catalog price sources. Buyers and paid miners are distinct addresses in verified 24-hour settlements. Those counts can differ; a listing does not guarantee traffic. Calendar GN and lifetime turns also use different windows. See [Activity counters and gateway routing](docs/ACTIVITY-AND-ROUTING.md).

## Quick preview

Python 3.10 or newer is sufficient for the synthetic preview; no wallet, Docker or credentials are needed.

```bash
git clone https://github.com/Blindripper/flop-miner.git
cd flop-miner
python dashboard/demo.py
```

Open **http://127.0.0.1:8765**. The preview makes no external requests and cannot start, stop or sponsor a miner. Its numbers are examples, not mining results. Stop it with Ctrl+C.

## Install for real operation

The production agent runs on Linux or WSL2 with Python 3.10+, curl, systemd, Docker Compose, NVIDIA Container Toolkit and a supported NVIDIA GPU. The Python dashboard uses the standard library. Node readers run inside the official FLOP CLI image, which provides their chain API dependencies.

1. Install and configure the current [official FLOP testnet miner package](https://docs.flop.network/docs/run-miner#mine-on-testnet) under `/opt/flop-testnet`. Verify its published checksum and image digests. Create a dedicated identity using the official instructions and complete the local full-context GPU/TOPLOC preflight. The console does not bundle images, model weights, wallets or the official package.
2. Prepare the installation contract in [docs/INSTALLATION.md](docs/INSTALLATION.md), including the [private RPC routes](docs/PRIVATE-RPC.md). It lists the expected files, reviewed image pins, local preflight evidence, process privileges and loopback session binding. The current readers deliberately refuse the public RPC. Do not invent a successful preflight or reduce the registered context to make a model fit.
3. Install the dashboard and agent files from this checkout:

```bash
sudo install -d -m 755 /opt/flop-control
sudo cp dashboard/*.py dashboard/*.mjs dashboard/*.cjs dashboard/*.js dashboard/*.html dashboard/*.css /opt/flop-control/
sudo cp dashboard/chain-read.mjs dashboard/membership-read.mjs dashboard/market-read.mjs dashboard/market-evidence.mjs dashboard/market-chain-records.mjs dashboard/rpc-readiness.mjs /opt/flop-testnet/
sudo cp dashboard/signer-proof.mjs /opt/flop-testnet/
sudo cp dashboard/backend_activity.py /opt/flop-testnet/
sudo cp integration/docker-compose.activity.yml /opt/flop-testnet/
```

The activity Compose overlay adds a transparent request counter around the official backend. It does not store prompts or responses. The supplied `integration/decode-policy.*` helpers are retained for package compatibility; the official package normally supplies them already. Keep the helpers matched to the installed release.

The independent dashboard server also needs the reviewed Node/Polkadot dependencies for [voucher accounting](docs/VOUCHERS.md). The default module path is `/opt/flop-cli/0.10.4/node_modules`; `FLOP_VOUCHER_NODE_MODULES` can point to the same reviewed dependencies in another location. An unavailable reader retains historical evidence and reports the failure. The optional [observer watchdog](docs/PRIVATE-RPC.md#current-observations-and-optional-recovery) is installed separately on the observer host.

4. Configure private access. The following example runs both processes on one Linux host:

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin flopdash
sudo install -d -m 750 -o root -g flopdash /etc/flop-control
sudo sh -c 'umask 027; openssl rand -hex 32 > /etc/flop-control/agent-token'
sudo chown root:flopdash /etc/flop-control/agent-token
sudo chmod 640 /etc/flop-control/agent-token
sudo cp config/config.agent.example.json /etc/flop-control/agent.json
sudo cp config/config.dashboard.example.json /etc/flop-control/dashboard.json
sudo chmod 640 /etc/flop-control/*.json
sudo chown root:flopdash /etc/flop-control/*.json
```

Edit `dashboard.json`: replace the example Tailscale login and HTTPS origin with your own values. The server listens only on loopback. Its dashboard mode trusts the authenticated identity header supplied by Tailscale Serve, so keep the origin server private and use Tailscale access controls.

5. On a native Linux installation, install and start the two core services:

```bash
sudo cp systemd/flop-agent.service systemd/flop-control.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now flop-agent flop-control
sudo tailscale serve --bg --https=9443 http://127.0.0.1:8765
```

Open the private Tailscale URL configured as `public_origin`. For separate dashboard and GPU machines, carry the agent connection through a private tunnel and set `agent_url` accordingly; keep the same bearer token privately on both hosts. Never expose the raw agent port publicly.

For Windows/WSL, run the dashboard on the independent server and follow [docs/WINDOWS-CONTROL.md](docs/WINDOWS-CONTROL.md). Start/Stop route through the Windows controller when its configuration is present; otherwise the native Linux dashboard uses the authenticated agent. An incomplete Windows controller configuration fails closed. Do not enable FLOP services for automatic WSL boot if you want full shutdown to persist until an explicit GUI start.

6. Optionally install the three watcher units from `systemd/` and enable `flop-testnet-admission`, `flop-model-discovery` and `flop-model-qualification` after reviewing their behavior. Admission can submit sponsorship requests, and GPU qualification can download weights and temporarily use the GPU. Model switching remains disabled until explicitly enabled in the dashboard. See [docs/MODEL-MARKET.md](docs/MODEL-MARKET.md).

The admission watcher also runs the bounded [signer-fence recovery check](docs/SIGNER-RECOVERY.md) for the approved installation identity. It releases a fenced signer only after an exact finalized success is independently proven and rechecked by the worker's authenticated maintenance endpoint. Missing proof, a failed transaction, unsupported workers and changed identity approval remain blocked. The dashboard identifies this state as **Signer fenced**, separately from calibration.

## Validation

Run the Python suite with Python 3.11+ as a normal Linux/WSL user. Temporary test fixtures simulate root ownership; production permission checks still require root-owned miner keys.

```bash
python3 -m unittest discover -s dashboard -p 'test_*.py'
python3 -m unittest discover -s rpc -p 'test_*.py'
node --test dashboard/test-market-evidence.mjs dashboard/test-market-chain-records.mjs dashboard/test-rpc-readiness.mjs dashboard/test-voucher-evidence.cjs dashboard/test_chain_pages.cjs dashboard/test_testnet_ui.cjs dashboard/test_public_ui.cjs dashboard/test-signer-proof.mjs dashboard/test-signer-ui.cjs
```

Hardware admission, GPU calibration and end-to-end paid mining require a configured host and network admission. The synthetic preview does not validate those external conditions.

## Security and maintenance

Keep `miner.env`, signer files, keystore passwords, session/audit keys, token files, qualification receipts and runtime databases outside this checkout. `.gitignore` excludes common private and generated files. See [SECURITY.md](SECURITY.md) for the publication boundary and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for upstream components.

See [docs/CHANGELOG.md](docs/CHANGELOG.md) for this snapshot and unresolved upstream limitations. This is an operator integration, not a turnkey miner installer or a promise of admission, traffic, vouchers or profit.
