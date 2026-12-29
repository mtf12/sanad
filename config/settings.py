# Project settings, read from the environment and the .env file.

from pathlib import Path
from typing import Literal
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
PROCESSED_DIR = DATA_DIR / "processed"
SHARED_MODELS_DIR = BASE_DIR.parent / "shared-models"  # shared projects, read only


# Tell Pydantic to read the .env file and ignore unknown names.
def build_settings_config() -> SettingsConfigDict:
    return SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


# All settings of the project.
class Settings(BaseSettings):
    model_config = build_settings_config()

    # General
    app_env: str = "development"
    log_level: str = "INFO"
    load_models: bool = True  # off starts the server without index and models

    # Paths
    raw_data_dir: Path = DATA_DIR / "raw"
    held_out_dir: Path = DATA_DIR / "held_out"  # laws kept for the final test
    site_laws_dir: Path = DATA_DIR / "site_laws"
    processed_data_dir: Path = PROCESSED_DIR
    extracted_data_dir: Path = PROCESSED_DIR / "extracted"
    laws_data_dir: Path = PROCESSED_DIR / "laws"
    pdf_text_dir: Path = PROCESSED_DIR / "pdf_text"
    annex_pages_dir: Path = PROCESSED_DIR / "annex_pages"
    chunks_data_dir: Path = PROCESSED_DIR / "chunks"
    index_dir: Path = DATA_DIR / "index"
    stopped_laws_path: Path = PROCESSED_DIR / "stopped_laws.json"
    pdf_failures_path: Path = PROCESSED_DIR / "pdf_failures.json"
    image_annexes_path: Path = PROCESSED_DIR / "image_annexes.json"
    annex_number_fixes_path: Path = PROCESSED_DIR / "annex_number_fixes.json"
    embedding_model_path: Path = SHARED_MODELS_DIR / "bge-m3"
    reranker_model_path: Path = SHARED_MODELS_DIR / "bge-reranker-v2-m3"

    # Secrets and connections
    gemini_api_key: SecretStr = SecretStr("")  # secrets are never printed or logged
    database_url: SecretStr = SecretStr("")  # empty: chats are lost on restart
    ip_hash_salt: SecretStr = SecretStr("")  # empty: new random salt every run
    website_key: SecretStr = SecretStr("")  # shared with the website on Vercel
    langfuse_public_key: SecretStr = SecretStr("")  # monitoring needs both keys
    langfuse_secret_key: SecretStr = SecretStr("")
    langfuse_base_url: str = "https://cloud.langfuse.com"  # EU cloud

    # Local models
    model_device: Literal["cpu", "mps"] = "cpu"  # mps is the Mac graphics chip
    embedding_batch_size: int = 4
    embedding_half_precision: bool = True  # like the saved index, and half the memory
    reranker_batch_size: int = 2
    reranker_half_precision: bool = False
    reranker_max_length: int = 640  # tokens, question and chunk together

    # Chunking
    max_chunk_tokens: int = 512
    max_overlap_tokens: int = 76  # 15% of the chunk size

    # Search
    collection_name: str = "sanad_laws"
    use_meaning_search: bool = True
    use_word_search: bool = True  # BM25
    use_direct_lookup: bool = True  # by article number and law name
    search_top_k: int = 5
    search_candidates: int = 30  # chunks, before grouping into articles
    rrf_k: int = 60  # merges the two result lists
    rerank_top_n: int = 10  # articles of each list, 0 turns ranking off
    second_search_below: float = 0.6  # a lower best reranker score starts the second search
    second_search_articles: int = 5  # taken from the second search, without the reranker

    # Gemini
    llm_model: str = "gemini-3.5-flash-lite"
    llm_spare_model: str = "gemini-3.8-flash"
    understand_thinking_level: str = "low"
    writer_thinking_level: str = "medium"
    llm_timeout_seconds: float = 20
    understand_timeout_seconds: float = 10
    answer_deadline_seconds: float = 60

    # Answers
    follow_up_messages: int = 3  # old messages sent with a follow up
    follow_up_max_words: int = 4  # this short counts as a follow up
    answer_rewrites: int = 1  # after a failed check
    largest_article_tokens: int = 1500  # longer ones are not sent in full

    # Big requests
    use_report_team: bool = True  # off: one writer handles them
    big_request_call_limit: int = 9  # model calls, including retries
    big_request_deadline_seconds: float = 120
    research_questions_max: int = 4
    review_send_backs: int = 2  # reviewer returns the draft to the writer

    # Web security
    cookie_secure: bool = True  # off only to test over http in Safari
    trusted_proxies: list[str] = []  # only these may set X-Forwarded-For

    # Limits
    question_max_chars: int = 1000
    session_questions_per_minute: int = 10
    ip_questions_per_minute: int = 30
    session_big_requests_per_day: int = 3
    daily_question_limit: int = 200  # careful until the free limit is known
    ip_daily_share: float = 0.05  # of daily_question_limit, per IP address
    ask_max_waiting: int = 2  # questions waiting behind the one being answered
    ask_ping_seconds: float = 5  # quiet seconds before a ping
    max_request_bytes: int = 100_000


# Return a new copy of the settings.
def get_settings() -> Settings:
    return Settings()
