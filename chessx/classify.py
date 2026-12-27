"""Win probability, accuracy and move labels."""
import math
import statistics

LABELS = ["brilliant", "great", "best", "excellent", "good", "book", "forced",
          "inaccuracy", "miss", "mistake", "blunder"]
ERRORS = ("inaccuracy", "miss", "mistake", "blunder")


def win_prob(cp, mate):
    """Expected score 0..1 for the side the score belongs to (Lichess formula)."""
    if mate is not None:
        return 1.0 if mate > 0 else 0.0
    cp = max(-1000, min(1000, cp))
    return 1 / (1 + math.exp(-0.00368208 * cp))


def move_accuracy(loss):
    return max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * loss * 100) - 3.1669))


def game_accuracy(wins, losses_by_ply, white):
    """Lichess-style accuracy: volatility-weighted mean averaged with harmonic mean.

    wins: White win probability before each ply plus the final one."""
    n = len(losses_by_ply)
    size = max(2, min(8, n // 10))
    acc, weights = [], []
    for i in range(n):
        if (i % 2 == 0) != white:
            continue
        lo = max(0, min(i + 1 - size // 2, len(wins) - size))
        window = [w * 100 for w in wins[lo:lo + size]]
        weights.append(max(.5, min(12, statistics.pstdev(window))))
        acc.append(move_accuracy(losses_by_ply[i]))
    if not acc:
        return None
    weighted = sum(a * w for a, w in zip(acc, weights)) / sum(weights)
    harmonic = len(acc) / sum(1 / max(a, 1) for a in acc)
    return round((weighted + harmonic) / 2, 1)


def classify(*, loss, is_best, legal_count, in_book, win_before, win_after, win_second,
             sacrifice, routine, prev_loss, punished=False):
    """Label a move. Probabilities are from the mover's point of view.

    win_second: win probability of the second-best move, None when unknown.
    routine: a recapture, plainly winning capture or checkmate, never "great".
    prev_loss: what the opponent's previous move gave away.
    punished: the move itself loses material or allows mate, so it is not just a miss."""
    if legal_count == 1:
        return "forced"
    if in_book and loss < .10:
        return "book"
    if sacrifice and loss <= .02 and win_after >= .5 and (win_second is None or win_second < .93):
        return "brilliant"
    if is_best:
        drop = win_before - win_second if win_second is not None else 0
        if drop >= .10 and (win_second < .7 or drop >= .2) and win_before >= .4 and not routine:
            return "great"
        return "best"
    if loss <= .02:
        return "excellent"
    if loss <= .05:
        return "good"
    if loss <= .10:
        return "inaccuracy"
    if not punished and prev_loss >= .10 and win_after >= win_before - prev_loss - .05:
        return "miss"
    return "mistake" if loss <= .20 else "blunder"
