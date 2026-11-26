# FLOP Miner

A private operator dashboard and Linux/WSL hardware agent for the FLOP testnet. Monitor the chain, prepare a GPU miner, track actual operating evidence and discover suitable models from one console.

![FLOP Miner overview](docs/screenshots/overview.png)

*Screenshots use the real English dashboard with synthetic preview data. They contain no operator wallets, private hosts or live earnings.*

## Features

- Testnet identity and finalized block verification, with explicit stale-data states.
- GPU utilization, memory, temperature, power, sampled energy and observed worker uptime.
- Fixed Start, Stop and Sponsor actions protected by an authenticated agent, an origin check, CSRF validation and a process lock.
- Admission tracking with persisted sponsor cooldowns and finalized registration checks.
- Live worker, backend, admission and discovery logs with credential redaction, pause and auto-scroll.
- SQLite operating statistics, exact integer GN/payment totals, receipt deduplication and a Europe/Berlin GN calendar.
- Model demand rankings verified against finalized settlement events, isolated GPU/TOPLOC qualification and guarded model switching with durable fallback recovery.
- An optional Windows supervisor to keep WSL reachable and start Docker Desktop at login.

![Model market and guarded selection](docs/screenshots/model-market.png)

The console keeps local GPU qualification, network calibration, gateway listing, worker receipts and finalized settlements separate. A backend request does not automatically count as paid network work. This snapshot targets the unscored testnet reviewed on 26 November 2026; Test-FLOP has no monetary value. Verify current operator requirements before use.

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
2. Prepare the installation contract in [docs/INSTALLATION.md](docs/INSTALLATION.md). It lists the expected files, reviewed image pins, local preflight evidence, process privileges and loopback session binding. Do not invent a successful preflight or reduce the registered context to make a model fit.
3. Install the dashboard and agent files from this checkout:

```bash
sudo install -d -m 755 /opt/flop-control
sudo cp dashboard/*.py dashboard/*.mjs dashboard/*.js dashboard/*.html dashboard/*.css /opt/flop-control/
sudo cp dashboard/chain-read.mjs dashboard/market-read.mjs dashboard/market-evidence.mjs /opt/flop-testnet/
sudo cp dashboard/backend_activity.py /opt/flop-testnet/
sudo cp integration/docker-compose.activity.yml /opt/flop-testnet/
```

The activity Compose overlay adds a transparent request counter around the official backend. It does not store prompts or responses. The supplied `integration/decode-policy.*` helpers are retained for package compatibility; the official package normally supplies them already. Keep the helpers matched to the installed release.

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

5. Install and start the two core services:

```bash
sudo cp systemd/flop-agent.service systemd/flop-control.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now flop-agent flop-control
sudo tailscale serve --bg --https=9443 http://127.0.0.1:8765
```

Open the private Tailscale URL configured as `public_origin`. For separate dashboard and GPU machines, carry the agent connection through a private tunnel and set `agent_url` accordingly; keep the same bearer token privately on both hosts. Never expose the raw agent port publicly.

6. Optionally install the three watcher units from `systemd/` and enable `flop-testnet-admission`, `flop-model-discovery` and `flop-model-qualification` after reviewing their behavior. Admission can submit sponsorship requests, and GPU qualification can download weights and temporarily use the GPU. Model switching remains disabled until explicitly enabled in the dashboard. See [docs/MODEL-MARKET.md](docs/MODEL-MARKET.md).

## Validation

Run the Python suite as a normal Linux/WSL user. Temporary test fixtures simulate root ownership; production permission checks still require root-owned miner keys.

```bash
python3 -m unittest discover -s dashboard -p 'test_*.py'
node --test dashboard/test-market-evidence.mjs
```

Hardware admission, GPU calibration and end-to-end paid mining require a configured host and network admission. The synthetic preview does not validate those external conditions.

## Security and maintenance

Keep `miner.env`, signer files, keystore passwords, session/audit keys, token files, qualification receipts and runtime databases outside this checkout. `.gitignore` excludes common private and generated files. See [SECURITY.md](SECURITY.md) for the publication boundary and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for upstream components.
