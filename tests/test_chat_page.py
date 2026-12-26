# Test what can be checked of the chat page without a browser: files served, page hooks and texts.

import re

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from config.settings import BASE_DIR, Settings

UI_DIR = BASE_DIR / "ui"
SCRIPTS = ["common", "shelf-data", "shelf", "law-text", "chat-stream", "chat-panel", "chat"]
PAGES = ["chat.html", "chat-en.html"]


# Read one script of the site.
def read_script(name):
    return (UI_DIR / "assets" / "js" / f"{name}.js").read_text(encoding="utf-8")


# Read one page of the site.
def read_page(name):
    return (UI_DIR / "pages" / name).read_text(encoding="utf-8")


# Both chat pages and every script they load are served, in the order the scripts need.
@pytest.mark.parametrize("address", ["/chat", "/en/chat"])
def test_chat_page_and_scripts_are_served(tmp_path, address):
    settings = Settings(_env_file=None, load_models=False)
    client = TestClient(create_app(tmp_path, tmp_path / "none.json", settings))
    page = client.get(address).text
    loaded = re.findall(r'<script src="(/assets/js/[^"]+)"', page)
    assert loaded == [f"/assets/js/{name}.js" for name in SCRIPTS]
    assert all(client.get(path).status_code == 200 for path in loaded)


# Every element the scripts look for by id is in both pages.
@pytest.mark.parametrize("page", PAGES)
def test_pages_hold_every_element_the_scripts_use(page):
    html = read_page(page)
    scripts = read_script("chat") + read_script("chat-panel")
    wanted = set(re.findall(r"getElementById\('([^']+)'\)", scripts))
    wanted |= set(re.findall(r"copyTemplate\('([^']+)'\)", scripts))
    assert wanted and all(f'id="{name}"' in html for name in wanted)


# The waiting sentences are those of the design, and every stage of the server has one.
def test_waiting_sentences_follow_the_server_stages():
    chat = read_script("chat")
    for sentence in ("يصوغ السؤال بلغة القانون", "يقرأ المواد الأقرب إلى سؤالك", "يراجع الأرقام على النص الأصلي",
                     "Putting the question in legal terms", "Reading the closest articles",
                     "Checking the numbers against the original text"):
        assert sentence in chat
    server = "".join((BASE_DIR / "agent" / f"{name}.py").read_text(encoding="utf-8")
                     for name in ("answer", "graph", "report_team"))
    stages = set(re.findall(r'run_stage\(result, "(\w+)"', server))
    assert stages == set(re.findall(r"(\w+): \d", re.search(r"STAGE_SENTENCE = \{(.*?)\}", chat).group(1)))


# The page reads every kind of event the server sends; pings only keep the wait alive.
def test_page_reads_every_event():
    server = (BASE_DIR / "api" / "ask.py").read_text(encoding="utf-8")
    sent = set(re.findall(r'(?:events\.put\(\(|format_event\(|\[\()"(\w+)"', server)) - {"ping"}
    handled = set(re.findall(r"event\.name === '(\w+)'", read_script("chat-stream")))
    assert sent == handled


# The page waits longer than the 120 seconds of the design before it gives up.
def test_page_waits_long_enough():
    assert int(re.search(r"SILENCE_LIMIT_MS = (\d+)", read_script("chat-stream")).group(1)) > 120000


# The notice is under the question box and no text says that answers are not available yet.
def test_texts_of_the_pages():
    assert "وليس استشارة قانونية" in read_page("chat.html")
    assert "not legal advice" in read_page("chat-en.html")
    for path in UI_DIR.rglob("*"):
        if path.suffix in (".js", ".html"):
            text = path.read_text(encoding="utf-8")
            assert "غير متاحة بعد" not in text and "not available yet" not in text, path.name


# No script builds markup from text.
def test_no_markup_from_text():
    for path in (UI_DIR / "assets" / "js").glob("*.js"):
        text = path.read_text(encoding="utf-8")
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "DOMParser"):
            assert banned not in text, f"{path.name} uses {banned}"


# The last turn has room to reach the top of the conversation, and it goes back there when the article opens.
def test_new_question_can_reach_the_top():
    style = (UI_DIR / "assets" / "css" / "chat.css").read_text(encoding="utf-8")
    assert "container-type:size" in style and ".sanad .turn:last-child{min-height:100cqh}" in style
    assert read_script("chat").count("?.then(() => scrollToTurn(turn))") == 2
