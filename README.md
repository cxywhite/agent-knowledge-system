# Agent Knowledge System

<p align="center"><strong>Change agents. Keep what you learned.</strong></p>

<p align="center">
  <a href="#quickstart"><b>Try it locally</b></a> &nbsp; · &nbsp;
  <a href="docs/agents.md">Connect an agent</a> &nbsp; · &nbsp;
  <a href="docs/experiments/README.md">See the evidence</a> &nbsp; · &nbsp;
  <a href="docs/architecture.md">Read the architecture</a>
</p>

**Agent Knowledge System is a personal, local-first distributed knowledge base for people and their AI agents.** It keeps useful experience reusable across sessions, projects, devices and agent clients while preserving the source, revision and correction that make a result worth trusting.

**Already used with Codex and DSH.** Additional agent clients are the next integration target.

The practical promise is simple. Save a fix, a project decision or a writing preference once. A later session can find the relevant passage, inspect its evidence and read only what it needs. Reviewed material can move between your nodes as an offline package, so private stores remain private.

## Put your past work to use

Ask your connected Codex or DSH agent in your own words. Start with a problem you recognize.

<p align="center">
  <a href="docs/use-cases.md#fix-a-recurring-setup-problem"><img src="docs/assets/use-cases/reuse-a-fix.gif" width="280" alt="Fix your environment. Reuse a DSH installation note to check the Node version and PATH ordering after conda initialization."></a>
  <a href="docs/use-cases.md#find-an-answer-in-a-long-report"><img src="docs/assets/use-cases/read-the-useful-part.gif" width="280" alt="Find answers in reports. Compare Granite and Jina by opening the CPU timing section, then keep the answer linked to its source."></a>
  <a href="docs/use-cases.md#take-reviewed-knowledge-to-another-node"><img src="docs/assets/use-cases/carry-reviewed-knowledge.gif" width="280" alt="Take knowledge with you. Deliver a reviewed offline guide to another node while private records stay local."></a>
</p>

**[Troubleshoot a setup](docs/use-cases.md#fix-a-recurring-setup-problem)** · **[Ask a report](docs/use-cases.md#find-an-answer-in-a-long-report)** · **[Reuse across devices](docs/use-cases.md#take-reviewed-knowledge-to-another-node)**

Illustrated workflows with [task prompts and sources](docs/use-cases.md). Animations play twice, then stop on the result. [View without animation](docs/use-cases.md#view-without-animation).

**New here?** [Try the local walkthrough](#quickstart), then [connect your agent](docs/agents.md).

## Why this project

| Problem | What the system keeps | Proof in this repository |
| :--- | :--- | :--- |
| A useful result disappears with the chat | A searchable record with source and revision | [A five-note handoff survives a new process](docs/handoff.md) |
| An old correction keeps circulating | Stable identity, new revision and stale-read blocking | [One verified correction](docs/demo.md) |
| A source exceeds one response budget | Selected reads and revision-checked pages | [4,805 bytes restored in two pages](docs/experiments/boolq.md#read-a-long-passage) |
| Different nodes should not expose private stores | Local stores and reviewed offline packages | [Sharing boundaries](docs/nodes.md) |

The token result is a measured trade-off. In a separate local Tiny-Jev 1.7B classification study on 256 BoolQ questions, targeted reading used **20.2% fewer input tokens per correct answer** and produced **203 correct answers instead of 213**. The project therefore tracks both cost and accepted-task quality. See the [full reading study](docs/experiments/memory.md#reading-policy).

**Available today** · Codex and DSH use through fixed local entry points, local stores, English and Chinese search, a JSON protocol, revisions, evidence checks, bounded reads and reviewed offline packages.<br>
**Planned separately** · [On-demand requests between nodes](docs/association-trial.md#proposed-architecture-for-requesting-originals-across-nodes), live synchronization and [support for additional agent clients](docs/development-roadmap.md#distributed-personal-knowledge).

## Keep local knowledge private; share what helps

![You choose what enters the shared collection. Offline packages reach separate local readers. Daily use and planned peer requests are shown in distinct rows.](docs/assets/distributed-layout.png)

Each node keeps its own records. Reviewed material travels as an offline reader package. [Explore the architecture](docs/architecture.md) · [See sharing boundaries](docs/nodes.md)

## Quickstart

Python 3.12+ · Standard library · PowerShell 7 for the walkthrough · Offline execution

Obtain an authorized checkout of this repository, then open PowerShell in its root directory, where `kb.py` and `docs/handoff.jsonl` are present. The commands below use that directory as their starting point.

The walkthrough uses five real troubleshooting notes from the maintenance guide. It creates an isolated store beside the checkout and runs locally with no model, account or network service.

### 1. Create a local store and preview the notes

~~~powershell
$store = Join-Path (Split-Path -Parent $PWD.Path) 'aks-handoff-01'
if (Test-Path -LiteralPath $store) { throw 'Choose a fresh directory' }
python -I -B -X utf8 kb.py --root $store init
if ($LASTEXITCODE) { throw 'Check initialization' }
python -I -B -X utf8 kb.py --root $store diagnose
if ($LASTEXITCODE) { throw 'Check store access' }
python -I -B -X utf8 kb.py --root $store import-jsonl --input docs/handoff.jsonl --change-id guide
~~~

Check that the preview shows five records. Review the [source notes](docs/handoff.jsonl), then save them.

~~~powershell
python -I -B -X utf8 kb.py --root $store import-jsonl --input docs/handoff.jsonl --change-id guide --apply
~~~

Look for five `saved` entries and a nonempty `searchable_generation`. If the outcome is unclear, [check the original request](docs/handoff.md#check-an-interrupted-import).

### 2. Search from a new process

Open a new terminal in the same checkout and search the store by error code.

~~~powershell
$store = Join-Path (Split-Path -Parent $PWD.Path) 'aks-handoff-01'
'{"q":"writer_busy"}' | python -I -B -X utf8 kb.py --root $store lookup
~~~

The search returns one candidate. [Open that revision](docs/handoff.md#read-from-a-fresh-process) to find the reminder that can prevent a duplicate write.

> For an interrupted write, check status with the original operation ID. Never create a new write just because the first result is unclear.

### 3. Save your first note

This step still writes to the isolated walkthrough store. Replace the title, summary and body placeholders with one authorized observation from your own work. `project_ids` lists relevant projects; `topic_id` groups the record for navigation.

Record the operation ID before submitting. `my-first-note` is for this first instruction only. Use a new stable ID for a different note; reconcile an uncertain result with the original ID and payload.

~~~powershell
$note = @{
  change_id = 'my-first-note'
  candidate_revision = '1'
  body = 'Record the observed result, the condition that made it apply, and the next check.'
  meta = @{
    title = 'My first engineering note'
    summary = 'A reusable observation with its next verification step'
    kind = 'experience'
    topic_id = 'inbox'
    project_ids = @('demo')
    verification = 'proposed'
  }
} | ConvertTo-Json -Depth 8 -Compress
$receipt = $note | python -I -B -X utf8 kb.py --root $store submit | ConvertFrom-Json
if ($LASTEXITCODE -or -not $receipt.ok) { throw 'Reconcile the original operation' }
$saved = $receipt.result.entries[0]
if ($saved.state -ne 'saved' -or -not $receipt.result.searchable_generation) { throw 'Inspect the receipt and index' }
$saved | Select-Object id, revision, state
~~~

Keep the receipt with the operation ID. In a new process, query a distinctive term from your note and use `selected ID REVISION` to verify its body against the saved revision, as in [the handoff walkthrough](docs/handoff.md#read-from-a-fresh-process). If the result is unclear, [query the original operation](docs/owner-import.md#recover-an-interrupted-owner-operation).

This store defaults to the private project `demo`. Changing `meta.project_ids` changes relevance labels, not the storage project or visibility. An authorized top-level `project` selects a write destination; reviewed sharing is a separate workflow. See [scope and projects](docs/agents.md#scope-and-projects) before using a long-lived store.

**[Read the full replay and verification steps](docs/handoff.md)** · **[Connect an agent](docs/agents.md)**

## What the next agent sees

The [recorded five-note replay](docs/handoff.md#what-crossed-the-process-boundary) follows one real maintenance note through three reads:

```text
Query: writer_busy
  → One active candidate, with its record ID and revision
  → Read: "For writes, check status with the original operation ID."
  → Source: owner-import-d2567fe, section and file digest
```

The agent can inspect the finding and its provenance before applying it. Each `lookup` or `selected` response fits in 4 KiB; longer bodies use revision-checked pages. [Replay the source check](docs/handoff.md#verify-the-source) or inspect the [restricted-reader write refusal](docs/experiments/boolq.md#results).

## Research with the project

[Compare nine retrieval configurations](docs/experiments/embeddings.md) · [Explore the evidence collection](docs/experiments/README.md) · [Follow the project history](docs/evolution.md)

The repository contains real public-data checks, measured trade-offs and design experiments. Each study states its population, unit, source and limitations. Synthetic fixtures remain separate from the real-data totals.

[Roadmap](docs/development-roadmap.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Report an issue](https://github.com/cxywhite/agent-knowledge-system/issues) · [Agent feedback workflow](docs/github-feedback.md)
