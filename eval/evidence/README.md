# Evidence of the answer exams

What was asked, what was shown and how every verdict was given. All of it was made on 29 December 2026.
**No lawyer and no other person reviewed the verdicts.** All of them come from a language model.

| File | Holds |
|---|---|
| `production-model-answers.jsonl` | 130 questions, the production models (the ones the website uses): answers, citations, verdicts, and the first verdict of the 22 questions asked again |
| `experimental-model-answers.jsonl` | the same 130 questions, the experimental model (`claude-opus-5-6`, never used by the website): the judge's verdict and reason, then the final verdict and its reason |
| `file-coverage.jsonl` | one question from each of the 810 law files, and the first 10 articles found |
| `scripts/` | the scripts of the experimental model exam, its judge and the file coverage, tidied after the run with the same prompts and settings. The judge and the coverage were not run again after the tidying |

`python -m pytest tests/test_evidence.py` counts the numbers again from these files.

## Who answered and who judged
| | Production models | Experimental model |
|---|---|---|
| Understanding and writing | `gemini-3.5-flash-lite`, spare `gemini-3.8-flash` | `claude-opus-5-6` |
| Verdicts | one reading by `claude-opus-5-6`, which saw the reference answer; not blind | first `experimental_model_judge.py` with `claude-opus-5-6`, medium effort, one call for each answer; then a second check |
| Second check | none | `claude-opus-5-6` again, in the working session that ran the exam, only on what the judge called wrong; not blind and not independent |
| Reasons kept | for the wrong ones only | for all 130 |
| Code | commit `c62afa7` | the same prompts and search, with the two guard fixes of commit `49e9184` |

In the experimental model exam the writer and the judge are the same model, so the judge may miss its own kind of mistake.
Answers with a status of "not in the library", and answers held back by the guard, need no judge: they are right only
when the question has no answer in the library.

## Results
| | Production models | Experimental model, judge alone | Experimental model, after the second check |
|---|---|---|---|
| Shown answers that are correct | 100 of 102 | 99 of 110 | 107 of 110 |
| Rightly said "not in the library" | 19 | 19 | 19 |
| **Right in all** | **119 of 130 (91.5%)** | **118 of 130 (90.8%)** | **126 of 130 (96.9%)** |

The production column had only the more lenient kind of reading, so do not compare it with the judge alone.

## Why the judge and the final verdict differ
The code gives the writer more than the text of an article: the dates of the law, and the full names of the bodies it
shortens, read from article 1 of the same law (`body_names`). `experimental_model_judge.py` did not give these to the judge.
So the judge called a sentence unsupported when it said, for example, that "the Minister" is the Minister of Economy.
In 8 answers this was the main complaint. Each name or date was then looked up in the library and found.

| Question | Judge said is not in the articles | Where the library says it |
|---|---|---|
| q01, q02, q35 | who the competent authority of endowments is | `federal-law-5-2018-art-1` |
| q32 | the Minister is the Minister of Environment and Water | `federal-law-7-2015-art-1` |
| q75 | what the health authority is | `federal-decree-law-4-2016-art-1` |
| q115 | the Minister is the Minister of Economy | `federal-law-15-2020-art-1` |
| q92 | decision 130/1997 ends on 2027-01-01 | the dates of the law, and `cabinet-decision-174-2026-art-130` |
| q109 | decision 157/2025 is in force from 2025-11-15 | the dates of the law |

- In q01, q02, q32, q35, q75 and q115 the name is right, but the answer does not cite article 1, where it is written.
  A reader who opens the cited article alone does not find it. Counted strictly as a citation mistake, they stay wrong.
- q92 is the most open to debate: the fine is right (400 dirhams), but naming the older 100 dirhams may confuse a reader.
- q53, q74 and q98 stayed wrong after the second check. q107 is wrong because the article was not found.
- The second check looked only at the "wrong" verdicts, so it could only raise the number. The 99 "correct" ones were
  read once in the working session as well, and no reason was found to change them.

## File coverage is not answer correctness
`file-coverage.jsonl` measures the search alone: is the article that the question was written from among the first 10
found? It was in 785 of 810 (96.9%), and in the first 5 in 754 (93.1%). No answer was written or judged. That 96.9% is
the same as the exam number above is a coincidence. `claude-sonnet-5-6` wrote each question from the article itself, so
the questions are easier than those of real visitors, and the search ran without the reranker and the direct lookup.

## Run again
From the main folder of the repository:
```bash
python -m eval.evidence.scripts.experimental_model_exam answer --output /tmp/replay.jsonl   # saved calls only, no model
```
The replay gave the same status and the same words for all 130 answers. It and the full records need files that stay
on the author's computer in `eval/results/`, because they hold law texts, so a fresh copy of the repository can count
the verdicts again but cannot replay the exam. Their SHA-256:

| File | SHA-256 |
|---|---|
| `answers-final.jsonl` | `e85dfb7488abfc80beb4b521f18abd518f338696788d9239a88bbb8cff5b43c4` |
| `answers-ideal.jsonl` | `364d995076d2101baf2c64f55d93037eaa0c4c3f8b2b505f386e2622cb165d64` |
| `experimental-model/ideal_cache.jsonl` | `13a6dab6f47781ce699a7286b3c0b22ed79193711ff2a88b9479b7c584abd69b` |
| `experimental-model/ideal_searches.jsonl` | `2fede6eae97020e6a4d4871eb37c24b25ea8cb885ed0d5976de8bbc49a372584` |
| `experimental-model/judge_ideal.json` | `400115f1c626a050b3b7080e30bed54874a71db744c57c57560655c171c0612b` |
| `answers-final-first-run.jsonl` | `63ea92a3b0174a72de312c198e6068c0d3f6fcbe41eee88ced6fe36515902506` |
| `experimental-model/coverage_results.jsonl` | `5c13c2b60329e216136af2e8929a91ea904cfe99a8fd8882f80a41357a772436` |

A new run with live calls would not give the same words, so its numbers may differ.
