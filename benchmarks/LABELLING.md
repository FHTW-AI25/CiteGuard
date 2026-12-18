# How to label a benchmark claim

The binding rules are in [`docs/EVALUATION.md`](../docs/EVALUATION.md). This page is the working version: what to do, in order, and what the validator will reject.

Everyone writes about 23 of the 90 ground-truth claims (W1-15, W2-14). Track D assigns the papers and checks consistency.

## Before you start

```bash
uv run python -m benchmarks.papers          # download the 19 PDFs, verify their hashes
uv run python -m benchmarks.validate_claims # check the records against each other
uv run python -m benchmarks.check_quotes    # check every quote against its paper
uv run python -m benchmarks.build_claims    # rewrite the chapters, renumber the labels
```

Add a claim by appending a record to `claims.jsonl` and running `build_claims`, which writes the sentence into the chapter and sets the record's `line`. Never edit a `.tex` by hand: the two would drift and every label after the edit would point at the wrong sentence.

`check_quotes` uses `normalize_quote` from `backend/app/workflow/quote.py`, the same function `quote_verifier` uses, so a quote it accepts is one the running system can also find.

The PDFs land in `benchmarks/data/pdfs/` and are **not committed**. `papers.csv` pins each one to an arXiv version and the SHA-256 of that version, so a download that does not match is refused rather than quietly changing the corpus under existing labels.

**Do not use CiteGuard, or any model with the paper in context, to decide a label.** The benchmark measures the system; a label the system helped produce measures nothing. Reading the paper yourself is the task, not an obstacle to it.

## Writing a ground-truth claim

1. Find a result in your assigned paper: a metric value, a count, a hyperparameter, a design choice.
2. Write **one sentence** in thesis style that the paper fully supports, citing **exactly one** paper. Paraphrase — do not copy the paper's wording.
3. Append it as a **new line at the end** of `chapter_clean.tex`, with a blank line before it. Put the citation **before** the full stop, as `samples/dev-thesis/chapter.tex` does: `… at 1.86 ms \cite{vasu2022mobileone}.` A sentence splitter can otherwise separate the claim from its key, and we would develop extraction on one style and measure it on another.
4. Record the **verbatim** supporting quote and its page number.

Constraints the protocol imposes across the whole set:

| Rule | Why |
| :--- | :--- |
| 4 to 6 claims per paper, from different sections | spreads the retrieval load |
| at least half state a number | numeric drift is the main failure mode under test |
| at least 15 have their evidence in a table | tables are the hard case for PDF parsing |
| no claim about the paper's related-work section | the provenance is ambiguous |

## Choosing the quote

The quote is checked verbatim against the chunks the system retrieves, and those come from a different PDF parser than the one you are reading with. So:

- **Include the subject and the value.** `MobileOne-S4 attains 79.4% with a latency of only 1.86ms` can be confirmed on its own; `79.4%` cannot. Recall@5 also counts a chunk as a hit when it overlaps the quote, so a quote without its subject inflates the score.
- **Keep it short otherwise.** One clause is better than one sentence. A long quote is more likely to differ by a line break or a ligature.
- **Avoid characters that parsers mangle**: `×`, `−`, `–`, ligatures, and anything in a superscript. `2.3% better top-1 accuracy than` is safe; `3.5× faster` is not.
- **Mind the typography.** A curly apostrophe (`DeiT’s`) is not the straight one you type, and NFKC does not fold them. A quote spanning a hyphenated line break is worse: two parsers break lines differently, so it may match for you and not for the system. `check_quotes` catches both.
- **Beware two-column tables.** `pdftotext -layout` interleaves columns, so a row can read as a sequence of numbers that never appear together in the paper. Before using a table number, find the same figure stated in prose, or check the row against the rendered PDF.
- Set `gold_evidence_kind` to `table` when the number comes from a table, `text` otherwise. The 15-table minimum is counted from this field.

## Watch for re-measured baselines

A paper often re-runs a competitor and reports a number that differs from that competitor's own paper. SwiftFormer, for example, lists `EfficientFormer-L1 (Baseline) 1.1 79.2` measured on an iPhone 14, while EfficientFormer's own paper reports 1.6 ms on an iPhone 12.

That is not a mistake in either paper, and a claim built on it must say whose measurement it is. These rows are also where [contradiction probes](../docs/EVALUATION.md#contradiction-probes) come from: when two corpus papers report **different values for the same model on the same dataset and metric**, the claim keeps the label `SUPPORTED`, `graph_conflict_expected` is set, and the conflicting paper and passage are recorded.

## Labels

| Label | When |
| :--- | :--- |
| `SUPPORTED` | the paper states the claim, including every number and condition in it |
| `PARTIALLY_SUPPORTED` | it holds only under narrower conditions, or only part of a compound claim holds |
| `CONTRADICTED` | the paper states something incompatible: a different number, the opposite direction |
| `NOT_FOUND` | the paper is silent on it |

A wrong number is `CONTRADICTED`, not `PARTIALLY_SUPPORTED`, even when the rest of the sentence is right. Rounding that matches the paper's own precision is not a contradiction.

Every ground-truth claim is `SUPPORTED` by construction — the corruptions in W2-14 produce the other three labels.

## Verifying someone else's claim

A second member checks every claim against the paper and the gold quote, then adds their own letter as `verifier`. A claim you wrote is not one you may verify. If you cannot confirm it, fix it or drop it — do not weaken the label to make it fit.

`uv run python -m benchmarks.validate_claims` prints how many claims are still waiting for a verifier.

## What the validator rejects

- a `claim_id` or a `(file, line)` used twice
- a `cite_key` that is not in `papers.csv`
- a ground-truth claim that is not `SUPPORTED`, or that carries a `failure_mode`
- a label other than `NOT_FOUND` without `gold_quote`, `gold_page` and `gold_evidence_kind`
- `numeric_drift` without both values, `citation_key_swap` without `gold_cite_key`
- a contradiction probe that is a corruption, or that names no conflicting paper
- a claim whose `cite_key` differs from the `\cite` in its own text, or whose text has none or several
- a claim verified by its own annotator
- any field the schema does not define

It reports distance from the frozen 180-claim suite but never fails on it: the set is incomplete until W2-14.
