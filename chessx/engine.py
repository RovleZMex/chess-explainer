"""Minimal UCI client and a pool of single-threaded Stockfish processes.

Every search starts from a cleared hash and stops on a node count, so the same
game with the same preset always yields the same analysis.
"""
import os
import queue
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

ENGINE_PATH = Path(os.environ.get(
    "STOCKFISH_PATH", Path(__file__).resolve().parent.parent / "engine" / "stockfish.exe"))


class EngineError(RuntimeError):
    pass


class Engine:
    def __init__(self, path=ENGINE_PATH, hash_mb=64):
        if not Path(path).exists():
            raise EngineError(f"Stockfish not found at {path}. Run install_engine.py first.")
        self.p = subprocess.Popen(
            [str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._send("uci")
        self._until("uciok")
        self._send("setoption name Threads value 1")
        self._send(f"setoption name Hash value {hash_mb}")
        self._ready()

    def _send(self, cmd):
        try:
            self.p.stdin.write(cmd + "\n")
            self.p.stdin.flush()
        except OSError as e:
            raise EngineError("Stockfish stopped unexpectedly") from e

    def _until(self, prefix):
        out = []
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise EngineError("Stockfish stopped unexpectedly")
            line = line.strip()
            out.append(line)
            if line.startswith(prefix):
                return out

    def _ready(self):
        self._send("isready")
        return self._until("readyok")

    def search(self, root_fen, moves, nodes, multipv=1, chess960=False):
        """Return {"lines": [...best first...], "history": [(depth, best_uci)]}.

        Scores are from the point of view of the side to move."""
        self._send("ucinewgame")
        self._send(f"setoption name UCI_Chess960 value {str(chess960).lower()}")
        self._send(f"setoption name MultiPV value {multipv}")
        self._ready()
        tail = " moves " + " ".join(moves) if moves else ""
        self._send(f"position fen {root_fen}{tail}")
        self._send(f"go nodes {nodes}")
        slots, history = {}, {}
        for line in self._until("bestmove"):
            info = parse_info(line)
            if info:
                slots[info["multipv"]] = info
                if info["multipv"] == 1:
                    history[info["depth"]] = info["pv"][0]
        lines, seen = [], set()
        for k in sorted(slots):  # an interrupted iteration can repeat a move
            if slots[k]["pv"][0] not in seen:
                seen.add(slots[k]["pv"][0])
                lines.append(slots[k])
        return {"lines": lines, "history": sorted(history.items())}

    def static_eval(self, fen):
        """Static network evaluation in pawns for White, or None when in check."""
        self._send(f"position fen {fen}")
        self._send("eval")
        for line in self._ready():
            m = re.match(r"Final evaluation\s+([+-]?\d+\.\d+)", line)
            if m:
                return float(m.group(1))
        return None

    def close(self):
        self.p.kill()


def parse_info(line):
    t = line.split()
    if not t or t[0] != "info" or "pv" not in t or "score" not in t:
        return None
    if "upperbound" in t or "lowerbound" in t:
        return None
    s = t.index("score")
    kind, value = t[s + 1], int(t[s + 2])
    return {
        "depth": int(t[t.index("depth") + 1]),
        "multipv": int(t[t.index("multipv") + 1]) if "multipv" in t else 1,
        "cp": value if kind == "cp" else None,
        "mate": value if kind == "mate" else None,
        "pv": t[t.index("pv") + 1:],
    }


class Pool:
    def __init__(self, size=None):
        self.size = size or max(1, min(8, (os.cpu_count() or 2) // 2))
        self.free = queue.Queue()
        for _ in range(self.size):
            self.free.put(None)  # engines start on first use
        self.executor = ThreadPoolExecutor(self.size)

    @contextmanager
    def engine(self):
        eng = self.free.get()
        try:
            eng = eng or Engine()
            yield eng
        except BaseException:
            if eng:
                eng.close()  # never reuse a process in an unknown state
            eng = None
            raise
        finally:
            self.free.put(eng)

    def search(self, *a, **k):
        with self.engine() as e:
            return e.search(*a, **k)

    def submit_search(self, *a, **k):
        return self.executor.submit(self.search, *a, **k)

    def close(self):
        self.executor.shutdown(wait=False, cancel_futures=True)
        while not self.free.empty():
            e = self.free.get()
            if e:
                e.close()
