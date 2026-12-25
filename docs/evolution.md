# Architecture and project history

[Home](../README.md) · [Architecture](architecture.md) · [Roadmap](development-roadmap.md)

![A search can lead to a reviewed correction and another query.](assets/architecture.png)

*Blue shows the agent reading a record. Green shows how an explicitly reported gap can lead to an owner-approved change. The agent initiates the next lookup.*

## Two ways to recover

| Situation | Agent action | Owner action |
| :--- | :--- | :--- |
| No candidate | Check required terms and try a clearer question once. | Investigate recurring misses in [retrieval feedback](retrieval-trial.md). |
| Stale or disputed revision | Stop using it and request the current evidence. | Verify the source, then approve a revision or leave the dispute open. |
| Missing context | Identify the missing condition and [request a source section](reference-nodes.md). | Submit an approved addition, verify the receipt and check the new index. |

A report does not trigger a write. After an approved update, replay the original query and check the returned revision. This last step tests whether the change actually helped.

## Milestones

![Six changes from the portable storage engine to reviewed agent feedback.](assets/history.png)

*Selected engineering changes in commit order. The identifiers refer to source revisions, not package releases.*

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
