# Architecture and data boundaries

~~~text
Command line or trusted local adapter
    ├── Search → visible revisions → candidates → read one record in full
    ├── Submit → validate metadata → append record → update index
    └── Propose maintenance → independent review → controlled rollout
~~~

The [source tree](../src/agent_knowledge/) groups modules by responsibility.

| Source directories | Responsibilities |
| --- | --- |
| `cli` | Command-line interface, standard input and output |
| `storage`, `records` | File safety, commit history, revisions, recovery, and maintenance |
| `search`, `intake` | Inverted index, ranking, full-text reads, and comparison of structured claims |
| `catalog`, `structure` | Classification, multiple entry points, splits, merges, and publication views |
| `tasks`, `usage` | Task working sets, navigation, and records of knowledge use |
| `metrics`, `adaptive` | Usage summaries and policy adjustments within defined limits |
| `sync` | Offline simulation of synchronization with synthetic data |

## Migration and recovery

The system verifies the physical location and identity of the store directory. A migration tool can copy the source code. Copying a live database directory does not produce a working installation. Check prior versions, authorizations, working sets, and usage ledgers separately.

Read existing stores in place. Before migration, verify ownership, version, export scope, and write activity. Restore recovery packages only into an isolated area at a new location. Keep a single write entry point until the formal handover. If the outcome of a change is unknown, query `status` with the original `change_id` to avoid a duplicate submission.

## Related documentation

- [Technical sources and design decisions](technical-sources.md) records official links, ideas adopted, adaptations, status, and verification evidence. Add new sources to the same document.
- [On-demand growth and cross-domain retrieval](association-trial.md) includes a cross-node request diagram, examples of how to extract reusable knowledge, cache behavior, and a plan for comparing embedding-based retrieval methods.
