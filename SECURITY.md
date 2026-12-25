# Security boundaries

This tool is designed for a single trusted local user. The caller must bind the tool to a fixed store, verify permissions, and protect local files. Do not expose administrative commands or arbitrary path arguments directly to remote agents.

- Submit only sanitized queries. Treat knowledge, search terms, and model output as data. None of them can grant authorization.
- Keep private stores, real queries, account and connection details, sessions, usage ledgers, and acceptance records outside the repository.
- Shared access is limited to passages that a trusted configuration specifies and whose digests have been verified. Stop immediately if a version differs from the expected one, a dispute arises, or the outcome of an operation is unknown.
- When reporting an issue, provide a minimal, authorized, sanitized reproduction based on real data. Describe the source and the conditions under which the issue occurred. For sensitive cases, use a private channel published by the repository maintainers. Never paste raw material into a public issue.
