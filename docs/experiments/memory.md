# Session memory and reading cost

[Research](README.md) · [Data](summary.json) · [Session design](../session-memory.md)

**Reading a targeted supplement saved 20.2% of input tokens per correct answer compared with reading the full passage. It also cost ten correct answers.** The full passage remained the most accurate option in this comparison.

[![Full passages give the highest accuracy. The highest-ranked chunk alone uses the fewest input tokens per correct answer.](../assets/experiments/reading.png)](../assets/experiments/reading.pdf)

**Figure 1.** Tiny-Jev 1.7B on the same 256 BoolQ questions. (a) Total input tokens, including those for wrong answers, divided by correct answers. Lower is better. (b) Percentage of questions answered correctly. Higher is better. [Vector PDF](../assets/experiments/reading.pdf)

## Reading policy

**Table 1.** BoolQ validation subset, 2026-12-24. Tokens include the question, context, prompt and choices. The model used a classification head, with no generated response, padding charge or cross-question cache reuse in this accounting.

| Policy | Correct / 256 | Accuracy | Input tokens | Tokens / correct |
| :--- | ---: | ---: | ---: | ---: |
| Full passage | 213 | 83.20% | 43,265 | 203.12 |
| Highest-ranked chunk | 198 | 77.34% | 28,102 | 141.93 |
| Chunk plus targeted follow-up | 203 | 79.30% | 32,900 | 162.07 |

The project used a local Tiny-Jev 1.7B implementation. Sort the [validation set](boolq.md) by passage SHA-256 and take the first 256 questions. Group sentences in pairs, rank chunks lexically and consider the top five. The follow-up policy found an extra chunk for 92 questions using terms missing from the first chunk. Relative to the first chunk alone, it corrected 9 answers and lost 4. Each policy scored each question once, predicting yes at 0.50 or higher.

## Reuse under capacity limits

A separate offline experiment replayed 3,270 BoolQ passages in file order. Each capacity started with an empty cache. Identical UTF-8 passages could use a two- or three-byte reference to a recent entry. The reference includes the marker and the position. Original payload size was 1,909,761 bytes.

[![The smallest cache yields no references. The largest yields 331 references and saves 192,729 bytes.](../assets/experiments/reuse.png)](../assets/experiments/reuse.pdf)

**Figure 2.** Passage reuse across 3,270 BoolQ passages in source order. Each run began with an empty cache. Rows give the byte limit and the entry limit in parentheses. (a) References to earlier passages. (b) Original payload bytes minus encoded bytes, including reference overhead. [Vector PDF](../assets/experiments/reuse.pdf)

**Table 2.** Independent replay runs. A capacity bounds both the entry count and the combined key and value bytes.

| Entry limit | Capacity | References | Encoded bytes | Bytes saved |
| ---: | ---: | ---: | ---: | ---: |
| 16 | 2 KiB | 0 | 1,909,761 | 0 |
| 64 | 64 KiB | 20 | 1,898,790 | 10,971 |
| 512 | 256 KiB | 112 | 1,846,748 | 63,013 |
| 4,096 | 2 MiB | 331 | 1,717,032 | 192,729 |

The largest configuration saved 10.09% of the raw payload. Each lookup still required access to authorized text. These are encoded byte counts in corpus order. Measuring production cache hits, avoided source reads or savings on an agent API would require separate observations.

## Session memory

The [session tree](../session-memory.md) keeps active task branches separate. An important correction can supersede a fact before the next summary refresh. Recovery checks the branch, current revision and permission to read each item. The [historical session trial](../session-trial.md) used synthetic events to test those rules. Neither table above measures conversation recovery.

For real agent tasks, count all attributed input and output tokens, including retries and failed attempts, and divide by the number of distinct accepted tasks. Count cached inputs only once. Missing receipts leave the result incomplete. The [accounting guide](../benchmark.md) explains the denominator and exclusions.
