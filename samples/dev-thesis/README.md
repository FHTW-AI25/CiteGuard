# Development sample chapter (decision P-06)

This is the sample thesis chapter and bibliography used for building, debugging and demos. It is the **development set** of [`docs/EVALUATION.md`](../../docs/EVALUATION.md), so prompts and thresholds may be tuned against it.

```
samples/dev-thesis/
├── main.tex        # thesis skeleton; \input{chapter}, \bibliography{references}
├── chapter.tex     # the chapter under audit
└── references.bib  # one entry per paper below
```

## The decision

**Area: retrieval-augmented generation. Twelve open-access arXiv papers.**

The area was chosen to be disjoint from the benchmark corpus (W1-15), which uses image-classification papers. `EVALUATION.md` requires that *"papers are never shared between the development set and the benchmark"*, and picking two different research areas makes that impossible to violate by accident rather than something to check by hand.

Within the area the papers were chosen so that the chapter can state claims of every kind the auditor has to handle: plain numeric results, ranges, multiplicative comparisons ("25 times fewer parameters"), and purely qualitative architectural claims.

## Papers

PDFs are **not committed**. Download them with the command below; the SHA-256 is the hash of the arXiv PDF at the version listed, so a mismatch means the version moved.

| Cite key | arXiv | Year | Licence | SHA-256 (PDF) |
| :--- | :--- | :--- | :--- | :--- |
| `guu2020realm` | 2002.08909v1 | 2020 | arXiv non-exclusive | `0ec1a7ab3de5514c6d3baa8af0322816d4ee7cd4c14b9f2c450cbc9da9e6b363` |
| `karpukhin2020dpr` | 2004.04906v3 | 2020 | arXiv non-exclusive | `3e67fc1a9977715acf722d85f0b7d124b03715e975f6310a4d6c12094190912f` |
| `lewis2020rag` | 2005.11401v4 | 2020 | arXiv non-exclusive | `23e3249e9a1e75418d82efecab0ea8c4d033b89c93742f63208d47ce01f21233` |
| `izacard2021fid` | 2007.01282v2 | 2021 | arXiv non-exclusive | `f1ee7e927c3fb31beb2146f8c205692a91b40dadd65d80e025c6686e4d430953` |
| `borgeaud2022retro` | 2112.04426v3 | 2022 | CC BY 4.0 | `1b3e89b589b73d51ca76cb7d98f22fa5438f8b13e05363613bc6b3199f9777f4` |
| `izacard2022atlas` | 2208.03299v3 | 2022 | arXiv non-exclusive | `593ab76b843cd6a0cba3271a2322fed7ea045edc75918d0cfce9eaf3d259a23e` |
| `trivedi2023ircot` | 2212.10509v2 | 2023 | CC BY 4.0 | `8bb43c0bd11fafc8bdac7655eef0649b28fd9fbb44fca877b1d31d7b4527759a` |
| `shi2023replug` | 2301.12652v4 | 2023 | CC BY 4.0 | `3c24ff147c4912a9678d778f879016099d03619267ff8b252e46a2c818b9432b` |
| `ram2023incontext` | 2302.00083v3 | 2023 | CC0 1.0 | `92f8aaad658caff829f70e46afac29d5c97f54a393003dbd14e118ab3f274518` |
| `jiang2023flare` | 2305.06983v2 | 2023 | arXiv non-exclusive | `2425bd04de6e082512ef576298ec24df770a7f576bb2c23d09b3fd498f716c52` |
| `asai2023selfrag` | 2310.11511v1 | 2023 | CC BY 4.0 | `d9eaa1398abac0df67a9d0933a5bf8b6d9d83d2e72da2a486073cd842dd52978` |
| `jeong2024adaptiverag` | 2403.14403v2 | 2024 | CC0 1.0 | `12d262c682626c26a98bdafc7ec5dc6af3fae8247d26d4f2c712b1599dafce62` |

All twelve have a machine-readable text layer and report numeric results. None is a survey.

```bash
mkdir -p pdfs && cd pdfs
for id in 2002.08909v1 2004.04906v3 2005.11401v4 2007.01282v2 2112.04426v3 2208.03299v3 \
          2212.10509v2 2301.12652v4 2302.00083v3 2305.06983v2 2310.11511v1 2403.14403v2; do
  curl -sL "https://arxiv.org/pdf/$id" -o "$id.pdf"
  sleep 3   # arXiv asks for a delay between automated requests
done
shasum -a 256 *.pdf   # sha256sum on Linux; shasum works on macOS too
```

The IDs are versioned on purpose: an unversioned ID always resolves to the latest
version, so it would stop matching the hashes above as soon as an author posts a
revision.

## About the chapter

Every claim in `chapter.tex` is supported by the paper it cites; the text ships clean. Seeded errors for debugging are added separately, so that the difference between a planted error and a real one is always known.

Three lines cite **two papers at once** and generalise slightly beyond what either
states on its own: "Taken together, these systems show a shift...", "Better retrieval
translates into better answers" and "A system can also be assembled from a frozen
generator and a replaceable index". A strict judge may reasonably return
`PARTIALLY_SUPPORTED` for these.
They are kept because a real thesis contains such sentences and the auditor has to
behave sensibly on them; they are not planted errors. Statements about this thesis
itself carry no citation at all, so that no claim is cited to a paper that cannot
support it.

Two conventions matter for the tools:

- **One claim per line.** Line numbers join the system's `claim_audits.line_start` to the labels, so inserting or reflowing a line renumbers everything after it.
- **`\cite` forms vary on purpose:** single-key (`\cite{lewis2020rag}`) and multi-key (`\cite{karpukhin2020dpr,guu2020realm}`), with citations both mid-sentence and sentence-final, so that W1-12's golden-file tests cover more than one shape.

The chapter is not a contribution of its own; it exists to give the pipeline something realistic to parse, retrieve against and audit.
