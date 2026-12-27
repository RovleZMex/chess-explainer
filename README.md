# Chess Explainer

Drop a chess.com game on the page and see why each move was good or bad. It runs entirely on this computer.

## Use

Double-click `Chess Explainer.bat`. Your browser opens at http://127.0.0.1:8420. Drop a `.pgn` file anywhere on the page. Close the console window to stop.

| Action | How |
| --- | --- |
| Step through the game | Left and right arrows, or click a move or the graph |
| Jump to the next key moment | Down arrow |
| Play through an engine line | Click any move in the line |
| Ask "what about this move?" | Drag a piece on the board |
| Go back to the game | Esc |
| See what each piece is worth | Piece values |

Depth sets how many positions Stockfish searches per move: Quick 150k, Standard 600k, Deep 2.5M.

## Use it from your phone (Tailscale)

Run this once on the computer:

    tailscale serve --bg 8420

Start Chess Explainer. The console window shows the `https://...ts.net` address to open on the phone. The computer must be on, with Chess Explainer running. Only devices in your tailnet can reach it. To stop sharing: `tailscale serve --https=443 off`.

## How explanations are made

1. Stockfish 19 finds the three best moves in every position. The loss in winning chances decides the label.
2. A second search lets a side "pass", which reveals threats.
3. Rule-based detectors find tactics (forks, pins, skewers and so on) and material changes in the engine's lines.
4. Templates turn those facts into text. No language model is involved.

Labels (loss in winning chances): Excellent up to 2%, Good 5%, Inaccuracy 10%, Mistake 20%, Blunder above that.
The labels and accuracy approximate chess.com's, whose exact formulas are not public, so they will not always match.

The "What each side has" panel and positional comparisons are human rules of thumb, not the engine's reasoning.

## Development

    .venv\Scripts\python -m pip install pytest
    .venv\Scripts\python -m pytest

`PORT`, `NO_BROWSER` and `STOCKFISH_PATH` environment variables are supported.

## Credits

[Stockfish](https://stockfishchess.org), [python-chess](https://github.com/niklasf/python-chess) and [chessground](https://github.com/lichess-org/chessground) are GPL-3.0. Opening names come from [lichess-org/chess-openings](https://github.com/lichess-org/chess-openings) (CC0).
