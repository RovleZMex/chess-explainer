"""Readable positional factors, in rough pawn units.

These are human heuristics. Stockfish does not expose its reasons, so they are
used to compare positions, never presented as the engine's own evaluation.
"""
import chess

from .tactics import VAL, at

FACTORS = {
    "material": "Material",
    "mobility": "Piece activity",
    "king": "King safety",
    "structure": "Pawn structure",
    "passed": "Passed pawns",
    "center": "Centre control",
    "development": "Development",
}
CENTER = chess.SquareSet([chess.D4, chess.E4, chess.D5, chess.E5])


def non_pawn(board):
    return sum(VAL[p.piece_type] for p in board.piece_map().values() if p.piece_type not in (1, 6))


def passed(board, sq):
    color = board.color_at(sq)
    f, r = chess.square_file(sq), chess.square_rank(sq)
    for s in board.pieces(chess.PAWN, not color):
        ahead = chess.square_rank(s) > r if color else chess.square_rank(s) < r
        if ahead and abs(chess.square_file(s) - f) <= 1:
            return False
    return True


def _side(board, c):
    out = {}
    pawns = board.pieces(chess.PAWN, c)
    files = [chess.square_file(s) for s in pawns]
    out["material"] = sum(VAL[p.piece_type] for p in board.piece_map().values()
                          if p.color == c and p.piece_type != chess.KING)
    enemy_pawn_hits = chess.SquareSet()
    for s in board.pieces(chess.PAWN, not c):
        enemy_pawn_hits |= board.attacks(s)
    own = chess.SquareSet(board.occupied_co[c])
    mob = 0
    for t, w in ((chess.KNIGHT, .09), (chess.BISHOP, .08), (chess.ROOK, .06), (chess.QUEEN, .03)):
        for s in board.pieces(t, c):
            mob += w * len(board.attacks(s) - own - enemy_pawn_hits)
    out["mobility"] = mob

    k = board.king(c)
    zone = chess.SquareSet(chess.BB_KING_ATTACKS[k]) | chess.SquareSet([k])
    weight = min(1.0, non_pawn(board) / 40)  # matters less once pieces are traded
    danger = 0
    for t, w in ((chess.KNIGHT, .2), (chess.BISHOP, .2), (chess.ROOK, .3), (chess.QUEEN, .45)):
        for s in board.pieces(t, not c):
            danger += w * min(2, len(board.attacks(s) & zone))
    kf = chess.square_file(k)
    for f in range(max(0, kf - 1), min(7, kf + 1) + 1):
        if f not in files:
            danger += .3
    out["king"] = -danger * weight

    structure = 0
    for f in set(files):
        structure -= .3 * (files.count(f) - 1)
        if f - 1 not in files and f + 1 not in files:
            structure -= .25 * files.count(f)
    out["structure"] = structure
    out["passed"] = sum([0, .1, .15, .3, .6, 1.1, 2.0, 0][chess.square_rank(s) if c else 7 - chess.square_rank(s)]
                        for s in pawns if passed(board, s))
    out["center"] = sum(.12 * len(board.attackers(c, s)) for s in CENTER) + .2 * len(pawns & CENTER)
    home = chess.SquareSet(chess.BB_RANK_1 if c else chess.BB_RANK_8)
    minors = board.pieces(chess.KNIGHT, c) | board.pieces(chess.BISHOP, c)
    out["development"] = -.3 * len(minors & home) if non_pawn(board) > 40 else 0
    return out


def factors(board):
    w, b = _side(board, True), _side(board, False)
    return [{"key": k, "name": n, "white": round(w[k], 2), "black": round(b[k], 2),
             "diff": round(w[k] - b[k], 2)} for k, n in FACTORS.items()]


def compare(played_end, best_end, side, minimum=.35):
    """Factors that are clearly worse for `side` after the played line."""
    sign = 1 if side else -1
    p = {f["key"]: f["diff"] * sign for f in factors(played_end)}
    q = {f["key"]: f["diff"] * sign for f in factors(best_end)}
    gaps = sorted(((q[k] - p[k], k) for k in FACTORS if k != "material"), reverse=True)
    return [FACTORS[k].lower() for g, k in gaps if g >= minimum][:2]


def purposes(board, move):
    """Plain facts about what a move does, most important first (at most 3)."""
    from .tactics import captured_value, loose, loose_pieces, name, see, value
    me, opp = board.turn, not board.turn
    after = board.copy(stack=False)
    after.push(move)
    to, frm = move.to_square, move.from_square
    sq = chess.square_name(to)
    if after.is_checkmate():
        return ["delivers checkmate"]
    if board.is_castling(move):
        out = ["castles, tucking the king away and bringing the rook into play"]
        return out + (["gives check"] if after.is_check() else [])
    pt = board.piece_type_at(frm)
    out = []
    if move.promotion:
        out.append(f"promotes to a {chess.piece_name(move.promotion)}")
    if board.is_capture(move):
        victim = "pawn" if board.is_en_passant(move) else name(board, to)
        gain, net = captured_value(board, move), see(board, move)
        if board.move_stack and board.peek().to_square == to and net >= 0:
            out.append(f"recaptures on {sq}")
        elif net >= gain and gain:
            out.append(f"takes the {victim} on {sq} with nothing able to recapture profitably")
        elif net > 0:
            out.append(f"takes the {victim} on {sq} and comes out ahead in the exchange")
        elif net == 0:
            out.append(f"trades on {sq}")
        else:
            out.append(f"takes the {victim} on {sq}, giving up material")
    if after.is_check():
        out.append("gives check")
    if not board.is_check():
        was = loose_pieces(board, me)
        if frm in was and loose(after, to) <= 0:
            out.append(f"moves the {name(board, frm)} out of danger")
        saved = [s for s in was if s != frm and after.color_at(s) == me and loose(after, s) <= 0]
        if saved:
            out.append(f"protects the {at(board, saved[0])}, which was hanging")

    def newly(s):  # the move itself must add the attacker, not just end a check
        return board.color_at(s) == opp and loose(board, s) <= 0 and after.attackers(me, s) - board.attackers(me, s)

    fresh = [s for s in loose_pieces(after, opp) if newly(s)]
    if fresh:
        out.append("attacks the " + " and the ".join(at(after, s) for s in fresh[:2]))
    elif not board.is_capture(move):
        pawns = [s for s in loose_pieces(after, opp, 1) if value(after, s) == 1 and newly(s)]
        if pawns:
            out.append("attacks the " + " and the ".join(at(after, s) for s in pawns[:2]))
    home = 0 if me else 7
    if pt in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(frm) == home and non_pawn(board) > 40 \
            and chess.square_rank(to) != home:
        out.append(f"develops the {chess.piece_name(pt)}")
    if pt == chess.PAWN:
        if passed(after, to) and not passed(board, frm) and not move.promotion:
            out.append(f"creates a passed pawn on {sq}")
        elif passed(after, to) and not move.promotion:
            out.append("pushes the passed pawn")
        elif to in CENTER:
            out.append("stakes a claim in the centre")
        if any(after.piece_type_at(s) in (2, 3) and after.color_at(s) == opp for s in after.attacks(to)) and not fresh:
            out.append("kicks a minor piece")
    if pt == chess.ROOK:
        f = chess.BB_FILES[chess.square_file(to)]
        if chess.square_file(frm) != chess.square_file(to):
            if not after.pawns & f:
                out.append("puts the rook on an open file")
            elif not after.pawns & after.occupied_co[me] & f:
                out.append("puts the rook on a half-open file")
        if chess.square_rank(to) == (6 if me else 1):
            out.append("brings the rook to the seventh rank")
    if pt == chess.KNIGHT:
        rank = chess.square_rank(to) if me else 7 - chess.square_rank(to)
        chased = any(abs(chess.square_file(s) - chess.square_file(to)) == 1 and
                     (chess.square_rank(s) > chess.square_rank(to)) == me and chess.square_rank(s) != chess.square_rank(to)
                     for s in after.pieces(chess.PAWN, opp))
        if rank in (3, 4, 5) and not chased and \
                any(after.piece_type_at(s) == chess.PAWN for s in after.attackers(me, to)):
            out.append(f"plants the knight on an outpost at {sq}")
    if pt == chess.KING and non_pawn(board) <= 20 and not board.is_check() \
            and sum(chess.square_distance(to, c) for c in CENTER) < sum(chess.square_distance(frm, c) for c in CENTER):
        out.append("activates the king for the endgame")
    if not out:
        a, b = (_side(after, me)[k] - _side(board, me)[k] for k in ("mobility", "center"))
        if a >= .15:
            out.append("makes the pieces more active")
        elif b >= .1:
            out.append("adds control of the centre")
    return out[:3]
