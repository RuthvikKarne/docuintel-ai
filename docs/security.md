# Security and privacy

This local demonstration is not safe for confidential documents or network exposure. `X-Organization-ID` and `X-Reviewer` are caller-controlled labels, not authentication. Do not treat organization filtering as tenant security until identity and authorization are enforced server-side.

The app validates upload signatures and stores generated filenames under a private local data directory. Production readiness requires authentication, role-based authorization, signed private object delivery, rate limits, immutable audit history, secret management, retention/deletion procedures, malware scanning, security testing, and permission-aware retrieval. Document contents are untrusted and must never be used as instructions to the system.
