# Document references, distillation, and feedback review

## Multiple entry points for one source

Check the fixed entry point's `capabilities` first. When `original_document_binding` is `unsupported` or absent, the owner can preview and import prepared rows, reconcile the receipt and verify it. The installed reader can retrieve the resulting cards and approved evidence summaries. Original document preparation, private binding and page delivery require an authorized local adapter. Stop at the card if that adapter is unavailable. Never supply a path to the reader or load checkout code into the installed program.

For a paper and its accompanying implementation, use separate source IDs. Pin the paper edition and page or section in one manifest and the repository revision and file location in the other. Link an existing summary to the reviewed cards by ID. Preserve the prior binding when an edition changes and verify each new digest before serving text.

The local owner selects a UTF-8 text or Markdown file they have permission to read and reviews its title, description, and section boundaries. Keep the full text in the original project. Create one `reference` record per distinct question. Put alternative phrasings in `question_aliases` and terms in `tags`. Start with the overview and frequently used sections. Add entries as new questions reveal gaps.

This example uses only synthetic data. It uses the project's `src` import path in a trusted local program.

~~~python
import uuid
from agent_knowledge.records.references import prepare, bind

rows, manifest = prepare(
    b"Demo\nQueue delay\nTransport cost\n",
    source=str(uuid.uuid4()), edition=str(uuid.uuid4()),
    topic="performance/latency", scope="Synthetic design",
    sections=[
        dict(key="queue", first=2, last=2, title="Queue delay",
             summary="Measure time before dispatch.", aliases=["Why wait?"], tags=["queue"]),
        dict(key="transfer", first=3, last=3, title="Transfer cost",
             summary="Measure delivery time.", aliases=["How long to copy?"], tags=["transport"]),
    ])
~~~

1. Assign each document a random `source` ID and each new version a new `edition` ID. Retain both IDs. Each `key` must be unique within the document and stable across editions. Line numbers start at 1 and include both endpoints. Records may refer to the same passage. The current limits are 8 MiB per input and 100 entries per batch.
2. Store the `manifest`, the approved binding to the exact source file, and the content checksum separately on the local node. Requests carry no paths. The `rows` contain only logical references, search fields, and short summaries. They still require a separate privacy review. Never infer authorization from the text.
3. For the first import, follow the [local batch procedure](owner-import.md). Encode each item in `rows` as one line of JSON. Run preflight checks on the entire batch and submit only after approval. Use `bind(manifest, receipt["entries"])` to pin each revision in the receipt. If you lose the receipt, only check status with the original batch ID. To update an existing `key`, use `revise` with the original revision. This avoids duplicate entries. When the source changes, the old binding stops serving text. A maintainer must review and save the binding for the new edition.
4. Start with `lookup` and `selected`. If results span unrelated topics and a specific term is essential, add it to `must` and search once more. If only the wording differs, add an alias. To read the source, a trusted local program calls [read_page](../src/agent_knowledge/records/references.py). Each page requires fresh checks of local authorization, the currently visible revision, and the source digest. Continue only at the previous page's `next_offset`. The current limit is 4096 bytes per page. Treat passages as reference material only. Never forward sensitive source text directly.
5. `request` only creates a logical request with an operation ID. For cross-node access, an independent trusted router and the owner must verify identity, permissions, and what may be delivered. Send only reviewed summaries. Transfer files separately over a restricted data channel. This module provides no networking, automatic discovery, or authorization. Multiple entries for one document count as one source.

## When to involve an agent

The [parent index planner](../src/agent_knowledge/catalog/summary_plan.py) accepts authorized snapshots of immediate subdirectories. For each parent, `plan_batch` consolidates requests using the latest complete snapshot. By default, it lists directories only. The caller may supply reviewed summaries of immediate children within the same visibility scope. Do not send full documents. The `visibility_digest` must distinguish the store, namespace, and reader's effective permissions.

- Set `agent_available` only when semantic summarization is necessary. Browsing still works without an agent. The caller manages the cache and uses `reuse_key` to reuse reviewed summaries with identical scope and content. The `cache_key` also binds the current directory version. Never submit a stale candidate directly.
- `validate_candidate` checks the current version and coverage of each item. Review the meaning separately for accuracy. After an unrelated directory edit, you can reuse the text and check it against the new snapshot.
- `distillation_advice` counts only confirmed uses of the same revision and data type. By default, it recommends distillation after three independent tasks. The threshold is configurable. Clicks, views, uses without receipts, and withdrawn uses do not count. A standalone conclusion must retain its conditions, counterexamples, source edition, and section. The recommendation writes nothing to the knowledge base.

## Feedback review

The [feedback tool](../scripts/feedback.py) reads one redacted JSON object of up to 64 KiB from standard input. This initial example uses a synthetic commit ID.

~~~powershell
'{"schema":"improvement/1","feedback_id":"case-1","base_commit":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","events":[]}' | python -I -X utf8 -B scripts/feedback.py
~~~

The response gives the `stage`, `status`, and `required_evidence` for the next step. Keep facts and receipts in an append-only local record. Fill in the template with actual results and resubmit the complete history.

Use `success` for success. For a failure, add only `receipt_id` to the basic fields. The tool returns `blocked`. For an uncertain outcome, use `unknown`, retain the original operation ID, and reconcile the operation first. See the [synthetic regression cases](../tests/test_improvement.py) for complete examples.

Reproduce the problem → Have the agent diagnose it and compare options → Compare on the same samples and check counterexamples → Run the full regression suite → Verify authorization → Release → Check CI on the same commit → Close the issue → Record the lesson.

The tool checks only the evidence fields and their order. It cannot authenticate external receipts. It executes no commands, calls no models, writes no records to the knowledge base, and publishes nothing. Never substitute synthetic events for actual acceptance evidence.

## Method sources

- [Azure AI Search](https://learn.microsoft.com/en-us/azure/search/search-how-to-define-index-projections) and [LangChain](https://reference.langchain.com/python/langchain-classic/retrievers/parent_document_retriever/ParentDocumentRetriever) inform the one-to-many mapping and retrieval of exact passages. This project uses its local lexical index.
- [PageIndex](https://pageindex.ai/docs/tutorials/tree-search) informs hierarchical navigation. Routine searches prioritize directories and required terms.
- The Superpowers guides on [systematic debugging](https://github.com/obra/superpowers/blob/main/skills/systematic-debugging/SKILL.md) and [verification before completion](https://github.com/obra/superpowers/blob/main/skills/verification-before-completion/SKILL.md) inform reproduction, single-variable checks, and acceptance criteria. These methods add no third-party runtime dependencies.
