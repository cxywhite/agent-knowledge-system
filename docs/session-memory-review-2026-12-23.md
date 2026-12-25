# Simulated review of the runtime session knowledge tree

2026-12-23 · Four independent subagents · Independent review in round one and cross-examination in round two · [Revised design v0.2](session-memory.md)

**The reviewers approved only isolated validation with synthetic data.** All four gave conditional approval in round two. They reviewed the v0.1 draft and targeted revisions proposed in the second round. The chair compiled v0.2 from that discussion. There was no third round of line-by-line approval. These minutes summarize the discussion. The review grants no permission to collect real data, deploy software, write to a knowledge base, or share material.

## Round one concerns

| Reviewer and focus | Initial recommendation | Failure scenario for the original design |
| --- | --- | --- |
| Socrates · Integration and recovery | Simulate first and defer automatic resumption. | The last checkpoint covers input 12. Compaction and a crash occur before input 13, “Validate offline only,” reaches the adapter. A gap-free sequence can still miss a restriction. |
| Tesla · Privacy and isolation | Defer activation. | A user opens two windows or delegates work to a subagent with fewer privileges. A reused cache could expose information about another session through titles, counts, or even rankings. |
| Euclid · Storage and archiving | Support simulation with conditions and block long-term writes. | Two sessions pass preflight checks concurrently and submit conflicting conclusions under the same conditions. Title deduplication and subsequent indexing cannot resolve this conflict. |
| Popper · User experience and cost | Define measurable thresholds first. | The agent filters out an earlier condition about 20 overlapping participants during a formatting task. When the user later asks for the total, the agent may report 200 instead of 180. |

## Round two decisions

### 1. Why vary x if every turn is recorded?

The cost reviewer asked how shorter intervals would benefit users. The storage reviewer explained that each turn records only a cursor and permitted changes. Merging, directory summaries, and index refreshes can run less often. The chair adopted this separation. Critical corrections become visible promptly. The fixed and dynamic schedules differ only in when they consolidate changes. Keep the simpler fixed schedule if the dynamic schedule yields no measurable savings.

### 2. How can turn-end and compaction notifications avoid duplicate records?

The storage reviewer required stable identities across restarts. The integration reviewer proposed that the host supply the original event ID and the adapter add the task binding and delta sequence number. Hooks only request a save up to the same point. Without stable identity, the system may provide hints only. The chair also separated the source cursor from the sequence of changes retained in the tree and distinguished skipped invalid events from missing deliveries.

### 3. Who prevents incorrect actions after recovery?

The integration reviewer required recovery before the first tool call. The security reviewer called for permission checks on every subsequent read, execution, return of results, and write because permissions can change between operations. The chair adopted both requirements. On the first turn, the host registers the input and the execution layer checks whether it has taken effect. The memory module cannot grant tool access. Disable automatic resumption when the client cannot control tool execution.

### 4. What happens when access is revoked after a subagent receives data?

The security reviewer included caches and results in transit. The integration reviewer explained that data already in a context cannot be recalled remotely. The group decided to isolate the old context, reject results and writes from earlier authorization generations, and rebuild the input from material still permitted. Withhold restricted content from the outset if onward transmission cannot be controlled.

### 5. Should sessions automatically write to the local store when they end?

The storage reviewer required checks at commit time for current permissions, revocation order, conflicts within the batch, and unindexed records. The chair prioritized automatic candidate generation. Inactivity only pauses a task. Sealing a batch requires explicit completion. Automatic writes require a durable plan and idempotent receipts. Future automation may handle new entries once deduplication and authorization are clear. Disputes and proposals to broaden a preference's scope require independent review.

## Disposition of proposals

| Proposal | Decision | Design sections |
| --- | --- | --- |
| Match the structure of the node knowledge tree | Accepted. Store runtime control fields separately and keep them out of the long-term store. | 2 and 6 |
| Generate a full summary at fixed intervals | Register critical changes immediately and routine changes at turn end. Consolidate periodically. | 3 and 4 |
| Save before compaction when possible | Use this as an additional trigger. Check event coverage and recovery acknowledgment independently. | 5 |
| Restore the last checkpoint automatically after restart | Allow recovery only after verification in persistent mode. An old summary cannot grant fresh authorization. | 5 and 6 |
| Prefer a dynamic threshold | First compare it fairly with a fixed four-turn interval. Measure cost with safety and success rates held steady. | 8 |
| Run a trial on real sessions | Require separate authorization. Use only synthetic events and isolated storage in the first round. | 8 |

**Evidence for the next review** includes event timing before and after compaction, fallback behavior without notifications, and simulation results for a missing final user restriction. Reviewers also need cross-session and revocation tests, recovery of the original batch, correct progress and false blocks, task costs, and examples of missed information. Users need to resolve only changes in authorization scope and high-impact conflicts that the system cannot settle.
