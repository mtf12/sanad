# Tests of the website on Vercel: the exported law files and the routes file.

import json
import re
import pytest
from api.main import load_library
from config.settings import BASE_DIR
from scripts.export_laws import export_laws

LAW = {"doc_id": "federal-law-1-2020", "law_name": "قانون اتحادي رقم (1) لسنة 2020 في شأن التجربة",
       "short_name": "التجربة", "type": "قانون اتحادي", "number": "1", "year": "2020", "category": "الصحة",
       "status": "ساري", "official_link": "https://uaelegislation.gov.ae/ar/legislations/1", "modified": False,
       "effective_date": "2020-02-01", "repealed_by": None, "articles": [{"number": 1, "lines": ["نص"]}]}
STOPPED = {"doc_id": "cabinet-decision-8-2005", "law_name": "قرار مجلس الوزراء رقم (8) لسنة 2005م في شأن النظام",
           "category": "الصحة", "official_link": "https://uaelegislation.gov.ae/ar/legislations/2", "reasons": ["x"]}
ROUTES_TEXT = (BASE_DIR / "website" / "vercel.json").read_text(encoding="utf-8")
ROUTES = json.loads(ROUTES_TEXT)["routes"]


# Give where the routes file sends an address: the first route with a destination that matches it.
def find_destination(address: str) -> str:
    route = next(route for route in ROUTES if "dest" in route and re.fullmatch(route["src"], address))
    return re.sub(route["src"], route["dest"].replace("$1", r"\1"), address)


# The exported files hold what the server answers, and old files are gone.
def test_exported_laws(tmp_path):
    (tmp_path / "laws").mkdir()
    (tmp_path / "laws" / "federal-law-1-2020.json").write_text(json.dumps(LAW), encoding="utf-8")
    (tmp_path / "stopped_laws.json").write_text(json.dumps([STOPPED]), encoding="utf-8")
    public_dir = tmp_path / "public"
    public_dir.mkdir()
    (public_dir / "old.json").write_text("{}", encoding="utf-8")
    export_laws(load_library(tmp_path / "laws", tmp_path / "stopped_laws.json"), public_dir)
    laws = json.loads((public_dir / "laws.json").read_text(encoding="utf-8"))
    assert {law["doc_id"] for law in laws} == {"federal-law-1-2020", "cabinet-decision-8-2005"}
    assert json.loads((public_dir / "laws" / "federal-law-1-2020.json").read_text(encoding="utf-8")) == {**LAW, "stopped": False}
    assert json.loads((public_dir / "laws" / "cabinet-decision-8-2005.json").read_text(encoding="utf-8"))["stopped"]
    assert not (public_dir / "old.json").exists()


# An empty library stops the export before anything is deleted.
def test_empty_library(tmp_path):
    (tmp_path / "keep.json").write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError):
        export_laws({"laws": [], "by_id": {}, "files": {}}, tmp_path)
    assert (tmp_path / "keep.json").exists()


# Every page address leads to its own page file.
@pytest.mark.parametrize("address, page", [
    ("/", "home"), ("/en", "home-en"), ("/library", "library"), ("/en/library", "library-en"), ("/chat", "chat"),
    ("/en/chat", "chat-en"), ("/law/federal-law-1-2020", "law"), ("/en/law/federal-law-1-2020", "law-en"),
    ("/nothing", "not-found"), ("/en/nothing", "not-found-en")])
def test_page_routes(address, page):
    assert find_destination(address) == f"/pages/{page}.html"
    assert (BASE_DIR / "ui" / "pages" / f"{page}.html").exists()


# Only the chat reaches the answer server, and the file holds no address or key of it.
def test_answer_server_routes():
    outside = [route["src"] for route in ROUTES if "ANSWER_SERVER" in route.get("dest", "")]
    assert outside == ["/(ask|feedback|conversations/[^/]+)"]
    assert "ngrok-free" not in ROUTES_TEXT and '"$WEBSITE_KEY"' in ROUTES_TEXT
