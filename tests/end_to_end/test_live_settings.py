"""The invented corpus decided and published with the live control panel as shipped, none of the starting
values tests/conftest.py pins (STARTING): the decide and publish steps still commit the sentence, link the
package and publish the commitment. The fake model answers by the text, so this checks that the live
cut-offs and switches (the fitted layer off, the floors, batching of 50 items) run end to end, not their
values (tests/shared/test_control_panel.py reads each line of the sheet)."""
import os

from wbg_portfolio.shared import control_panel
from wbg_portfolio.shared import db

from conftest import STARTING
from fixtures import published_query

LIVE_SHEET = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                          "inputs", "config", "control_panel.csv")


def test_the_live_sheet_decides_and_publishes_the_invented_corpus(pg, corpus, fake_model, fake_chat, monkeypatch):
    monkeypatch.setattr(control_panel, "PATH", LIVE_SHEET)
    assert any(control_panel.require(k) != control_panel._parse(v) for k, v in STARTING.items()), \
        "the live sheet equals the pinned values: this test no longer covers anything"
    q = published_query(pg, corpus)
    com = db.rows(pg, f"SELECT project_id, label_set, commitment_key, asset_id, sentences "
                      f"FROM {db.SCHEMA}.commitments")
    assert com and com[0][:2] == ("P1", "cra")
    assert q(f"SELECT package_id FROM {db.SCHEMA}.commitment_package_status")["package_id"].tolist() == ["P1-1"]
