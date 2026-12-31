# Keep sessions, conversations and daily usage in memory, with the same functions as connection.py.

import threading
import uuid
from datetime import date, datetime, timezone


# Make an empty store with one lock for all its threads.
def create_store() -> dict:
    return {"users": {}, "conversations": {}, "messages": {}, "feedback": {}, "usage": {}, "lock": threading.Lock()}


# Give the id of the session with this token hash, or None.
def find_user(store: dict, token_hash: str) -> str | None:
    return store["users"].get(token_hash)


# Give the id of the session with this token hash, creating it when new.
def find_or_create_user(store: dict, token_hash: str) -> str:
    with store["lock"]:
        return store["users"].setdefault(token_hash, str(uuid.uuid4()))


# Create an empty conversation of a session and give its id.
def start_conversation(store: dict, user_id: str, title: str) -> str:
    conversation_id = str(uuid.uuid4())
    with store["lock"]:
        store["conversations"][conversation_id] = {"user_id": user_id, "title": title, "message_ids": []}
    return conversation_id


# Keep one message in its conversation and give its id.
def insert_message(store: dict, conversation_id: str, role: str, message: dict, citations: list[dict]) -> str:
    message_id = str(uuid.uuid4())
    store["messages"][message_id] = {**message, "id": message_id, "conversation_id": conversation_id, "role": role,
                                     "created_at": datetime.now(timezone.utc).isoformat(), "citations": citations}
    store["conversations"][conversation_id]["message_ids"].append(message_id)
    return message_id


# Save a question and its answer with the citations together, and give the id of the answer.
def save_exchange(store: dict, conversation_id: str, question: dict, answer: dict, citations: list[dict]) -> str:
    with store["lock"]:
        insert_message(store, conversation_id, "user", question, [])
        return insert_message(store, conversation_id, "assistant", answer, citations)


# Give the last messages of a conversation, oldest first, as the memory reads them.
def last_messages(store: dict, conversation_id: str, count: int) -> list[dict]:
    with store["lock"]:
        message_ids = store["conversations"][conversation_id]["message_ids"][-count:] if count else []
        return [{field: store["messages"][message_id][field] for field in ("role", "text")}
                for message_id in message_ids]


# Tell if this session owns the conversation, without reading its messages.
def owns_conversation(store: dict, user_id: str, conversation_id: str) -> bool:
    with store["lock"]:
        conversation = store["conversations"].get(conversation_id)
        return conversation is not None and conversation["user_id"] == user_id


# Give a conversation with its messages and citations, only to the session that owns it, or None.
def load_conversation(store: dict, user_id: str, conversation_id: str) -> dict | None:
    fields = ("id", "role", "text", "status", "created_at", "citations")
    with store["lock"]:
        conversation = store["conversations"].get(conversation_id)
        if not conversation or conversation["user_id"] != user_id:
            return None
        messages = [{field: store["messages"][message_id][field] for field in fields}
                    for message_id in conversation["message_ids"]]
    return {"id": conversation_id, "title": conversation["title"], "messages": messages}


# Save the opinion on an answer of this session; False when the answer is not theirs.
def save_feedback(store: dict, user_id: str, message_id: str, helpful: bool) -> bool:
    with store["lock"]:
        message = store["messages"].get(message_id)
        if not message or message["role"] != "assistant":
            return False
        if store["conversations"][message["conversation_id"]]["user_id"] != user_id:
            return False
        store["feedback"][message_id] = helpful
    return True


# Read the counts of one day that the daily limits need.
def read_daily_usage(store: dict, day: date, user_id: str | None, ip_hash: str) -> dict:
    with store["lock"]:
        rows = [(key, counts) for key, counts in store["usage"].items() if key[0] == day]
        return {"session_big_requests": sum(counts["big_requests"] for key, counts in rows if key[1] == user_id),
                "ip_questions": sum(counts["questions"] for key, counts in rows if key[2] == ip_hash),
                "all_questions": sum(counts["questions"] for _, counts in rows)}


# Add to the counts of one session and IP address on one day.
def add_daily_usage(store: dict, day: date, user_id: str, ip_hash: str, questions: int = 0, big_requests: int = 0,
                    model_calls: int = 0) -> None:
    with store["lock"]:
        counts = store["usage"].setdefault((day, user_id, ip_hash),
                                           {"questions": 0, "big_requests": 0, "model_calls": 0})
        counts["questions"] += questions
        counts["big_requests"] += big_requests
        counts["model_calls"] += model_calls
