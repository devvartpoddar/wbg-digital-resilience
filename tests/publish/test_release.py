"""Data releases (src/wbg_portfolio/publish/release.py) on an invented store."""
import csv
import os

from wbg_portfolio.publish import release


def _store(tmp_path):
    data = tmp_path / "data"
    (data / "procurement").mkdir(parents=True)
    with open(data / "procurement" / "packages.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["package_id", "project_id"])
        w.writerow(["P1:A-1", "P1"])
    return str(data)


def test_the_same_data_is_the_same_release(tmp_path):
    data = _store(tmp_path)
    first = release.cut(data, log=lambda *_: None)
    assert release.cut(data, log=lambda *_: None) == first
    rows = release.releases(data)
    assert [r["release_id"] for r in rows] == [first] and rows[0]["packages"] == "1"
    assert os.path.exists(os.path.join(data, "releases", first, "manifest.json"))


def test_changed_data_is_a_new_release_and_the_old_one_is_kept(tmp_path):
    data = _store(tmp_path)
    first = release.cut(data, log=lambda *_: None)
    with open(os.path.join(data, "procurement", "packages.csv"), "a") as fh:
        fh.write("P1:B-2,P1\n")
    second = release.cut(data, log=lambda *_: None)
    assert second != first
    assert [r["release_id"] for r in release.releases(data)] == [first, second]
    assert os.path.exists(os.path.join(data, "releases", first, "manifest.json"))


def test_status_names_the_code_and_the_release(tmp_path):
    data = _store(tmp_path)
    rid = release.cut(data, log=lambda *_: None)
    lines = release.status(data)
    assert lines[0].startswith("code:") and rid in lines[1]


def test_an_interrupted_cut_is_finished_by_the_next_one(tmp_path, monkeypatch):
    import os
    data = _store(tmp_path)
    rid = release.cut(data, log=lambda *_: None)
    folder = os.path.join(data, "releases", rid)
    assert os.path.exists(os.path.join(folder, "manifest.json"))
    # The index row is lost (the process died between the manifest and it).
    os.remove(os.path.join(data, "releases", "index.csv"))
    assert release.cut(data, log=lambda *_: None) == rid
    assert [r["release_id"] for r in release.releases(data)] == [rid]
    assert release.status(data)[1].startswith(f"data:     release {rid}")


def test_the_latest_fetch_date_ignores_the_old_stamp(tmp_path):
    """A project stamped "before stages.json" must not hide the latest date
    (as text it sorts after every ISO date and loaded as NULL)."""
    import json
    from wbg_portfolio.publish import release
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "stages.json").write_text(json.dumps({"fetched": {
        "procurement": {"P1": "before stages.json", "P2": "2026-10-19", "P3": "2026-10-13"}}}))
    assert release._fetched(str(tmp_path))["procurement"] == {"projects": 3, "latest": "2026-10-19"}


def test_a_changed_threshold_is_a_new_release(tmp_path, monkeypatch):
    from wbg_portfolio.shared import control_panel
    data = _store(tmp_path)
    first = release.manifest(data)["release_id"]
    moved = dict(control_panel.settings(), **{"band.low": 0.123})
    monkeypatch.setattr(control_panel, "settings", lambda: moved)
    assert release.manifest(data)["release_id"] != first


def test_a_git_that_fails_stops_the_release(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(release, "ROOT", str(tmp_path))              # not a git checkout
    with pytest.raises(SystemExit, match="git rev-parse HEAD failed"):
        release.code_state()


def test_a_broken_stages_file_stops_the_release_and_a_missing_one_is_said(tmp_path):
    import pytest
    data = _store(tmp_path)
    assert any("no fetch date recorded" in line for line in release.status(data))
    os.makedirs(os.path.join(data, "reports"))
    with open(os.path.join(data, "reports", "stages.json"), "w") as fh:
        fh.write("{not json")
    with pytest.raises(SystemExit, match="stages.json"):
        release.manifest(data)


def test_a_failure_to_check_the_stages_is_not_read_as_out_of_date(tmp_path, monkeypatch):
    from wbg_portfolio.prepare import state
    data = _store(tmp_path)
    release.cut(data, log=lambda *_: None)

    def broken(_data):
        raise OSError("disk gone")
    monkeypatch.setattr(state, "stale_builds", broken)
    line = next(x for x in release.status(data) if x.startswith("stages:"))
    assert "could not check" in line and "disk gone" in line and "out of date" not in line
