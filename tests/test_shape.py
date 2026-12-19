"""CODEMAP.md is true: every source file is in it, the folders import one way, and an exception
is listed there with its reason and nowhere else. The tests mirror the source both ways: a test file is
named after the source file it tests, or sits in tests/end_to_end/; and a source file has its test file,
unless the table NO_MIRROR says why not."""
import ast
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.join(ROOT, "src", "wbg_portfolio")
TESTS = os.path.join(ROOT, "tests")
CROSSING = "end_to_end"       # the folder of tests that cross jobs: named for what they check
TOP = "(top)"


def codemap():
    with open(os.path.join(ROOT, "CODEMAP.md"), encoding="utf-8") as fh:
        return fh.read()


def section(title):
    """The text from one bold lead-in of CODEMAP.md to the next; nothing once the lead-in is gone
    (a list that emptied was deleted, and nothing may be found in its place)."""
    after = codemap().split(f"**{title}", 1)[1:]
    return after[0].split("\n**", 1)[0] if after else ""


def folders():
    """Folder -> its files, in the table's order: the order a folder may import in."""
    out = {}
    for line in codemap().split("## The one exception")[0].splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 4 and (cells[0].startswith("`") or cells[0] == TOP):
            out[cells[0].strip("`/")] = re.findall(r"`(\w+\.py)`", cells[2])
    return out


def name(folder, file):
    return file if folder == TOP else f"{folder}/{file}"


def sources():
    """Every source file, as CODEMAP.md names it: folder/file.py, or file.py at the top."""
    out = []
    for base, _, names in os.walk(PACKAGE):
        for n in names:
            if n.endswith(".py") and n != "__init__.py":
                out.append(os.path.relpath(os.path.join(base, n), PACKAGE).replace(os.sep, "/"))
    return sorted(out)


def imports():
    """File -> the package files it imports, wherever in the file the import stands."""
    known = set(sources())
    out = {}
    for src in known:
        with open(os.path.join(PACKAGE, src), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                found |= {node.module} | {f"{node.module}.{a.name}" for a in node.names}
        files = {m[len("wbg_portfolio."):].replace(".", "/") + ".py" for m in found if m.startswith("wbg_portfolio.")}
        out[src] = (files & known) - {src}
    return out


def test_every_source_file_is_in_the_code_map_and_every_file_named_there_exists():
    mapped = sorted(name(folder, f) for folder, files in folders().items() for f in files)
    assert mapped == sources()


def test_a_folder_imports_only_from_the_folders_above_it():
    order = list(folders())
    assert order[0] == "shared" and order[-1] == TOP, order
    rank = lambda src: order.index(src.split("/")[0] if "/" in src else TOP)   # noqa: E731
    backward = sorted((src, dep) for src, deps in imports().items() for dep in deps if rank(dep) > rank(src))
    listed = sorted(tuple(re.findall(r"`([\w/]+\.py)`", line)[:2])
                    for line in section("Imports that point backward:").splitlines() if line.startswith("| `"))
    assert backward == listed


def test_no_files_import_each_other_in_a_ring():
    graph = imports()

    def reaches(start):
        seen, todo = set(), list(graph[start])
        while todo:
            src = todo.pop()
            if src not in seen:
                seen.add(src)
                todo.extend(graph[src])
        return seen

    ring = sorted(src for src in graph if src in reaches(src))
    listed = sorted(re.findall(r"`([\w/]+\.py)`", section("Files in a ring")))
    assert ring == listed


def test_a_test_file_is_named_after_the_source_file_it_tests():
    known = set(sources())
    stray = []
    for base, _, names in os.walk(TESTS):
        folder = os.path.relpath(base, TESTS).replace(os.sep, "/")
        for n in names:
            if not (n.startswith("test_") and n.endswith(".py")) or folder == CROSSING or (folder, n) == (".", "test_shape.py"):
                continue
            if name(TOP if folder == "." else folder, n[len("test_"):]) not in known:
                stray.append(f"{folder}/{n}")
    assert not stray
    assert CROSSING not in folders()


# Source files with no test file of their own, each with the reason. A file is here only when it holds no
# promise a unit test can hold; the four of web/ need shiny and the applications' kit, which the pipeline's
# environment lacks, so a test of them could not run where this suite runs.
NO_MIRROR = {
    "web/display.py": "constants only (row limits, widths, colours): nothing to run; every page that reads one shows it",
    "web/look.py": "the dashboard's CSS and script as text: checked by the pages' own run in a browser, not by a unit",
    "web/pages.py": "pure layout, a Shiny Express file that renders at top level: checked by the pages' own run; "
                    "what is not layout is in packages.py, charts.py, side_panel.py, downloads.py, filters.py (tested)",
    "web/heads.py": "page pieces built with shiny and kit (no test can run where the pipeline's tests run); "
                    "their counts come from reader/counts.py (tests/reader/test_counts.py) and web/format.py (tested)",
}


def mirror_of(src):
    """The test files that may mirror a source file: tests/<folder>/test_<file>.py, or at the top
    tests/test_<file>.py or tests/end_to_end/test_<file>.py."""
    folder, _, file = src.rpartition("/")
    if folder:
        return [f"{folder}/test_{file}"]
    return [f"test_{file}", f"{CROSSING}/test_{file}"]


def test_a_source_file_has_its_test_file_or_a_reason_in_the_table():
    missing = sorted(src for src in sources() if src not in NO_MIRROR
                     and not any(os.path.exists(os.path.join(TESTS, m)) for m in mirror_of(src)))
    assert not missing, f"no test file for {missing}: write tests/<folder>/test_<file>.py or list it in NO_MIRROR"


def test_a_file_in_the_table_of_files_without_a_test_exists_has_no_test_and_has_a_reason():
    known = set(sources())
    assert sorted(set(NO_MIRROR) - known) == []
    assert sorted(src for src in NO_MIRROR if any(os.path.exists(os.path.join(TESTS, m)) for m in mirror_of(src))) == []
    assert all(len(why) > 20 for why in NO_MIRROR.values())
