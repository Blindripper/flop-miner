# Install FLOP Miner with an AI agent

Use this file as the installation runbook for [Blindripper/flop-miner](https://github.com/Blindripper/flop-miner). Start with host discovery. Choose a deployment layout and a verified model profile for that host, then install and validate each component in order. The repository supplies the private dashboard, hardware agent, readers and overlays. Obtain the upstream FLOP node, miner images and model artifacts through the official Testnet operator instructions.

An operator can start with the following request.

> Install the FLOP Miner testnet dashboard from this checkout using AGENTS.md. Inspect my hosts first, adapt the configuration to the available GPU and network, preserve existing miner state, and verify each service. Keep credentials on the machines that use them.

## 1. Discover the hosts and select a layout

Record a private inventory of the dashboard host, GPU host and observer host. One machine can fill multiple roles. Record the repository commit selected for installation. Inspect an existing deployment before proposing a fresh install.

| Discover | What to decide |
| --- | --- |
| OS, architecture, Python, service manager and privilege | Use a Linux host with systemd for the services. On Windows identify the exact WSL2 distribution, confirm systemd inside it, and verify Docker Desktop integration for that distribution. Confirm the Windows controller can run in the interactive user's environment. |
| GPU model, driver, dedicated and free VRAM | Use `nvidia-smi --query-gpu=index,name,memory.total,memory.free,driver_version --format=csv` when the GPU runtime is already active or the operator has requested a start. Check which GPU drives the desktop. Confirm the chosen device is visible from Docker. |
| CPU architecture, system RAM and disk | Check supported image architecture, available RAM, model-cache capacity, Docker data space and archival chain storage. Include weight offload and desktop workloads when sizing headroom. |
| Existing services, containers and private state | Identify the current Compose project, active endpoint, wallet, model, reservations, pause state, checkpoint caches and unrelated workloads. Record existence and permissions of secret files locally. |
| Network and private access | Identify the existing synchronized archival observer, routing between hosts, authenticated dashboard origin, allowed operator login and unused local ports. Find established private routes before provisioning new ones. |

On Linux, use `docker compose version`, `systemctl --version`, `free -h` and `df -h` for the relevant filesystems. On Windows, start with `wsl --list --verbose` and Windows process status. An explicit full stop must survive discovery and polling. Leave WSL, Docker and GPU probes inactive while a confirmed pause is in effect.

| Layout | Placement |
| --- | --- |
| UI preview | Run `python dashboard/demo.py` from the checkout and open `http://127.0.0.1:8765`. It serves synthetic status, activity and voucher data with miner controls disabled. |
| Native Linux, one machine | Run the agent and dashboard as separate services on the GPU host. The dashboard uses the local agent. Use the fixed agent lifecycle actions described below. Put the archival observer here only if the host has adequate storage and uptime. |
| Native Linux, separate dashboard | Run the agent on the GPU host and the dashboard on the always-on host. Give both hosts a private loopback route to the same observer. Forward the agent to dashboard loopback. |
| Windows with WSL2 | Run the agent, Docker and the GPU backend in WSL2. Put the dashboard on an independent Linux host. Run the independent Python controller on Windows so the dashboard can request a start after Docker and WSL have stopped. |

Use [README.md](README.md) for the documented reference profile and RTX tiers. Use the [official Testnet operator guide](https://docs.flop.network/docs/run-miner?network=testnet) and [published release manifest](https://flop.network/releases.json) to verify package, registry and calibration requirements before installing. Repository examples describe a reviewed snapshot. Compare their versions and compatibility checks to the actual verified package.

## 2. Establish trust and preserve local state

- Read [SECURITY.md](SECURITY.md). Keep private files, operator-specific settings, request content and local evidence outside Git. Store each bearer token in its own protected file and provision copies only between the service endpoints that share it. Avoid printing tokens, full process environments, rendered Compose configuration, SSH key contents or raw logs.
- Reuse the operator's existing dedicated Testnet identity when updating an installation. Before changes, preserve the current environment, image pins, qualification records, accepted backend proof, last-known-good profile, signer fence/history, and durable accounting checkpoints. Keep backups private and record the service revisions needed to restore them. A fresh install creates a new dedicated identity through the official flow.
- Run privileged operations only on the host that owns the service. Put a verified SSH host key and scoped forwarding identity in private paths. Use strict host-key checking and loopback forwarding. Keep GPU/session and observer listeners private. Expose a session endpoint to FLOP using the official verified HTTPS ingress flow, separate from the operator dashboard.
- Review current finalized commitments before stopping the worker, replacing runtime files or swapping a model. Keep the system's operation lock and supported Stop action in the path. Treat unavailable chain state, uncertain signing outcomes and unrelated live Docker/WSL workloads as blockers for the affected action.

## 3. Bring up the private Testnet observer

Follow [docs/PRIVATE-RPC.md](docs/PRIVATE-RPC.md) to use or install a verified, synchronized **archival** observer. Install it from the official package and raw chain specification. The observer needs no miner signer. The expected Testnet genesis in this checkout is `0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800`.

| Consumer | Expected route |
| --- | --- |
| Python dashboard and agent on their respective Linux hosts | `http://127.0.0.1:19944` |
| Read-only CLI containers | `http://host.docker.internal:19944` |
| Worker container | `ws://host.docker.internal:19944` |

On separate hosts, adapt [systemd/flop-rpc-tunnel.service](systemd/flop-rpc-tunnel.service) with private paths and the actual observer destination. On native Docker, verify the host-gateway mapping and private reachability from the actual reader and worker networks. A loopback listener may be reachable from the host but absent from the container namespace. Use a scoped private bridge route if required. Test both HTTP and WebSocket on their actual routes. Keep all private RPC paths separate from public ingress.

Query genesis, `system_health`, the finalized head and its block timestamp. Verify peers, synchronization, freshness and advancing finality. Prove historical state is retained by reading a finalized historical block and its events. Let [dashboard/rpc-readiness.mjs](dashboard/rpc-readiness.mjs) enforce the repository's readiness checks. A public Explorer or official RPC can help diagnose a shared pause. The miner and its readers continue to require their approved private observer.

If requested, install the [observer watchdog](rpc/watchdog.py) with [its service](systemd/flop-rpc-watchdog.service) and [timer](systemd/flop-rpc-watchdog.timer) on the observer host. Review its target container and restart conditions before enabling it.

## 4. Install the upstream miner and qualify the GPU

1. Prepare native Linux with the NVIDIA driver, Docker Compose and NVIDIA Container Toolkit. For WSL2 use the NVIDIA Windows driver and the WSL2 Docker Desktop engine with integration enabled for the selected distribution. Keep the Linux display driver out of WSL. Verify GPU passthrough before downloading weights.
2. Obtain the official Testnet miner package. Verify the vendor's checksum and image digests. Install its Compose files, model/decoder helpers and private runtime data under `/opt/flop-testnet`. Compare the expected package layout to [docs/INSTALLATION.md](docs/INSTALLATION.md) and [dashboard/miner_runtime.py](dashboard/miner_runtime.py).
3. Keep the package's public account descriptor local and the root-owned `signer`, `session-keys/enclave.seed` and `audit-keys/evidence.key` inaccessible to group and other users. Verify permissions and ownership without reading the key contents. Retain the package's secure inference and session credentials on the GPU host.
4. Configure `miner.env` for `FLOP_NETWORK=testnet`, `COMPOSE_PROJECT_NAME=flop-testnet-01`, `FLOP_RPC=ws://host.docker.internal:19944`, `SESSION_BIND_IP=127.0.0.1` and empty `DA_URL`. In `reviewed-pins.json`, map `cli`, `miner-worker` and `miner-vllm-toploc` to the exact tag-and-digest values in `FLOP_CLI`, `FLOP_WORKER_IMAGE` and `FLOP_BACKEND_IMAGE`. Use the verified tag-and-digest references accepted by the code.
5. Select a published model and precision from the registry based on **free dedicated VRAM** at normal desktop load. Treat published minimum memory as the entry point. The reference RTX 5080 settings document one qualified system. On a constrained host start with the published Qwen3-1.7B profile when its preflight fits. Try the official 8B pack on a larger card only when its documented minimum and the full local tests pass. Preserve the published model root, decode policy and full token limits.
6. Measure a stock or candidate profile with the official full-context GPU and TOPLOC preflight. A smaller prompt or a weight-only check cannot establish full-context capability. Save the measured `backend-preflight.json` for the active profile and inspect the backend's model, precision, policy hash and serving limits. For additional profiles use the isolated qualification workflow in [dashboard/model_qualification.py](dashboard/model_qualification.py) and [docs/MODEL-MARKET.md](docs/MODEL-MARKET.md). The root-owned private certificate in `qualified-models.json` must match the runtime environment and the image pins as checked by [dashboard/model_switch.py](dashboard/model_switch.py). Generate evidence from a real probe.
7. Test a representative sustained inference while tracking free VRAM, temperature, power and the normal desktop workload. If the driver resets, the screen loses signal, the backend runs out of memory or health stops advancing, capture bounded driver/GPU diagnostics and return to a proven profile or lower documented GPU memory budget with fresh qualification. Keep the published context and decode policy intact. On Windows compare the time of the incident to Display, NVIDIA driver and system hardware events.

Use the tested small model as the fallback. Record the chosen GPU, measured peak memory, model and policy hashes, full-context result and backend image digest in a private deployment record. [Reference configuration](README.md#reference-configuration) · [RTX profile selection](README.md#choose-an-rtx-profile)

## 5. Install the dashboard and integration on the correct hosts

Run the source-copy commands in [docs/INSTALLATION.md](docs/INSTALLATION.md) from the selected checkout. Install the same revision of the Python and frontend files under `/opt/flop-control` on each host that runs a service. Install the signerless chain readers and backend wrapper under `/opt/flop-testnet` on the GPU host. Configure private JSON and token files under `/etc/flop-control` using [the example files](config/).

| Component | Install and configure |
| --- | --- |
| GPU agent | [server.py](dashboard/server.py) in agent mode via [flop-agent.service](systemd/flop-agent.service) and [agent configuration](config/config.agent.example.json). By default it listens at `127.0.0.1:8766` and runs with the local privileges needed for Docker and the miner. |
| Dashboard | The same server in dashboard mode via [flop-control.service](systemd/flop-control.service), running as `flopdash` at `127.0.0.1:8765`. Use [Linux configuration](config/config.dashboard.example.json) or [separate Windows configuration](config/config.dashboard.windows.example.json). Preserve `StateDirectory=flop-control` and the read-only system protection. |
| Browser access | Use authenticated Tailscale Serve and restrict access to intended operators. Set `allowed_logins` and the exact HTTPS `public_origin`, including a nondefault port. The application trusts `Tailscale-User-Login` only from the private proxy. Mutating browser calls use the exact origin and a fresh CSRF token. Keep raw origin listeners inaccessible to other clients. |
| Remote GPU agent | Forward dashboard loopback (for example `127.0.0.1:18766`) to GPU-agent loopback `127.0.0.1:8766` using an independently configured private tunnel. Set `agent_url` accordingly. The bearer token file and route are distinct from the Windows-controller settings. |
| Independent Windows controller | Install [windows_controller.py](dashboard/windows_controller.py) and [windows_supervisor.py](dashboard/windows_supervisor.py) together and the WSL-side [windows-command.py](dashboard/windows-command.py) with the agent. Configure [the Windows example](config/config.windows-controller.example.json), including actual Docker and Python paths, private token and pinned SSH key. Controller loopback port `8768` is forwarded to dashboard loopback `18768`. Install the observer tunnel and agent-forward service in WSL when applicable. [Windows installation and login startup](docs/WINDOWS-CONTROL.md) |
| Server chain accounting | Install Node.js with global `fetch` and the verified CLI-compatible Polkadot packages on the dashboard host. In this revision [voucher-read.cjs](dashboard/voucher-read.cjs) and [miner-fee-read.cjs](dashboard/miner-fee-read.cjs) load modules from `/opt/flop-cli/0.10.4/node_modules`. Confirm that `flopdash` can read those modules and reach the local observer. Check the actual reader source for dependency paths and chain schema checks when using another revision. |

On native Linux, the agent API accepts the fixed `start` and `stop` actions at its local authenticated `POST /api/action` endpoint with a JSON body such as `{"action":"start"}`. Read the agent token from its private file inside the calling process and keep it out of command arguments and output. In this revision the dashboard's browser Start/Stop proxy requires a configured Windows controller and returns HTTP 503 without it. Use the local agent API for native lifecycle control. Test the route your deployment actually uses.

For Windows, the checked-in supervisor expects `Ubuntu-24.04`, `/opt/flop-control`, `flop-testnet-01` and the FLOP service names it starts. Compare these with the host. A different distribution or path needs coordinated changes to the deployment and its local controller code. Configure startup with [windows/register-startup.ps1](windows/register-startup.ps1) when requested. Register only the controller. A full stop relies on FLOP services staying disabled for arbitrary WSL boot. Keep unrelated tunnel pause behavior disabled unless the operator authorizes it.

### Integrations and automation

| Capability | Enable and verify |
| --- | --- |
| Backend counters and request content | Install [docker-compose.activity.yml](integration/docker-compose.activity.yml) and [backend_activity.py](dashboard/backend_activity.py). Verify the backend remains healthy and the authenticated proxy can read the capture API. The cache keeps redacted content in memory for up to 24 hours within its bounded storage and clears on restart. |
| Worker fee guard | If the upstream bytes match the reviewed worker, follow the guarded patch procedure in [docs/INSTALLATION.md](docs/INSTALLATION.md). [apply-worker-policy.py](integration/apply-worker-policy.py) verifies both hashes. Install the [fee-guard overlay](integration/docker-compose.fee-guard.yml) and the related modules. Verify policy, reserves and order timing through [configure-fee-policy.py](dashboard/configure-fee-policy.py) and the admission panel. Enable a fee trial only if it matches the operator's intended budget. |
| Qwen3-4B offload and disconnect handling | Use the [offload overlay](integration/docker-compose.offload.yml) and [backend patcher](integration/patch-inference-cancellation.py) only with the verified matching upstream backend and profile. Qualify 3 GB explicit-copy offload on the target GPU and record the real tokenizer replay, full-context TOPLOC proof and the two runtime file hashes required by [model_offload.py](dashboard/model_offload.py). The regular qualifier does not automatically produce an offload certificate. Use the stock fallback if this evidence is unavailable. Use the isolated [disconnect probe](integration/probe-inference-cancellation.py) to confirm the requested inference exits and a later request still produces TOPLOC evidence. |
| Automatic admission and signer recovery | Install [the admission unit](systemd/flop-testnet-admission.service) when the operator wants auto-admission. It uses the approved local account, verified backend and fresh chain state before acting. Stop on finality uncertainty, sponsorship cooldown or mismatched identity. For fenced signing, follow the exact proof and reconciliation process. [Signer recovery](docs/SIGNER-RECOVERY.md) |
| Model discovery, qualification and selection | Install [discovery](systemd/flop-model-discovery.service) and [qualification](systemd/flop-model-qualification.service) when desired. Qualification downloads weights and uses the GPU in an isolated maintenance window. Keep automatic switching off during bring-up. Later switch only after local qualification, fresh market evidence and finalized clearance of outstanding work. [Model market](docs/MODEL-MARKET.md) |

Review the final Compose configuration with `docker compose ... config --quiet`, using the actual environment and installed overlay files in their repository order. Start the dashboard and agent through their service manager after validating their configs. Start only the miner components needed for the current stage. An unfunded or unregistered miner normally starts with the backend while awaiting admission.

## 6. Verify dashboard features and mining readiness

Check and report each row as **passed**, **blocked**, or **pending**. Identify the source, last observation time and specific blocker. Use read-only status at each gate before proceeding to live actions.

| Check | Evidence to collect |
| --- | --- |
| UI and access | The configured private origin serves the English dashboard and the intended operator can reach it. Unauthenticated origin/API requests are rejected and services listen on their expected loopback ports. Check all navigation sections, including live logs. |
| Host and backend | Agent snapshot is fresh and matches the installed network, GPU and model. Verify the installed image digests, model identity, TOPLOC proof, health and capture status. Historical and disconnected states have explicit labels. |
| Finality and accounting | Private observer is healthy. Fees come from finalized miner-signed transactions. Vouchers reconcile finalized campaign issuance and display earned totals separately from holdings. A partial checkpoint stays marked incomplete. [Voucher accounting](docs/VOUCHERS.md) |
| Admission | Finalized registration, funded operating reserve, accepted calibration, correct session identity and an available signer support readiness. Check the signed public session proof through the official flow and confirm gateway admission separately. Respect sponsor cooldowns and approved wallet identity. |
| Progress and activity | Verify grouped session receipts, chain fees, settlements and buyer refunds through exact identifiers. Unbound backend requests stay visible on their own. Verify captured content from a synthetic/authorized test. Backend checks, calibration, paid settlements and voucher issuance are different evidence. [Activity and routing](docs/ACTIVITY-AND-ROUTING.md) |
| Lifecycle | During an authorized maintenance window, submit Start/Stop through the appropriate agent or Windows controller and check completed operation status. A safe Stop needs complete finalized channel, reservation and forward evidence. Verify unrelated workloads stay up. For Windows full stop confirm Docker and WSL are stopped while the independent controller and cached dashboard remain reachable. |
| First paid work | Report observed settlement and voucher evidence when it exists. An online and calibrated worker can wait for demand. Keep a pending first paid order distinct from failed local installation. |

For source changes or a rebuilt installation, run these regression checks from the repository root in an isolated environment with Python 3.11+ and Node.js 22+.

```bash
python3 -m unittest discover -s dashboard -p 'test_*.py'
python3 -m unittest discover -s rpc -p 'test_*.py'
node --test dashboard/test-*.mjs dashboard/test-*.cjs dashboard/test_*.cjs
python3 integration/test-inference-cancellation.py
```

Preview the UI with `dashboard/demo.py` before connecting a live miner. Test the key views against the deployed services afterwards. Fixture or preview results do not replace GPU, chain or transport evidence.

## 7. Maintain or restore a deployment

- Keep the dashboard's `/var/lib/flop-control` SQLite ledgers and last host snapshot, the agent's private statistics and session-evidence files under `/opt/flop-control`, and the miner's model-market database, audit evidence and qualification state under its runtime directory. Use a consistent backup method for active SQLite files. Save the Windows controller state and pause marker where applicable.
- If an update fails after a safely cleared stop, restore the previous source revision, exact image digests, environment, verified model profile and compatible state together. Use [dashboard/model_recovery.py](dashboard/model_recovery.py) for the model switch's durable recovery path. Preserve signer fences and original evidence. Verify private RPC, backend and service health before using the restored worker.
- Keep cache freshness visible after failure. Investigate timeouts and disconnected clients with the request/session evidence that exists. A shared chain halt awaits renewed finality. An unavailable Explorer can coexist with a healthy private RPC. Do not retry an uncertain signed action without a fresh reconciliation.
- Finish with the private deployment record. Include the commit, host roles, GPU profile, service and route checks, backup/recovery location identifiers and pending external admission or paid-work evidence. Provide a sanitized summary to the operator.
