import chess
import pytest

from chessx.explain import sacrifice
from chessx.positional import purposes
from chessx.tactics import detect, loose, see, walk


def kinds(fen, uci):
    b = chess.Board(fen)
    return {m["type"]: m["text"] for m in detect(b, chess.Move.from_uci(uci))}


@pytest.mark.parametrize("fen, uci, kind, text", [
    ("r3k3/8/8/3N4/8/8/8/4K3 w - - 0 1", "d5c7", "fork", "forks the king on e8 and rook on a8"),
    ("4k3/8/2n5/8/8/8/8/4KB2 w - - 0 1", "f1b5", "pin", "pins the knight on c6 to the king"),
    ("3qk3/8/5n2/8/8/8/8/2B1K3 w - - 0 1", "c1g5", "pin", "pins the knight on f6 against the queen on d8"),
    ("q7/8/8/3k4/8/8/8/4KB2 w - - 0 1", "f1g2", "skewer", "skewers the king on d5, with the queen on a8 behind it"),
    ("4k3/8/8/8/4N3/8/8/K3R3 w - - 0 1", "e4c5", "discovered check", "uncovers a check from the rook on e1"),
    ("6k1/5ppp/8/8/8/8/8/K3R3 w - - 0 1", "e1e8", "back-rank mate", None),
    ("6rk/6pp/8/6N1/8/8/8/K7 w - - 0 1", "g5f7", "smothered mate", None),
    ("4k3/8/8/3r4/8/8/8/3QK3 w - - 0 1", "d1d5", "hanging piece", "takes the undefended rook on d5"),
    ("4k3/P7/8/8/8/8/8/4K3 w - - 0 1", "a7a8q", "promotion", "promotes to a queen"),
])
def test_motif_is_found(fen, uci, kind, text):
    found = kinds(fen, uci)
    assert kind in found
    if text:
        assert found[kind] == text


def test_fork_by_a_piece_that_can_be_taken_is_not_reported():
    assert "fork" not in kinds("r3k3/3q4/8/3N4/8/8/8/4K3 w - - 0 1", "d5c7")


def test_exchange_evaluation():
    b = chess.Board("4k3/2p5/3p4/8/8/8/3R4/3RK3 w - - 0 1")
    assert see(b, chess.Move.from_uci("d2d6")) == -3  # +1 -5 +1
    assert loose(b, chess.D6) == 0
    assert loose(chess.Board("4k3/8/3p4/8/8/8/3R4/3RK3 w - - 0 1"), chess.D6) == 1


def test_line_net_ignores_an_unfinished_exchange():
    b = chess.Board("4k3/2p5/3n4/8/8/8/3R4/4K3 w - - 0 1")
    assert walk(b, ["d2d6", "c7d6"], chess.WHITE)["net"] == -2
    assert walk(b, ["d2d6"], chess.WHITE)["net"] == 0


def test_sacrifice_needs_real_material_on_offer():
    b = chess.Board("4k3/2p5/3p4/8/8/8/3R4/3RK3 w - - 0 1")
    assert sacrifice(b, chess.Move.from_uci("d2d6")) == (chess.D6, 3)
    assert sacrifice(b, chess.Move.from_uci("d2d3")) is None


def test_leaving_check_does_not_count_as_a_new_attack():
    # Black's queen already hit e4; the king only steps out of check.
    b = chess.Board("r1b1kbnr/ppNp1pp1/2n3qp/8/2BpPB2/5N2/PPP2PPP/R2QK2R b KQkq - 0 8")
    assert not any("attacks" in p for p in purposes(b, chess.Move.from_uci("e8d8")))
    # A real new attack is still reported.
    b = chess.Board("4k3/8/8/3p4/8/8/8/R3K3 w - - 0 1")
    assert "attacks the pawn on d5" in purposes(b, chess.Move.from_uci("a1a5"))
