"""Automated tests for Swim Backup Timer PWA."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.database import Database
from app.importers import parse_meet_csv, parse_meet_json
from app.main import create_app
from app.routes import api as api_module
from app.routes import pages as pages_module
from app.time_utils import format_centiseconds, parse_swim_time


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    test_db = Database(tmp_path / "test_swim.db")
    test_db.init_db()
    monkeypatch.setattr("app.database.db", test_db)
    monkeypatch.setattr("app.main.db", test_db)
    monkeypatch.setattr(api_module, "db", test_db)
    monkeypatch.setattr(pages_module, "db", test_db)

    app = create_app()
    with TestClient(app) as c:
        yield c


# ----------------------------------------------------------------------
# Time Utility Tests (Mobile Numeric Keyboard Parsing)
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected_display", "expected_cs"),
    [
        ("2485", "24.85", 2485),
        ("5999", "59.99", 5999),
        ("10452", "1:04.52", 6452),
        ("123456", "12:34.56", 75456),
        ("985", "9.85", 985),
        ("24.85", "24.85", 2485),
        ("24,85", "24.85", 2485),
        ("1:04.52", "1:04.52", 6452),
        ("1:04,5", "1:04.50", 6450),
        ("1:04", "1:04.00", 6400),
    ],
)
def test_parse_swim_time_valid(raw: str, expected_display: str, expected_cs: int) -> None:
    parsed = parse_swim_time(raw)
    assert parsed.display == expected_display
    assert parsed.centiseconds == expected_cs
    assert format_centiseconds(expected_cs) == expected_display


@pytest.mark.parametrize("raw", ["", "0", "000", "24", "16520", "1:60.00", "abc", "-12.34"])
def test_parse_swim_time_invalid(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_swim_time(raw)


# ----------------------------------------------------------------------
# JSON & CSV Meet Importer Tests
# ----------------------------------------------------------------------


def test_parse_meet_json_object() -> None:
    raw = """
    {
      "meet_name": "Summer Cup",
      "meet_date": "2026-07-04",
      "default_lanes": 10,
      "events": [
        {"event_number": 1, "event_name": "Women's 200m Freestyle", "heats": 4}
      ]
    }
    """
    imported = parse_meet_json(raw)
    assert imported.meet_name == "Summer Cup"
    assert imported.default_lanes == 10
    assert len(imported.events) == 1
    assert imported.events[0]["distance_m"] == 200


def test_parse_meet_csv_semicolon_and_bom() -> None:
    raw = "\ufeffevent_number;event_name;heats;distance_m\n1;Men 100m Fly;3;100\n2;Women 400m Free;2;400\n"
    imported = parse_meet_csv(raw)
    assert len(imported.events) == 2
    assert imported.events[0]["event_name"] == "Men 100m Fly"
    assert imported.events[1]["distance_m"] == 400


# ----------------------------------------------------------------------
# End-to-End API, SQLite WAL, and PWA Tests
# ----------------------------------------------------------------------


def test_sqlite_wal_mode_enabled(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["journal_mode"] == "wal"


def test_pwa_manifest_and_service_worker(client: TestClient) -> None:
    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    data = manifest.json()
    assert data["display"] == "standalone"
    assert len(data["icons"]) >= 2

    sw = client.get("/sw.js")
    assert sw.status_code == 200
    assert sw.headers.get("service-worker-allowed") == "/"


def test_upload_meet_request_and_capture_with_100m_split(client: TestClient) -> None:
    csv_bytes = (
        b"meet_name,default_lanes,event_number,event_name,heats,distance_m\n"
        b"City Champs,8,5,Men 200m Freestyle,4,200\n"
    )
    up = client.post(
        "/api/meet/upload",
        files={"file": ("meet.csv", csv_bytes, "text/csv")},
        data={"replace_existing": "true"},
    )
    assert up.status_code == 200
    assert up.json()["imported_events"] == 1

    # Request Lanes 2, 4, 5 with 100m split specifically for Lanes 2 and 5
    req = client.post(
        "/api/requests",
        json={
            "event_number": 5,
            "heat_number": 3,
            "lanes": [2, 4, 5],
            "split_100m_lanes": [2, 5],
            "notes": "Touchpad failed",
        },
    )
    assert req.status_code == 201
    created = req.json()["created"]
    assert len(created) == 3

    by_lane = {r["lane_number"]: r for r in created}
    assert by_lane[2]["event_name"] == "Men 200m Freestyle"
    assert by_lane[2]["require_100m_split"] == 1
    assert by_lane[4]["require_100m_split"] == 0
    assert by_lane[5]["require_100m_split"] == 1

    # Lane 2 requires 100m split -> missing split fails with 400
    bad = client.post(
        f"/api/requests/{by_lane[2]['id']}/capture",
        json={"final_time": "15842", "split_100m": ""},
    )
    assert bad.status_code == 400

    # Lane 2 with split > final fails with 400
    bad_order = client.post(
        f"/api/requests/{by_lane[2]['id']}/capture",
        json={"final_time": "15842", "split_100m": "20100"},
    )
    assert bad_order.status_code == 400

    # Lane 2 valid capture via raw numeric digits
    ok2 = client.post(
        f"/api/requests/{by_lane[2]['id']}/capture",
        json={"final_time": "15842", "split_100m": "5785", "captured_by": "TK2"},
    )
    assert ok2.status_code == 200
    assert ok2.json()["final_time_display"] == "1:58.42"
    assert ok2.json()["final_time_cs"] == 11842
    assert ok2.json()["split_100m_display"] == "57.85"
    assert ok2.json()["split_100m_cs"] == 5785

    # Lane 4 does not require 100m split -> DNS capture works without time
    ok4 = client.post(
        f"/api/requests/{by_lane[4]['id']}/capture",
        json={"result_code": "DNS"},
    )
    assert ok4.status_code == 200
    assert ok4.json()["final_time_display"] == "DNS"

    # Capture HTML page renders numeric inputmode for remaining pending lane 5
    page = client.get("/capture")
    assert page.status_code == 200
    assert 'inputmode="numeric"' in page.text
    assert "Men 200m Freestyle" in page.text

    # Export CSV includes captured times
    exp = client.get("/api/export.csv")
    assert exp.status_code == 200
    assert "1:58.42" in exp.text
    assert "57.85" in exp.text


def test_request_page_has_event_number_input_lane_buttons_and_script_order(client: TestClient) -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text

    # app.js must be loaded before Alpine.js so x-data factories are defined before Alpine boots
    assert html.index("/static/js/app.js") < html.index("alpine")

    # Event selection by number (numeric keypad input + stepper)
    assert 'id="event-number-input"' in html
    assert 'name="event_number"' in html
    assert 'inputmode="numeric"' in html

    # Dedicated button for each single lane (default 8 lanes)
    for lane in range(1, 9):
        assert f"<span>Lane {lane}</span>" in html
        assert f"@click=\"toggleLane({lane})\"" in html

    # 100m split UI is strictly gated by supports100mSplit (200m+ events only)
    assert 'x-if="supports100mSplit"' in html


def test_100m_split_restricted_to_200m_or_more(client: TestClient) -> None:
    csv_bytes = (
        b"event_number,event_name,heats,distance_m\n"
        b"1,Women 50m Freestyle,4,50\n"
        b"2,Men 100m Butterfly,3,100\n"
        b"3,Women 200m Backstroke,2,200\n"
        b"4,Mixed 4x100m Medley Relay,2,\n"
    )
    up = client.post(
        "/api/meet/upload",
        files={"file": ("meet.csv", csv_bytes, "text/csv")},
        data={"replace_existing": "true"},
    )
    assert up.status_code == 200

    # 50m event rejects 100m split request
    r50 = client.post(
        "/api/requests",
        json={"event_number": 1, "heat_number": 1, "lanes": [1, 2], "split_100m_lanes": [1]},
    )
    assert r50.status_code == 400
    assert "200m" in r50.json()["detail"]

    # 100m event rejects 100m split request
    r100 = client.post(
        "/api/requests",
        json={"event_number": 2, "heat_number": 1, "lanes": [3], "split_100m_lanes": [3]},
    )
    assert r100.status_code == 400

    # 100m event without 100m split succeeds
    r100_ok = client.post(
        "/api/requests",
        json={"event_number": 2, "heat_number": 1, "lanes": [3]},
    )
    assert r100_ok.status_code == 201
    assert r100_ok.json()["created"][0]["require_100m_split"] == 0

    # 200m event allows 100m split
    r200 = client.post(
        "/api/requests",
        json={"event_number": 3, "heat_number": 1, "lanes": [4, 5], "split_100m_lanes": [4]},
    )
    assert r200.status_code == 201
    by_lane = {item["lane_number"]: item for item in r200.json()["created"]}
    assert by_lane[4]["require_100m_split"] == 1
    assert by_lane[5]["require_100m_split"] == 0

    # 4x100m relay (inferred 400m >= 200m) allows 100m split
    r_relay = client.post(
        "/api/requests",
        json={"event_number": 4, "heat_number": 1, "lanes": [1], "split_100m_lanes": [1]},
    )
    assert r_relay.status_code == 201
    assert r_relay.json()["created"][0]["require_100m_split"] == 1

    # Custom / unlisted event always allows 100m split (even without distance in name)
    r_custom_split = client.post(
        "/api/requests",
        json={
            "event_number": 99,
            "event_name": "Exhibition Race",
            "heat_number": 1,
            "lanes": [2],
            "split_100m_lanes": [2],
        },
    )
    assert r_custom_split.status_code == 201
    assert r_custom_split.json()["created"][0]["require_100m_split"] == 1


def test_german_translation_and_language_switcher(client: TestClient) -> None:
    # Auto-detect German via Accept-Language header
    auto_de = client.get("/", headers={"Accept-Language": "de-DE,de;q=0.9,en;q=0.8"})
    assert auto_de.status_code == 200
    assert '<html lang="de">' in auto_de.text
    assert "Ersatzzeit anfordern" in auto_de.text
    assert "Wettkampf-Nr." in auto_de.text
    assert "<span>Bahn 1</span>" in auto_de.text
    assert "100m-Zwischenzeiten" in auto_de.text

    # Explicitly switch to German via /set-lang/de (sets swim_lang cookie)
    sw = client.get("/set-lang/de", follow_redirects=False)
    assert sw.status_code == 303
    assert "swim_lang=de" in sw.headers.get("set-cookie", "")

    # Verify /capture and /meet render in German with persisted cookie
    cap = client.get("/capture")
    assert cap.status_code == 200
    assert "Ersatzzeiten erfassen" in cap.text
    assert "Alle Bahnen" in cap.text

    meet = client.get("/meet")
    assert meet.status_code == 200
    assert "Wettkampf hochladen (JSON / CSV)" in meet.text
    assert "Erfasste Ersatzzeiten exportieren" in meet.text

    # Verify HTMX partial flash messages are also localized in German
    htmx_req = client.post(
        "/htmx/requests",
        data={
            "event_number": "10",
            "event_name": "200m Freistil",
            "heat_number": "2",
            "lanes": ["1", "3"],
            "split_100m_lanes": ["1"],
        },
    )
    assert htmx_req.status_code == 200
    assert "Ersatzzeit angefordert" in htmx_req.text
    assert "Offen" in htmx_req.text

    # Switch back to English via /set-lang/en
    sw_en = client.get("/set-lang/en", follow_redirects=False)
    assert sw_en.status_code == 303
    en_home = client.get("/")
    assert '<html lang="en">' in en_home.text
    assert "Request Backup Time" in en_home.text
    assert ">Clear</button>" in en_home.text
    assert "built-in method" not in en_home.text
    assert ">Leeren</button>" in auto_de.text
    assert "built-in method" not in auto_de.text


def test_custom_event_does_not_reuse_previous_listed_event_name(client: TestClient) -> None:
    csv_bytes = b"event_number,event_name,heats,distance_m\n1,Women 50m Freestyle,4,50\n"
    up = client.post(
        "/api/meet/upload",
        files={"file": ("meet.csv", csv_bytes, "text/csv")},
        data={"replace_existing": "true"},
    )
    assert up.status_code == 200

    # Submitting custom_event=1 with blank name for event #1 must NOT reuse "Women 50m Freestyle"
    resp = client.post(
        "/htmx/requests",
        data={
            "event_number": "1",
            "event_name": "",
            "custom_event": "1",
            "heat_number": "1",
            "lanes": ["2"],
        },
    )
    assert resp.status_code == 200
    assert "Women 50m Freestyle" not in resp.text
    assert "Event 1" in resp.text

    # Submitting custom_event=1 with no distance in name still allows 100m split
    resp2 = client.post(
        "/htmx/requests",
        data={
            "event_number": "1",
            "event_name": "Special Exhibition",
            "custom_event": "1",
            "heat_number": "1",
            "lanes": ["3"],
            "split_100m_lanes": ["3"],
        },
    )
    assert resp2.status_code == 200
    assert "Special Exhibition" in resp2.text
    assert "100m req" in resp2.text


def test_ca_crt_download_endpoint(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_cert = tmp_path / "caddy-root.crt"
    fake_cert.write_text("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n")
    monkeypatch.setattr("app.config.CA_CERT_PATH", fake_cert)
    monkeypatch.setattr("app.config.CA_CERT_FALLBACK_PATHS", ())

    resp = client.get("/ca.crt")
    assert resp.status_code == 200
    assert "BEGIN CERTIFICATE" in resp.text
    assert "x-x509-ca-cert" in resp.headers.get("content-type", "")



def test_parse_and_upload_german_startlist_csv(client: TestClient) -> None:
    startlist_csv = (
        "Wk;WkTyp;WkName;Lauf;Bahn;Bahnseite;Nachname;Vorname;Jahrgang;DsvId;Geschlecht;"
        "Verein;VereinPseudoname;VereinsID;Fina;Lsv;Meldezeit;SortierungWkf;InternePersonenId;"
        "InterneVereinsId;InterneWkfId;InterneMeldungsId;InterneKreisId;StartNr;Gesamtlaenge;"
        "WettkampfGeschlecht;AnzahlSchwimmer;Teilstrecke;Datum;Uhrzeit;DbsId;IpcId;Exceptions;"
        "DbsS;DbsSM;DbsSB;DBLage;PersNation1;PersNation2;PersNation3;\r\n"
        "1;Vorlauf;50m Brust weiblich (Vorlauf);1;2;;Berns;Mina Li;2017;525314;F;Duisburger ST #TFG;"
        "Duisburger ST;4989;GER;17;00:00,00;1;23;2;100;114;0;23;50;F;1;50;05.12.2026;10:00;0;0;;;;;Brust;GER;;;\r\n"
        "1;Vorlauf;50m Brust weiblich (Vorlauf);9;8;;Ruhl;Charlotte;2015;487835;F;SG Oberhausen;"
        "SG Oberhausen;2888;GER;17;00:51,74;1;32;3;100;167;0;32;50;F;1;50;05.12.2026;10:12;0;0;;;;;Brust;GER;;;\r\n"
        "5;Entscheidung;100m Freistil weiblich;9;4;;Jessen;Jette;2016;484495;F;SG Mülheim;"
        "SG Mülheim;2884;GER;17;01:11,88;5;168;7;500;791;0;168;100;F;1;100;05.12.2026;11:08;0;0;;;;;Freistil;GER;;;\r\n"
        "7;Entscheidung;200m Brust weiblich;1;1;;Said Ali;Alina;2017;499963;F;Duisburger ST #TFG;"
        "Duisburger ST;4989;GER;17;00:00,00;7;10;2;700;42;0;10;200;F;1;200;05.12.2026;11:24;0;0;;;;;Brust;GER;;;\r\n"
        "7;Entscheidung;200m Brust weiblich;3;8;;Schneider;Greta;2015;460526;F;TV Jahn Hiesfeld;"
        "TV Jahn Hiesfeld;3174;GER;17;03:55,18;7;116;5;700;565;0;116;200;F;1;200;05.12.2026;11:35;0;0;;;;;Brust;GER;;;\r\n"
        "15;Entscheidung;4x50m Freistil mixed Jahrgang 2014 - 2018;1;2;;Mannschaft;4.;2016;0;X;"
        "Duisburger ST #TFG;Duisburger ST;4989;GER;17;03:08,08;15;9;2;1500;37;0;9;200;X;4;50;05.12.2026;13:12;0;0;;;;;Freistil;;;;\r\n"
        "15;Entscheidung;4x50m Freistil mixed Jahrgang 2014 - 2018;1;6;;Mannschaft;3.;2016;0;X;"
        "Duisburger ST #TFG;Duisburger ST;4989;GER;17;02:46,69;15;8;2;1500;35;0;8;200;X;4;50;05.12.2026;13:12;0;0;;;;;Freistil;;;;\r\n"
    )

    # Test CP1252-encoded upload as produced by Windows German swim software
    up = client.post(
        "/api/meet/upload",
        files={"file": ("startliste.csv", startlist_csv.encode("cp1252"), "text/csv")},
        data={"replace_existing": "true"},
    )
    assert up.status_code == 200
    body = up.json()
    assert body["imported_events"] == 4
    assert body["meet"]["meet_date"] == "05.12.2026"
    assert body["meet"]["default_lanes"] == 8

    events = {e["event_number"]: e for e in client.get("/api/events").json()}
    assert events[1]["event_name"] == "50m Brust weiblich (Vorlauf)"
    assert events[1]["heats"] == 9
    assert events[1]["distance_m"] == 50
    assert events[1]["lanes"] is None  # uses meet default_lanes (8)

    assert events[5]["heats"] == 9
    assert events[5]["distance_m"] == 100

    assert events[7]["event_name"] == "200m Brust weiblich"
    assert events[7]["heats"] == 3
    assert events[7]["distance_m"] == 200

    assert events[15]["event_name"] == "4x50m Freistil mixed Jahrgang 2014 - 2018"
    assert events[15]["heats"] == 1
    assert events[15]["distance_m"] == 200
    assert events[15]["lanes"] is None  # relay with 5 teams still gets full 8-lane pool

    # Verify 100m split rule on imported events: 50m rejected, 200m allowed
    r50 = client.post(
        "/api/requests",
        json={"event_number": 1, "heat_number": 2, "lanes": [4], "split_100m_lanes": [4]},
    )
    assert r50.status_code == 400

    r200 = client.post(
        "/api/requests",
        json={"event_number": 7, "heat_number": 2, "lanes": [3, 4], "split_100m_lanes": [3]},
    )
    assert r200.status_code == 201


def test_meet_date_defaults_to_today_on_start(client: TestClient) -> None:
    from datetime import date

    expected = date.today().isoformat()
    meet = client.get("/api/meet").json()["meet"]
    assert meet["meet_date"] == expected

    meet_page = client.get("/meet")
    assert meet_page.status_code == 200
    assert f'value="{expected}"' in meet_page.text






