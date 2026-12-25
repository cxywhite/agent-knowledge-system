# Import visibility, receipt verification, and reader preflight checks

Updated 2026-12-24. Covers Issues #5, #6, and #7.

## Previews and final receipts

Each row's `reading` field reflects what the reader can actually see. Previews and receipts use the same privacy filters.

| Field | What it counts |
| --- | --- |
| `evidence_count` | All references that pass filtering, including older references with no visibility flag |
| `evidence_pageable` | References explicitly marked for display that the reader can expand |
| `evidence_filtered` | References explicitly marked `agent_visible=true` that fail filtering |

When `evidence_filtered` exceeds zero, `warnings` includes `agent_visible_evidence_filtered`. Warnings omit the summaries. Even a slash in a unit of measure can trigger the filter. Check the preview warnings before deciding how to describe the sources.

## Verify a batch by its original ID

The local owner entry point provides `verify-import`. It reads one JSON object from standard input and checks the existing receipt without resubmitting the import. The routine reader entry point does not expose this command.

The general verification command is `kb.py --root STORE verify-import`. Use `kb.py --root STORE reader-health` for the general reader preflight check.

| Input field | Requirement or default |
| --- | --- |
| `change_id` | Required. Use the original ID. |
| `candidate_revision` | Defaults to `1` |
| `operation` | Defaults to `submit` |
| `space` | Defaults to `personal` |

Start with `offset=0` and omit `generation`. Each page defaults to 20 rows and allows at most 25. For subsequent pages, use the returned `next_offset` and keep the same `generation`. If any commit changes the generation, the command returns `generation_changed`. Restart verification. Never repeat the original import. Each page rechecks owner identity, current permissions, and the scope of the original receipt.

For the current page, `expected_bodies` can supply a `line` and `sha256` for each row. Line numbers start at 1. Compute the digest over the original UTF-8 bytes of the body. Preserve line endings, spaces, and Unicode exactly. The report contains only counts, affected line numbers, and predefined reasons. It excludes bodies, actual paths, and queries.

~~~text
Original ID
    |
    v
Check current authorization and generation
    |
    v
Read stored bodies
    |
    v
Check revisions, integrity, expected digests, evidence, and index
    |
    v
Return affected line numbers and the next page cursor
~~~

| Result | Meaning |
| --- | --- |
| `committed` | The original import has a receipt. |
| `current_revision` | Counts records whose imported revision remains the only current revision. |
| `body_integrity` | Stored object bytes match the verified record. |
| `expected_matched` | The body matches the caller's digest of the original text. |
| `expected_missing` | The caller supplied no digest for these rows. Do not report them as verified against the originals. |

Filtered evidence or incomplete indexing triggers `review_required`.

The verifier checks a two-second processing budget between rows, with a maximum of 25 rows per page. It waits up to ten seconds for the existing lock. The processing budget cannot interrupt snapshot verification or operating system I/O, so it sets no hard upper bound on how long the lock is held. On error, reconcile the original ID first. Do not retry the write.

## Reader preflight checks

The reader's `health` command takes no query. It checks the actual store binding, existing lock, committed snapshot, current read permissions, and index. It returns a predefined status, stage, check results, and next action. It returns no content or identity information. A `ready` result applies only to that check. Each read repeats verification.

The reader opens the existing `writer.lock` with a read-only handle and acquires the original exclusive lock. Owner writes use a read/write handle and the same exclusive lock. A read-only `Store` rejects attempts to append, write objects, or reserve capacity.

If the lock file is missing, the lock cannot be acquired, or the binding changes, the reader denies access. It never creates a lock, changes permissions, or proceeds without locking. `read_only_filesystem_supported` is `true` only when the current read-only lock check succeeds.

## Verification with real data

The new `scripts/check_real.py` runs in a fresh, isolated store with original questions and passages from the BoolQ validation set. It covers previews, imports, paged digest verification, full record reads and evidence pagination through the packaged reader, concurrent reads, and detection of a generation change after a subsequent real import. Keep the questions and passages unchanged. Retain source line numbers, digests, and actual results.

The download script `scripts/fetch_real.py` accepts only fixed public sources. It reads the designated validation member of the official SuperGLUE BoolQ ZIP archive, verifies the digest, and creates only new files. Never upload test copies or local output.

Historical synthetic cases remain as implementation records. This round and the default CI workflow skip them. Record each observed rejection, concurrency result, and pagination result. Unobserved cases such as permission revocation, timeouts, and identity changes remain within the scope of code review. Never present induced faults paired with real text as completed acceptance checks with real data.
