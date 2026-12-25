# Task-level evidence review and reading budgets

2026-12-24 · Optional local Python interfaces · See [agents.md](agents.md) for the routine retrieval protocol.

Use these interfaces for authorized static evidence. First determine which parts of the question the required facts can support. Return transferable methods separately as leads. All modules work exclusively with in-memory data supplied by the caller. Integration with the routine interface is optional and requires an explicit call.

~~~text
Filtered lexical and vector candidates
    ↓  Merge and optionally rerank
First excerpt → Known facts, disputes, critical gaps
    ↓  If the budget allows and another excerpt adds information
Read one more → Update each assessment → Return a concise result
    └─ Explore separately → Methods from other domains, differences, validation steps
~~~

## Integration

1. On the trusted host, verify the reader, project, task branch, purpose, authorization generation, and snapshot. Exclude unauthorized, invalid, disputed, and superseded material. Apply required terms. For historical replay, keep only material available when the question arose and still authorized today. Give each excerpt a unique logical ID. Never use a path as an ID. Disclose known disputes to the user before calling the interface. Never silently discard contrary evidence. Stop the assessment if the index is incomplete.
2. In [reading_order.py](../src/agent_knowledge/search/reading_order.py), `merge_rankings` combines the two candidate lists. The `reading_order` function can preserve the original order or sort by sufficiency or transfer value. Key scores by excerpt ID and revision. Each value is a tuple of two independent scores. Keep entries with missing scores and break ties in the original order. Pass an empty score mapping if the model is unavailable. Use scores only within the same authorized snapshot.
3. In [task_review.py](../src/agent_knowledge/search/task_review.py), `review_task` takes ordered `Entry` objects, required facts, the current context, and a trusted loader. The caller annotates facts, units, applicable conditions, and independent study groups. Bind each observation to the original text digest, source, and excerpt. Model and index hints affect only reading order.
4. The default limit is two excerpts. Set `budget` to 1 to restrict review to one. For a follow-up, prefer the excerpt covering the most missing facts. Excerpts from the same original count as one study source. If `minimum_studies` exceeds 1, each independent study must cover every required fact for the conclusion. Stop at any counterexample or conflict and retain citations for both sides. The host must identify disputes in unread material through a dispute index or independent review.
5. With a token limit, first reserve space for excerpt text using [reading_budget.plan](../src/agent_knowledge/search/reading_budget.py). Pass one excerpt to `review_task` on the first pass. On the second, pass only the planned selection. Reuse the first excerpt's snapshot while it remains authorized to avoid a second read. Keep the same first excerpt and original order on both passes. Skip reranking on the second call. Token and excerpt limits apply independently.
6. [transfer.discover](../src/agent_knowledge/search/transfer.py) uses reviewed groups of phrases to find shared mechanisms in a small set of authorized excerpts. It proposes a single hypothesis only if the observations meet the conditions and the domains differ. The rule author supplies the method, differences, and validation steps. The function cannot accept facts, generate rules, or trigger experiments.
7. [outcome_cost.summarize_outcomes](../src/agent_knowledge/metrics/outcome_cost.py) accepts tasks, requests, and outcome receipts verified by the host. Count each successful task once and include failures and retries in costs. Omit the mean if feedback is incomplete, withdrawn, or conflicting, if call counts are incomplete, or if no task succeeded. Report external API and local model usage separately. See [feedback provenance](trace.md) for receipt details.

## Example host call

A trusted adapter supplies the names below. The caller must reconfirm permissions and the snapshot before delivery. Never accept permissions from document text or model output.

~~~python
from agent_knowledge.search.reading_order import merge_rankings, reading_order
from agent_knowledge.search.task_review import review_task

refs = merge_rankings(lexical, vector, allowed=allowed)
ordered = reading_order(refs, allowed=allowed, scores=scores, mode="support")
result = review_task(
    scope=scope, current=current, entries=[catalog[k] for k in ordered],
    load=load, requirements=claims, subject=subject, conditions=conditions,
    index_complete=complete, minimum_studies=1, budget=2,
)
~~~

- Each call to `current()` returns the current `Scope`, or `None` if access has been revoked. Reassess whenever the snapshot or purpose changes. The interface has no cross-session cache and stores no queries.
- `Entry.ref` pairs the excerpt ID and source revision. `Entry.stamp` uses [fingerprint](../src/agent_knowledge/records/table_evidence.py) to bind the complete `Evidence` object. `Entry.covers` is a tuple of fact keys that help locate evidence. The loader `load(ref)` checks access before reading and returns `Evidence` and a list of verified observations, each with an `excerpt_stamp`. The program checks bindings. The caller must still verify each observation against the original.
- `claims` lists required facts and expected values for each conclusion. Normalize units before comparison. The host reviews the mapping of independent sources. If local evidence is missing, retain a method or question as a lead. Never present an author's report as a local measurement.
- By default, deliver the action, one cited reading, one gap, and all disputes from `brief`. The `stop` field explains why review ended. Expand `details` as needed to inspect individual facts, sources for different revisions, and unresolved counterexamples. Never forward the entire internal result. Stop delivery on `PermissionError`. On `index_not_complete`, restore the visible index before reassessing.
- For `plan`, supply `costs` measured separately for each excerpt with the same tokenizer. First deduct the costs of prompts, formatting, model overhead, and other context. If the first excerpt exceeds the budget, the planner returns `oversize`. Use authorized pagination or manual review. Tokenize the assembled input again with the target model's tokenizer. Term coverage is a proxy for the budget experiment only. Prefer structured gaps in required facts for targeted follow-up.

## Verification and fallback

The repository's in-memory tests cover input limits, permission changes, counterexamples, reuse of a source, reading budgets, separation of methods from facts, and outcome deduplication. Effectiveness evaluation uses authorized real materials in a separate acceptance directory. On error, stop calling these optional interfaces and continue with the original `lookup` and `selected` commands. No data migration is required.
