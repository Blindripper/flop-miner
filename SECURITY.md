# Security and private state

The dashboard is a private operator console. Tailscale identity headers must come from the trusted authenticated proxy. Both dashboard and agent listen only on loopback. Never expose the origin port or raw agent port publicly. The agent uses a private bearer token; browser actions require an allowed identity, exact origin and fresh CSRF token.

Keep signer files, miner environments, session seeds, audit keys, keystore passwords, agent tokens, databases, real logs, private fallback environments and account-specific receipts outside the checkout. Production permission checks require root-owned miner secrets with no group/other access. The test suite simulates ownership only for temporary fixtures; it does not relax production checks.

The publication uses fresh Git history and source files only. Deployment-specific hosts, operator identities, historical archives, captured API responses, screenshots of live operation and runtime files were excluded. Included screenshots come from the synthetic preview. `.gitignore` provides an additional guard but cannot replace review of future commits.

Inspect `git diff --cached` and run a scanner such as `gitleaks git --redact --log-opts="--all"` before publishing changes. Keep findings private. Report an exposure privately through GitHub's security reporting feature if enabled; otherwise contact the repository owner without posting the secret in an issue.
