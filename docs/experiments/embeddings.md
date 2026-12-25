# Embeddings under a three-result limit

[Research](README.md) · [Data](summary.json) · [Retrieval protocol](../agents.md)

**Granite and Jina both placed the target in the first three hybrid results for 112 of 131 questions.** Jina led dense retrieval at 116. Granite had a much lower median query time in this CPU run. A smaller, quantized BGE model finished one hybrid hit behind the leaders.

[![Dense and hybrid top-three hits for nine embedding configurations. Jina leads dense retrieval with 116 hits.](../assets/experiments/embedding.png)](../assets/experiments/embedding.pdf)

**Figure 1.** Top-three retrieval on 131 queries over 140 records. We removed question aliases before indexing. Each line joins the two hit counts for one configuration. The nested markers indicate a tie at 109. [Vector PDF](../assets/experiments/embedding.pdf)

## Results

**Table 1.** Counts of queries that returned the target. The first four columns use 131 questions. The last column uses 41 historical positive queries. The groups overlap in target records.

| Configuration | Dense @1 | Dense @3 | Hybrid @1 | Hybrid @3 | History @3 |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Granite 311M R2 | 97 | 111 | 91 | **112** | **39** |
| Jina v5 Nano Retrieval | 96 | **116** | 90 | **112** | **39** |
| EmbeddingGemma 2 Text | 91 | 113 | 91 | 110 | 37 |
| Qwen3 Embedding 0.6B | 93 | 109 | **92** | 109 | 37 |
| BGE Large Chinese | 95 | 112 | **92** | 110 | 33 |
| BGE Small U8 | 88 | 108 | 90 | 111 | 33 |
| BGE Small U8, lowercase | 86 | 103 | 90 | 108 | 31 |
| BGE Small F32 | 87 | 109 | 91 | 110 | 34 |
| Multilingual E5 Small U8 | 84 | 103 | 81 | 106 | 31 |

The lexical search alone returned 90 of 131 targets in the first three results and 25 of 41 on the historical queries. With Granite, at least one of the two lists contained the target in 120 cases. Fusion excluded 8 of those targets. On the other 11 questions, neither list had the target. Reranking alone can address only the first group.

**Table 2.** Median elapsed time over 20 serial queries and peak process working set. The median includes encoding and comparison with all 140 records. Memory includes building both indexes and batch replay.

| Configuration | Median (ms) | Peak (MiB) |
| :--- | ---: | ---: |
| Granite 311M R2 | 52.89 | 636.8 |
| Jina v5 Nano Retrieval | 1,118.60 | 408.9 |
| EmbeddingGemma 2 Text | 1,428.65 | 636.4 |
| Qwen3 Embedding 0.6B | 366.78 | 1,265.6 |
| BGE Large Chinese | 310.36 | 594.8 |
| BGE Small U8 | 17.96 | 214.8 |
| BGE Small U8, lowercase | 15.66 | 217.7 |
| BGE Small F32 | 20.76 | 338.1 |
| Multilingual E5 Small U8 | 15.75 | 655.9 |

## Method

On 2026-12-22, each configuration ran in a separate Windows CPU process with one thread per ONNX inference and up to four concurrent calls during indexing and batch replay. Eight weight sets produced nine configurations. The additional run lowercased English input for BGE Small U8.

The authorized collection contained 140 current, undisputed records. For 131 records, we used the first stored question as a query and removed all question aliases from every indexed record. None of the corresponding target texts contained the complete question. This measures recovery of known records. The separate historical queries used the full index.

Dense retrieval ranks by cosine similarity. Hybrid retrieval combines the first three lexical and vector ranks using reciprocal ranks and breaks ties in favor of the vector order. The recorded metric is target inclusion. A separate [evidence study](decisions.md) asks whether a passage supports a conclusion.
