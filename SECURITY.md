# ViralKings Scanner security policy

## Security review guidelines

Trace changed data flows from untrusted input to privileged operations. Check authorization at the point of use. Keep credentials, session material, local settings, private paths and raw responses out of Git, logs, artifacts and review comments. Flag new workflow permissions, untrusted code with access to secrets and changes that bypass owner approval.

Protect account sessions, local media and delivery folders. Treat remote URLs, redirects, captions, filenames and reverse search results as untrusted. Check destination containment after path resolution, safe rendering, request boundaries and explicit consent before external transfer. Keep private configuration and credentials out of client bundles, Pages and build artifacts. Check that mobile profiles cannot read one another's stored data.

## Reporting

Report suspected vulnerabilities privately to the repository owner. Use GitHub private vulnerability reporting when available. If no private channel is available, request one without disclosing details. Include the affected revision, impact and sanitized evidence. Never post credentials or sensitive reproductions. If a credential was exposed, the owner should revoke or rotate it and assess prior access.
