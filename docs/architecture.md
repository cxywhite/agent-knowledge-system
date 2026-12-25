# Architecture and data boundaries

[Home](../README.md) · [Agent protocol](agents.md) · [Node boundaries](nodes.md) · [Roadmap](development-roadmap.md)

![A shared collection of reviewed material above cloud, edge and personal nodes. Each node has its own private store. Dashed arrows indicate planned requests.](assets/distributed.png)

**Figure 1.** Distributed storage and sharing boundary. Each node keeps a private local store. Reviewed material moves through offline packages, while peer requests remain a planned extension.

The shared knowledge base is a collection of material you approve for distribution. Today a trusted builder packages it for [offline search](nodes.md). The cloud, edge and personal devices illustrate possible locations for independent readers. Each keeps its own private records. A shared query cannot fall back to those records.

For example, a researcher might keep raw logs on a compute node and distribute a short reproduction guide. The laptop can consult the guide while disconnected. Finding a reference to a log grants no access to the original.

The dashed arrows show [proposed requests between nodes](association-trial.md#proposed-architecture-for-requesting-originals-across-nodes). They mark a planned request path. A receiving node could request a specific section. The source would check permissions and revision before releasing an approved excerpt. Live synchronization and cross-client acceptance tests remain on the [roadmap](development-roadmap.md#distributed-personal-knowledge).

## System architecture

The system has one authority boundary per node. Agents use a local adapter, the node checks scope and visibility, retrieval produces candidates, and structural checks guard record access. The calling agent then judges applicability and evidential support. Derived indexes and reader packages can be rebuilt from the versioned local records.

```mermaid
flowchart LR
    A["Codex, DSH or another agent"] --> B["Local adapter<br/>CLI or JSON protocol"]
    B --> C["Identity, scope and permission checks"]
    B -. "prototype" .-> S["Runtime session tree"]
    C --> R["Daily retrieval<br/>lexical index"]
    X["Vector and hybrid research"] -. "separate evaluation" .-> R
    R --> E["Structural gate<br/>visibility, revision and disputes"]
    E --> J["Agent reviews conditions<br/>and source support"]
    J --> A
    E --> L["Versioned local records"]
    L --> I["Derived indexes<br/>search, summaries and relations"]
    I --> R
    S -. "proposed handoff" .-> D["Reviewed archive candidate"]
    D --> V["Owner or trusted maintenance review"]
    V --> L
    L --> P["Reviewed offline reader package"]
    P --> N["Another authorized node"]
    N -. "planned request path" .-> C
```

Dotted edges mark prototype, research or planned paths. The daily reader uses the lexical index; vector and hybrid comparisons are documented in the [embedding study](experiments/embeddings.md). Session trees remain an isolated prototype with [synthetic-only checkpoint tests](session-trial.md). Current capture uses explicit JSON submissions, with no automatic session hook. Installed entry points report their own capabilities. A future peer request does not turn a shared package into a private-store proxy. A source node must still check identity, permission, current revision and the exact section or file requested.

## Inside one node

![The query, evidence and feedback loop inside one local node.](assets/architecture.png)

**Figure 2.** Local query and maintenance loop. Candidate retrieval, evidence inspection, owner review and index maintenance form one controlled path.

The local loop has two separate responsibilities. Retrieval finds a small set of candidates. Evidence inspection checks the current revision, scope, conditions and source before an agent uses the result. A missing or stale result becomes a reviewed maintenance signal. The index changes only after an owner or trusted maintenance path accepts the update.

## Knowledge lifecycle

The lifecycle below combines the current explicit archive and retrieval loop with the proposed runtime-session path. Today the caller explicitly prepares an authorized record for owner review. The session-tree design would keep recent task changes separate before proposing durable candidates. A durable revision can feed the next retrieval, a correction or a reviewed shared package.

```mermaid
flowchart TD
    Q["User task or experiment"] --> C["Explicitly prepare eligible change"]
    C --> F["Privacy, scope and value filter"]
    F -->|"discard or keep in session only"| X["Session-local state"]
    F -. "session prototype" .-> T["Runtime session tree"]
    F -->|"explicit archive candidate"| M
    T -. "prototype reuse" .-> U["Reuse during the current task"]
    T -. "proposed archive" .-> M["Duplicate, near-duplicate and conflict review"]
    M -->|"needs evidence"| H["Hold for verification"]
    M -->|"accepted"| L["Create or revise leaf"]
    L --> P["Check affected indexes<br/>review summaries when available"]
    P --> I["Refresh searchable projections"]
    I --> N["Retrieve in a later task"]
    N --> E["Read current revision and evidence"]
    E --> U
    L --> G["Feedback and usage receipt"]
    G --> M
    L --> S["Optional reviewed sharing"]
    S --> W["Offline reader package"]
```

The durable record remains the authority. Search indexes, parent summaries, graph links and reader packages are derived views with their own generation and scope checks.

## Knowledge tree and storage layers

The [knowledge organization guide](knowledge-organization.md) defines the tree structure, leaf types, metadata and split or merge decisions in detail.

~~~text
Command line or trusted local adapter
    ├── Search → visible revisions → candidates → read one record in full
    ├── Submit → validate metadata → append record → update index
    └── Propose maintenance → independent review → controlled rollout
~~~

The [source tree](../src/agent_knowledge/) groups modules by responsibility.

The two diagrams should be read together. `distributed.png` describes where knowledge is kept and what can cross a node boundary. `architecture.png` describes what happens after one authorized agent asks a local store a question.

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
