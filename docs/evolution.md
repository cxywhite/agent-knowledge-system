# Architecture and project history

[Home](../README.md) · [Architecture](architecture.md) · [Roadmap](development-roadmap.md)

![Figure 1. A question leads to a compact retrieval result, then a revision check and inspection of the source.](assets/architecture.png)

*Figure 1. The everyday path reads versioned local records. A derived search index narrows the selection. Source bindings remain under the owner's control.*

## Milestones

![Figure 6. Six changes from the portable storage engine to reviewed agent feedback.](assets/history.png)

*Figure 6. Selected engineering changes in commit order. The identifiers refer to source revisions, not package releases.*

| Revision | What changed | Read more |
| :--- | :--- | :--- |
| [4d9a08d](https://github.com/cxywhite/agent-knowledge-system/commit/4d9a08d) | Local storage and explicit revisions | [Architecture](architecture.md) |
| [e5bd00b](https://github.com/cxywhite/agent-knowledge-system/commit/e5bd00b) | Multiple references into one document | [Reference cards](reference-nodes.md) |
| [3377a15](https://github.com/cxywhite/agent-knowledge-system/commit/3377a15) | Conditional cross-domain leads | [Association trial](association-trial.md) |
| [74d1164](https://github.com/cxywhite/agent-knowledge-system/commit/74d1164) | Restricted commands and task accounting | [Measurement](benchmark.md) |
| [a04df9b](https://github.com/cxywhite/agent-knowledge-system/commit/a04df9b) | Import verification and read-only access | [Import checks](import-verification.md) |
| [7c82ebd](https://github.com/cxywhite/agent-knowledge-system/commit/7c82ebd) | Installed command discovery by role | [Capabilities](installed-capabilities.md) |
| [87a8196](https://github.com/cxywhite/agent-knowledge-system/commit/87a8196) | Reviewed issue submission | [Feedback](github-feedback.md) |

## How research informs the design

The [embedding comparison](experiments/embeddings.md) separates records that neither retriever found from those lost in fusion. The [evidence study](experiments/wice.md) shows that ranking improvements can leave the decision count unchanged. The [reading study](experiments/memory.md) measures the accuracy cost of shorter inputs. These are separate decisions about retrieval, evidence and efficiency. Each can be tested before changing the daily reader.
