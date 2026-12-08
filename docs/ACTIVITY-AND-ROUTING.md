# Activity counters and gateway routing

These figures describe different evidence. Compare their time windows and freshness before drawing conclusions about missing work.

| Figure | Meaning | What it does not prove |
| --- | --- | --- |
| Completed turns | Lifetime turns retained from recognized worker log events | That every turn came from an independent customer rather than a test |
| Hour / today / week / month GN | Completed-turn compute grouped by the Europe/Berlin calendar; weeks start on Monday | That a zero in the current period means the lifetime history is empty |
| Backend requests | Successful/failed backend calls since that backend process started | Paid network work; calls can include local tests and calibration |
| Settlements | Verified finalized channel settlements for the selected model and period | A one-to-one count of inference turns |
| Buyers / paid miners in 24 h | Distinct buyer/miner addresses in the verified 24-hour settlement window | Independent economic ownership or all currently listed miners |
| Gateway-listed miners | Distinct miner addresses in the current gateway price sources for the model | A public count of all schedulable miners or guaranteed request selection |
| Earned vouchers | Finalized campaign `ledger.Issued` events for the account and accepted instruments | Wallet transfers, Test-FLOP payments or a monetary valuation |

For example, a synthetic snapshot can show 80 gateway price sources and 39 paid miners over 24 hours. Both numbers can be correct: the first describes the catalog, while the second describes observed settlements. The fee scenario separately uses the larger of these counts as its supply estimate; it does not change the displayed gateway count. The buyer/paid-miner caption always uses the 24-hour window, including when the main table is switched to one hour.

## Following a request

The activity view groups authenticated turn and checkpoint receipts, finalized payment and fee records, and captured backend calls by verified session ID. A backend call without a matching ID stays visible as its own entry. If evidence for the same ID arrives at a later refresh, the view can group it then. It never uses timestamp proximity or a matching token count to assign a backend call to a session.

Open an entry to view available request and response text. The backend keeps redacted previews in memory for up to 24 hours under a fixed storage limit. A restart clears the content. A timeout refund returns escrow to the buyer. Any chain fees already charged to the miner still count as expenses.

In the reviewed backend variant, an HTTP disconnect cancels that request at the next inference scheduler boundary. Earlier gateway, buyer or transport events can all result in the HTTP client leaving. The backend receipt alone identifies the disconnect and cannot identify who initiated it. Subsequent requests still use the same backend.

## Diagnosing no new turns

1. Check lifetime turns and their timestamps alongside the calendar buckets. A Monday week total starts at zero; restarting a backend also resets its process-local request counter. Persistent worker history is separate.
2. Verify fresh finalized registration, fee funding, accepted calibration, measured model/policy identity and session readiness. Ordinary membership polling uses a small signerless reader. Stopping or switching still requires a complete fresh channel/reservation/forward scan.
3. Check the advertised HTTPS endpoint from an independent host. An unauthenticated `/session/info` normally returns HTTP 401. Use the official fresh `/session/info-proof` procedure to inspect readiness without sharing the bearer token. Keep credentials and any authenticated checks private.
4. Confirm the worker's endpoint advertisement and standing-offer configuration, then check whether its address appears among the model's current gateway price sources. A catalog listing alone does not prove that a particular request can or will select the miner.
5. Compare worker session events and backend request counters. No arriving inference requests supports a routing/arrival gap; inference failures point to a different stage. Preserve timestamps and freshness, and check for outstanding channels or capacity reservations before attributing inactivity to demand.

If these checks pass and no request arrives, record that no local blocker was found. Public demand and catalog data cannot establish the gateway's internal matching, cooldown, probe or exclusion decision. Do not claim that competition or low demand conclusively explains a particular miner's non-selection. A manually purchased test turn also does not establish spontaneous allocation.

See the [official miner guide](https://docs.flop.network/docs/run-miner#mine-on-testnet) for current admission requirements. This repository does not expose gateway internals or guarantee customer traffic.
