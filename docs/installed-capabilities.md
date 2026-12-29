# Check the capabilities of an installed entry point

Updated 2026-12-24 in response to user feedback on Issues #8, #6, and #7.

Start with the fixed entry point specified in the current guide.

| Command | Information returned |
| --- | --- |
| `version` | Release ID, digest, role, and protocol version of the installed package |
| `capabilities` | Commands, budgets, and input methods available to this role |
| `schema COMMAND` | Machine-readable input format and invocation template for one command |
| `health` | Runtime checks for read access to the current store, available only through the reader entry point |
| `lookup-timing` | Opt-in phase timings for the normal lookup, when listed by the assigned reader; uses the same query JSON on stdin |

The first three commands verify the entry point and immutable package before returning static information. They never access the personal store, lock file, or feedback directory, create files, or use the network. The installed package may differ from the current source tree. Use the values returned by the installed entry point. Static responses set `runtime_access` to `not_checked`. File permissions remain unchecked.

## Select a command and prepare its input

Each role lists only its own commands. The standard reader cannot import or revise records or maintain the index. The owner can inspect the formats for `import-jsonl`, `verify-import`, and other owner commands. Complex metadata appears on separate `schema` pages to avoid returning the entire specification on every call.

Select a command from the capability list returned by `capabilities`. Request its `schema` as needed. Replace all template placeholders with real inputs authorized for this task. Never submit placeholders as experimental data.

For `lookup`, invoke the installed entry point with no command-line arguments and supply JSON on standard input. The command name is a descriptive label. Do not infer extra arguments from it. Use the field descriptions to construct the input. The parser still checks current permissions, revisions, relationships, duplicate records, and semantic constraints.

On the fixed reader, the `selected` reading mode uses the `read ID REVISION`
command. Use `selected-page ID REVISION OFFSET` for paged bodies and follow
`next_offset` until null. A final page can still have `complete=false` because it
contains only part of the body; verify the joined text against `total_chars`.

## Troubleshooting

For a slow lookup, check whether the assigned reader lists `lookup-timing`, then
read its schema. This command performs the same native lookup and returns timings,
the result state, candidate count and a digest of the ordinary response before
optional trial identifiers. It returns no query text, titles, bodies, account IDs
or paths, writes no diagnostic log and starts no model or network service. Use the
normal lookup to obtain candidates. A `measured` response is an observation;
`lookup_state` and the exit code still determine whether the lookup succeeded.

To compare `normal_result_sha256`, remove both top-level `release` and `trial_id`
from a copy of the ordinary response. Serialize it with
`json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n'`
and encode as UTF-8. Both the digest and `normal_response_bytes` cover these exact
bytes, including the final LF. This clarification follows an unaided reader's
first comparison, which initially removed only `trial_id`.

`stages` contains sequential, nonoverlapping `perf_counter_ns` intervals in
nanoseconds. Their sum is `measured_total`; do not add that total again. The fixed
reader launcher measures setup, package verification, catalog loading, store
binding and reader loading. The native query then measures input and query
validation, store opening, lock acquisition, snapshot validation, authorization,
index reading, ranking, candidate projection, lock release and response encoding.
`lock_acquire` includes the lock path/identity checks, handle opening and actual
lock wait. `snapshot_validation` starts after acquisition. These are separate
intervals, so snapshot work is not reported as lock waiting.

The final `diagnostic_summary` interval includes hashing and summarizing the
ordinary response. On a failed lookup it also includes error unwinding after the
last completed checkpoint; missing stages were not observed to complete.
Interpreter startup before the launcher's timer, diagnostic serialization and
stdout delivery are excluded. Measure process creation through response receipt
externally for end-to-end cost. Compare normal and diagnostic invocations on the
same authorized, isolated real-data store, retain per-run values and report
instrumentation overhead and cache conditions separately. The command is disabled
unless explicitly invoked; it does not change ranking or bypass store checks.

Timing observations do not establish a speedup or explain another machine's
latency. Preserve failed samples, use the original operation ID after uncertain
writes, and retain the same role and entry point after a refusal.

| Symptom | Action |
| --- | --- |
| Unsupported command | Check `capabilities` on the same entry point. Do not inspect the ZIP source, guess fields, or switch roles automatically. |
| Invalid format | Check `schema` for the same command. Correct the input within the original task scope. |
| Static queries succeed but `health` fails | Use the failure stage to check identity, permissions, the lock, or the index. Do not broaden permissions. |
| Maintenance command `diagnose` reports denied lock access | Investigate in an authorized maintenance context. Check the read-only reader independently. |
| Import outcome unknown | Reconcile the result using the original operation ID. Use `verify-import` to compare digests of the original UTF-8 bodies. Do not resubmit. |

A follow-up on Issue #6 described reading back 8 real records individually. This experience supports the request for batch digest verification. The deployed `verify-import` reports only counts and rows with exceptions. Individual reads remain available for investigation.

A follow-up on Issue #7 reported different results from the maintenance command `diagnose` across execution contexts. The reader still requires separate acceptance checks in a read-only sandbox. The runtime evidence identifies the role for each check.

## Acceptance procedure

Query the version, capabilities, and schemas of each reader, owner, and feedback package built for this round. Monitor file, directory, network, and write operations. Static queries must leave the bound store and feedback directory untouched.

Then verify the operational commands using original questions and passages from the public BoolQ dataset and actual import receipts. Retain all original materials and results. Do not use synthetic questions to fill gaps in coverage.
