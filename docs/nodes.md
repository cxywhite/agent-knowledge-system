# Standalone reader for each node

The retrieval code can run as an offline Python application. It uses the same local access controls, exact revision checks, and ranking for shared searches. Each node manages its own private records. The shared package accepts only material that has undergone explicit review. It never merges or copies node stores automatically.

## Build and distribution

A trusted builder calls `agent_knowledge.sync.reader.build` with three inputs.

- A destination directory that does not yet exist.
- A verified mapping from each module name in the package to its source file and digest.
- Approved single-line headings, paragraphs supplied line by line, and query aliases.

The builder reads files only from the specified source list. Headings begin with a hash sign followed by a space. The builder computes digests in 8 KiB chunks and compares file identity and size before and after opening each file. It never executes knowledge content as Python code.

Record the program and directory digests returned by the build in `release.json`. The deployer must use an independent trusted channel to verify the digests against the actual files at the destination. Use a separate directory for each release. A manifest distributed alongside the package cannot establish the publisher's identity on its own. Exclude the original synchronization pilot's storage, full knowledge packages, network connections, runtime, and permission settings from the release.

## Operation

~~~console
python3 -I -X utf8 -B knowledge.pyz check
python3 -I -X utf8 -B knowledge.pyz shared
~~~

`shared` reads one redacted JSON object from standard input using the [retrieval protocol](agents.md). A search with no matches ends there. It never falls back to the private store. This entry point does not support initialization, submission, export, or a caller-specified data root. `check` verifies only the shared manifest and its contents. An independent deployer verifies program integrity.

Use `local` and `selected` to access the private store only in a trusted local owner environment. The default location is `.agent-knowledge-system/private-v1` under the current user's home directory. If the environment has its own isolation policy, the local integration layer must set a fixed location. Never pass the owner environment or local data to task sessions.

You can verify the same node release by digest as often as needed. Stop if the destination already exists. If delivery is uncertain, check the original transfer receipt first. The existing `Service` handles archiving, revisions, and reconciliation. See [test_node.py](../tests/test_node.py) for packaging examples and negative tests. The reader cannot extend the underlying file system's read or write permissions.
