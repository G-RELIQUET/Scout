"""An answer, or why there is none: never neither."""

import pytest

from scout.core.public import Known, Said


@pytest.mark.parametrize("fine", [{"answer": []}, {"answer": {}}, {"problem": "Rien ici."}])
def test_an_answer_or_a_reason(fine):
    assert Said(**fine)


@pytest.mark.parametrize("wrong", [{}, {"answer": [1], "problem": "Rien ici."}])
def test_never_neither_nor_both(wrong):
    with pytest.raises(ValueError, match="reason"):
        Said(**wrong)


def test_nothing_is_known_at_first():
    known = Known()
    assert (known.sales, known.dangers, known.reaches) == ({}, {}, {})
