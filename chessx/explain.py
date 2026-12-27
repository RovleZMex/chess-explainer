"""Turn engine searches and board facts into a labelled, worded explanation."""
import chess

from . import positional
from .classify import ERRORS, classify, move_accuracy, win_prob
from .tactics import (amount, at, captured_value, line_motifs, loose, material, see, side_name,
                      turned, value, walk)


def score_text(cp, mate):
    if mate is not None:
        return f"{'-' if mate < 0 else ''}M{abs(mate)}"
    return f"{cp / 100:+.1f}"


def white_score(line, turn):
    s = 1 if turn else -1
    return {"cp": None if line["cp"] is None else line["cp"] * s,
            "mate": None if line["mate"] is None else line["mate"] * s}


def terminal_line(board):
    """Pseudo search result for a finished game, or None."""
    if board.is_checkmate():
        return {"depth": 0, "multipv": 1, "cp": None, "mate": 0, "pv": []}
    if board.is_stalemate() or board.is_insufficient_material():
        return {"depth": 0, "multipv": 1, "cp": 0, "mate": None, "pv": []}
    return None


def null_board(board):
    """Same position with the other side to move, or None if passing is impossible."""
    if board.is_check() or board.is_game_over():
        return None
    b = turned(board, not board.turn)
    return b if b.is_valid() and any(b.legal_moves) else None


def find_threat(board, result, null_result):
    """What the side that just moved would do if the opponent passed."""
    nb = null_board(board)
    if nb is None or not null_result or not null_result["lines"]:
        return None
    line = null_result["lines"][0]
    side = nb.turn
    if result["lines"]:
        top = result["lines"][0]
        now = 1 - win_prob(top["cp"], top["mate"])
    else:
        now = .5
    mates = line["mate"] is not None and line["mate"] > 0
    already = result["lines"] and result["lines"][0]["mate"] is not None  # mate settles it either way
    w = walk(nb, line["pv"], side)
    if not w["steps"] or already or win_prob(line["cp"], line["mate"]) - now < .08:
        return None
    if not mates and w["net"] < 2:
        return None
    motif = next((m for s, m in line_motifs(w, side)[:2]), None)
    first = w["steps"][0]
    if mates:
        what = f"mate in {line['mate']}" if line["mate"] > 1 else "checkmate"
    else:
        what = f"winning {amount(w['net'])}"
    text = f"{first['san']}, {what}"
    if motif and not mates and motif in first["motifs"]:
        text = f"{first['san']}, which {motif['text']}"
    return {"uci": first["uci"], "san": first["san"], "text": text, "line": w, "white": side}


def sacrifice(board, move):
    """(square, net points) of a piece deliberately left to be taken, or None."""
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return None
    got = captured_value(board, move)
    best = None
    for m in after.generate_legal_captures():
        if value(after, m.to_square) < 3:
            continue
        net = see(after, m) - got
        moved = m.to_square == move.to_square
        if (net >= 2 or (net == 1 and got <= 1)) and (moved or loose(board, m.to_square) <= 0) and (not best or net > best[1]):
            best = (m.to_square, net)
    return best


def is_routine(board, move):
    if board.move_stack and board.is_capture(move) and board.peek().to_square == move.to_square:
        return True
    return board.is_capture(move) and see(board, move) >= 2


def recent_loss(board):
    """Material the side to move just had captured by the last move."""
    if not board.move_stack:
        return 0
    prev = board.copy(stack=1)
    m = prev.pop()
    return captured_value(prev, m)


def stable_depth(history, uci):
    """Depth from which the engine kept preferring `uci`."""
    found = None
    for depth, best in history:
        if best != uci:
            found = None
        elif found is None:
            found = depth
    return found


def difficulty(history, board, move):
    d = stable_depth(history, board.uci(move))
    if d is None:
        return None
    forcing = board.is_capture(move) or board.gives_check(move)
    level = 0 if d <= 5 else 1 if d <= 11 else 2
    if not forcing and d > 2:
        level = min(2, level + 1)
    kind = "a forcing move" if forcing else "a quiet move"
    return {"depth": d, "level": ["easy", "medium", "hard"][level],
            "text": f"{kind}; the engine settles on it from depth {d}"}


def _phase(board):
    pieces = positional.non_pawn(board)
    if pieces <= 26:
        return "endgame"
    return "opening" if board.fullmove_number <= 12 and pieces > 44 else "middlegame"


def _cap(s):
    return s[0].upper() + s[1:]


def _and(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _motif_sentences(line, side, limit=2):
    out, seen = [], set()
    for step, m in line_motifs(line, side):
        if m["type"] in seen:
            continue
        seen.add(m["type"])
        out.append(f"{step['san']} {m['text']}")
    return out[:limit]


def explain_move(board, move, before, after_res, null_before=None, null_after=None,
                 in_book=False, prev_loss=0.0):
    """Everything known about one move.

    board: position before the move, with its history. before/after_res are
    searches of the two positions; null_* the same with the turn passed."""
    me = board.turn
    who, foe = side_name(me), side_name(not me)
    after = board.copy()
    san, uci = board.san(move), board.uci(move)
    after.push(move)
    lines = before["lines"]
    end = terminal_line(after)
    reply = end or after_res["lines"][0]
    top = lines[0]
    if after.is_checkmate() and top["pv"][0] != uci:  # every checkmate is equally good
        top = {**top, "cp": None, "mate": 1, "pv": [uci]}
    is_best = top["pv"][0] == uci
    w_before = win_prob(top["cp"], top["mate"])
    w_after = 1.0 if after.is_checkmate() else 1 - win_prob(reply["cp"], reply["mate"])
    if is_best:  # judge the best move by one consistent number
        w_before = w_after
    loss = max(0.0, w_before - w_after)
    w_second = win_prob(lines[1]["cp"], lines[1]["mate"]) if len(lines) > 1 else None

    offset = -recent_loss(board)
    played = walk(board, [uci] + reply["pv"], me, offset, 12)
    best = played if is_best else walk(board, top["pv"], me, offset, 12)
    best_move = board.parse_uci(top["pv"][0])
    cost = best["net"] - played["net"]
    threat_in = find_threat(board, before, null_before)
    threat_out = None if end else find_threat(after, after_res, null_after)
    if threat_out and board.is_capture(move) and reply["pv"][0][2:4] == uci[2:4]:
        threat_out = None  # just the middle of an exchange
    sac = sacrifice(board, move)
    routine = is_routine(board, move) or after.is_checkmate()
    mate_against = reply["mate"] is not None and reply["mate"] > 0
    loses = played["net"] - offset < 0  # worse than before the move, not just failing to win back
    label = classify(loss=loss, is_best=is_best, legal_count=board.legal_moves.count(), in_book=in_book,
                     win_before=w_before, win_after=w_after, win_second=w_second,
                     sacrifice=bool(sac), routine=routine, prev_loss=prev_loss,
                     punished=mate_against or (loses and cost >= 1))

    mate_for = not is_best and top["mate"] is not None and top["mate"] > 0
    was_losing_mate = top["mate"] is not None and top["mate"] < 0
    sections, tags, cause = [], [], None
    bad = label in ERRORS

    def section(kind, title, text, line=None):
        sections.append({"kind": kind, "title": title, "text": text, "line": line})

    facts = positional.purposes(board, move)
    does = f"{san} {_and(facts)}." if facts else ""
    headline = ""

    if bad:
        first = played["steps"][1] if len(played["steps"]) > 1 else None
        wrong = None
        if mate_against and not was_losing_mate:
            cause = "Allowed mate"
            wrong = f"It allows mate in {reply['mate']}, starting with {first['san']}."
            headline = f"{san} walks into a forced mate."
        elif cost >= 1 and first and loses:
            hit = chess.parse_square(first["uci"][2:4])
            reply_move = after.parse_uci(first["uci"])
            mots = _motif_sentences(played, not me)
            takes = after.is_capture(reply_move) and value(after, hit) >= 3 and see(after, reply_move) >= 2
            if takes and hit == move.to_square:
                cause, headline = "Hung a piece", f"{san} puts the {at(after, hit)} where it can simply be taken."
            elif takes and loose(board, hit) > 0:
                cause, headline = "Hung a piece", f"{san} leaves the {at(after, hit)} hanging. It was already under attack."
            elif takes:
                cause, headline = "Hung a piece", f"{san} leaves the {at(after, hit)} without enough protection."
            elif mots:
                kind = next(m["type"] for _, m in line_motifs(played, not me))
                cause, headline = f"Allowed a tactic: {kind}", f"{san} runs into a tactic: {mots[0]}."
            else:
                cause, headline = "Lost material by force", f"{san} loses material by force."
            wrong = f"After {first['san']}, {who} ends up worse off by {amount(cost)} compared with the best line."
            if mots:
                wrong += " Along the way, " + "; ".join(mots) + "."
        elif mate_for:
            cause = "Missed mate"
            headline = f"{san} misses a forced mate in {top['mate']}."
        elif cost >= 1:
            kind = next((m["type"] for _, m in line_motifs(best, me)), None)
            cause = "Missed winning material" + (f": {kind}" if kind else "")
            if offset and best_move.to_square == board.peek().to_square:
                headline = f"{san} doesn't take back on {chess.square_name(best_move.to_square)}."
            else:
                headline = f"{san} misses a chance to win {amount(cost)}."
        elif first and any(m["type"] != "promotion" for m in first["motifs"]):
            motif = next(m for m in first["motifs"] if m["type"] != "promotion")
            cause = f"Allowed a tactic: {motif['type']}"
            headline = f"{san} runs into {first['san']}, which {motif['text']}."
            wrong = f"{who}'s winning chances drop from {w_before:.0%} to {w_after:.0%} once {foe} finds {first['san']}."
        else:
            cause = "Positional"
            headline = f"{san} makes the position worse: {who}'s winning chances drop from {w_before:.0%} to {w_after:.0%}."
        if wrong:
            section("bad", "What goes wrong", wrong, played)
        if threat_in and first and first["uci"] == threat_in["uci"]:
            cause = "Ignored a threat"
            section("threat", "The threat was already there",
                    f"Before this move {foe} was threatening {threat_in['text']}. {san} does nothing about it.",
                    threat_in["line"])
        if cause == "Positional":
            worse = positional.compare(_end(played, after), _end(best, board), me)
            text = "No clear tactic or extra material loss shows up in the engine's line, so this is about the quality of the position."
            if first:
                aims = positional.purposes(after, after.parse_uci(first["uci"]))
                if aims:
                    text = f"The strongest reply is {first['san']}, which {_and(aims)}."
            if worse:
                text += f" Comparing where the two lines end, {who} comes out with worse {_and(worse)}."
            section("bad", "What goes wrong", text, played)
        tags.append(cause)
    elif label == "forced":
        headline = f"{san} is the only legal move."
    elif label == "book":
        headline = f"{san} is a known opening move."
    elif label == "brilliant":
        piece = "exchange" if sac[1] == 2 and value(after, sac[0]) == 5 else at(after, sac[0])
        headline = f"{san} offers the {piece}, and the sacrifice works."
        tags.append("Sacrifice")
    elif label == "great":
        headline = f"{san} " + ("is clearly stronger than every alternative." if w_second >= .6 else
                               f"is the only move that keeps {'the balance' if w_before < .6 else 'the advantage'}.")
    elif label == "best":
        headline = f"{san} is the engine's first choice."
    elif label == "excellent":
        headline = f"{san} is practically as good as the best move."
    else:
        headline = f"{san} is fine, though there was something slightly better."

    if not bad:
        if does:
            section("good", "What it does", does)
        mots = [f"{s['san']} {m['text']}" for s, m in line_motifs(played, me)[:2]]
        if mots and ((played["net"] >= 1 and not mate_against) or played["mate"]):
            gain = "" if played["mate"] else f" The line nets {who} {amount(played['net'])}."
            section("good", "The tactic", "; ".join(mots) + "." + gain, played)
            tags += [m["type"] for _, m in line_motifs(played, me)[:2]]
        if threat_in and (not threat_out or threat_out["white"] == me):
            still = after_res and not end and reply["pv"] and reply["pv"][0] == threat_in["uci"]
            if not still:
                section("good", "It answers a threat", f"{foe} was threatening {threat_in['text']}.", threat_in["line"])
        if label == "great" or (is_best and w_second is not None and w_before - w_second >= .10):
            alt = board.san(board.parse_uci(lines[1]["pv"][0]))
            section("info", "Why nothing else works" if w_second < .6 else "How it compares",
                    f"The next best move, {alt}, drops {who}'s winning chances from {w_before:.0%} to {w_second:.0%}.",
                    walk(board, lines[1]["pv"], me, offset, 12))
    elif does and facts:
        section("info", "The idea behind it", does)

    if threat_out:
        section("good" if not bad else "info", "It creates a threat", f"The threat is {threat_out['text']}.", threat_out["line"])

    if not is_best and label not in ("book", "forced"):
        bsan = board.san(best_move)
        why = positional.purposes(board, best_move)
        text = f"{bsan} {_and(why)}." if why else f"{bsan} was the engine's choice."
        if mate_for:
            text = f"{bsan} forces mate in {top['mate']}." if top["mate"] > 1 else f"{bsan} is checkmate."
        else:
            mots = _motif_sentences(best, me)
            if mots and best["net"] >= 1:
                text += f" It wins {amount(best['net'])}: " + "; ".join(mots) + "."
            elif bad and cost < 1:
                better = positional.compare(_end(played, after), _end(best, board), me)
                if better:
                    text += f" It leads to better {_and(better)}."
            if bad and threat_in and len(best["steps"]) > 1 and best["steps"][1]["uci"] != threat_in["uci"]:
                text += f" It also deals with {foe}'s threat of {threat_in['san']}."
        section("best", f"Better was {bsan}" if bad else f"Slightly better: {bsan}", text, best)

    diff = difficulty(before["history"], board, best_move)
    if diff and (bad or label in ("great", "brilliant")):
        section("info", f"How hard was {board.san(best_move)} to find?", _cap(f"{diff['level']}: {diff['text']}."))

    ev = {"cp": None, "mate": 0, "winner": who} if after.is_checkmate() else white_score(reply, after.turn)
    alternatives = []
    for l in lines:
        s = white_score(l, me)
        alternatives.append({**s, "text": score_text(**s), "win": round(win_prob(l["cp"], l["mate"]), 4),
                             "depth": l["depth"], "line": walk(board, l["pv"], me, offset, 12)})
    return {
        "san": san, "uci": uci, "white": me, "no": board.fullmove_number,
        "fenBefore": board.fen(), "fen": after.fen(), "check": after.is_check(),
        "label": label, "headline": headline, "sections": sections, "tags": tags, "cause": cause,
        "eval": ev, "evalText": "#" if after.is_checkmate() else score_text(ev["cp"], ev["mate"]),
        "winWhite": round(w_after if me else 1 - w_after, 4), "loss": round(loss, 4),
        "accuracy": round(move_accuracy(loss), 1),
        "best": {"san": board.san(best_move), "uci": board.uci(best_move)},
        "alternatives": alternatives, "threat": threat_out and {"uci": threat_out["uci"]},
        "refutation": reply["pv"][0] if bad and reply["pv"] else None,
        "factors": positional.factors(after), "difficulty": diff, "phase": _phase(board),
    }


def _end(line, fallback):
    return chess.Board(line["steps"][-1]["fen"]) if line["steps"] else fallback
