# FLOP Miner

**Preferred installation method**

Give your AI agent this repository and ask it to follow [AGENTS.md](AGENTS.md). The guide takes it through host discovery, GPU profile selection, private setup, and verification.

Monitor a FLOP testnet miner, see why orders are accepted or declined, and track finalized payouts, fees, and vouchers from a private operator dashboard.

**Linux / WSL2** · **NVIDIA RTX** · **FLOP testnet** · **Python 3.10+ for the preview**

[Try the dashboard](#try-the-dashboard) · [Install a miner](#install-a-miner) · [Choose an RTX profile](#choose-an-rtx-profile) · [Tour the dashboard](#tour-the-dashboard)

![FLOP Miner overview with worker status, finalized block, account balance, payouts, fees, and vouchers](docs/screenshots/overview.png)

The overview shows whether the worker is online and the chain is advancing. Payouts are gross Test-FLOP. Fees are actual network charges. Vouchers are counted from finalized issuance events.

## Try the dashboard

The preview runs locally with Python and synthetic data. You can explore it without a wallet, Docker, an NVIDIA card, or network access after cloning.

```bash
git clone https://github.com/Blindripper/flop-miner.git
cd flop-miner
python dashboard/demo.py
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Miner controls are disabled in the preview. Press Ctrl+C in the terminal to stop it.

## Install a miner

1. **Prepare the GPU host.** Use native Linux with the NVIDIA driver and NVIDIA Container Toolkit, or use WSL2 with the NVIDIA Windows driver and Docker Desktop's WSL2 engine. Confirm that Docker can access the GPU before downloading weights. [Docker GPU support](https://docs.docker.com/desktop/features/gpu/) · [NVIDIA CUDA on WSL](https://docs.nvidia.com/cuda/wsl-user-guide/)
2. **Install the official FLOP testnet package in `/opt/flop-testnet`.** Verify the published checksums and image digests, create a dedicated testnet identity, and run the full-context GPU and TOPLOC preflight. Use the published context and decode policy for the selected model. [Official testnet setup](https://docs.flop.network/docs/run-miner?network=testnet)
3. **Connect the private dashboard.** The installation guide covers the service files, private observer RPC, local credentials, and optional Windows controller. Keep the signer and runtime state on the GPU host. [Installation](docs/INSTALLATION.md) · [Private RPC](docs/PRIVATE-RPC.md) · [Windows controls](docs/WINDOWS-CONTROL.md)
4. **Confirm readiness.** Open **Turn admission** and look for the worker, registration, calibration, signer, and chain checks. Use **Activity** to follow a received order through inference and settlement. A calibrated miner can be idle while waiting for demand.

### Reference configuration

These settings describe the reviewed RTX 5080 deployment. Start with the official profile for your card and qualify changes locally.

| Setting | Reviewed value |
| --- | --- |
| GPU | GeForce RTX 5080 with 16 GB VRAM under WSL2 |
| Active model / fallback | Qwen/Qwen3-4B BF16 with qualified CPU weight offload / Qwen/Qwen3-1.7B |
| Full context and token limit | `MAX_MODEL_LEN=40960`, `MAX_NEW_TOKENS=40960` |
| GPU and CPU weight settings | `GPU_MEMORY_UTILIZATION=0.90`, `CPU_OFFLOAD_GB=3`, `VLLM_WEIGHT_OFFLOADING_DISABLE_UVA=1` |
| Session offers | 1,200-second maximum duration, up to 4 turns at the worker. The reviewed fee policy normally advertises one turn publicly. |
| Admission policy | Version 16. Standard public offer allows zero estimated loss. Trial eligibility, reserves, and pricing are evaluated separately. A one-turn channel needs at least 320 blocks remaining, plus 64 per additional turn. |
| Reviewed package images | Worker `0.1.603`, backend `0.1.558`, CLI image `0.1.650` with CLI `0.11.0` and SDK `0.15.1`. Record and pin the full image digests locally. |
| Chain access | Testnet runtime reviewed at `1014049`. Private observer through local port `19944`. Session listener binds to `127.0.0.1`. |

Use the live policy panel and current network terms when sizing a budget. A model change needs a full local GPU/TOPLOC qualification and accepted network calibration. Wait for finalized clearance of outstanding work before switching.

## Choose an RTX profile

Use the card's **dedicated VRAM**. Windows shared GPU memory does not count towards the official package requirement. Spare VRAM also matters when the GPU drives the desktop.

| Dedicated VRAM | Example GeForce cards | What to try |
| --- | --- | --- |
| 24–32 GB | RTX 3090, RTX 4090, RTX 5090 | Start with the official Qwen3-8B pack if Docker sees the documented 23,774 MiB minimum and full preflight passes. |
| 16 GB | RTX 4060 Ti 16GB, RTX 5060 Ti 16GB, RTX 5070 Ti, RTX 5080 | Start with the published Qwen3-1.7B profile. Consider the 4B offload variant after qualifying it on that exact host. |
| 12 GB | RTX 3060 12GB, RTX 4070, RTX 5070 | Try a published smaller profile only if its full-context GPU/TOPLOC preflight passes with your desktop load. |
| 8–10 GB | RTX 4060, RTX 3080 10GB, RTX 5060 | The documented 8B pack exceeds this capacity. Operate only with a published smaller profile that passes full qualification on your host. |

Offload moves some model weights into system RAM. It changes latency and resource use, so repeat the full-context preflight and a sustained workload test while using the display normally. A black screen or monitor signal loss calls for checking host driver and GPU event logs before resuming that workload. [Official 8B pack requirements](https://flop.network/releases/cli/miner-pack-testnet-20261128/README.md) · [NVIDIA RTX specifications](https://www.nvidia.com/en-us/geforce/graphics-cards/50-series/)

## Tour the dashboard

### Turn admission

![Turn admission with the public break-even offer, operating reserve, and readiness checks](docs/screenshots/turn-admission.png)

Check the estimated minimum buyer budget and available operating reserve.

![Order progress for a channel declined because too few blocks remained](docs/screenshots/order-progress.png)

**Order progress** follows a channel through admission, inference, and settlement or refund. This example shows an order with 96 blocks remaining against a 320-block minimum.

### Activity and captured content

![Activity with grouped session rows, gross payout, actual fees, net payout, and standalone backend calls](docs/screenshots/activity.png)

Open a row to inspect receipts and available request content. Calls link to a session only when the exact ID is present. Preflight, manual, or other unbound backend calls appear on their own. An HTTP client disconnect cancels its pending inference at the next scheduler boundary in the reviewed backend variant. The same worker can continue serving later requests. [Activity and routing](docs/ACTIVITY-AND-ROUTING.md)

### Market and models

![Market dashboard comparing finalized demand, provider counts, and local GPU qualification](docs/screenshots/model-market.png)

Compare finalized demand and observed payouts against the number of providers and local GPU compatibility. More demand can coincide with more competition. A qualified model and a gateway listing are prerequisites for some work, and routing determines which miner receives it. [Model market and switching](docs/MODEL-MARKET.md)

### Balance and vouchers

![Voucher panel showing earned units, current holdings, and the block reward, inference, and agent breakdown](docs/screenshots/wallet-vouchers.png)

Use the voucher source breakdown to measure finalized inference and block reward issuance. **Total earned** counts issuance. **Current holdings** can change with transfers. Campaign eligibility starts at block **448,897**. Test-FLOP has no monetary value. Any mainnet rewards depend on separate terms. [Voucher accounting](docs/VOUCHERS.md)

All screenshots use the local preview with synthetic data.

## Maintenance and validation

Keep `miner.env`, keystores, signer material, private RPC or SSH settings, tokens, logs, receipts, and databases outside the repository. Authenticated request previews redact credentials and keep bounded content in backend memory for up to 24 hours. Restarting the backend clears the cache. [Security](SECURITY.md) · [Changelog](docs/CHANGELOG.md)

Run the checks from the repository root on Linux or WSL2 with Python 3.11+ and Node.js 22+.

```bash
python3 -m unittest discover -s dashboard -p 'test_*.py'
python3 -m unittest discover -s rpc -p 'test_*.py'
node --test dashboard/test-*.mjs dashboard/test-*.cjs dashboard/test_*.cjs
python3 integration/test-inference-cancellation.py
```
