# Build the web app: load the law library once, then serve the API, the pages and their files.

import json
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from api.routes import router
from config.settings import BASE_DIR, get_settings
from ingestion.site_reader import build_short_name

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


# Create the app with its library, compression, static files and routes.
def create_app(laws_dir: Path | None = None, stopped_path: Path | None = None) -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Sanad")
    app.state.library = load_library(laws_dir or settings.laws_data_dir, stopped_path or settings.stopped_laws_path)
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")
    app.include_router(router)
    return app
