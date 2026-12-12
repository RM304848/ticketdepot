"""The journey page and its actions (docs/neubau-plan.md, step 4): for each action a form
goes in, the card comes out, and the change is in the database. Example data:
tests/beispiel.py, no network."""

import re
from datetime import datetime

import pymupdf
import pytest
from fastapi.testclient import TestClient

from ticketdepot import api as api_module
from ticketdepot import rules
from ticketdepot.web import create_app
from tests.beispiel import fuellen

TOKEN = "test-token"
ORIGIN = "http://127.0.0.1:8775"
NOW = datetime(2026, 9, 30, 12, 0)
HTMX = {"HX-Request": "true", "HX-Target": "fahrt"}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETDEPOT_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(api_module, "_now", lambda: NOW)
    api = api_module.Api()
    fuellen(api)
    with TestClient(create_app(api, token=TOKEN, port=8775), base_url=ORIGIN) as client:
        yield client, api


def mit(api, state, **gleich):
    """The first journey in `state` (and with the given fields)."""
    return next(j for j in api.overview()["journeys"]
                if j["verdict"]["state"] == state and all(j[k] == v for k, v in gleich.items()))


def post(client, pfad, data=None, htmx=False, headers=None, **kw):
    return client.post(pfad, data={"_token": TOKEN, **(data or {})},
                       headers={**(HTMX if htmx else {}), **(headers or {})}, follow_redirects=False, **kw)


# ---------------------------------------------------------------- the page


def test_the_page_shows_legs_ticket_sources_and_the_forms(app):
    client, api = app
    j = mit(api, "claim")
    html = client.get(f"/fahrt/{j['id']}").text
    assert re.search(rf"<h1[^>]*>{j['origin']} nach {j['destination']}</h1>", html)
    assert 'class="gf-rund gf-zurueck" href="/alle"' in html
    assert j["legs"][0]["train"] in html and j["order_number"] in html
    assert "Quellen" in html and "(neues Fenster)" in html
    assert f'href="/ticket/{j["order_number"]}/loeschen"' in html
    for pfad in ("beantragt", "angaben", "antwort-zuruecksetzen"):
        assert f'action="/fahrt/{j["id"]}/{pfad}"' in html
    eigene = [inhalt for action, inhalt in re.findall(r'<form[^>]*action="([^"]+)"[^>]*>(.*?)</form>', html, re.S)
              if not action.startswith("/gefuehl/")]
    assert len(eigene) >= 4 and all(f'name="_token" value="{TOKEN}"' in f for f in eigene)


def test_every_card_on_alle_opens_its_page(app):
    client, api = app
    html = client.get("/alle").text
    for j in api.overview()["journeys"]:
        assert f'href="/fahrt/{j["id"]}"' in html
        assert client.get(f"/fahrt/{j['id']}").status_code == 200


def test_unknown_journey_is_404(app):
    client, _ = app
    assert client.get("/fahrt/9999").status_code == 404
    assert post(client, "/fahrt/9999/antwort", {"ridden": "ja"}).status_code == 404
    assert post(client, "/fahrt/9999/vorrat").status_code == 404


# ---------------------------------------------------------------- how an action answers


def test_without_javascript_an_action_reloads_the_page(app):
    client, api = app
    j = mit(api, "ask")
    answer = post(client, f"/fahrt/{j['id']}/antwort", {"ridden": "nein"})
    assert answer.status_code == 303 and answer.headers["location"] == f"/fahrt/{j['id']}"
    assert api.journey(j["id"])["ridden"] == "nein"


def test_with_htmx_only_the_card_and_the_details_come_back(app):
    client, api = app
    j = mit(api, "ask")
    answer = post(client, f"/fahrt/{j['id']}/antwort", {"ridden": "nein"}, htmx=True)
    assert answer.status_code == 200
    assert answer.text.lstrip().startswith(f'<article class="gf-karte td-karte" id="fahrt-{j["id"]}">')
    assert f'id="details-{j["id"]}" hx-swap-oob="true"' in answer.text
    assert "<html" not in answer.text
    assert api.journey(j["id"])["verdict"]["state"] != "ask"


def test_a_form_without_the_token_is_refused(app):
    client, api = app
    j = mit(api, "ask")
    assert client.post(f"/fahrt/{j['id']}/antwort", data={"ridden": "ja"}).status_code == 403
    assert client.post(f"/fahrt/{j['id']}/antwort", data={"ridden": "ja", "_token": "alt"}).status_code == 403
    stale = client.post(f"/fahrt/{j['id']}/antwort", data={"ridden": "ja", "_token": "alt"}, headers=HTMX)
    assert stale.status_code == 403 and stale.headers["HX-Refresh"] == "true"  # reload after a restart
    assert api.journey(j["id"])["ridden"] == ""


@pytest.mark.parametrize("pfad, data", [
    ("antwort", {"ridden": "vielleicht"}),
    ("antwort", {}),
    ("wahl", {"choice": "alles"}),
    ("meldung", {"was": "<script>"}),
    ("angaben", {"claim_status": "erfunden"}),
    ("angaben", {"controlled": "x"}),
    ("angaben", {"claim_date": "31.12.2026"}),
    ("angaben", {"claim_amount": "viel"}),
    ("angaben", {"manual_arrival": "gestern"}),
])
def test_values_a_form_cannot_send_are_400(app, pfad, data):
    client, api = app
    j = mit(api, "ask")
    vorher = api.journey(j["id"])
    assert post(client, f"/fahrt/{j['id']}/{pfad}", data).status_code == 400
    assert api.journey(j["id"]) == vorher


# ---------------------------------------------------------------- each action


def test_answer_and_take_it_back(app):
    client, api = app
    j = mit(api, "ask")
    card = post(client, f"/fahrt/{j['id']}/antwort", {"ridden": "ja"}, htmx=True).text
    assert api.journey(j["id"])["ridden"] == "ja"
    assert f'action="/fahrt/{j["id"]}/antwort-zuruecksetzen"' in card
    card = post(client, f"/fahrt/{j['id']}/antwort-zuruecksetzen", htmx=True).text
    assert api.journey(j["id"])["ridden"] == "" and "td-antwort" in card


def test_choose_refund_or_vorrat(app):
    client, api = app
    j = mit(api, "choose")
    post(client, f"/fahrt/{j['id']}/wahl", {"choice": "erstattung"})
    assert api.journey(j["id"])["verdict"]["state"] == "claim"
    post(client, f"/fahrt/{j['id']}/antwort-zuruecksetzen")
    post(client, f"/fahrt/{j['id']}/antwort", {"ridden": "nein"})
    card = post(client, f"/fahrt/{j['id']}/wahl", {"choice": "vorrat"}, htmx=True).text
    assert api.journey(j["id"])["verdict"]["state"] == "reuse"
    assert "Im Vorrat, gültig bis" in card


def test_report_and_take_back(app):
    client, api = app
    j = mit(api, "no_action")
    post(client, f"/fahrt/{j['id']}/meldung", {"was": "anschluss"})
    assert api.journey(j["id"])["reported"] == "anschluss"
    post(client, f"/fahrt/{j['id']}/meldung", {"was": ""})
    assert api.journey(j["id"])["reported"] == ""


def test_to_vorrat_states_the_lifted_zugbindung(app):
    client, api = app
    j = mit(api, "no_action")
    card = post(client, f"/fahrt/{j['id']}/vorrat", htmx=True).text
    after = api.journey(j["id"])
    assert (after["ridden"], after["choice"], after["reported"]) == ("nein", "vorrat", "zugbindung")
    assert "Im Vorrat" in card
    assert rules.REFUND_HINT in card


def test_ticket_used_leaves_the_vorrat(app):
    client, api = app
    j = mit(api, "reuse")
    post(client, f"/fahrt/{j['id']}/genutzt")
    assert api.journey(j["id"])["vorrat_used_on"] == NOW.date().isoformat()
    assert api.journey(j["id"])["verdict"]["state"] != "reuse"


def test_claim_sent_then_paid_keeps_the_date(app):
    client, api = app
    j = mit(api, "claim")
    post(client, f"/fahrt/{j['id']}/beantragt")
    after = api.journey(j["id"])
    assert (after["claim_status"], after["claim_date"]) == ("beantragt", NOW.date().isoformat())
    card = post(client, f"/fahrt/{j['id']}/angaben", {"claim_status": "ausgezahlt", "claim_amount": "12,35"},
                htmx=True).text
    after = api.journey(j["id"])
    assert (after["claim_status"], after["claim_amount"], after["claim_date"]) == \
        ("ausgezahlt", 12.35, NOW.date().isoformat())
    assert 'value="12,35"' in card  # the details, out of band


def test_claim_rejected(app):
    client, api = app
    j = mit(api, "claimed")
    post(client, f"/fahrt/{j['id']}/angaben", {"claim_status": "abgelehnt"})
    assert api.journey(j["id"])["claim_status"] == "abgelehnt"
    assert api.journey(j["id"])["claim_date"] == "2026-09-01"  # not overwritten


def test_details_form_saves_every_field(app):
    client, api = app
    j = mit(api, "ask")
    post(client, f"/fahrt/{j['id']}/angaben", {
        "controlled": "ja", "claim_status": "", "claim_date": "", "claim_amount": "1.234,50",
        "notes": "  Ersatzzug ICE 1  "})
    after = api.journey(j["id"])
    assert (after["controlled"], after["claim_amount"], after["notes"]) == ("ja", 1234.5, "Ersatzzug ICE 1")


def test_own_arrival_answers_ridden_and_can_be_removed(app):
    client, api = app
    j = mit(api, "waiting")
    post(client, f"/fahrt/{j['id']}/angaben", {"manual_arrival": "2026-08-14T23:30", "ridden": "ja"})
    after = api.journey(j["id"])
    assert (after["manual_arrival"], after["ridden"]) == ("2026-08-14T23:30", "ja")
    assert "Ankunft laut dir: Fr, 14.08.2026, 23:30" in client.get(f"/fahrt/{j['id']}").text
    post(client, f"/fahrt/{j['id']}/angaben", {"manual_arrival": ""})
    assert api.journey(j["id"])["manual_arrival"] is None


def _png() -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 20), False)
    pix.clear_with(200)
    return pix.tobytes("png")


def test_evidence_picture_upload_and_remove(app):
    client, api = app
    j = mit(api, "reuse")
    card = post(client, f"/fahrt/{j['id']}/nachweis", htmx=True,
                files={"bild": ("screenshot.png", _png(), "image/png")}).text
    assert api.journey(j["id"])["evidence_added"]
    assert f'src="/evidence/{j["id"]}.jpg?v=' in card
    assert client.get(f"/evidence/{j['id']}.jpg").headers["content-type"] == "image/jpeg"
    post(client, f"/fahrt/{j['id']}/nachweis/entfernen")
    assert api.journey(j["id"])["evidence_added"] is None


def test_a_broken_picture_shows_an_error_on_the_card(app):
    client, api = app
    j = mit(api, "reuse")
    files = {"bild": ("kaputt.png", b"kein Bild", "image/png")}
    card = post(client, f"/fahrt/{j['id']}/nachweis", htmx=True, files=files)
    assert card.status_code == 200 and 'role="alert"' in card.text and "PNG oder JPEG" in card.text
    page = post(client, f"/fahrt/{j['id']}/nachweis", files=files)
    assert page.status_code == 422 and 'role="alert"' in page.text and "<h1" in page.text
    assert api.journey(j["id"])["evidence_added"] is None


def test_delete_asks_first_then_removes_the_whole_order(app):
    client, api = app
    j = mit(api, "claim")
    frage = client.get(f"/ticket/{j['order_number']}/loeschen")
    assert frage.status_code == 200 and "lässt sich nicht rückgängig machen" in frage.text
    assert api.journey(j["id"])  # asking deletes nothing
    answer = post(client, f"/ticket/{j['order_number']}/loeschen")
    assert answer.status_code == 303 and answer.headers["location"] == "/alle"
    assert all(x["order_number"] != j["order_number"] for x in api.overview()["journeys"])
    assert client.get(f"/fahrt/{j['id']}").status_code == 404
    assert client.get(f"/ticket/{j['order_number']}/loeschen").status_code == 404
    assert post(client, f"/ticket/{j['order_number']}/loeschen").status_code == 404


# ---------------------------------------------------------------- Alle with HTMX


def test_filters_fold_behind_a_button_and_htmx_gets_only_the_list(app):
    client, _ = app
    page = client.get("/alle?ergebnis=erstattung").text
    assert '<details class="td-filter">' in page and "Filter, 1 aktiv" in page
    teil = client.get("/alle?ergebnis=erstattung", headers={"HX-Request": "true", "HX-Target": "liste"}).text
    assert "<html" not in teil and '<details class="td-filter" open>' in teil
    assert "<title>Alle Fahrten: Erstattung möglich · Ticketdepot</title>" in teil
    assert teil.count("<h1") == 1


# ---------------------------------------------------------------- Antrag


def test_the_claim_card_leads_to_the_claim_page(app):
    client, api = app
    j = mit(api, "claim")
    card = client.get(f"/fahrt/{j['id']}").text
    assert re.search(rf'class="gf-knopf gf-knopf--haupt" href="/fahrt/{j["id"]}/antrag">Entschädigung beantragen<', card)


def test_the_claim_page_has_every_field_of_claim_info_as_plain_text(app):
    client, api = app
    j = mit(api, "claim")
    info = api.claim_info(j["id"])
    html = client.get(f"/fahrt/{j['id']}/antrag").text
    assert re.search(r"<h1[^>]*>Entschädigung beantragen</h1>", html)
    assert f'class="gf-rund gf-zurueck" href="/fahrt/{j["id"]}"' in html
    for f in info["fields"]:
        wert = f["value"].replace("&", "&amp;")
        assert f'<dt class="gf-leise">{f["label"]}</dt>' in html
        assert f'<span class="td-wert">{wert}</span>' in html  # selectable without JavaScript
    assert html.count(" hidden>Kopieren</button>") == len(info["fields"]) + 1  # + the evidence line
    assert f'href="{info["claim_url"]}"' in html and f'data-kopieren-beim-oeffnen="{j["order_number"]}"' in html
    assert f'href="{info["form_url"]}"' in html
    assert re.search(r'<script src="/statisch/ticketdepot\.js\?v=\w{8}" defer>', html)
    assert client.get("/statisch/ticketdepot.js").status_code == 200


def test_a_refund_claim_has_its_own_steps(app):
    client, api = app
    j = mit(api, "choose")
    post(client, f"/fahrt/{j['id']}/wahl", {"choice": "erstattung"})
    html = client.get(f"/fahrt/{j['id']}/antrag").text
    assert re.search(r"<h1[^>]*>Erstattung beantragen</h1>", html)
    assert "nicht angetreten" in html and "Nachweis der Verspätung" not in html


def test_claim_sent_from_the_claim_page_goes_back_to_the_journey(app):
    client, api = app
    j = mit(api, "claim")
    html = client.get(f"/fahrt/{j['id']}/antrag").text
    assert f'<form method="post" action="/fahrt/{j["id"]}/beantragt">' in html
    answer = post(client, f"/fahrt/{j['id']}/beantragt")
    assert answer.status_code == 303 and answer.headers["location"] == f"/fahrt/{j['id']}"
    assert api.journey(j["id"])["claim_status"] == "beantragt"


def test_without_a_claim_the_claim_page_sends_to_the_journey(app):
    client, api = app
    j = mit(api, "ask")
    answer = client.get(f"/fahrt/{j['id']}/antrag", follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == f"/fahrt/{j['id']}"
    assert client.get("/fahrt/9999/antrag").status_code == 404


# ---------------------------------------------------------------- Vorrat


def _in_den_vorrat(client, api, n=2):
    """Puts journeys without anything to do into the Vorrat, so it holds more than one ticket."""
    for j in [j for j in api.overview()["journeys"] if j["verdict"]["state"] == "no_action"][:n]:
        post(client, f"/fahrt/{j['id']}/vorrat")


def test_vorrat_lists_the_tickets_for_later_the_first_to_run_out_on_top(app):
    client, api = app
    _in_den_vorrat(client, api)
    vorrat = sorted((j for j in api.overview()["journeys"] if j["verdict"]["state"] == "reuse"),
                    key=lambda j: j["verdict"]["reuse_until"])
    html = client.get("/vorrat").text
    assert [int(i) for i in re.findall(r'<article class="gf-karte td-karte" id="fahrt-(\d+)"', html)] == \
        [j["id"] for j in vorrat]
    assert len(vorrat) == 3 and html.count("gf-knopf--haupt") == 1  # only the top card's PDF
    for j in vorrat:
        assert f'<a href="/fahrt/{j["id"]}">{j["origin"]} nach {j["destination"]}</a>' in html
        assert f'href="/proof/{j["id"]}.pdf"' in html and f'action="/fahrt/{j["id"]}/genutzt"' in html
        assert f'action="/fahrt/{j["id"]}/nachweis"' in html
        assert client.get(f"/proof/{j['id']}.pdf").headers["content-type"] == "application/pdf"


def test_vorrat_route_search_matches_the_start_of_the_station_names(app):
    client, api = app
    _in_den_vorrat(client, api)
    j = mit(api, "reuse", origin="Ulm Hbf")
    for frage in ("von=ulm", "von=ULM+H&nach=dort", "nach=Dortmund"):
        html = client.get(f"/vorrat?{frage}").text
        assert re.findall(r'id="fahrt-(\d+)"', html) == [str(j["id"])], frage
    html = client.get("/vorrat?von=lm").text  # the start of the name, not anywhere in it
    assert "Kein Ticket für diese Strecke" in html
    assert re.search(r"<h1[^>]*>Vorrat: von Ulm nach Dortmund</h1>",
                     client.get("/vorrat?von=Ulm&nach=Dortmund").text)


def test_empty_vorrat_and_beantragt(app):
    client, api = app
    for j in api.overview()["journeys"]:
        if j["verdict"]["state"] in ("reuse", "claimed"):
            post(client, f"/ticket/{j['order_number']}/loeschen")
    assert "Kein Ticket im Vorrat" in client.get("/vorrat").text
    assert "Keine offenen Anträge" in client.get("/beantragt").text


def test_an_action_in_a_list_keeps_the_list(app):
    client, api = app
    j = mit(api, "reuse")
    weiter = post(client, f"/fahrt/{j['id']}/genutzt", headers={"Referer": f"{ORIGIN}/vorrat?von=ulm"})
    assert weiter.status_code == 303 and weiter.headers["location"] == "/vorrat?von=ulm"
    post(client, f"/fahrt/{j['id']}/antwort-zuruecksetzen")
    post(client, f"/fahrt/{j['id']}/antwort", {"ridden": "nein"})
    post(client, f"/fahrt/{j['id']}/wahl", {"choice": "vorrat"})
    card = client.post(f"/fahrt/{j['id']}/genutzt", data={"_token": TOKEN},
                       headers={"HX-Request": "true", "HX-Current-URL": f"{ORIGIN}/vorrat"}).text
    assert f'<a href="/fahrt/{j["id"]}">' in card  # the card names its journey in a list
    assert f'id="details-{j["id"]}"' not in card  # no details on this page
    assert api.journey(j["id"])["vorrat_used_on"] == NOW.date().isoformat()


def test_only_the_lists_count_as_the_way_back(app):
    client, api = app
    j = mit(api, "ask")
    for referer in ("https://evil.example/vorrat", f"{ORIGIN}/alle", f"{ORIGIN}//evil.example/vorrat", ""):
        weiter = post(client, f"/fahrt/{j['id']}/meldung", {"was": ""}, headers={"Referer": referer})
        assert weiter.headers["location"] in (f"/fahrt/{j['id']}", "/vorrat"), referer
        assert not weiter.headers["location"].startswith("//")


def test_evidence_picture_from_the_vorrat(app):
    client, api = app
    j = mit(api, "reuse")
    weiter = post(client, f"/fahrt/{j['id']}/nachweis", headers={"Referer": f"{ORIGIN}/vorrat"},
                  files={"bild": ("screenshot.png", _png(), "image/png")})
    assert weiter.headers["location"] == "/vorrat"
    html = client.get("/vorrat").text
    assert f'src="/evidence/{j["id"]}.jpg?v=' in html and "Bild entfernen" in html
    with pymupdf.open(stream=client.get(f"/proof/{j['id']}.pdf").content) as doc:
        assert len(doc[-1].get_images()) == 1  # the picture is the last page of the Nachweis-PDF


# ---------------------------------------------------------------- Beantragt


def test_beantragt_lists_the_claims_waiting_for_the_db(app):
    client, api = app
    post(client, f"/fahrt/{mit(api, 'claim')['id']}/beantragt")
    offen = [j for j in api.overview()["journeys"] if j["verdict"]["state"] == "claimed"]
    html = client.get("/beantragt").text
    assert len(offen) == 2 and html.count('class="gf-karte td-karte"') == 2
    summe = sum(j["verdict"]["amount_eur"] for j in offen)
    assert f"2 Anträge warten auf die DB, zusammen {summe:.2f} €".replace(".", ",") in html
    for j in offen:
        assert f'id="betrag-{j["id"]}"' in html


def test_paid_and_rejected_leave_the_list(app):
    client, api = app
    post(client, f"/fahrt/{mit(api, 'claim')['id']}/beantragt")
    bezahlt, abgelehnt = [j for j in api.overview()["journeys"] if j["verdict"]["state"] == "claimed"]
    zurueck = {"Referer": f"{ORIGIN}/beantragt"}
    weiter = post(client, f"/fahrt/{bezahlt['id']}/angaben",
                  {"claim_status": "ausgezahlt", "claim_amount": "7,50"}, headers=zurueck)
    assert weiter.headers["location"] == "/beantragt"
    post(client, f"/fahrt/{abgelehnt['id']}/angaben", {"claim_status": "abgelehnt"}, headers=zurueck)
    assert (api.journey(bezahlt["id"])["claim_status"], api.journey(bezahlt["id"])["claim_amount"]) == ("ausgezahlt", 7.5)
    assert api.journey(abgelehnt["id"])["claim_status"] == "abgelehnt"
    assert "Keine offenen Anträge" in client.get("/beantragt").text
    assert "ausgezahlt" in client.get("/alle?ergebnis=ausgezahlt").text.lower()
