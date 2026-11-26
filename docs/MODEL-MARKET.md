# Model discovery, qualification and selection

Discovery reads the official release manifest, finalized model registry, gateway catalog and settlement market every five minutes. It verifies receipts against finalized chain events and excludes buyer/miner self-trades. Exact u128 values remain decimal strings.

The GPU qualifier checks a revision-pinned checkpoint, published decode policy, full context window and a BF16 weights/KV memory lower bound before downloading a candidate. A candidate that fits receives an isolated, signerless GPU/TOPLOC test during a free maintenance window. Qualification is not network calibration.

Automatic selection starts disabled. It requires a locally qualified alternative, complete fresh data, at least five settlements, three buyers and two miners in the 24-hour window, at least 25% estimated fee advantage, three distinct discovery observations and six hours since the previous switch.

The estimated fee scenario uses the finalized median fee per GN, capped at the registry rate, an estimated equal split across providers and accepted host capacity. It excludes electricity costs and block rewards. It is not a profit guarantee.

An active worker, open session, reservation, forward commitment or unknown chain state blocks switching. After shutdown, old offers must expire across at least 96 further finalized blocks. The Mode-A controller never forcibly restarts an active serving worker.

A private last-known-working environment and GPU receipt are captured before a switch. Applying/restoring transactions survive process interruption. A failed candidate restores the previous model and verifies the backend again; unsuccessful recovery disables further automatic selection. Private fallback environments contain credentials and must never be committed.
