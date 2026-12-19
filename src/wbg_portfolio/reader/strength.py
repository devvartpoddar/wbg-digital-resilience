"""The strength marker beside a sentence: where its first-pass probability sits in the band rule, in the
published thresholds (about.about()["floors"]). No query; the thresholds are handed in."""
import pandas as pd


def strength_levels(floors):
    """How far a sentence's first-pass probability sits in the band rule, in the published thresholds
    (about()["floors"]): ((at or above, bars, words), ...), highest first. The strength marker beside a
    sentence reads this, so it moves with the panel at the next publish."""
    low, context = floors["band.low"], floors["band.context"]
    return ((context, 3, f"probability {context:.2f} or more"),
            (low, 2, f"probability {low:.2f} to {context:.2f}"),
            (0.0, 1, f"probability below {low:.2f}"))


def strength(p, levels):
    """(bars, words) for probability p under strength_levels; None when p is missing."""
    if p is None or pd.isna(p):
        return None
    return next((bars, words) for at, bars, words in levels if p >= at)
