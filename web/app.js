import { Chessground } from './vendor/chessground.min.js';

const $ = id => document.getElementById(id);
const LABELS = {
  brilliant: ['Brilliant', '!!'], great: ['Great', '!'], best: ['Best', '★'], excellent: ['Excellent', '✓'],
  good: ['Good', '✓'], book: ['Book', '≡'], forced: ['Forced', '□'], inaccuracy: ['Inaccuracy', '?!'],
  miss: ['Miss', '×'], mistake: ['Mistake', '?'], blunder: ['Blunder', '??'],
};
const KEY = ['brilliant', 'great', 'miss', 'mistake', 'blunder'];
const color = l => getComputedStyle(document.documentElement).getPropertyValue('--' + l).trim();
const pct = w => Math.round(w * 100) + '%';

/** Element builder. Strings become text nodes, so PGN content is never parsed as HTML. */
function h(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'class') e.className = v;
    else if (k === 'style') e.style.cssText = v;
    else if (k in e) e[k] = v;
    else e.setAttribute(k, v);
  }
  e.append(...kids.flat().filter(x => x != null && x !== false));
  return e;
}
const badge = l => h('span', { class: 'badge', style: `--c:var(--${l})`, title: LABELS[l][0] }, LABELS[l][1]);

let pgn = '', game = null, ply = 0, flipped = false, abort = null, ground = null;
let variation = [];   // what-if moves played on the board, on top of `ply`
let preview = null;   // {line, index}: a step of an engine line shown on the board
let showValues = false, request = 0;
const legalCache = new Map(), valueCache = new Map();

async function api(path, body, signal) {
  let r;
  try {
    r = await fetch('/api/' + path, { method: 'POST', body: JSON.stringify(body), signal });
  } catch (e) {
    if (e.name === 'AbortError') throw e;
    throw new Error('Chess Explainer is not running any more. Start it again and retry.');
  }
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || 'Request failed');
  return r;
}

function fail(e) {
  if (e.name === 'AbortError') return;
  $('error').textContent = e.message;
  $('error').hidden = false;
}
function screen(id) {
  for (const s of ['start', 'picker', 'progress', 'app']) $(s).hidden = s !== id;
  $('openBtn').hidden = id === 'start';
}

// ---------- loading a game ----------
async function open(text) {
  $('error').hidden = true;
  abort?.abort();
  try {
    const games = await (await api('games', { pgn: text })).json();
    pgn = text;
    if (games.length === 1) return analyze(0, games[0]);
    $('gameList').replaceChildren(...games.map((g, i) => h('button', { onclick: () => analyze(i, g) },
      `${g.White} vs ${g.Black}`, h('small', {}, [g.Result, g.Date, g.TimeControl, `${Math.ceil(g.plies / 2)} moves`].filter(Boolean).join(' · ')))));
    screen('picker');
  } catch (e) { fail(e); }
}

async function analyze(index, info) {
  abort?.abort();
  const mine = abort = new AbortController();
  $('error').hidden = true;
  $('progressTitle').textContent = `Analyzing ${info.White} vs ${info.Black}`;
  $('bar').value = 0; $('progressText').textContent = 'Starting the engines';
  screen('progress');
  try {
    const r = await api('analyze', { pgn, index, preset: $('preset').value }, mine.signal);
    const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
    let buf = '', result = null;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += value;
      const rows = buf.split('\n');
      buf = rows.pop();
      for (const row of rows) {
        const ev = JSON.parse(row);
        if (ev.type === 'progress') {
          $('bar').value = ev.done / ev.total;
          $('progressText').textContent = `${ev.done} of ${ev.total} searches done`;
        } else if (ev.type === 'error') throw new Error(ev.error);
        else result = ev;
      }
    }
    if (!result) throw new Error('The analysis stopped before it finished.');
    show(result);
  } catch (e) {
    if (mine !== abort) return;
    screen(game ? 'app' : 'start');
    fail(e);
  }
}

function show(result) {
  game = result; ply = 0; variation = []; preview = null;
  const H = game.headers, me = localStorage.getItem('me');
  flipped = !!me && H.Black.toLowerCase() === me && H.White.toLowerCase() !== me;
  $('gameInfo').textContent = [`${H.White} vs ${H.Black}`, H.Result, game.opening, H.Termination].filter(Boolean).join(' · ');
  screen('app');
  if (!ground) {
    ground = Chessground($('board'), {
      animation: { duration: matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 180 },
      movable: { free: false, showDests: true, events: { after: whatIf } }, premovable: { enabled: false },
      drawable: { enabled: true },
    });
    new ResizeObserver(() => requestAnimationFrame(() => { if ($('board').clientWidth) ground.redrawAll(); })).observe($('board'));
  }
  renderMoves(); renderReport(); tab('Report'); render();
  if (game.warnings.length) fail(new Error('Part of this PGN could not be read: ' + game.warnings[0]));
}

// ---------- current view ----------
const current = () => variation.at(-1) || game.moves[ply - 1] || null;
function view() {
  if (preview) {
    const s = preview.line.steps[preview.index];
    return { fen: s.fen, last: s.uci };
  }
  const m = current();
  return m ? { fen: m.fen, last: m.uci } : { fen: game.startFen, last: null };
}
const squares = u => [u.slice(0, 2), u.slice(2, 4)];

function go(n) {
  variation = []; preview = null;
  ply = Math.max(0, Math.min(game.moves.length, n));
  render();
}
function step(d) {
  if (preview) {
    preview.index = Math.max(0, Math.min(preview.line.steps.length - 1, preview.index + d));
    return render();
  }
  if (variation.length) {
    if (d < 0) { variation.pop(); render(); }
    return;
  }
  go(ply + d);
}

function render() {
  request++;
  const v = view(), m = preview ? null : current(), turn = v.fen.split(' ')[1] === 'w' ? 'white' : 'black';
  ground.set({
    fen: v.fen, orientation: flipped ? 'black' : 'white', turnColor: turn,
    lastMove: v.last ? squares(v.last) : undefined, check: false,
    movable: { color: turn, dests: new Map() },
  });
  if (m?.check || (preview && /[+#]$/.test(preview.line.steps[preview.index].san))) ground.set({ check: turn });
  drawShapes(m);
  loadLegal(v.fen);
  if (showValues) loadValues(v.fen);

  const shown = current(), win = shown ? shown.winWhite : game.startWin;
  $('evalFill').style.height = win * 100 + '%';
  $('evalBar').classList.toggle('flip', flipped);
  const t = $('evalText'), whiteAhead = win >= .5;
  t.textContent = shown ? shown.evalText.replace(/^[+-](?=\d)/, '') : '';
  t.className = (whiteAhead === flipped ? 'high ' : '') + (whiteAhead ? '' : 'light');
  $('evalBar').title = `White's winning chances: ${pct(win)}`;

  $('lineBar').hidden = !preview && !variation.length;
  $('lineText').textContent = preview ? `Engine line, move ${preview.index + 1} of ${preview.line.steps.length}`
    : `Your idea: ${variation.map(x => x.san).join(' ')}`;
  renderPlayers(); renderGraph(); renderExplain(shown);
  for (const b of $('moves').querySelectorAll('button')) {
    const on = +b.dataset.ply === ply;
    b.classList.toggle('on', on);
    if (on && !$('moves').hidden) b.scrollIntoView({ block: 'nearest' });
  }
}

function drawShapes(m) {
  const shapes = [], legend = [];
  if (m && !showValues) {
    const sq = m.uci.slice(2, 4);
    shapes.push({ orig: sq, label: { text: LABELS[m.label][1], fill: color(m.label) } });
    const arrow = (uci, brush, css, text) => {
      const [orig, dest] = squares(uci);
      shapes.push({ orig, dest, brush });
      legend.push(h('span', {}, h('i', { style: `background:${css}` }), text));
    };
    if (m.best.uci !== m.uci && !['book', 'forced'].includes(m.label)) arrow(m.best.uci, 'green', '#15781b', `Better: ${m.best.san}`);
    if (m.refutation) arrow(m.refutation, 'red', '#882020', 'Strongest reply');
    else if (m.threat) arrow(m.threat.uci, 'yellow', '#e68f00', 'Threat');
  }
  ground.setAutoShapes(shapes);
  $('legend').replaceChildren(...legend);
}

async function loadLegal(fen) {
  const id = request;
  try {
    if (!legalCache.has(fen)) legalCache.set(fen, await (await api('legal', { fen })).json());
    if (id === request) ground.set({ movable: { dests: new Map(Object.entries(legalCache.get(fen))) } });
  } catch { /* moves by hand stay disabled; the analysis is still usable */ }
}

async function loadValues(fen) {
  const id = request, note = t => $('legend').replaceChildren(h('span', {}, t));
  try {
    if (!valueCache.has(fen)) valueCache.set(fen, await (await api('pieces', { fen })).json());
    if (id !== request) return;
    ground.setAutoShapes(Object.entries(valueCache.get(fen).values).map(([orig, v]) => ({
      orig, label: { text: v.toFixed(1), fill: v < 0 ? '#c0483f' : '#2f4b50' } })));
    note('How much the evaluation changes, in pawns, if that piece disappears. Red pieces hurt their own side.');
  } catch (e) { if (id === request) note(e.message); }
}

/** The user moved a piece: explain that move. */
async function whatIf(from, to) {
  const { fen } = view(), piece = ground.state.pieces.get(to);
  const uci = from + to + (piece?.role === 'pawn' && /[18]$/.test(to) ? 'q' : '');
  const following = !preview && !variation.length && game.moves[ply];
  if (following && following.uci === uci) return go(ply + 1);
  const id = ++request;
  ground.set({ movable: { dests: new Map() } });
  ground.setAutoShapes([]);
  $('explain').replaceChildren(h('p', { class: 'sub' }, 'Analyzing your move'));
  try {
    const m = await (await api('whatif', { fen, uci, preset: $('preset').value })).json();
    if (id !== request) return;
    variation = preview ? [m] : [...variation, m];
    preview = null;
  } catch (e) { if (id !== request) return; fail(e); }
  render();
}

// ---------- panels ----------
function renderPlayers() {
  const clock = s => s == null ? '' : `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
  for (const [el, white] of [['topPlayer', flipped], ['bottomPlayer', !flipped]]) {
    const side = white ? 'White' : 'Black', H = game.headers;
    const last = game.moves.slice(0, ply).filter(m => m.white === white).at(-1);
    const acc = game.summary[white ? 'white' : 'black'].accuracy;
    $(el).replaceChildren(h('b', {}, H[side] || side), h('small', {}, H[side + 'Elo']),
      acc != null ? h('small', {}, `${acc}% accuracy`) : '', h('span', { class: 'clock' }, clock(last?.clock)));
  }
}

function lineView(line) {
  if (!line?.steps.length) return null;
  const el = h('div', { class: 'line' });
  line.steps.forEach((s, i) => {
    if (s.white || i === 0) el.append(h('span', { class: 'no' }, s.no + (s.white ? '.' : '...')));
    el.append(h('button', {
      class: (preview?.line === line && preview.index === i ? 'on ' : '') + (s.motifs.length ? 'tactic' : ''),
      title: s.motifs.map(x => `${s.san} ${x.text}`).join('\n'),
      onclick: () => { preview = { line, index: i }; render(); },
    }, s.san));
  });
  return el;
}

function renderExplain(m) {
  const box = $('explain'), top = box.scrollTop, same = box.dataset.for === (m ? m.fen + m.uci : '');
  box.dataset.for = m ? m.fen + m.uci : '';
  if (!m) {
    box.replaceChildren(h('h2', {}, 'Starting position'),
      h('p', { class: 'sub', style: 'margin-top:6px' }, 'Use the arrow keys or click a move. Drag any piece to ask what would happen.'));
    return;
  }
  const mover = m.white ? 'White' : 'Black', win = m.white ? m.winWhite : 1 - m.winWhite;
  const meta = [`${mover}'s winning chances: ${m.loss >= .01 ? pct(win + m.loss) + ' → ' : ''}${pct(win)}`, `evaluation ${m.evalText}`];
  if (m.spent != null) meta.push(`${m.spent}s spent`);
  if (m.opening && m.label === 'book') meta.unshift(m.opening);
  const tryFrom = !variation.length && m.sections.some(s => s.kind === 'best');
  box.replaceChildren(
    h('div', { class: 'head', style: `--c:var(--${m.label})` }, badge(m.label), h('div', {},
      h('span', { class: 'kind' }, `${m.no}${m.white ? '.' : '...'} ${m.san} · ${LABELS[m.label][0]}`),
      h('h2', {}, m.headline), h('p', { class: 'sub' }, meta.join(' · ')))),
    h('div', { class: 'sections' }, m.sections.map(s => h('div', { class: s.kind }, h('h3', {}, s.title), h('p', {}, s.text), lineView(s.line)))),
    tryFrom ? h('div', { class: 'actions' }, h('button', { onclick: () => go(ply - 1) }, 'Try your own move here')) : '',
    h('div', { class: 'panel' }, h('h3', {}, 'Engine\'s top moves'),
      h('p', { class: 'note' }, 'Evaluations are from White\'s side. Click a move to see it on the board; dotted moves contain a tactic.'),
      m.alternatives.map(a => h('div', { class: 'alt' }, h('b', { title: `Depth ${a.depth}` }, a.text), lineView(a.line)))),
    h('div', { class: 'panel' }, h('h3', {}, 'What each side has'),
      h('p', { class: 'note' }, 'A rule-of-thumb breakdown after this move, in pawns. Right favours White, left favours Black. The engine does not use these numbers.'),
      m.factors.map(f => h('div', { class: 'factor', title: `White ${f.white}, Black ${f.black}` }, h('span', {}, f.name),
        h('div', { class: 'track' }, h('div', { class: 'fill ' + (f.diff >= 0 ? 'w' : 'b'), style: `width:${Math.min(50, Math.abs(f.diff) * 16)}%` })),
        h('span', {}, (f.diff > 0 ? '+' : '') + f.diff.toFixed(1))))),
  );
  box.scrollTop = same ? top : 0;
}

function renderMoves() {
  const out = [];
  game.moves.forEach((m, i) => {
    if (m.white || i === 0) out.push(h('span', { class: 'no' }, m.no + '.'));
    if (i === 0 && !m.white) out.push(h('span', {}));
    const b = h('button', { onclick: () => go(i + 1) }, m.san, badge(m.label));
    b.dataset.ply = i + 1;
    out.push(b);
  });
  $('moves').replaceChildren(...out);
}

function plyLinks(plies) {
  return plies.map(p => {
    const m = game.moves[p - 1];
    return h('button', { class: 'link', style: `color:var(--${m.label})`, onclick: () => go(p) }, `${m.no}${m.white ? '.' : '...'}${m.san}`);
  });
}

function renderReport() {
  const { white: w, black: b, turning } = game.summary, H = game.headers;
  const val = x => x == null ? '–' : x;
  const count = (l, white) => {
    const plies = game.moves.filter(m => m.label === l && m.white === white).map(m => m.ply);
    return h('td', {}, plies.length ? h('button', { class: 'link', title: 'Jump to the next one',
      onclick: () => go(plies.find(p => p > ply) || plies[0]) }, String(plies.length)) : '0');
  };
  $('report').replaceChildren(
    h('table', {}, h('tr', {}, h('th', {}), h('th', {}, H.White || 'White'), h('th', {}, H.Black || 'Black')),
      h('tr', { class: 'big' }, h('td', {}, 'Accuracy'), h('td', {}, val(w.accuracy)), h('td', {}, val(b.accuracy))),
      Object.keys(w.phases).map(p => h('tr', {}, h('td', {}, p[0].toUpperCase() + p.slice(1)), h('td', {}, val(w.phases[p])), h('td', {}, val(b.phases[p]))))),
    h('table', {}, Object.keys(LABELS).map(l => h('tr', {}, h('td', {}, badge(l), LABELS[l][0]), count(l, true), count(l, false)))),
    turning.length ? h('div', {}, h('h3', {}, 'Turning points'), plyLinks(turning)) : '',
    ...[[H.White || 'White', w], [H.Black || 'Black', b]].filter(([, s]) => s.lessons.length).map(([n, s]) =>
      h('div', {}, h('h3', { style: 'margin-bottom:8px' }, `What ${n} can work on`), s.lessons.map(x =>
        h('div', { class: 'lesson' }, h('b', {}, x.title), h('p', { class: 'sub' }, x.text), plyLinks(x.plies))))));
}

function renderGraph() {
  const n = game.moves.length, W = 600, H = 84, wins = [game.startWin, ...game.moves.map(m => m.winWhite)];
  const x = i => i / n * W, y = v => H - v * H;
  const pts = wins.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const dots = game.moves.filter(m => KEY.includes(m.label)).map(m =>
    `<ellipse cx="${x(m.ply)}" cy="${Math.max(5, Math.min(H - 5, y(m.winWhite)))}" rx="4" ry="4" fill="${color(m.label)}" stroke="#1c2023"/>`).join('');
  $('graph').innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="White's winning chances over the game">
    <polygon points="0,${H} ${pts} ${W},${H}" fill="#dfe3e0"/><line x1="0" x2="${W}" y1="${H / 2}" y2="${H / 2}" stroke="#808b8f" stroke-dasharray="4"/>
    <line x1="${x(ply)}" x2="${x(ply)}" y1="0" y2="${H}" stroke="#6fb3a8" stroke-width="3"/>${dots}</svg>`;
  $('graph').firstChild.onclick = e => {
    const r = e.currentTarget.getBoundingClientRect();
    go(Math.round((e.clientX - r.left) / r.width * n));
  };
}

function tab(name) {
  for (const t of ['Moves', 'Report']) {
    $('tab' + t).setAttribute('aria-selected', t === name);
    $(t.toLowerCase()).hidden = t !== name;
  }
}

// ---------- controls ----------
function flip() {
  flipped = !flipped;
  const me = game.headers[flipped ? 'Black' : 'White'];  // remember whose side you sit on
  if (me) localStorage.setItem('me', me.toLowerCase());
  render();
}
const nextKey = () => {
  const m = game.moves.find(m => m.ply > ply && KEY.includes(m.label));
  if (m) go(m.ply);
};
$('first').onclick = () => go(0);
$('prev').onclick = () => step(-1);
$('next').onclick = () => step(1);
$('last').onclick = () => go(game.moves.length);
$('nextErr').onclick = nextKey;
$('flip').onclick = flip;
$('backBtn').onclick = () => { if (preview) preview = null; else variation = []; render(); };
$('values').onclick = () => { showValues = !showValues; $('values').setAttribute('aria-pressed', showValues); render(); };
$('tabMoves').onclick = () => { tab('Moves'); render(); };
$('tabReport').onclick = () => tab('Report');
$('openBtn').onclick = () => { abort?.abort(); $('error').hidden = true; screen('start'); };
$('cancel').onclick = () => { abort?.abort(); screen(game ? 'app' : 'start'); };
$('browse').onclick = () => $('file').click();
$('file').onchange = async e => { const f = e.target.files[0]; e.target.value = ''; if (f) open(await f.text()); };
$('pasteBtn').onclick = () => open($('paste').value);

addEventListener('keydown', e => {
  if ($('app').hidden || e.ctrlKey || e.metaKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
  const act = { ArrowLeft: () => step(-1), ArrowRight: () => step(1), Home: () => go(0), End: () => go(game.moves.length),
    ArrowDown: nextKey, f: flip, Escape: () => { preview = null; variation = []; render(); } }[e.key];
  if (act) { e.preventDefault(); act(); }
});

let depth = 0;
const isDrop = e => [...e.dataTransfer?.types || []].some(t => t === 'Files' || t === 'text/plain');
addEventListener('dragenter', e => { if (isDrop(e)) { e.preventDefault(); depth++; $('overlay').hidden = false; } });
addEventListener('dragleave', () => { if (--depth <= 0) { depth = 0; $('overlay').hidden = true; } });
addEventListener('dragover', e => { if (isDrop(e)) e.preventDefault(); });
addEventListener('drop', async e => {
  if (!isDrop(e)) return;
  e.preventDefault(); depth = 0; $('overlay').hidden = true;
  const f = e.dataTransfer.files[0];
  open(f ? await f.text() : e.dataTransfer.getData('text/plain'));
});
