# Local feedback provenance and semantic retrieval comparison

## Recording feedback

For each trial task, provide one [feedback card](retrieval-trial.md) when the task ends. If local recording tools are available, the caller adds a `trace`. Avoid asking the model to regenerate metadata every turn. Older cards still count toward the aggregate. The current tool reads cards supplied by the caller. It neither collects conversations nor writes cards to disk automatically. For long-term traceability, keep the original card and receipt in the authorized trial records on the same node. An aggregate alone cannot reconstruct individual feedback.

The [synthetic trace cards](../examples/trial-traced.jsonl) illustrate the format. Each line of `survey` input may include a `trace`. In `replay`, place the same structure alongside `request` and `expected`. Never include real paths, addresses, accounts, credentials, or session IDs. If the source is unknown, leave it unknown even when the execution node is known.

| Field | Requirements |
| --- | --- |
| `schema`, `event_id` | Use `trial-trace/1`. Assign each new feedback event a distinct UUIDv4. Retain the original ID for the same event. The tool rejects duplicates within a batch. |
| `occurred_at`, `processed_at` | Record the event time in UTC with a trailing `Z`. The aggregator records the processing time in the receipt. |
| `agent`, `client`, `model` | Use `agent-` followed by eight random lowercase hexadecimal digits. Keep the alias stable throughout a trial. Set `client` to `codex`, `dsh`, or `other`. Use the confirmed lowercase model name or `null` if unknown or unsupported by the validator. Treat identity as self-reported. |
| `origin`, `run` | `origin` identifies the knowledge source and `run` identifies the execution environment. Each contains `node`, `container`, and `project`. Form each alias from its field name, a hyphen, and two to eight lowercase letters. Use `null` for unknown or inapplicable values. Maintain alias mappings only in a trusted local environment. |
| `valid_from`, `valid_until` | A fact is valid from the start time, inclusive, until the end time, exclusive. Use UTC or `null` for unknown times. The store's revision history records archive and update times separately. File modification times provide clues to provenance only. |
| `strategy` | Use `lexical`, `cautious`, `semantic`, `hybrid`, or `unknown` to describe the actual run. This field cannot load a model or change the strategy. |

~~~powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Get-Content -LiteralPath examples/trial-traced.jsonl -Encoding utf8 | python -I -X utf8 -B scripts/trial.py survey
~~~

The aggregate returns only counts, the basis for identity claims, processing time, and a digest of the normalized batch. Use the digest to check that two batches have the same input. It cannot verify identity. Deduplicate events by local event ID before combining batches. Queries, permissions, scoring, and decisions to use a result are independent of self-reported identity. For standalone regression cases, keep the currently expected revision with the original question. If nothing matches, all source aliases may be null.

## Sharing preferences

~~~text
User confirms long-term scope → Keep one short, versioned preference → Read it as needed
Project rules and explicit requests → Check scope first → Apply to the current task
Temporary correction → Apply this turn → Update long-term preferences only after confirmation
~~~

Apply each preference when the task calls for it. For example, lead a report with supported conclusions. When retrieval yields insufficient evidence, list leads separately. If context compaction omits a needed preference, reread the current version from its designated location. Keep only the preference and essential examples. Avoid replaying old conversations. Verify scope and version before sharing with other nodes. Never propagate a private store automatically.

## Next comparison of local semantic retrieval

Prepare a common evaluation while independent agents draft questions. The first round will test whether local semantic retrieval on a CPU reduces additional model calls. Record the current lexical baseline first, then select a local model in an approved isolated environment. Report external API usage and local resource consumption in separate columns.

| Strategy | Input and objective |
| --- | --- |
| Text only | Use the original redacted question to establish a baseline for natural phrasing. |
| Text with added terms | Have the current agent supply terms during the task and compare the extra prompt length. |
| Local semantic retrieval | Keep the original question and check matches across conversational paraphrases and different vocabularies. |
| Hybrid retrieval | Combine semantic retrieval with ranking by exact terms. Retain checks for versions, required conditions, and permissions. |

For each question, hold the authorized scope, corpus revision, model version, candidate limit, and context budget constant. Group results by client and model. Record cold-start time, warm latency, model weight size, index growth, resident memory, and CPU time. Count false recommendations on unanswerable questions, missed results, confirmed uses, follow-up questions, and retries separately.

**External API tokens per completed task** = actual input and output tokens across all attempts in the batch ÷ distinct tasks with evidence of completion.

Include failures and retries in the numerator. Count each successful task once. If input usage already includes cached tokens, report them separately without adding them again. Report coverage separately when usage data is missing. Omit the mean if the denominator is zero. Record API call counts as well to distinguish fewer calls from shorter contexts. Compare token and resource use first, without applying unit prices.

Check permissions and false recommendations before comparing cost per completed task. If a semantic model eliminates the benefit of adding terms, that branch can skip the step. This stage covers comparison planning only. It does not automatically install weights, use GPU resources, or call external services.
