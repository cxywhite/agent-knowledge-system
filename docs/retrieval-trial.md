# Agent retrieval trial and feedback

## During a task

1. Search only within the authorized scope. Write a short question in `q` that preserves the user's symptoms and key constraints. Add up to four `hints` about the subject and observations from the current task. Reserve `must` for confirmed requirements. Never read the answer before writing a test question.
2. By default, new tasks inherit no hints from previous sessions. When continuing the same task in the same project, reuse verified terms. Check ambiguous terms in the current context and never carry them across projects. Agents may choose different terms. All must follow the [query protocol](agents.md). Use no extra model turn to generate a query.
3. Treat candidates only as leads. Check the version, conditions, source, and actual effect on the task. For a weak match, try one rephrased query. If evidence is still missing, report “I found insufficient evidence within the authorized scope of this search.” Distinguish incomplete indexing, insufficient permissions, and conflicting evidence.
4. Submit feedback only if participating in the trial, once at task completion. Use `unverified` for read-only browsing or an untracked outcome. Never count opening a document, reading a candidate, or a favorable agent rating as automatic task success.

### Feedback card

During the trial, the caller may attach [event provenance, model, time, and environment code](trace.md). The next comparison prioritizes the effect of local semantic retrieval on external API calls and tokens per accepted task.

Leave one line in the authorized local trial record or the current reply. Count one card per task. For multi-agent work, deduplicate at the parent task. Omit session IDs, original questions, document text, paths, and logs. Never open a GitHub issue automatically. The rating records the agent's self-assessment. Keep it separate from user ratings.

~~~json
{"client":"dsh","rating":2,"outcome":"unused","issue":"noise","suggest":"filter"}
~~~

| Field | Values |
| --- | --- |
| `client` | `codex`, `dsh`, `other` |
| `rating` | 1 seriously misleading, 2 unhelpful, 3 a lead requiring extensive checks, 4 usable with minor additions, 5 solved the problem directly |
| `outcome` | `used` adopted, `partial` partly adopted, `unused` confirmed unhelpful, `unverified` outcome unknown |
| `issue` | `none`, `miss` missed result, `noise` distraction, `ranking` ordering, `outdated` obsolete content, `conflict` contradictory evidence, `cost` resource cost, `scope` scope mismatch |
| `suggest` | `none`, `alias` add an alias, `filter` filter results, `rerank` reorder, `revise` revise, `split` split, `merge` merge, `shorten` condense, `review` verify |

For significant problems, write a separate de-identified issue report. Keep it apart from automated statistics. Routine positive feedback needs no detailed report. The following example uses fictional data.

> **Title** A maintenance interval was used to select a disinfectant.
>
> **Reproduction** Ask which disinfectant to use when the water tank records cover only maintenance intervals and filter life.
>
> **Observed and expected behavior** The candidate matched the topic but failed to answer the question. The system should flag insufficient evidence.
>
> **Impact and recommendation** The result could mislead the reader. Keep one lead for review and add a same-topic case with no answer.
>
> **Acceptance criterion** The same record remains retrievable for “filter life” and is never recommended for the disinfectant question.

Maintainers should address misleading results and risks of incorrect authorization first. Then prioritize by the number of affected tasks, reproducibility, and verification cost. Record actual use through the existing task evidence process. Feedback cards cannot grant access, change the knowledge base, or train a policy.

## Retesting by maintainers

The trial uses [scripts/trial.py](../scripts/trial.py). Leave the routine interface and release package unchanged. These historical commands assume the source root and a separate, isolated `demo-store` with the original synthetic examples. Keep it separate from the [quickstart](../README.md#quickstart) store.

~~~powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Get-Content -LiteralPath examples/query.json -Raw -Encoding utf8 | python -I -X utf8 -B scripts/trial.py lookup --root demo-store
python -I -X utf8 -B scripts/trial.py aliases --root demo-store
Get-Content -LiteralPath examples/trial-negative.jsonl -Encoding utf8 | python -I -X utf8 -B scripts/trial.py replay --root demo-store
Get-Content -LiteralPath examples/trial-feedback.jsonl -Encoding utf8 | python -I -X utf8 -B scripts/trial.py survey
~~~

### Command behavior

**`lookup`** accepts the existing `q`, `hints`, and `must` fields. The trial retains exact hits. Other candidates must match at least two query terms and cover at least two thirds of the query terms. The coverage heuristic uses the existing tokenizer for adjacent Chinese character pairs and English terms. Exclude `hints` from this decision.

For `clarify`, `matches` is empty. If a valid candidate matches at least two new terms derived from hints, return at most one separate `lead` for a person or agent to check. Never use it directly as an answer. The `no_candidate` status applies only to the current scope. Return `review_required` if only disputed or stale candidates remain and `incomplete` if the index lags behind.

**`aliases`** regenerates cases from registered questions using current permissions and versions on every call. It sorts by ID and revision and checks 32 entries per page. For each entry, use the first valid value in `question_aliases`. Count missing values under `missing_alias`. Never substitute the title. When `more` is `true`, continue with `--start 32`, then `--start 64`. Keep the store version fixed across pages. Registered questions provide a self-check only. They cannot measure performance on unfamiliar wording.

**`replay`** expects one JSON object per line with `request` and `expected`. For a positive case, `expected` must contain the full `id` and `revision` of a currently readable, valid record. Use `null` for a confirmed no-answer case. A missing label raises an error. If a revision expires, retain the old version and review the label again. Never substitute the current top result automatically. Establish that no answer exists only within the same verified scope. Review questions that omit key constraints, have ambiguous wording, or lack a known answer before labeling. Never assume they are negatives.

**`survey`** only validates and aggregates feedback cards with predefined values. It never accesses the store. Both `replay` and `survey` accept at most 64 lines per batch and 4096 bytes per line, including the newline. Maintainers must deduplicate by task before batching. All commands are read-only and persist no queries, feedback, or history.

### Case management and scoring

Keep the original submission receipt on the local node for each archived entry. The trial protocol calls for registering a common real question for each new entry and obtaining an independent paraphrase from another session with no access to the answer. Select a question on the same topic for which the record lacks a required fact. An independent annotator checks scope and revision before adding authorized, de-identified questions and expectations to the node's versioned case set. The ranker sees only `request` at runtime. Without an authorized local storage location, validate in memory only. Never scrape sessions or write real questions to the release directory.

~~~text
Archive → Check registered questions
        → Independent paraphrase and same-topic negative
          → Pin labels to revisions → Compare two strategies on the same questions
Real task → Actual use and satisfaction → Issue report → New regression case
~~~

Compare `top1`, `top3`, and `negative_hits` separately. The `clarify` count tracks requests for clarification. The `blocked` status indicates that a candidate was rejected. The `positive_leads` and `negative_leads` counts track useful and distracting leads, respectively. Neither counts as a formal hit. Retain the question set version, retriever version, and original statistics. For small samples, record each question's result first.

## Future strategies and limits

### Query adaptation

Start with a common input protocol, permission filters, and checks when reading full text. Within a task, adapt the phrasing, technical terms, and confirmed constraints. Compare a common query, a project vocabulary, and client preferences before considering long-term retention of session-specific information. Hold questions, corpus revisions, and candidate budgets constant. Group results by project and model.

Verify improvements on independent tasks. Count additional queries, input and output tokens, cached tokens, and latency. If the trial fails, revert to the common configuration. Never update a personal profile automatically or include material from other tasks in prompts.

### Structural maintenance

Compare index nodes by scope, child set, aliases, maintenance cost, and routing errors. Keep similarly named categories separate when their scopes differ. Before merging or splitting, check all reachable leaves, permissions, old paths, and historical revisions. Regenerate index summaries from leaves and favor cross-references.

Compare leaves by subject, claim, conditions, version, validity period, and evidence. Retain source mappings for identical copies. For near matches, submit proposals only. Keep different versions and scenarios side by side. Mark contradictory conclusions under identical conditions as disputed and block automatic adoption. When new evidence clearly supersedes an old conclusion, append a revision. Retire the old version from routine retrieval while preserving access to its history.

Treat file modification times only as clues. The current agent can assess applicability to the task at hand. Persistent changes must follow the existing proposal, independent review, and recovery procedures.

### Finding prior experience

Start with authorized projects that have frequent misses. Inventory only file types, changes, and coverage in the designated documentation directories of those projects. Deduplicate by local digest. Review only authorized new or changed content. Distinguish missing records, indexed records that searches miss, scope restrictions, and insufficient evidence. Verify source coverage before optimizing retrieval. Never add mounts, read past conversations, or collect other users' files by default.

### Semantic models

Use the same blind questions to compare plain text, text with project terminology, optional semantic retrieval, and hybrid ranking. Keep the original question for semantic retrieval and pass technical terms to lexical search. Check required conditions and permissions separately in software.

Measure disk space for model weights, vectors, and indexes, resident memory, incremental update time, CPU time, P95 latency, and tokens per accepted task. Reassess the benefit of query rewriting after adding a model. Start with an isolated comparison. Never install models automatically or send knowledge outside the local environment.

The trial draws on [short-term and long-term memory in LangGraph](https://docs.langchain.com/oss/python/langgraph/add-memory), [hierarchical namespaces](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint/langgraph/store/base/__init__.py), [Mem0's memory layers](https://github.com/mem0ai/mem0), [Graphiti's temporal fields](https://github.com/getzep/graphiti/blob/main/graphiti_core/edges.py), and [phrase and Boolean queries in SQLite FTS5](https://www.sqlite.org/fts5.html). It added no external dependencies.
