"""The figures of the four sample answers, which README.md quotes. After a data refresh, update both."""
from pathlib import Path

import pytest

from app.data import load
from app.tools import TOOLS

README = (Path(__file__).parent.parent / "README.md").read_text()
pytestmark = pytest.mark.skipif(load().manifest["period"]["label"] != "Oct 2025 to Sep 2026",
                                reason="new data: update the sample answers and these figures")


@pytest.mark.parametrize("tool, args, figures", [
    ("rank_airports", dict(states=["MA", "ME", "NH", "VT", "CT", "RI"]), {
        "BOS.score": "74 out of 100", "BOS.prize": "5.4 million",
        "BOS.recommendation": "Strong demand, solve the other limit first",
        "PWM.score": "58 out of 100", "BDL.score": "56 out of 100", "PWM.recommendation": "Possible candidate",
        "BDL.recommendation": "Possible candidate"}),
    ("airport_metrics", dict(airports=["LAX", "SNA"]), {
        "LAX.congestion": "56 out of 100", "SNA.congestion": "39 out of 100", "LAX.taxi_out": "18.3 minutes",
        "SNA.taxi_out": "16.1 minutes", "LAX.late": "21.0%", "SNA.late": "21.0%"}),
    ("long_haul_share", dict(airport="ANC"), {
        "ANC.passenger": "5.0% (2,040 of 40,454 flights)", "ANC.cargo": "61.3% (29,030 of 47,319 flights)",
        "ANC.combined": "35.4% (31,070 of 87,773 flights)"}),
    ("unmet_demand", dict(airport="SFO"), {
        "SFO.low": "870,000 passengers a year", "SFO.middle": "2.6 million passengers a year",
        "SFO.high": "6.0 million passengers a year", "SFO.share_middle": "9.9%",
        "SFO.atc_delay_rank": "highest of 146"})])
def test_sample_answers(tool, args, figures):
    facts = next(t for t in TOOLS if t.name == tool).invoke(args)["facts"]
    assert {name: facts.get(name) for name in figures} == figures
    assert [v for v in figures.values() if v not in README] == []
