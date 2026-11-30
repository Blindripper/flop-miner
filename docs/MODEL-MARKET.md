# Model discovery, qualification and selection

Discovery reads the official release manifest, finalized model registry, gateway catalog and settlement market every five minutes. It verifies receipts against finalized chain events and excludes buyer/miner self-trades. Exact u128 values remain decimal strings.

The source is the configured private archival observer, never a public-RPC fallback. An atomic schema/genesis-bound SQLite cache retains a rolling 24-hour window with no fixed total receipt-count limit. It scans at most 2,048 finalized blocks per portion, including empty blocks, with bounded read-only RPC batches. Contiguous block/hash checkpoints survive restarts. Catch-up continues after one second; a caught-up scanner waits five minutes. See [PRIVATE-RPC.md](PRIVATE-RPC.md).

The GUI exposes `coverage.through_block`, `target_block` and `remaining_blocks`. A partial window, source error, invalid historical proof, gap or stale observation blocks demand-based automatic decisions. A model's provider count, registered capacity and total task counters do not represent customer demand. Different buyer/miner addresses do not prove independent economic ownership.

**Gateway-listed miners** counts distinct `miner_address` values in the current gateway's `x-flop.price_sources` for the model. The caption below it separately reports distinct buyers and paid miners from verified 24-hour settlements. These counts can differ because a listed miner may have received no payment in that period. They are not a public view of the gateway's scheduling decisions. See [Activity counters and gateway routing](ACTIVITY-AND-ROUTING.md) for examples and diagnosis steps.

The GPU qualifier checks a revision-pinned checkpoint, published decode policy, full context window and a BF16 weights/KV memory lower bound before downloading a candidate. A candidate that fits receives an isolated, signerless GPU/TOPLOC test during a free maintenance window. Qualification is not network calibration.

Automatic selection starts disabled. It requires a locally qualified alternative, complete fresh data, at least five settlements, three buyers and two miners in the 24-hour window, at least 25% estimated fee advantage, three distinct discovery observations and six hours since the previous switch.

The estimated fee scenario uses the finalized median fee per GN, capped at the registry rate, an estimated equal split across providers and accepted host capacity. For this fee scenario only, the provider denominator uses the larger of the gateway-listed count and distinct paid miners in 24 hours, plus one. It excludes electricity costs and block rewards. It is not a profit guarantee.

The voucher campaign applies from its finalized cutoff, reviewed as block 448,897 on 30 November 2026. Gross Test-FLOP payouts, completed GN and earned vouchers remain separate evidence. See [VOUCHERS.md](VOUCHERS.md).

An active worker, open session, reservation, forward commitment or unknown chain state blocks switching. After shutdown, old offers must expire across at least 96 further finalized blocks. The Mode-A controller never forcibly restarts an active serving worker.

A private last-known-working environment and GPU receipt are captured before a switch. Applying/restoring transactions survive process interruption. A failed candidate restores the previous model and verifies the backend again; unsuccessful recovery disables further automatic selection. Private fallback environments contain credentials and must never be committed.
