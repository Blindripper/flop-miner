# Independent Windows / WSL control

This optional layout keeps the dashboard and its private observer on an independent Linux server. The GPU stack runs in WSL2 with Docker Desktop. A small Windows process remains reachable when the GPU runtime is fully shut down.

## Configuration

Install `dashboard/windows_controller.py` and `dashboard/windows_supervisor.py` together, for example in `C:/ProgramData/FlopControl`. Install `dashboard/windows-command.py` with the Linux agent in `/opt/flop-control`.

Copy `config/config.windows-controller.example.json` to a private location and replace every installation-specific path and `ssh_target`. Create a strong Windows bearer token locally and keep an identical private copy on the dashboard server; never commit either copy. Provision and pin the SSH identity locally with minimal reverse-forward permissions. No keys, tokens or live host configuration are supplied.

The controller listens only on Windows loopback `127.0.0.1:8768`. Its strict, authenticated SSH tunnel exposes only server loopback `127.0.0.1:18768`. The example dashboard configuration is `config/config.dashboard.windows.example.json`. The agent still has its own separate token and private reverse tunnel, normally server loopback port 18766. Configure those network routes separately; the example files do not create tunnels or open firewall ports.

The implementation currently targets WSL distribution `Ubuntu-24.04`, `/opt/flop-control`, the `flop-testnet-01` Compose project and the named FLOP systemd units. Review these fixed invariants for your installation. Keep the agent's private observer tunnel available on explicit start. Do not enable the FLOP agent/watchers/tunnels for arbitrary WSL boot if preserving an explicit stop is required.

## Startup

Run the controller with Python 3.10+ (the validated installation used Python 3.12):

```powershell
pythonw.exe C:/ProgramData/FlopControl/windows_controller.py --config C:/ProgramData/FlopControl/config.json
```

For current-user login startup, run `windows/register-startup.ps1` with explicit `-Pythonw`, `-Controller` and `-Config` paths. It creates a shortcut in the user's Startup folder, without administrator rights or a scheduled task. It registers only the controller; login does not start Docker, WSL, a GPU probe or the model. Do not enable another legacy Docker/WSL autostart in parallel if a cold stopped state is required. Independently ensure your authenticated private network and dashboard server can reconnect after a reboot.

## Controlled lifecycle

- Start checks Docker on Windows and inside WSL, restores any explicitly authorized optional tunnel, starts the FLOP units, validates the private RPC and uses the fixed miner action bridge. The backend must be measured and healthy before a funded registered worker starts.
- Stop persists a pause marker, checks finalized compute obligations, active reservations and forwards, stops worker/backend and FLOP services, and verifies unrelated Docker/WSL workloads before closing Docker Desktop and WSL. Unknown commitments or unrelated active work block global shutdown. It confirms the runtime processes are absent before reporting full stop.
- The Windows controller and SSH connection remain available after full stop; neither holds GPU model memory. The server retains historical host statistics in its dedicated state directory and marks them as cached.

`allow_pause_rng_tunnel` defaults to false. Enabling it is an explicit opt-in to temporarily stop the additional `cdeterministicrng-tunnel` service in the same WSL environment. Its restart intent is persisted and restored at the next explicit start. Do not enable this option for a service you do not own or have permission to pause.

The native Linux configuration omits the two Windows controller fields and sends fixed actions directly to the authenticated Linux agent. Native Linux stop does not claim to stop a Windows VM or unrelated host processes.

Container shutdown has a 165-second outer budget for sequential 45-second service stops and verifies the resulting inventory independently. A CLI timeout alone is not a completed stop. Repeating Stop after Docker has exited still shuts down leftover FLOP helper services without waking an already stopped distribution. Idle PackageKit or snapd processes are accepted only after their own APIs confirm no active transactions/changes. Full Windows stop requires both relevant processes and running WSL distributions to disappear.
