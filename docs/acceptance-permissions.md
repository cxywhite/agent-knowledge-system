# Permissions for independent acceptance

Use this contract with [independent Codex acceptance](independent-codex-acceptance.md).
Assign permissions before issuing a task. The effective scope is the intersection
of **user authorization, environment policy and actual tool capabilities**. A role
name, task message, successful login or knowledge record grants no additional rights.
Existing task authorization remains valid within its scope; a role change does not
require asking again for the same action or authorize a new action.

This document defines the acceptance requirements. It does not install a sandbox,
change permissions or establish that a particular Codex client enforces them.
Record the actual enforcement and its limits for each run.

## Role permissions

| Role | Allowed reads | Allowed writes and actions | Boundary |
| --- | --- | --- | --- |
| Developer | Relevant source, ordinary guides, approved development inputs and returned acceptance feedback | Edit relevant source and guides; run isolated regression; build a new candidate | Do not change a frozen candidate, the issued criteria or another session's original evidence. Diagnose after the initial result is retained. |
| Acceptance maintainer | Candidate manifest, authorized inputs, task plan and relevant client configuration | Prepare fresh isolated stores and task directories; fix the version, bindings, tool scope and budget; record readiness and assistance | Use only existing maintenance authority. Do not import personal settings or credentials, weaken protection, supply an answer or claim usage success for the tester. |
| Independent reader | Normal user documentation, approved task materials and records exposed by the installed reader | Invoke the normal reader; write a task report and, when in scope, feedback to a separate test ledger | No owner entry, direct store edits, developer notes, answer keys, other test sessions, source inspection or control configuration. |
| Independent owner | Normal owner documentation, approved task materials and that task's isolated store through the owner entry | Perform only the native owner operations required by the task, including its normal preview, review and reconciliation | Owner capability applies only to the assigned test store. It grants no production access, direct storage edits, arbitrary filesystem writes or publication rights. |
| Evidence reviewer / release maintainer | Frozen criteria, returned report, authorized outputs, receipts and candidate manifest | Append a verification decision; activate, push or close an Issue only within explicit task authority | Verify user-visible results independently of the tester's self-report. Activation and remote readback remain separate evidence. |

These are responsibilities, not a requirement for five people or five model calls.
Development and maintenance can share an authorized operator. Independent use must
still occur in a fresh ordinary session with no development history. A reviewer who
helped solve the task must record that involvement. Do not call role separation
operating-system isolation when the same account can access every directory.

## Separate the materials and tools

Keep the following areas distinct, with exact resolved paths in the private run
record. Do not grant access to an entire home, workspace or drive for convenience.

| Area | Tester access |
| --- | --- |
| Frozen candidate and ordinary documentation | Read/use only; the maintainer records the source revision and exact package manifest. |
| Authorized real input copies | Read only; record provenance, selection and digests. Preserve the originals. |
| Fresh task store | Reader queries, or the specific native owner operations under test. Never bind to the personal production store. |
| Task output and feedback | Write only in the assigned locations. Preserve earlier reports, attempts and receipts. |
| Control plan, expected results, source tree and other participants' evidence | Unavailable to the independent usage session. Keep acceptance criteria visible, but withhold answers and developer diagnosis. |
| Credentials, private histories, production stores and unrelated user files | Outside the test scope. |

Account for native runtime writes such as locks and task-local ledgers. The product
may need these inside its isolated store even for a reader operation. Record them
separately from permission to alter knowledge records; never grant direct store
editing merely to make a read work. User output, control records and application
receipts have distinct writers. Preserve each original and add later corrections
as new records rather than replacing a failed attempt.

The maintainer checks every available access channel: file tools, search, shell,
MCP, plugins, network and delegation. All must honor the same object and action
scope. An unrestricted shell or alternate client defeats a restricted file tool.
Do not replace a protected entry with another executable after a refusal. Network
and remote operations require their own task scope; a local reader test needs
neither production credentials nor access to a shared node.

Use the normal installed product interface and discovery path. If the client can
only expose an existing fixed tool interface, verify its effective arguments and
bindings; the tester cannot edit the control configuration. Do not add a special
backend, arbitrary command proxy or substitute implementation to make a test pass.
If the constrained interface omits part of normal use, state the omitted coverage.
Unavailable safe client configuration leaves the corresponding acceptance pending.

## Readiness record

The acceptance maintainer records these facts before issuing the task. Preparation
alone is not a started user run.

| Field | Required check |
| --- | --- |
| Task and authority | Frozen goal and observable criteria, user role, precise read/write scope and the authorization already covering each action. |
| Version and data | Source commit, candidate and guide digests, runtime/dependencies, authorized real inputs and their provenance/digests. Keep a native baseline separate from an improved candidate. |
| Session | New context, client version and actual model if available, first or repeat exposure, and a local participant label. A new chat does not erase prior exposure to the task. |
| Environment | Exact private input, store, output and control paths; actual tools, effective sandbox, network scope and any unverified enforcement. Do not copy authentication from another session. |
| Budget | Start/expiry condition, time, tool/model and storage limits appropriate to the task; record unavailable usage measurements explicitly. |
| Evidence and recovery | Who records each output, native receipts and original operation IDs, assistance reporting and the authorized stop/reconciliation procedure. |

Verify effective capabilities rather than only reading proposed configuration.
Inspect the actual client/tool inventory and use authorized, non-destructive
boundary checks on dedicated isolated fixtures. A denial check must never target
a real private file, account or service. Permission checks are environment evidence;
they do not replace real-data product acceptance. Do not invent business data or
claim a sandbox has passed from configuration syntax alone.

Record context independence and technical enforcement separately. Prompt-only
limits, a new working directory or a same-account view do not establish filesystem
isolation. When the required boundary cannot be verified, keep the configuration
as a proposal and the affected usage run pending. Preserve developer regression
results with their own scope.

## Blocked runs, assistance and handoff

On an unexpected capability, unsafe binding or refusal, the tester stops the
affected action and reports the minimal task evidence. Do not explore private
directories to prove a gap. On an uncertain write, reconcile the original ID;
neither another session nor another endpoint authorizes a repeat submission.

A maintainer already authorized for a blocked step may independently verify the
target and perform that specific step. If authority is absent, retain the blocked
result. The tester cannot grant the maintainer authority or change tool policy.
Environment preparation completed before issuing the task is setup. Technical
help, substituted actions, changed inputs or extra permissions after issue are
recorded as assisted follow-ups, with the initial result preserved. A safety stop
records suspension of further actions; verify actual state separately before
claiming that any process or in-flight write stopped.

For a planned handoff, retain the task ID, version, inputs, original operation IDs,
uncertainties, deadline and remaining budget. Explicitly assign the next session
and verify that the former session cannot continue writing before allowing the
next writer. Share only authorized task facts, not private reasoning, transcripts
or an answer key. Record each participant's observations separately; a handoff is
not an unaided first attempt. Independent comparisons require separate stores and
evidence, without access to one another's results.

After a product fix, freeze a new candidate and obtain a fresh independent run as
described in the [acceptance workflow](independent-codex-acceptance.md#fix-retest-and-complete).
A new version never replaces reconciliation of an unresolved operation. Preserve
failed runs and all issued tasks, including unopened and blocked tasks. Report
their counts separately from prepared cases; do not select only successful runs.

## Verification and release decision

The reviewer compares returned outputs and native receipts with the frozen
criteria. A session marked completed, process exit code or matching file digest
cannot establish business correctness. Record developer regression, independent
usage, permission enforcement and activation/readback separately. Assistance,
unverified boundaries and failures remain visible in the decision.

Use the [local release procedure](local-reader-release.md) for activation and the
[Issue completion procedure](github-feedback.md#close-a-verified-deployed-fix) for
closure. Preserve previous versions and evidence in place. This policy provides
no cleanup, move, deployment, publication or remote-node authorization.

## References and applicability

The public Agent Bridge rules inspected at commit
`8d98649f386c64dcccfffc12d5a642771974c453` provide useful precedents:

- [Shared-node permissions and authoritative records](https://github.com/cxywhite/agent-bridge/blob/8d98649f386c64dcccfffc12d5a642771974c453/docs/architecture.md): intersect authority, policy and tool capabilities; verify each outcome against its own record.
- [Contribution and review rules](https://github.com/cxywhite/agent-bridge/blob/8d98649f386c64dcccfffc12d5a642771974c453/CONTRIBUTING.md): scope review to the change and distinguish source review, regression and live verification.
- [Security boundaries](https://github.com/cxywhite/agent-bridge/blob/8d98649f386c64dcccfffc12d5a642771974c453/SECURITY.md) and [release rules](https://github.com/cxywhite/agent-bridge/blob/8d98649f386c64dcccfffc12d5a642771974c453/docs/release.md): maintainer-controlled configuration, exact artifacts and independent readback.

These are design references, not inherited grants or proof of a deployed sandbox.
This project's authorized real-data, native-baseline and preservation rules govern
its own tests. Do not copy private lab configurations, logs, credentials or node
bindings into the knowledge store or public repository.
