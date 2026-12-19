from hypothesis import given
from hypothesis import strategies as st

from nick.avail import ALWAYS, NEVER, Avail, ExecEvent, Phase, join_all

stamps = st.one_of(
    st.just(ALWAYS),
    st.just(NEVER),
    st.builds(Avail.at, st.integers(-50, 50), st.sampled_from(list(Phase))),
)


def test_event_order_within_a_bar():
    phases = [Avail.at(0, p) for p in Phase]
    assert phases == sorted(phases)
    assert Avail.at(0, Phase.POST_CLOSE) < Avail.at(1, Phase.PRE_OPEN)


def test_bounds():
    assert ALWAYS < Avail.at(-(10**6), Phase.PRE_OPEN)
    assert Avail.at(10**6, Phase.POST_CLOSE) < NEVER


@given(stamps, stamps)
def test_join_is_least_upper_bound(a, b):
    j = a.join(b)
    assert a <= j and b <= j
    assert j in (a, b)
    assert a.join(b) == b.join(a)


@given(stamps, stamps, stamps)
def test_join_associative(a, b, c):
    assert a.join(b).join(c) == a.join(b.join(c))


@given(stamps, stamps, st.integers(-20, 20))
def test_shift_is_monotone(a, b, k):
    if a <= b:
        assert a.shift(k) <= b.shift(k)


@given(stamps, st.integers(-20, 20))
def test_shift_inverse(a, k):
    assert a.shift(k).shift(-k) == a


def test_join_all_empty_is_bottom():
    assert join_all([]) == ALWAYS


def test_strict_rule_at_close():
    close = Avail.at(0, Phase.CLOSE)
    assert not close.known_strictly_before(ExecEvent.CLOSE.stamp)
    assert close.known_strictly_before(ExecEvent.NEXT_OPEN.stamp)
    assert Avail.at(0, Phase.OPEN).known_strictly_before(ExecEvent.CLOSE.stamp)
    assert not Avail.at(0, Phase.OPEN).known_strictly_before(ExecEvent.OPEN.stamp)


def test_display():
    assert str(Avail.at(0, Phase.CLOSE)) == "close of t"
    assert str(Avail.at(-1, Phase.POST_CLOSE)) == "post-close of t-1"
    assert str(Avail.at(2, Phase.OPEN)) == "open of t+2"
