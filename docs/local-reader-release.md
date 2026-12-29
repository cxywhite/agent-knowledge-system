# Switching local reader versions

Deliver each version for a local trial once development and acceptance checks are complete. Before closing each release task, report the current entry point, enabled and disabled features, how to submit feedback, and how to recover. If the reader stays on the current version, explain why.

This procedure covers only the local reader entry point. Remote operations, production writes, model services, and the release process each require separate authorization.

## 1. Review the current installation

Read the project rules and the current guide for daily use. Verify the previous release manifest, reader entry point digest, and directory bindings. List the source changes and dependencies for this version. Pin each reviewed module by its full digest. Never load user programs dynamically from the development directory.

## 2. Build and rehearse in isolation

Run the current acceptance checks with real data. Rehearse in a fresh directory using approved copies of real material and the original questions. Retain the historical synthetic suite and skip it this round. Keep rehearsal data in a separate directory. Tests must never access the personal store.

Use the [packager](../scripts/build_reader.py) function `build(src, target, manifest)` to generate a versioned read-only entry point and a separate feedback entry point. Use a new `local-daily-vN` directory for `target`. Use the fixed binding to the existing directory under the sibling `data` directory. Never pass in paths supplied in user requests.

## 3. Check behavior and quality

For feature fixes and optimizations, complete [independent Codex user acceptance](independent-codex-acceptance.md) on the frozen candidate in isolation before making it the default. A fresh ordinary session receives the real task, authorized inputs and normal usage guide without development history. Preserve its first-attempt results; the developer fixes reported problems and obtains independent feedback on the revised package. If this run is blocked or unavailable, user acceptance remains pending.

Apply the [role permissions and readiness checks](acceptance-permissions.md) before issuing the task. Record the actual client tools, reader/owner scope, isolated bindings and verified enforcement; a new session or configuration file alone does not establish isolation. Keep test-user permissions separate from activation authority.

Verify the version, permissions, operation from different working directories, changes in candidates, full and paged reads, queries with no matches, rejected feedback, and duplicate receipts.

For each new algorithm, record gains and regressions on the same questions. Keep features with known quality regressions experimental or available only for comparisons on request. Retain the stable version if you find incorrect decisions, unauthorized access, or incompatible data formats.

## 4. Install and check the package

Install in a separate new version directory. The package must match the one used in the rehearsal byte for byte. Verify the identity of the production store directory using read-only checks. Never copy, initialize, or rebuild it.

From different working directories, run `version`, `capabilities`, and, as needed, `schema` through the fixed entry point. Check the version, role, budgets, and formats. Static queries never access the store or establish runtime authorization. Only actual queries and `health` perform the existing binding, permission, and lock checks. Keep a single owner entry point and the shared view.

## 5. Update the shared guide

Keep an exact copy of the previous guide and its digest. In the shared guide, update only the local entry point, instructions, and feedback location. Confirm that each client's user-level index still points to the same guide.

The reader entry point must display its version. Bind feedback to that version and store it in the corresponding directory. Finish active tasks with their known version. Reread the guide at the start of the next task.

## 6. Review feedback and recover

For each version, summarize actual feedback separately for records that were applied, provided only a lead, offered no help, or remained unverified.

Keep developer regression, independent Codex task outcomes and activation checks separately identified. Include user-visible failures, assistance and remaining limitations when deciding whether a release or Issue is complete.

If a problem occurs, first preserve the affected version, the evidence for review, and the original authorization. Reproduce the issue in isolation to guide the revision.

Before reverting to the previous version, verify its digest and compatibility. Change only the personal query and feedback entry points in the guide. Never switch versions to bypass an authorization denial or an unresolved write outcome.
