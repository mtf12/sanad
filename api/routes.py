# Web addresses of the library: health, the laws API and the website pages.

import json
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from config.settings import BASE_DIR

router = APIRouter()

PAGES_DIR = BASE_DIR / "ui" / "pages"  # the website pages


# Say that the server is up and how many laws it loaded.
@router.get("/health")
def health(request: Request) -> dict:
    return {"status": "ok", "laws": len(request.app.state.library["laws"])}


# List every law of the library.
@router.get("/laws")
def list_laws(request: Request) -> list[dict]:
    return request.app.state.library["laws"]


# Read the whole text of a law, or only its summary when it was stopped.
def read_law(library: dict, doc_id: str) -> dict:
    summary = library["by_id"][doc_id]
    if summary["stopped"]:
        return summary
    law = json.loads(library["files"][doc_id].read_text(encoding="utf-8"))
    return {**law, "stopped": False}


# Return one law, found only through the loaded list.
@router.get("/laws/{doc_id}")
def get_law(doc_id: str, request: Request) -> dict:
    library = request.app.state.library
    if doc_id not in library["by_id"]:
        raise HTTPException(status_code=404, detail={"error": "law_not_found", "message": "No law has this id."})
    return read_law(library, doc_id)


# Send one page file.
def send_page(file_name: str) -> FileResponse:
    return FileResponse(PAGES_DIR / file_name)


# Arabic home page.
@router.get("/")
def home_page() -> FileResponse:
    return send_page("home.html")


# English home page.
@router.get("/en")
def english_home_page() -> FileResponse:
    return send_page("home-en.html")


# Arabic library page.
@router.get("/library")
def library_page() -> FileResponse:
    return send_page("library.html")


# English library page.
@router.get("/en/library")
def english_library_page() -> FileResponse:
    return send_page("library-en.html")


# Send the law page of a known law, or the not found page with status 404.
def send_law_page(doc_id: str, request: Request, language_suffix: str) -> FileResponse:
    if doc_id in request.app.state.library["by_id"]:
        return send_page(f"law{language_suffix}.html")
    return FileResponse(PAGES_DIR / f"not-found{language_suffix}.html", status_code=404)


# Arabic law page.
@router.get("/law/{doc_id}")
def law_page(doc_id: str, request: Request) -> FileResponse:
    return send_law_page(doc_id, request, "")


# English law page.
@router.get("/en/law/{doc_id}")
def english_law_page(doc_id: str, request: Request) -> FileResponse:
    return send_law_page(doc_id, request, "-en")


# Arabic chat page.
@router.get("/chat")
def chat_page() -> FileResponse:
    return send_page("chat.html")


# English chat page.
@router.get("/en/chat")
def english_chat_page() -> FileResponse:
    return send_page("chat-en.html")
