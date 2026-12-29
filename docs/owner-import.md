# Local maintenance and restricted reads

[Home](../README.md) · [Agent protocol](agents.md) · [Import verification](import-verification.md) · [Recovery](#recover-an-interrupted-owner-operation)

Run these commands through the trusted local owner entry point. Replace `demo-store` with the path to an initialized, isolated store. The [quickstart](../README.md#quickstart) creates `aks-handoff-01` beside the checkout. Never provide remote application agents with optional paths, owner credentials, or import commands.

## First use and read-only environments

Start with `version`, `capabilities`, and `schema` on the fixed entry point to check the installed package. See [Installed capabilities](installed-capabilities.md).

~~~console
python -I -X utf8 -B kb.py --root demo-store diagnose
~~~

Reader queries, owner `status`, import previews and receipt checks open the existing `writer.lock` read-only. Readers may share the lock. A writer needs exclusive access. The reader's `health` command checks actual read-only access. Use the same absolute store path used at initialization. A different spelling with `..` can fail the storage identity check.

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

For full metadata, use the authorized installed owner's `edit-prepare` workflow below. A fixed reader's `read` is a bounded projection, not an editing document. The checkout command `kb.py --root demo-store read ID --revision REVISION` also returns `result.entries[].meta` to an authorized maintainer. If an older assigned owner lacks editing support, request an authorized upgrade; do not switch roles or fill missing fields from guesses.

For a body-only correction, check the installed owner's `schema revise-body`. Pass one JSON object with `id`, `base_revision`, `change_id`, `candidate_revision` and the complete replacement `body` to `manage.py revise --body-only`. Review `body_changed`, `metadata_preserved` and the read budget before sending the same object to `manage.py revise --body-only --apply`. Reconcile with `status revise CHANGE_ID CANDIDATE_REVISION`.

This mode keeps the existing private scope and complete metadata. It requires the single active, undisputed head and rechecks it under the write lock. If the correction changes a claim, its conditions or its evidentiary support, review the full metadata and use the reviewed editing workflow below.

Review the diff in this order.

1. The body contains the new complete guidance rather than only the sentence that changed.
2. `preconditions`, `excluded_conditions`, `tested_scope` and `verification` still describe the intended use.
3. Evidence references still support the revised claim and have the correct visibility.
4. `project_ids` and `topic_id` preserve relevant labels and navigation. Check the actual storage scope separately; changing labels does not authorize a scope change or sharing.
5. The `base_revision` is the current revision you just read.

The service records created, body-updated, metadata-updated or combined changes in the audit metadata. The audit is a record of what was submitted. It does not replace the owner's review of whether the new evidence is sufficient.

### Update metadata with a complete editing document

For an authorized correction to facts, conditions, summary or evidence, use the
installed owner's `schema edit-prepare` and `schema revise-edit`.

1. Send `id`, `base_revision` and `offset: 0` on stdin to `manage.py edit-prepare`.
   Follow every `next_offset`, supplying the returned `generation`. Check the ID,
   base revision, generation and `document_sha256` on every page. Join the `text`
   fragments, verify their UTF-8 SHA-256, then parse the complete JSON document.
2. The document contains the full body and metadata, original private project and
   space, and `edit_generation`. Retain unmodified fields and existing sources.
   Add a new `change_id` and `candidate_revision`, then make the authorized edits.
   These owner-only contents remain local and are not a sharing package.
3. Send that object to `manage.py revise --edit`. Review `body_changed`,
   `changed_metadata_fields`, the read budget and the exact proposed input.
   This preview has no store writes. It returns a `request_digest` covering the
   complete input, including the base revision, generation and operation IDs.
4. Send the same object to `manage.py revise --edit --reviewed SHA256 --apply`.
   Read back the resulting revision and its metadata, not only the body digest.
   The generic `kb.py --root STORE` entry supports the same commands with stdin.

Preparation and preview use a read-only lock while requiring the owner's write
authorization. Every page and apply checks the current record, lifecycle,
disputes, visibility, dependencies and generation. Even an unrelated committed
change invalidates a pending edit; prepare and review again rather than updating
the generation by hand. Scope changes require a separate maintenance workflow.
Previous revisions remain available. After an uncertain apply, query
`status revise CHANGE_ID CANDIDATE_REVISION`; do not create a new ID to retry.
Ordinary reader entries do not expose either editing command. Legacy `revise`
and `revise --body-only` retain their existing behavior.

## Recover an interrupted owner operation

Keep a stable `change_id` with the local task record before submitting. After a timeout or lost terminal output, run the read-only status check with the original identifiers.

~~~powershell
python -I -X utf8 -B kb.py --root demo-store status --change-id my-first-note --candidate-revision 1 --operation submit
~~~

Interpret `not_acknowledged` as an outcome that still needs local investigation when the operation may have reached the store. Do not reuse the same identifiers with a changed payload, and do not start a new experiment until the original state is understood. The [first-use walkthrough](../README.md#quickstart) demonstrates this stop point.

Read-only access still enforces mutual exclusion between readers and writers. Never create a substitute lock, broaden permissions, or bypass locking to read data during a commit.

## Migrate and recover an isolated store

`migrate-v2` accepts at most 1,000 records in one atomic batch. Larger indexes return `batch_limit` before the tool opens the body files. Use a stable namespace and change ID. The importer maps legacy IDs before resolving `related_ids` and `replacement_ids`, so both directions of an internal link can be imported together. Other targets must be visible UUIDs in the destination. The original metadata remains in the legacy provenance. The existing size, scope and self-reference checks still apply.

Migration is an explicit owner maintenance operation through the project `kb.py`
entry. It is not exposed by the restricted daily owner. Use `capabilities` and
`migrate-v2 --help` on the assigned version. Preview the complete conversion and
its destination checks before committing:

~~~text
python -I -X utf8 -B kb.py --root STORE migrate-v2 SOURCE --namespace NAMESPACE --project PROJECT --change-id CHANGE_ID --preview
python -I -X utf8 -B kb.py --root STORE migrate-v2 SOURCE --namespace NAMESPACE --project PROJECT --change-id CHANGE_ID --reviewed REQUEST_DIGEST
~~~

Replace the placeholders with the authorized paths and stable identifiers. Check
`state=preview`, `count`, `mapping`, `source_digest` and `request_digest`. The
read-only preview runs the same metadata, scope and relation checks as submission;
it creates no receipt or index. Capacity is checked on commit, and permissions and
relations are rechecked against the then-current destination. The review digest
binds the converted requests, including IDs, body and legacy provenance. A changed
payload requires a new review. `--preview` and `--reviewed` cannot be combined.

For compatibility, omitting both options still commits. After an uncertain result,
query `status --operation migrate --change-id CHANGE_ID --candidate-revision 1`
through the same project entry, then use `verify-import` with `operation=migrate`.
Do not issue a second migration to discover whether the first committed. A preview
using an already acknowledged unchanged operation returns its existing receipt.
Preserve the original source and confirm the returned mapping through native
record reads; external and missing targets must not be silently discarded.

`export-recovery` supports up to 30,000 store files and 256 MiB of store content, matching the default store limits. The package has a separate slot of up to 16 MiB for the manifest. Restoration reserves another slot of up to 16 MiB for the quarantine notice. A custom store with larger limits needs a separate capacity review. Check free space and use a fresh, short local path for each target. The tools retain the inventory in memory.

Use `verify-recovery` to check the inventory and checkpoint. `restore-recovery` writes to a new quarantine directory and checks the copied bytes. Activation requires a separate trust decision. Keep the original store and backup.

After restoration, use `verify-restored TARGET` with the same new target passed
to `restore-recovery`. It independently reads `TARGET/quarantine`, checks the
manifest, copied store bytes, checkpoint and `restore.json` notice, and reports
`scope=quarantined-copy`, `activated=false` and `writes=0`. It does not load the
historical permissions as current trust and does not need `--root`.

~~~text
python -I -X utf8 -B kb.py verify-recovery PACKAGE
python -I -X utf8 -B kb.py restore-recovery PACKAGE NEW_TARGET
python -I -X utf8 -B kb.py verify-restored NEW_TARGET
~~~

The returned `quarantine` directory holds `manifest.json`, `restore.json` and a
`store` subdirectory. Neither the target nor the quarantine wrapper is an active
store root for `status` or `reader-health`. `verify-recovery` accepts an exported
package; it rejects the extra restore notice in a quarantine copy. Keep that
notice and use `verify-restored` instead of removing files or activating the copy
to make verification succeed. These checks establish byte integrity only;
activation remains a separate authorized trust decision.

## Read a record and its evidence

~~~console
python -I -X utf8 -B kb.py --root demo-store selected ID REVISION
python -I -X utf8 -B kb.py --root demo-store selected-page ID REVISION 0
python -I -X utf8 -B kb.py --root demo-store evidence ID REVISION 1
~~~

Replace `ID` and `REVISION` with the full values from the same verified candidate. Each call rechecks visibility, the current revision, lifecycle status, and disputes. Index results grant no read access.

### Read budgets and pagination

Receipts for new `submit` and `import-jsonl` operations include `reading`. For each line, it lists `required_bytes`, `excess_bytes`, `limit`, and `mode` for a full read. The byte count covers UTF-8 JSON including the trailing newline. The preflight and final record timestamps may differ slightly. Use the final receipt.

`selected` returns at most 4096 bytes. On `budget_blocked`, it exits with code `2` and returns the ID, revision, character count and a title and summary preview. Check the two truncation flags. For pageable bodies the response also gives the starting `offset`. Check applicability on the actual pages before using the record.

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

## Review a batch before writing

The preview checks the trimmed, case-folded title together with the trimmed, case-sensitive body against other rows and visible current heads. It reports `near_duplicate_check=not_performed`. Review possible paraphrases separately.

For PowerShell 7, set `$store` to the initialized walkthrough store and `$inputFile` to the absolute path of the reviewed UTF-8 file. The checkout opens it in binary mode.

~~~powershell
$preview = python -I -X utf8 -B kb.py --root $store import-jsonl --input $inputFile --change-id guide | ConvertFrom-Json
if ($LASTEXITCODE -or $preview.result.state -ne 'preview') { throw 'Check the original request' }
$preview.result | Select-Object count,request_digest,reading
~~~

After review, add `--reviewed $preview.result.request_digest --apply` to the Python command. The optional pin covers the ordered, parsed records including metadata, evidence and batch identifiers. Equivalent JSON formatting produces the same digest. A mismatch stops before writing and requires a fresh preview. Existing unpinned calls still work.

The installed owner accepts stdin only. With `$owner` bound to the authorized absolute path of `manage.py`, the following PowerShell 7 preview sends the original bytes without text pipeline conversion.

~~~powershell
$start = [Diagnostics.ProcessStartInfo]::new('python')
$start.UseShellExecute = $false
$start.CreateNoWindow = $true
$start.RedirectStandardInput = $true
$start.RedirectStandardOutput = $true
foreach ($arg in @('-I','-X','utf8','-B',$owner,'import-jsonl','--change-id','guide')) {
    $start.ArgumentList.Add($arg)
}
$bytes = [IO.File]::ReadAllBytes($inputFile)
$process = [Diagnostics.Process]::Start($start)
try {
    $process.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
    $process.StandardInput.Close()
    $preview = $process.StandardOutput.ReadToEnd() | ConvertFrom-Json
    $process.WaitForExit()
    if ($process.ExitCode -or !$preview.ok) { throw 'Check the preview error' }
    $preview.result | Select-Object count,request_digest
} finally {
    $process.Dispose()
}
~~~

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
