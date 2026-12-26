# Three things to try with your agent

[Home](../README.md) · [Connect Codex or DSH](agents.md) · [Static illustrations](#view-without-animation)

Choose a task, then give the prompt to your connected agent. It uses the fixed local knowledge entry point registered by your maintainer. For a new installation, start with the [local walkthrough](../README.md#quickstart) and [agent setup](agents.md).

These are illustrated workflows based on a saved DSH setup experience, published CPU measurements and the reviewed offline package workflow. Each example starts with a question and ends with a usable next step or answer.

## Fix a recurring setup problem

DSH fails to install or start, even after a newer Node runtime has been installed. A fresh agent session can find an earlier environment diagnosis and use it to narrow the next check.

> Find our DSH installation experience. Check the recorded platform and version, then explain which Node version and PATH ordering to inspect in this shell before proposing a change.

The saved Linux experience describes the DSH 0.2.2 series and its recorded Node requirement of **24.9.0 or later**. An older executable can still take precedence. When conda initialization reorders PATH, it can put the old runtime ahead of the intended one. The useful next step is to inspect the executable and version actually selected by the current shell, then check PATH ordering after conda initialization.

The local record was retrieved at its current revision for this illustration. It is marked proposed and has no attached installation replay. The card therefore ends at a diagnostic check. It includes generic environment facts; local paths and the private record stay on their node.

**Try it with your experience:** save an authorized setup finding using the [first-note walkthrough](../README.md#3-save-your-first-note). A new session can search for the symptom and inspect the conditions before using it. The [five-note handoff](handoff.md) provides a separate, fully recorded CLI replay.

## Find an answer in a long report

You remember testing several retrieval models, but not which of two candidates was faster. The report has quality results, timings, memory measurements and method details. Search for your question, open the relevant timing section and keep the answer linked to the original report.

> In our recorded CPU comparison, was Granite or Jina faster? Find the timing section, read the test conditions and cite the source.

The [published comparison, Table 2](experiments/embeddings.md#results) gives median query times of **52.89 ms for Granite** and **1,118.60 ms for Jina**. These are medians over 20 serial queries, including query encoding and comparison against 140 knowledge records. The card rounds them to 53 ms and 1,119 ms and answers: **Granite was faster in this CPU test**. Retrieval quality and memory remain available in the same report.

The animation shows the route from question to section to sourced answer, using those published measurements. To make your own report discoverable, add [reviewed reference entries](reference-nodes.md#multiple-entry-points-for-one-source) while keeping the original in its project. Open more of the report when the selected passage is insufficient.

**Try it with your report** by asking the owner agent to prepare a source reference and useful section entries for review. Subsequent tasks can search those entries and open more text when the current passage leaves a question unresolved.

## Take reviewed knowledge to another node

You work on a laptop today and a compute node tomorrow. You want the same troubleshooting guide available there while each node keeps its own private records.

> Prepare the approved troubleshooting guide for an offline reader on my other node. Show the material and version for review. After authorized delivery and verification, help the reader find the guide locally.

A trusted maintainer builds a [standalone reader package](nodes.md#build-and-distribution) containing the approved material. The destination verifies the delivery and searches its local copy. Each release has its own version. Raw logs and private stores stay on their original nodes.

The package is delivered explicitly. Requests for additional private source material follow a separate authorization process. See the [distributed architecture](architecture.md) for the current package path and planned peer requests.

**Use an existing node reader** by asking its agent to search the reviewed shared collection. **Set up a new reader** through the [build and distribution guide](nodes.md#build-and-distribution).

## View without animation

The homepage presents the three examples in one synchronized row. It plays twice and stops on the complete results. These larger individual stills preserve the same examples.

### A troubleshooting note follows the task

![A new session retrieves a DSH installation experience and checks the actual Node version and PATH ordering after conda initialization.](assets/use-cases/reuse-a-fix.png)

### A report supplies the needed section

![The CPU timing section answers a specific question: Granite had a 53 ms query median and Jina 1119 ms, rounded from the recorded values.](assets/use-cases/read-the-useful-part.png)

### A reviewed guide reaches another node

![A reviewed offline package travels from a laptop to another node's reader while private records stay local.](assets/use-cases/carry-reviewed-knowledge.png)

## Artwork and provenance

The [editable renderer](diagrams/render_use_cases.py) produces the three GIFs, matching stills and inspection frames with Pillow. It uses the saved diagnostic lead and the published values described above. The [composition script](diagrams/combine_use_cases.py) combines their existing timelines into the homepage row. Animation timing expresses reading order and carries no performance measurement.

Run from the repository root with an unused destination.

```console
python -I -B docs/diagrams/render_use_cases.py --output ../use-case-artwork-01
```

The default fonts are Windows Segoe UI. On another system, supply existing font files with --font and --bold-font. Rendering installs nothing, reads no store and makes no network requests.
