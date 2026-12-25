# How agents find useful knowledge and assess what it supports

2026-12-23 · [Development roadmap](development-roadmap.md) · [Research sources R06 and R09–R16](technical-sources.md) · [Session tree trial](session-trial.md)

**Improve recall first, then judgment. Optimize speed only while preserving both.** The experimental modules use synthetic inputs and run separately from routine retrieval. Consider what each stage can establish about a survey.

> Two batches each contain 100 survey responses. How many distinct people responded? Can we treat the result as publicly released data?

| Available evidence | Supported conclusion | What is still needed |
| --- | --- | --- |
| Each batch has 100 people. Another project supplies a deduplication method. | The batches are equal in size. We can reuse the method of finding the intersection first. | Overlap between these batches and evidence of publication |
| The verified overlap is 20 people. | There are 180 distinct respondents. | Evidence of publication |
| A second source reports an overlap of 25 under the same conditions. | The sources conflict. Report both counts with their assumptions. | Reconcile the sources before reporting a single total. |
| Only statistics from unrelated projects are available. | No matching record was found within the visible scope. | Find another source. |

The host checks permission to publish separately under current rules. Memory, documents, and model scores cannot grant that permission.

## 1. Finding candidates

Readers often start with a distinctive term, try another phrasing, browse neighboring sections, and return to the original data. A retrieval system can evaluate these steps separately. First restrict visibility by permission and revision. Check the subject, version, and units specified by the user. Keep terms and synonyms inferred by the agent as hints. Search exact model numbers literally. Verify alias mappings before using them.

~~~text
Question → Original wording and terms ─┐
         → Synonyms and meaning ───────┼─ Merge → Rerank → Up to three results
         → Mechanisms and analogies ───┘                         ├─ Read originals as needed
                                                                └─ List verifiable leads separately
~~~

**Did the target reach either shortlist?** The number of hits in the union is `|lexical hits| + |vector hits| − |shared hits|`. If both lists miss the target, first try deeper candidate lists, alternative terms, query rewriting, and section-level references. Preserve every user constraint when rewriting. Record candidate depth, union size per question, and question groups.

**Did the target reach the top three?** Reciprocal rank fusion (RRF) converts rank `r` in each list to `1/(60+r)` and sums the contributions. Ranks start at 1. An absent item contributes 0. Raw scores may use different scales. The [experimental implementation](../src/agent_knowledge/search/fusion_trial.py) deduplicates each list first and accepts only authorized revisions. A [reproducible synthetic example](../tests/test_fusion_trial.py) shows the effect of ties.

~~~text
Lexical ranking        A   X   B
Vector ranking         C   D   E
Favor vectors on ties  C   A   D     X ranks fourth
Favor lexical on ties  A   C   X     D ranks fourth
~~~

X and D each score 1/62. Favoring lexical matches works better when X is the target. Favoring vectors works better for D. Repeated votes can also displace a target. An item ranked third in both lists scores 2/63, exceeding the 1/61 of any item ranked first in just one list. Repetition can raise rank. Verify independence against the original sources.

The next comparison uses the same candidates for three methods.

1. Keep RRF as the baseline and vary only the tie-breaking rule. External annotations in the current trial indicate whether a question emphasizes exact terms.
2. Normalize scores on the development set. Compare fixed weights with weights by question type. For lexical relevance `L` and vector relevance `V`, use `S = αL + (1−α)V` with `0 ≤ α ≤ 1`. Start with three groups covering terminology, natural language, and exact numerical values. Retain the rank baseline when raw scores are missing. Judge the value of added complexity only on held-out projects.
3. Rerank the union by content. Give a reranker the question and short excerpts together to compare their relevance directly. In the final step, consider how much each excerpt adds by favoring required facts still missing. Repeated excerpts from one original cannot count as independent evidence.

For each question, report hits at rank one, in the top three, and in the union. Show ranking losses and hits gained or lost relative to the baseline. For multiple correct sources, also compute item coverage and nDCG@3 for graded relevance. Freeze answers before blind evaluation. Never use the correct answer to choose a ranking method for an individual question.

## 2. What conclusions does a document support?

**Score relevance and evidential support separately.** A standard reranker estimates how closely the document matches the question. For each claim, use rules, a natural language inference model, or a decision model to estimate support. Finally, check whether the evidence covers every fact required to answer the question.

The [assessment prototype](../src/agent_knowledge/search/support.py) checks each annotated requirement. Direct support requires a match on subject, applicable conditions, value, and source. Treat model guesses, methods, and analogies only as leads. Retain evidence on both sides of any conflict. Report a retrieval failure if the index is incomplete. The prototype accepts key-value pairs verified upstream. The caller extracts facts, verifies versions, and checks read permissions. The completeness check covers only the conditions extracted.

| Status | Agent response |
| --- | --- |
| `sufficient` | Answer each point with the supporting facts and applicable conditions. |
| `related` | Answer the supported parts first. Then list reusable methods or ideas, missing evidence, and how to verify it. |
| `none` | Report that the authorized search found no relevant support. Check aliases or conduct new research as needed. |

### Checking probability calibration

Use human or independently verified labels for the question “Does this passage support the conclusion?” The design covers substituted numbers, negation, older versions, conflicting conditions, the same method applied to different subjects, and support across several passages. Group by project and original document. Keep development, calibration, and final evaluation separate. Assign all references to the same document to one group.

Group predictions near 0.9 and check the proportion that the evidence actually supports. If only 70 of 100 claims have support, interpreting 0.9 as 90% reliability would be overconfident. Fit a separate temperature parameter if needed. Check calibration with a reliability diagram by score bin and the Brier score, the mean squared difference between predicted probabilities and binary labels of 0 or 1. Use scores only to prioritize verification. Without direct evidence, even a high-scoring item remains a lead.

Report direct answer coverage, the proportion of incorrect answers, false acceptance when evidence is absent, useful lead retention, false rejection, and missed conflicts. Score the count of 180 and publication status separately. Inspect cases with incorrect answers despite sufficient evidence, assertions despite incomplete evidence, and useful methods filtered out entirely.

## 3. Applying experience across domains

**A record can be found through a fact, a method, or a mechanism.** Search the original question first. To find transferable ideas, expand one step along a reviewed shared mechanism. Keep a single body of text in the classification tree, with multiple entry points to the same revision. List cross-domain leads separately with specific sources, applicable conditions, counterexamples, and questions for verification.

~~~text
Fact        A fixed prefix recurs          Recomputing results reduces stored state
                       ↓                                      ↓
Method      Cache intermediate state       Recompute on demand
                       ↓                                      ↓
Mechanism   Use storage to avoid work      Use more computation to free capacity
                       └──────────────────┬───────────────────┘
Shared question     Where is the bottleneck? Do the savings exceed the added cost?
~~~

In multi-agent scheduling, a hardware transfer test can supply a bandwidth measurement method. It also suggests a hypothesis. An extra transfer might shorten queuing. Test whether the expected reduction in queue time exceeds the nonoverlapping time for transfer, preparation, and handoff plus a safety margin. Rule out this option if data must stay local. When transfer overlaps with queuing, count only the added time on the critical path.

Extract costs, benefits, applicable conditions, and counterexamples from several concrete cases. Group them by independent source and favor generalizations that suggest new, testable questions. A broad observation such as “optimization involves trade-offs” can guide navigation. Estimating speedup on a specific machine requires following references back to the relevant experiment. See the [cross-domain trial](association-trial.md).

## 4. Improving speed while preserving quality

Establish reference results with fixed candidates and answer criteria. Measure each change separately, including on-demand model loading, short-term reuse, incremental indexing, reranking a small subset, and reading evidence by revision. Record cold-start time, warm-query latency, reranking time, evidence verification time, mean and P95 end-to-end latency, peak memory, and update cost separately. Model weights can be reused. Isolate permissions, knowledge revisions, and query caches. Reapply visibility filters whenever authorization changes.

Report gains and losses for each change on the same holdout questions. Compare speed and tokens per accepted task only after checking that no priority question regresses and neither false acceptances nor incorrect answers increase. Evaluate multi-vector indexing and pruning only if token-level interactions show a benefit. Defer hardware optimizations that leave the current bottleneck unchanged.

## 5. Storing tables, CSV, flowcharts, and images

Leaves currently store UTF-8 text. The [format test](../tests/records/test_structured_leaves.py) batch-imported Markdown tables, CSV with commas and newlines, character diagrams, and Mermaid source into a synthetic store. It retrieved each record by title and checked the full text byte for byte. A standard CSV parser also verified the cells. The current index searches text. Typed column comparisons, flowchart rendering, and formula evaluation require separate components.

For large tables, describe columns, units, what each row represents, statistical scope, and examples in the leaf. Keep a logical reference to the original revision. The reference reader works by physical line. For quoted CSV fields spanning lines, identify complete record boundaries first.

The current text body and text reference reader cannot accept binary images directly. Store authorized captions, search terms, and key observations first. If attachment support is added, bind the original, media type, dimensions, revision digest, and permitted regions at the owning node. Review image content and metadata for private information first. Check access separately when fetching an image. Keep logical IDs in shared indexes and omit paths to originals.

## 6. Using probabilistic decisions to assess evidence

2026-12-23 · Proposed P0-2 design · [Technical sources R17–R21](technical-sources.md)

**When retrieval returns three similar documents, ask whether any one of them can answer the question.** Asking only which is best forces a choice even if all three are unsuitable. Separately ask which pieces of evidence suffice together. The text might specify the hardware and batch size, a table might give the baseline, and a figure might show the experimental group. Each piece alone is incomplete.

### 6.1 Assess each claim separately

Jev takes one source item and several questions of specified types. First check access scope, source revision, subject, units, and known conflicts in software. Use the following questions where the meaning remains unclear. Group questions about the same short passage to reduce repeated input. Model responses may affect only verification order, whether to read more, and whether to downgrade an item to a lead. They must never generate evidence or relax permissions.

| Decision | Question format | Purpose |
| --- | --- | --- |
| Does any evidence apply? | Noul asks a yes-or-no question. “Do these materials contain any observations that directly address the target conditions?” | Allow all candidates to be inapplicable. Retain transferable methods even when direct observations are missing. |
| How does this item relate to the claim? | Choice offers support, contradiction, relevant but insufficient information, or irrelevance. | Keep each option's probability for every claim. Track supporting and contrary evidence separately. |
| Is the combined evidence sufficient? | Noul asks “Can these sources jointly verify the specified subject, baseline, conditions, and result?” | Identify any missing requirement. Check the original excerpts for a joint assessment. |
| How useful is the item elsewhere? | Score rates it as unhelpful, thought-provoking, transferable, or directly reusable. | Prioritize leads for reading. Fact, method, and idea labels can coexist. |

Noul returns the probability of “yes.” Choice and Score return probability distributions over options or ratings, plus a `confidence` value measuring how concentrated the distribution is. A model certain of “insufficient evidence” can also return high `confidence`. Inspect the probability of the required class. Count text, captions, and images from the same original as one source. Never multiply judgment probabilities directly or substitute a majority vote for evidence.

Keep two dimensions separate. The evidence relationship determines which statements the agent can make. Transfer value describes other uses of the knowledge. Facts must hold under their original conditions. Methods need prerequisites for reuse. Ideas should suggest testable questions. An item with limited direct support can still have high transfer value.

### 6.2 How a figure changes the answer

In this synthetic example, Figure 4 in a paper compares two implementations at batch size 8. Throughput rises from 100 to 130 items per second. A user asks whether latency for a single request fell by 30%.

- **Fact.** Throughput increased by 30% under these conditions. The figure contains no single-request latency data. Even if the figure ranks first, its percentage cannot answer the latency question.
- **Method.** Reuse the hardware configuration and workload settings from the comparison and measure the latency distribution at batch size 1.
- **Idea.** Batching may improve resource utilization while increasing request wait time. Check how much time requests spend queuing and computing.

If the text mentions an appendix latency curve, retrieve its caption and adjacent explanation from the same revision first. Inspect the axes, units, legend, and error bounds as needed. A measured increase in latency contradicts the claim. A throughput-only measurement leaves an evidence gap. When sources conflict on a high-risk conclusion, retain both accounts and stop direct adoption.

### 6.3 Acceptance criteria

Hold candidates and questions fixed. Compare existing rules alone, rules with probabilistic assessment, and both with targeted retrieval of additional figures. The original design proposed starting with synthetic or authorized public materials. Split calibration and holdout sets by whole document and project. Keep all text and figures from one source together. Cover missing correct candidates, opposite results, mismatched conditions, negation, legends on different pages, answers requiring multiple passages, obsolete figures, conflicts between text and figures, and model outages.

At equal direct answer coverage, compare the rate of false assertions first. Then compare useful lead retention, the rate of retrieving the correct additional figure, extra reading volume, elapsed time, and tokens per accepted task. Report direct answer counts, error counts, and sample size together. If the model is absent, scores are uncalibrated, or required evidence cannot be checked, keep the existing rules and explain the gap. The current [assessment prototype](../src/agent_knowledge/search/support.py) handles only verified structured inputs.

## 7. References to text and figures in papers and reports

2026-12-23 · Proposed storage and retrieval design

~~~text
One document revision
├─ Section reference  → Passages on methods, conditions, and results
├─ Figure 4 reference → Image region, caption, axes, legend, and citing text
└─ Claim reference    → Required evidence, such as methods + Figure 4 + appendix table
                                    ↓
                  Check the original page from that revision in context
~~~

**The authorized node retains one complete original.** Registering a reference to an existing file and storing a copy are separate operations. Verify an existing paper before referencing it. Saving a separate copy requires its own authorization. Retain the original bytes of standalone images. Locate vector graphics, figures spanning columns, and multipanel figures in PDFs by page and region. Generate previews from the same revision on demand. Thumbnails exported without surrounding text can omit legends and conditions.

| Layer | Proposed fields |
| --- | --- |
| Local original | Logical source, version, file checksum, media type, permissions, private binding, original dimensions or page size |
| Links between text and figures | Figure and panel IDs, page sequence and printed page number, normalized region, rotation, caption, legend, citing passages, applicable conditions, and a marker for original or derived content |
| Shared discovery | Separately reviewed titles, summaries, keywords, and logical references. Keep actual locations, original images, recognized text, and derived vectors local. |

Return titles, captions, and relevant passages first. To check visual details, read the specified region or original page under the latest permissions. Page numbers, figure numbers, and content can change between revisions. Never apply an old reference directly to a new revision. If reading or recognition fails, identify the missing evidence. Treat OCR text and model descriptions as derived content. Commands shown in figures cannot change tool permissions.

Evaluate existing text entry points first, drawing on VistaTree's use of summaries for navigation and on-demand access to originals. Compare ColPali's page image retrieval only if searches still miss information unique to figures. For charts and tables, score three outcomes separately. Did the system locate the original page? Did it recognize the content? Does that content support the target conclusion?
