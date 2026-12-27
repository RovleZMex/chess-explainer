"""End to end, with the real engine."""
from pathlib import Path

import pytest

from chessx.analyze import InputError, analyze_game, explain_what_if, piece_values, read_games
from chessx.engine import ENGINE_PATH, Pool

pytestmark = pytest.mark.skipif(not ENGINE_PATH.exists(), reason="Stockfish is not installed")
PGN = Path(__file__).with_name("opera.pgn").read_text("utf-8")


@pytest.fixture(scope="module")
def pool():
    p = Pool()
    yield p
    p.close()


def run(pool, pgn, preset="quick"):
    return list(analyze_game(pool, read_games(pgn)[0], preset))


def test_opera_game(pool):
    events = run(pool, PGN)
    assert events[-2]["done"] == events[-2]["total"]
    r = events[-1]
    by = {(m["no"], m["white"]): m for m in r["moves"]}
    assert r["opening"] == "C41 Philidor Defense"
    assert by[16, True]["san"] == "Qb8+" and by[16, True]["label"] == "brilliant"
    assert by[16, True]["sections"][0]["text"] == "After Nxb8, White mates in 1."
    assert by[16, False]["label"] == "forced"
    assert by[17, True]["label"] == "best" and by[17, True]["evalText"] == "#"
    assert by[1, True]["clock"] == 598 and by[2, True]["spent"] == 8
    assert r["summary"]["white"]["accuracy"] > r["summary"]["black"]["accuracy"]


def test_same_game_gives_same_analysis(pool):
    assert run(pool, PGN)[-1] == run(pool, PGN)[-1]


def test_mate_and_hanging_piece_are_named(pool):
    r = run(pool, "1. f3 e5 2. g4 Qh4# 0-1")[-1]
    m = r["moves"][2]
    assert (m["label"], m["cause"], m["headline"]) == ("blunder", "Allowed mate", "g4 walks into a forced mate.")
    r = run(pool, "1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. d3 h6 5. Nc3 Bc5 6. Nxe5 *")[-1]
    m = r["moves"][-1]
    assert m["cause"] == "Hung a piece" and "knight on e5" in m["headline"]


def test_black_to_move_start_and_chess960(pool):
    r = run(pool, '[SetUp "1"]\n[FEN "6k1/5ppp/8/8/8/8/5PPP/r5K1 w - - 0 1"]\n\n*\n\n1. e4 e5 *')
    assert r[-1]["moves"][0]["san"] == "e4"  # the game without moves is skipped
    fen = "4r1k1/5ppp/8/8/8/8/5PPP/6K1 b - - 0 1"
    r = run(pool, f'[SetUp "1"]\n[FEN "{fen}"]\n\n1... Re1# 0-1')[-1]
    assert r["moves"][0]["white"] is False and r["summary"]["white"]["accuracy"] is None
    fen = "bqnbrkrn/pppppppp/8/8/8/8/PPPPPPPP/BQNBRKRN w GEge - 0 1"
    r = run(pool, f'[Variant "Chess960"]\n[SetUp "1"]\n[FEN "{fen}"]\n\n1. Ng3 Ng6 2. O-O O-O *')[-1]
    assert [m["san"] for m in r["moves"]] == ["Ng3", "Ng6", "O-O", "O-O"]


def test_bad_input_is_rejected(pool):
    for text in ("", "hello there", '[White "a"]\n\n*'):
        with pytest.raises(InputError):
            read_games(text)
    with pytest.raises(InputError, match="Crazyhouse"):
        run(pool, '[Variant "Crazyhouse"]\n\n1. e4 e5 *')


def test_what_if_and_piece_values(pool):
    fen = "r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 3 3"
    m = explain_what_if(pool, fen, "g8f6", "quick")
    assert m["label"] == "blunder" and m["cause"] == "Ignored a threat"
    with pytest.raises(InputError):
        explain_what_if(pool, fen, "g8g5")
    v = piece_values(pool, fen)["values"]
    assert min(v["d8"], v["a8"]) > v["a7"] and "e8" not in v
