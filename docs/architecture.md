# Sanad architecture

Sanad answers questions about UAE federal laws.
It answers only from its own library. Every answer written from the library has at least one citation (law name and
article number), and plain code checks its amounts, durations, percentages, dates, and article and law numbers against
the cited articles. It says clearly when the answer is not in the library, and adds a "not legal advice" notice.

This file describes the system as it is built: **what** each layer does, with which method and which numbers.
Where a measurement decided a choice, the number and the reason are given.

## 0. Overview

### Layers

| Layer | Name | Code | State |
|---|---|---|---|
| A | Law preparation (data ingestion) | `ingestion/` | in use |
| B | Chunking | `ingestion/chunker.py` | in use |
| C | Embedding and index | `retrieval/`, `scripts/build_index.py` | in use |
| D | Search (retrieval) | `retrieval/` | in use, measured |
| E | Input guard | `guardrails/pii_masker.py`, `prompt_defense.py` | in use |
| F | Question understanding and memory | `agent/understand.py` | in use, measured |
| G | Routing and the team (multi-agent) | `agent/graph.py`, `report_team.py` | in use; the team was never measured against one writer |
| H | Answer writing (generation) | `agent/answer.py`, `model/` | in use, measured |
| I | Output guard | `guardrails/policy_guard.py` | in use, measured |
| J | Server, website and database | `api/`, `ui/`, `database/` | in use |
| K | Evaluation and monitoring | `eval/`, `monitoring/` | see `eval/RESULTS.md` and `eval/ANSWER_RESULTS.md`; monitoring on Langfuse |
| L | Deployment | `website/`, `Dockerfile`, `docker-compose.yml` | pages on Vercel, answers from a laptop behind a tunnel; the containers ran on GitHub without models or laws |

### Path of one question

```
question
  -> J limits                 session, IP address, day
  -> E input guard            mask personal data, stop prompt injection
  -> F understand             one model call: type, language, audience, law and article, full question in formal Arabic
  -> G route
       greeting / out of scope -> fixed reply
       simple question         -> D search -> H one writer
       big request             -> researcher (D) -> analyst -> writer -> reviewer (sends back twice at most)
  -> I output guard           plain code, on the complete answer
  -> J show the answer word by word, then the law panel
```

### Rules for every layer

- Text shown to users is formal Arabic, or English when the question is in English. Never a dialect. Law names stay in
  Arabic everywhere, with an English type line in the English pages.
- Every model name, number and limit below lives in `config/settings.py`, never inside a function.
- Every call to Gemini goes through one file, `model/llm_client.py`.
- API keys and the secret salt for hashes stay in `.env`. The site laws, the index and the models are never committed.
- Local models are read from the shared folder `../shared-models/`, read only. Sanad never downloads them.

---

## A. Law preparation (data ingestion)

**Input:** `data/site_laws/` (812 laws in 16 categories: `index.json`, one JSON and one PDF per law, 283 table PDFs).
**Output:** one clean JSON file per law, `data/processed/laws/<doc_id>.json` (fields, articles as ordered lines, issuing
articles, annexes). Chunking, the law pages and the writer all read these files.

- **Article text** comes from the site page JSON (`parts`: `<h4>` titles, `<p>` paragraphs, `<br>` between clauses).
  - The words «المادة (N)» can be anywhere in the heading, after a section name, with tatweel, or as a word («الثانية»).
  - The «النصوص السابقة» note inside a heading is removed from the title and kept as the `modified` mark of that article.
- **PDF files** are used only for: annexes, annex tables, and the articles of the issuing decree.
- **Issuing decree articles** get their own ids, `<doc_id>-issue-art-<n>`, so they never collide with the attached
  law, which starts again at article 1. Examples: 41/2024 has 255 articles and 25/2025 has 1422, plus the issuing ones.
- **Tables:** every row becomes one sentence, "column: value". This covers HTML tables inside an article (124) and
  annex tables in PDF files. Every row carries the table caption and the column names. A table found in both places is
  taken once, from the page. A row with an empty number cell but all its other cells filled is a new row under the same
  number, so two fines are never joined at a page break.
- **Annexes that are images:** 27 of the 283 table PDFs have no text at all (measured 2026-12-25). They are not read
  (no OCR). The law, and every article that mentions the annex, get `has_image_annex = true` and `annex_url`: the direct
  link of the annex when the site gives one, otherwise the official link of the law.
- **Article numbering** follows the site.
- **HTML reading:** `beautifulsoup4`. The parser built into Python needs a class, and this one stays readable.
- **Fields on every article:** law name, short law name, type, number, year, category (exactly as on the site), status,
  issue date, effective date, last update, number of amendments, `modified` flag, `repealed_by` and its date,
  `has_image_annex`, `annex_url`, official link, part, chapter, article number, article title.
  No page numbers: the citation is the official link.
- **Dates and repeal:** the site marks all 812 laws «ساري», but 5 of them take effect in 2027 and 35 have no effective
  date. The effective date is compared with today when the question is asked. A missing date is said to be missing, never
  guessed. `repealed_by` is filled only from an explicit «يُلغى ... رقم (N) لسنة Y» that matches a law in the index.
  A regulation is never taken as repealed because its parent law was.
- **Comparison:** page text against PDF text, article by article. The site text is the one used and shown.
  Every difference goes to a review list. Numbers, amounts, durations and negation words come first.
  Nothing is corrected silently.
- **Scanned pages** without text go to their own list.
- **A law that stops** does not stop the others. It stays in the website list with its reason and its official link.

**Checks:** indexed laws + laws stopped for a written reason = 812 (810 + 2); the numbered article headings of every law are
all there and in sequence (مكرر included); no duplicate `article_id`. The `articles` number in `index.json` is not used
for this check: it counts headings, not articles (page 4011 has 1735 there and 1422 articles).

## B. Chunking

Hierarchical, structure-aware chunking. Not a plain recursive split by characters, which cuts a clause in half or
mixes two articles and makes the citation wrong.

1. One article = one chunk, when it fits.
2. A longer article is split by its clauses.
3. A longer clause is split by sentences.
4. Size (word boundaries) is the last resort.

| Setting | Value |
|---|---|
| Largest chunk, header included | 512 tokens |
| Overlap | the last clause or sentence repeated, only if it is 76 tokens or less (15%) |
| Overlap scope | between parts of the same article only, never for tables |
| Header on every chunk | law name, part, chapter, article number and title |
| Two texts per chunk | `search_text` (with the header), `display_text` (the original text) |

**Measured on the built chunks:** 25,748 chunks from 19,547 articles and annexes; 94.7% of them are one whole chunk; the largest chunk has 512 tokens.

## C. Embedding and index

- **Meaning vectors:** `bge-m3` from `../shared-models/bge-m3`, 1024 numbers, normalized, cosine distance.
- **Word vectors (BM25):** a sparse vector saved on the same point, so changing the word search does not mean
  embedding everything again. `k1 = 1.2`, `b = 0.75`, with the IDF modifier of Qdrant.
- **Text normalization, for the BM25 copy only:** أإآ to ا, ى to ي, ة to ه, no diacritics or tatweel,
  Arabic digits to 0-9, and the prefixes ال / وال / بال / فال / كال / لل removed when 3 letters or more remain.
  The displayed text is never touched.
- **Precision:** half precision (fp16) for the index and for the questions. It was accepted after 200 chunks were embedded
  both ways (`scripts/compare_precision.py`) with an average cosine similarity of 0.999998.
- **Store:** Qdrant in local mode, one collection, two named vectors (`dense`, `bm25`). Preambles are not indexed.
- **When to move to a Qdrant server:** when the search part without the reranker takes more than 0.5 seconds, or when the
  one-program lock of the local mode blocks the work. Only `open_vector_store` would change.
- **Building:** 4 texts at a time, every batch saved at once. A second run skips every chunk whose `text_hash` is
  already saved, refreshes its changed fields, and deletes points whose chunk no longer exists.
  A full build takes about 45 minutes on the laptop. A build that is stopped in the middle goes on from where it was.

## D. Search (retrieval)

`search_laws` stays the only entry point.

1. **Direct lookup.** The question has an article number and a law matched clearly (number and year, or its short name):
   that article comes first. If the name matches a law and its executive regulation, both come, the law first.
   No law matched, or several unrelated laws: the normal search is used. This is plain code, used by the search and with the output of F.
2. **Two searches:** 30 candidates by meaning and 30 by words.
3. **Merge:** RRF, equal weights, `k = 60`. Chunks of the same article become one result, keeping the best chunk.
   The meaning-only baseline is grouped the same way.
4. **Rerank:** `bge-reranker-v2-m3` from `../shared-models/` reads the question with the best chunk of each of the
   first N articles of the merge and the first N of the meaning search, not with the full article. `max_length = 640`, so a full chunk
   and a normal question both fit. The rest keep their merged order. It runs in full precision on the CPU, where fp16 was much slower.
5. **Result:** the best 5 articles. The writer gets the **full article**. An article above 1,500 tokens gives the
   best found chunk with the one before it and the one after it, and the next found chunk that is not one of them,
   because the answer of a long table can be in another part than the best one.

**Repealed articles** (repealed by their own text, or `repealed_by` with a date that has passed) stay out of the normal
search. They appear only in direct lookup or when the question is about the past, always marked as repealed.

**Light second search:** F also gives one short phrase naming the act or duty in the words of a law. When no article was
asked by number and the best reranker score is under 0.6, this phrase is searched by meaning and words, without the
reranker (which pushes these articles down against the long question), and the new ones of its best 5 are added after
the first 5, which do not change. The research of the team does not use it.

**Choosing N:** 3, 5 and 10 were measured. N = 10 gave the best Hit@5 (75.5%, against 67.3%) and MRR, because only it can
bring a new article into the 5, so it was kept although it is slower.

**Every addition was measured alone** (words, merge, reranker, direct lookup, at most 3 articles from one law): one line each
in `eval/RESULTS.md`. The limit of 3 articles from one law changed nothing, so it was removed. The light second search was
added after the last of these runs, so its effect on Hit@5 is not measured.

## E. Input guard

Plain code, before any call to Gemini and before any logging.

- **Personal data (PII masking):** Emirates ID, phone, email, IBAN and card numbers are replaced with a label
  such as `[رقم هوية]`. Emirates ID: the full 784-YYYY-NNNNNNN-N format, with or without dashes. IBAN: its checksum.
  Cards: the Luhn rule. So ordinary long numbers stay.
  Law numbers, article numbers, years and amounts must never be masked.
  Only the masked text goes to memory, the database, the logs and Gemini.
- **Prompt injection:** a list of Arabic and English patterns, checked on a copy without invisible characters, diacritics
  and tatweel. A match gives a fixed reply with no model call. The list is only the first layer: the writer has no tools,
  and guard I checks what it wrote.
  Law text and the question always reach the model marked as data, not as instructions.
- **Length:** 1,000 characters at most. An empty question is refused.

## F. Question understanding and memory

**One Gemini call with structured output:** question type (greeting, simple, big request, out of scope), language,
law name / number / year and article number when mentioned, whether it is about the past, the audience, and the full
question rewritten in formal Arabic legal words.

**Audience:** the group the user mentioned (private sector worker, federal employee, domestic worker, seafarer...), or
"not mentioned". The rewrite never adds a group, or any fact, that the user did not say.

**Memory**
- Plain code looks for signs of a follow-up: it starts with a word like «وماذا», «وهل», «طب», «طيب», «ولو», or points back
  («ذلك», «هذه الحالة»), or has 4 words or fewer.
- With a sign and an earlier conversation: the last 3 messages go with this call.
- Without a sign: no old message is sent.
- If the model says the question is incomplete, it is asked once more with the last 3 messages.
- The writer (H) never sees old messages, only the full rewritten question.
- Old messages are never sent with every question. In the follow-up test of K, 28 of 30 were understood this way.

**If it fails or takes more than 20 seconds:** continue with the original question on the simple route,
with the audience as "not mentioned".
**Greeting and out of scope:** a fixed reply, no writing call.

## G. Routing and the team (multi-agent)

LangGraph draws the steps as a fixed map. The model never invents a step.

- **Simple question:** one writer. 2 model calls: understand, write.
- **Big request** (a comparison or a report):
  - **Researcher** splits it into 4 questions at most (1 call), then runs `search_laws` for each.
  - **Analyst** puts the findings side by side (1 call).
  - **Writer** writes (1 call).
  - **Reviewer** checks the draft against the articles (1 call) and sends it back twice at most (2 calls each time).
- **Limits:** 9 model calls including understanding, 120 seconds, and 3 big requests a day for one session.
  If the guard rejects a draft at the limit, there is no rewrite: the fixed sentence and the found articles are shown.
- **A draft the reviewer rejected is never shown.** The fixed sentence and the found articles are shown instead, with the
  reason `reviewer_rejected` when no send-back is left, or the reason of the failure (`limit`, `call_limit`, `deadline`,
  `llm_failed`) when the correction or its second review could not be made.
- **A reviewer that fails has rejected nothing:** if it never rejected a draft of this request, the draft goes to the
  output guard alone. The guard may still ask for one rewrite after the approval; that rewrite is not reviewed again.
- With `USE_REPORT_TEAM=false` a big request goes to the one writer.

## H. Answer writing (generation)

- **Model:** `gemini-3.5-flash-lite`. **Spare:** `gemini-3.8-flash`. The two were swapped on 2026-12-26, because 3.8 did not
  answer in time.
- **Thinking level:** low for F, medium for writing. Do not send `temperature`, `top_p` or `top_k`.
- **Timeout:** the main model once (at most half of the time left, and never over 20 seconds), then the spare model once.
  When any of the two was busy (503) or timed out and there is time left, both are tried once more after 4 seconds, also
  when the spare model has reached its free limit (429). A simple question has 60 seconds in total, all calls included;
  after that the user gets the fixed sentence and the found articles.
- **Structured output:** `lead` (short answer) and `body` (details), each a list of sentences, every sentence with its own
  `citations` (article id and clause); `found` (true or false).
- **What it receives:** the question, the audience, and the articles with their law, year, effective date and annex fields.
- **No tools:** the writer can only write text.
- **Prompt rules:**
  - Only from the given articles. Every claim has a citation, and every sentence with a number has its own.
  - The answer is not there -> `found = false`.
  - The writer states the rule and does not calculate.
  - **Different groups are not a conflict.** Laws for different groups each keep their own rule: the answer says which
    group each one covers.
    When the audience is not mentioned and the labour law is among the found articles, the answer comes from it alone and says it
    is for private-sector workers. The answer covers only what was asked, usually in one or two sentences.
  - **A real conflict** is two laws in force about the same people and the same subject. The newer one is stated first and
    the older one is mentioned. If it is not clear that the two cover the same people and the same subject, both are shown
    without choosing.
  - A law that has not taken effect yet is named with its date. A repealed article is named as repealed.
  - `has_image_annex` and the detail is in that annex -> the answer says the details are in an image annex and gives
    `annex_url`, instead of "not in the library".
  - Formal Arabic, or English for an English question.
- Prompts live in `model/prompts.py`, each with a version number that is saved in the log.

## I. Output guard

Plain code on the complete answer, before anyone sees a word of it.

1. Every citation is one of the articles the search returned.
2. Every law name appears with its own article number.
3. Every sentence with an amount, duration, percentage or date has its own citation, and the number exists in **that**
   article. A number found only in another article, or only in the question, is rejected.
   Numbers in words («ثلاثة أشهر»), Arabic duals («يومان») and English number words count as numbers.
   List numbers, article numbers and clause numbers are not checked as amounts.

The code is in `guardrails/policy_guard.py`. A clause that is not found in the article is shown without a highlight.
This guard checks numbers, not meaning: a right number on the wrong case can pass, and none of 6 such examples was caught.

**On rejection:** one rewrite with the reason. A second rejection gives a fixed sentence, then the found articles.
**Target:** fewer than 5% of correct answers rejected. In the answer exam it was 5.7% (6 of 106), before the last two fixes.

### What the user gets when something fails

| Problem | Result |
|---|---|
| Understanding fails | the original question continues on the simple route |
| Gemini fails, or the daily limit is reached | a fixed sentence, then the found articles |
| The output guard rejects twice | a fixed sentence, then the found articles |
| Nothing relevant is found | a clear "not in the library" reply, with the competent authority when it is on the fixed list |
| The detail is in an image annex | the answer says so and gives the link of the annex |
| A simple question passes 60 seconds | a fixed sentence, then the found articles |
| The team reaches its limit | the last draft if the output guard accepts it, otherwise a fixed sentence, then the found articles |

**Competent authority:** a short fixed list of authorities, with links from official websites only, each with the date it was
checked. The model never writes an authority or a link itself.

## J. Server, website and database

### Server
FastAPI. The models load once. Endpoints: `POST /ask` (question, conversation id, language), `POST /feedback`,
`GET /conversations/{id}`, `GET /laws`, `GET /laws/{doc_id}`, `GET /health`.
`/ask` sends events (SSE): `stage`, `ping`, `word`, `citations`, `done`, `error`.

**Limits**

| Limit | Value |
|---|---|
| One session | 10 questions a minute |
| One IP address | 30 questions a minute, and at most 5% of the daily limit (10 questions) |
| Big requests | 3 a day for one session |
| Everyone | 200 questions a day; the real free limit of Gemini was not measured |

Above a limit: 429 with a clear message that says which limit and when to try again. A question whose worker cannot
start gets 503 and is not counted in any limit. The IP is saved only as a salted
hash. Proxy headers such as `X-Forwarded-For` are trusted only when the request comes from our own proxy.

**Session:** the token is `secrets.token_urlsafe(32)` in an `HttpOnly`, `Secure`, `SameSite=Lax` cookie, never in a URL.
The database keeps only its hash. Every endpoint that takes a conversation or a message checks that it belongs to that
token, otherwise 404.

**Waiting time:** the server, the proxy and the page all wait longer than 120 seconds. While `/ask` works it sends a small
`ping` event, so a big request is not cut.

### Website
The approved design in `docs/design/`, unchanged: 4 pages (home, chat, library, law), Arabic
and English, desktop and phone. Dark mode is for the chat page only, as in the design. Plain HTML, CSS and JavaScript
served by FastAPI. Categories are exactly those of the site, in the order of the design's shelf.

**Safe text:** anything from the model, the laws or the user is shown with `textContent` only, never `innerHTML`.
Law tables are built cell by cell from the clean law files.

**Law page, content the pictures do not show,** in the same style: issuing articles first, annexes last, plain tables, an
untitled article shows its first words, and moving between articles goes by position, not by number. An image annex shows its link.

### Order on the chat page
1. While working, the three sentences of the design: «يصوغ السؤال بلغة القانون», «يقرأ المواد الأقرب إلى سؤالك»,
   «يراجع الأرقام على النص الأصلي». The English page uses its own three sentences.
2. The answer is complete and checked **before** the first word appears. Then it is shown word by word:
   about 40 milliseconds a word, never more than 4 seconds for the whole answer. The page does the timing; the server
   sends the words without delay.
3. The law never appears before the answer.
   - **Desktop:** after the last word, the law panel slides in from the side on the cited article (380 ms).
     A new question closes the old panel first.
   - **Phone:** after the last word, the article button appears. The panel rises from the bottom when it is pressed.
4. With reduced motion turned on, the answer appears at once and the panel opens without movement.

### Database
PostgreSQL with `psycopg` and plain SQL, in `database/`. No ORM: 6 small tables do not need one, and the SQL stays readable.

| Table | Holds |
|---|---|
| `users` | id, hash of the session token, created at |
| `conversations` | id, user, title, created at, updated at |
| `messages` | id, conversation, role, masked text, rewritten question, route, status, seconds, created at |
| `citations` | id, message, article id, law name, article number, clause, official link, position |
| `feedback` | id, message, helpful or not, created at |
| `daily_usage` | day, user, salted hash of the IP, questions, big requests, model calls |

Deleting a conversation in the database deletes its messages, citations and feedback. The design has no delete button, so
there is no delete endpoint. The per-minute limits are counted in the memory of the server; the daily ones in `daily_usage`.
Law texts stay in files and Qdrant, not in PostgreSQL.

## K. Evaluation and monitoring

**Search evaluation:** 130 questions over the 16 categories, 110 of them with an answer. Hit@1, 3, 5, 10 and MRR.
- The old line `dense` (Hit@5 = 87.5%, 37 laws) stays as history. The first measurement on the
  whole library, with results grouped by article (`dense-810`, Hit@5 = 68.2%), is the baseline.
- Every expected article is checked against its text. This is not a lawyer's review, and the
  results file says so.

**Answer evaluation:** correct article cited, "not in the library" said when it should be, correct answers rejected
by mistake, and answers with a right number on the wrong case that passed the guard. Answers are saved, so a second run
makes no new model calls.

**Follow-up test:** short follow-ups such as «وماذا عن المرضية؟», «والبحّار؟» and «هل تُرحّل؟», and new unrelated questions
asked after another question: 30 in all.

**Monitoring:** Langfuse gets numbers and names only: time of every step, model, tokens, error type, status, route,
language, prompt versions, number of rejections, and the ids of the articles found and cited. The question, the earlier
messages, the prompts, the law texts, the answer and the text of a rejection are never sent, even masked, and no setting
turns them on. The search is one step, without a separate time for each of its parts. Langfuse works out the
cost from the tokens at paid prices, thinking tokens included. The key of the server may send traces but not read them,
so they are read on the website of Langfuse. If Langfuse is down, the answer still works.

**Numbers are written as they came out.** Questions and labels are never changed to raise a number.

## L. Deployment

- **Docker:** the image is built on GitHub, not on the laptop. Models, index and law data stay outside the image.
- **CI/CD:** tests on every push; the containers ran on GitHub without models or laws. The pages are published on
  Vercel from the branch `production`, and the answers come from a laptop. Free hosts are compared in [hosting.md](hosting.md).
- **Place:** the laptop of the author, with the website on Vercel. Measured on the development laptop, whole process: CPU at full precision, peak memory footprint 3.2 GB
  and peak resident memory 4.5 GB; laptop GPU at half precision (fp16), footprint 7.5 - 7.6 GB and resident 2.5 - 2.6 GB.
  Plan for at least 6 GB for the server ([hosting.md](hosting.md)).
- **Proxy:** its timeout is longer than 120 seconds, and it passes the events of `/ask` without holding them back.

---

## Not in the project

An admin dashboard, a chat widget for other websites, an Arabic BERT classifier, an MCP server, and a trained or fine-tuned
model.

## Decisions made by measurement

| Point | Decision |
|---|---|
| Half or full precision for `bge-m3` | from 200 chunks: fp16 for the index and, on the CPU too, for the questions (2026-12-27): 0.7 s instead of 3.2 s, because the two full models did not fit in 8 GB |
| N for the reranker | 10, as in layer D. From 2026-12-27 the first 10 of the meaning search too, about 14 articles: merging pushed down articles only that search finds |
| Half or full precision for the reranker | full, on the CPU (2026-12-26); fp16 only on the GPU of a Mac. Hit@5 was 84.5% both ways |
| At most 3 of the 5 articles from one law | removed, same results |
| Which old messages go with a question | the last 3, only with a follow-up sign or an incomplete question |
| Daily limit for everyone | 200, chosen carefully: the real free limits of Gemini were not measured |
| Langfuse cloud or local | cloud, in use since 28 December 2026 in the US region (self-hosting needs 4 cores and 16 GiB) |
| Hosting place for the server, the models and PostgreSQL | the laptop, with the website on Vercel (`docs/hosting.md`) |
