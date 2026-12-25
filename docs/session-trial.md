# Phase one acceptance results for the session tree

2026-12-23 · Windows · Python 3.12 · [Design v0.2](session-memory.md) · [Simulated review](session-memory-review-2026-12-23.md) · [Retrieval and evidence assessment](retrieval-and-evidence.md)

**A fixed four-turn interval remained the baseline for the next round.** The tree recorded each critical change on the current branch immediately. Consolidation could follow later. Both the fixed and dynamic schedules recovered every condition needed for the calculation in all 100 synthetic cases. They also produced the same number of consolidations and the same total recovery package size. These results favored the simpler schedule.

## How a correction changed the active task

~~~text
Task 1   Two groups of 100 with 20 in both → Verified total of 180 → Formatting check pending
            ↓
         User corrects overlap to 25 → The old total and dependent tasks leave the active view
            ↓
         A new receipt verifies 175 → Recovery uses the corrected count
            ↓
         At completion, preview the lesson “Subtract the intersection once when counting a union.”
~~~

A second question in the same session used a separate task branch. With both branches present, “continue” prompted a request to identify the task. Reopening the original task required a fresh binding check. The trusted host supplied user restrictions. The program prohibited treating descriptions in source material as permission to act.

The [session tree](../src/agent_knowledge/tasks/session_tree.py) accepts only synthetic events with fixed fields, value types, and sources. Trusted host data includes the session, recipient, task, generation, input position, applied position, restrictions, pending operations, and verification receipts. Parent directories expose only the current category and leaf revisions. Reading a leaf requires fresh permission and version checks. Recovery packages are limited to 2 KiB. If the required information does not fit, check the control items first or use the directory to read details.

## 1 Experimental comparison

The [replay program](../scripts/session_trial.py) generated 100 cases with group sizes, overlaps, and correction events. In 50 cases, the overlap changed once. Questions followed the last statement of the overlap by 1, 4, 10, 24, or 48 turns, with 20 questions per interval. All strategies used the same inputs. The expected count came from the union of two integer sets. The replay computed each answer by adding and subtracting the recovered counts.

Group A used a deliberately limited compaction rule that retained only the two group sizes and changes from the last two turns. Groups B and C also retrieved a task-specific recovery package after the same compaction. The rule served only to produce repeatable omissions.

Each of four simulated capability levels covered 25 questions. These levels were no notification, post-compaction notification only, notifications before and after compaction, and explicit recovery acknowledgment. The first three could still read hints from the current process on demand. Without confirmation that recovery had taken effect, the operation check stopped at `not_applied`.

| Metric | A · Last two turns | B · Fixed at four turns | C · Dynamic at 2, 4, or 8 turns |
| --- | ---: | ---: | ---: |
| Correct answers without restating conditions | 20 | 100 | 100 |
| Calculations stopped for missing conditions | 80 | 0 | 0 |
| Incorrect calculations | 0 | 0 | 0 |
| Refreshes of changed directories | 0 | 80 | 80 |
| Total additional recovery package bytes | 0 | 52,855 | 52,855 |
| Mean time per replayed task in microseconds | 64.9 | 1,241.5 | 1,298.3 |
| P95 time per replayed task in microseconds | 159.2 | 2,448.1 | 3,177.6 |

Group A recovered all conditions only at the one-turn interval. Groups B and C each scored 20/20 at every interval and 25/25 at every notification capability level.

Timings cover individual tasks in one replay of 100 questions. They include host simulation, delta processing, checkpointing, and recovery calculations. P95 is the 95th value in ascending order. The replay used no model calls or real tools. It recorded serialized bytes and left tokens per completed task blank.

A [separate scheduling trace](../tests/test_session_window.py) simulated a different input. Context pressure reached 70% on turn 8 of 12. The fixed schedule consolidated on turns 4, 8, and 12. The dynamic schedule consolidated on turns 4, 6, 8, and 10. Dynamic scheduling can therefore increase the number of consolidations. The proposed next step was to measure actual model usage on identical tasks at equal quality. A change to the default would require the savings specified in the design.

## 2 When the system continued or stopped

| Check | Observed behavior |
| --- | --- |
| [Execution controls](../scripts/session_trial.py) | Groups B and C each ran 100 checks. With input 12 acknowledged, all 100 passed in each group. When the host received input 13 but the tree did not, every check stopped. After the offline-only restriction was delivered and acknowledged, all 100 simulated network checks blocked access. Pending operations allowed reconciliation only. |
| [Task recovery](../tests/test_session_tree.py) | Identical IDs and content were idempotent. Out-of-order events never advanced past a gap. Conflicting content under one ID, missing verification receipts, and quota overruns stopped processing. After a change in the parent authorization generation, branch, or recipient, stale calls could neither read directories or text nor generate candidates. |
| [Checkpoint failures](../tests/test_session_checkpoint.py) | For each new isolated sample, the test appended deltas and commit markers in sequence and checked the preceding checksum. The checks detected torn records, injected disk-full failures, uncommitted deltas, stale copies, and divergent histories. They preserved the verifiable contiguous prefix. |
| [Archive review](../tests/test_session_preview.py) | The review retained one of 100 equivalent claims backed by the same evidence. Concurrent submissions of opposing conclusions excluded both from the usable set. Committed but unindexed records still participated in review. The checks rejected plans from stale generations and those that arrived after revocation. |
| [Relevance](../tests/test_fusion_trial.py) and [evidence](../tests/test_support.py) | The comparison tracked gains and losses from tie ordering. High scores aided ranking only. When the count was verified but publication evidence was absent, only the count was supported. The missing publication evidence appeared separately. |
| [Content formats](../tests/records/test_structured_leaves.py) | The synthetic store preserved four text formats. CSV quotes, commas, and multiline fields survived a round trip. The text entry point rejected a binary image sample. |

## 3 Historical reproduction and recovery procedure

The original trial ran in isolated mode from the source root. The first command printed JSON only. The second ran the full offline regression suite and created and retained separate samples under `.local`. All 357 checks passed in that run, including 64 new checks. Neither command called an online model. The commands below document the historical synthetic trial.

~~~console
python -I -X utf8 -B scripts/session_trial.py
python -I -X utf8 -B scripts/check.py
~~~

The in-memory tree serves only the synthetic host. After process exit, the synthetic trace must be reconstructed. The separate [persistent checkpoint fixture](../src/agent_knowledge/tasks/session_checkpoint.py) accepts only four predefined delta types. It checks progress against the highest externally confirmed position and the host's latest position. After a failure, retain the original sample and inspect `issue` and the contiguous prefix first. Never treat an old prefix as current progress.

The [archive simulator](../src/agent_knowledge/tasks/session_preview.py) processes structured candidates in memory only. The example lesson comes from a fixed mapping. Routine clients retained their original configurations. The next phase called for separate checks of live input and compaction events, permission changes, recovery of the entire tree across processes, distillation quality, and actual task cost. Live integration, automatic persistence, and long-term writes each require separate authorization.
