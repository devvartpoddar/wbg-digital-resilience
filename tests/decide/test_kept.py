"""The one definition of a kept pair (src/wbg_portfolio/decide/kept.py): it passes the band rule and
its sentence is digital."""
import numpy

from wbg_portfolio.decide import kept


def test_a_pair_is_kept_only_when_it_passes_the_band_rule_and_is_digital():
    assert kept.is_kept(True, True) is True
    assert kept.is_kept(True, False) is False
    assert kept.is_kept(False, True) is False
    assert kept.is_kept(False, False) is False


def test_the_definition_reads_stored_flags_of_any_kind():
    assert kept.is_kept(numpy.int8(1), numpy.bool_(True)) is True
    assert kept.is_kept(1, 0) is False
