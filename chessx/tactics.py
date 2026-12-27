"""Rule-based tactic detectors. Everything reported here is a board fact."""
import chess

VAL = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}
SLIDERS = (chess.BISHOP, chess.ROOK, chess.QUEEN)


def side_name(color):
    return "White" if color else "Black"


def value(board, sq):
    p = board.piece_at(sq)
    return VAL[p.piece_type] if p else 0


def name(board, sq):
    return chess.piece_name(board.piece_type_at(sq))


def at(board, sq):
    return f"{name(board, sq)} on {chess.square_name(sq)}"


def join(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def material(board, side):
    return sum((1 if p.color == side else -1) * VAL[p.piece_type]
               for p in board.piece_map().values() if p.piece_type != chess.KING)


def captured_value(board, move):
    if board.is_en_passant(move):
        gain = 1
    elif board.is_castling(move):
        gain = 0
    else:
        gain = value(board, move.to_square)
    if move.promotion:
        gain += VAL[move.promotion] - 1
    return gain


def _recapture(board, sq):
    """Best gain for the side to move from capturing on sq, cheapest piece first."""
    moves = [m for m in board.generate_legal_captures(to_mask=chess.BB_SQUARES[sq]) if m.to_square == sq]
    if not moves:
        return 0
    m = min(moves, key=lambda m: (value(board, m.from_square), -(m.promotion or 0)))
    return max(0, see(board, m))


def see(board, move):
    """Static exchange evaluation of a legal move, on its target square."""
    gain = captured_value(board, move)
    b = board.copy(stack=False)
    b.push(move)
    return gain - _recapture(b, move.to_square)


def turned(board, color):
    b = board.copy(stack=False)
    if b.turn != color:
        b.turn = color
        b.ep_square = None
    return b


def loose(board, sq):
    """Points the opponent wins by starting an exchange on sq (0 when safe)."""
    p = board.piece_at(sq)
    if not p or p.piece_type == chess.KING:
        return 0
    return _recapture(turned(board, not p.color), sq)


def loose_pieces(board, color, minimum=3):
    return [s for s in chess.SquareSet(board.occupied_co[color])
            if minimum <= value(board, s) < 100 and board.is_attacked_by(not color, s) and loose(board, s) > 0]


def _ray(board, sq):
    """(first, second) enemy pieces lined up from the slider on sq."""
    p = board.piece_at(sq)
    for target in board.attacks(sq):
        q = board.piece_at(target)
        if not q or q.color == p.color:
            continue
        df = chess.square_file(target) - chess.square_file(sq)
        dr = chess.square_rank(target) - chess.square_rank(sq)
        df, dr = (df > 0) - (df < 0), (dr > 0) - (dr < 0)
        f, r = chess.square_file(target) + df, chess.square_rank(target) + dr
        while 0 <= f < 8 and 0 <= r < 8:
            s = chess.square(f, r)
            behind = board.piece_at(s)
            if behind:
                if behind.color != p.color:
                    yield target, s
                break
            f, r = f + df, r + dr


def _mate_motif(after, move):
    k = after.king(after.turn)
    home = 0 if after.turn else 7
    checker = after.piece_type_at(move.to_square)
    around = chess.SquareSet(chess.BB_KING_ATTACKS[k])
    if checker == chess.KNIGHT and all(
            after.color_at(s) == after.turn for s in around):
        return "smothered mate", "is a smothered mate: the king is boxed in by its own pieces"
    if checker in (chess.ROOK, chess.QUEEN) and chess.square_rank(k) == home == chess.square_rank(move.to_square):
        front = [s for s in around if chess.square_rank(s) == (1 if after.turn else 6)]
        if front and all(after.piece_at(s) == chess.Piece(chess.PAWN, after.turn) for s in front):
            return "back-rank mate", "is a back-rank mate: the king is trapped behind its own pawns"
    return "checkmate", "is checkmate"


def detect(board, move):
    """Motifs created by a move: [{"type", "text", "squares"}]; text follows the SAN."""
    me, opp = board.turn, not board.turn
    after = board.copy(stack=False)
    after.push(move)
    to = move.to_square
    out = []

    def add(kind, text, squares=()):
        out.append({"type": kind, "text": text, "squares": [chess.square_name(s) for s in squares]})

    if after.is_checkmate():
        kind, text = _mate_motif(after, move)
        add(kind, text, [after.king(opp)])
        return out
    if board.is_castling(move):
        return out
    if move.promotion:
        add("promotion", f"promotes to a {chess.piece_name(move.promotion)}", [to])

    mine = after.piece_at(to)
    mv = VAL[mine.piece_type]
    safe = loose(after, to) <= 0

    def worth(s, attacker_value):
        v = value(after, s)
        return v == 100 or (v >= 3 and (v > attacker_value or not after.is_attacked_by(opp, s)))

    if safe:
        hit = [s for s in after.attacks(to) if after.color_at(s) == opp and worth(s, mv)]
        if len(hit) >= 2:
            hit.sort(key=lambda s: -value(after, s))
            add("fork", "forks the " + join(at(after, s) for s in hit), hit)
        if mine.piece_type in SLIDERS:
            for front, back in _ray(after, to):
                fv, bv = value(after, front), value(after, back)
                if front in hit and back in hit:
                    continue
                if bv == 100 and fv >= 3:
                    add("pin", f"pins the {at(after, front)} to the king", [front, back])
                elif fv >= 3 and bv > fv and bv > mv and fv != 100:
                    add("pin", f"pins the {at(after, front)} against the {at(after, back)}", [front, back])
                elif fv > bv >= 3 and fv > mv and (bv > mv or not after.is_attacked_by(opp, back) or
                                                   set(after.attackers(opp, back)) == {front}):
                    add("skewer", f"skewers the {at(after, front)}, with the {at(after, back)} behind it", [front, back])

    for s in chess.SquareSet(after.occupied_co[me]):
        if s == to or after.piece_type_at(s) not in SLIDERS:
            continue
        for t in after.attacks(s) - board.attacks(s):
            if after.color_at(t) != opp or move.from_square not in chess.SquareSet.between(s, t):
                continue
            if value(after, t) == 100:
                if after.is_attacked_by(me, t) and to in after.attackers(me, t):
                    add("double check", "gives double check, so the king must move", [t])
                else:
                    add("discovered check", f"uncovers a check from the {at(after, s)}", [s, t])
            elif worth(t, value(after, s)):
                add("discovered attack", f"uncovers an attack from the {at(after, s)} on the {at(after, t)}", [s, t])

    if board.is_capture(move) and not board.is_en_passant(move):
        cv = value(board, to)
        if cv >= 3 and not board.is_attacked_by(opp, to):
            add("hanging piece", f"takes the undefended {at(board, to)}", [to])
        for t in board.attacks(to):
            if t != to and board.color_at(t) == opp and value(board, t) in (3, 5, 9) \
                    and board.is_attacked_by(me, t) and loose(board, t) <= 0 < loose(after, t):
                add("removes the defender", f"removes the defender of the {at(board, t)}", [to, t])

    if not after.is_check():
        for t in loose_pieces(after, opp):
            if t in board.piece_map() and board.color_at(t) == opp and loose(board, t) > 0:
                continue
            if _trapped(after, t):
                add("trapped piece", f"traps the {at(after, t)}, which has no safe square", [t])
    return out


def _trapped(after, sq):
    pv = value(after, sq)
    for m in after.legal_moves:
        if m.from_square != sq:
            continue
        gain = captured_value(after, m)
        b = after.copy(stack=False)
        b.push(m)
        if pv - gain <= 0 or loose(b, m.to_square) - gain < min(2, pv):
            return False
    return True


def walk(board, ucis, side, offset=0, max_ply=11):
    """Play out a line and report what it nets for `side`.

    `offset` is material `side` had just lost before the line starts, so a
    recapture counts as evening the score rather than as a gain."""
    b = board.copy(stack=False)
    base = material(b, side)
    steps, settled = [], []
    moves = []
    for u in ucis[:max_ply]:
        try:
            moves.append(b.parse_uci(u))
        except ValueError:
            break
        b.push(moves[-1])
    b = board.copy(stack=False)
    prev = board.peek().to_square if board.move_stack and offset else None
    for i, m in enumerate(moves):
        mover, no = b.turn, b.fullmove_number
        motifs = detect(b, m)
        if prev == m.to_square:  # a recapture is not a hanging piece
            motifs = [x for x in motifs if x["type"] != "hanging piece"]
        prev = m.to_square if b.is_capture(m) else None
        san, uci = b.san(m), b.uci(m)
        b.push(m)
        steps.append({"san": san, "uci": uci, "fen": b.fen(), "white": mover, "no": no, "motifs": motifs})
        diff = material(b, side) - base + offset
        if i + 1 < len(moves):
            quiet = not b.is_capture(moves[i + 1]) and not moves[i + 1].promotion
        else:
            quiet = _recapture(b, m.to_square) <= 0
        if quiet:
            settled.append(diff)
    return {"steps": steps, "net": settled[-1] if settled else 0, "side": side, "mate": b.is_checkmate()}


def line_motifs(line, side, within=6):
    """(step, motif) pairs for the moves `side` makes early in the line.

    Later tactics are only related to the first move when the line ends in mate."""
    steps = line["steps"] if line["mate"] else line["steps"][:within]
    return [(s, m) for s in steps if s["white"] == side for m in s["motifs"]]


def amount(n):
    n = abs(n)
    return {1: "a pawn", 2: "about two pawns' worth of material", 3: "a minor piece", 5: "a rook",
            9: "a queen"}.get(n, f"{n} points of material")
