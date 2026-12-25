# Research collection

[Home](../../README.md) · [Documentation](../README.md) · [Aggregate data](summary.json) · [Project history](../evolution.md)

A retrieval system can locate the right report and still cite the wrong result. We measure storage integrity, retrieval, evidence quality and reading cost separately so a change in one stage can be traced to its effect on the next.

| Research question | Population | Primary measure |
| :--- | :--- | :--- |
| [Can we recover every original passage?](boolq.md) | 60 public BoolQ records | Exact readback |
| [Which embedding works under a three-result limit?](embeddings.md) | 140 records, 9 configurations | Target rank and CPU time |
| [When should a model hold a claim for review?](decisions.md) | All 358 WiCE claims | False accepts and misses |
| [Do sentence links improve evidence selection?](wice.md) | 328 annotated WiCE claims | Paired recall and decisions |
| [Can a method transfer across domains?](wice.md#cross-domain-leads) | Historical design study | Conditions for following a lead |
| [How much context should an agent read?](memory.md) | 256 BoolQ questions | Input tokens per correct answer |
| [What can a session reuse?](memory.md#reuse-under-capacity-limits) | 3,270 passages in source order | Encoded bytes and exact references |

## How to interpret the studies

**Repository acceptance.** The [BoolQ check](boolq.md) runs directly from this checkout with a pinned public file. Run it against a fresh store.

**Historical experiments.** The other studies summarize local research. Their model pipelines were project implementations. They describe the measured configurations and do not represent official upstream benchmark scores. Tables and figures share a [versioned JSON summary](summary.json). Local corpora, raw outputs, model files and original research environments stay outside this distribution.

**Design evidence.** Earlier [session recovery](../session-trial.md) and [association](../association-trial.md) fixtures document what the rules do. Those fixtures are excluded from the real-data totals.

## Reporting convention

State the source, selection rule, unit, denominator and measurement boundary. Compare methods on the same input. Report failure cases and paired changes alongside averages. Keep the original observation when adding a new run. Review any proposed aggregate for sensitive content before publishing it.
