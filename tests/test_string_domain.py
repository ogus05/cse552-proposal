from earlyws.domains import FiniteSetOrTop, concat_strings


def test_literal_string_set_join():
    left = FiniteSetOrTop.of(["a"])
    right = FiniteSetOrTop.of(["b"])
    assert left.join(right).values == frozenset({"a", "b"})


def test_string_concatenation():
    left = FiniteSetOrTop.of(["models/"])
    right = FiniteSetOrTop.of(["resnet.pkl"])
    assert concat_strings(left, right).values == frozenset({"models/resnet.pkl"})


def test_top_join_absorbs_finite():
    top = FiniteSetOrTop.top()
    finite = FiniteSetOrTop.of(["x"])
    assert top.join(finite).is_top


def test_cap_overflow_promotes_to_top():
    assert FiniteSetOrTop.of([str(i) for i in range(9)], cap=8).is_top
