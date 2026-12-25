# Expanding the knowledge base on demand and searching across domains

[Technical sources and design choices](technical-sources.md) lists the source IDs used here. A searchable record can provide a lead for review. A verified conclusion requires evidence.

## Proposed architecture for requesting originals across nodes

~~~text
                    Shared knowledge base
          Titles, summaries, keywords, logical IDs
    Actual paths and bindings stay on the source node
                              ↓
                    Request record details
                              ↓
                         Agent Bridge
                    /                  \
            Message channel        Data channel
                    \                  /
                              ↓
                  Node holding the original
                              ↓
              Check local identity and permissions
                              ↓
           Resolve the local binding and verify version
                              ↓
              ┌───────────────┴────────────────┐
    Answer or authorized section     Controlled file delivery
~~~

| Request | Source node responsibilities | Response |
| --- | --- | --- |
| Ask a question | Verify the revision and permitted scope of the answer. Ask the source agent to explain if needed. | Reviewed answer and logical source reference |
| Read a section | Check the section, current permissions, dispute status, and original version on every page. | Authorized excerpt or summary |
| Obtain an original | Separately confirm file authorization, destination, version, and what the recipient may receive. | Delivery over a restricted data channel with receipt verification |

Discovering a record grants no permission to read or deliver it. Review error messages, filenames, and embedded document metadata as well. If the outcome is unclear, reconcile it first using the original operation or transfer ID. The [current implementation](reference-nodes.md) supports logical references and controlled local access to originals. Each proposed cross-node delivery path requires separate integration and acceptance testing.

## Developing ordinary and reference leaves

Consider task migration in [E01](technical-sources.md). Start with a sourced passage from a scheduling report or a lesson recorded independently during development.

1. Keep the smallest record that resolves the immediate problem, such as “Estimate data transfer costs before reassigning a task.” If the original is stored separately, register only a reference.
2. When someone asks “Should I switch nodes if the queue is long?”, add that wording as an alias. If another group of questions concerns avoiding duplicate execution during handoff, add a separate entry point.
3. Once several tasks have used the cost comparison, decide whether to document the method separately. Compare estimated times for queuing, data preparation, environment setup, and execution. Subtract the handoff overhead from the projected savings. Count overlapping stages only once and allow a margin for forecast error. If the original task may already have started, reconcile its status first.
4. Test whether switching resources pays off across projects. Seek supporting evidence and counterexamples separately in model loading, file transfer, and task scheduling. High loading costs, immovable data, or resources still held by the original run can erase the benefit or prevent a switch. Generalize only after independent verification. Preserve each case's prerequisites, versions, and exceptions.

Count effective use of a revision once per task, regardless of repetition. Reading alone never counts. By default, the offline planner suggests extracting a separate lesson after three distinct tasks. The threshold is adjustable. Multiple entry points into one original count as a single source. Repeated use across tasks cannot establish independent evidence across projects.

## Finding relevant measurements in another domain

**Why does a task take longer when several agents work concurrently?**

Start with existing coordination designs. If concurrent requests share an inference device, ask whether requests arriving together wait for the same resource. This makes throughput, queue time, and tail latency from hardware concurrency tests worth reviewing. If server-side wait times remain stable, also check serial dependencies, external rate limits, and the number of model calls.

The [offline trial](../src/agent_knowledge/search/association.py) draws on R05 and R06. Form one follow-up question about the mechanism while reasoning through the current task. Given reviewed mechanism tags, confirmed conditions, and authorized current revisions, search one other domain for at most one candidate. Return the shared mechanism, prerequisites, and a flag for verification. Keep the main results in place. Review the original, hardware model, versions, request distribution, and measurement conditions before deciding whether to use the candidate.

The [synthetic example](../tests/test_association.py) contains four records. A direct search for a multi-agent slowdown misses the device stress test. A follow-up search for concurrent load tests finds it once device sharing is confirmed. Skip the lead if devices are isolated, conditions are insufficient, the record is hidden, or the revision differs. People supplied the tags and follow-up question in advance. The trial evaluated candidate filtering. Automatic discovery of unknown mechanisms was outside its scope. A shared mechanism can connect records without registering every pair in advance.

## Next priority for local embedding retrieval

- Compare lexical search, vector search alone, hybrid search, and hybrid search with a conditional follow-up. Hold the corpus revision, permission set, and candidate budget fixed. Score direct answers separately from cross-domain leads.
- R07 is a candidate for evaluation. Check local CPU inference first. Verify the weights, inference runtime, versions, and license before adoption. Create local vectors only for authorized short texts. Isolate them by revision, scope, model, and preprocessing version. When permissions change, invalidate old candidates first.
- Keep exact matching for rare technical identifiers and version numbers. Examine vector recall for pronouns, paraphrases, and questions spanning topics. Negative cases cover unanswerable questions, ambiguous terms, negated conditions, and isolated devices. Group questions and paraphrases by source. Use different groups for tuning and final evaluation.
- The current interface accepts precomputed vectors, filters by required terms and task conditions, then combines rankings. Unit tests used hand-coded vectors and left actual model quality unmeasured. Compare recall in the top three, misleading suggestions, failures to abstain, tokens per accepted task, model calls, cold-start and warm-query latency, CPU, memory, disk use, and incremental update cost. Record individual results when data are sparse. Retain lexical search as a fallback.

## When a cached summary remains valid but a submission needs rechecking

Suppose the writing directory has two children, “Figure citations” and “Report tone.” Today only the GPU testing directory changes. The reviewed writing summary remains reusable if the writing directory, both children, control state, and reader permissions are unchanged. A pending submission still refers to yesterday's directory version. Software can revalidate it against the current snapshot without asking a model to rewrite it.

If the writing directory gains a “Citation style” entry or an item becomes hidden, stop using the old summary. Even without an agent, the system can list currently authorized titles and entry points and provide a summary later. The caller manages the cache. The planner only determines whether reuse is permitted and review is necessary. See the [cache and expiration tests](../tests/test_summary_plan.py).
