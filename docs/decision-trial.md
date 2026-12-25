# Trial of evidence assessment and references to text and figures

2026-12-23 · Local offline prototype · [Technical sources](technical-sources.md)

## Assessing a question

Can prewarming halve first-read latency? The original figure compares first-step hit rates and preload volumes across several prewarming strategies. It provides a method for comparison. Verifying the reduction requires first-read latency measurements and a baseline under the same workload.

~~~text
Authorized search view
  ├─ Top 3 lexical results ─┐
  └─ Top 3 vector results ──┴─ Fuse and rerank → Verify the original evidence
                                     ↑                     │
                                     └─ Add a reference if evidence is missing
                                                           ↓
                         ┌─ Subject, metric, conditions, value, counterexamples
                         ├─ Distribution over semantic relations, applicability
                         └─ Transferability of methods, value of ideas
                                                           ↓
                                Return evidence, gaps, and leads for each claim
~~~

1. Assess one verifiable claim at a time. The caller specifies the subject, expected facts, conditions, and current permissions, then passes the actual evidence to [decide](../src/agent_knowledge/search/decision.py). Check version consistency within each source, reference bindings, the text budget, and permissions at delivery. Multiple charts from one revision of an original count as one source. Each batch allows up to 24 items and 16 KiB of text in total, with a limit of 4096 characters per item.
2. The [choice adapter](../src/agent_knowledge/search/choices.py) offers three mutually exclusive answers to one question. The evidence supports the claim, provides insufficient information, or contradicts the claim. Ask separate questions about applicability, relevance, methods, and ideas. The model sees only the question and authorized excerpts. Skip the corresponding question if no method or idea was supplied. The caller supplies the model backend. The adapter accepts option scores from a local model.
3. The [evidence rules](../src/agent_knowledge/search/support.py) require direct observations for every required fact. The model may only lower the level of acceptance, flag counterexamples for review, or retain methods and ideas as leads. If a required model call fails, route otherwise acceptable facts to review. Explicitly disabling the model preserves the rules-only workflow. Retain evidence on both sides of a conflict.
4. The [supplemental search](../src/agent_knowledge/search/supplement.py) considers authorized candidates from both rankings that have yet to appear, and only when evidence is missing. It checks titles for missing query terms. By default, it adds at most one reference and never reads the original automatically. Repeat the search if permissions, revisions, hard filters, or index coverage change.
5. [Calibration and scoring](../src/agent_knowledge/metrics/decision_quality.py) split the calibration and holdout sets by source. Fit the temperature on the calibration set alone. Report counts of correct classifications, false acceptances, and missed positives. The trial thresholds were 0.80 for support, 0.70 for applicability, and 0.70 for transferability. The latter two still require independent annotation and calibration.

## Original documents and multiple pieces of evidence

~~~text
Document revision
├─ Background
├─ Methods     → Explanation, system diagram, flowchart
├─ Experiments → Conditions, data table, performance curves
└─ Conclusions → Depend on the conditions, table, and curves
~~~

The host supplies reviewed nodes, page numbers, and regions to the [text and figure module](../src/agent_knowledge/records/illustrated.py). Each original supports up to 100 nodes. Create reference cards with `prepare`, save them together with `submit_batch`, and use `references.bind` to check the receipt and pin the revision. Store private bindings separately.

Use `browse` to list only the permitted immediate children of a section. To retrieve text or an image region, use `read_node` to verify the original and its dependencies. Check them again after decoding. Fetch one region per call, with a maximum of 64 KiB for text or 8 MiB for an image. Before parsing, the host must also limit the original file size, decoded pixel count, and resource use.

Page numbers start at 1. Measure normalized rectangles from the top left of the page as displayed. Keep captions, page order, layout, file checksums, and dependencies local. Public discovery cards may contain only separately reviewed fields and logical references. Validate decoders separately for scans, rotated pages, and merged table headers. Keep navigation available when no suitable decoder exists.

The [table module](../src/agent_knowledge/records/table_evidence.py) handles tables extracted row by row with one cell per line. Check column order, units, and statistics against the rendered page, then bind a fingerprint of the exact text and revision. The module checks row and column completeness, the subject, and the metric. It preserves missing-value markers. A reading of 0 differs from a dash. Recheck the table if a column name changes, a cell is missing, or the original revision changes. The caller maps the question to the table conditions.

## Offline review

The historical regression command was `python -I -X utf8 -B scripts/check.py` from the project root. The general regression suite used only synthetic fixtures and required no GPU or model files. The model trial used a [fixed Chinese question set](../examples/decision-cases.json) with 24 questions on 8 documents for calibration and 48 questions on 16 other documents for holdout evaluation. Each document had one question each for support, insufficient evidence, and contradiction.

The trial favored retaining table header and scope checks and using the model to assist judgment. The next round was to use different papers and question writers, focusing on mismatched conditions, contrary evidence, and indirect leads. Compare the number of direct answers at equal false acceptance rates before comparing speed, model residency, and GPU memory use. The offline trial leaves the routine interface unchanged. When the trial is disabled, the caller continues to use the original retrieval and structured evidence checks.
