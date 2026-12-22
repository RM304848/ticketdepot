"""The new pages in the gefuehl Shell, checked against design_conventions.yaml of gefuehl
(docs/neubau-plan.md, sections 6 and 12.2). Example data: tests/beispiel.py, no network."""

import re
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from gefuehl import pruefung

from ticketdepot import api as api_module
from ticketdepot.web import create_app
from tests.beispiel import fuellen

TOKEN = "test-token"
ORIGIN = "http://127.0.0.1:8775"
NOW = datetime(2026, 9, 30, 12, 0)
#: The pages built so far; every new page is added here and gets every check below.
#: /fahrt/1 to /fahrt/12 are the example journeys, every verdict state among them.
SEITEN = ("/", "/import", "/info", "/beenden", "/alle", "/alle?ergebnis=entschaedigung", "/alle?q=k%C3%B6ln", "/alle?anstehend=1",
          *(f"/fahrt/{i}" for i in range(1, 13)), "/ticket/900000000101/loeschen",
          "/fahrt/4/antrag", "/fahrt/7/antrag",
          "/vorrat", "/vorrat?von=ulm", "/vorrat?nach=nirgendwo", "/beantragt")
#: Pages that list no journey with the example data, so show no date at all.
OHNE_DATUM = ("/import", "/beenden", "/alle?anstehend=1", "/vorrat?nach=nirgendwo")
GLYPHEN = "→↗✕◐☀☾‹›✓✔"
CSS = Path(__file__).parent.parent / "ticketdepot" / "web" / "statisch" / "ticketdepot.css"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(api_module, "_now", lambda: NOW)
    api = api_module.Api()
    fuellen(api)
    with TestClient(create_app(api, token=TOKEN, port=8775), base_url=ORIGIN) as c:
        yield c


class _Teile(HTMLParser):
    """Collects what the checks need: tags with their attributes, and the visible text.
    Leaves out the values to copy on the claim page (span.td-wert): that is text for the DB
    form, as api.claim_info writes it, not the app's own words (docs/neubau-plan.md, 6)."""

    def __init__(self):
        super().__init__()
        self.tags, self.text, self._skip, self._wert = [], [], 0, False

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        self._skip += tag in ("script", "style", "title")
        self._wert = self._wert or (tag == "span" and dict(attrs).get("class") == "td-wert")

    def handle_endtag(self, tag):
        self._skip -= tag in ("script", "style", "title")
        self._wert = self._wert and tag != "span"

    def handle_data(self, data):
        if not self._skip and not self._wert:
            self.text.append(data)


def teile(html):
    p = _Teile()
    p.feed(html)
    return p.tags, " ".join(p.text)


@pytest.mark.parametrize("seite", SEITEN)
def test_every_page_sits_in_the_shell(client, seite):
    html = client.get(seite).text
    assert 'class="gf-leiste"' in html and 'class="gf-seitenleiste"' in html
    for href in ('href="/"', 'href="/vorrat"', 'href="/beantragt"', 'href="/alle"'):
        assert html.count(href) >= 2, href  # tab bar and sidebar
    assert 'viewport-fit=cover' in html
    assert "localStorage" not in html


@pytest.mark.parametrize("seite", SEITEN)
def test_one_h1_and_the_tab_title_says_the_same(client, seite):
    html = client.get(seite).text
    h1 = re.findall(r"<h1[^>]*>(.*?)</h1>", html, re.S)
    assert len(h1) == 1
    titel = re.search(r"<title>(.*?)</title>", html, re.S)[1]
    assert titel.split(" · ")[0].strip() == h1[0].strip()


@pytest.mark.parametrize("seite", SEITEN)
def test_no_glyphs_and_only_german_dates(client, seite):
    _, text = teile(client.get(seite).text)
    assert not set(text) & set(GLYPHEN), set(text) & set(GLYPHEN)
    assert not re.search(r"\d{4}-\d{2}-\d{2}", text)  # no ISO date
    assert not re.search(r"\b\d{2}\.\d{2}\.(?!\d{4})", text)  # no date without its year
    assert re.search(r"\b\d{2}\.\d{2}\.\d{4}\b", text) or seite in OHNE_DATUM


@pytest.mark.parametrize("seite", SEITEN)
def test_at_most_one_filled_button(client, seite):
    assert client.get(seite).text.count("gf-knopf--haupt") <= 1


def test_alle_offers_adding_tickets_once_some_exist(client):
    assert 'href="/import"' in client.get("/alle").text  # the header button, not only the empty state


@pytest.mark.parametrize("seite", SEITEN)
def test_every_field_has_a_label(client, seite):
    tags, _ = teile(client.get(seite).text)
    labels = {a.get("for") for t, a in tags if t == "label"}
    for t, a in tags:
        if t in ("input", "select", "textarea") and a.get("type") != "hidden":
            assert a.get("id") in labels or a.get("aria-label"), a


@pytest.mark.parametrize("modus", ("dunkel", "hell", "system"))
def test_the_mode_comes_from_the_cookie_and_is_set_on_the_server(client, modus):
    client.cookies.set("gefuehl", f"modus={modus}&sprache=de")
    assert f'data-modus="{modus}"' in client.get("/alle").text


def test_the_mode_form_needs_no_token_but_our_own_origin(client):
    form = {"modus": "hell", "weiter": "/alle"}
    answer = client.post("/gefuehl/praeferenz", data=form, headers={"Origin": ORIGIN}, follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == "/alle"
    assert "modus=hell" in answer.headers["set-cookie"] and "Domain" not in answer.headers["set-cookie"]
    foreign = client.post("/gefuehl/praeferenz", data=form, headers={"Origin": "https://evil.example"})
    assert foreign.status_code == 403


def test_own_stylesheet_sets_only_layout():
    css = CSS.read_text(encoding="utf-8")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb|hsl", css)  # colours only from gefuehl
    assert not re.search(r"(font-size|outline)\s*:", css)


def test_filters_narrow_the_list_and_the_heading_says_so(client):
    alle = client.get("/alle").text
    assert alle.count('class="gf-karte td-karte"') == 12
    html = client.get("/alle?ergebnis=entschaedigung").text
    assert re.search(r"<h1[^>]*>Alle Fahrten: Entschädigung möglich</h1>", html)
    assert html.count('class="gf-karte td-karte"') == 2
    aktiv = re.findall(r'<a href="([^"]+)"[^>]*aria-current="true"', html)
    assert aktiv == ["/alle"]  # only the chosen option is marked; clicking it again clears it
    assert "Filter zurücksetzen" in html


def test_search_finds_stations_regardless_of_case(client):
    html = client.get("/alle?q=KOELN").text  # no match: "oe" is not folded into "ö"
    html2 = client.get("/alle?q=K%C3%96LN").text
    assert html2.count('class="gf-karte td-karte"') == 2  # Hamm - Köln, Würzburg - Köln
    assert "Suche „KÖLN“" in html2
    assert "Keine Treffer" in html


def test_unknown_filter_values_are_ignored(client):
    html = client.get("/alle?ergebnis=<script>&band=x").text
    assert "<script>" not in html.split("<main", 1)[1]
    assert html.count('class="gf-karte td-karte"') == 12


def test_empty_list(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "leer"))
    with TestClient(create_app(api_module.Api(), token=TOKEN, port=8775), base_url=ORIGIN) as c:
        assert "Noch keine Tickets" in c.get("/alle").text


def test_manifest_has_shortcuts_and_the_share_target(client):
    m = client.get("/manifest.webmanifest").json()
    assert [s["url"] for s in m["shortcuts"]] == ["/", "/vorrat", "/alle", "/import"]
    assert m["share_target"]["action"] == "/teilen" and m["share_target"]["params"]["files"][0]["name"] == "pdf"
    assert m["display"] == "standalone" and m["start_url"] == "/"
    assert client.get("/manifest.json").json() == m  # the address the Launchpad reads


def test_icons_exist_in_their_stated_size(client):
    from io import BytesIO

    from PIL import Image

    for icon in client.get("/manifest.webmanifest").json()["icons"]:
        answer = client.get(icon["src"])
        assert answer.status_code == 200, icon["src"]
        n = int(icon["sizes"].split("x")[0])
        assert Image.open(BytesIO(answer.content)).size == (n, n), icon["src"]
    assert 'rel="apple-touch-icon" href="/icons/apple-touch-icon.png"' in client.get("/").text
    touch = Image.open(BytesIO(client.get("/icons/apple-touch-icon.png").content))
    # iOS rounds the corners itself and shows transparency as black: no alpha there.
    assert touch.size == (180, 180) and touch.mode == "RGB"


@pytest.mark.parametrize("seite", SEITEN)
def test_external_links_open_safely(client, seite):
    for tag in re.findall(r"<a [^>]*>", client.get(seite).text):
        if 'href="http' in tag:
            assert 'target="_blank"' in tag and 'rel="noopener noreferrer"' in tag, tag


def test_the_service_worker_is_gefuehls(client):
    """No share parking any more (docs/neubau-plan.md, 7): no ticket in any cache."""
    sw = client.get("/sw.js").text
    assert "ticketdepot-geteilt" not in sw and "/gefuehl/offline" in sw
    assert client.get("/gefuehl/offline").status_code == 200


@pytest.mark.parametrize("seite", SEITEN)
def test_only_known_gf_classes(client, seite):
    assert pruefung.unbekannte_klassen(client.get(seite).text) == set()
