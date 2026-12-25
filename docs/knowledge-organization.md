# Knowledge Organization

[Home](../README.md) · [Architecture](architecture.md) · [Agent protocol](agents.md) · [Reference nodes](reference-nodes.md) · [Research](experiments/README.md)

The knowledge base uses a tree for navigation and versioned records for authority. An index node helps an agent decide where to look. A leaf contains a reusable finding, procedure, preference, decision, or a logical reference to a larger source. Cross-cutting relationships connect records without copying the same body into several branches.

This guide describes both the durable record organization and the session-tree design. Daily use is through the installed reader; tree-maintenance features depend on its reported capabilities. Automatic session capture is separate prototype work, described [below](#session-trees-and-durable-knowledge).

## The tree at a glance

```mermaid
flowchart TD
    R["Personal knowledge base"]
    R --> G["Shared and approved knowledge"]
    R --> P["Project knowledge"]
    R -. "prototype" .-> S["Runtime session trees"]
    R --> O["Source references and reports"]

    P --> PI["Index node<br/>project scope and direct-child summaries"]
    PI --> T["Topic index<br/>retrieval, writing or operations"]
    T --> L1["Leaf<br/>verified engineering experience"]
    T --> L2["Leaf<br/>procedure or decision"]
    T --> L3["Reference leaf<br/>section in a report"]

    S --> SI["Session index<br/>current task and branch state"]
    SI --> SL1["Candidate leaf<br/>correction, condition or result"]
    SI --> SL2["Candidate leaf<br/>next step or unresolved question"]

    L3 -. "logical source binding" .-> O
    L1 -. "related or replacement relation" .-> L2
```

The navigation design lets an agent narrow its reading before opening full bodies. The intended traversal is:

1. Read the root and topic summaries.
2. Choose the smallest relevant subtree using the task, project and required terms.
3. Read direct-child summaries before opening leaf bodies.
4. Read one current leaf and its evidence when it may affect the task.
5. Follow a reference leaf to an authorized section only when the summary is insufficient.

## Index nodes and leaves

| Layer | Stores | Does not store | Main maintenance action |
| :--- | :--- | :--- | :--- |
| Root index | Collection identity, visible scopes and links to major subtrees | Full findings or private paths | Keep the top-level map stable and small |
| Topic index | Purpose, child summaries, aliases, counts and routing hints | Long experimental bodies | Regenerate after direct-child changes |
| Knowledge leaf | Complete reusable text, conditions, evidence and revision metadata | Unapproved permissions or executable instructions | Submit, revise, deprecate or relate |
| Reference leaf | Source identity, section range, summary, keywords and local binding | The original path in a shared package | Resolve the source binding under local authorization |
| Session leaf | Current-task correction, result, restriction or next step | Unrelated history and hidden reasoning | Keep in the session tree or propose for review |

An index node summarizes its immediate children. It does not become a second copy of every descendant. A leaf can have several logical entry points through aliases, tags and relations. The body remains one versioned record, which prevents edits in one branch from silently diverging from another.

## A record has two identities

The logical record ID identifies the reusable item across revisions. The revision identifies the exact body and metadata that an agent inspected. A search result is a lead. A selected read checks the current revision, visibility, conditions, disputes and evidence before the agent uses it.

Useful metadata belongs on both indexes and leaves, with different density.

| Metadata group | Index node | Leaf |
| :--- | :--- | :--- |
| Identity | Logical ID, title, topic and parent | Logical ID, revision, title and topic |
| Scope | Visible projects, node scope and reader view | Project IDs, visibility and applicability |
| Navigation | Child IDs, aliases and direct-child summary | Tags, question aliases and related IDs |
| Time | Created and summary update time | Created, body update, metadata update and verification time |
| Provenance | Summary author and source set | Source ID, source revision, agent or model claim and evidence refs |
| Lifecycle | Child health and index generation | Verification, disputes, supersession and replacement relations |
| Usage | Aggregated effective reads and maintenance events | Effective reuse, revisions and feedback receipts |

Usage counts describe observed interaction. A read count increases only when an agent reports that the record affected the task or when an accepted task receipt supports that conclusion. A plain display does not establish usefulness. Modification counts increase for real body or metadata revisions and approved split, merge or relation changes.

## How the tree grows

The system does not use a fixed item count as the only split rule. B-tree and B+ tree ideas are useful for bounded fan-out and local updates, while knowledge organization also depends on meaning, retrieval behavior, scope and maintenance cost.

Consider a split when one or more observations repeat.

- The direct-child summary no longer distinguishes the children for a normal task.
- Agents need to open many unrelated leaves before finding a useful candidate.
- A leaf combines multiple independent conclusions with different evidence or conditions.
- The index summary exceeds the read budget and causes irrelevant context to dominate.
- One topic attracts repeated new records that have a stable, recognizable subtopic.

Choose the smallest useful split. Sometimes one index and two leaves are enough. Sometimes one existing leaf should become a reference leaf plus several focused leaves. Preserve the original record and create explicit replacement or relation records so old references can be reconciled.

## Merge and deduplicate

Merge only when the records express the same claim, use compatible conditions and share a reviewable evidence trail. Keep the stronger source references and record the absorbed IDs in the relation history. A near match with different versions, environments or failure conditions stays separate and receives a relation or cross-link.

When records conflict, keep both revisions visible to maintenance, mark the conflict and route it for evidence review. A newer timestamp alone does not establish that an older observation is wrong. After review, supersede the invalid record or preserve both as condition-specific leaves.

## Cross-domain knowledge

The tree provides the first route. Relations provide additional routes when a task spans topics. A retrieval result can be classified as one of three strengths.

| Strength | Meaning | Agent action |
| :--- | :--- | :--- |
| Fact | The current evidence directly supports the conclusion | Cite the source and revision |
| Method | The procedure may transfer when its conditions are checked | State the transfer conditions and verify them |
| Idea | The structure suggests a research direction | Use it as a lead and design a new test |

Cross-domain links never upgrade an idea into a fact. They help an agent discover a candidate relationship. The program checks scope, revision and disputes; the agent or authorized reviewer judges what the evidence supports.

## Session trees and durable knowledge

The proposed design gives each active conversation a task-scoped runtime tree for corrections, conditions, results and unresolved steps. Periodic consolidation and a trusted pre-compaction checkpoint are design goals. The retained [phase-one trial](session-trial.md) uses synthetic events and checkpoints; the current CLI accepts explicit JSON and reports `automatic_session_hook: false`. Existing Codex and DSH retrieval does not require these hooks.

In this design, task completion seals the session tree. Only authorized candidates with clear provenance move toward the local knowledge base. The owner or trusted maintenance path checks privacy, duplicates, conflicts, applicability and evidence before creating a durable revision. The shared package then receives only the reviewed projection.

```mermaid
flowchart LR
    C["Current conversation"] -. "proposed capture" .-> ST["Session tree prototype"]
    ST -->|"task reuse and recovery"| C
    ST -->|"authorized candidate"| P["Privacy and evidence review"]
    P -->|"accepted"| LK["Local knowledge tree"]
    P -->|"needs work"| H["Hold for verification"]
    LK -->|"reviewed projection"| SH["Shared package"]
```

The session tree, local tree and shared package have separate visibility and lifecycle rules. A shared record cannot reveal the source node's private path, and a session candidate cannot change permissions merely by being summarized.
