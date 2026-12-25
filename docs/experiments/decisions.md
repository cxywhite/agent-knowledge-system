# Evidence scores and abstention

[Research](README.md) · [Data](summary.json) · [Evidence protocol](../decision-trial.md)

**At a score of 0.80, the four models accepted between 22 and 285 of the same 358 claims.** A common numerical threshold produces different review workloads. When each model could accept exactly 65 claims, the two leading models differed by one fully supported claim.

[![Four scorers accept 22, 65, 221 and 285 claims. Partial support accounts for 169 of the last 285.](../assets/experiments/decisions.png)](../assets/experiments/decisions.pdf)

**Figure 1.** Acceptance by reference label for 358 WiCE claims. A claim passed when its highest window score reached 0.80. Bar ends show totals. Only fully supported claims count as correct acceptances. [Vector PDF](../assets/experiments/decisions.pdf)

## Fixed threshold

**Table 1.** WiCE claim test set, 2026-12-23. All 111 fully supported, 215 partially supported and 32 unsupported claims are included. Partial support can supply a useful lead, but accepting the complete claim counts as an error.

| Scorer | Pass | Full | Partial | Unsupported | Missed full | Brier |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Groundedness Judge | 22 | 21 | 1 | 0 | 90 | 0.157 |
| HHEM 2.1 | 65 | 49 | 16 | 0 | 62 | 0.156 |
| Tiny-Jev 1.7B | 221 | 91 | 126 | 4 | 20 | 0.410 |
| Tiny-Jev 0.6B | 285 | 103 | 169 | 13 | 8 | 0.529 |

The Brier score is the mean squared difference between the support score and the binary full-support label. Lower values indicate smaller errors. For example, Tiny-Jev 1.7B scored 152 claims at or above 0.95. Only 73 were fully supported. A score of 0.95 here cannot be read as a 95% chance of full support.

## Equal acceptance budget

**Table 2.** Rank each model's scores and take its top 65 claims. The last column counts all other labels in that selection.

| Scorer | Fully supported | Other labels |
| :--- | ---: | ---: |
| Groundedness Judge | 50 | 15 |
| HHEM 2.1 | 49 | 16 |
| Tiny-Jev 1.7B | 40 | 25 |
| Tiny-Jev 0.6B | 26 | 39 |

For an agent, a high-scoring partial match warrants a narrower question. Preserve the fact that has support and request the missing condition before citing the whole claim. See [a concrete example](wice.md#when-both-rankings-fail).

## Experimental setup

The local PyTorch implementations used the pinned weights for [Groundedness Judge](https://huggingface.co/ctxflow/groundedness-judge-qwen3-0.6b/tree/fc6c3506a20e5f9438a31496a181a3f9f366cf30), [HHEM](https://huggingface.co/vectara/hallucination_evaluation_model/tree/de9a5e6ba9ba49531a022dba17e35ffeb2a6fad8), [Tiny-Jev 1.7B](https://huggingface.co/lostargon/Tiny-Jev-1.7B/tree/c41bcf3f191407c779bd2ebce1b992dd1469437f) and [Tiny-Jev 0.6B](https://huggingface.co/lostargon/Tiny-Jev/tree/62449fb3272d68fb8c8fe8a33082566643a76d0b). These results belong to the project's historical scoring pipeline.

Each model received the [original WiCE claim and its document](https://github.com/ryokamoi/wice/blob/main/data/entailment_retrieval/claim/test.jsonl) without labels or evidence positions. Groundedness Judge tokenization produced 1,029 shared windows of about 900 body tokens or fewer, with 128 tokens of overlap. A claim passed if its maximum window score reached 0.80. This favors a strong individual passage when evidence spans multiple passages.

The [graph study](wice.md) instead scored selected sentences for the 328 claims with sentence annotations. Its acceptance counts use a different population and input policy.
