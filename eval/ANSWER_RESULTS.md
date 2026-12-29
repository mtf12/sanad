# Answer results

Run name: `final`. Made by `python -m eval.run_answer_eval`.

## Answers

Setup: `{"understand_prompt": "understand-3", "write_prompt": "write-4", "models": ["gemini-3.5-flash-lite", "gemini-3.8-flash"], "search": {"meaning": true, "words": true, "search_candidates": 30, "rrf_k": 60, "rerank_top_n": 10, "reranker_fp16": false, "reranker_max_length": 640, "direct_lookup": true}, "second_search": {"below": 0.6, "articles": 5}}`

The verdicts were given by a language model (`claude-opus-5-6`) that read each answer against the reference answer and the text of the articles, in one reading and not blind; no lawyer or other person reviewed them. The run `final` had 300 seconds for each question because the laptop is slow; the website gives 60. The question understanding failed for 22 questions because Gemini was busy; after a fix of the second try, all 22 were asked again once, and their new answers replace the old ones, right and wrong alike. The run was made before the guard learned to compare time units and to accept a repealed article with the law that repealed it, so the numbers are history and not a measure of the current code.

| Measure | Value |
|---|---|
| Questions answered | 130 of 130 |
| Right in the end (judged by a language model) | 119 of 130 (91.5%) |
| Shown answers that are correct (judged by a language model) | 100 of 102 (98.0%) |
| Right article cited | 100 of 110 |
| "Not in the library" said when it should be | 19 of 20 |
| "Not in the library" said wrongly | 7 of 110 |
| Written answers rejected by the guard | 6 of 108 |
| Correct answers rejected (judged by a language model, target under 5%) | 6 of 106 (5.7%) |
| Right number on the wrong case that passed (judged by a language model) | 0 of 102 (0.0%) |
| Fallbacks | 2 {'rejected': 2} |
| Average seconds | 20.0 |
| Longest seconds | 61.5 |
| Over 60 seconds | 2 |
| Model calls | 268 (11 to the spare model) |

### Rejected answers

- q34 attempt 1 (correct): Sentence 1 names article 45 that it does not cite from that law. Answer: المادة 45 ملغاة وليست سارية المفعول بموجب القانون رقم (5) لسنة 2008م.
- q34 attempt 2 (correct): Sentence 1 names article 45 that it does not cite from that law. Answer: المادة 45 ملغاة بموجب القانون رقم (5) لسنة 2008م.
- q73 attempt 1 (correct): Sentence 1 states 20, which is not in the articles it cites. Answer: Civil marriage requires that both parties are at least (21) one and twenty Gregorian years old, possess legal capacity, the marriage is between a male and a female, and both expressly consent to it. Additional conditions include that the marriage is not between prohibited relatives up to the third degree, not between an adopted child and foster parents or their natural children, and signing the disclosure form. Procedures require submitting the application along with identity, residency, and age documents to the documentation judge, and the judge ratifies the contract after verifying conditions and holding a hearing for the spouses' consent.
- q88 attempt 1 (correct): Sentence 2 states 1, which is not in the articles it cites. Answer: The Crimes and Penalties Law punishes with a fine not exceeding (5,000) five thousand Dirhams anyone who exhausts, tortures, or mistreats a domestic or tamed animal, or abstains from caring for it when its care is incumbent upon him. The Animal Welfare Law punishes with imprisonment for a term not exceeding one year and a fine not exceeding (200,000) two hundred thousand Dirhams, or either of them, anyone who causes damage, harm, pain, or annoyance to animals.
- q88 attempt 2 (correct): Sentence 2 states 2, which is not in the articles it cites. Answer: Under مرسوم بقانون اتحادي رقم (31) لسنة 2021 بإصدار قانون الجرائم والعقوبات, anyone who exhausts, tortures, or mistreats a domestic or tame animal, or fails to care for it, is punished with a fine not exceeding (5,000) five thousand dirhams. Additionally, under قانون اتحادي رقم (16) لسنة 2007 في شأن الرفق بالحيوان, anyone who causes harm, injury, pain, or annoyance to animals is punished with imprisonment for a term not exceeding a year and a fine not exceeding (200,000) two hundred thousand dirhams, or one of these two penalties.
- q117 attempt 1 (correct): Sentence 1 states 1, which is not in the articles it cites. Answer: Article 18 addresses consecutive working hours, prohibiting an employee from working more than 5 consecutive hours without a rest period or periods totaling at least one hour.

## Big requests: the team against one writer

The expected articles were checked against the law text, not by a lawyer.

| Measure | Team | One writer |
|---|---|---|
| Requests answered | waiting for the key | waiting for the key |

## Search with the rewritten question

Waiting for the key: not measured yet.

## Follow-up questions

Sign rule without a model: 21 of 30 right. Follow-ups missed: 0 of 15. New questions taken as follow-ups: 9 of 15.

- f16: وما عقوبة السرقة؟
- f17: ما ضريبة الشركات؟
- f19: كيف أسجل علامة تجارية؟
- f20: ولو لقيت قطعة أثرية في أرضي أعمل إيه؟
- f21: طب أنا عايز أرفع دعوى مدنية، الرسوم كام؟
- f23: إجراءات الطلاق إيه؟
- f25: وهل تربية الأسود في البيت مسموحة قانونًا؟
- f26: طيب لو جاري بيضرب ابنه، لازم أبلغ؟
- f29: And who has to report a communicable disease?

Understood by the model, way `signs`: 2 of 30 wrong (checked by words).
- f04: طب ولو استقلت؟ -> ما هي أحكام الاستقالة واستحقاقات العامل في القطاع الخاص عند تقديم استقالته؟
- f13: And for keeping a tiger at home? -> ما هي العقوبة المقررة لحيازة أو اقتناء حيوان خططر كالنمور في المنازل؟
Understood by the model, way `last-two`: measured only when the model, with way `signs`, misunderstands more than 1 of 10.

## Output guard without a model

Prepared answers and law sentences, not Gemini answers (`python -m eval.measure_guard`).

```
all articles: 19207
articles: 200, sentences with numbers: 297
rejected with their own article: 0 (0.0%)
rejected with another article: 297 (100.0%)

words after digits compared: 5757, different: 10 (0.17%)
cabinet-decision-36-2022-art-7: (15) خمسة عشر مليون درهماً طوال مدة الشركة -> 1.5e+07
cabinet-decision-12-2000-art-6: (25) خمس وعشرون مليون درهم أو 35% من رأس المال المكتتب فيه أيهما  -> 2.5e+07
federal-law-5-2009-art-10: (10000) مائة ألف درهم أو بإحدى هاتين العقوبتين -> 100000
cabinet-decision-205-2025-art-5: (250) مائتين وخمسين مليون درهم إماراتي -> 2.5e+08
cabinet-decision-1-2022-art-9: (300) ثلاثمائة ألف درهم في حالة الترخيص بوكالة التوسط -> 300000
federal-decree-law-26-2019-art-71: (15) خمسة عشر مليار درهم لغرض دعم المركز المالي للحكومة -> 1.5e+10
cabinet-decision-141-2024-art-7: (25000) خمسة وعشرون درهم -> 25
federal-decree-law-43-2023-art-83: (175) مائة وخمس وسبعون ألف -> 175000
cabinet-decision-66-2022-art-4: (150) مائة وخمسين ألف طن سنوياً لمواد النفط الخام ووقود السفن أو س -> 150000
cabinet-decision-210-2025-art-7: (500) خمسمئة مليون درهم -> 5e+08

correct: 1 of 38 rejected
  c29: Sentence 2 states 2, which is not in the articles it cites.

invented_number: 7 of 7 rejected

other_article: 5 of 5 rejected

question_number: 3 of 3 rejected

wrong_law: 4 of 4 rejected

citation_not_in_results: 3 of 3 rejected

wrong_case: 0 of 6 rejected
  w23: passed
  w24: passed
  w25: passed
  w26: passed
  w27: passed
  w28: passed
```
