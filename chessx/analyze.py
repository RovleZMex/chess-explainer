"""Analyse whole games, single what-if moves and piece values."""
import io
import re
from collections import Counter
from concurrent.futures import as_completed

import chess
import chess.pgn

from .classify import ERRORS, LABELS, game_accuracy, win_prob
from .explain import explain_move, null_board, terminal_line
from .openings import book

PRESETS = {"quick": 150_000, "standard": 600_000, "deep": 2_500_000}


class InputError(ValueError):
    """Something is wrong with what the user supplied."""


def read_games(text):
    games, stream = [], io.StringIO(text.lstrip("\ufeff"))
    while len(games) < 500:
        game = chess.pgn.read_game(stream)
        if game is None:
            break
        if game.next() is not None:
            games.append(game)
    if not games:
        raise InputError("No chess game with moves was found. Drop a .pgn file exported from chess.com.")
    return games


def header_summary(game):
    h = game.headers
    keys = ("White", "Black", "WhiteElo", "BlackElo", "Result", "Date", "TimeControl", "Termination", "Link", "Event")
    return {k: h.get(k, "") for k in keys} | {"plies": sum(1 for _ in game.mainline_moves())}


def _submit(pool, board, root_fen, moves, nodes, multipv=3):
    if terminal_line(board):
        return None
    return pool.submit_search(root_fen, moves, nodes, multipv, board.chess960)


def _submit_null(pool, board, nodes):
    nb = null_board(board)
    return pool.submit_search(nb.fen(), [], max(50_000, nodes // 5), 1, board.chess960) if nb else None


def _clocks(game):
    """Seconds left and seconds spent per ply, when the PGN has clock tags."""
    m = re.fullmatch(r"(\d+)(?:\+(\d+(?:\.\d+)?))?", game.headers.get("TimeControl", ""))
    start, inc = (float(m[1]), float(m[2] or 0)) if m else (None, 0)
    last = {True: start, False: start}
    out = []
    for node in game.mainline():
        color, clock = not node.turn(), node.clock()
        spent = None
        if clock is not None and last[color] is not None:
            spent = round(max(0, last[color] - clock + inc), 1)
        out.append((clock, spent))
        last[color] = clock
    return out


def analyze_game(pool, game, preset="standard"):
    """Yield progress events, then one result event."""
    if preset not in PRESETS:
        raise InputError("Unknown analysis depth")
    board = game.board()
    if board.uci_variant != "chess":
        raise InputError(f"This is a {type(board).aliases[0]} game. Only standard chess and Chess960 are supported.")
    if not board.is_valid():
        raise InputError("The starting position in this PGN is not legal.")
    nodes = PRESETS[preset]
    root = board.fen()
    boards, ucis, moves = [board.copy()], [], list(game.mainline_moves())
    for m in moves:
        ucis.append(board.uci(m))
        board.push(m)
        boards.append(board.copy())

    futures, main, null = {}, {}, {}
    try:
        for i, b in enumerate(boards):
            for store, f in ((main, _submit(pool, b, root, ucis[:i], nodes)), (null, _submit_null(pool, b, nodes))):
                if f:
                    futures[f] = (store, i)
        total = len(futures)
        yield {"type": "progress", "done": 0, "total": total}
        for n, f in enumerate(as_completed(futures), 1):
            store, i = futures[f]
            store[i] = f.result()
            yield {"type": "progress", "done": n, "total": total}
    finally:
        for f in futures:
            f.cancel()

    names, clocks = book(), _clocks(game)
    out, opening, in_book, prev_loss = [], None, True, 0.0
    for i, m in enumerate(moves):
        epd = boards[i + 1].epd()
        in_book = in_book and epd in names
        if in_book and names[epd]:
            opening = names[epd]
        e = explain_move(boards[i], m, main[i], main.get(i + 1), null.get(i), null.get(i + 1), in_book, prev_loss)
        e.update(ply=i + 1, clock=clocks[i][0], spent=clocks[i][1], opening=opening)
        if e["label"] == "brilliant":
            _add_accept_line(pool, boards[i + 1], e, nodes)
        prev_loss = e["loss"]
        out.append(e)

    first = main[0]["lines"][0]
    w0 = win_prob(first["cp"], first["mate"])
    yield {"type": "result", "headers": header_summary(game), "startFen": root,
           "startWin": round(w0 if boards[0].turn else 1 - w0, 4), "opening": opening, "preset": preset,
           "moves": out, "summary": summarize(out, w0 if boards[0].turn else 1 - w0),
           "warnings": [str(e) for e in game.errors][:3]}


def _add_accept_line(pool, after, e, nodes):
    """Show what happens when the offered piece is taken."""
    from .explain import sacrifice
    from .tactics import see, side_name, walk
    before = chess.Board(e["fenBefore"], chess960=after.chess960)
    move = before.parse_uci(e["uci"])
    sac = sacrifice(before, move)
    if not sac:
        return
    takes = [m for m in after.generate_legal_captures() if m.to_square == sac[0]]
    take = max(takes, key=lambda m: see(after, m))
    b = after.copy()
    b.push(take)
    if terminal_line(b):
        return
    res = pool.search(b.fen(), [], nodes, 1, b.chess960)["lines"][0]
    line = walk(before, [e["uci"], after.uci(take)] + res["pv"], before.turn, 0, 12)
    p = win_prob(res["cp"], res["mate"])
    who = side_name(before.turn)
    end = f"{who} mates in {res['mate']}" if (res["mate"] or 0) > 0 else f"{who} still has {p:.0%} winning chances"
    e["sections"].insert(0, {"kind": "good", "title": "If the piece is taken",
                             "text": f"After {after.san(take)}, {end}.", "line": line})


def summarize(moves, start_win):
    # accuracy alternates colours by index, so pad when Black moves first
    pad = 0 if not moves or moves[0]["white"] else 1
    wins = [start_win] * (1 + pad) + [m["winWhite"] for m in moves]
    losses = [0.0] * pad + [m["loss"] for m in moves]
    out = {}
    for color, key in ((True, "white"), (False, "black")):
        mine = [m for m in moves if m["white"] == color]
        bad = [m for m in mine if m["label"] in ERRORS]
        phases = {}
        for ph in ("opening", "middlegame", "endgame"):
            acc = [m["accuracy"] for m in mine if m["phase"] == ph]
            phases[ph] = round(sum(acc) / len(acc), 1) if acc else None
        labels = Counter(m["label"] for m in mine)
        out[key] = {"accuracy": game_accuracy(wins, losses, color) if mine else None,
                    "labels": {l: labels[l] for l in LABELS}, "phases": phases,
                    "causes": Counter(m["cause"].split(":")[0] for m in bad).most_common(),
                    "lessons": _lessons(mine, bad)}
    turning = sorted((m for m in moves if m["loss"] >= .10), key=lambda m: -m["loss"])[:5]
    out["turning"] = sorted(m["ply"] for m in turning)
    return out


ADVICE = {
    "Hung a piece": "Before each move, check whether any of your pieces can be taken for free.",
    "Allowed a tactic": "Look at your opponent's checks, captures and attacks before committing to a move.",
    "Allowed mate": "Check your king's escape squares whenever enemy pieces are nearby.",
    "Lost material by force": "Calculate one reply further when pieces are in contact.",
    "Ignored a threat": "Ask what your opponent's last move threatens before starting your own plan.",
    "Missed mate": "With an attack going, look at every check first.",
    "Missed winning material": "When your opponent slips, look for forcing moves: checks, captures, then threats.",
    "Positional": "No clear tactic was found. Compare the plans in the best lines with yours.",
}


def _lessons(mine, bad):
    out = []
    for cause, n in Counter(m["cause"].split(":")[0] for m in bad if m["label"] != "inaccuracy").most_common(2):
        plies = [m["ply"] for m in bad if m["cause"].split(":")[0] == cause and m["label"] != "inaccuracy"]
        out.append({"title": f"{cause} ({n}×)", "text": ADVICE[cause], "plies": plies})
    timed = [m for m in mine if m["spent"] is not None and m["label"] not in ("book", "forced")]
    slips = [m for m in timed if m["label"] in ("mistake", "blunder", "miss")]
    if len(slips) >= 2 and len(timed) - len(slips) >= 5:
        a = sum(m["spent"] for m in slips) / len(slips)
        rest = [m for m in timed if m not in slips]
        b = sum(m["spent"] for m in rest) / len(rest)
        if a < .6 * b:
            out.append({"title": "Errors came from fast moves", "plies": [m["ply"] for m in slips],
                        "text": f"Serious errors took {a:.0f}s on average, other moves {b:.0f}s."})
        elif a > 1.7 * b:
            out.append({"title": "Errors came after long thinks", "plies": [m["ply"] for m in slips],
                        "text": f"Serious errors took {a:.0f}s on average, other moves {b:.0f}s. These positions were hard for you."})
    return out


def _board(fen, chess960=False):
    try:
        b = chess.Board(fen, chess960=chess960)
    except ValueError as e:
        raise InputError("Invalid position") from e
    if not b.is_valid():
        raise InputError("Illegal position")
    return b


def explain_what_if(pool, fen, uci, preset="standard"):
    """Explain any legal move in any position."""
    board = _board(fen)
    try:
        move = board.parse_uci(uci)
    except ValueError as e:
        raise InputError("That move is not legal here") from e
    nodes = PRESETS.get(preset, PRESETS["standard"])
    after = board.copy()
    after.push(move)
    jobs = [_submit(pool, board, fen, [], nodes), _submit(pool, after, fen, [uci], nodes),
            _submit_null(pool, board, nodes), _submit_null(pool, after, nodes)]
    return explain_move(board, move, *[j.result() if j else None for j in jobs])


def legal_moves(fen):
    out = {}
    for m in _board(fen).legal_moves:
        out.setdefault(chess.square_name(m.from_square), []).append(chess.square_name(m.to_square))
    return out


def piece_values(pool, fen):
    """What each piece contributes: static evaluation with and without it."""
    board = _board(fen)
    if board.is_check():
        raise InputError("Piece values are not available while a king is in check.")
    with pool.engine() as eng:
        base = eng.static_eval(board.fen())
        out = {}
        for sq, p in board.piece_map().items():
            if p.piece_type == chess.KING:
                continue
            b = board.copy(stack=False)
            b.remove_piece_at(sq)
            b.ep_square = None
            b.castling_rights = b.clean_castling_rights()
            if not b.is_valid() or b.is_check():
                continue
            v = eng.static_eval(b.fen())
            if v is not None and base is not None:
                out[chess.square_name(sq)] = round((base - v) * (1 if p.color else -1), 1)
    return {"base": base, "values": out}
