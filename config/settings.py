# Project settings, read from the environment and the .env file.

from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
PROCESSED_DIR = DATA_DIR / "processed"
# Models shared with other projects, read only.
SHARED_MODELS_DIR = BASE_DIR.parent / "shared-models"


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

    # Paths
    raw_data_dir: Path = DATA_DIR / "raw"
    # Laws kept aside for the final test.
    held_out_dir: Path = DATA_DIR / "held_out"
    site_laws_dir: Path = DATA_DIR / "site_laws"
    processed_data_dir: Path = PROCESSED_DIR
    extracted_data_dir: Path = PROCESSED_DIR / "extracted"
    laws_data_dir: Path = PROCESSED_DIR / "laws"
    stopped_laws_path: Path = PROCESSED_DIR / "stopped_laws.json"
    pdf_text_dir: Path = PROCESSED_DIR / "pdf_text"
    pdf_failures_path: Path = PROCESSED_DIR / "pdf_failures.json"
    annex_pages_dir: Path = PROCESSED_DIR / "annex_pages"
    image_annexes_path: Path = PROCESSED_DIR / "image_annexes.json"
    # Split numbers that were joined again in the annexes.
    annex_number_fixes_path: Path = PROCESSED_DIR / "annex_number_fixes.json"
    chunks_data_dir: Path = PROCESSED_DIR / "chunks"
    index_dir: Path = DATA_DIR / "index"

    # Local models
    embedding_model_path: Path = SHARED_MODELS_DIR / "bge-m3"
    reranker_model_path: Path = SHARED_MODELS_DIR / "bge-reranker-v2-m3"
    # "mps" is the Mac graphics chip.
    model_device: Literal["cpu", "mps"] = "cpu"
    embedding_batch_size: int = 4
    embedding_half_precision: bool = False
    reranker_batch_size: int = 4
    reranker_half_precision: bool = False
    # Turn off to start the server without the index and models.
    load_models: bool = True

    # Chunking
    max_chunk_tokens: int = 512
    # 15% of the chunk size.
    max_overlap_tokens: int = 76

    # Search
    collection_name: str = "sanad_laws"
    search_top_k: int = 5
    # Chunks found by meaning before they are grouped into articles.
    search_candidates: int = 30
    use_meaning_search: bool = True
    # Search by words (BM25).
    use_word_search: bool = True
    # Find an article directly by its number and law name.
    use_direct_lookup: bool = True

    # Ranking
    # The constant k used to merge the two result lists.
    rrf_k: int = 60
    # Number of articles to rank again, 0 turns ranking off.
    rerank_top_n: int = 10
    # Longest question and chunk together, in tokens.
    reranker_max_length: int = 640

    # Gemini
    # Secrets are never printed or logged.
    gemini_api_key: SecretStr = SecretStr("")
    llm_model: str = "gemini-3.5-flash-lite"
    llm_spare_model: str = "gemini-3.8-flash"
    llm_timeout_seconds: float = 20
    understand_thinking_level: str = "low"
    writer_thinking_level: str = "medium"

    # Answers
    question_max_chars: int = 1000
    understand_timeout_seconds: float = 10
    answer_deadline_seconds: float = 60
    # Old messages sent with a follow up question.
    follow_up_messages: int = 3
    # A question this short is treated as a follow up.
    follow_up_max_words: int = 4
    # Rewrites allowed after a failed check.
    answer_rewrites: int = 1
    # Longer articles are not sent to the writer in full.
    largest_article_tokens: int = 1500

    # Big requests
    # When off, one writer handles big requests.
    use_report_team: bool = True
    # Most model calls, including retries.
    big_request_call_limit: int = 9
    big_request_deadline_seconds: float = 120
    # Most questions the researcher splits a request into.
    research_questions_max: int = 4
    # Most times the reviewer returns a draft to the writer.
    review_send_backs: int = 2

    # Database and session
    # Empty keeps chats in memory, so they are lost on restart.
    database_url: SecretStr = SecretStr("")
    # Turn off only to test over http in Safari.
    cookie_secure: bool = True
    # Empty makes a new random salt on every run.
    ip_hash_salt: SecretStr = SecretStr("")
    # X-Forwarded-For is trusted only from these addresses.
    trusted_proxies: list[str] = []

    # Usage limits
    session_questions_per_minute: int = 10
    ip_questions_per_minute: int = 30
    session_big_requests_per_day: int = 3
    # A careful number until the real free limit is known.
    daily_question_limit: int = 200
    # Share of daily_question_limit that one IP address can use.
    ip_daily_share: float = 0.1
    # Questions that can wait while one is being answered.
    ask_max_waiting: int = 2
    # Send a ping after this many quiet seconds.
    ask_ping_seconds: float = 5
    max_request_bytes: int = 100_000

    # Monitoring
    # Monitoring is off unless both keys are set.
    langfuse_public_key: SecretStr = SecretStr("")
    langfuse_secret_key: SecretStr = SecretStr("")
    # The default is the EU cloud.
    langfuse_base_url: str = "https://cloud.langfuse.com"


# Return a new copy of the settings.
def get_settings() -> Settings:
    return Settings()
