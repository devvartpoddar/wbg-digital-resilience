"""The seeded hash of a draw (src/wbg_portfolio/evaluate/hashing.py)."""
from wbg_portfolio.evaluate import hashing


def test_the_hash_chance_of_an_item_is_fixed_by_seed_and_item():
    assert hashing.uniform(3, "a") == hashing.uniform(3, "a") != hashing.uniform(4, "a")
    assert 0 <= hashing.uniform(3, "a") < 1


def test_the_hash_chance_of_a_known_item_never_changes():
    # the first 15 hex digits of sha256("3<tab>a"): a change would draw other items for a stored seed
    assert hashing.uniform(3, "a") == int("3a801bd6266c0ad", 16) / 16 ** 15
