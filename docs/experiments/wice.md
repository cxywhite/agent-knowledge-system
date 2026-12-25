# Graph retrieval and evidence quality

[Research](README.md) · [Data](summary.json) · [WiCE test set](https://github.com/ryokamoi/wice/blob/main/data/entailment_retrieval/claim/test.jsonl)

**Both rankings got 254 of 328 decisions right. They disagreed on 16.** Adding sentence links recovered more annotated evidence on average. Some of that evidence still supported only part of the claim.

We reanalyzed the paired records on 2026-12-25. Each claim came with a document. Of 358 claims, 328 had annotated evidence positions, including 111 supported, 215 partially supported and 2 unsupported claims. We excluded the other 30 unsupported claims from both comparisons here. The [four-model study](decisions.md) uses all 358.

## Sentence selection

[![Mean sentence recall rises with the reading budget for all four rankings. At 384 tokens, hybrid reaches 85.03% and anchored graph reaches 86.63%.](../assets/experiments/recall.png)](../assets/experiments/recall.pdf)

**Figure 1.** Mean evidence sentence recall across 328 WiCE claims. Each claim has equal weight. At 384 E5 tokens, the paired difference between anchored graph and hybrid was +1.61 percentage points (approximate 95% interval, −0.26 to +3.47). [Vector PDF](../assets/experiments/recall.pdf)

**Table 1.** Mean sentence recall. The last column is the change from hybrid to anchored graph ranking in percentage points, calculated before rounding.

| E5 tokens | BM25 | Dense | Hybrid | Anchored graph | Change (pp) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 96 | 51.56% | 46.69% | 52.25% | 52.55% | +0.30 |
| 192 | 69.17% | 63.67% | 71.02% | 71.44% | +0.43 |
| 384 | 83.07% | 77.98% | 85.03% | 86.63% | +1.61 |

At 384 tokens, 69 claims gained recall, 43 lost recall and 216 tied. The approximate 95% interval for the mean difference, clustered by 325 distinct documents, was **−0.26 to +3.47 points**. It includes zero. The graph method remains experimental.

<details>
<summary>Ranking and uncertainty calculation</summary>

BM25 scores lexical matches. Dense retrieval uses cosine similarity from quantized E5 embeddings. Hybrid retrieval adds `1 / (10 + rank)` across both lists, starting at rank one.

The graph connects neighboring sentences in both directions. Each of 20 rounds injects 35% of the initial hybrid score and propagates the remaining weight along the edges. Keep the top hybrid sentence, then fill the budget in graph order. Count E5 tokens per whole sentence plus one separator. These are reading budgets.

For each claim, subtract the mean paired recall change from its own change. Group identical documents and sum the centered differences within each group to obtain S. For G groups and N claims, the standard error is `sqrt(G / (G - 1) × Σ S²) / N`. The interval extends 1.96 standard errors on either side of the mean.

</details>

## When both rankings fail

At 384 tokens we compared historical scores from the project's CPU implementation using HHEM weights. The scorer read the selected sentences in document order. A score of 0.80 or higher passed. The reference label was full support in the original document.

**Table 2.** Paired decisions at the same threshold.

| Accepted by | Full support | Partial or no support | Total |
| :--- | ---: | ---: | ---: |
| Both | 57 | 20 | 77 |
| Hybrid only | 3 | 3 | 6 |
| Graph only | 5 | 5 | 10 |
| Neither | 46 | 189 | 235 |
| **Total** | **111** | **217** | **328** |

Graph ranking corrected eight decisions and introduced eight errors. Reviewing only disagreements would miss 20 of its 25 false accepts. In 14 of those 20 cases both methods had found every annotated sentence.

For example, line 145 of the public test set joins a claim about the theme of *Flights* to a claim about its historical span. The passage supports the travel theme. The eighteenth-century character belongs to a different work. The score rose from 0.751 to 0.805 and crossed the threshold. An agent could retain the theme while checking the chronology separately.

## Cross-domain leads

Sentence adjacency is one kind of relationship. [Cross-domain retrieval](../association-trial.md) follows a shared mechanism instead. An agent investigating slow parallel work might consult hardware queue measurements when the workers share one device. Separate devices weaken that link. The receiving agent still has to verify the hardware, workload and queue conditions.

The historical fixture checks a conditional filter with a supplied mechanism. It does not measure discovery of new connections. A real transfer study needs independent tasks, a recorded mechanism and evidence that the lead changed a decision. Keep those outcomes separate from sentence recall.
