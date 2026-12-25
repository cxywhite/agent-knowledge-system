# One correction across separate CLI processes

[Home](../README.md) · [Results](experiments/demo-results.json) · [Retrieval study](experiments/embeddings.md) · [Agent protocol](agents.md)

The BGE Small U8 row in an early experiment report listed 91 first-place hits and 111 top-three hits. A recount of 131 stored rankings found **90** targets in first place, **14** in second and **7** in third. The other **20** fell outside the top three. The first count changed and the total stayed at 111.

The owner supplied the verified numbers. The knowledge base kept the record identity stable, gave the correction a new revision and stopped a reader from using the obsolete body.

## What the CLI returned

| Step | Operation | Observed result |
| :--- | :--- | :--- |
| Store the original result | `submit` → `lookup` → `selected` | `review` with body `91 / 111` |
| Apply the verified correction | `revise` with the original ID and base revision | `saved` with the same ID and a different revision |
| Read the old reference | `selected` with the earlier revision | `review_required`, exit code 2, no body |
| Check the current result | Repeat `lookup`, then `selected` | One match and body `90 / 111` |

The slash separates two counts, first-place hits and top-three hits. Both use 131 questions. The original value appears here solely to reproduce the correction.

[Inspect the corrected table](experiments/embeddings.md#results)

<details>
<summary>Optional animated replay</summary>

The animation uses the real 131-question ranking study as its source context, then shows one record moving through two revisions. `131 queries` describes the study population. It is not the number of revisions in the replay.

![A compact replay of one correction across separate CLI processes.](assets/correction.gif)
</details>

## Run it locally

Use PowerShell 7 from the checkout root with Python 3.12. The commands create a fresh sibling directory named `aks-correction-01`. Use a new directory for each run. Each call starts a separate CLI process and reads the same isolated store. No external model, account or dataset download is required.

The old read deliberately returns exit code 2. Run with the normal PowerShell handling of native nonzero exit codes so you can inspect the response. Stop on any other failure and check the receipt before issuing another write.

~~~powershell
$store = Join-Path (Split-Path -Parent $PWD.Path) 'aks-correction-01'
if (Test-Path -LiteralPath $store) { throw 'Choose a new store name' }
$init = python -I -B -X utf8 kb.py --root $store init --project retrieval | ConvertFrom-Json
if (!$init.ok) { throw 'Inspect initialization' }

$title = 'BGE Small U8'
$meta = @{title = $title; summary = 'Hybrid @1 / Hybrid @3'; kind = 'reference'}
$query = @{q = $title} | ConvertTo-Json -Compress
$original = @{
    change_id = 'bge-original'
    candidate_revision = '1'
    body = '91 / 111'
    meta = $meta
}
$receipt = $original | ConvertTo-Json -Compress | python -I -B -X utf8 kb.py --root $store submit | ConvertFrom-Json
if (!$receipt.ok) { throw 'Inspect the import receipt' }

$found = $query | python -I -B -X utf8 kb.py --root $store lookup | ConvertFrom-Json
if ($found.state -ne 'review' -or !$found.matches) { throw 'Check the first lookup' }
$old = $found.matches[0]
$before = python -I -B -X utf8 kb.py --root $store selected $old.id $old.revision | ConvertFrom-Json
if ($before.body -cne $original.body) { throw 'Check the original body' }
$before.body

$correction = @{
    change_id = 'bge-corrected'
    candidate_revision = '1'
    id = $old.id
    base_revision = $old.revision
    body = '90 / 111'
    meta = $meta
}
$updated = $correction | ConvertTo-Json -Compress | python -I -B -X utf8 kb.py --root $store revise | ConvertFrom-Json
if (!$updated.ok) { throw 'Inspect the revision receipt' }
$updated.result.entries[0].state

$stale = python -I -B -X utf8 kb.py --root $store selected $old.id $old.revision | ConvertFrom-Json
if ($LASTEXITCODE -ne 2 -or $stale.state -ne 'review_required' -or $null -ne $stale.body) {
    throw 'Check the old revision response'
}
$stale.state

$again = $query | python -I -B -X utf8 kb.py --root $store lookup | ConvertFrom-Json
if ($again.state -ne 'review' -or !$again.matches) { throw 'Check the second lookup' }
$current = $again.matches[0]
if ($current.id -ne $old.id -or $current.revision -eq $old.revision) { throw 'Check the revision' }
$after = python -I -B -X utf8 kb.py --root $store selected $current.id $current.revision | ConvertFrom-Json
if ($after.state -ne 'review' -or $after.body -cne $correction.body) { throw 'Check the result' }
$after.body
~~~

Expected output

~~~text
91 / 111
saved
review_required
90 / 111
~~~

## What this verifies

The replay used the [unmodified CLI](https://github.com/cxywhite/agent-knowledge-system/tree/fa326bc7137e9bd36240b14d104e555325127f4a) on Windows on 2026-12-25. The inputs are two aggregate values from a real correction. The stored title is the model name. The owner submitted both versions during this replay, using a fresh store. The animation presents selected fields from the commands with time allowed for reading. Its duration does not measure CLI speed.

The separate [collection check](experiments/boolq.md#retrieve-and-verify-one-passage) covers retrieval among multiple records. The [paging check](experiments/boolq.md#read-a-long-passage) covers a long result. The CLI controls future reads through its interface. An agent that has copied an outdated value into its own notes still needs to check the revision before citing it.
