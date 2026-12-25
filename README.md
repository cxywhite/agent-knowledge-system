<h1 align="center"><img src="docs/assets/cover.png" width="100%" alt="Agent Knowledge System. Local, versioned knowledge for AI agents."></h1>

<p align="center">
  <a href="#quickstart"><b>Quickstart</b></a> &nbsp; / &nbsp;
  <a href="docs/agents.md">Agent protocol</a> &nbsp; / &nbsp;
  <a href="docs/experiments/README.md"><b>Research</b></a> &nbsp; / &nbsp;
  <a href="docs/README.md">Documentation</a> &nbsp; / &nbsp;
  <a href="docs/evolution.md">Project history</a>
</p>

**Agent Knowledge System** lets an agent pick up where a previous investigation ended. Save a finding with its source and the conditions under which it held. A later session can find the relevant revision and check whether the finding still applies.

The core runs locally on **Python 3.12+** with the standard library. It supports English and Chinese search, works offline and requires no model key.

## How it works

![A local agent retrieves at most three candidates and checks a selected revision before using its evidence.](docs/assets/architecture.png)

A performance report may cover a dozen experiments. Create [reference cards](docs/reference-nodes.md) for the sections people actually use. When an agent needs a latency figure, it can open the relevant measurement and check the workload, hardware and units before citing it.

## Quickstart

From the repository root, inspect the command-line interface without opening a knowledge store.

~~~console
python -I -X utf8 -B kb.py capabilities
~~~

Look for `mode: single-owner-local`, `network: false` and `model_calls: false` in the result.

| Start here | What you can do |
| :--- | :--- |
| [Run the public data check](docs/experiments/boolq.md) | Import 60 real passages into an isolated store and verify every read. |
| [Connect an agent](docs/agents.md) | Send a compact query through standard input. Read by ID and revision. |
| [Maintain a collection](docs/owner-import.md) | Preview a batch, commit it once and verify the receipt. |

## Research highlights

**Does finding more evidence lead to better decisions?** On 328 WiCE claims, adding sentence links raised mean evidence recall from 85.03% to 86.63%. Eight decisions improved and eight regressed. Both methods got 254 right. [See the paired results](docs/experiments/wice.md).

[![Reading less reduced input cost per correct answer on BoolQ, with a measurable loss in accuracy.](docs/assets/reading.png)](docs/experiments/memory.md)

| Study | Observation |
| :--- | :--- |
| [Embedding retrieval](docs/experiments/embeddings.md) | Granite and Jina tied at 112 of 131 hybrid top-three hits. Their CPU query times differed by a factor of 21. |
| [Evidence and abstention](docs/experiments/decisions.md) | Four scoring models accepted between 22 and 285 of the same 358 claims at a threshold of 0.80. |
| [Graph retrieval](docs/experiments/wice.md) | Both methods recovered every annotated sentence in 14 of the 20 claims they jointly accepted in error. |
| [Memory and token cost](docs/experiments/memory.md) | Targeted reading used 20.2% fewer input tokens per correct answer than full passages, with 10 fewer correct answers in 256. |

These studies evaluate separate experiments. The everyday CLI uses an inverted index. [Browse the research collection](docs/experiments/README.md) or [inspect the aggregate data](docs/experiments/summary.json).

## Project boundaries

Keep stores and source files outside the checkout. A reference identifies material a reader may request. The owner controls access to the original. Cross-node sharing in this repository is an offline simulation. The optional [issue tool](docs/github-feedback.md) contacts GitHub only on explicit network commands.

[Contribute](CONTRIBUTING.md) · [Security](SECURITY.md) · [Architecture](docs/architecture.md) · [Roadmap](docs/development-roadmap.md)
