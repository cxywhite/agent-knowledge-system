# Research collection

[Home](../../README.md) · [Documentation](../README.md) · [Aggregate results](summary.json) · [Passage data](passage-budget.json)

**Start with a real query.** [Run the public BoolQ check](boolq.md) to import 60 passages into an isolated store, read them back and verify one selected result against its source.

**Follow a correction.** [Replay the BGE Small U8 revision](../demo.md) to see how an old reference behaves after a verified change. The [observation file](demo-results.json) pairs this run with a separate long-passage check.

## Studies

Follow a question to the method, comparison table and limitations. Click a chart to open the study.

<table>
<tr>
<td width="44%"><a href="embeddings.md"><img src="../assets/embedding.png" width="100%" alt="Which retriever fits three slots?"></a></td>
<td><strong><a href="embeddings.md">Which retriever fits three slots?</a></strong><br><br>Nine configurations searched 140 records. Granite and Jina tied at 112 hybrid hits out of 131, with very different CPU latency.</td>
</tr>
<tr>
<td width="44%"><a href="decisions.md"><img src="../assets/decisions.png" width="100%" alt="Can we trust a score of 0.80?"></a></td>
<td><strong><a href="decisions.md">Can we trust a score of 0.80?</a></strong><br><br>Four scorers accepted 22 to 285 of 358 claims. Compare the same threshold with a fixed review workload.</td>
</tr>
<tr>
<td width="44%"><a href="wice.md"><img src="../assets/recall.png" width="100%" alt="Does graph ranking help?"></a></td>
<td><strong><a href="wice.md">Does graph ranking help?</a></strong><br><br>Sentence links changed 16 decisions on 328 claims. Eight improved and eight regressed.</td>
</tr>
<tr>
<td width="44%"><a href="passages.md"><img src="../assets/passages.png" width="100%" alt="Which passage should come next?"></a></td>
<td><strong><a href="passages.md">Which passage should come next?</a></strong><br><br>In one 256-token comparison, targeting missing terms recovered four complete evidence sets and lost three.</td>
</tr>
<tr>
<td width="44%"><a href="memory.md"><img src="../assets/reading.png" width="100%" alt="How much should an agent read?"></a></td>
<td><strong><a href="memory.md">How much should an agent read?</a></strong><br><br>A targeted follow-up reduced input tokens per correct answer by 20.2% on 256 questions, with ten fewer correct answers than full text.</td>
</tr>
<tr>
<td width="44%"><a href="memory.md#reuse-under-capacity-limits"><img src="../assets/reuse.png" width="100%" alt="How much text repeats?"></a></td>
<td><strong><a href="memory.md#reuse-under-capacity-limits">How much text repeats?</a></strong><br><br>In corpus order, the largest cache saved 192,729 payload bytes. The smallest saved none.</td>
</tr>
</table>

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
