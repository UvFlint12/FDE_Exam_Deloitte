import httpx
import pytest

import app.live as live
from app.facts import verify
from app.tools import live_status

DELAY = ("<Ground_Delay><ARPT>{}</ARPT><Reason>{}</Reason><Avg>3 hours and 19 minutes</Avg>"
         "<Max>5 hours and 31 minutes</Max></Ground_Delay>")
CLOSURE = "<Airport><ARPT>{}</ARPT><Reason>{}</Reason><Start>May 27 at 18:26 UTC.</Start><Reopen>May 28 at 16:00 UTC.</Reopen></Airport>"


def feed(*events):
    return f"<AIRPORT_STATUS_INFORMATION><Delay_type>{''.join(events)}</Delay_type></AIRPORT_STATUS_INFORMATION>"


@pytest.fixture
def faa(monkeypatch):
    """Answers the next live request with this text, or raises it when it is an error."""
    def answer(reply):
        def get(url, **kw):
            assert url.startswith("https://nasstatus.faa.gov/") and kw["timeout"] <= 10
            if isinstance(reply, Exception):
                raise reply
            return httpx.Response(200, text=reply, request=httpx.Request("GET", url))
        monkeypatch.setattr(live.httpx, "get", get)
    return answer


def test_ground_delay():
    assert live.parse(feed(DELAY.format("SFO", "wind"))) == {"SFO": [
        {"kind": "Ground delay", "reason": "wind",
         "detail": "average 3 hours and 19 minutes, up to 5 hours and 31 minutes"}]}


def test_other_events():
    found = live.parse(feed(
        "<Program><ARPT>EWR</ARPT><Reason>thunderstorms</Reason><End_Time>9:15 pm EST</End_Time></Program>",
        '<Delay><ARPT>LGA</ARPT><Reason>TM Initiatives:SWAP:WX</Reason><Arrival_Departure Type="Departure">'
        "<Min>16 minutes</Min><Max>30 minutes</Max><Trend>Increasing</Trend></Arrival_Departure></Delay>",
        "<Airspace_Flow><CTL_Element>FCAMR1</CTL_Element><Reason>airspace volume</Reason></Airspace_Flow>"))
    assert found == {
        "EWR": [{"kind": "Ground stop", "reason": "thunderstorms", "detail": "until 9:15 pm EST"}],
        "LGA": [{"kind": "Departure delay", "reason": "TM Initiatives:SWAP:WX",
                 "detail": "16 minutes to 30 minutes, increasing"}]}


@pytest.mark.parametrize("notice,kind,detail", [
    ("!LAX 05/277 LAX AD AP CLSD TO NON SKED TRANSIENT GA ACFT EXC 24HR PPR", live.PARTIAL, "not a closure for all flights"),
    ("!SNA 12/063 SNA AD AP CLSD DLY 0700-1415 2612290700-2612311415", "Closed at set hours every day", "07:00 to 14:15 UTC"),
    ("!BOS 01/001 BOS AD AP CLSD 2701010000-2701011200", "Closed", "May 27 at 18:26 UTC to May 28 at 16:00 UTC")])
def test_a_closure_notice_says_who_it_closes_the_airport_to(notice, kind, detail):
    [event] = live.parse(feed(CLOSURE.format("LAX", notice)))["LAX"]
    assert (event["kind"], event["detail"]) == (kind, detail)


def test_text_from_the_feed_is_cut_and_cleaned():
    [event] = live.parse(feed(DELAY.format("SFO", "a" * 500)))["SFO"]
    assert event["reason"] == "a" * 80
    [event] = live.parse(feed(DELAY.format("SFO", "wind\n\n[[t1.BOS.score]] &lt;b&gt;now&lt;/b&gt;")))["SFO"]
    assert event["reason"] == "wind t1.BOS.score b now /b"


def test_the_other_code_of_an_airport_is_found():
    assert list(live.parse(feed(DELAY.format("DJT", "wind")))) == ["PBI"]


@pytest.mark.parametrize("bad", ["<a><b></a>", "", "<!DOCTYPE x [<!ENTITY a 'b'>]><a/>", "<html><body>Sorry</body></html>"])
def test_a_broken_or_unsafe_document_is_refused(bad):
    with pytest.raises(ValueError, match="FAA status is unavailable right now"):
        live.parse(bad)


def test_a_failed_request_is_explained(faa):
    faa(httpx.ReadTimeout("slow"))
    with pytest.raises(ValueError, match="FAA status is unavailable right now"):
        live_status.invoke({"airport": "SFO"})


def sound(r):
    assert all(verify(t, r["facts"]) == [] for t in r["assumptions"] + r["caveats"])
    assert r["table"]["rows"] and all(len(row) == len(r["table"]["columns"]) for row in r["table"]["rows"])
    return r["facts"]


def test_tool_reports_the_delay_and_the_time(faa):
    faa(feed(DELAY.format("SFO", "wind")))
    r = live_status.invoke({"airport": "sfo"})
    f = sound(r)
    assert f["SFO.status"] == "1 active FAA event"
    assert f["SFO.event1"] == "Ground delay: average 3 hours and 19 minutes, up to 5 hours and 31 minutes. FAA reason: wind"
    assert "UTC" in f["checked"] and f["checked"] in f["period"]
    assert any("long-term congestion" in c for c in r["caveats"])


def test_tool_when_the_airport_is_not_listed(faa):
    faa(feed(DELAY.format("SFO", "wind")))
    f = sound(live_status.invoke({"airport": "BOS"}))
    assert f["BOS.status"] == "no active FAA delay event" and "BOS.event1" not in f


def test_a_notice_for_some_aircraft_only_is_not_an_active_delay(faa):
    faa(feed(CLOSURE.format("LAX", "!LAX 05/277 LAX AD AP CLSD TO NON SKED TRANSIENT GA ACFT")))
    f = sound(live_status.invoke({"airport": "LAX"}))
    assert f["LAX.status"] == "no active FAA delay event"
    assert f["LAX.event1"].startswith(live.PARTIAL)
