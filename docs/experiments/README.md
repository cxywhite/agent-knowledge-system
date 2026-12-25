# Research collection

[Home](../../README.md) · [Documentation](../README.md) · [Aggregate results](summary.json) · [Passage data](passage-budget.json)

**Start with a real query.** [Run the public BoolQ check](boolq.md) to import 60 passages into an isolated store, read them back and verify one selected result against its source.

**Follow a correction.** [Replay the BGE Small U8 revision](../demo.md) to see how an old reference behaves after a verified change. The [observation file](demo-results.json) pairs this run with a separate long-passage check.

## Studies

Follow each question to the method, comparison table and limitations. The full-size charts stay on their study pages so the numbers remain readable when the index is viewed on a small screen.

### Retrieval and ranking

![Nine retrieval configurations compared across recall and latency.](../assets/embedding.png)

**Figure 1.** Dense and hybrid retrieval across nine configurations. The detailed [embedding report](embeddings.md) contains the research question, method, setup, tables and result interpretation.

**[Which retriever fits three slots?](embeddings.md)** Nine configurations searched 140 records. Granite and Jina tied at 112 hybrid hits out of 131, with different CPU latency. The report separates recall from speed and shows where hybrid ranking lost an already-found result.

![Evidence decision results for four probability scorers.](../assets/decisions.png)

**Figure 2.** Evidence scoring at a fixed threshold. The detailed [decision report](decisions.md) defines the claim population, setup, threshold and acceptance trade-off.

**[Can we trust a score of 0.80?](decisions.md)** Four scorers accepted 22 to 285 of 358 claims. The same threshold produces very different review workloads, so a score is evidence for a decision rather than a universal truth.

![Graph-assisted evidence decisions on the WiCE assertions.](../assets/recall.png)

**Figure 3.** Sentence recall under graph-assisted ranking. The detailed [graph report](wice.md) records the paired design, evidence annotations and regressions.

**[Does graph ranking help?](wice.md)** Sentence links changed 16 decisions on 328 claims. Eight improved and eight regressed, which is why the study keeps both the original and graph-assisted results.

### Reading and cost

![Passage selection and evidence completion results.](../assets/passages.png)

**Figure 4.** Passage selection gains, losses and reading cost. The detailed [passage report](passages.md) defines the evidence-set metric and comparison limits.

**[Which passage should come next?](passages.md)** In one 256-question comparison, targeting missing terms recovered four complete evidence sets and lost three.

![Accuracy and input cost for three reading policies.](../assets/reading.png)

**Figure 5.** Accuracy and input cost under three reading policies. The detailed [memory report](memory.md) gives the public data source, token accounting and accepted-task trade-off.

**[How much should an agent read?](memory.md)** Targeted follow-up reduced input tokens per correct answer by 20.2% on 256 questions, with ten fewer correct answers than full text.

![Repeated-passage reuse under several capacity limits.](../assets/reuse.png)

**Figure 6.** Repeated-passage reuse under capacity limits. The detailed [memory report](memory.md#reuse-under-capacity-limits) separates encoded bytes from agent API cost.

**[How much text repeats?](memory.md#reuse-under-capacity-limits)** In corpus order, the largest cache saved 192,729 payload bytes. The smallest saved none.

## Design notebook

| Question | Where to look | Evidence available |
| :--- | :--- | :--- |
| How does a correction reach the next task? | [Revision and feedback loop](../evolution.md) | Implemented controls and explicit review steps |
| Can one report serve many questions? | [Reference cards](../reference-nodes.md) | Source binding and chapter design |
| When could another field offer a useful lead? | [Cross-domain search](../association-trial.md) | Historical fixture with a supplied mechanism |
| What survives a context reset? | [Session design](../session-memory.md) and [trial](../session-trial.md) | Synthetic recovery events |
| How do we account for failed calls? | [Task accounting](../benchmark.md) | Metric definition and exclusions |

## Reading the results

The storage check runs from this checkout. The six illustrations above summarize historical local research using project implementations. The model studies are separate from daily CLI behavior and official upstream benchmarks. The design fixtures do not contribute to the real-data totals.

Each report specifies its population and unit. Keep input tokens, serialized bytes and accepted tasks separate. When adding a study, preserve earlier measurements and include the assumptions, trade-offs and failure cases. Publish reviewed aggregates only.
