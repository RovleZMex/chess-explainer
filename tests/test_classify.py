import pytest

from chessx.classify import classify, game_accuracy, move_accuracy, win_prob

BASE = dict(loss=0.0, is_best=True, legal_count=30, in_book=False, win_before=.6, win_after=.6,
            win_second=.59, sacrifice=False, routine=False, prev_loss=0.0)


@pytest.mark.parametrize("change, label", [
    ({}, "best"),
    ({"legal_count": 1}, "forced"),
    ({"in_book": True}, "book"),
    ({"in_book": True, "is_best": False, "loss": .3}, "blunder"),
    ({"win_second": .4}, "great"),
    ({"win_second": .4, "routine": True}, "best"),
    ({"sacrifice": True}, "brilliant"),
    ({"sacrifice": True, "win_second": .97}, "best"),
    ({"is_best": False, "loss": .02}, "excellent"),
    ({"is_best": False, "loss": .05}, "good"),
    ({"is_best": False, "loss": .10}, "inaccuracy"),
    ({"is_best": False, "loss": .20}, "mistake"),
    ({"is_best": False, "loss": .21}, "blunder"),
    ({"is_best": False, "loss": .25, "win_before": .8, "win_after": .55, "prev_loss": .25}, "miss"),
    ({"is_best": False, "loss": .25, "win_before": .8, "win_after": .55, "prev_loss": .25, "punished": True}, "blunder"),
])
def test_labels(change, label):
    assert classify(**{**BASE, **change}) == label


def test_win_probability():
    assert win_prob(0, None) == .5
    assert win_prob(None, 3) == 1 and win_prob(None, -3) == 0 and win_prob(None, 0) == 0
    assert win_prob(100, None) == pytest.approx(.591, abs=.001)


def test_accuracy():
    assert move_accuracy(0) == pytest.approx(100, abs=.01)
    assert move_accuracy(1) == 0
    assert game_accuracy([.5] * 5, [0, 0, 0, 0], True) == 100
    assert game_accuracy([.5, .5, .9, .9, .9], [0, .4, 0, 0], False) < 80
