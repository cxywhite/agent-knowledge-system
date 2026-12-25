# Reuse a troubleshooting note in a new process

[Home](../README.md) · [Run the demo](#save-the-notes) · [Five source records](handoff.jsonl) · [Query protocol](agents.md)

A write returns `writer_busy`. The next session needs to know whether it is safe to submit the write again. The [maintenance guide](https://github.com/cxywhite/agent-knowledge-system/blob/d2567fe99b1eba7501219f572ca0d8f4f0dec004/docs/owner-import.md#first-use-and-read-only-environments) has the answer. A reader can retrieve it with just the error code.

Use Python 3.12+ and PowerShell 7 from the checkout root. No packages, model or account are required. Each command runs offline.

## Save the notes

The commands create a fresh directory named `aks-handoff-01` beside the checkout. Stop if any command fails. Choose a different unused name for another run.

~~~powershell
$store = Join-Path (Split-Path -Parent $PWD.Path) 'aks-handoff-01'
if (Test-Path -LiteralPath $store) { throw 'Choose a fresh directory' }
python -I -B -X utf8 kb.py --root $store init
if ($LASTEXITCODE) { throw 'Check initialization' }
python -I -B -X utf8 kb.py --root $store diagnose
if ($LASTEXITCODE) { throw 'Check store access' }
python -I -B -X utf8 kb.py --root $store import-jsonl --input docs/handoff.jsonl --change-id guide
~~~

Look for `lock: acquired`, then `state: preview` and `count: 5`. Review the [input](handoff.jsonl) before committing it.

~~~powershell
python -I -B -X utf8 kb.py --root $store import-jsonl --input docs/handoff.jsonl --change-id guide --apply
~~~

Check for five `saved` entries and a nonempty `searchable_generation`. If the outcome is uncertain, [check the original request](#check-an-interrupted-import) before proceeding.

## Read from a fresh process

Open a new terminal in the same checkout. Use the same directory name if you changed it in the first step.

~~~powershell
$store = Join-Path (Split-Path -Parent $PWD.Path) 'aks-handoff-01'
$found = '{"q":"writer_busy"}' | python -I -B -X utf8 kb.py --root $store lookup | ConvertFrom-Json
if ($found.state -ne 'review' -or $found.matches.Count -ne 1) { throw 'Inspect matches' }
$hit = $found.matches[0]
if ($hit.title -cne 'writer_busy' -or $hit.disputed -or $hit.lifecycle -ne 'active') { throw 'Review the candidate' }
$note = python -I -B -X utf8 kb.py --root $store selected $hit.id $hit.revision | ConvertFrom-Json
if ($note.state -ne 'review') { throw 'Check the revision' }
$note.body
~~~

The last sentence should read “For writes, check status with the original operation ID.” [Verify the source and revision](#verify-the-source).

## What crossed the process boundary

The owner imported the five return-code rows in the guide. Each title contains the codes from one row, with Markdown formatting removed. Each body is the original action text. The owner supplied the source reference and digest. The store retained the records after the import process exited.

| Request | Observed response |
| :--- | :--- |
| Preview and apply the import | Five records saved locally. The index generation was present. |
| `lookup` with `{"q":"writer_busy"}` | One active, undisputed candidate. The title matched exactly. No body was included. |
| `selected` with its ID and revision | `review` with the full action text and one visible evidence reference. |
| `evidence` for page 1 of that revision | Source `owner-import-d2567fe`, section “First use and read-only environments” and the source file digest. |

> The wait for the operating system lock timed out. Check other maintenance tasks first. For writes, check status with the original operation ID.

The reader still decides whether this guidance applies. The example retrieves documentation. It neither triggers a lock timeout nor retries a write.

<details>
<summary>Optional animated replay</summary>

The animation condenses the same lookup, selection and source-check fields shown above. It is a visual aid, not a second test and not a live integration.

![CLI replay of a lookup, selection and source check across processes.](assets/lookup.gif)
</details>

## Verify the source

Run these commands after [reading the note](#read-from-a-fresh-process). The first check compares the selected body with the third input row. The second checks that the evidence refers to the same revision and the same pinned source digest.

~~~powershell
$source = (Get-Content -LiteralPath docs/handoff.jsonl | ConvertFrom-Json)[2]
$proof = python -I -B -X utf8 kb.py --root $store evidence $hit.id $hit.revision 1 | ConvertFrom-Json
if ($proof.state -ne 'review' -or $proof.evidence.Count -ne 1) { throw 'Inspect evidence' }
[string]::Equals($note.body, $source.body, [StringComparison]::Ordinal)
($proof.id -ceq $note.id -and $proof.revision -ceq $note.revision -and
    $proof.evidence[0].sha256 -ceq $source.meta.evidence_refs[0].sha256)
~~~

Both checks should print `True`. Independently compare the quote with the [pinned guide](https://github.com/cxywhite/agent-knowledge-system/blob/d2567fe99b1eba7501219f572ca0d8f4f0dec004/docs/owner-import.md#first-use-and-read-only-environments). Its original UTF-8 file with LF line endings has SHA-256 `2a018d76c6bf06bc4d1b84ec9a3c7de45a8834b00897641e2ae8179d728005aa`. The hash identifies the entire historical file. The evidence command returns stored metadata without fetching the source.

## Check an interrupted import

Use the original store and change ID. This command only checks status.

~~~powershell
python -I -B -X utf8 kb.py --root $store status --change-id guide --candidate-revision 1
~~~

If the outcome is unclear, stop and follow the [owner reconciliation guide](owner-import.md#import-a-batch-of-new-records). For another independent demo, use a fresh directory in both steps.

## Scope of the replay

The [original CLI](https://github.com/cxywhite/agent-knowledge-system/tree/d2567fe99b1eba7501219f572ca0d8f4f0dec004) ran on Windows with Python 3.12.10 and PowerShell 7 on 2026-12-25. Each call started a separate process under the same local owner. The animation condenses the requests and displays selected fields at reading speed. No model or client integration was involved.

This exact-title lookup tests continuity across processes. For different questions, see the [masked retrieval study](experiments/embeddings.md), [revision replay](demo.md) and [offline sharing boundaries](nodes.md).
