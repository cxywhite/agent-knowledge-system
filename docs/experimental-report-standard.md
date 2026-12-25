# Experimental Report Standard

[Home](../README.md) · [Research collection](experiments/README.md) · [Technical sources](technical-sources.md) · [Contributing](../CONTRIBUTING.md)

This standard makes each completed experiment useful in two places. It should be easy to read as an engineering result in this repository and ready to reuse as a section of a technical report or academic paper after the project context is added.

## Report contract

Every report answers one research question with one traceable evidence chain. A reader should be able to identify the exact implementation, data, configuration, metric definition and result without reconstructing the experiment from chat history.

Use this structure in order.

### 1. Research question

State the question in one sentence. Define the target decision or comparison. Separate the measured question from later design implications.

### 2. Hypothesis and expected observation

State what should change and which metric would show the change. Include the comparison baseline and the direction that counts as an improvement.

### 3. Data and provenance

Record the source, version or digest, selection rule, population, sample count and authorization scope. Use public verifiable data or approved de-identified records. Keep private paths, credentials, personal identifiers and operational endpoints out of the report.

### 4. Experimental design

Describe the groups, controls, variables, fixed parameters, randomization or ordering, exclusion rules and stopping conditions. Explain what is held constant between comparisons.

### 5. Experimental setup

Record the implementation commit, model and version, runtime, hardware, relevant dependencies, input format, output budget and command or entry point. Link to a retained validation artifact when one exists.

### 6. Procedure and metrics

Give the steps in execution order. Define every metric, denominator, unit and aggregation rule before presenting the result. Keep input tokens, output tokens, serialized bytes, latency, memory, accuracy and accepted tasks as separate measurements.

### 7. Results

Present the primary result first. Include the comparison table, the main figure and the raw or aggregated result artifact. Report the population and the number of observations in the title or caption area.

### 8. Interpretation

Separate observed facts from interpretation. Explain the mechanism supported by the data, the trade-off exposed by the comparison and the conditions under which the result applies. State a direct engineering decision when the evidence supports one.

### 9. Failure cases and boundaries

Record regressions, rejected cases, missing evidence, failed runs and known scope boundaries. Use concrete observations and their causes. Avoid generic defensive paragraphs that repeat the absence of certainty without adding evidence.

### 10. Reproduction and sources

Link the exact source documents, code entry points, validation artifacts, figure data and table data. Include the command used for the approved isolated run. A reader should be able to reproduce the result without depending on an undocumented conversation.

## Figure and table rules

Figures and tables are part of the result, not decoration.

- Use English text, consistent fonts, stable colors and readable units across the study collection.
- Keep figure labels out of the bitmap. Do not draw `FIG. 01`, `FIG. 02` or similar markers inside an image. Put the caption in Markdown below the image, for example `Figure 1. ...`.
- Give every figure a descriptive alt text, a caption, the population or input scope and a link to the detailed result section.
- Put the comparison values in a Markdown table as well as in the chart when exact lookup matters. Align units and state whether larger or smaller values are preferred.
- Keep a chart focused on one comparison. Put secondary metrics in a second chart or a table instead of shrinking all values into one crowded canvas.
- Keep the editable data or generation source beside the report when it is safe to publish. A rendered image without its source is an incomplete research artifact.

Recommended layout.

~~~markdown
<!-- Insert the reviewed figure asset here. -->

**Figure 1.** Primary result for 256 public questions. Lower input cost appears beside accepted-task accuracy so the trade-off is visible.

| Method | Accepted / 256 | Input tokens | Tokens / accepted task |
| :--- | ---: | ---: | ---: |
| Baseline | 213 | 43,265 | 203.12 |
~~~

The exact values in a new report must come from its retained result artifact. The example above illustrates layout only.

## Claim and writing rules

- Write the result before the recommendation. A recommendation must point to a measured result or an explicitly recorded design decision.
- Use one sentence for one claim. Put the condition, population and metric close to the claim.
- Distinguish `observed`, `reproduced`, `source_backed` and `proposed` status in metadata or prose.
- Keep previous results when a later run changes an interpretation. Record the revision, changed values and reason for the correction.
- Use concrete failure names and recovery actions. Do not hide a failed experiment behind an aggregate success number.
- Preserve the source revision, implementation commit and report date. A report without a time or version boundary cannot support reliable comparison.

## Completion checklist

Before linking a report from `docs/experiments/README.md`, confirm that it contains:

- [ ] One research question and a defined decision target.
- [ ] Data provenance, version or digest and authorization scope.
- [ ] Baseline, variables, fixed settings and procedure.
- [ ] Exact metrics with denominators and units.
- [ ] Results shown in both readable prose and a precise table where applicable.
- [ ] Figures with external captions, English labels and no embedded `FIG.0x` marker.
- [ ] Failure cases, trade-offs and scope boundaries grounded in observations.
- [ ] Reproduction command, source links and retained result artifacts.
- [ ] A link from the research index to the detailed report.

This standard governs new and revised reports. Historical reports keep their original evidence and may be upgraded incrementally when they are next used.
