"""CODEMAP.md is true: every source file is in it, the folders import one way, and an exception
is listed there with its reason and nowhere else. The tests mirror the source: a test file is
named after the source file it tests, or sits in tests/end_to_end/."""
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
