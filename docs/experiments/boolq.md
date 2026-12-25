# BoolQ storage and readback

[Research](README.md) · [Data](summary.json) · [Validation script](../../scripts/check_real.py)

**All 60 passages matched the original text after readback.** The check uses the public question as a record title and the associated passage as its body. This measures storage integrity. [Answer quality](memory.md) is evaluated separately.

## Results

**Table 1.** Single offline run on 2026-12-25 with Windows, Python 3.12.10 and the unchanged [87a8196 source revision](https://github.com/cxywhite/agent-knowledge-system/tree/87a81963719fa7a4fe4d3141ec81780457f8ae35).

| Check | Observation |
| :--- | :--- |
| Import and verify | 60 of 60 body hashes matched over 3 pages. Each revision and index was current. |
| Read through the packaged reader | All 60 bodies matched character for character. Long text required 2 calls to the paging interface. |
| Evidence visibility | 52 evidence entries could be paged and 8 were filtered. Preview and receipt agreed. |
| Storage protection | File hashes and membership stayed unchanged during preview and verification. A write to the read-only service returned `read_only_storage`. |
| Subsequent import | Twelve concurrent reads returned `review`. After a new record was written, the previous cursor returned `generation_changed`. |

Batch verification took 2.26 seconds. Reading every passage took 115.07 seconds. The first operation checks digests, while the second starts reader processes and transfers full text. Both timings include process overhead. For routine import checks, start with batch verification and inspect individual bodies as needed.

## Reproduce the check

Run from the checkout root with Python 3.12. Choose a fresh output file and result directory outside the checkout. The first command downloads the [public archive](https://dl.fbaipublicfiles.com/glue/superglue/data/v2/BoolQ.zip). Skip it if you already have the verified validation file.

~~~console
python -I -X utf8 -B scripts/fetch_real.py --output ../boolq-validation.jsonl
python -I -X utf8 -B scripts/check_real.py --data ../boolq-validation.jsonl --output ../boolq-check-01
~~~

The offline check writes `acceptance.json`. Inspect `imported` and `verified` for 60 and `read_only_write_refused` for true. Retain the run and choose another directory next time. [GitHub Actions](../../.github/workflows/tests.yml) uses these entry points.

The [fetcher](../../scripts/fetch_real.py) pins the SHA-256 of `BoolQ/val.jsonl`. Among the 3,270 rows, eligible passages have at most 5,000 characters and printable questions up to 240 characters. Set aside the longest eligible passage in UTF-8 bytes. Take the first 59 other eligible rows in file order, then add the reserved passage to exercise paging. Keep raw questions, local stores and run logs outside the repository.

## Retrieve and verify one passage

Use PowerShell 7 in the checkout root after the check above. This example takes the first unmodified question from the public file. The CLI reads only the isolated validation store.

~~~powershell
$store = (Resolve-Path -LiteralPath '../boolq-check-01/data/personal-kb').Path
$source = Get-Content -LiteralPath '../boolq-validation.jsonl' -TotalCount 1 | ConvertFrom-Json
$query = @{q = $source.question} | ConvertTo-Json -Compress
$found = $query | python -I -X utf8 -B kb.py --root $store lookup | ConvertFrom-Json
if ($found.state -ne 'review' -or !$found.matches) { throw 'Inspect the lookup response' }
$hit = $found.matches[0]
$record = python -I -X utf8 -B kb.py --root $store selected $hit.id $hit.revision | ConvertFrom-Json
if ($record.state -ne 'review') { throw 'Inspect the selected revision' }
$found.matches.Count
$source.passage -ceq $record.body
~~~

The checked run returned **3** candidates and **True** for the case-sensitive passage comparison. This is a known-record lookup. The original question was stored as the title. See the [masked retrieval study](embeddings.md) for a harder test.

## Read a long passage

The sixtieth imported entry was the longest eligible passage. Its public BoolQ `idx` was 3154. A separate [CLI check](demo-results.json) of that entry returned `budget_blocked` with mode `selected-page`. Two page reads recovered **4,805 UTF-8 bytes**. The joined string matched the public passage with an ordinal comparison.

Use the same PowerShell session and store as above. The receipt contains the exact ID and revision for the record. Use the returned offsets rather than estimating them from the string length.

~~~powershell
$receipt = Get-Content -Raw -LiteralPath '../boolq-check-01/import-receipt.json' | ConvertFrom-Json
$long = $receipt.entries[59]
$view = python -I -B -X utf8 kb.py --root $store selected $long.id $long.revision | ConvertFrom-Json
if ($view.mode -ne 'selected-page') { throw 'Check the selected record' }
$offset = 0
$text = ''
$pages = 0
while ($null -ne $offset -and $pages -lt 6) {
    $part = python -I -B -X utf8 kb.py --root $store selected-page $long.id $long.revision $offset | ConvertFrom-Json
    if ($part.state -ne 'review' -or $part.offset -ne $offset) { throw 'Inspect the page' }
    $text += $part.body
    $offset = $part.next_offset
    $pages += 1
}
if ($null -ne $offset) { throw 'Read incomplete' }
$row = Get-Content -LiteralPath '../boolq-validation.jsonl' | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { $_.idx -eq 3154 }
$pages
[Text.Encoding]::UTF8.GetByteCount($text)
[string]::Equals($text, $row.passage, [StringComparison]::Ordinal)
~~~

Expected output for the pinned file is `2`, `4805`, then `True`. The six-page stop is a guard for this demonstration.
