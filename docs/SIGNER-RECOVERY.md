# Signer-fence reconciliation

A worker can time out while waiting for a transaction that has already succeeded on chain. It then fences the signer to prevent unsafe nonce reuse. The worker's calibration response may report `invalid` and `is_ready: false` because of this fence; that response alone does not establish a model or GPU calibration failure.

The English console shows **Signer fenced – transaction reconciliation required** in the miner summary, readiness details and operating status. Cached measurements and a verified stopped state retain their own labels. An explicitly fenced signer cannot be displayed as ready even if a separate readiness field still says otherwise.

## Automatic recovery boundary

The existing admission watcher checks an authenticated local worker and runs `signer_recovery.py` only for the enabled, explicitly approved installation identity. Recovery shares the controller's process and file locks, so it cannot overlap Start, Stop or a model-switch operation. Approval is checked again after the chain proof and before requesting release.

1. Read the current fence status from the worker's authenticated `GET /internal/signer-fence` endpoint.
2. Read the private worker-owned fence record without following symlinks. Require exactly one current fence for the expected genesis, a matching SHA-256 digest and a supported version-3 durable signed attempt. The controller reads the original bytes into memory to verify the digest; it does not persist them or send them to the separate chain reader. Only public transaction selectors enter that reader.
3. Run `signer-proof.mjs` in the already reviewed, digest-pinned CLI image, with read-only mounts and no signer, keys or environment file. The reader verifies the private RPC's chain identity, peers, synchronization and finalized block freshness.
4. Require the complete mortal validity interval to be finalized, then scan at most 256 blocks with bounded concurrency. Match the exact transaction hash, signer, nonce, call hash and mortal era against canonical finalized history and the signed checkpoint. Only one `system.ExtrinsicSuccess` event scoped to that exact extrinsic supplies automatic release evidence.
5. Re-read the current fence digest. Send the exact digest and inclusion-block hash to the worker's authenticated `POST /internal/signer-fence` with `mode: reconcile`. The worker independently verifies its original signed bytes and canonical dispatch outcome and archives the original fence with the resolution.
6. Confirm the returned attempt identity, successful resolution and released signer state. Normal readiness and calibration checks then run again. A released signer alone does not prove that the model or session endpoint is ready.

An absent, pending, failed, ambiguous or unreadable outcome leaves the signer fenced. Legacy records, larger validity intervals and unsupported maintenance endpoints require operator review. Transient proof failures back off for 60 seconds; other unresolved results back off for five minutes. These checks do not infer success from an advanced nonce or an empty transaction pool.

Recovery does not send a replacement transaction, replay the original intent, settle a channel, delete a journal or restart the worker/backend. Existing session and settlement state must be reconciled separately before any retry. The upstream `recoverableInProcess` flag describes a separate captured-failure recovery path; it can be false while a supported durable `mode: reconcile` proof is available.

## Installation and private state

Install `signer_recovery.py` with the other Python modules in `/opt/flop-control`. Copy both `signer-proof.mjs` and `rpc-readiness.mjs` into `/opt/flop-testnet`, where the controller mounts the signerless reader. Use a reviewed worker that implements authenticated durable reconciliation and private version-3 signed-attempt records. An older worker is left blocked; this integration does not install or patch its image.

Keep the existing worker data volume, signer, session/audit keys, encrypted evidence and original fence/history together. Never remove the marker by hand or restart to try to clear it. The controller stores only bounded status and public transaction identifiers in private `/opt/flop-testnet/signer-recovery.json`. It does not record bearer headers, original signed bytes or raw error payloads. Treat this status as installation-specific and exclude it from publication, along with all original fence and audit files.

Disabling admission or stopping the miner also disables automatic reconciliation. A later account change requires a fresh explicit Start approval, as described in [INSTALLATION.md](INSTALLATION.md). See [SECURITY.md](../SECURITY.md) for the public/private file boundary.
