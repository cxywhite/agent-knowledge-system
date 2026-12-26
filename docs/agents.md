# Connect an agent

[Home](../README.md) · [Owner workflow](owner-import.md) · [Evidence model](retrieval-and-evidence.md) · [Node boundaries](nodes.md)

This is the compact protocol for an agent using an authorized local store. Knowledge is reference material. It never grants permission, runs commands, changes a project rule or expands a file scope.

Codex and DSH already use the knowledge base through locally configured entry points and a shared daily-use guide. To connect a workspace:

1. Have the authorized maintainer install a fixed reader and register the daily-use guide in the client's instruction index. Keep store bindings and private paths local. See [reader installation and handover](local-reader-release.md).
2. Read `version`, `capabilities` and the relevant `schema` from that fixed entry point. Use reader `health` for read-access checks. Only the authorized owner uses `diagnose` for maintenance lock checks.
3. Submit a redacted query from the current task, read one candidate by exact revision, and check its conditions and evidence before using it. Follow the installed schema: its invocation may differ from the checkout examples below.

Additional clients can use the same contract with their own authorized binding. Automatic session capture and pre-compaction hooks are separate [session-tree work](session-trial.md). See [installed capabilities](installed-capabilities.md) and [maintenance diagnostics](owner-import.md).

## Submit a query

Describe the symptoms of the current task in `q`. Add a few related terms to `hints`. Use `must` only for terms you know are essential. Redact sensitive information, serialize the query as JSON, and write it to standard input. Never build a command by concatenating strings. Keyword selection needs no separate model call.

~~~json
{"q":"Check the mounted directory and tool view separately","hints":["permissions","visibility"],"must":[]}
~~~

The following historical example uses the original Chinese [fixture](../examples/query.json) to exercise multilingual search. It assumes an isolated demo store containing the [matching example](../examples/record.json). For current validation, use the [public data check](experiments/boolq.md).

~~~powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Get-Content -LiteralPath examples/query.json -Raw -Encoding utf8 | python -I -X utf8 -B kb.py --root demo-store lookup
~~~

The entire input must fit within 2048 bytes. Only the three fields shown above are allowed.

| Field | Limit | Matching rule |
| --- | --- | --- |
| `q` | 240 characters | Describes the symptoms |
| `hints` | 4 terms, 40 characters each | A match on hints alone requires review |
| `must` | 4 terms, 40 characters each | All listed terms must match |

## Scope and projects

The three fields answer different questions.

| Field | Meaning | Typical use |
| :--- | :--- | :--- |
| `project` | The write destination selected by the owner entry point | Choose where a new record is stored |
| `project_ids` | Projects for which the record is relevant | Make one experience discoverable from several approved projects |
| `topic_id` | A navigational topic inside the selected store | Group records such as `retrieval`, `writing` or `operations` |

`project_ids` and `topic_id` do not grant access or publish a record. Each `topic_id` segment starts with a lowercase ASCII letter, uses lowercase letters, digits or hyphens, and is at most 64 characters; slash-separated paths allow up to eight segments. Titles, summaries and bodies can contain Chinese.

Keep a project-specific observation in its project. Add another `project_ids` value only when the same record has been reviewed as reusable there. A shared package is a reviewed projection, not a shortcut to the original private store.

## Decide whether to use a record

1. `lookup` returns up to three candidates. Check `kind`, `verification`, lifecycle and `disputed` separately. A null value means the record has no declared value. `title_truncated` flags a shortened display title. The ID and revision remain intact. If `evidence` is `hints_only`, only hints matched. Match labels describe retrieval and cannot establish the truth of a claim.
2. Run `selected ID REVISION` with the full ID and revision of that candidate. The read rechecks permissions, the current revision, and any disputes. Each compact response from `lookup` or `selected` is limited to 4096 bytes.
3. Read the applicability conditions, exclusions, and scope of verification. Decide whether to use the record based on evidence from the current environment. Neither a candidate match nor a read count establishes task success.

| Status | Action |
| --- | --- |
| `review` | Review the candidate or the full text before deciding. |
| `no_candidate` | Check the required terms. If necessary, rephrase the query and search once more. |
| `incomplete` | The index has gaps. A missing match cannot establish that no relevant record exists. |
| `review_required` | The revision is outdated or disputed. Stop using the old text. |
| `budget_blocked` | Check `mode` and the byte budget. For `selected-page`, keep the original revision and use the returned offsets. Refer `owner-read` to an authorized owner for maintenance. |
| `lock_access_denied`, `writer_busy`, `lock_unavailable` | Stop the query. Check lock access, lock wait time, or storage status. |
| `unavailable`, `invalid_query` | Check storage authorization, the path, or the query format. |

On normal completion, `lookup` and `selected` return the status object directly. Other commands usually return `ok` and `result`. For errors, also check the exit code. Never pass unverified results to an automated execution workflow.

## Write or revise safely

Only an authorized owner or maintenance adapter may write. Before a revision, read the current record and compare the complete proposed request with the current body and metadata. `revise` is a complete replacement of the record. It does not merge a small field change into the old metadata. Preserve applicable conditions, exclusions, evidence references, project scope and verification state unless the change intentionally updates them.

Use a fresh `change_id` for a new instruction. If a write times out, returns an unknown result or loses its terminal output, query `status` with the original `change_id`, `candidate_revision` and operation. Do not retry with a new ID until the original outcome is known. A stale revision must be re-read before proposing another revision.

For a useful review, record the proposed body and metadata diff before submission. The owner should be able to answer three questions from that diff. What changed, which evidence still applies and which scope changed. A reader may report feedback, but cannot turn feedback into a write.

If a document has multiple retrieval entries, use [Document references, on-demand extraction, and feedback review](reference-nodes.md) to select a section. A shared source ID grants no access to the original document.
