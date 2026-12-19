"""Give every package the best-evidenced status there is, from the plan and from the awards."""

# A status that says the contract exists.
CONTRACT_EXISTS = {"Signed", "Completed", "Terminated"}


def resolve_status(kept, awards, counters):
    """Give every package the best-evidenced status there is, and say where it
    came from and as of when."""
    signed = {}
    for a in awards:
        d = a.get("signed_date") or ""
        if a.get("package_id") and d > signed.get(a["package_id"], ""):
            signed[a["package_id"]] = d
    for r in kept:
        cands = []
        # (date, precedence, ...): on the same date a signed contract is the firmer fact, so
        # it wins rather than the alphabet deciding.
        if r["status"] != "unknown":
            cands.append((r.get("_disclosed", ""), 0, r["status"], "plan"))
        d = signed.get(r["package_id"])
        if d and r["status"] not in CONTRACT_EXISTS:
            cands.append((d, 1, "Signed", "award"))
        if cands:
            when, _, st, src = max(cands)
            r["status"], r["status_source"], r["status_as_of"] = st, src, when
        else:
            r["status_source"], r["status_as_of"] = "none", ""
        counters[f"status_source_{r['status_source']}"] += 1
        r.pop("_disclosed", None)
