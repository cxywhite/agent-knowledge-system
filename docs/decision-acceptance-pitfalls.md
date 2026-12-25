# Lessons from acceptance testing of probabilistic decision models

2026-12-23 · Knowledge retrieval and evidence assessment · Model integration, selection, and progress reporting

## 1. The report omitted a required capability

**What happened.** The previous report covered classification accuracy, probability calibration, and rule checks. It omitted a key finding. The team had neither deployed the dedicated decision model nor included it in the comparison. The team identified the gap only after the user asked about it.

**Cause.** A single completion status covered option scoring by a general-purpose model, natural language inference, a dedicated decision head, and the final application action. The number of correct three-way classifications revealed neither which model ran nor which actions changed.

**Correction.** For each candidate, record its name, source, version, runtime location, weights actually loaded, inputs, outputs, decision head, and rules for mapping probabilities to actions. Record failures and omissions. Report each milestone separately, from finding documentation through download, loading, inference, independent comparison, and integration into routine use. If a specified model is missing or another implementation takes its place, report the difference and its impact without waiting for a prompt.

## 2. The evaluation substituted synthetic and author-written questions for real user questions

**What happened.** The previous trial used synthetic questions for temperature fitting and holdout evaluation. A separate exercise used questions written about real papers. Neither the paper authors nor the question writers supplied records of actual user questions. The papers supported checks on locating and citing evidence. Whether the system could answer other users' real questions went untested.

**Cause.** The review verified the source material but missed who asked each question, how the answer was obtained, whether the case informed tuning, and which key steps people performed manually.

**Correction.** For this round of effectiveness testing, use only traceable original questions and claims, the corresponding real materials, and existing human annotations. Preserve the original question and evidence pairings. Never invent counterexamples, substitute numbers, automatically rephrase questions, or generate questions to increase the sample size. Track naturally occurring questions, original claims from public corpora, and questions from actual project use separately. If suitable data are unavailable, report the gap. Never substitute results from another category.

## Checklist for each delivery

| Check | What to record |
| --- | --- |
| Objective and scope | The capability the user requested and which parts were completed or left undone |
| Provenance | Materials, original questions, labels, selection criteria, language, and use restrictions |
| Execution | Weights and versions, adaptation method, hardware, and counts of successful and failed inferences |
| Application decisions | Raw scores, thresholds for acceptance or referral to review, correct acceptances, false acceptances, and misses |
| Independence | Separation of tuning and evaluation, human intervention, and possible exposure to public data during pretraining |
| Delivery scope | Separate records for offline evaluation, the production interface, and cross-node deployment |

The [trial on evidence assessment and references to text and figures](decision-trial.md) documents the previous phase. Retain those results and apply this checklist to future model selection.
