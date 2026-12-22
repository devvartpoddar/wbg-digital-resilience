"""The seeded hash that decides a draw: the same seed and item always give the same number in [0, 1)."""
import hashlib


def uniform(seed, item):
    """A hash of the seed and the item read as a number in [0, 1); an item is in a sample when it is below its chance."""
    h = hashlib.sha256(f"{seed}\t{item}".encode("utf-8")).hexdigest()
    return int(h[:15], 16) / 16 ** 15
