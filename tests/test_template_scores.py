"""template_scores against a plain count: a unit's share is the part of its word runs that
enough other projects print."""
import random

from wbg_portfolio.search import units as U


def plain(units, texts):
    runs, own = [], []
    for u in units:
        t = texts(u["doc_id"])
        body = t[int(u["char_start"]):int(u["char_end"])]
        if u["lead_in_start"]:
            body = t[int(u["lead_in_start"]):int(u["lead_in_end"])] + "\n" + body
        w = U.WORD.findall(body.lower())
        runs.append([" ".join(w[i:i + U.TEMPLATE_SHINGLE])
                     for i in range(max(0, len(w) - U.TEMPLATE_SHINGLE + 1))])
        own.append({p for p in u["project_ids"].split("|") if p})
    printed = {}
    for r, o in zip(runs, own):
        for x in r:
            printed.setdefault(x, set()).update(o)
    out = []
    for r, o in zip(runs, own):
        hit = sum(1 for x in set(r) if o and len(printed[x]) - len(o) >= U.TEMPLATE_MIN_PROJECTS)
        out.append(f"{hit / len(r):.2f}" if r else "0.00")
    return out


def test_shares_match_a_plain_count():
    rng = random.Random(3)
    vocab = ["".join(rng.choice("abcdefgh") for _ in range(3)) for _ in range(60)]
    shared = [" ".join(rng.choice(vocab) for _ in range(rng.randint(8, 20))) for _ in range(10)]
    docs, units = {}, []
    for d in range(6):
        sents = shared + [" ".join(rng.choice(vocab) for _ in range(rng.randint(0, 25)))
                          for _ in range(30)]
        docs[str(d)] = "\n".join(sents)
        pos = 0
        for k, s in enumerate(sents):
            units.append({"doc_id": str(d), "char_start": str(pos), "char_end": str(pos + len(s)),
                          "lead_in_start": "0" if k % 7 == 0 else "",
                          "lead_in_end": "5" if k % 7 == 0 else "",
                          "project_ids": "|".join(rng.sample(["P1", "P2", "P3", "P4", "P5"],
                                                             rng.randint(0, 3)))})
            pos += len(s) + 1
    want = plain(units, lambda d: docs[d])
    U.template_scores(units, lambda d: docs[d])
    assert [u["template_share"] for u in units] == want
    assert any(s != "0.00" for s in want)
