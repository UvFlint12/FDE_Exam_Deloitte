"""Delays and closures right now, from the FAA's public status feed. Its text is untrusted, so it is cut and cleaned."""
import re
import xml.etree.ElementTree as ET

import httpx

from app.data import ALIASES

URL = "https://nasstatus.faa.gov/api/airport-status-information"
UNAVAILABLE = "FAA status is unavailable right now"
PARTIAL, DAILY = "Closed to some aircraft only", "Closed at set hours every day"


def fetch(timeout: float = 8) -> str:
    try:
        return httpx.get(URL, timeout=timeout).raise_for_status().text
    except httpx.HTTPError as e:
        raise ValueError(UNAVAILABLE) from e


def clean(text: str | None, length: int = 80) -> str:
    return " ".join(re.sub(r"[^\w .,:/()'-]", " ", text or "").split())[:length]


def closure(notice: str, start: str, end: str) -> tuple[str, str]:
    """The feed lists every notice as an airport closure, also one for a few private aircraft."""
    if "CLSD TO" in notice:
        return PARTIAL, "not a closure for all flights"
    if hours := re.search(r"CLSD DLY (\d\d)(\d\d)-(\d\d)(\d\d)", notice):
        return DAILY, "{}:{} to {}:{} UTC".format(*hours.groups())
    return "Closed", f"{start} to {end}".replace(".", "")


def parse(xml: str) -> dict[str, list[dict]]:
    """Airport code -> its events. Events of whole regions are left out, because they name no airport."""
    if "<!doctype" in xml.lower():    # a document type can hold entities that grow without end
        raise ValueError(UNAVAILABLE)
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise ValueError(UNAVAILABLE) from e
    if root.tag != "AIRPORT_STATUS_INFORMATION":
        raise ValueError(UNAVAILABLE)
    found = {}
    for e in root.iter():
        text = lambda path: clean(e.findtext(path))    # noqa: B023, E731
        if not (code := text("ARPT").upper()):
            continue
        if e.tag == "Ground_Delay":
            kind, detail = "Ground delay", f"average {text('Avg')}, up to {text('Max')}"
        elif e.tag == "Program":
            kind, detail = "Ground stop", f"until {text('End_Time')}"
        elif (delay := e.find("Arrival_Departure")) is not None:
            kind = f"{clean(delay.get('Type'))} delay"
            detail = (f"{text('Arrival_Departure/Min')} to {text('Arrival_Departure/Max')}, "
                      f"{text('Arrival_Departure/Trend').lower()}")
        elif e.tag == "Airport":
            kind, detail = closure(e.findtext("Reason") or "", text("Start"), text("Reopen"))
        else:
            kind, detail = clean(e.tag.replace("_", " ")), "no details given"
        found.setdefault(ALIASES.get(code, code), []).append(
            {"kind": kind, "reason": text("Reason"), "detail": detail})
    return found
