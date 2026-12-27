# Retrieval results

- The line `dense` is history: 60 questions (40 with an answer), 37 laws, results are chunks.
- The newer lines: 130 questions (110 with an answer, so one question is 0.9%), 810 laws, results grouped by article.
- Repealed articles are left out of the search, except for the questions of type `repealed`.
- The answers were checked against the text of the laws, not by a lawyer.
- A commit ending in `-dirty` means the run had changes that were not committed yet.
- Peak memory is the peak RSS of the whole run; the measured memory footprint with both models is about 7.2 GB.

| Name | Date | Commit | Hit@1 | Hit@3 | Hit@5 | Hit@10 | MRR | Avg time | Peak memory |
|---|---|---|---|---|---|---|---|---|---|
| dense | 2026-12-23 | ddc26e4-dirty | 77.5% | 85.0% | 87.5% | 92.5% | 0.819 | 0.079 s | — |
| dense-810 | 2026-12-26 | 6be86b4-dirty | 52.7% | 64.5% | 68.2% | 70.9% | 0.597 | 0.286 s | 2,470 MB |
| bm25-only | 2026-12-26 | 6be86b4-dirty | 22.7% | 37.3% | 39.1% | 44.5% | 0.304 | 0.054 s | 2,694 MB |
| hybrid | 2026-12-26 | 6be86b4-dirty | 43.6% | 60.9% | 67.3% | 75.5% | 0.537 | 0.307 s | 2,686 MB |
| hybrid-rerank-3 | 2026-12-26 | 6be86b4-dirty | 56.4% | 60.9% | 67.3% | 75.5% | 0.613 | 1.087 s | 2,267 MB |
| hybrid-rerank-5 | 2026-12-26 | 6be86b4-dirty | 56.4% | 67.3% | 67.3% | 75.5% | 0.626 | 2.617 s | 2,689 MB |
| hybrid-rerank-10 | 2026-12-26 | 6be86b4-dirty | 57.3% | 73.6% | 75.5% | 75.5% | 0.650 | 3.139 s | 2,698 MB |
| hybrid-rerank-10-full | 2026-12-26 | 6be86b4-dirty | 57.3% | 73.6% | 75.5% | 75.5% | 0.650 | 8.365 s | 2,543 MB |
| dense-rerank-10 | 2026-12-26 | 6be86b4-dirty | 53.6% | 69.1% | 70.9% | 70.9% | 0.609 | 1.872 s | 2,695 MB |
| direct-lookup | 2026-12-26 | 6be86b4-dirty | 67.3% | 82.7% | 84.5% | 84.5% | 0.745 | 3.473 s | 2,184 MB |
| direct-lookup-max3 | 2026-12-26 | 6be86b4-dirty | 67.3% | 82.7% | 84.5% | 84.5% | 0.745 | 3.103 s | 2,460 MB |
| cpu-full | 2026-12-26 | b31d4b0 | 67.3% | 82.7% | 84.5% | 84.5% | 0.745 | 8.882 s | 3,454 MB |
| faster-search | 2026-12-27 | b31d4b0-dirty | 68.2% | 81.8% | 84.5% | 85.5% | 0.750 | 5.334 s | 3,152 MB |
