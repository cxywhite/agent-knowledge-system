<h1 align="center"><img src="docs/assets/cover.png" width="100%" alt="Agent Knowledge System. Local, versioned knowledge for AI agents."></h1>

<p align="center">
  <a href="#quickstart"><b>Quickstart</b></a> &nbsp; / &nbsp;
  <a href="docs/agents.md">Agent protocol</a> &nbsp; / &nbsp;
  <a href="docs/experiments/README.md"><b>Research</b></a> &nbsp; / &nbsp;
  <a href="docs/README.md">Documentation</a> &nbsp; / &nbsp;
  <a href="docs/evolution.md">Project history</a>
</p>

**Agent Knowledge System** gives AI agents a local place to keep findings, sources and corrections across sessions. Each result points to a specific revision. An agent can check what changed before reusing a finding.

**Python 3.12+** · Standard library · English and Chinese search · Offline by default

## Quickstart

From the checkout root, run the CLI without opening a store or contacting a model.

~~~console
python -I -X utf8 -B kb.py capabilities
~~~

The result should include `single-owner-local` with `network` and `model_calls` set to `false`.

**[Try a real query with BoolQ](docs/experiments/boolq.md#reproduce-the-check)** · Import 60 public passages into a fresh store, retrieve three candidates and compare the selected revision with its original passage.

<details>
<summary>Already have a store? Start with the agent protocol</summary>

Send a redacted question to `lookup` through standard input. Choose a current, undisputed candidate, then call `selected` with its complete ID and revision. An incomplete index calls for review before treating a miss as evidence of absence.

[Query schema and status codes](docs/agents.md) · [Installed entry points](docs/installed-capabilities.md) · [Batch verification](docs/import-verification.md)

</details>

## How knowledge improves

![An agent checks up to three candidates. A reported gap can lead to owner review, a new revision, an index update and a fresh query.](docs/assets/architecture.png)

Suppose an agent finds a latency figure but the record omits the workload. It can [follow the reference](docs/reference-nodes.md) to the measurement section or flag the gap. An owner verifies the source and submits a correction. After the index updates, the agent can repeat the question and check the new revision.

## Why inspect the source?

In a [WiCE study](docs/experiments/wice.md#when-both-rankings-fail), two ranking methods led the same scorer to accept **20 claims in error**. For **14 of those 20**, both methods had already found every annotated sentence.

One claim combined the theme of a novel with its historical span. The passage supported the theme. The character cited as a clue to the dates belonged to another book. An agent could cite the theme and leave the dates open.

[Explore the illustrated studies](docs/experiments/README.md) · [See how the system evolved](docs/evolution.md)

## Develop and contribute

The everyday reader uses a local inverted index. Model comparisons and graph ranking are separate experiments. Keep personal stores outside the checkout. Cross-node sharing in this distribution is simulated offline.

[Architecture](docs/architecture.md) · [Roadmap](docs/development-roadmap.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Issue workflow](docs/github-feedback.md)
