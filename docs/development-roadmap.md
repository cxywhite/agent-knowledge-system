# Knowledge base development roadmap and acceptance plan

Recorded on 2026-12-22. Development starts from commit `3377a15`, with Phases 1 and 2 running in parallel.

Agents in different workspaces should be able to find relevant prior work reliably, verify the evidence, and save new knowledge with explicit authorization. We also need to measure whether each improvement reduces the cost per task that passes acceptance.

P0, P1, and P2 indicate development order. Access controls, privacy, preservation of originals, and recoverability apply throughout. This plan grants no permission to deploy, send material externally, or access raw sessions.

## Distributed personal knowledge

The owner decides which lessons can travel between projects, devices and agent clients. Today a [local query](agents.md) reads a specific revision and a [standalone reader](nodes.md) searches reviewed offline material. The [CLI replay](handoff.md) covers separate processes on one machine. Codex and DSH already use locally configured entry points. The next publication checks should make their versioned cross-client and cross-device results reproducible without disclosing private bindings.

| Goal | What would demonstrate it |
| :--- | :--- |
| Reuse a preference across projects | Apply a general writing preference in one project and respect a local exception in another. Check both outputs with the owner. |
| Switch agent clients | Document the existing Codex and DSH entry-point setup with named client versions. Have one submit an approved finding and the other retrieve it. Revise it and check how both handle the old reference. |
| Share across devices | Deliver one reviewed note to a second offline reader. Verify that an excluded private note remains unavailable. Before enabling live synchronization, test updates, withdrawals and interrupted transfers. |
| Reduce repetition | Compare the same tasks with and without prior knowledge. Count repeated explanations and total tokens per accepted task, including retries. Report quality and success rates alongside cost. |

## P0. Stabilize entry points and evaluation

| Phase | Existing capabilities | Development and acceptance criteria |
| --- | --- | --- |
| 1. Windows entry point for daily use | The shared code now includes [lock diagnostics, pagination, and batch preflight checks](owner-import.md). The previous daily build remains pinned separately. | Verify the version in a new directory. Use the same entry point from different working directories. Limit routine readers to search, full-text reads, pagination, and evidence access. Reserve batch preflight checks, write confirmation, and reconciliation by original ID for the owner. Retain the previous version and rollback instructions. |
| 2. Retrieval and cost baseline | Review records for real questions and a separate set of synthetic examples are available. | Freeze the corpus, questions, labels, and policies. Separate development and held-out questions by both project and source. Record initial hits, follow-up searches, incorrect recommendations, abstentions, latency, model usage coverage, and cost. Keep private question sets on the local machine only. |
| 3. Local embedding comparison | Earlier trials covered vector inputs and rank fusion. | Use the same questions and candidate budget as in Phase 2. Compare lexical retrieval, lexical retrieval with added terms, embeddings generated locally, and hybrid ranking. Measure CPU, memory, and disk use, cold starts, incremental updates, and average cost per accepted task. Retain a fallback that requires no model. |
| 4. Reference updates | Reads verify the original content and revision. | When a source changes, flag the old entry points first. Generate revisions for the changed sections, queue them for review, and check any knowledge derived from those sections. Cover renames, inserted sections, revoked access, duplicate imports, and reconciliation after interruption. Complete this phase before expanding the archive. |

### Phase 1. Release criteria for the daily build

- Pin the program directory, code version, and store binding. The daily entry point must neither track the development branch nor accept a store path as input. Keep personal search, owner maintenance, and shared search separate. Access to referenced originals still requires authorization from the source.
- Use only isolated synthetic stores for compatibility and switchover rehearsals. Write test records with the previous version. Find them with the new version and read them back by revision. After a commit with the new version, verify that the previous reader can still read the records. If a receipt is lost, repeated status queries must never resubmit the change.
- Check permissions, lifecycle state, and version on every page. Preserve the conditions of applicability. Reassembled long records must match the originals character for character. Never expose older evidence automatically. Run batch preflight checks by default. A failed batch must leave no partial writes. Retain the manifests from before and after each change to the daily entry point, along with the diff.
- Switch only the program in use. Retain the original store and previous version. If the switch fails, pause writes first and reconcile operations by their original IDs. Never overwrite newer records with a copy of the old store.

### Phase 2. Evaluation and acceptance criteria

- Evaluate independently worded questions separately from registered aliases. Freeze the user questions, expected revisions, counterexamples, and required terms before running retrieval. If terms are added after seeing the answer, never count the result as an initial hit.
- Cover technical identifiers, colloquial paraphrases, negation, questions with no answer despite a topic match, revoked access, expired records, and disputes. Record top-1 and top-3 hits, interference from distracting candidates, gains from follow-up searches, incorrect recommendations, cases that cannot be scored, latency distributions, and failures. Finding a lead does not count as applying it.
- To calculate **mean tokens per accepted task**, divide all attributable token usage across the batch, including failures, follow-up searches, and retries, by the number of distinct tasks that passed acceptance. Break down contributions by model. Report the success rate, gaps in usage data, and unattributed usage. Do not publish an overall mean if data are missing or the denominator is zero. Keep counting examples separate from measured model usage.
- Cite historical results from real data only with the original question set and version. Use approved, isolated, sanitized fixtures for reruns. Tests must never access user databases or online services. Mark measurements as missing when no real records exist. Synthetic scores cannot substitute for an independent blind evaluation.

## P1. Agent participation in maintenance and reuse across nodes

| Work area | Acceptance criteria |
| --- | --- |
| Independent cross-domain reasoning | Have agents generate verifiable questions on tasks with no predefined pairings between knowledge items. Independently assess the value of leads and the interference they cause. Stop if prerequisites or permissions are missing. See the [cross-domain trial](association-trial.md). |
| Cross-node requests | On a single pair of nodes, verify queries, section reads, and retrieval of originals separately before expanding. The source node checks permissions and versions and conceals paths. If the outcome is unknown, use the original ID to reconcile the operation or resume the transfer. |
| Parent indexes and on-demand growth | Propose refinements to both ordinary and reference leaves based on confirmed use in successful tasks. Summarize only visible, immediate children. Check cache validity and versions independently. Preserve counterexamples when generalizing across projects. |
| Automated maintenance and feedback | Integrate semantic deduplication, splits, merges, conflict resolution, and compensating actions for recovery into routine maintenance. Verify reproduction, the fix, regression tests, release, and issue closure against the same commit. See [feedback review](reference-nodes.md). |
| Discovery and sharing across nodes | Discover new material incrementally from authorized sources. Review it on a separate branch, isolate conflicts, and recover from disconnections. Keep private stores separate. Accept only reviewed content for sharing. |
| Costs and preferences on real tasks | Use the same tasks to evaluate stable prefixes, frequently accessed subtrees, shared preferences, and the cost of extra calls separately. |

## P2. Capacity and long-term operation

Scale from a baseline of 1,000 entries to 10,000 and then 100,000 independent synthetic knowledge entries. Check concurrency, cold starts, index growth, and tail latency. Verify long-term unattended operation, queue fairness, behavior under low disk space, restoration from backups, and upgrades across multiple nodes.

Use observed bottlenecks to assess on-demand subtree retrieval, tiered storage, personalized retrieval, assisted privacy screening, and scheduling based on model cost. Extracting lessons from sessions requires separate authorization.

## Tracking progress

For each phase review, record the date, version, scope, checks passed, untested cases, and recovery procedures. Document newly adopted methods in [technical sources](technical-sources.md). Verify released capabilities, the version selected for daily use, and offline prototypes separately.

## 2026-12-22. Phase progress

Phases 1 and 2 delivered restricted read and write entry points bound to the program directory, isolated migration rehearsals, replay of a fixed question set, scoring by revision, and usage measurement per accepted task. See the [daily build and retrieval cost baseline](benchmark.md). Each node retains its own installation, private question sets, and task acceptance records.

The next review will examine distracting candidates when the topic matches but the answer is absent. It will also check whether required terms incorrectly exclude relevant results. A fresh held-out set will then be used to compare local embedding methods.

## 2026-12-23. Runtime knowledge tree for sessions

The [design and acceptance criteria](session-memory.md) and [notes from two simulated reviews](session-memory-review-2026-12-23.md) are now available. The first checks use isolated synthetic data to verify that each turn records only permitted changes. They also cover consolidation every four turns, recovery after context compaction, and archive previews.

The trial runs alongside model reuse and retrieval experiments. All use the same definition of cost per accepted task. A later comparison will evaluate adaptive intervals on the same traces. Extraction from real sessions, persistent storage, automatic writes, and cross-node sharing each require separate authorization. See [technical sources M04–M10](technical-sources.md).

## 2026-12-23. From restoring context to applying knowledge

[Phase 1 acceptance for the session tree](session-trial.md) documents synthetic traces, recovery limits, fault injection, and simulated archiving. The fixed four-turn interval remains the baseline. The adaptive policy is for comparison only. The [retrieval and evidence trial](retrieval-and-evidence.md) covers citation formats, tie-breaking rules, three evidence states, and cross-domain generalization. See [technical sources R09–R16](technical-sources.md).

1. For each question, distinguish candidates missed during retrieval from those lost during ranking. Retain raw scores from both retrieval methods. Compare deeper retrieval, adaptive weighting, and content-based reranking of the combined candidate set. Reserve projects excluded from tuning and a fresh set of questions.
2. Classify each conclusion as a direct fact, a specific method, or an abstract idea. Check how numerical results are defined, where sources conflict, and which items are missing. Measure calibration and false acceptance rates for the Chinese-language model before considering it for assisted verification.
3. Hold quality constant when comparing model loading and reuse, incremental index updates, and end-to-end cost. Evaluate integration with real sessions and the switch to a new daily retrieval method separately.

## 2026-12-23. Probabilistic judgments and a trial with published papers

The [citation, decision, and review workflow for figures and text](decision-trial.md) passed acceptance checks in an isolated environment. The trial with published papers revealed two failure modes.

| Failure | Change |
| --- | --- |
| Rank fusion could drop candidates found by vector search. | When evidence is insufficient, a follow-up search can return one additional candidate. |
| The model could report the wrong statistic or read an adjacent column with high confidence. | The review now checks conditions and values against the original table. |

See [technical sources R22–R26](technical-sources.md).

The next phase starts with a blind cross-document evaluation on several papers held out of development. Evaluate how well models locate figures and tables, read numbers, extract conditions, assess conclusions, and adapt methods. Score each ability separately. Continue comparing stronger models. The primary metric is the share of questions that can be answered directly at a fixed false acceptance rate.

Optimize model residency, incremental computation, and inference cost only after meeting the quality targets. The daily build retains its existing entry point.
