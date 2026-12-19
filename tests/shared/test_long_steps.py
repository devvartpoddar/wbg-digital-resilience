"""What a long step needs to run unattended (src/wbg_portfolio/shared/long_steps.py): a steady "n of total"
line (Progress), the exit status that tells a partial run from a whole one, and a time and memory limit on
each heavy item (limited). Everything is invented; no model is called."""
import os
import time
import pytest

from wbg_portfolio.shared import long_steps


@pytest.fixture(autouse=True)
def no_skips_left(monkeypatch):
    monkeypatch.setattr(long_steps, "SKIPPED", [])


def test_progress_says_n_of_total_on_the_first_item_then_once_a_minute_and_on_the_last():
    now = [0.0]
    lines = []
    p = long_steps.Progress("read", 5, lines.append, clock=lambda: now[0])
    for t in (1, 2, 70, 80, 90):
        now[0] = t
        p.step("ok")
    # the first, the one a minute after it, the last
    assert [x.split(" (")[0] for x in lines] == ["read: 1 of 5, ok", "read: 3 of 5, ok", "read: 5 of 5, ok"]


def test_progress_names_every_skipped_item_and_counts_them_at_the_end():
    lines = []
    p = long_steps.Progress("read", 3, lines.append)
    p.step()
    p.skip("D2", "not finished within 60 seconds")
    p.step()
    assert p.end() == [("D2", "not finished within 60 seconds")]
    assert "read: 2 of 3: D2 skipped: not finished within 60 seconds" in lines
    assert lines[-1] == "read: 1 of 3 skipped (tried again on the next run): D2"
    # and the stage's exit status says it left something out
    assert long_steps.exit_status(0) == long_steps.PARTIAL and long_steps.exit_status(1) == 1


def test_a_stage_that_skipped_nothing_exits_0():
    assert long_steps.exit_status(0) == 0



def _slow(item):
    if item == "hang":
        time.sleep(60)
    if item == "raise":
        raise ValueError("a damaged file")
    if item == "die":
        os._exit(9)                               # the reader's process brought down
    return item.upper()


def test_one_item_that_hangs_or_fails_is_reported_and_the_others_are_done():
    started = time.time()
    got = {item: (value, error) for item, value, error in
           long_steps.limited(_slow, ["a", "hang", "raise", "die", "b"], 1, workers=2)}
    assert time.time() - started < 20
    assert got["a"] == ("A", "") and got["b"] == ("B", "")
    assert got["hang"] == (None, "not finished within 1 seconds")
    assert got["raise"][1] == "ValueError: a damaged file"
    assert "stopped without an answer" in got["die"][1]


def test_items_run_side_by_side_up_to_the_workers():
    def nap(i):
        time.sleep(1)
        return i
    started = time.time()
    assert sorted(v for _, v, _ in long_steps.limited(nap, range(4), 30, workers=4)) == [0, 1, 2, 3]
    assert time.time() - started < 3


def test_a_pdf_gets_a_limit_from_its_pages_and_at_least_a_minute(tmp_path):
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"not a pdf")
    assert long_steps.pdf_seconds(str(bad)) == long_steps.PDF_MIN_SECONDS


# ------------------------------------------------------------ a file written whole


def test_an_item_that_takes_too_much_memory_fails_alone():
    """A reader that would take more memory than one item may have is stopped by its own limit
    and named; the machine and the other items are not affected."""
    def read(item):
        if item == "greedy":
            return len(bytearray(long_steps.CHILD_MEMORY + 1024 ** 3))
        return item
    got = {item: (result, error) for item, result, error in
           long_steps.limited(read, ["a", "greedy", "b"], 60)}
    assert got["a"] == ("a", "") and got["b"] == ("b", "")
    assert got["greedy"][0] is None and "MemoryError" in got["greedy"][1]
