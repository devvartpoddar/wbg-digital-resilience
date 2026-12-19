"""A translated document is not read when the English version of the same kind is on file (paragraphs.translations)."""
import pytest

from wbg_portfolio.prepare import paragraphs


def doc(i, projects, kind, lang):
    return {"doc_id": i, "project_ids": projects, "doc_kind": kind, "lang": lang}


def test_only_a_translation_with_an_english_twin_of_the_same_kind_is_left_out():
    docs = [doc("1", "P1", "pad", "English"), doc("2", "P1", "pad", "Spanish"),
            doc("3", "P2", "pad", "Arabic"),                                   # no English version: read
            doc("4", "P1", "restructuring", "French"),                         # another kind: read
            doc("5", "P3|P1", "pad", "Russian"), doc("6", "P4", "pad", "")]
    assert paragraphs.translations(docs) == {"2": "1", "5": "1"}


def test_a_file_is_written_whole_and_left_alone_when_unchanged(tmp_path):
    path = str(tmp_path / "t" / "D1.txt")
    paragraphs.write_if_changed(path, "Text with é\nsecond line\n")
    assert open(path, "rb").read() == "Text with é\nsecond line\n".encode("utf-8")
    before = __import__("os").stat(path).st_mtime_ns
    paragraphs.write_if_changed(path, "Text with é\nsecond line\n")
    assert __import__("os").stat(path).st_mtime_ns == before
    assert not __import__("os").path.exists(path + ".part")


def test_a_changed_text_under_the_same_parser_stops_the_run():
    now = [{"paragraph_id": "d:p1", "text_sha256": "new", "parser": "v1"}]
    with pytest.raises(SystemExit, match="not reproducible"):
        paragraphs.check_reparse(now, {"d:p1": ("old", "v1")})
    assert paragraphs.check_reparse(now, {"d:p1": ("old", "v0"), "d:p2": ("x", "v0")}) == (1, 1)


def test_a_footnote_that_is_only_a_reference_and_a_link_is_left_out_of_the_model():
    assert paragraphs.citation_only("World Bank. 2021. Radio Access Review. [link]", "footnote")
    assert not paragraphs.citation_only("World Bank. 2021. Radio Access Review. [link]", "narrative")
    long = ("The towers will be raised above the recorded flood level and fitted "
            "with backup power for at least seventy two hours, see [link]")
    assert not paragraphs.citation_only(long, "footnote")


