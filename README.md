<h1 align="center"><img src="docs/assets/continuity.png" width="100%" alt="Agent Knowledge System — Change agents. Keep what you learned."></h1>

<p align="center">
  <a href="#quickstart"><b>Quickstart</b></a> &nbsp; · &nbsp;
  <a href="docs/architecture.md">Architecture</a> &nbsp; · &nbsp;
  <a href="docs/agents.md">Agent protocol</a> &nbsp; · &nbsp;
  <a href="docs/experiments/README.md">Research</a> &nbsp; · &nbsp;
  <a href="docs/README.md">Docs</a>
</p>

**Agent Knowledge System is a personal knowledge base for you and your AI agents, designed for distributed use across devices.** Save a fix, a project decision or a writing preference once. Retrieve it in a new session with its source and revision, without pasting the entire chat.

[![Architecture overview. Cloud, edge and personal devices each keep a private local store. The owner shares reviewed material through offline packages. Dashed arrows show proposed requests between nodes.](docs/assets/distributed.png)](docs/architecture.md)

Keep raw experiment logs on your server and share a short guide to reproducing the result. Your laptop can search that guide offline. A miss in the shared collection [never triggers a private search](docs/nodes.md#operation).

**Available today** · Local stores, English and Chinese search, a JSON protocol and reviewed offline packages.<br>
**On the roadmap** · [On-demand requests between nodes](docs/association-trial.md#proposed-architecture-for-requesting-originals-across-nodes), live sync and [adapters for different agent clients](docs/development-roadmap.md#distributed-personal-knowledge).

## Quickstart

Python 3.12+ · Standard library · PowerShell 7 for the walkthrough · No model or account required

**A write timed out. Should you try again?** Try a lookup using five real troubleshooting notes from our maintenance guide. Each command runs locally in the checkout.

<details>
<summary><b>First run · Create the demo store and save the five notes</b></summary>

Use a fresh directory beside the checkout. Stop if a command fails.

~~~powershell
$store = Join-Path (Split-Path -Parent $PWD.Path) 'aks-handoff-01'
if (Test-Path -LiteralPath $store) { throw 'Choose a fresh directory' }
python -I -B -X utf8 kb.py --root $store init
if ($LASTEXITCODE) { throw 'Check initialization' }
python -I -B -X utf8 kb.py --root $store diagnose
if ($LASTEXITCODE) { throw 'Check store access' }
python -I -B -X utf8 kb.py --root $store import-jsonl --input docs/handoff.jsonl --change-id guide
~~~

Check that the preview shows five records. Review the [notes](docs/handoff.jsonl), then save them.

~~~powershell
python -I -B -X utf8 kb.py --root $store import-jsonl --input docs/handoff.jsonl --change-id guide --apply
~~~

Look for five `saved` entries and a nonempty `searchable_generation`. If the outcome is unclear, [check the original request](docs/handoff.md#check-an-interrupted-import).

</details>

Open a new terminal in the same checkout and search the demo store by error code.

~~~powershell
$store = Join-Path (Split-Path -Parent $PWD.Path) 'aks-handoff-01'
'{"q":"writer_busy"}' | python -I -B -X utf8 kb.py --root $store lookup
~~~

The search returns one candidate. [Open that revision](docs/handoff.md#read-from-a-fresh-process) to find the reminder that can prevent a duplicate write.

> For writes, check status with the original operation ID.

**[Watch the replay and run it locally](docs/handoff.md)** · [Connect an agent](docs/agents.md)

## What carries over to the next task?

| You want to… | How it works | Check the result |
| :--- | :--- | :--- |
| Reuse a finding | Preview up to three candidates. Read one by ID and revision, then check its source. | [One exact passage from a collection of 60](docs/experiments/boolq.md#retrieve-and-verify-one-passage) |
| Keep a correction | Revise the same record. An old reference returns `review_required` and withholds the stale text. | [Replay a real correction](docs/demo.md) |
| Limit context | Each `lookup` or `selected` response fits in 4 KiB. Read longer text one page at a time. | [4,805 bytes restored in two pages](docs/experiments/boolq.md#read-a-long-passage) |
| Control access | Keep maintenance with the owner. Give an agent a restricted reader. | [A refused write left the store intact](docs/experiments/boolq.md#results) |

## Can a smaller context save tokens?

In a [study of 256 public questions](docs/experiments/memory.md#reading-policy), reading a short passage and following up selectively used **20.2% fewer input tokens per correct answer** than reading the full text. It also produced **10 fewer correct answers** (203 vs. 213). Our goal is to reduce [total tokens per accepted task](docs/benchmark.md) while maintaining quality. That still needs testing with real agent workflows.

[Compare nine retrieval configurations](docs/experiments/embeddings.md) · [Explore the illustrated studies](docs/experiments/README.md) · [Project history](docs/evolution.md)

[Roadmap](docs/development-roadmap.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Report an issue](docs/github-feedback.md)
