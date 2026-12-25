# Agent Knowledge System

<p align="center"><strong>Change agents. Keep what you learned.</strong></p>

<p align="center">
  <a href="#quickstart"><b>Try it locally</b></a> &nbsp; · &nbsp;
  <a href="docs/agents.md">Connect an agent</a> &nbsp; · &nbsp;
  <a href="docs/experiments/README.md">See the evidence</a> &nbsp; · &nbsp;
  <a href="docs/architecture.md">Read the architecture</a>
</p>

**Agent Knowledge System is a personal, local-first distributed knowledge base for people and their AI agents.** It keeps useful experience reusable across sessions, projects, devices and agent clients while preserving the source, revision and correction that make a result worth trusting.

The practical promise is simple. Save a fix, a project decision or a writing preference once. A later session can find the relevant passage, inspect its evidence and read only what it needs. Reviewed material can move between your nodes as an offline package, so private stores remain private.

![Personal knowledge stays local while reviewed material can travel as an offline package. Live peer requests are a planned extension.](docs/assets/distributed.png)

## Why this project

| Problem | What the system keeps | Proof in this repository |
| :--- | :--- | :--- |
| A useful result disappears with the chat | A searchable record with source and revision | [A five-note handoff survives a new process](docs/handoff.md) |
| An old correction keeps circulating | Stable identity, new revision and stale-read blocking | [One verified correction](docs/demo.md) |
| Long context is expensive to repeat | Bounded candidates, selected reads and paged evidence | [4,805 bytes restored in two pages](docs/experiments/boolq.md#retrieve-and-verify-one-passage) |
| Different nodes should not expose private stores | Local stores and reviewed offline packages | [Sharing boundaries](docs/nodes.md) |

The token result is a measured trade-off. In one 256-question study, targeted reading used **20.2% fewer input tokens per correct answer** and produced **203 correct answers instead of 213**. The project therefore tracks both cost and accepted-task quality. See the [full reading study](docs/experiments/memory.md#reading-policy).

**Available today** · Local stores, English and Chinese search, a JSON protocol, revisions, evidence checks, bounded reads and reviewed offline packages.<br>
**Planned separately** · [On-demand requests between nodes](docs/association-trial.md#proposed-architecture-for-requesting-originals-across-nodes), live synchronization and [adapters for different agent clients](docs/development-roadmap.md#distributed-personal-knowledge).

## Quickstart

Python 3.12+ · Standard library · PowerShell 7 for the walkthrough · No model or account required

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

After the walkthrough, use the owner entry point for a note from your own work. The body is a complete record, while `project_ids` and `topic_id` keep it discoverable in the right scope.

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
$note | python -I -B -X utf8 kb.py --root $store submit
~~~

For a real project, replace `demo` with the project scope you intend to share or keep local. See [projects, revisions and evidence](docs/agents.md#scope-and-projects) before importing sensitive material.

**[Read the full replay and verification steps](docs/handoff.md)** · **[Connect an agent](docs/agents.md)**

## What carries over to the next task?

| You want to… | How it works | Check the result |
| :--- | :--- | :--- |
| Reuse a finding | Preview up to three candidates. Read one by ID and revision, then check its source. | [One exact passage from a collection of 60](docs/experiments/boolq.md#retrieve-and-verify-one-passage) |
| Keep a correction | Revise the same record. An old reference returns `review_required` and withholds the stale text. | [Replay a real correction](docs/demo.md) |
| Limit context | Each `lookup` or `selected` response fits in 4 KiB. Read longer text one page at a time. | [4,805 bytes restored in two pages](docs/experiments/boolq.md#read-a-long-passage) |
| Control access | Keep maintenance with the owner. Give an agent a restricted reader. | [A refused write left the store intact](docs/experiments/boolq.md#results) |

## Research with the project

[Compare nine retrieval configurations](docs/experiments/embeddings.md) · [Explore the evidence collection](docs/experiments/README.md) · [Follow the project history](docs/evolution.md)

The repository contains real public-data checks, measured trade-offs and design experiments. Each study states its population, unit, source and limitations. Synthetic fixtures remain separate from the real-data totals.

[Roadmap](docs/development-roadmap.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Report an issue](docs/github-feedback.md)
