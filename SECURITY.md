# Security and private state

The dashboard is a private operator console. Tailscale identity headers must come from the trusted authenticated proxy. Both dashboard and agent listen only on loopback. Never expose the origin port or raw agent port publicly. The agent uses a private bearer token; browser actions require an allowed identity, exact origin and fresh CSRF token.

Keep signer files, miner environments, session seeds, audit keys, keystore passwords, agent tokens, databases, real logs, private fallback environments and account-specific receipts outside the checkout. Production permission checks require root-owned miner secrets with no group/other access. The test suite simulates ownership only for temporary fixtures; it does not relax production checks.

Original signer-fence files, their archived signed-attempt bytes, encrypted audit evidence and `signer-recovery.json` are private runtime state. The public recovery module and tests contain only protocol constants and synthetic selectors. The proof reader receives public transaction selectors and has no signer/key mounts. See [Signer-fence reconciliation](docs/SIGNER-RECOVERY.md) for the release boundary.

The backend holds bounded, redacted request and response previews in memory for up to 24 hours. Treat this content as private even after redaction. The endpoints require the same authenticated private access as the operator dashboard. Restarting the backend clears its content cache. Screenshots for publication should be taken using the offline preview.

The public history contains only the reviewed publication snapshots; private local Git history is never imported. Deployment-specific hosts, operator identities, historical archives, captured API responses, screenshots of live operation and runtime files are excluded. Included screenshots come from the synthetic preview. `.gitignore` provides an additional guard but cannot replace review of future commits.

Updates are assembled from an explicit source-file allowlist in an isolated directory, checked for installation-specific references, and scanned with Gitleaks before upload. Configuration samples contain placeholders and file paths, never token values or private keys. Public model hashes, image digests and the Testnet genesis are protocol identifiers, not credentials.

Inspect `git diff --cached` and run a scanner such as `gitleaks git --redact --log-opts="--all"` before publishing changes. Keep findings private. Report an exposure privately through GitHub's security reporting feature if enabled; otherwise contact the repository owner without posting the secret in an issue.
