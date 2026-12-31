# Sanad

**[Live demo](https://sanad-laws.vercel.app)**

Sanad answers questions about UAE federal law in Arabic and English from its own library of laws. Every answer
written from the library cites at least one article, so readers can check the source. Before displaying an answer,
Sanad confirms that each cited article is one the writer was given, and that the amounts, durations, percentages,
dates and legal references it recognizes match the cited text. These checks cover citations and figures, not legal
meaning: a cited article can still be the wrong one for the question.

**Sanad is not legal advice.** It is not an official service. The official published text of a law is the only reference.

## ملخص بالعربية
سند نظام يجيب عن الأسئلة المتعلقة بالقوانين الاتحادية لدولة الإمارات العربية المتحدة، ولا يجيب إلا من مكتبته.
وتحمل كل إجابة مكتوبة من المكتبة استشهاداً واحداً على الأقل (اسم القانون ورقم المادة)، ويفحص كود عادي ما فيها من
المبالغ والمدد والنسب والتواريخ وأرقام المواد والقوانين بمطابقتها مع المواد المستشهد بها، ويصرّح بوضوح حين لا تكون
الإجابة في المكتبة.
**ما يقدمه سند ليس استشارة قانونية**، والنص الرسمي المنشور هو المرجع عند أي اختلاف.
في امتحان من 130 سؤالاً على Gemini كانت النتيجة صحيحة في 119 سؤالاً (91.5%)، وقد حكم على الإجابات نموذج لغوي قارنها بنصوص المواد، ولم يراجعها محامٍ ولا أي شخص. وعلى الأسئلة نفسها بنموذج تجريبي (`claude-opus-5-6`) لا يستعمله الموقع، كانت النتيجة 118 من 130 (90.8%) بحكم النموذج المصحِّح وحده، و126 من 130 (96.9%) بعد مراجعة ثانية أجراها النموذج نفسه. ولم يُعَد الامتحان على النسخة الحالية من الموقع.

## The problem
Finding the relevant provision among more than 19,000 articles can be difficult. People often describe a situation
in everyday language, while the law uses specialist terms. Different rules may also apply to different groups.
A plausible answer can cite the wrong article or apply a figure to the wrong situation.

## The solution
- **Retrieval:** Sanad gives the writer the retrieved provisions and requires citations.
- **Validation:** Sanad withholds drafts when it detects unknown citations or unsupported figures.
- **Insufficient evidence:** The search returns the closest provisions, and the answer writer decides whether they
  contain the answer. If it decides they do not, Sanad says the answer is not in the library. That can mean the law is
  not there, the search missed it, or the writer misjudged the provisions it was given.
- **Source review:** Readers can open the cited text alongside the answer and follow a link to the official source.

## Library and interface

- A library of 812 laws in 16 categories from [uaelegislation.gov.ae](https://uaelegislation.gov.ae):
  810 are searchable and 2 are listed without text (see [docs/data_sources.md](docs/data_sources.md)).
  19,207 articles, 58 issuing-decree articles and 282 annexes, indexed as 25,748 chunks.
- The [bilingual demo](https://sanad-laws.vercel.app) supports browsing and chat on desktop and mobile.
  Chat requires the self-hosted backend to be online.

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
  -> input guard        masks selected personal data and screens for prompt injection
  -> understanding      one Gemini call: type, language, audience, law and article, question in formal Arabic
  -> route (LangGraph)
       greeting / out of scope -> fixed reply
       simple question         -> search -> one writer
       comparison or report    -> researcher -> analyst -> writer -> reviewer
  -> search             meaning + words, merged; the first 10 of the merge and of the meaning search reranked;
                        direct lookup by article number; a light second search when the best score is low
  -> output guard       checks citations and figures before display
  -> answer word by word, then the text of the article
```
If Gemini fails or there is no key, the user gets a fixed sentence and the articles the search found.
The full design is in [docs/architecture.md](docs/architecture.md).

## Evaluation results
The benchmarks ran on an Apple laptop with 8 GB of memory. A language model checked the development
questions against the law texts. **No lawyer or other human reviewer assessed the questions or verdicts.**

The three groups of results measure different things and were not all taken on the same version:

| Group | What it measures | Version measured |
|---|---|---|
| Answer quality | whether the reply the visitor reads is right | Gemini: commit `c62afa7`, before two changes to the answer validation rules. Experimental model: the same prompts and search, with both changes |
| Retrieval quality | whether the search returns the right article | The 110-question metrics: 27 December 2026, before the light second search |
| Numerical validation | whether the code catches unsupported figures in prepared sentences | the current validation rules, which include both changes |

**The current website version has not been evaluated on the full question set.** The two validation changes compare time
units and accept statements that an article was repealed. A later change, for comparisons and reports only, withholds
drafts the reviewer rejected.

### Answer quality
| Metric | Result | Method and limitations |
|---|---|---|
| **Gemini end-to-end result** | **119 of 130 (91.5%)** | 29 December 2026, commit `c62afa7`. A language model judged each answer once. The timeout was 300 seconds per question versus 60 on the website. The result includes 22 retries described below. |
| Correct answers among displayed answers | 100 of 102 | |
| Answers citing a correct article | 100 of 110 | questions that have an answer in the library |
| Correct answers withheld by validation | 6 of 106 (5.7%, target under 5%) | before the last two fixes of the guard |
| **Experimental model (`claude-opus-5-6`)** | **118 of 130 (90.8%)** on the first pass, **126 of 130 (96.9%)** after review | The same model generated, judged and reviewed the answers. The website does not use this model. |
| Follow-up questions understood | 28 of 30 with Gemini (21 of 30 without a model) | Keyword checks on the rewritten question, in a separate run recorded with commit `28f81f2` |

### Retrieval quality
These metrics measure whether search retrieved the relevant article, independently of answer quality.

| Metric | Result | Method and limitations |
|---|---|---|
| A correct article in the first 5 (Hit@5) | 84.5% (baseline 68.2%) | 110 questions that have an answer, so one question is 0.9%; 27 December 2026, before the light second search was added |
| A correct article in the first 10 (Hit@10) | 85.5% (baseline 70.9%) | the same run |
| Mean reciprocal rank | 0.750 (baseline 0.597) | the same run |
| Average time | 5.3 seconds | the same run; much slower when the machine swaps |
| One question from every law file, its article in the first 10 | 785 of 810 (96.9%) | easy questions, written by a language model from the article itself; without the reranker and the direct lookup |
| Law files found in the index | 810 of 810 (25,748 of 25,748 parts) | every file of the 16 categories |

### Numerical validation
These checks run the current validation rules on prepared sentences, not on answers from the website or the exam.

| What | Result | Method and limitations |
|---|---|---|
| Correct law sentences rejected | 0 of 297 | sentences copied from the law |
| Sentences given the wrong article, rejected | 297 of 297 | the same sentences |
| Prepared correct answers rejected | 1 of 38 (2.6%, target under 5%) | |
| Correct figures applied to the wrong case and detected | 0 of 6 | the guard checks numbers, not meaning |

Details: [eval/RESULTS.md](eval/RESULTS.md) and [eval/ANSWER_RESULTS.md](eval/ANSWER_RESULTS.md). Every answer with its
verdict, and the names of the models: [eval/evidence/README.md](eval/evidence/README.md).

### How to interpret the results

**Gemini.** The first run scored 116 of 130 (89.2%). Gemini was unavailable during question interpretation
for 22 questions, and a bug prevented automatic retries. After fixing the bug, we reran those 22 questions
once and kept every new result. The other 108 results stayed unchanged.

Of the 11 unsuccessful cases, Sanad gave no answer to seven questions the library could answer (five reported as
not in the library and two treated as outside its scope), displayed two incorrect or misleading answers and
withheld two correct answers. Some questions also informed prompt development, so performance on unseen questions
may differ.

**Experimental model.** The model used the same prompts and retrieval pipeline without access to reference
answers or a strict time limit. The first pass accepted 99 of 110 displayed answers and 19 responses that
correctly identified questions outside the library, giving 118 of 130.

The same model then reviewed only the 11 displayed answers it had rejected. It reversed eight verdicts after
checking agency names and legal dates available to the writer but omitted from the judge’s context.
That raised the result to 107 of 110 displayed answers and 126 of 130 overall. **This review could only raise
the score.** Six of the eight answers lacked a citation to the article defining the agency, so a stricter
citation policy could still reject them.

The four remaining errors involved an outdated red-light fine, a duty to report child abuse described as
a right, missing steps for clearing an old sentence and a missed provision on the conformity mark.

**Not measured yet:**
- the answers of the current version on the full question set;
- the multi-agent workflow against a single writer, so no quality gain is claimed for it;
- the real Gemini rate limits and their effect on answers under load.

Automated tests use a simulated model and make no Gemini calls, so they say nothing about these points.

See [limitations](docs/limitations.md) for details in Arabic.

## Run on a laptop
Needed: Python 3.11, [uv](https://docs.astral.sh/uv/), about 8 GB of memory, and two things that are **not in this
repository** and that Sanad does not download itself:
- the two models in `../shared-models/`: [`bge-m3`](https://huggingface.co/BAAI/bge-m3) and
  [`bge-reranker-v2-m3`](https://huggingface.co/BAAI/bge-reranker-v2-m3), 2.1 GB each;
- the saved pages and PDF files of the laws in `data/site_laws/`. They were downloaded outside this project, and the
  program that downloaded them is not here ([docs/data_sources.md](docs/data_sources.md)).

With a fresh checkout, you can install dependencies, run tests, verify the published counts (`tests/test_evidence.py`)
and preview the interface (`LOAD_MODELS=false`). Answering questions requires both the models and the law files.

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
