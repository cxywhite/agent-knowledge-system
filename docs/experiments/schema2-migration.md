# Schema-2 migration and quarantine verification

2026-12-29 · [Research collection](README.md) · [Exact observations](schema2-migration.json) · [Maintenance guide](../owner-import.md)

The final native migration accepted and read back 1,000 original public passages, rejected larger batches consistently, and preserved the tested internal and external relationships. Independent usage exposed a missing way to verify a restored quarantine. The final candidate adds that read-only command and retains the first unsuccessful acceptance run.

## Research question

Can the official migration entry validate and commit the same bounded input, preserve relationships and original text, reconcile the original operation, and leave a restored quarantine independently verifiable without activating it?

## Hypothesis and expected observation

One thousand records should migrate atomically; 1,001, 2,000 and 2,001 should return the same early limit error. Valid internal relationships should resolve through stable mappings, while missing external targets and self-reference should be rejected before write. A preview should leave the store unchanged, and a commit should bind the converted request that was reviewed. After recovery, a new read-only invocation should verify the copied bytes and restore notice without establishing current trust.

## Data and provenance

The retained public SuperGLUE BoolQ validation JSONL contains 3,270 rows and has SHA-256 `0c86a5045886e5795fe9052003873f7d94b88ed3028a33007c51d99e44fd66d9`. Boundary inputs use the first 1,000, 1,001, 2,000 and 2,001 rows. The relationship pair uses rows 8 and 902: two different original questions sharing exactly the same original passage. See [BoolQ acquisition and provenance](boolq.md).

Other inputs preserve the complete bodies of public Issues [#9](https://github.com/cxywhite/agent-knowledge-system/issues/9), [#37](https://github.com/cxywhite/agent-knowledge-system/issues/37), [#40](https://github.com/cxywhite/agent-knowledge-system/issues/40), [#41](https://github.com/cxywhite/agent-knowledge-system/issues/41) and [#42](https://github.com/cxywhite/agent-knowledge-system/issues/42). Issue 37 explicitly relates to 9; Issue 42 replaces the two earlier UI requests. Their source digests are in the [observations](schema2-migration.json).

Bodies and questions remain verbatim. Summaries are the first 240 source characters. A schema-2 wrapper, stable legacy IDs and those source-backed relationships are added to exercise migration; these are not claims that the public sources originally used this storage format. A self-reference copy is explicitly labeled malformed metadata. Recovery rejection controls are new copies of genuine output with a missing notice, wrong notice, changed object byte or extra inventory file. No original is changed or removed.

## Experimental design

The reported original version is `abedbfa67c15be63890505130c460f3de0670672`. The current baseline is `749fd4c8455e2dd3ba069d07fcc7c6aa4d4dd324`. Both are retained Git archive copies with unchanged native code. The limit and relationship fixes had already entered main in `f10c4d847d36ed4664b347ba26a5487e8bebbf0f`; this batch supplies full boundary reproduction, expanded acceptance, and the new reviewed preview.

The first candidate is `3129d6037f809503d1d1da3b12ceb00e3a670b40`. Its ordinary user run preserved the seven migrated records but could not independently verify the quarantine through normal documented commands. The final candidate is `aec639626909c8f96aa4f35b4dd7c333915c400d`, package SHA-256 `64db7320fdf0bb22905c88599c6abe774ae0e9abdcbf9b4566a0772364fbedff`. It adds `verify-restored` and explains the recovery layout. Both candidates and their complete observations remain retained locally.

The historical and final candidate migration studies invoke each checkout's original `kb.py`; the observer only records inputs, outputs, process duration and file digests. No extracted backend or replacement implementation is used. The current baseline and final candidate separately run the original 60-record regression entry. Full candidate workflow, editing and migration checks are repeated after the quarantine change. Parallel regressions share CPU and I/O, so timing differences cannot establish performance effects.

Three fresh ordinary Codex sessions receive the same task goals, public input copies and ordinary documentation, each with its own empty initialized store. They do not inherit development history or see source code, regression assertions, prior user evidence or tailored recovery commands. The second and third receive the updated normal guide and frozen final candidate. The second stops on a client quota error before migration submission; its exact initialized store and empty output areas are independently confirmed. The third uses the previously working ordinary model. First-run failure and the environment-blocked run are retained. Existing sandbox and strict task scope are user-approved; OS-level strong isolation is unverified.

## Experimental setup

Windows 11 build 10.0.26300, AMD64, Python 3.12.10 and the standard library, with `-I -X utf8 -B`. Each native invocation launches a new Python process. Fixed namespace is `public-source-migration`, destination project `public-sources`, and candidate revision `1`. Store creation uses project defaults. Reader responses use the existing 4,096-byte budget. The native test workload makes no model calls and uses no account, remote node or personal store; ordinary Codex sessions perform the separate user acceptance below.

The explicit maintenance installation freezes the original `kb.py` and all 120 modules byte for byte, preserving normal CLI arguments. It is distinct from the fixed-store daily reader and owner roles. The first ordinary session used the desktop default gpt-6-astra; the second default was gpt-6.3-astra and stopped on quota. The third uses gpt-6-astra. Token counts, cache hits and monetary costs are unavailable. These usage outcomes are not a controlled model or performance comparison. Exact CPU model, storage hardware and background load were not inventoried.

## Procedure and metrics

For each batch, initialize a new isolated store and record its file set and hashes. Where available, invoke migration preview, review its converted request digest, commit once, query the original operation, and repeat an acknowledged unchanged operation to verify idempotence. Native `export-tree` returns the records for full body and legacy-metadata comparison. Relationship checks compare the stored targets with the returned legacy-to-new mapping.

A Windows read-sharing handle permits read-only preview while refusing a writable lock open. No ACL or attribute changes are made. Wrong digest, changed relationship payload and mixed preview/review options must fail without store changes. File-level equality before and after is the no-write observation; it is not a complete system-call audit.

Independent usage imports one target, one externally related Issue, and five linked public notes. It verifies original operation receipts, exact bodies and source metadata, tests 1,001 rows only by preview, exports one recovery package and restores once into a new target. Quarantine verification checks manifest inventory, every declared file hash, checkpoint closure and the restore notice. It reports `activated=false` and `writes=0`. The release reviewer separately checks returned outputs and source digests, then reconciles the isolated store through native read-only calls.

Counts of records, native invocations, reader pages and files use separate denominators. Recovery package counts include the manifest; restored-copy counts additionally include the notice. External timings include process startup and output capture. Observation overhead is not separately isolated and no speedup is inferred.

## Results

| Migration input | Reported original | Final candidate preview | Final candidate commit |
| :--- | :--- | :--- | :--- |
| 1,000 real records | Saved; all 1,000 bodies read back | Preview, unchanged store | Saved; all 1,000 bodies read back |
| 1,001 real records | `invalid_batch` | `batch_limit` | `batch_limit` |
| 2,000 real records | `invalid_batch` | `batch_limit` | `batch_limit` |
| 2,001 real records | `integrity_error` | `batch_limit` | `batch_limit` |
| One-way internal relation | `invalid_id` | Accepted | Two records, relation preserved |
| Bidirectional internal relation | `invalid_id` | Accepted | Two records, both directions preserved |
| Replacement hints | `invalid_id` | Accepted | Three records, both hints preserved |
| Existing external target | Preserved | Accepted | Preserved |
| Missing external target | `invalid_relation` | `invalid_relation` | `invalid_relation` |
| Self-reference variant | `invalid_id` | `invalid_relation` | `invalid_relation` |

The historical observer made 27 native calls; the final migration observer made 50. All source files remained unchanged. Preview and rejection file changes were zero. Known-success repetition returned the same receipt without new files. Wrong review digest and changed relationship payload returned `review_digest_mismatch`; combined preview/review flags returned `invalid_arguments`. Read-sharing preview succeeded while commit returned `lock_access_denied`.

| Full real-data regression | Current baseline | Final candidate |
| :--- | ---: | ---: |
| Imported and verified records | 60/60 | 60/60 |
| Concurrent queries returning review | 60/60 | 60/60 |
| Pageable / filtered evidence references | 52 / 8 | 52 / 8 |
| Body and evidence reading, seconds | 361.0610544 | 389.579665199999 |

Both versions detected a real follow-up generation change, refused a read-only write and returned ready health. Mixed read/write states are timing-dependent and are retained in the observation table. Candidate editing passed 4- and 26-page metadata preparation, old-revision preservation and wrong/missing digest, stale revision and stale generation rejection. The workflow preserved two real linked records and verified 30 store files in a quarantine through the new native entry.

The quarantine-specific check verified a valid retained copy with 32 total files and made five expected refusals: ordinary package verification of a quarantine, missing notice, wrong notice, changed object and extra file. Verification changed no source files. These are small integrity controls, not maximum-capacity recovery tests.

The final ordinary session retained 83 native invocation receipts. It submitted exactly three reviewed migrations, reconciled the original IDs and read all 7 bodies (22274 UTF-8 bytes). The fixed reader reconstructed all 7 records, using 20 pages for the five long Issue bodies. The release reviewer separately verified exact source bodies, legacy metadata, mappings, relationship targets, copied recovery files and six current-store read-only reconciliations.

The first run used 75 business calls and 89 native calls including discovery; it remained partial because the quarantine could not be independently checked through the available interface. The second run stopped on a client quota error with the initialized store unchanged and no output artifacts. The final run discovered the new command from normal documentation and verified the quarantine without developer guidance or activation. All three issued tasks and their results are retained.

## Interpretation

The migration behavior now has a single explicit boundary and a reviewable path that shares metadata, scope and relationship validation with submission. Stable ID mapping preserves the tested internal relations, while external targets remain subject to current destination visibility. Review binds the converted payload, not future destination capacity; commit still checks the then-current destination.

The first user run demonstrated why developer byte checks alone were insufficient. Recovery already copied valid bytes, but an ordinary user had no clear native way to check the quarantined result without treating its wrapper as a store. `verify-restored` closes that inspection gap without changing restoration layout or adopting historical trust. The release decision uses final regression, fresh independent use and installation readback as separate evidence.

## Failure cases and boundaries

Five Issue evidence summaries remained filtered in the final independent store. All three verify-import batches returned review_required because of visible_evidence_filtered, while all seven body hashes and original source metadata matched. The two BoolQ references were pageable but shared one source. No summary, visibility flag or filter was changed to remove the warning.

The first run queried recovery wrappers as store roots and then tried ordinary package verification on a quarantine containing restore.json. These returned missing_object and unrecognized store file; the original package and store remained valid. The final candidate supplies a separate native quarantine verifier rather than asking users to remove the notice.

In the final run, an initial evidence-file write required the existing environment approval path. A numeric candidate revision caused invalid_request_id in read-only verification; the user corrected it to the documented string and retained the failed receipts without repeating migration. Long reader responses used normal paging. OS-level strong isolation, token usage and observer overhead were not established.

The first candidate's independent run remains partial. No test involved production migration, revocation, all ACL combinations, process interruption or maximum default recovery capacity. Issues #28 and #29 remain outside the completed scope. Replacement IDs are relationship hints and do not themselves close Issues or change record lifecycle. Empty migration retains its existing empty-source behavior. Preview is not a guarantee of future capacity or permissions.

Local activation uses new reader v9, owner v7 and explicit maintenance v1 directories. Old installations and store identity remain preserved. Static checks cover reader, feedback, owner and Issue roles from two working directories; maintenance capabilities and help are separately checked. Authorized production `health` and `status` are observed read-only after acceptance, with zero Python audit write, network or child-process events. Those deployment checks are separate from the isolated test workload.

## Reproduction and sources

Use authorized retained public inputs outside the checkout and fresh output paths. The [migration observer](../../scripts/check_migration_real.py) expects a pinned schema-2 provenance manifest covering the boundary and relationship cases above. The final source tree provides the unchanged official entry used by each observation.

~~~text
python -I -X utf8 -B scripts/check_real.py --data BOOLQ_JSONL --output NEW_FULL_DIRECTORY
python -I -X utf8 -B scripts/check_migration_real.py --checkout FROZEN_CHECKOUT --sources SCHEMA2_SOURCES --output NEW_MIGRATION_DIRECTORY
python -I -X utf8 -B scripts/check_workflows_real.py --data BOOLQ_JSONL --output NEW_WORKFLOW_DIRECTORY
python -I -X utf8 -B scripts/check_edit_real.py --data BOOLQ_JSONL --output NEW_EDIT_DIRECTORY
python -I -X utf8 -B scripts/check_restored_real.py --restored REAL_QUARANTINE_TARGET --output NEW_OBSERVATION_DIRECTORY
~~~

Add `--historical` only for the migration observer of the reported original version. Preserve failures, originals and every output directory. [Independent acceptance](../independent-codex-acceptance.md), [role permissions](../acceptance-permissions.md) and the [maintenance guide](../owner-import.md) specify the separate user run. Published data contains reviewed aggregates and evidence digests; local bindings, raw logs, public-input copies and session identifiers remain local.
