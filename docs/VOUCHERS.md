# Testnet voucher accounting

The independent dashboard server displays cumulative earned vouchers and current holdings separately. Test-FLOP payouts and transfers into the wallet do not count as earned vouchers. The reviewed campaign was activated on 30 November 2026 with cutoff block 448,897; the reader obtains the campaign and cutoff from finalized chain state rather than assuming the display text is authoritative.

## Installation

The server needs Node.js with global `fetch`, the official CLI's compatible Polkadot libraries, and its existing private RPC at `http://127.0.0.1:19944`. It needs no signer, Docker engine or GPU. Copy `vouchers.py`, `voucher-read.cjs`, `voucher-evidence.cjs` and `vouchers.js` alongside `server.py` using the updated README installation command.

The default module directory is `/opt/flop-cli/0.10.4/node_modules`. Install and verify the official CLI separately. If the same reviewed libraries reside elsewhere, configure an absolute path with a `flop-control.service` drop-in:

```ini
[Service]
Environment=FLOP_VOUCHER_NODE_MODULES=/absolute/path/to/reviewed/node_modules
```

This repository does not download or update those packages automatically. The current reader deliberately accepts runtime 1014042 only. A runtime change requires review; it does not silently decode historical events with incompatible metadata.

## Evidence and persistence

Before reading balances, the reader verifies the Testnet genesis, a current finalized head, runtime, on-chain campaign, retained-mint cutoff and all three instrument descriptors. Earned totals come from finalized `ledger.Issued` events naming the configured miner account and one of the campaign's `Agent`, `MinerBlockReward` or `MinerInferenceFee` instruments.

Scanning starts at the campaign cutoff and resumes in contiguous chunks of at most 512 blocks, without a lifetime block-count cap. Each chunk verifies its prior checkpoint and final anchor before being committed. `/var/lib/flop-control/voucher-ledger.sqlite3` stores the checkpoint and issuance records, deduplicated by block hash and event index. Keep this database when updating source code.

Amounts remain exact integer strings across JavaScript, Python, SQLite and the browser. The descriptors must share an atomic unit and the chain must use 18 decimals. The combined quantity counts units; it is not a common monetary valuation of the three instruments.

`vouchers.json` is the last verified display snapshot. Both files are owner-only. A missing cache triggers historical reconciliation; earned totals stay unavailable until it catches up. Unavailable RPC, changed identity/runtime or failed verification retain the prior snapshot and mark it stale. Failed reads never become fresh zeros.

After catching up, the reader checks every 30 seconds. The UI labels observations older than 120 seconds as historical. Payments before the cutoff receive no retroactive voucher credit. Possible Mainnet rewards depend on separately published terms.
