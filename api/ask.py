# Web addresses of the chat: ask a question as a stream of events, give feedback and read a conversation.

import json
import logging
import queue
import threading
import traceback
import uuid
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ValidationError
from agent.answer import FIXED_TEXTS, answer_question
from api.auth import find_client_ip, hash_ip, read_session, set_session_cookie
from api.limits import LimitReached, admit_question, count_big_request, describe_limit, read_day, return_question

logger = logging.getLogger(__name__)
router = APIRouter()

TITLE_LENGTH = 80  # cut from the first question
BUSY_RETRY_SECONDS = 30  # wait told to users when the queue is full

# Messages of the errors that are not limits.
ERROR_MESSAGES = {
    "not_ready": {"ar": "الإجابة عن الأسئلة غير متاحة الآن، ويمكنك قراءة نصوص القوانين في المكتبة.",
                  "en": "Answering questions is not available now; you can read the texts of the laws in the library."},
    "not_found": {"ar": "غير موجود.", "en": "Not found."},
    "not_json": {"ar": "يُقبل الطلب بصيغة JSON فقط.", "en": "Only a JSON request is accepted."},
    "failed": {"ar": "حدث خطأ أثناء إعداد الإجابة. حاول مرة أخرى.",
               "en": "Something went wrong while preparing the answer. Please try again."},
}


# What the page sends to ask a question.
class AskBody(BaseModel):
    question: str
    conversation_id: str | None = None
    language: Literal["ar", "en"] = "ar"


# What the page sends to judge an answer.
class FeedbackBody(BaseModel):
    message_id: str
    helpful: bool


# Build an error answer with its name and message.
def build_error(status_code: int, error: str, language: str) -> HTTPException:
    return HTTPException(status_code, detail={"error": error, "message": ERROR_MESSAGES[error][language]})


# Build the 429 answer of a reached limit.
def build_limit_error(limit: LimitReached, language: str) -> HTTPException:
    return HTTPException(429, detail=describe_limit(limit, language), headers={"Retry-After": str(limit.retry_after)})


# Read a JSON request body, stopping as soon as it is too big.
async def read_limited_body(request: Request) -> bytes:
    if not request.headers.get("content-type", "").lower().startswith("application/json"):
        message = " ".join(ERROR_MESSAGES["not_json"].values())
        raise HTTPException(415, detail={"error": "not_json", "message": message})
    body = bytearray()
    async for piece in request.stream():
        body += piece
        if len(body) > request.app.state.settings.max_request_bytes:
            message = " ".join(FIXED_TEXTS["too_long"].values())
            raise HTTPException(413, detail={"error": "too_long", "message": message})
    return bytes(body)


# Check the shape of a body; the error names the wrong fields and never repeats what was sent.
def parse_body(model: type[BaseModel], body: bytes):
    try:
        return model.model_validate_json(body)
    except ValidationError as error:
        fields = [".".join(map(str, problem["loc"])) for problem in error.errors(include_input=False)]
        raise HTTPException(422, detail={"error": "bad_request", "fields": fields}) from None


# Read the body of a question.
async def read_ask_body(request: Request) -> AskBody:
    return parse_body(AskBody, await read_limited_body(request))


# Read the body of a feedback.
async def read_feedback_body(request: Request) -> FeedbackBody:
    return parse_body(FeedbackBody, await read_limited_body(request))


# Give the id in its usual written form, or None when it is not an id.
def read_id(value: str) -> str | None:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


# Write one server-sent event.
def format_event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# Send the events of the worker as they come, and a ping while it is quiet.
def stream_events(events: queue.Queue, ping_seconds: float):
    while True:
        try:
            event = events.get(timeout=ping_seconds)
        except queue.Empty:
            yield format_event("ping", {})
            continue
        if event is None:
            return
        yield format_event(*event)


# Add to a citation or found article the id of its law page.
def add_doc_id(source: dict, doc_ids: dict) -> dict:
    return {"doc_id": doc_ids.get(source["link"]), **source}


# Turn every sentence into word events that keep its part.
def build_word_events(result: dict) -> list[tuple]:
    return [("word", {"part": part, "text": word}) for part in ("lead", "body")
            for sentence in result[part] for word in sentence["text"].split()]


# Join the answer into one stored text: a line per sentence, and an empty line between lead and body.
def compose_text(result: dict) -> str:
    return "\n\n".join("\n".join(" ".join(sentence["text"].split()) for sentence in result[part])
                       for part in ("lead", "body"))


# Keep the fields of the citations table; a fallback keeps the found articles as its sources.
def build_stored_citations(result: dict) -> list[dict]:
    sources = result["found_articles"] if result["status"] == "fallback" else result["citations"]
    return [{"article_id": source["article_id"], "law_name": source["law_name"],
             "article_number": source["article_number"], "clause": source.get("clause"),
             "official_link": source["link"]} for source in sources]


# Save the masked question and the answer; a refused question is not kept.
def save_result(state, job: dict, result: dict) -> tuple[str | None, str | None]:
    conversation_id = job["conversation_id"]
    if result["status"] == "refused":
        return conversation_id, None
    if not conversation_id:
        title = result["masked_question"][:TITLE_LENGTH]
        conversation_id = state.db.start_conversation(state.store, job["user_id"], title)
    question = {"text": result["masked_question"], "rewritten_question": result["rewritten_question"],
                "route": result["route"], "status": None, "seconds": None}
    answer = {"text": compose_text(result), "rewritten_question": None, "route": result["route"],
              "status": result["status"], "seconds": result["seconds"]["total"]}
    message_id = state.db.save_exchange(state.store, conversation_id, question, answer,
                                        build_stored_citations(result))
    return conversation_id, message_id


# Answer the question with the earlier messages of its conversation and count the model calls.
def answer_job(state, job: dict, events: queue.Queue) -> dict:
    conversation_id = job["conversation_id"]
    count = state.settings.follow_up_messages
    history = state.db.last_messages(state.store, conversation_id, count) if conversation_id else []

    # Send the stage that started.
    def send_stage(stage):
        events.put(("stage", {"stage": stage}))

    # Count the question as a big request when it is one.
    def check_route(route):
        if route == "big_request":
            count_big_request(state, job["user_id"], job["ip_hash"])

    answerer = state.answerer
    result = answer_question(job["question"], history, state.settings, answerer["llm_client"],
                             answerer["search_articles"], answerer["look_up_asked"], send_stage, check_route)
    day, _ = read_day()
    state.db.add_daily_usage(state.store, day, job["user_id"], job["ip_hash"], model_calls=result["model_calls"])
    return result


# Send the finished and checked answer: its words, then its citations, then the closing event.
def send_result(state, result: dict, conversation_id: str | None, message_id: str | None,
                events: queue.Queue) -> None:
    for event in build_word_events(result):
        events.put(event)
    events.put(("citations", {"citations": [add_doc_id(source, state.doc_ids) for source in result["citations"]]}))
    found = result["found_articles"] if result["status"] == "fallback" else []
    events.put(("done", {"message_id": message_id, "conversation_id": conversation_id, "status": result["status"],
                         "language": result["language"], "notice": result["notice"],
                         "authority": result["authority"],
                         "found_articles": [add_doc_id(source, state.doc_ids) for source in found]}))


# Answer one question at a time and put every event, or the error, in the queue.
def run_question(state, job: dict, events: queue.Queue) -> None:
    try:
        with state.model_lock:
            result = answer_job(state, job, events)
            conversation_id, message_id = save_result(state, job, result)
        send_result(state, result, conversation_id, message_id, events)
    except LimitReached as limit:
        events.put(("error", {**describe_limit(limit, job["language"]), "status": 429}))
    except Exception as error:
        frames = "".join(traceback.format_tb(error.__traceback__))
        logger.error("Answering failed with %s\n%s", type(error).__name__, frames)
        events.put(("error", {"error": "failed", "message": ERROR_MESSAGES["failed"][job["language"]]}))
    finally:
        state.queue_slots.release()
        events.put(None)


# Take a place in the queue and count the question; give what is needed to return it.
def reserve_question(state, token: str, user_id: str | None, ip_hash: str, language: str) -> dict:
    if not state.queue_slots.acquire(blocking=False):
        raise build_limit_error(LimitReached("busy", BUSY_RETRY_SECONDS), language)
    admitted = None
    try:
        admitted = admit_question(state, token, user_id, ip_hash)
    except LimitReached as limit:
        raise build_limit_error(limit, language) from None
    finally:
        if not admitted:
            state.queue_slots.release()
    return admitted


# Check the session and the limits, then stream the answer of the question.
@router.post("/ask")
def ask(request: Request, body: AskBody = Depends(read_ask_body)) -> StreamingResponse:
    state = request.app.state
    if state.answerer is None:
        raise build_error(503, "not_ready", body.language)
    token, user_id = read_session(request, state.db, state.store)
    conversation_id = None
    if body.conversation_id:
        conversation_id = read_id(body.conversation_id)
        if not (conversation_id and user_id and state.db.owns_conversation(state.store, user_id, conversation_id)):
            raise build_error(404, "not_found", body.language)
    website_key = state.settings.website_key.get_secret_value()
    ip_hash = hash_ip(find_client_ip(request, state.settings.trusted_proxies, website_key), state.ip_salt)
    admitted = reserve_question(state, token, user_id, ip_hash, body.language)
    job = {"question": body.question.replace("\x00", ""), "conversation_id": conversation_id,
           "language": body.language, "user_id": admitted["user_id"], "ip_hash": ip_hash}
    events = queue.Queue()
    try:
        threading.Thread(target=run_question, args=(state, job, events), daemon=True).start()
    except RuntimeError as error:
        logger.error("Could not start the question worker")
        state.queue_slots.release()
        return_question(state, admitted)
        raise build_error(503, "not_ready", body.language) from error
    response = StreamingResponse(stream_events(events, state.settings.ask_ping_seconds),
                                 media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
    set_session_cookie(response, token, state.settings.cookie_secure)
    return response


# Save whether an answer of this session was helpful.
@router.post("/feedback")
def give_feedback(request: Request, body: FeedbackBody = Depends(read_feedback_body)) -> dict:
    state = request.app.state
    _, user_id = read_session(request, state.db, state.store)
    message_id = read_id(body.message_id)
    if not (user_id and message_id and state.db.save_feedback(state.store, user_id, message_id, body.helpful)):
        raise build_error(404, "not_found", "ar")
    return {"saved": True}


# Shape one stored message for the page, with the lead and body of an answer apart.
def present_message(message: dict, doc_ids: dict) -> dict:
    citations = [{"doc_id": doc_ids.get(citation["official_link"]), "link": citation["official_link"],
                  **{field: citation[field] for field in ("article_id", "law_name", "article_number", "clause")}}
                 for citation in message["citations"]]
    shown = {field: message[field] for field in ("id", "role", "status", "created_at")}
    if message["role"] == "user":
        return {**shown, "text": message["text"]}
    lead, _, body = message["text"].partition("\n\n")
    return {**shown, "lead": lead.splitlines(), "body": body.splitlines(), "citations": citations}


# Give one conversation of this session.
@router.get("/conversations/{conversation_id}")
def read_conversation(conversation_id: str, request: Request, response: Response) -> dict:
    state = request.app.state
    _, user_id = read_session(request, state.db, state.store)
    wanted = read_id(conversation_id)
    conversation = state.db.load_conversation(state.store, user_id, wanted) if user_id and wanted else None
    if not conversation:
        raise build_error(404, "not_found", "ar")
    response.headers["Cache-Control"] = "no-store"
    messages = [present_message(message, state.doc_ids) for message in conversation["messages"]]
    return {"conversation_id": conversation["id"], "title": conversation["title"], "messages": messages}
