# Publication snapshots

## 8 December 2026

- The English dashboard groups activity by session and displays backend-only calls separately. The preview loads request and response text on demand from an authenticated, bounded, in-memory cache.
- Order progress shows admission decisions, inference evidence, finalized settlement and buyer refunds. Fee totals use finalized events for transactions signed by the miner, including failed calls. Earned vouchers and current holdings have separate totals.
- The reviewed worker fee policy adds budget, reserve, remaining-duration and trial checks. The version-pinned worker overlay verifies the SHA-256 of both the upstream and patched bundle.
- The reviewed Qwen3-4B BF16 backend supports 3 GB explicit-copy CPU weight offload and aborts a disconnected client's scheduled inference. The qualification evidence includes the full context, tokenizer replay and the runtime hashes.
- The README adds six screenshots from the synthetic preview and explains profile selection across NVIDIA RTX VRAM tiers.

## 30 November 2026

- Signer-fence recovery now independently proves an exact successful transaction in finalized canonical history before using the worker's authenticated durable reconciliation endpoint. Identity approval, private fence digest, call, nonce, validity interval and scoped dispatch outcome are checked; unknown and failed outcomes stay fenced. Recovery archives the worker's original record without replaying transactions or restarting the miner.
- The English UI identifies signer fencing separately from calibration in the miner summary, operation status and readiness details. Stopped, cached and failed-poll observations retain their own states. Empty container displays also distinguish stopped services from an unconfigured miner.
- Voucher campaign display replaces the old unscored-launch captions. The independent server reconciles finalized `ledger.Issued` events for all three campaign instruments, with exact integer totals, separate holdings, bounded contiguous scanning and durable private checkpoints. RPC/runtime/identity failures retain the last verified observation and mark it historical.
- Lightweight membership reads make normal registration/calibration polling independent of a full channel scan. Stop and model-switch clearance still require complete fresh channel/reservation/forward evidence. Full channel enumeration now uses sequential pages and retains explicitly dated historical results.
- RPC observations verify finalized block time and distinguish local finality lag, brief synchronization and shared Testnet pauses. Explorer failure does not automatically invalidate a current private observer. An optional rate-limited watchdog restarts only a proven local observer stall after two advancing canonical official comparisons.
- Controlled shutdown allows sequential Compose dependencies enough time and independently verifies the resulting container inventory. Windows stop can finish helper-service cleanup after Docker has already stopped, checks idle PackageKit/snapd explicitly, and requires both runtime processes and running distributions to be absent before confirming full stop.
- The English publication preserves per-installation identity approval, configurable SSH targets, native Linux lifecycle routing and isolated test fixtures. Voucher dependencies can be supplied through an explicitly configured module directory.
- UI labels and [activity/routing documentation](ACTIVITY-AND-ROUTING.md) distinguish gateway-listed miners from distinct paid miners and buyers in 24 hours. A listing, a calendar zero or a backend-process counter does not establish lifetime work or explain a particular gateway selection decision. Synthetic examples contain no live operator identities or earnings.
- The new reviewed backend/profile observations do not turn GPU memory estimates into qualification. The registered full context and actual GPU/TOPLOC evidence remain mandatory; no model is made eligible merely because its weights fit.

Validation for this publication: 148 dashboard Python tests and 13 observer-watchdog tests passed under Linux as a normal user; nine Node test files passed. The synthetic preview served its updated status and UI assets successfully. Gitleaks found no secrets in the publication tree. These checks do not claim a new end-to-end paid GPU session or explain private gateway routing decisions.

## 28 November 2026

- Independent Windows control survives full Docker/WSL shutdown. Start is explicit; login does not load the model. Stop checks channels, active reservations, forwards and unrelated workloads before releasing the local runtime.
- Persisted host snapshots stay visible as historical statistics while the GPU machine is offline. The dashboard uses its own writable systemd state directory.
- Private observer RPC routes replace the unreliable public RPC. Readers validate genesis, synchronization, peers, block time and finality; the Explorer is an independent display reference, not an authorization source.
- Canonical rolling 24-hour settlement cache replaces fixed-size Explorer pagination. Scans persist atomic contiguous checkpoints, cover empty blocks, verify historical events, and catch up in bounded portions.
- Large Polkadot JSON balances are read exactly from decimal or hexadecimal representations. Worker startup still requires registration, funding and a measured healthy backend.
- Admission logs distinguish a stale saved check from a live result. GPU sampling pauses after an explicit stop. Registration/calibration captions now follow current miner evidence instead of a static placeholder.
- The public edition preserves its per-installation admission address, fixture-only ownership simulation, synthetic preview and English UI. Personal deployment instructions, identities, hosts, credentials, runtime state and operational logs are excluded.

## Upstream limitations

Review the current official package and manifest before deployment. This integration does not modify the upstream inference engine, network policy or transaction fees.

- [Backend sampling/capture report #1928](https://github.com/flop-labs/network/issues/1928): this historical report concerns the 0.1.505 service's unsigned/signed 64-bit seed mismatch. It is not a claim that the same failure persists in every later backend. Review the exact installed release; this integration does not alter deterministic seed derivation.
- [Evidence fee report #163](https://github.com/flop-labs/network/issues/163): operators report fees that can exceed small session payouts. Displayed miner payouts are gross TestFLOP, not net profit.
- [Testnet buyer enrollment report #1958](https://github.com/flop-labs/network/issues/1958): a healthy model catalog does not establish working new-wallet enrollment or actual miner traffic. Upstream HTTP failures remain external dependencies.

Registration, accepted calibration, ready sessions, gateway listing, paid finalized work and voucher issuance are separate states. An active model may receive no customer sessions. Test-FLOP balances and payments before the finalized campaign cutoff do not establish voucher issuance or future Mainnet eligibility. The precise cause of a miner's non-selection requires gateway evidence beyond the public catalog and settlement counts.
