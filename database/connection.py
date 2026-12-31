# Keep sessions, conversations and daily usage in PostgreSQL with plain SQL; memory_store.py has the same functions.

import uuid
from datetime import date
from pathlib import Path
import psycopg
from psycopg.rows import dict_row

SCHEMA_PATH = Path(__file__).with_name("schema.sql")  # creates the tables


# Open one connection that commits when its block ends, so threads never share one.
def connect(database_url: str) -> psycopg.Connection:
    return psycopg.connect(database_url, row_factory=dict_row)


# Create the tables and indexes that do not exist yet.
def create_tables(database_url: str) -> None:
    with connect(database_url) as connection:
        connection.execute(SCHEMA_PATH.read_text(encoding="utf-8"))


# Give the id of the session with this token hash, or None.
def find_user(database_url: str, token_hash: str) -> str | None:
    with connect(database_url) as connection:
        row = connection.execute("SELECT id::text AS id FROM users WHERE token_hash = %s", (token_hash,)).fetchone()
    return row["id"] if row else None


# Give the id of the session with this token hash, creating it when new.
def find_or_create_user(database_url: str, token_hash: str) -> str:
    with connect(database_url) as connection:
        row = connection.execute(
            "INSERT INTO users (id, token_hash) VALUES (%s, %s) "
            "ON CONFLICT (token_hash) DO UPDATE SET token_hash = EXCLUDED.token_hash RETURNING id::text AS id",
            (str(uuid.uuid4()), token_hash)).fetchone()
    return row["id"]


# Create an empty conversation of a session and give its id.
def start_conversation(database_url: str, user_id: str, title: str) -> str:
    conversation_id = str(uuid.uuid4())
    with connect(database_url) as connection:
        connection.execute("INSERT INTO conversations (id, user_id, title) VALUES (%s, %s, %s)",
                           (conversation_id, user_id, title))
    return conversation_id


# Insert one message and give its id.
def insert_message(connection: psycopg.Connection, conversation_id: str, role: str, message: dict) -> str:
    message_id = str(uuid.uuid4())
    connection.execute(
        "INSERT INTO messages (id, conversation_id, role, text, rewritten_question, route, status, seconds) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (message_id, conversation_id, role, message["text"], message["rewritten_question"], message["route"],
         message["status"], message["seconds"]))
    return message_id


# Insert one citation of a message at its place.
def insert_citation(connection: psycopg.Connection, message_id: str, position: int, citation: dict) -> None:
    connection.execute(
        "INSERT INTO citations (message_id, article_id, law_name, article_number, clause, official_link, position) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (message_id, citation["article_id"], citation["law_name"], citation["article_number"], citation["clause"],
         citation["official_link"], position))


# Save a question and its answer with the citations together, and give the id of the answer.
def save_exchange(database_url: str, conversation_id: str, question: dict, answer: dict,
                  citations: list[dict]) -> str:
    with connect(database_url) as connection:
        insert_message(connection, conversation_id, "user", question)
        answer_id = insert_message(connection, conversation_id, "assistant", answer)
        for position, citation in enumerate(citations):
            insert_citation(connection, answer_id, position, citation)
        connection.execute("UPDATE conversations SET updated_at = now() WHERE id = %s", (conversation_id,))
    return answer_id


# Give the last messages of a conversation, oldest first, as the memory reads them.
def last_messages(database_url: str, conversation_id: str, count: int) -> list[dict]:
    with connect(database_url) as connection:
        rows = connection.execute(
            "SELECT role, text FROM messages WHERE conversation_id = %s ORDER BY created_at DESC LIMIT %s",
            (conversation_id, count)).fetchall()
    return rows[::-1]


# Tell if this session owns the conversation, without reading its messages.
def owns_conversation(database_url: str, user_id: str, conversation_id: str) -> bool:
    with connect(database_url) as connection:
        row = connection.execute(
            "SELECT 1 FROM conversations WHERE id = %s AND user_id = %s",
            (conversation_id, user_id)).fetchone()
    return row is not None


# Give a conversation with its messages and citations, only to the session that owns it, or None.
def load_conversation(database_url: str, user_id: str, conversation_id: str) -> dict | None:
    with connect(database_url) as connection:
        conversation = connection.execute(
            "SELECT id::text AS id, title FROM conversations WHERE id = %s AND user_id = %s",
            (conversation_id, user_id)).fetchone()
        if not conversation:
            return None
        messages = connection.execute(
            "SELECT id::text AS id, role, text, status, created_at FROM messages WHERE conversation_id = %s "
            "ORDER BY created_at", (conversation_id,)).fetchall()
        by_id = {message["id"]: message for message in messages}
        for message in messages:
            message["created_at"] = message["created_at"].isoformat()
            message["citations"] = []
        citations = connection.execute(
            "SELECT message_id::text AS message_id, article_id, law_name, article_number, clause, official_link "
            "FROM citations WHERE message_id = ANY(%s::uuid[]) ORDER BY message_id, position",
            (list(by_id),)).fetchall()
        for citation in citations:
            message = by_id[citation.pop("message_id")]
            message["citations"].append(citation)
    return {**conversation, "messages": messages}


# Save the opinion on an answer of this session; False when the answer is not theirs.
def save_feedback(database_url: str, user_id: str, message_id: str, helpful: bool) -> bool:
    with connect(database_url) as connection:
        row = connection.execute(
            "INSERT INTO feedback (message_id, helpful) "
            "SELECT messages.id, %s FROM messages JOIN conversations ON conversations.id = messages.conversation_id "
            "WHERE messages.id = %s AND messages.role = 'assistant' AND conversations.user_id = %s "
            "ON CONFLICT (message_id) DO UPDATE SET helpful = EXCLUDED.helpful RETURNING id",
            (helpful, message_id, user_id)).fetchone()
    return row is not None


# Read the counts of one day that the daily limits need.
def read_daily_usage(database_url: str, day: date, user_id: str | None, ip_hash: str) -> dict:
    with connect(database_url) as connection:
        return connection.execute(
            "SELECT COALESCE(SUM(big_requests) FILTER (WHERE user_id = %s), 0) AS session_big_requests, "
            "COALESCE(SUM(questions) FILTER (WHERE ip_hash = %s), 0) AS ip_questions, "
            "COALESCE(SUM(questions), 0) AS all_questions FROM daily_usage WHERE day = %s",
            (user_id, ip_hash, day)).fetchone()


# Add to the counts of one session and IP address on one day.
def add_daily_usage(database_url: str, day: date, user_id: str, ip_hash: str, questions: int = 0,
                    big_requests: int = 0, model_calls: int = 0) -> None:
    with connect(database_url) as connection:
        connection.execute(
            "INSERT INTO daily_usage (day, user_id, ip_hash, questions, big_requests, model_calls) "
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (day, user_id, ip_hash) DO UPDATE SET "
            "questions = daily_usage.questions + EXCLUDED.questions, "
            "big_requests = daily_usage.big_requests + EXCLUDED.big_requests, "
            "model_calls = daily_usage.model_calls + EXCLUDED.model_calls",
            (day, user_id, ip_hash, questions, big_requests, model_calls))
