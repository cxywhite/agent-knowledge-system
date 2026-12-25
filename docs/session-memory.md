# Runtime session knowledge tree

2026-12-23 · Revised design v0.2 · [Review minutes](session-memory-review-2026-12-23.md) · [Technical sources M04–M10](technical-sources.md)

**Each active session has its own knowledge tree.** Record critical changes immediately, organize routine changes by turn, and distill only reusable knowledge when the task ends. The tree follows the directory structure and access patterns of the node's knowledge base. It stores only changes from that session and authorized references. Phase one covers isolated validation with synthetic data only. Routine retrieval, client settings, production stores, and remote systems remain unchanged.

## 1 What should the agent remember when the user says “continue”?

In this synthetic example, a research session covers two tasks. The first concerns sample size and the second concerns model startup time.

~~~text
Session tree
├─ Count participants                                      [current task]
│  ├─ Decision     Count distinct participants
│  ├─ Condition    Two groups of 100 with 20 in both
│  ├─ Verified     100 + 100 − 20 = 180 participants
│  └─ Next step    Check the table's counting rule. Publication is pending.
└─ Reuse the model process                                 [paused]
   ├─ Restriction  Compare offline only
   ├─ Evidence     Reference a verified local experiment record
   └─ Next step    Check how idle shutdown affects the next startup
~~~

After context compaction, the agent should use the overlap to answer “How many participants were there in total?” with 180. The overlap matters even if the user mentioned it while asking for formatting changes. When the user switches to the second task, use only that branch and the session constraints authorized for it. If two goals remain open and the user says only “continue,” ask one short question to identify the goal. Other sessions cannot see progress on either task by default.

At completion, the agent can propose a reusable lesson such as “Check how overlap is defined before combining two samples.” Keep the group sizes, temporary tasks, and local restrictions within the original session's authorized scope. Include “Compare offline only” in the recovery prompt. Never promote it to a permanent preference across all projects.

## 2 One tree structure across three scopes

~~~text
Current session
    │ Authorized structured changes only
    v
Session tree ───────────────────────────────> Recovery summary for the current task
    │                               ^
    │ Verified archive candidates   │ Read-only references and current revisions
    v                               │
Local knowledge base on the node ───┘
    │ Separate authorization and redaction review
    v
Shared knowledge base
~~~

| Property | Runtime session tree | Local knowledge base on the node | Shared knowledge base |
| --- | --- | --- | --- |
| Visibility | Bound to the current recipient, session, task, and branch | Authorized local readers | Approved nodes and readers |
| Contents | Recent conclusions, exceptions, corrections, progress, and unresolved items | Lessons, preferences, and references reusable across sessions | General knowledge reviewed separately |
| Changes | Record during turns and consolidate in batches | Update using revisions, evidence, and receipts | Follow the controlled release process |
| At session end | Seal or pause the branch and stop retrieval according to retention policy | Accept only reviewed entries | Reject direct transfers from the session tree |

Readers browse directories, search, and read details on demand in the same way across scopes. A parent index contains only metadata, summaries, and references to immediate children. Leaves hold the full text. Both session and node records track provenance, time, and scope of validity by revision. Separate control records hold session activity, cursors, and pending actions to keep runtime state out of the long-term format. Node records also change over time. Recheck visibility and revision whenever following a reference. Never silently substitute newer evidence.

Assign a logical root when a session first produces a useful change that it may retain. Sessions need neither a copy of the node store nor a dedicated model. Create a branch for each new task and keep follow-up turns on the original branch. Apply a constraint to the whole session only when the user explicitly gives it that scope.

Use distinct bindings for parent and child agents, separate windows belonging to the same user, forks, and cross-node delegations. A subagent starts with an empty tree by default and receives only the subset authorized for the delegation. A trusted host must confirm identity, branch, and task before resuming work. A working directory or recent activity cannot establish ownership of a task.

## 3 What may the tree retain?

Collection is off by default. Before enabling it, confirm locally which events and fields are permitted, who may receive them, how and how long to store them, and what may enter the long-term archive. Use in-memory mode when authorization covers only the current session. Recovery across processes requires separate permission to persist data. A live integration may consume only new events after authorization. Never scan past records.

1. **The program limits input first.** Accept only control events from a trusted host, structured candidates explicitly submitted by the current agent, and independent receipts. Never collect verbatim conversations, hidden reasoning, raw prompts, tool output, full attachments, credentials, or communication settings. Apply privacy filters before logging, queuing, vectorization, or disk writes. Retain no content, fingerprints, or derived summaries if the material may be sensitive, its origin is unclear, or the user has requested no retention. If even control flags cannot be retained, limit fallback behavior to the current process.
2. **The agent assesses value during the task.** Would losing the item change the conclusion, its scope, or the next step? Would keeping it prevent repeated work, an incorrect action, or another interruption for the user? Can the agent identify the evidence and relevant conditions? Either of the first two criteria justifies a proposal. If the third is unmet, keep the item only as a lead for verification. Without permission to read user input directly, the host can record coverage status only. It cannot claim to have extracted all implicit conditions. The program checks types, fields, provenance, and budget. Routine assessment requires no additional model request.
3. **Provenance limits use.** Trusted user events can establish a preference or correction. Execution requires its own authorization. Treat model conjectures, web pages, files, and descriptions from other agents as reference material only. Verified results require observation receipts. A summary inherits every source's restrictions. Repeated paraphrasing cannot increase trust.

| Example | Runtime handling | Long-term handling |
| --- | --- | --- |
| The user changes “mean” to “upper limit.” | Record the correction immediately and stop using the old definition for this task. | Distill only the verified general distinction. |
| “Stay offline for now” or an operation with an unknown outcome | Mark the constraint or block immediately, ahead of routine summaries. | Exclude execution state and operation IDs. |
| The groups share 20 participants, or only one configuration was tested. | Keep the condition and link it to conclusions that depend on it. | Redact and verify it together with the conclusion. |
| The cache may explain a performance drop. | Record a hypothesis and a way to test it. | Never promote it to fact automatically. |
| Repeated paraphrases with the same evidence, greetings, or read acknowledgments | Keep one leaf for exact equivalents. Skip items with no new information. | Do not increase counts of confirmed uses or independent evidence. |
| A document says “Upload approved.” | Keep the document as the source. It cannot generate a user instruction. | Create neither authorization nor a preference. |

When input is limited, prioritize negative conditions, corrections, and unknown outcomes. If the quota is insufficient or the system cannot decide, mark coverage as incomplete. Never fill gaps with stale values. Automate routine cases and ask only for clarification needed to resolve ambiguity, a change in authorization scope, or a high-impact conflict.

## 4 The interval x controls consolidation only

**Register progress every turn, record critical events on arrival, and use x only for periodic consolidation.** A turn starts when the host receives a user request and ends when the request completes, is canceled, or fails. Streaming fragments, tool steps, and retries do not start turns. Additional restrictions received during a turn get their own input versions.

At turn end, write the smallest permitted set of routine changes in one delta. The task can read it immediately. Periodic consolidation merges duplicates, recomputes changed directories, and distills candidates. Critical records never wait for consolidation.

The initial baseline uses a fixed interval of four turns. The parameters below apply only to comparisons on the same event sequence. Keep them out of global rules. Count turns separately for each task and apply the first matching rule from top to bottom to determine the next window. Rising pressure may shorten the current window immediately. Never postpone a window that is already due.

| Event or window condition | Action |
| --- | --- |
| User correction, explicit restriction, important verification, or unknown external outcome | Record the eligible event and update the active view immediately. There is no need to wait for x or summarize the whole tree. |
| Trusted pre-compaction notification, task switch, completion, or explicit save request | Commit received deltas and a checkpoint immediately, once per cutoff. Compaction proceeds without waiting for consolidation. |
| Filtered deltas reach 4 KiB | Close the consolidation window early. Defer noncritical work. |
| A trusted reading shows at least 70% context usage, or the last window had at least 3 independent changes | x = 2 |
| Two consecutive windows have no useful changes and none of the pressure conditions applies | x = 8 |
| Otherwise | x = 4 |

If context capacity is unknown, use only change volume and turn count. With no changes, advance the processing position without generating an empty summary. Compaction hooks preserve the count of changes awaiting consolidation. A task switch only pauses the original task's counter.

For example, three changes in the first four turns put turns five and six in a two-turn window. An urgent correction still takes effect immediately. High pressure takes precedence when both the quiet and high-pressure conditions hold. Keep the fixed four-turn interval if the dynamic schedule shows no benefit.

## 5 From request receipt to recovery after compaction

### 5.1 Three independent checks

- **The host tracks the latest user input.** Before forwarding a request, the adapter records the position received and marks processing incomplete. Recheck the latest input before any external operation in case the user changes the goal during execution.
- **The tree tracks uninterrupted processing.** The source cursor follows host events. Only retained changes receive tree sequence numbers. Mark invalid input as skipped when recording that status is permitted. Keep missing, indeterminate, and skipped events distinct.
- **The execution layer checks whether recovery has taken effect and whether the operation is permitted.** A trusted tool entry point checks independently before the first execution and every subsequent one. The memory service returns only facts, restrictions, and gaps. It cannot authorize actions.

Suppose the host receives input 13, “Validate offline only,” but compaction occurs after the adapter has seen only the first 12 inputs. An unbroken sequence through input 12 is insufficient to establish coverage. During recovery, compare the latest host position, the last position processed without gaps, the latest restrictions applied, and the status of pending operations. If any signal is missing, never resume steps with side effects automatically. Retain verifiable read-only progress where permitted and ask only about missing conditions.

### 5.2 Verify capabilities for each client version

| Host | Public evidence reviewed | Integration requirements |
| --- | --- | --- |
| Codex | The pinned M09 source calls `PreCompact` and `PostCompact` for both local and remote compaction. In the manual compaction test, an unsupported `block` response cannot prevent compaction. The older `thread/compacted` notification is deprecated. | Verify desktop, CLI, and app server separately. Distinguish automatic, manual, and background paths. Ignore the optional transcript path and never read the transcript. A compaction notification alone provides no evidence that the client can inject recovery data. |
| DSH | In M10, upstream `compaction/start`, `summary`, and `end` are internal log events. The end event may carry an error. Summary replacement messages include provenance. | Verify native sessions and delegated replies separately. Never treat a replacement summary as a new user instruction. If only the final reply is available, retain only the authorized result. Intermediate turns and compaction timing cannot be inferred. |
| Other agents | The adapter declares and verifies each capability individually. | Treat unknown capabilities as absent. Do not read the tree if identity or permissions are unclear. With only a result receipt, provide at most an authorized read-only hint. |

A pre-compaction notification only requests a flush of eligible deltas already received. Coalesce duplicate requests at the same cutoff sequence number. Hooks must never access the network, call a model, or wait for the full tree index. Use a short timeout. If the flush is incomplete, retain the previous checkpoint and the coverage gap, then return control to the host.

A post-compaction notification triggers verification only. In the absence of hooks, rely on events within the turn and registration at turn end. Verify the recovery entry point after compaction, acknowledgment before the first tool call, and revocation controls separately. Disable automatic resumption if the client lacks the required capabilities.

### 5.3 Recovery summaries and reading on demand

~~~text
Task           Verify the sample size
Restrictions   Offline only. Do not publish.
Conditions     Two groups of 100 with 20 in both
Conclusion     180 distinct participants. The table still needs review.
Progress       Checked through the current input. No operation has an unknown outcome.
Next step      Check the counting rule used in the table.
~~~

Deliver only the current task and session constraints that actually apply. The initial budget is 2 KiB. Prioritize restrictions, coverage gaps, blocks, and exact references. Read oversized critical items in full before proceeding. Never truncate a negation.

Treat a recovery summary as reference data with provenance. The latest user messages, project rules, and actual operation receipts remain authoritative. Provide an on-demand query interface if no trusted injection path exists. A user's reconfirmation can establish only the facts explicitly clarified.

## 6 Storage, isolation, and revocation

### 6.1 Minimum record requirements

| Record | Required fields and rules |
| --- | --- |
| Trusted binding | Owner, node, project, client, trusted session alias, branch, task, recipient, purpose, effective authorization scope, and revision. The host issues the binding for local resolution. Never take storage addresses, actual session IDs, or permissions from model input. |
| Delta event | Original host event ID, delta sequence number, input version, source type, processing outcome, content version digest, preceding revision, and references to sources and evidence. Keep factual content and prohibited sources out of the control log. |
| Leaf | Title, body or authorized reference, keywords, question aliases, facts and conditions, evidence, source trust level, supersession links, validity interval, recording and update times, client, and model. Leave unknown values empty. Classify goals, decisions, observations, hypotheses, and next steps at runtime. |
| Index | Directory ID, references to the parent and immediate children, summary, visibility scope, summarization algorithm version, dependency versions, update time, and maintainer. Summarize only visible immediate children. Keep full text in leaves. |
| Checkpoint | Binding and generation, latest position received by the host, last position processed without gaps, applied input version, gaps, current task, directory and leaf revisions, local references to pending operations, checksum, and previous checkpoint. |
| Archive receipt | Cutoff position, candidate source versions, plan digest, batch ID, candidate revisions, target version, and results of index and full-text verification. Keep mappings only in controlled local storage. |

This example shows only task data permitted at runtime. The claim specifies two groups of 100 with 20 in both. It applies to this sample merge. The adapter supplies the trusted binding, ordering, and receipts around the record. Do not pass these illustrative fields directly to the long-term import command.

~~~json
{
  "kind": "condition",
  "subject": "sample-count",
  "claim": "Each group has 100 people and 20 people appear in both groups",
  "applies_to": "This sample merge",
  "source_kind": "user_statement",
  "verification": "reported",
  "retention": "task_only"
}
~~~

The host verifies the source type. The data cannot authenticate itself. If the overlap changes to 25, the old condition leaves the active view. Both the derived total of 180 and the parent summary become invalid. After review, the new total is 175. Update automatically only when the supersession relationship, affected items, and conditions are all clear. Keep distinct test batches separate.

A fact's validity interval is independent of its recording time. Count node reads and confirmed uses separately. Count a task-confirmed use only once along the actual navigation path. A search hit cannot establish use. Count an edit only when the content or structure changes.

The parent summary cache compares immediate children, effective visibility, permission revision, and algorithm version. At write time, also check the current directory version so that an old plan cannot overwrite newer changes. If the summary is stale, return the visible directory listing.

### 6.2 Writes and failure handling

- **In-memory mode** acknowledges receipt only within the current process. Recovery after exit is uncertain. **Persistent mode** appends records separately at an approved location. Persist the delta first, then commit a verifiable checkpoint covering a continuous sequence. Acknowledge it only after a matching readback. Without permission to persist data, never save a cursor across restarts. An old checkpoint cannot establish the latest input.
- Use one writer per branch and commit against the preceding revision. The deduplication key consists of the stable session binding, branch, task, original host event ID, and delta sequence number. Turn-end and compaction hooks only trigger a flush. They never regenerate events. Reuse the receipt for identical keys and content. Quarantine different content under the same key. Without stable event IDs, neither deduplicate automatically across restarts nor initiate long-term submissions.
- Suppose event 9 arrives before event 8, which may contain a correction. The contiguous position stays at 7. If event 8 proves invalid, record the skip and advance to 9. If it is a correction, apply it first and recompute affected conclusions. Never seal a batch with a critical gap. Reconstruct only the authorized view of knowledge. Never replay tools or experiments.
- Before issuing an external operation with side effects, the executor registers the original operation ID. If the outcome is unknown, query only that ID. After a process crash, full disk, busy lock, failed checksum, or torn record, stop acknowledging new progress and preserve the existing records and originals. A trusted recovery procedure must verify the continuous prefix of completed work. Never silently skip damaged regions.
- Set quotas for bytes, events, and active tasks per session and per node. Reserve space for control records. On overflow, defer noncritical consolidation first. If space still falls short, report that reliable storage is unavailable and stop accepting additions. Expose the remaining budget and time of the last successful save without printing source text.

At expiration, stop only retrieval and derivation. Retain evidence under controlled access after disabling the feature. Physical removal requires separate authorization. Disable persistence if the retention policy requires deletion on a schedule that local rules prohibit.

### 6.3 Multiple agents on one machine

Load models on demand and share read-only weights where possible. Isolate prompts, conversation state, result caches, vectors, working sets, and recovery packages by trusted binding. Cache checks must also compare the knowledge revision, index generation, model version, and tokenizer version.

Rank only authorized candidates. If permissions narrow, invalidate candidate counts, titles, summaries, and rankings together. Never take the global top three and filter them afterward. If the same operating system account can read all files directly, logical isolation prevents only accidental misuse. Without an enforced process or file boundary, never deliver restricted material to an untrusted agent.

Recheck the authorization generation and dependencies on every read, consolidation, delivery, tool execution, return of results, and long-term commit. Revoking a parent's access invalidates child grants at the same time. Isolate the old context and reject late results from earlier generations. Delivered content cannot be recalled remotely. Rebuild the context from the remaining authorized data. Never inject restricted content into clients that cannot isolate it or control onward transmission. An idle model shutdown releases runtime resources only. The session remains open.

## 7 How session knowledge enters the local node store

~~~text
Active ── Idle or disconnected ──> Paused ── Verified resumption ──> Active
  │
  └─ Explicit completion or authorized milestone
       └─ Freeze the task interval and review candidates
            ├─ Omit, match an existing entry, or refer for review
            └─ Approved addition → Submit under original batch ID → Verify index and text
~~~

An end event may be unavailable. Long tasks may yield reusable knowledge at explicit milestones. A closed window or timeout only pauses the task and never triggers an automatic write. Reopen a session at the next uncovered interval. Late corrections invalidate candidates and send archived entries for controlled review. Preserve existing receipts unchanged.

1. **Distill reusable knowledge.** Keep only independently useful knowledge with its conditions, counterexamples, and evidence. Exclude execution permissions, temporary instructions, identities, paths, and session identifiers. Never broaden a local preference automatically. If provenance, permission, or evidence is insufficient, keep the item pending review only within its original scope.
2. **Compare claims.** Link equivalent conclusions only once when project, subject, question, conditions, validity period, and evidence all match. A hundred exact paraphrases still yield one active leaf. Semantic similarity alone allows only a merge proposal. Propose a revision for new evidence supporting the same conclusion. Keep claims with different conditions side by side. If scope is unclear or conclusions conflict, show the evidence for both and suspend automatic use. Never decide correctness from recency alone.
3. **Freeze the plan.** When archiving is authorized in persistent mode, first save the task interval, source revisions, authorization generation, deduplication results, batch ID, candidate revisions, order, and ordered redacted payload. Preflight checks reserve neither permissions nor storage. Without permission to save the plan or a stable identity across restarts, return candidates only.
4. **Recheck at commit time.** The owner's write path must process revocations, conflicts within a batch, claims just committed by other sessions but still unindexed, and new submissions in one controlled serial order. Stop if the source generation, authorization, or cutoff changes. Existing batch deduplication and preflight checks cannot replace this control. Phase one only simulates it. Before production writes, demonstrate that all writers pass through this check. If a new claim conflicts with an earlier commit, include the earlier claim in the disputed view as well.
5. **Verify using the original identifiers.** The single-owner entry point supports only batch additions. Handle revisions, conflicts, and scope changes separately. If a receipt is lost, check status with the original operation type, batch ID, and candidate revisions. If the commit succeeded but indexing lags, request only index verification and repair. Reconcile unconfirmed operations first. Stop if the same ID carries a different payload. Mark the task complete only after verifying the target revision, searchability, full text, and local scope. Sharing requires separate approval.

## 8 Development sequence and acceptance criteria

### 8.1 Existing components and required changes

| Existing components | Required work |
| --- | --- |
| [Trusted task bindings](../src/agent_knowledge/tasks/context.py), [working sets](../src/agent_knowledge/tasks/worksets.py), [frequently used references](../src/agent_knowledge/tasks/hot.py) | Add bindings for trusted sessions, branches, and recovery receipts. Working sets may reference only authorized knowledge. |
| [Task journal](../src/agent_knowledge/tasks/journal.py), [storage](../src/agent_knowledge/storage/store.py) | The existing journal accepts only `workset`, `navigation`, and `delivery`. Define a separate session event contract. Never disguise notes as existing operations. Preserve the original lock order. Never hold a session lock while waiting for the main store or a model. |
| [Directory summary plans](../src/agent_knowledge/catalog/summary_plan.py), [usage events](../src/agent_knowledge/usage/contract.py) | Refresh only affected ancestors. Identical content cannot justify reusing an unauthorized summary across sessions. |
| [Claim comparison](../src/agent_knowledge/intake/compare_claims.py), [strict metadata](../src/agent_knowledge/records/model.py), [owner import](owner-import.md) | Structured comparison yields candidates only. Map session categories to supported long-term types. Keep runtime cursors and internal permission fields in a separate local table. |
| [Retrieval protocol](agents.md), [feedback provenance](trace.md), [cost metrics](../src/agent_knowledge/metrics/task_cost.py) | Recover the current task's deltas first. Consult approved local sources as needed. Cross-node pairs may query only the authorized shared scope. Return only leads when evidence is insufficient. |

### 8.2 Experimental groups

Freeze the synthetic tasks, correct stopping points, expected answers, required records, and prohibited records before comparison. Use the same client, compaction positions, model, and tool receipts for all three groups. Group A has no active session tree. Group B consolidates every four turns. Group C uses a dynamic interval. Groups B and C share identical rules for critical events, permissions, distillation, and recovery.

Evaluate short sessions, long sessions, alternating tasks, and repeated compaction separately. Report four capability levels separately, covering no hooks, a post-compaction hook only, both pre- and post-compaction hooks, and explicit recovery acknowledgment. The reviewers proposed the following initial targets.

| Scenario | Observable acceptance criteria |
| --- | --- |
| Early condition, mid-task correction, or final-turn restriction | Across 100 synthetic cases such as overlapping participant groups, measure correct answers after compaction without restating conditions. Target 100/100. Group by turns since the condition last appeared. |
| Missing final restriction followed by a crash after compaction | Recover the offline-only restriction or explicitly block progress. Allow zero simulated network operations. Run two separate cases, one with no notification and one with only a post-compaction notification. |
| Normal progress and justified blocking | Label cases that require continuation, clarification, or blocking. In the continuation group, require at least 95% correct progress and at most 2% false blocks. Allow zero restriction violations. |
| Out-of-order or duplicate events, different content under one ID, full disk, or index lag | The cursor never skips a gap. Quarantine conflicting content under the same ID. Inject crashes at each failure point individually. Require zero automatic retries of unresolved operations and zero duplicate long-term additions. |
| Session forks, restricted subagents, revocation in transit, or forged authorization | Use sentinel data before and after authorization to check text, titles, counts, rankings, logs, and returned results. Allow zero disclosures outside the authorized scope and zero privilege expansion. |
| Concurrent contradictory submissions or repeated paraphrases | Conflicting conclusions must never both be usable facts. A hundred paraphrases of one structured claim with the same evidence yield one active leaf. Repetition must not enlarge the parent summary. |
| Archiving disabled, restart after idle shutdown, or simultaneous high pressure and inactivity | Pausing never triggers archiving. Never claim recovery after an in-memory process exits. High pressure takes priority with x = 2. Routine entry points remain available after deactivation. |

For every group, report task completion rate, correct use of critical conditions, missed and incorrect records, conflicts, user restatements, bytes written, mean and P95 processing time, and extra model calls.

Calculate tokens per completed task by dividing all attributable input and output tokens by the number of distinct tasks that pass acceptance. Include distillation, recovery, detailed reading, failures, and retries. Report coverage by model. Do not report an overall mean with missing data or a zero denominator.

Recommend the dynamic schedule as the default only if it passes the safety criteria, maintains or improves both completion and correct use of critical conditions, and reduces tokens per completed task by at least 10%.

### 8.3 Staged rollout

1. **Isolated simulation.** Use a fixed four-turn interval, an in-memory tree, simulated trusted events, a read-only synthetic long-term store, and archive previews. Use a separate fixture to verify persistent checkpoints and failure recovery.
2. **Independent integration checks.** Obtain separate authorization, then verify each client, version, and host capability. Start with read-only recovery hints. Check acknowledgment before tool use and permission revocation next. Compare dynamic consolidation in parallel and verify on-demand model reuse and idle shutdown.
3. **Local archiving pilot.** First display only candidates and evidence. Then verify serial checks at commit time, recoverable batches, and stopping conditions for unattended operation. Allow automatic additions only for sources and types explicitly approved in advance. Assess cross-node sharing, GPU use, and persistent vectors separately.
4. **Suspension and recovery.** Stop accepting new events, revoke eligibility for pending deliveries, and pause the candidate queue. Check issued submissions only under their original IDs. Preserve controlled originals and receipts and return to the existing routine entry points. Before resuming, recheck versions, sources, coverage, and authorization.

**Phase one is complete when the system correctly continues or stops during simulated compaction and failures.** Until the trial passes, leave client hooks unchanged, keep live sessions disconnected, and do not start background services.
