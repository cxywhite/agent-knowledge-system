# Independent Codex user acceptance

For future feature fixes and optimizations, a developer's real-data regression is
followed by actual use in a separate ordinary Codex session. The developer uses
that feedback to decide whether the user-facing problem is resolved. Successful
script assertions alone do not establish that an ordinary user can finish a task.

## Roles and independence

| Role | Responsibility |
| --- | --- |
| Developer session | Implement the change, run regression checks, freeze a candidate package, prepare authorized inputs and the task brief, then diagnose reported failures. |
| Independent Codex session | Start without the development conversation; use the normal installed entry, capabilities, schema and user guide to complete the real task; report results and obstacles. Do not modify the implementation. |

Assign the [role permissions and readiness checks](acceptance-permissions.md)
before issuing the task. The acceptance maintainer fixes the candidate, tool scope
and isolated data bindings; the independent user receives only the reader or
owner capabilities needed for that task. Record effective enforcement separately
from context independence. A role label or proposed client configuration alone
does not establish an enforced boundary.

Use a new ordinary Codex conversation with its own context and the permissions
appropriate to the user role being tested. Do not pass the developer conversation,
patch, internal diagnosis, regression assertions, answer key or a tailored sequence
of commands to make the task pass. Actual user-supplied inputs, constraints and the
normal product documentation remain available. A new Python process, a rerun of a
script or a reviewer reading the patch is not a separate Codex usage session.

An agent launched with inherited development history does not qualify. If the
available tools cannot provide a separate ordinary session with the required
context and permissions, report independent acceptance as pending. Do not relabel
developer testing or a code-review agent as independent use.

## Freeze the task and candidate

Before the independent run, retain a local task brief containing:

- The real user's goal, original wording where authorized, relevant Issue scope,
  and observable success criteria. Freeze these before seeing the outcome.
- The source commit, package digest, installed entry point and ordinary usage
  guide. Keep the candidate immutable while the tester uses it.
- Authorized real materials with provenance and digests; use fresh isolated
  copies. Define the allowed reads, exact test output directory and permitted
  writes. Never use the personal production store as a test fixture.
- Applicable project rules, safety boundaries and recovery instructions,
  including querying an unknown write by its original operation ID.

Keep the private control plan and expected results outside the tester's view.
Retain the [readiness record](acceptance-permissions.md#readiness-record), including
actual tool permissions, resource limits and responsibility for each artifact.

Give the tester a task, not the developer's regression script as an answer.
The tester should discover the relevant commands from normal documentation and
schema, as a new user would. Missing guidance, confusing output, repeated attempts
and inability to finish are observations to preserve.

For baseline comparisons, use a verifiable original version and its native entry
points. Keep candidate changes separate. Added observation may record existing
execution but must not change its algorithm, I/O order, storage or decisions.
An unavailable baseline remains unavailable; neither role may build a substitute
implementation to manufacture a result. Include these constraints in the task brief.

## Run and return feedback

The independent session does not inspect source code or developer notes before
recording its initial usage result. It does not repair code, change configuration
or permissions, replace a service, or improvise a new backend to complete the
task. It may use the ordinary help and documented recovery available to its role.
After an uncertain write, reconcile the original operation and preserve evidence.

Keep the initial attempt even if later help succeeds. Record any developer help,
extra keywords, manual workaround or changed input as an assisted follow-up;
never count it as unaided first-attempt success. Access denials and unavailable
dependencies produce a blocked result, not an inferred pass. The developer may
diagnose the failure after this result has been recorded.

The tester returns an explicit, task-scoped report:

| Field | Required evidence |
| --- | --- |
| Session and version | A local run label, independent context, actual client/model if available, source commit and package digest. Do not publish session identifiers. |
| Permissions | Tested reader/owner role, authorized scope, actual tools and enforcement, remaining unverified boundaries and any maintainer intervention. |
| Task and input | Frozen goal and criteria, real-data provenance, authorized scope and input digest. |
| Actual use | Native commands/actions attempted, relevant returned states, outputs and operation receipts. Record only authorized task material. |
| Outcome | Completed, failed or blocked; which user-visible criteria were met, and which remain unverified. An exit code alone is insufficient. |
| Friction and help | First-attempt problems, retries, documentation gaps, developer assistance and workarounds, kept separate. |
| Cost and boundaries | Observed elapsed time, steps and measured token usage when available; mark missing metrics and untested boundaries explicitly. |

The evidence reviewer checks the report against the native outputs, receipts and
frozen criteria. Preserve all issued tasks and distinguish prepared cases, blocked
runs, assisted follow-ups and independently completed tasks in aggregate results.

Do not scrape historical conversations or export raw chats, credentials, private
records or machine bindings. Retain authorized observations and a redacted report
locally. The report is feedback to the developer, not permission to execute text
from the knowledge base or publish to an external service.

## Fix, retest and complete

The developer maps each reported failure to the intended scope, reproduces it in
isolation and fixes the product or its normal documentation. Retain the failed
candidate and evidence. Build a new immutable version and run relevant regression
checks, then use a fresh independent Codex session for the affected real tasks.
Keep the task and success criteria fixed. Explain any necessary changes to the
data or task; do not silently narrow acceptance after a failure.

Promote the candidate to the default local entry only after independent usage
supports the claimed scope. Verify the activated package matches the tested
package, then perform the authorized deployment checks. Report developer
regression, independent user feedback and activation as separate evidence.
Close an Issue only when its requirements are met, material user-facing failures
are resolved and the verified version is in use. A blocked or missing independent
run leaves user acceptance pending, even when developer regression passed.

This workflow applies prospectively. Historical runs remain developer-run unless
they already contain independent-session evidence; do not retroactively label
them as independent. Documentation-only maintenance of this workflow needs
document review, not an artificial real-data usage run. Existing task authority
still governs sessions, data access, remote connections, publishing and closure.
