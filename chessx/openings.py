"""Opening book and names from the CC0 lichess-org/chess-openings data."""
import csv
import io
import json
from functools import lru_cache
from pathlib import Path

import chess.pgn

DATA = Path(__file__).resolve().parent.parent / "data"


@lru_cache(1)
def book():
    cache = DATA / "openings.json"
    if cache.exists():
        return json.loads(cache.read_text("utf-8"))
    positions = {}
    for f in sorted(DATA.glob("[a-e].tsv")):
        for row in csv.DictReader(f.open(encoding="utf-8"), delimiter="\t"):
            game = chess.pgn.read_game(io.StringIO(row["pgn"]))
            board = game.board()
            for m in game.mainline_moves():
                board.push(m)
                positions.setdefault(board.epd(), None)
            positions[board.epd()] = f"{row['eco']} {row['name']}"
    cache.write_text(json.dumps(positions), "utf-8")
    return positions
