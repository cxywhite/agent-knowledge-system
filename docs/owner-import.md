# Local maintenance and restricted reads

[Home](../README.md) · [Agent protocol](agents.md) · [Import verification](import-verification.md) · [Recovery](#recover-an-interrupted-owner-operation)

Run these commands through the trusted local owner entry point. Replace `demo-store` with the path to an initialized, isolated store. The [quickstart](../README.md#quickstart) creates `aks-handoff-01` beside the checkout. Never provide remote application agents with optional paths, owner credentials, or import commands.

## First use and read-only environments

Start with `version`, `capabilities`, and `schema` on the fixed entry point to check the installed package. See [Installed capabilities](installed-capabilities.md).

~~~console
python -I -X utf8 -B kb.py --root demo-store diagnose
~~~

Reader queries open the existing `writer.lock` with a read-only handle and acquire the same exclusive lock as writers. The reader's `health` command checks actual read-only access.

The owner's `diagnose` command runs in maintenance mode and requires read/write access to the lock file. It reuses the status check to verify identity, locking, visibility, and the index without creating a lock file. On success, `lock` is `acquired`. Check reader access independently if maintenance access is denied.

| Return code | Action |
| --- | --- |
| `lock_access_denied` | The entry point cannot open the original lock file in the required mode. Check the execution context for the role and failure stage. Do not change permissions or switch roles. |
| `lock_unavailable` | The lock file is missing or cannot be opened. Verify store integrity. |
| `writer_busy` | The wait for the operating system lock timed out. Check other maintenance tasks first. For writes, check status with the original operation ID. |
| `unavailable`, `storage_unavailable`, `missing_path` | Check the specified local store and the current scope of access. |
| `invalid_query` | Check the input JSON for duplicate fields, length violations, and formatting errors. |

## Prepare a revision without losing context

`revise` replaces the complete body and metadata for one record. It does not inherit omitted fields from the previous revision. Before submitting, use the current `id` and `revision` from `selected` or `read`, copy the fields that still apply, and prepare a local diff of the complete proposed request.

For full metadata, an authorized local maintainer can use the checkout command `kb.py --root demo-store read ID --revision REVISION` and inspect `result.entries[].meta`. A fixed reader's `read` is a bounded projection, not this maintenance response. If the assigned installed entry point lacks full-record access, hand the revision to its authorized maintainer; do not switch roles or fill missing fields from guesses.

Review the diff in this order.

1. The body contains the new complete guidance rather than only the sentence that changed.
2. `preconditions`, `excluded_conditions`, `tested_scope` and `verification` still describe the intended use.
3. Evidence references still support the revised claim and have the correct visibility.
4. `project_ids` and `topic_id` preserve relevant labels and navigation. Check the actual storage scope separately; changing labels does not authorize a scope change or sharing.
5. The `base_revision` is the current revision you just read.

The service records created, body-updated, metadata-updated or combined changes in the audit metadata. The audit is a record of what was submitted. It does not replace the owner's review of whether the new evidence is sufficient.

## Recover an interrupted owner operation

Keep a stable `change_id` with the local task record before submitting. After a timeout or lost terminal output, run the read-only status check with the original identifiers.

~~~powershell
python -I -X utf8 -B kb.py --root demo-store status --change-id my-first-note --candidate-revision 1 --operation submit
~~~

Interpret `not_acknowledged` as an outcome that still needs local investigation when the operation may have reached the store. Do not reuse the same identifiers with a changed payload, and do not start a new experiment until the original state is understood. The [first-use walkthrough](../README.md#quickstart) demonstrates this stop point.

Read-only access still enforces mutual exclusion between readers and writers. Never create a substitute lock, broaden permissions, or bypass locking to read data during a commit.

## Read a record and its evidence

~~~console
python -I -X utf8 -B kb.py --root demo-store selected ID REVISION
python -I -X utf8 -B kb.py --root demo-store selected-page ID REVISION 0
python -I -X utf8 -B kb.py --root demo-store evidence ID REVISION 1
~~~

Replace `ID` and `REVISION` with the full values from the same verified candidate. Each call rechecks visibility, the current revision, lifecycle status, and disputes. Index results grant no read access.

### Read budgets and pagination

Receipts for new `submit` and `import-jsonl` operations include `reading`. For each line, it lists `required_bytes`, `excess_bytes`, `limit`, and `mode` for a full read. The byte count covers UTF-8 JSON including the trailing newline. The preflight and final record timestamps may differ slightly. Use the final receipt.

`selected` returns at most 4096 bytes. On `budget_blocked`, it exits with code `2` and returns no truncated body.

1. If `mode` is `selected-page`, start at character offset `0`. Continue only with the previous page's `next_offset` until it is `null`.
2. Verify the ID, revision, offset, and applicability conditions on every page. Concatenate the `body` segments in order and check the length against `total_chars`. The `complete` flag is `true` only when the current response contains the entire body.
3. Stop if the response is `review_required` or permissions change. Never combine fragments from different revisions.

If the applicability conditions are too large, the entry point preserves them intact and returns `conditions_too_large`. For `owner-read`, an authorized local maintainer should check the full record with `read` or propose a revision that splits the record. Agents handling application tasks must stay on their assigned entry point.

### Evidence visibility and pagination

| Field | Meaning |
| --- | --- |
| `evidence_count` | Sources that pass basic filtering, including older references with no explicit flag allowing expansion |
| `evidence_pageable` | Sources the reader can expand |
| `evidence_available` | Whether at least one expandable source exists |

Older records keep their summaries private by default. Set `agent_visible` to `true` only after reviewing the source. The filter excludes references marked `private`, unavailable references, those with restricted visibility, and those with obvious paths, addresses, or sensitive markers. A human reviewer or trusted maintainer must verify source authorization independently of format screening.

Start `evidence` at page `1` and follow `next_page` until it is `null`. Each page contains at most one segment. Use `ordinal` and `summary_offset` to reassemble long summaries. The `summary_last` flag marks the final segment of that summary.

Responses contain only identifiers, summaries, an optional valid `sha256`, and pagination details. The command never reads external sources. If no references are authorized, the first page returns an empty array.

## Import a batch of new records

Use UTF-8 JSONL with one object per line. Both lines below are synthetic examples. For this demonstration, use a new `records.jsonl` file dedicated to the example.

~~~json
{"body":"Record the initial water level before measuring.","meta":{"title":"Water level baseline","summary":"Save the initial value","verification":"observed","evidence_refs":[{"id":"ref-1","source_id":"example","summary":"Synthetic measuring cup reading","agent_visible":true}]}}
{"body":"Check the observation period for each group.","meta":{"title":"Observation window","summary":"Distinguish the measurement intervals"}}
~~~

~~~console
python -I -X utf8 -B kb.py --root demo-store import-jsonl --input records.jsonl --change-id demo-water-1
python -I -X utf8 -B kb.py --root demo-store import-jsonl --input records.jsonl --change-id demo-water-1 --apply
python -I -X utf8 -B kb.py --root demo-store status --change-id demo-water-1 --candidate-revision 1
~~~

1. **Prepare the input.** The command reads standard input by default. A batch may contain at most 1000 records and occupy at most 2 MiB. Each row accepts only `body`, `meta`, and the optional fields `id` and `actor_claim`. The owner specifies the batch ID and candidate revision on the command line. The revision defaults to `1`. The command only adds records to the local personal space of the current owner's default project.
2. **Review the preflight results.** Preflight runs by default. The entire batch must pass before submission. Checks cover format, evidence, permissions, aliases, relationships, IDs, and duplicates with identical titles and bodies. The report includes the read budget and gives the line number in `detail` for row errors. Preflight reserves neither disk space nor quota. Long bodies support pagination. Consider splitting records with oversized conditions before submission.
3. **Commit the batch.** After checking the preflight results and file contents, use `--apply`. A single commit returns each record's ID and revision. One separate index update follows. If the commit succeeds but `searchable_generation` is empty, reconcile the original batch ID. Once the commit is confirmed, repair the index under maintenance authorization. Do not repeat the import.
4. **Reconcile interruptions or unknown outcomes.** First check the original batch ID and candidate revision. For an existing commit, the same ID and payload return the original entries. Changed content under the same ID returns `idempotency_conflict`. Record order is part of the payload. Use a new batch ID for a new instruction. Existing workflows for individual submissions, revisions, and migrations remain available.
