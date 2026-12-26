# Build the web app: load the law library, the store and the models once, then serve the API and the pages.

import json
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from agent.answer import load_library as load_search_library, load_llm_client
from api.ask import router as ask_router
from api.auth import load_ip_salt
from api.routes import router
from config.logging import setup_logging
from config.settings import BASE_DIR, Settings, get_settings
from database import connection, memory_store
from ingestion.site_reader import build_short_name
from monitoring.tracing import start_tracing

# Folder of the style, script, font and picture files of the website.
ASSETS_DIR = BASE_DIR / "ui" / "assets"

logger = logging.getLogger(__name__)


# Keep the fields of one clean law that the library list shows.
def summarize_law(law: dict) -> dict:
    fields = ("doc_id", "law_name", "short_name", "type", "number", "year", "category", "status", "official_link",
              "modified", "effective_date", "repealed_by")
    return {**{field: law[field] for field in fields}, "article_count": len(law["articles"]), "stopped": False}


# Build the list entry of a law that was stopped and has no clean text.
def summarize_stopped_law(law: dict) -> dict:
    number, year = law["doc_id"].split("-")[-2:]
    return {"doc_id": law["doc_id"], "law_name": law["law_name"], "short_name": build_short_name(law["law_name"]),
            "type": law["law_name"].split(" رقم")[0], "number": number, "year": year, "category": law["category"],
            "status": None, "official_link": law["official_link"], "modified": False, "article_count": None,
            "stopped": True, "reasons": law["reasons"]}


# Order the library: laws before decisions, then newest year and highest number first.
def library_order(summary: dict) -> tuple:
    is_decision = summary["type"].startswith("قرار")
    year, number = str(summary["year"] or ""), str(summary["number"] or "")
    return is_decision, -int(year) if year.isdigit() else 0, -int(number) if number.isdigit() else 0


# Read the clean law files and the stopped report into the list and the lookup by document id.
def load_library(laws_dir: Path, stopped_path: Path) -> dict:
    law_files, summaries = {}, []
    for path in sorted(laws_dir.glob("*.json")):
        summary = summarize_law(json.loads(path.read_text(encoding="utf-8")))
        law_files[summary["doc_id"]] = path
        summaries.append(summary)
    if stopped_path.exists():
        stopped = json.loads(stopped_path.read_text(encoding="utf-8"))
        summaries += [summarize_stopped_law(law) for law in stopped]
    if not summaries:
        logger.warning("No laws found in %s", laws_dir)
    summaries.sort(key=library_order)
    return {"laws": summaries, "by_id": {law["doc_id"]: law for law in summaries}, "files": law_files}


# Choose PostgreSQL when DATABASE_URL is set, otherwise memory; give the module and its store.
def open_store(settings: Settings) -> tuple:
    database_url = settings.database_url.get_secret_value()
    if database_url:
        connection.create_tables(database_url)
        return connection, database_url
    logger.warning("DATABASE_URL is empty: conversations are kept in memory and are LOST when the server restarts")
    return memory_store, memory_store.create_store()


# Load the index, the models and the Gemini client; None when questions cannot be answered.
def load_answerer(settings: Settings) -> tuple:
    if not settings.load_models:
        logger.warning("LOAD_MODELS is off: the law pages work and /ask is not available")
        return None, None
    try:
        vector_client, search_articles, look_up_asked = load_search_library(settings)
    except (RuntimeError, OSError, ImportError) as error:
        logger.error("The index or the models did not load, so /ask is not available: %s", error)
        return None, None
    answerer = {"llm_client": load_llm_client(settings), "search_articles": search_articles,
                "look_up_asked": look_up_asked}
    return answerer, vector_client


# Prepare what the chat needs when the server starts, and close the index when it stops.
@asynccontextmanager
async def run_server(app: FastAPI):
    settings = app.state.settings
    setup_logging(settings.log_level)
    start_tracing(settings)
    app.state.db, app.state.store = open_store(settings)
    app.state.ip_salt = load_ip_salt(settings)
    app.state.minute_counts, app.state.limit_lock = {}, threading.Lock()
    app.state.model_lock = threading.Lock()
    app.state.queue_slots = threading.BoundedSemaphore(1 + settings.ask_max_waiting)
    app.state.answerer, vector_client = load_answerer(settings)
    yield
    if vector_client:
        vector_client.close()


# Create the app with its library, compression, static files and routes.
def create_app(laws_dir: Path | None = None, stopped_path: Path | None = None,
               settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Sanad", lifespan=run_server)
    app.state.settings = settings
    app.state.library = load_library(laws_dir or settings.laws_data_dir, stopped_path or settings.stopped_laws_path)
    app.state.doc_ids = {law["official_link"]: law["doc_id"] for law in app.state.library["laws"]}
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")
    app.include_router(router)
    app.include_router(ask_router)
    return app
