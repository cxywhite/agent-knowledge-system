<h1 align="center"><img src="docs/assets/cover.png" width="100%" alt="Agent Knowledge System. Local, versioned knowledge for AI agents."></h1>

<p align="center">
  <a href="docs/demo.md">Demo</a> &nbsp; / &nbsp;
  <a href="#quickstart"><b>Quickstart</b></a> &nbsp; / &nbsp;
  <a href="docs/agents.md">Agent protocol</a> &nbsp; / &nbsp;
  <a href="docs/experiments/README.md"><b>Research</b></a> &nbsp; / &nbsp;
  <a href="docs/README.md">Documentation</a> &nbsp; / &nbsp;
  <a href="docs/evolution.md">Project history</a>
</p>

**Agent Knowledge System lets AI agents reuse findings across sessions by keeping each source, revision and correction in a local knowledge base.**

Python 3.12+ · Standard library · English and Chinese search · Offline by default

## What happens when a result changes?

Our retrieval report credited a model with **91** first-place hits. Recounting the original rankings gave **90**. An agent holding the old reference needs to know which number it can still cite.

[![CLI replay. The owner corrects 91 to 90. The old revision returns review_required and a new lookup finds 90.](docs/assets/correction.gif)](docs/demo.md)

*Replay of a real correction through separate CLI processes. The owner supplied the correction. The reader withheld the stale body.* [Read the transcript or run it locally](docs/demo.md).

## What you can do

| Task | How the system helps | Verified result |
| :--- | :--- | :--- |
| Pick up a previous investigation | Search a local store and select a record by ID and revision. | [Three candidates, one exact source match](docs/experiments/boolq.md#retrieve-and-verify-one-passage) |
| Correct a published finding | Keep the record ID, save a new revision and check old references. | [Old body withheld, corrected value retrieved](docs/demo.md#what-the-cli-returned) |
| Read long material on demand | Follow page offsets on the same revision when a response reaches its limit. | [4,805 bytes recovered exactly in two pages](docs/experiments/boolq.md#read-a-long-passage) |
| Verify a batch of new records | Compare receipts and body hashes before reading individual passages. | [60 of 60 verified in three pages](docs/experiments/boolq.md#results) |
| Give an agent a read-only role | Separate the reader from the owner's write operations. | [Write refused and store contents unchanged](docs/experiments/boolq.md#results) |

## Quickstart

Run this from the checkout root to confirm the CLI works without opening a store.

~~~console
python -I -X utf8 -B kb.py capabilities
~~~

Look for `single-owner-local`, `network: false` and `model_calls: false`. Then choose a first run.

- **[Replay the correction](docs/demo.md#run-it-locally)** in a new store with two recorded values. No downloads or model required.
- **[Try a collection](docs/experiments/boolq.md#reproduce-the-check)** with real questions and passages from BoolQ.
- **[Connect your agent](docs/agents.md)** using a small JSON request on standard input.

## How knowledge improves

![An agent checks candidates, inspects the source and flags a gap. An owner reviews the change before the index is updated and the agent searches again.](docs/assets/architecture.png)

The agent can flag a missing condition or a stale result. The owner checks the source and approves the change. A new search tests whether the correction reached the reader.

**Why keep the evidence?** In our [WiCE study](docs/experiments/wice.md#when-both-rankings-fail), both rankings found all annotated sentences in 14 of the 20 claims they jointly accepted in error. Even a complete set of excerpts can leave part of a claim unsupported.

[Explore the illustrated studies](docs/experiments/README.md) · [See the project history](docs/evolution.md)

## Develop and contribute

The everyday reader uses a local inverted index. Model and graph comparisons are research experiments. Keep personal stores outside the checkout. Cross-node sharing in this distribution is simulated offline.

[Architecture](docs/architecture.md) · [Roadmap](docs/development-roadmap.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Issue workflow](docs/github-feedback.md)
