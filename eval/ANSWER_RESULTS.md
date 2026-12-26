# Answer results

Run name: `first`. Made by `python -m eval.run_answer_eval`.

## Answers

Waiting for the key: no answer has been saved.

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

Understood by the model, way `signs`: waiting for the key.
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

correct: 2 of 38 rejected
  c29: Sentence 2 states 2, which is not in the articles it cites.
  c36: Sentence 1 states 1, which is not in the articles it cites.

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
