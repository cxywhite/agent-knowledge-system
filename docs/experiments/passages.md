# Choosing the next passage

[Research](README.md) · [Aggregate data](passage-budget.json) · [WiCE source](https://github.com/ryokamoi/wice/blob/main/data/entailment_retrieval/claim/test.jsonl)

**A smaller passage count can hide a larger reading cost.** In the uncapped support-score run, following the ranking read 716 passages and 306,150 characters. Searching for missing terms read 696 passages and 325,094 characters. The second approach read 20 fewer passages but 6.2% more text.

## Compare the same limits

[![Coverage gains and losses alongside the change in total body tokens for six WiCE comparisons.](../assets/experiments/passages.png)](../assets/experiments/passages.pdf)

**Figure 1.** Effect of targeting the second passage in WiCE. Rows give the per-claim body limit in tokens and the ranking method. (a) Claims gaining or losing complete evidence coverage among 111 supported claims. (b) Total body tokens across all 358 claims, targeted minus sequential. Negative values indicate savings. [Vector PDF](../assets/experiments/passages.pdf)

**Complete evidence sets among 111 supported claims.** Body token totals cover all 358 claims. Both policies use the same limit per claim and the same first passage.

| Limit | Ranking | Next in rank | Targeted | Next tokens | Targeted tokens |
| ---: | :--- | ---: | ---: | ---: | ---: |
| 256 | Rank fusion | 65 | 68 | 64,810 | 63,830 |
| 256 | Support score | 72 | 73 | 61,434 | 62,091 |
| 256 | Usefulness score | 64 | 67 | 63,382 | 63,321 |
| 512 | Rank fusion | 64 | 70 | 72,500 | 74,225 |
| 512 | Support score | 73 | 75 | 68,435 | 71,612 |
| 512 | Usefulness score | 69 | 74 | 70,141 | 73,689 |

At 256 tokens, the support scorer gained four complete sets and lost three. The net gain of one cost 657 more body tokens across the full test set. At the same limit, rank fusion gained three on balance and used 980 fewer tokens. A targeted second read has a different cost for each ranking.

## Experimental setup

The 2026-12-24 project experiment split the original documents into 11,425 non-overlapping passages of four sentences or fewer. Lexical retrieval and Granite each contributed up to three candidates per claim. Reciprocal rank fusion combined the lists into 1,578 candidates. The lexical path shortened 29 claims at 240 characters. Vector retrieval and model scoring used the complete claims.

The two alternative rankings used the project's local implementations of Groundedness Judge for support and Tiny-Jev 1.7B for usefulness. The sequential policy reads the next fitting passage. The targeted policy looks for terms from the claim missing from the first passage and stops if no candidate supplies them. A first passage longer than the limit counts as oversized. The [data file](passage-budget.json) includes those counts. Token totals use the Tiny-Jev tokenizer on passage bodies only.

A claim counts as covered if the selected sentences contain at least one complete, nonempty set of annotated evidence. The [sentence study](wice.md) instead averages the fraction of annotated sentences found in each claim. Both measures concern evidence retrieval. The [decision study](decisions.md) asks whether the full claim should pass.
