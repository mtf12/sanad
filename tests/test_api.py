# Tests of the web server: health, the laws list, one law, unknown ids and the pages.

import json
from collections import Counter

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from config.settings import BASE_DIR, get_settings


# Write one tiny clean law and one stopped law into a temporary data folder.
@pytest.fixture
def client(tmp_path) -> TestClient:
    law = {"doc_id": "federal-law-1-2020", "law_name": "قانون اتحادي رقم (1) لسنة 2020 في شأن التجربة",
           "short_name": "التجربة", "type": "قانون اتحادي", "number": "1", "year": "2020", "category": "الصحة",
           "status": "ساري", "official_link": "https://uaelegislation.gov.ae/ar/legislations/1", "modified": False,
           "effective_date": "2020-02-01", "repealed_by": {"doc_id": "federal-law-2-2021", "date": "2021-01-01"},
           "articles": [{"number": 1, "lines": ["نص"]}]}
    stopped = [{"doc_id": "cabinet-decision-8-2005", "law_name": "قرار مجلس الوزراء رقم (8) لسنة 2005م في شأن النظام",
                "category": "الصحة", "official_link": "https://uaelegislation.gov.ae/ar/legislations/2", "reasons": ["x"]}]
    (tmp_path / "laws").mkdir()
    (tmp_path / "laws" / "federal-law-1-2020.json").write_text(json.dumps(law), encoding="utf-8")
    (tmp_path / "stopped_laws.json").write_text(json.dumps(stopped), encoding="utf-8")
    return TestClient(create_app(tmp_path / "laws", tmp_path / "stopped_laws.json"))


# The health address reports the number of loaded laws.
def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "laws": 2}


# The list holds the clean law and the stopped law with its reason and link.
def test_laws_list(client):
    laws = {law["doc_id"]: law for law in client.get("/laws").json()}
    assert laws["federal-law-1-2020"]["article_count"] == 1
    stopped = laws["cabinet-decision-8-2005"]
    assert stopped["stopped"] and stopped["reasons"] == ["x"] and stopped["official_link"].endswith("/2")
    assert (stopped["number"], stopped["year"], stopped["type"]) == ("8", "2005", "قرار مجلس الوزراء")


# The list carries the two fields that the status of a law is decided from.
def test_list_carries_status_fields(client):
    law = next(law for law in client.get("/laws").json() if law["doc_id"] == "federal-law-1-2020")
    assert law["effective_date"] == "2020-02-01"
    assert law["repealed_by"] == {"doc_id": "federal-law-2-2021", "date": "2021-01-01"}


# One law comes back whole.
def test_one_law(client):
    law = client.get("/laws/federal-law-1-2020").json()
    assert law["articles"][0]["lines"] == ["نص"]


# Unknown ids and path tricks get a 404.
@pytest.mark.parametrize("doc_id", ["no-such-law", "..%2Fstopped_laws", "%2E%2E%2F%2E%2E%2F.env"])
def test_unknown_law(client, doc_id):
    assert client.get("/laws/" + doc_id).status_code == 404


# The home and library pages and their files are served.
def test_pages_and_assets(client):
    for address in ("/", "/en", "/library", "/en/library", "/assets/js/library.js", "/assets/css/base.css"):
        assert client.get(address).status_code == 200, address


# The real library holds 812 laws, two of them stopped.
@pytest.mark.skipif(not get_settings().laws_data_dir.exists(), reason="law data is not on this machine")
def test_real_library():
    laws = TestClient(create_app()).get("/laws").json()
    assert len(laws) == 812
    assert sum(law["stopped"] for law in laws) == 2


# The law and chat pages are served in both languages, a stopped law included.
def test_law_and_chat_pages(client):
    for address in ("/law/federal-law-1-2020", "/en/law/federal-law-1-2020", "/law/cabinet-decision-8-2005", "/chat",
                    "/en/chat", "/assets/js/law.js", "/assets/js/chat.js"):
        assert client.get(address).status_code == 200, address


# An unknown law gets the site's own not found page with status 404.
@pytest.mark.parametrize("address", ["/law/no-such-law", "/en/law/no-such-law"])
def test_unknown_law_page(client, address):
    response = client.get(address)
    assert response.status_code == 404
    assert "text/html" in response.headers["content-type"]


# A stopped law comes back with its reason and its official link, and no articles.
def test_one_stopped_law(client):
    law = client.get("/laws/cabinet-decision-8-2005").json()
    assert law["stopped"] and law["reasons"] == ["x"] and "articles" not in law


# Laws are listed before decisions.
def test_laws_come_before_decisions(client):
    ids = [law["doc_id"] for law in client.get("/laws").json()]
    assert ids == ["federal-law-1-2020", "cabinet-decision-8-2005"]


# A server with no law data still starts, with an empty library.
def test_empty_library(tmp_path):
    empty = TestClient(create_app(tmp_path / "none", tmp_path / "none.json"))
    assert empty.get("/laws").json() == []
    assert empty.get("/laws/federal-law-1-2020").status_code == 404


# The assets address never serves a file from outside its folder.
@pytest.mark.parametrize("path", ["%2e%2e/pages/home.html", "..%2f..%2f.env.example", "%2e%2e/%2e%2e/pyproject.toml"])
def test_assets_path_traversal(client, path):
    assert client.get("/assets/" + path).status_code == 404


# No script writes text as HTML.
def test_scripts_never_write_html():
    banned = ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "createContextualFragment", "eval(")
    for path in (BASE_DIR / "ui").rglob("*"):
        if path.suffix in (".js", ".html"):
            text = path.read_text(encoding="utf-8")
            assert not [word for word in banned if word in text], path.name


# Every law of the real library comes back equal to its clean file, with the listed number of articles.
@pytest.mark.skipif(not get_settings().laws_data_dir.exists(), reason="law data is not on this machine")
def test_every_real_law_opens():
    real, laws_dir = TestClient(create_app()), get_settings().laws_data_dir
    for summary in real.get("/laws").json():
        if summary["stopped"]:
            continue
        law = real.get("/laws/" + summary["doc_id"]).json()
        clean = json.loads((laws_dir / f"{summary['doc_id']}.json").read_text(encoding="utf-8"))
        assert law == {**clean, "stopped": False}, summary["doc_id"]
        assert len(law["articles"]) == summary["article_count"], summary["doc_id"]


# The real category names and counts are exactly those of the site index.
@pytest.mark.skipif(not (get_settings().site_laws_dir / "index.json").exists(), reason="site data is not on this machine")
def test_real_categories_match_the_site_index():
    index = json.loads((get_settings().site_laws_dir / "index.json").read_text(encoding="utf-8"))
    laws = TestClient(create_app()).get("/laws").json()
    assert Counter(law["category"] for law in laws) == Counter(entry["category_ar"] for entry in index)
    assert sorted(law["official_link"] for law in laws) == sorted(entry["url"] for entry in index)
