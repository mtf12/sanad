# Sanad

Sanad answers questions about the federal laws of the United Arab Emirates, in Arabic and English.
It answers only from its own library. Every answer written from the library has at least one citation (law name and
article number). Plain code checks its amounts, durations, percentages, dates, and article and law numbers against the
cited articles. It says clearly when the answer is not in the library.

**Sanad is not legal advice.** It is not an official service. The official published text of a law is the only reference.

## ملخص بالعربية
سند نظام يجيب عن الأسئلة المتعلقة بالقوانين الاتحادية لدولة الإمارات العربية المتحدة، ولا يجيب إلا من مكتبته.
وتحمل كل إجابة مكتوبة من المكتبة استشهاداً واحداً على الأقل (اسم القانون ورقم المادة)، ويفحص كود عادي ما فيها من
المبالغ والمدد والنسب والتواريخ وأرقام المواد والقوانين بمطابقتها مع المواد المستشهد بها، ويصرّح بوضوح حين لا تكون
الإجابة في المكتبة.
**ما يقدمه سند ليس استشارة قانونية**، والنص الرسمي المنشور هو المرجع عند أي اختلاف.
في امتحان من 130 سؤالاً على Gemini كانت النتيجة صحيحة في 119 سؤالاً (91.5%)، وقد حكم على الإجابات نموذج لغوي قارنها بنصوص المواد، ولم يراجعها محامٍ ولا أي شخص. وعلى الأسئلة نفسها بنموذج تجريبي (`claude-opus-5-6`) لا يستعمله الموقع، كانت النتيجة 118 من 130 (90.8%) بحكم النموذج المصحِّح وحده، و126 من 130 (96.9%) بعد مراجعة ثانية أجراها النموذج نفسه. ولم يُعَد الامتحان على النسخة الحالية من الموقع.

## The problem
The federal laws are public, but a normal question is hard to answer from them. The answer is one article among more than
19,000. People ask in everyday words, the laws use legal words, and the same subject can have a different rule for
each group of people. A general language model answers fluently, but it can invent an article or a number, and the reader
has no way to notice.

## The solution
- **Retrieval first:** the model that writes sees only the articles that the search found, and must cite them.
- **Checks in plain code:** an answer with an unknown citation, or with an amount, a duration, a date or a law number that
  is not in the article it cites, is not shown.
- **No answer is an answer:** Sanad says that the library has no answer instead of guessing.
- **The text beside the answer:** the cited article opens next to the answer, with the link of its official page.

## What is in it
- A library of 812 laws in 16 categories from [uaelegislation.gov.ae](https://uaelegislation.gov.ae):
  810 are searchable and 2 are listed without text (see [docs/data_sources.md](docs/data_sources.md)).
  19,207 articles, 58 issuing-decree articles and 282 annexes, indexed as 25,748 chunks.
- Pages to browse the laws, and a chat page. Arabic and English, desktop and phone:
  <https://sanad-laws.vercel.app> (the chat works only while the author's laptop is on).

![The chat page with an answer and its article](docs/images/chat-page/answered-ar.webp)

## Technology
| Part | Used |
|---|---|
| Language | Python 3.11; HTML, CSS and JavaScript without a framework |
| Server | FastAPI, uvicorn, Server-Sent Events |
| Search | Qdrant in local mode, `bge-m3` vectors, BM25 word vectors, RRF, `bge-reranker-v2-m3` |
| Understanding and writing | Gemini: `gemini-3.5-flash-lite`, spare `gemini-3.8-flash` |
| Steps of a question | LangGraph |
| Reading the laws | BeautifulSoup for the pages, PyMuPDF for the annexes |
| Conversations and limits | PostgreSQL with plain SQL, or memory |
| Monitoring | Langfuse (optional) |
| Hosting | Vercel for the pages, a laptop behind a tunnel for the answers; Docker Compose with Caddy for a server |
| Tests | pytest, GitHub Actions |

## How a question travels
```
question
  -> limits             per session, IP address and day
  -> input guard        masks personal data, stops prompt injection (plain code)
  -> understanding      one Gemini call: type, language, audience, law and article, question in formal Arabic
  -> route (LangGraph)
       greeting / out of scope -> fixed reply
       simple question         -> search -> one writer
       comparison or report    -> researcher -> analyst -> writer -> reviewer
  -> search             meaning + words, merged; the first 10 of the merge and of the meaning search reranked;
                        direct lookup by article number; a light second search when the best score is low
  -> output guard       plain code checks citations and numbers before anything is shown
  -> answer word by word, then the text of the article
```
If Gemini fails or there is no key, the user gets a fixed sentence and the articles the search found.
The full design is in [docs/architecture.md](docs/architecture.md).

## Measured numbers
All measured on one Apple laptop with 8 GB of memory. The test questions were written while building Sanad and
checked against the law texts by a language model. **No lawyer or other person reviewed the questions or the verdicts.**

**The version on the website now has not taken the answer exam.** The exam was made before the last two fixes of the
guard, so its numbers are history.

### Answers: is what the visitor reads right?
| What | Result | Limit of the number |
|---|---|---|
| **Production models (Gemini), right in the end** | **119 of 130 (91.5%)** | 29 December 2026, commit `c62afa7`; one reading by a language model; 300 seconds allowed for each question, the website gives 60; 22 questions were asked twice (see below) |
| Same exam: shown answers that are correct | 100 of 102 | |
| Same exam: a correct article cited | 100 of 110 | questions that have an answer in the library |
| Same exam: correct answers rejected by the guard | 6 of 106 (5.7%, target under 5%) | before the last two fixes of the guard |
| **Experimental model (`claude-opus-5-6`), never on the website** | **118 of 130 (90.8%)** by the judge alone, **126 of 130 (96.9%)** after a second check | the same model wrote, judged and checked again (see below) |
| Follow-up questions understood | 28 of 30 with Gemini (21 of 30 without a model) | the rewritten question is checked by words |

### Search: is the right article among the results?
These numbers say nothing about the written answer.

| What | Result | Limit of the number |
|---|---|---|
| A correct article in the first 5 (Hit@5) | 84.5% (baseline 68.2%) | 110 questions that have an answer, so one question is 0.9%; 27 December 2026, before the light second search was added |
| A correct article in the first 10 (Hit@10) | 85.5% (baseline 70.9%) | the same run |
| Mean reciprocal rank | 0.750 (baseline 0.597) | the same run |
| Average time | 5.3 seconds | the same run; much slower when the machine swaps |
| One question from every law file, its article in the first 10 | 785 of 810 (96.9%) | easy questions, written by a language model from the article itself; without the reranker and the direct lookup |
| Law files found in the index | 810 of 810 (25,748 of 25,748 parts) | every file of the 16 categories |

### Guard: does the plain code catch wrong numbers?
Measured on the current code, with prepared sentences and not with answers of the website.

| What | Result | Limit of the number |
|---|---|---|
| Correct law sentences rejected | 0 of 297 | sentences copied from the law |
| Sentences given the wrong article, rejected | 297 of 297 | the same sentences |
| Prepared correct answers rejected | 1 of 38 (2.6%, target under 5%) | |
| Right number on the wrong case, caught | 0 of 6 | the guard checks numbers, not meaning |

Details: [eval/RESULTS.md](eval/RESULTS.md) and [eval/ANSWER_RESULTS.md](eval/ANSWER_RESULTS.md). Every answer with its
verdict, and the names of the models: [eval/evidence/README.md](eval/evidence/README.md).

The first full run gave 116 of 130 (89.2%). In 22 questions the question understanding had failed because Gemini was busy,
and a mistake in the code skipped the second try. After the fix all 22 were asked again once, and the new answers count,
right or wrong: 119 of 130. The other 108 answers are from the first run.

The 11 wrong results: 7 times Sanad said the library has no answer although it has one, 2 shown answers were
wrong or misleading, and 2 correct answers were held back by the guard. Some of the 130 questions were also used while the
instructions were being improved, so new questions may do worse.

**With the experimental model.** The same prompts and search, with `claude-opus-5-6` for understanding and writing. It
saw only what the code sends, not the expected answers, and had no tight time limit. An automatic judge called 99 of the
110 shown answers correct, which gives 118 of 130 with the 19 right "not in the library" replies. A second check changed 8
of its 11 "wrong" verdicts: the judge had not been given the full names of the bodies and the dates of the laws, which the
code gives to the writer, and all of them are in the library. That gives 107 of 110, and 126 of 130. In 6 of the 8 the
answer does not cite the article where the name is written, so a strict reader may keep them wrong. The 4 that stayed
wrong: the red light fine (an old decision), reporting a beaten child (called a right, not a duty), clearing an old
sentence (steps missing), and the conformity mark (not found).

**Not measured yet:** the answers of the current version, the team against one writer, and the real Gemini limits.
The automatic tests use a fake model and never call Gemini.
More in [docs/limitations.md](docs/limitations.md) (Arabic).

## Run on a laptop
Needed: Python 3.11, [uv](https://docs.astral.sh/uv/), about 8 GB of memory, and two things that are **not in this
repository** and that Sanad does not download itself:
- the two models in `../shared-models/`: [`bge-m3`](https://huggingface.co/BAAI/bge-m3) and
  [`bge-reranker-v2-m3`](https://huggingface.co/BAAI/bge-reranker-v2-m3), 2.1 GB each;
- the saved pages and PDF files of the laws in `data/site_laws/`. They were downloaded outside this project, and the
  program that downloaded them is not here ([docs/data_sources.md](docs/data_sources.md)).

So a fresh copy can install, run the tests, count the published verdicts again (`tests/test_evidence.py`) and open the
pages without laws (`LOAD_MODELS=false`). It cannot answer questions until the models and the laws are added.

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -r pyproject.toml
cp .env.example .env                              # then put GEMINI_API_KEY in it
source .venv/bin/activate

python -m ingestion.site_reader                   # site pages -> data/processed/laws/
python -m ingestion.pipeline                      # laws -> chunks
python -m scripts.build_index                     # chunks -> data/index/ (about 45 minutes; --minutes 9 to stop and resume)

uvicorn api.main:create_app --factory --no-proxy-headers --no-access-log   # http://127.0.0.1:8000
```
- Keep both flags: without them uvicorn trusts `X-Forwarded-For` by itself and writes visitor addresses in its log.
- `LOAD_MODELS=false` in front of the command starts the law pages only, without the models.
- The local index can be opened by one program at a time: stop the server before building or evaluating.
- One question in the terminal: `python -m agent.answer "your question"`. Search only: `python -m retrieval.search "..."`.

## Run with Docker
**Tested on GitHub only** (28 December 2026), without the models and the laws: the server, PostgreSQL and Caddy started
and five pages opened. No question was answered inside a container. Choosing a server is in [docs/hosting.md](docs/hosting.md).

`docker compose` starts the server, PostgreSQL and Caddy (automatic HTTPS). The image holds no models, index or
law data; they are mounted from the server's disk:

| On the server | Mounted as | Access |
|---|---|---|
| `data/processed/laws/` | `/data/laws` | read only |
| `data/processed/stopped_laws.json` | `/data/stopped_laws.json` | read only |
| `data/index/` | `/data/index` | read only, except the `.lock` file |
| `$MODELS_DIR/bge-m3` and `bge-reranker-v2-m3` | `/models/...` | read only |

```bash
cp .env.example .env        # fill it, with POSTGRES_PASSWORD, SITE_ADDRESS and MODELS_DIR
                            # POSTGRES_PASSWORD: letters and digits only (openssl rand -hex 24)
chmod a+w data/index/.lock  # the server runs as user 10001 and locks this file
docker compose up -d --build
docker compose logs -f app  # the models take a while to load
```
With `SITE_ADDRESS` empty the site is at `https://localhost` with a certificate the browser does not know.

The image uses full precision for the models, because half precision was much slower on a CPU.

`.github/workflows/cd.yml` starts all the containers on GitHub, then builds the image for amd64 and arm64. It runs only
by hand (Actions, "Sanad CD"), and pushes to `ghcr.io` only when the box is ticked. It ran once with success, without a push.

## Website on Vercel
Vercel serves the pages and the law texts, even when the server is off. Only the chat reaches the server:
[website/vercel.json](website/vercel.json) passes `/ask`, `/feedback` and `/conversations` to it.

| Change | What to do |
|---|---|
| Python code | restart the server |
| pages, styles or scripts in `ui/`, or `website/vercel.json` | `git push origin main:production`: Vercel publishes the `production` branch by itself |
| the laws | `python -m scripts.export_laws`, then `vercel deploy --prod` inside `website_laws/` |

The law texts are a second Vercel project (`website_laws/`), because law data is not kept in this repository.
The project of the website needs two variables: `ANSWER_SERVER` (the https address of the server) and `WEBSITE_KEY`
(the same value as in `.env`). Search engines are told not to list the site (`X-Robots-Tag` in the same file).

## Settings
Every setting is in [config/settings.py](config/settings.py) and can be changed by an environment variable of
the same name, or in `.env`.
Under Docker only the names listed under `environment:` in [docker-compose.yml](docker-compose.yml) reach the app,
so any other setting must be added there too.

| Setting | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | empty | needed for written answers |
| `LLM_MODEL` / `LLM_SPARE_MODEL` | `gemini-3.5-flash-lite` / `gemini-3.8-flash` | main and spare model |
| `DATABASE_URL` | empty | PostgreSQL, in UTF-8; empty keeps conversations in memory until restart |
| `IP_HASH_SALT` | random at each start | secret for the hash of IP addresses |
| `TRUSTED_PROXIES` | `[]` | only these addresses may set `X-Forwarded-For` |
| `WEBSITE_KEY` | empty | secret shared with the website on Vercel, so the server knows the address of its visitors |
| `DAILY_QUESTION_LIMIT` | 200 | for everyone; one IP address gets 10 of them |
| `COOKIE_SECURE` | true | set false only to try on `http://127.0.0.1` in Safari |
| `LOAD_MODELS` | true | false: law pages only |
| `EMBEDDING_MODEL_PATH`, `RERANKER_MODEL_PATH` | `../shared-models/...` | the model folders |
| `LAWS_DATA_DIR`, `STOPPED_LAWS_PATH`, `INDEX_DIR` | under `data/` | what the server reads |
| `MODEL_DEVICE` | `cpu` | where the two local models run: `cpu` or `mps` (the GPU of a Mac) |
| `EMBEDDING_HALF_PRECISION` | true | half precision (fp16), like the saved index: one short question is fast on a CPU too, and it takes half the memory |
| `RERANKER_HALF_PRECISION` | false | half precision (fp16): set true only with `mps`, it was much slower on a CPU |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | empty | both set: monitoring on, with times, tokens and ids only, never the text of a question or an answer |
| `LANGFUSE_BASE_URL` | `https://cloud.langfuse.com` | the EU cloud; the live site uses the US one |
| `SECOND_SEARCH_BELOW` | 0.6 | a lower best reranker score starts the second search; 0 turns it off |
| `USE_REPORT_TEAM` | true | false: big requests go to one writer |

## Tests
```bash
python -m pytest
```
Tests that need law data or PostgreSQL skip themselves: 21 in a fresh copy, 2 with the law data and no test database.
No test needs a key, the models or the network.
`TEST_DATABASE_URL=postgresql://... python -m pytest tests/test_ask.py` runs the database tests on a real,
empty PostgreSQL database with the UTF-8 encoding.

## Evaluation
```bash
python -m eval.run_eval --name my-run --minutes 8            # search, adds a line to eval/RESULTS.md
python -m eval.measure_guard                                 # output guard on law sentences
python -m eval.run_answer_eval --minutes 8                   # answers (needs the key; repeat until done)
python -m eval.run_answer_eval --follow-ups --minutes 8      # follow-up questions
python -m eval.run_answer_eval --search-rewritten --minutes 8
python -m eval.run_answer_eval --big-requests --minutes 8    # team against one writer
python -m eval.run_answer_eval --report                      # report only, no calls
```

## Folders
| Folder | Holds |
|---|---|
| `ingestion/` | reading the law pages and PDF annexes, chunking |
| `retrieval/` | embedding, word search, merge, reranker, direct lookup |
| `guardrails/` | input guard and output guard |
| `agent/` | understanding, the LangGraph route, the report team |
| `model/` | Gemini calls, prompts, citations, fixed authorities |
| `api/`, `ui/` | the server and the website |
| `database/` | PostgreSQL schema and queries, and the memory store |
| `monitoring/` | Langfuse |
| `scripts/`, `eval/`, `tests/` | index building, measurements, tests |
| `website/`, `website_laws/` | Vercel settings of the website and of the law texts |
| `docs/` | design, architecture, data sources, limitations, hosting |
| `config/` | settings and logging |
