# Native lookup timing and independent reader acceptance

2026-12-29 · [Research collection](README.md) · [Exact observations](lookup-timing.json) · [Installed commands](../installed-capabilities.md)

The opt-in diagnostic preserved ordinary lookup results in all six same-store comparisons and all six independent user comparisons. An unaided ordinary Codex session completed the assigned import, reconciliation and reading tasks. These observations support enabling the diagnostic; they do not establish a speedup.

## Research question

Can the installed reader expose lookup phase costs while preserving results, and can an independent user complete byte-safe import, long-title discovery and original-operation reconciliation through normal entry points?

## Hypothesis and expected observation

Explicit timing should retain candidate order, identities, visibility and revisions. Sequential phase totals should equal the measured interval. Lock acquisition and held-lock snapshot validation should remain distinct. Ordinary lookup should not collect timing. The task succeeds when original bodies can be read back exactly and import receipts reconcile without repeat writes.

## Data and provenance

SuperGLUE BoolQ validation contains 3,270 public source rows. The retained JSONL has SHA-256 `0c86a5045886e5795fe9052003873f7d94b88ed3028a33007c51d99e44fd66d9`. Full regression selects zero-based rows 0–58 and 3154, preserving original questions and passages. The same-store comparison uses questions 0–2 after the native follow-up import, with 61 records. Independent import uses rows 0–4. See the [BoolQ source and acquisition record](boolq.md).

The other three records use verbatim bodies of project Issues [#25](https://github.com/cxywhite/agent-knowledge-system/issues/25), [#31](https://github.com/cxywhite/agent-knowledge-system/issues/31) and [#33](https://github.com/cxywhite/agent-knowledge-system/issues/33). Each display title is an unchanged 500-character window of its source body, starting at character offsets 434, 619 and 326 respectively. Title sizes are 948, 1,188 and 1,404 UTF-8 bytes. Source-body SHA-256 values are:

- #25: `a1924d8499057fd2f5f1a9eb36cd3231e5b6bfe5869c1d74a457e540e2f5343a`
- #31: `87cadd2f5ce03a163e716a7a5ec825cd5e237bdc2e2cb7bbe4911d6f1d6dfae4`
- #33: `ca8307597b43218bad37f3ea8ddbb0ca84f3da121fd27e9c7f511529e5652110`

The common query is the word “固定” already present in these sources. A separate malformed copy omits the second row's final JSON delimiter, solely to exercise native line reporting. Tests use isolated public-source stores. Personal stores, accounts, remote services and models are outside the test workload.

## Experimental design

The baseline is unmodified commit `bc1b9d8653097a2372242ec05791bfea8075db6a`. Candidate implementation is `e03ecc40d1584a4aba702dda3cc0904114fc0e2e`; the installed ZIP digest is `4e2bd737b01e96af20ea300b26702e42f8ea831a77fe69a77e4a8445ce56f785`. Source manifests were checked before execution. Observers drive native project and installed entry points; they do not supply replacement implementations. The baseline already contained the byte-transport, candidate-title and read-only status fixes; this batch adds their acceptance evidence and the timing feature.

Both implementations undergo 60-record regression in separate fresh stores. The old and new readers then query the same retained 61-record store, in baseline/candidate/diagnostic order, for three original questions twice. No cache clearing or randomization is used. A full candidate regression was still running on another isolated store during this comparison, so CPU and filesystem load are confounded with version and order.

A fresh ordinary Codex context receives only normal documentation, the frozen installation and a separate public-source task directory. It must discover commands, reconcile three preloaded records, read their full bodies, preview a malformed file, review and import five records once, verify both batches, and observe the query costs. No developer guidance is sent. The existing sandbox and strict task scope are user-approved; OS-level strong isolation is unverified. The independent session alternates ordinary/diagnostic order for six pairs before adding records.

## Experimental setup

Windows 11 build 10.0.26300, AMD64, Python 3.12.10, PowerShell 7.6.9; Python standard library with `-I -X utf8 -B`. Runtime processor metadata is AMD64 Family 25 Model 68 Stepping 1, AuthenticAMD. Storage hardware, exact CPU model and background process load were not inventoried. Each sample launches a new Python process. The reader response budget is 4,096 bytes; source metadata and permissions remain enforced.

Independent client metadata reports `gpt-6.3-astra` with `xhigh` effort, selected by the desktop default. Token usage, cached tokens and monetary cost were unavailable. The knowledge lookup itself starts no model.

## Procedure and metrics

Native import previews bind the exact request digest before apply. Original-operation status and `verify-import` check receipts and UTF-8 body digests. Native reader pages reconstruct full text. A Windows read-sharing handle on the isolated lock permits read-only opens while refusing writable opens; status and reader must work, while index and submit must refuse. No ACL or file attributes are changed.

External elapsed time surrounds process creation through stdout/stderr receipt and exit. Internal timings use sequential nonoverlapping `perf_counter_ns` intervals, in nanoseconds. `lock_acquire` includes path/identity checks, handle opening and waiting; `snapshot_validation` begins after acquisition. Interpreter work before the launcher timer, diagnostic serialization and stdout delivery are excluded. Stage medians are descriptive and must not be added to reconstruct a median total.

Normal-result equivalence removes only top-level `release` and `trial_id`, then compares canonical UTF-8 JSON with one terminal LF. Candidate order and every other field remain in the comparison. Diagnostic failure still reports its lookup failure state and a nonzero exit code. All first attempts are retained.

## Results

| Check | Baseline | Candidate |
| :--- | ---: | ---: |
| Imported and verified source records | 60/60 | 60/60 |
| Concurrent queries returning review | 60/60 | 60/60 |
| Pageable / filtered evidence references | 52 / 8 | 52 / 8 |
| Long-title identities retained | 3/3 | 3/3 |
| Original titles and full bodies preserved | 3/3 | 3/3 |
| Exact PowerShell byte-stream preview | Passed | Passed |
| Malformed copy reports line 2 | Passed | Passed |
| Read-only status; writes refused | Passed | Passed |

Both versions detected a real follow-up generation change. Mixed concurrent read/write observations were four `incomplete` and eight `review` for baseline, and twelve `review` for candidate. These are permitted timing-dependent states, not evidence of a concurrency improvement. Full body/evidence reading took 297.5484352 and 314.5185335 seconds respectively; this workflow aggregate is not a controlled benchmark.

The candidate's editing and maintenance regression also passed: 4- and 26-page metadata preparation, retained old revision and unmodified fields, wrong/missing digest refusal, stale revision/generation refusal, two real same-source relation migrations and 30 quarantine-store file checks. A separate real lock-contention run measured 477.586 ms in `lock_acquire`, with held snapshot validation separately reported. Invalid query diagnostics retained `invalid_query`.

| Same-store process comparison, six samples each | Median (ms) |
| :--- | ---: |
| Baseline ordinary lookup | 2212.71170 |
| Candidate ordinary lookup | 2284.57430 |
| Candidate diagnostic lookup | 2273.17640 |
| Paired candidate minus baseline | +22.43755 |
| Paired diagnostic minus candidate | −34.47200 |

Candidate diagnostic stage medians were snapshot validation 1590.02960 ms, reader loading 334.02350 ms, lock acquisition 26.16245 ms and ranking 2.78130 ms. All six comparisons preserved stable output exactly; the store remained unchanged. Negative differences reflect these uncontrolled observations and do not represent negative instrumentation cost.

The independent user made 49 native calls, including 33 business calls and one expected failed preview. Five records were committed once, original-operation status matched the commit, and all eight bodies matched their inputs: 10,584 UTF-8 bytes in total. Three long-title candidates remained accessible and complete original titles were recovered. Six ordinary/diagnostic pairs matched exactly. The frozen program, inputs and task materials remained unchanged; developer follow-up status and verification confirmed the current isolated store.

| Independent query on three records, six samples each | Median (ms) |
| :--- | ---: |
| Ordinary end-to-end | 742.12830 |
| Diagnostic end-to-end | 794.48580 |
| Paired diagnostic minus ordinary | +34.19270 |
| Lock acquisition | 27.55730 |
| Held snapshot validation | 142.03390 |

Across independent diagnostic intervals, reader loading accounted for 46.47% of internal elapsed time, snapshot validation for 20.62%, and launcher setup for 13.13%. The paired process difference ranged from −20.8086 to +100.9789 ms. All per-run values and stage observations are retained in [lookup-timing.json](lookup-timing.json).

## Interpretation

The diagnostic makes loading and validation costs visible without changing the search result. The larger store spent most observed time validating its snapshot; the independent three-record store spent most loading the reader. This justifies observing the relevant deployment before choosing an optimization. It does not justify skipping freshness or permission checks.

The independent user completed the task using ordinary docs and schema. First-use friction concerned `selected` as a mode versus `read` as a command, a final page's `complete=false`, and both trial metadata fields being outside the diagnostic digest. The command guide now states those conventions explicitly. This is a documentation clarification after successful unaided acceptance; the frozen executable and its digest are unchanged.

## Failure cases and boundaries

The first baseline observation script mistakenly parsed a trailing blank PowerShell display line. The native preview had succeeded; only the observation parser was corrected, and the failed directory was retained. During developer review of independent receipts, an initial assertion expected the pre-import searchable generation. Native status correctly reported the generation advanced by the later authorized import. Read-only comparison confirmed that this was the sole difference; the observer was corrected without repeating any write.

The malformed input's line-2 failure and invalid-query diagnostic are retained. No causal timing improvement or isolated instrumentation CPU overhead is established: caches, order and background activity are uncontrolled. The independent user did not create lock contention or expand individual evidence references. Three 500-character mixed Chinese titles were tested; three pure 500-Han-character titles were not. Permission revocation, identity drift, all ACL combinations, process interruption and multiple concurrent writers remain untested. OS-level strong session isolation and complete filesystem auditing remain unverified.

## Reproduction and sources

Use [CONTRIBUTING](../../CONTRIBUTING.md) for the pinned real-data setup and a fresh output directory for every run. Freeze and verify the baseline commit before building its entry point. From the relevant checkout, use these native observation commands with authorized source paths and new output directories outside the repository:

```text
python -I -X utf8 -B scripts/check_real.py --data SOURCE --output NEW_DIRECTORY
python -I -X utf8 -B scripts/check_reader_batch_real.py --data SOURCE --issues RETAINED_PUBLIC_ISSUES --output NEW_BATCH_DIRECTORY --timing
python -I -X utf8 -B scripts/check_lookup_timing_real.py --data SOURCE --baseline BASELINE_READER --candidate NEW_READER_DIRECTORY --output NEW_TIMING_DIRECTORY
```

`BASELINE_READER` is the fixed reader file from the completed baseline real-data run; the candidate is a new `local-daily-vN` sibling directory. Run the first command from each frozen checkout, and omit `--timing` for the baseline batch. Do not mix a replacement implementation into baseline results.

The independent task is intentionally performed through installed `version`, `capabilities`, `schema`, `health`, lookup, reading, status, import and verification commands. Full original receipts, first-use observations and deployment evidence are retained locally; only reviewed numeric observations and source identifiers are published here. Deployment preserves previous installations and the bound store; it is separate from isolated regression.
