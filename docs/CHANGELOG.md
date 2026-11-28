# Publication snapshot — 28 November 2026

- Independent Windows control survives full Docker/WSL shutdown. Start is explicit; login does not load the model. Stop checks channels, active reservations, forwards and unrelated workloads before releasing the local runtime.
- Persisted host snapshots stay visible as historical statistics while the GPU machine is offline. The dashboard uses its own writable systemd state directory.
- Private observer RPC routes replace the unreliable public RPC. Readers validate genesis, synchronization, peers, block time and finality; the Explorer is an independent display reference, not an authorization source.
- Canonical rolling 24-hour settlement cache replaces fixed-size Explorer pagination. Scans persist atomic contiguous checkpoints, cover empty blocks, verify historical events, and catch up in bounded portions.
- Large Polkadot JSON balances are read exactly from decimal or hexadecimal representations. Worker startup still requires registration, funding and a measured healthy backend.
- Admission logs distinguish a stale saved check from a live result. GPU sampling pauses after an explicit stop. Registration/calibration captions now follow current miner evidence instead of a static placeholder.
- The public edition preserves its per-installation admission address, fixture-only ownership simulation, synthetic preview and English UI. Personal deployment instructions, identities, hosts, credentials, runtime state and operational logs are excluded.

## Upstream limitations

Review the current official package and manifest before deployment. This integration does not modify the upstream inference engine, network policy or transaction fees.

- [Backend sampling/capture report #1928](https://github.com/flop-labs/network/issues/1928): the 0.1.505 service derives an unsigned 64-bit sampling seed while the V2 runner stores seeds in signed 64-bit storage. Large seeds can overflow. A source audit and isolated integer test confirm the range mismatch; this repository does not claim a live-GPU reproduction of subsequent engine corruption or silently change deterministic seed derivation.
- [Evidence fee report #163](https://github.com/flop-labs/network/issues/163): operators report fees that can exceed small session payouts. Displayed miner payouts are gross TestFLOP, not net profit.
- [Testnet buyer enrollment report #1958](https://github.com/flop-labs/network/issues/1958): a healthy model catalog does not establish working new-wallet enrollment or actual miner traffic. Upstream HTTP failures remain external dependencies.

Registration, accepted calibration, ready sessions, gateway listing and paid finalized work are separate states. An active model may receive no customer sessions. The unscored opening and TestFLOP balances do not establish future voucher eligibility.
