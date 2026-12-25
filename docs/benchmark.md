# Daily release and retrieval cost baseline

Recorded 2026-12-22 · Phases 1 and 2 of the [development roadmap](development-roadmap.md)

## Reproducible comparison

This historical example uses a synthetic corpus with 8 questions each in the development and holdout sets. The PowerShell commands assume the repository root as the working directory. Each benchmark command runs only the specified split and returns one line of JSON.

~~~powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$sample = Get-Content -Raw -Encoding utf8 -LiteralPath examples/benchmark.json
$sample | python -I -X utf8 -B scripts/benchmark.py dev lexical
$sample | python -I -X utf8 -B scripts/benchmark.py holdout lexical
$sample | python -I -X utf8 -B scripts/benchmark.py holdout experimental
~~~

Freeze the version, question set digest, expected answers, strategy, and candidate limit before evaluating the holdout set. Report independent questions separately from aliases registered at ingestion. The original protocol recommends freezing entries first and having an agent that has never seen them write questions from scenarios. Record whether question writers and archivists saw each other's material. Recheck any changes made after seeing the holdout set on a fresh set of questions.

### Fixture format

The [synthetic example](../examples/benchmark.json) defines the format. Standard input accepts UTF-8 `kb-benchmark/1` data up to 2 MiB, 1000 documents, and 2000 questions. Supply only separately authorized, de-identified test copies. Assign independent IDs and use a nonidentifying `case_id`. The program never connects to a live knowledge base.

| Object | Fields and constraints |
| --- | --- |
| `documents` | Supply `id`, `title`, `body`, `aliases`, `tags`, `state`, `project`, `source`, `split`, and `revision`. Valid states are `active`, `denied`, `stale`, and `disputed`. To compute `revision`, omit that field, encode the object with `storage.safeio.canonical`, and take its SHA-256 digest. |
| `cases` | Supply `case_id`, `project`, `source`, `split`, `kind`, `q`, `hints`, `must`, and `expected`. Valid values for `kind` are `alias`, `paraphrase`, `technical`, `negation`, `no_answer`, `stale`, and `denied`. Set `expected` to an object containing the `id` and `revision` of a valid document in the same split. Use `null` when no answer applies. |
| Splits | Assign each project or source exclusively to `dev` or `holdout`. All documents in the selected split compete for the top three positions. Keep easily confused neighboring topics together. A question has no answer if the current view cannot support the conclusion. |
| `usage` | Optional. Match `split` and `strategy` to the run. Set `kind` to `synthetic` or `observed`. Include only authorized count records for `tasks` and `calls`. |

The `kb-results/1` output includes `fixture_sha256`, computed over canonical JSON excluding `usage`. Retain the software version, machine configuration, original fixture digest, warmup status, and repetition count. The `build_ns` field measures only index construction. The `latency_ms` field reports P50 and P95 for in-memory lookups, including failed attempts. Avoid capacity estimates based on a single small run.

### Interpreting retrieval results

- `initial` uses the original question alone. `supplemented` adds preregistered `hints` and `must` terms. Omit one field at a time on the same questions to isolate gains and misses. Put related terms in `hints`. Reserve `must` for literal constraints an answer must satisfy. Preserve user constraints even when retrieval fails.
- `top1` and `top3` count questions where both ID and revision match within the cutoff. Use `evaluable_positives` as the denominator. Inspect gains and losses separately in `paired`. Suppose four positive cases yield first place, third place, a miss, and an unevaluable result. Report a top-three hit rate of 2/3 and 1 unevaluable case.
- `negative_hits` counts no-answer questions that return a valid candidate. Use `evaluable_negatives` as the denominator. `negative_with_matches` also includes blocked leads. `abstentions` counts all evaluable questions with no valid candidate, including positives. Report errors and unavailable results separately under `unevaluable`.
- Retrieval provides leads only. For a numerical answer, verify the metric, unit, sample, and conditions. For a deployment claim, find evidence of deployment. If only a design document is available, report insufficient evidence. Assess the correctness of adoption and abstention separately at the task level.

### Mean tokens per accepted task

Record `task_id`, `accepted`, and `expected_calls` once per task. Record `call_id`, `task_id`, `model`, `input_tokens`, `output_tokens`, and `cached_tokens` once per independent model request. Input counts already include cache hits. Never add turn, session, or dashboard totals to request counts.

~~~text
All attributed input and output tokens, including failures, retries, and follow-up searches
──────────────────────────────────────────────────────────────────────────────────────────
                              Number of distinct accepted tasks
~~~

If two accepted tasks use 10 and 20 tokens and a failed task uses 6, the mean is 18. This synthetic example checks only the formula. Divide each model's known usage by the same denominator. Key the result by the SHA-256 digest of the model label.

Deduplicate IDs and report conflicts separately. Report explicitly unattributed requests separately and exclude them from the numerator. The overall mean is `null` for unknown tasks, missing counts, mismatched call counts, conflicts, or zero accepted tasks. Without count data, `usage` is `null`.

## Installation and rollback

A trusted maintainer passes the reviewed `src` tree, a new program directory, and a fixed manifest mapping relative module names to SHA-256 digests to [build_daily.build](../scripts/build_daily.py). First create a demo store at `data/personal-kb` under the same parent as the program directory in an isolated environment. Verify that each version can read the other's data and check the receipts. The package binds the absolute entry point path, the storage directory identity, and the archive digest. Retain `release.json` and the independently verified digest. A trusted local owner controls both the client and the installation directory.

- `personal.py` accepts queries on standard input. `read ID REVISION` returns only the restricted view. If the result is `budget_blocked` and pagination is permitted, start with `selected-page ID REVISION 0`. The command `evidence ID REVISION 1` expands only explicitly authorized summaries.
- Reserve `manage.py` for the owner. Check the lock with `diagnose`, then check the store with `status`. The command `import-jsonl --change-id BATCH --candidate-revision REV` validates standard input before import. After confirmation, repeat it with the same identifiers and content, appending `--apply`. See [import limits](owner-import.md).
- Maintain a single writer across both versions. If the receipt status is unknown, pause writes and reconcile with `manage.py status submit BATCH REV`. Check the index and new records. Roll back only by switching to a program entry point verified for compatibility. Retain the current store and every new record. Verify permissions separately for shared retrieval and access to originals.
