# Research collection

[Home](../../README.md) · [Documentation](../README.md) · [Aggregate results](summary.json) · [Passage data](passage-budget.json)

**Start with a real query.** [Run the public BoolQ check](boolq.md) to import 60 passages into an isolated store, read them back and verify one selected result against its source.

**Follow a correction.** [Replay the BGE Small U8 revision](../demo.md) to see how an old reference behaves after a verified change. The [observation file](demo-results.json) pairs this run with a separate long-passage check.

## Studies

Each question links to the method and comparison tables. Select a chart to open its vector PDF.

### Migration and recovery

#### [Can migration preserve relationships and leave recovery verifiable?](schema2-migration.md)

The native entry migrated and read back 1,000 public passages and consistently rejected larger batches. Fresh independent usage verified seven linked records and a restored quarantine after an initial usability failure prompted a read-only verification command. [Study and exact observations](schema2-migration.md)

### Retrieval and ranking

#### [Which retriever fits three slots?](embeddings.md)

[![Dense and hybrid top-three hits for nine embedding configurations. Jina leads dense retrieval with 116 hits.](../assets/experiments/embedding.png)](../assets/experiments/embedding.pdf)

**Figure 1.** Top-three retrieval on 131 queries over 140 records. Granite and Jina both returned 112 targets after fusion. Jina returned 116 with dense retrieval alone. [Study](embeddings.md)

#### [Can we trust a score of 0.80?](decisions.md)

[![Four scorers accept 22, 65, 221 and 285 claims. Partial support accounts for 169 of the last 285.](../assets/experiments/decisions.png)](../assets/experiments/decisions.pdf)

**Figure 2.** At a threshold of 0.80, four scorers accepted between 22 and 285 of 358 WiCE claims. The segments show the human labels of the accepted claims. [Study](decisions.md)

#### [Does graph ranking help?](wice.md#sentence-selection)

[![Mean sentence recall rises with the reading budget for all four rankings. At 384 tokens, hybrid reaches 85.03% and anchored graph reaches 86.63%.](../assets/experiments/recall.png)](../assets/experiments/recall.pdf)

**Figure 3.** Sentence recall on 328 WiCE claims with evidence annotations. At 384 E5 tokens, graph ranking gained 1.61 percentage points over hybrid. Both rankings yielded 254 correct support decisions. [Study](wice.md#sentence-selection)

### Reading and cost

#### [Where does native lookup time go?](lookup-timing.md)

Opt-in phase timing preserved results in six same-store comparisons and six independent user comparisons. An unaided ordinary Codex session imported five public records once and read back all eight bodies exactly. Timings expose loading and snapshot validation costs; uncontrolled caches and background load prevent a speedup claim. [Study and exact observations](lookup-timing.md)

#### [Which passage should come next?](passages.md#compare-the-same-limits)

[![Coverage gains and losses alongside the change in total body tokens for six WiCE comparisons.](../assets/experiments/passages.png)](../assets/experiments/passages.pdf)

**Figure 4.** Targeted versus sequential reading on WiCE. At a 256-token limit, support ranking gained four complete evidence sets and lost three among 111 supported claims. The extra cost across all 358 claims was 657 body tokens. [Study](passages.md#compare-the-same-limits)

#### [How much should an agent read?](memory.md#reading-policy)

[![Full passages give the highest accuracy. The highest-ranked chunk alone uses the fewest input tokens per correct answer.](../assets/experiments/reading.png)](../assets/experiments/reading.pdf)

**Figure 5.** Reading policies on 256 BoolQ questions. A targeted follow-up used 20.2% fewer input tokens per correct answer than full passages and yielded ten fewer correct answers. [Study](memory.md#reading-policy)

#### [How much text repeats?](memory.md#reuse-under-capacity-limits)

[![The smallest cache yields no references. The largest yields 331 references and saves 192,729 bytes.](../assets/experiments/reuse.png)](../assets/experiments/reuse.pdf)

**Figure 6.** Cold-cache replay of 3,270 BoolQ passages in source order. Each row gives the byte limit and entry limit (in parentheses). The 2 MiB cache saved 192,729 bytes through 331 references. [Study](memory.md#reuse-under-capacity-limits)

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

## Reproducing the figures

[Render the six charts](render_figures.py) from [summary.json](summary.json) and [passage-budget.json](passage-budget.json) with Matplotlib 3.11.2. Run `python -I -B docs/experiments/render_figures.py ../study-figures` from the repository root with a new output directory. Each plot has a 6.8-inch vector PDF for full-width placement and a 400 dpi PNG for the web.
