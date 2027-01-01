// The trim screen: hear a song, set where it starts and ends, and cut out middle parts.
const BARS = 260;
const NUDGE = 0.2;       // seconds, for "a bit earlier" and "a bit later"
const NEW_CUT = 15;      // seconds, for a fresh middle cut
const MOST_CUTS = 4;
const exact = (s) => { const tenths = Math.round(s * 10); return Math.floor(tenths / 600) + ':' + String(Math.floor(tenths / 10) % 60).padStart(2, '0') + '.' + (tenths % 10); };

class Player {
  constructor() { this.ctx = new (window.AudioContext || window.webkitAudioContext)(); }
  async open(url) {
    const answer = await fetch(url);
    if (!answer.ok) throw new Error(url + ' ' + answer.status);
    const bytes = await answer.arrayBuffer();
    this.sound = await new Promise((yes, no) => this.ctx.decodeAudioData(bytes, yes, no));
  }
  // How loud each bar of the wave is, from 0 to 1
  wave() {
    const data = this.sound.getChannelData(0), size = data.length / BARS, bars = [];
    for (let i = 0; i < BARS; i++) {
      let top = 0;
      for (let k = Math.floor(i * size), end = Math.floor((i + 1) * size); k < end; k += 4) top = Math.max(top, Math.abs(data[k]));
      bars.push(top);
    }
    const loudest = Math.max(0.01, ...bars);
    return bars.map((x) => x / loudest);
  }
  // Play pieces of the song one after another, each [from, to] in seconds
  play(pieces, onMove, onEnd) {
    this.stop();
    if (this.ctx.state !== 'running') this.ctx.resume();
    const begin = this.ctx.currentTime + 0.05;
    let at = 0;
    this.playing = pieces.map(([from, to]) => {
      const source = this.ctx.createBufferSource(), loud = this.ctx.createGain(), start = begin + at, end = start + to - from;
      source.buffer = this.sound; source.connect(loud); loud.connect(this.ctx.destination);
      loud.gain.setValueAtTime(0, start); loud.gain.linearRampToValueAtTime(1, start + 0.01);
      loud.gain.setValueAtTime(1, Math.max(start + 0.01, end - 0.01)); loud.gain.linearRampToValueAtTime(0, end);
      source.start(start, from, to - from);
      at += to - from;
      return { source, from, start: at - (to - from), end: at };
    });
    this.timer = setInterval(() => {
      const now = Math.max(0, this.ctx.currentTime - begin), piece = this.playing.find((p) => now < p.end);
      if (piece) onMove(piece.from + now - piece.start); else { this.stop(); onEnd(); }
    }, 40);
  }
  stop() {
    clearInterval(this.timer);
    (this.playing || []).forEach((p) => { try { p.source.stop(); } catch (e) { /* it had already ended */ } p.source.disconnect(); });
    this.playing = null;
  }
  close() { this.stop(); this.ctx.close(); }
}

class Trim {
  constructor(song, words, onSave, onClose) {
    this.song = song; this.full = song.full; this.W = words; this.onSave = onSave; this.onClose = onClose;
    this.edges = song.pieces ? song.pieces.flat() : [0, song.full];  // start, both sides of each middle cut, end
    this.chosen = null;   // which middle cut is picked
    this.head = null;     // where the music is
    this.hers = false;    // she pressed play herself, so a new cut goes where she is listening
    this.playing = this.saving = false;
    this.player = new Player();
    this.build();
    this.player.open('/song/' + song.id).then(() => { this.bars = this.player.wave(); this.show(); }, (e) => { console.error(e); this.broken = true; this.show(); });
  }
  close() { this.player.close(); this.onClose(); }
  language(words) { this.W = words; this.show(); }

  // --- what is kept
  pieces() { const out = []; for (let i = 0; i < this.edges.length; i += 2) out.push([this.edges[i], this.edges[i + 1]]); return out; }
  cuts() { const out = []; for (let i = 1; i < this.edges.length - 1; i += 2) out.push([this.edges[i], this.edges[i + 1]]); return out; }
  length() { return this.pieces().reduce((sum, [a, b]) => sum + b - a, 0); }
  // Part of what is kept, counted in seconds of what is kept
  part(from, to) {
    let at = 0; const out = [];
    for (const [a, b] of this.pieces()) { const x = Math.max(a, a + from - at), y = Math.min(b, a + to - at); if (y - x > 0.05) out.push([x, y]); at += b - a; }
    return out;
  }
  from(second) { return this.pieces().filter(([, b]) => b > second + 0.05).map(([a, b]) => [Math.max(a, second), b]); }
  room() { return this.edges.length > 2 ? this.full * 0.05 : Math.min(5, this.full / 2); }  // the shortest piece she can leave
  moveEdge(i, second) {
    const e = this.edges, last = e.length - 1, low = i === 0 ? 0 : e[i - 1] + (i % 2 ? this.room() : 1), high = i === last ? this.full : e[i + 1] - (i % 2 ? 1 : this.room());
    // two edges that are already closer than the rule allows can move apart, never closer
    e[i] = Math.max(Math.min(low, e[i]), Math.min(Math.max(high, e[i]), Math.round(second * 10) / 10));
    this.chosen = i === 0 || i === last ? null : (i - 1) >> 1;
    this.quiet();
  }
  newCut() {
    const room = this.full * 0.05, wide = this.pieces().filter(([a, b]) => b - a > room * 2 + 2);
    if (!wide.length || this.edges.length / 2 > MOST_CUTS) return null;
    const here = this.hers && this.head !== null && wide.find(([a, b]) => this.head >= a && this.head <= b);
    const [a, b] = here || wide.reduce((x, y) => (y[1] - y[0] > x[1] - x[0] ? y : x)), long = Math.min(NEW_CUT, b - a - room * 2);
    const start = Math.max(a + room, Math.min(b - room - long, here ? this.head : (a + b - long) / 2));
    return [Math.round(start * 10) / 10, Math.round((start + long) * 10) / 10];
  }
  addCut() {
    const cut = this.newCut();
    if (!cut) return;
    this.edges = this.edges.concat(cut).sort((x, y) => x - y);
    this.chosen = (this.edges.indexOf(cut[0]) - 1) >> 1;
    this.hearEdge(this.edges.indexOf(cut[0]));
  }
  putBack() { this.edges.splice(this.chosen * 2 + 1, 2); this.chosen = null; this.quiet(); }
  wholeSong() { this.edges = [0, this.full]; this.chosen = null; this.quiet(); }

  // --- listening
  quiet() { this.player.stop(); this.playing = false; this.head = null; this.show(); }
  hear(pieces, hers) {
    if (!this.bars || !pieces.length) return;
    this.hers = !!hers; this.playing = true; this.head = pieces[0][0];
    this.player.play(pieces, (second) => { this.head = second; this.showHead(); }, () => { this.playing = false; this.head = null; this.show(); });
    this.show();
  }
  // After an edge moves she hears that spot: the first seconds, the last seconds, or the music jumping over a cut
  hearEdge(i) {
    const all = this.length(), last = this.edges.length - 1;
    if (i === 0) return this.hear(this.part(0, 5));
    if (i === last) return this.hear(this.part(Math.max(0, all - 4), all));
    let join = 0;
    for (let k = 0; k <= (i - 1) >> 1; k++) join += this.edges[k * 2 + 1] - this.edges[k * 2];
    return this.hear(this.part(Math.max(0, join - 3), join + 3));
  }
  playPause() {
    if (this.playing) { this.player.stop(); this.playing = false; this.show(); return; }
    const on = this.head !== null && this.pieces().some(([a, b]) => this.head >= a && this.head < b - 0.3);
    this.hear(on ? this.from(this.head) : this.pieces(), true);
  }
  // Clicking the wave plays from there. A gray part plays by itself, so she can check what is cut.
  playFrom(second) {
    const cuts = this.cuts(), n = cuts.findIndex(([a, b]) => second > a && second < b), start = this.edges[0], end = this.edges[this.edges.length - 1];
    this.chosen = n >= 0 ? n : null;
    this.hear(n >= 0 ? [[second, cuts[n][1]]] : second < start ? [[second, start]] : second >= end ? [[Math.min(second, this.full - 0.3), this.full]] : this.from(second), true);
  }
  async save() {
    this.player.stop(); this.playing = false; this.saving = true; this.show();
    const worked = await this.onSave(this.pieces());
    this.saving = false;
    if (worked) this.close(); else this.show();
  }

  // --- drawing. The pieces stay in place while she drags, only their positions change.
  build() {
    const p = this.parts = {}, make = (name, ...rest) => (p[name] = el(...rest));
    this.node = el('div', { class: 'page trim' },
      el('div', { class: 'say' }, make('how', 'h2'), make('hint', 'p', { class: 'soft' })),
      el('div', { class: 'wave-room' },
        make('labels', 'div', { class: 'labels' }),
        make('wave', 'div', { class: 'wave' },
          make('grounds', 'div'),
          el('svg', { viewBox: '0 0 1040 200', preserveAspectRatio: 'none', 'aria-hidden': 'true' }, make('gone', 'path', { fill: '#A9B8C4' }), make('kept', 'path', { fill: '#A81F68' })),
          make('listen', 'button', { class: 'listen', onclick: (e) => { const r = p.wave.getBoundingClientRect(); this.playFrom((e.clientX - r.left) / r.width * this.full); } }),
          make('handles', 'div'),
          make('head', 'div', { class: 'head', hidden: true }, el('span')))),
      el('div', { class: 'tools' },
        el('div', {}, make('leftWords', 'strong'), el('div', { class: 'row' }, make('leftEarlier', 'button', { class: 'plain', onclick: () => this.nudge(0, -NUDGE) }), make('leftLater', 'button', { class: 'plain', onclick: () => this.nudge(0, NUDGE) }))),
        el('div', {}, make('total', 'div', { class: 'total' }), el('div', { class: 'row' }, make('play', 'button', { class: 'play', onclick: () => this.playPause() }, el('svg', { width: 26, height: 28, viewBox: '0 0 26 28', 'aria-hidden': 'true' }, make('playIcon', 'path', { fill: '#fff' })), make('playWord', 'span')), make('cut', 'button', { class: 'play cut', onclick: () => this.addCut() }))),
        el('div', {}, make('rightWords', 'strong'), el('div', { class: 'row' }, make('rightEarlier', 'button', { class: 'plain', onclick: () => this.nudge(1, -NUDGE) }), make('rightLater', 'button', { class: 'plain', onclick: () => this.nudge(1, NUDGE) })))),
      el('div', { class: 'bar' }, make('safe', 'div', { class: 'words' }), el('div', { class: 'row' }, make('whole', 'button', { class: 'plain', onclick: () => this.wholeSong() }), make('cancel', 'button', { class: 'plain', onclick: () => this.close() }), make('save', 'button', { class: 'main', onclick: () => this.save() }))));
    this.show();
  }
  nudge(side, by) { const i = this.chosen === null ? side * (this.edges.length - 1) : this.chosen * 2 + 1 + side; this.moveEdge(i, this.edges[i] + by); this.hearEdge(i); }
  handle(i) {
    const last = i === this.edges.length - 1, outer = i === 0 || last, W = this.W, second = (e) => { const r = this.parts.wave.getBoundingClientRect(); return (e.clientX - r.left) / r.width * this.full; };
    const arrows = el('svg', { width: outer ? 26 : 20, height: outer ? 14 : 11, viewBox: '0 0 26 14', 'aria-hidden': 'true' }, el('path', { d: 'M7 1L1 7L7 13M19 1L25 7L19 13', stroke: '#fff', 'stroke-width': outer ? 2.5 : 3, fill: 'none', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));
    const release = () => { if (this.grab && this.grab.i === i) { this.grab = null; this.hearEdge(i); } };
    return el('button', {
      class: 'handle ' + (outer ? 'outer ' : 'inner ') + (i % 2 && !last || !i ? 'before' : 'after'),
      onpointerdown: (e) => { this.grab = { i, off: second(e) - this.edges[i] }; e.currentTarget.setPointerCapture(e.pointerId); this.moveEdge(i, this.edges[i]); },
      onpointermove: (e) => { if (this.grab && this.grab.i === i) this.moveEdge(i, second(e) - this.grab.off); },
      onpointerup: release, onpointercancel: release,
      onkeydown: (e) => { const by = { ArrowLeft: -NUDGE, ArrowRight: NUDGE }[e.key]; if (by) { e.preventDefault(); this.moveEdge(i, this.edges[i] + by); this.hearEdge(i); } }
    }, el('i'), outer ? el('span', {}, el('b', {}, i === 0 ? W.start : W.end), el('small'), arrows) : el('span', {}, arrows));
  }
  show() {
    const p = this.parts, W = this.W, e = this.edges, pct = (s) => (s / this.full * 100).toFixed(3) + '%', cuts = this.cuts(), ready = !!this.bars && !this.saving, all = Math.round(this.length());
    p.how.textContent = W.trimHow; p.hint.textContent = this.broken ? W.trimBroken : this.bars ? W.trimHint : W.trimOpening;
    if (p.handles.childElementCount !== e.length || this.shownIn !== W) { p.handles.replaceChildren(...e.map((_, i) => this.handle(i))); this.shownIn = W; }
    [...p.handles.children].forEach((h, i) => { h.style.left = pct(e[i]); h.setAttribute('aria-label', this.edgeWords(i)); const time = h.querySelector('small'); if (time) time.textContent = exact(e[i]); });
    const ground = (a, b, cls) => el('div', { class: 'ground ' + cls, style: `left:${pct(a)};width:${pct(b - a)}` });
    p.grounds.replaceChildren(ground(e[0], e[e.length - 1], 'in'), ...cuts.map(([a, b], n) => ground(a, b, n === this.chosen ? 'out picked' : 'out')));
    const pieces = this.pieces(), draw = (want) => (this.bars || []).map((h, i) => { const s = (i + 0.5) / BARS * this.full; if (pieces.some(([a, b]) => s >= a && s <= b) !== want) return ''; const y = Math.max(1.5, h * 94); return `M${(i * 4 + 0.7).toFixed(1)} ${(100 - y).toFixed(1)}h2.6v${(2 * y).toFixed(1)}h-2.6z`; }).join('');
    p.kept.setAttribute('d', draw(true)); p.gone.setAttribute('d', draw(false));
    const middle = this.chosen === null ? null : (cuts[this.chosen][0] + cuts[this.chosen][1]) / 2;
    const gray = [[0, e[0]], ...cuts.filter((_, n) => n !== this.chosen), [e[e.length - 1], this.full]].filter(([a, b]) => (b - a) / this.full > 0.04 && (middle === null || Math.abs((a + b) / 2 - middle) / this.full > 0.09));
    p.labels.replaceChildren(...gray.map(([a, b]) => el('div', { class: 'label', style: `left:${pct((a + b) / 2)}` }, W.cut)), ...(middle === null ? [] : [btn('pill label', W.putBack, () => this.putBack(), { style: `left:${pct(middle)}` })]));
    const left = this.chosen === null ? 0 : this.chosen * 2 + 1, right = this.chosen === null ? e.length - 1 : left + 1;
    p.leftWords.textContent = this.chosen === null ? W.moveStart : this.edgeWords(left); p.rightWords.textContent = this.chosen === null ? W.moveEnd : this.edgeWords(right);
    p.leftEarlier.textContent = p.rightEarlier.textContent = W.earlier; p.leftLater.textContent = p.rightLater.textContent = W.later;
    p.total.textContent = W.plays(clock(all)); p.playWord.textContent = this.playing ? W.pause : W.play; p.playIcon.setAttribute('d', this.playing ? 'M4 2h6v24h-6zM16 2h6v24h-6z' : 'M4 1L25 14L4 27z');
    p.cut.textContent = W.cutMiddle; p.cut.hidden = !this.newCut(); p.listen.setAttribute('aria-label', W.playHere);
    p.safe.textContent = this.saving ? W.trimSaving : W.trimSafe; p.whole.textContent = W.wholeSong; p.whole.hidden = e.length === 2 && e[0] === 0 && e[1] === this.full;
    p.cancel.textContent = W.cancel; p.save.textContent = W.save;
    [p.leftEarlier, p.leftLater, p.rightEarlier, p.rightLater, p.play, p.cut, p.whole, p.save].forEach((b) => { b.disabled = !ready; });
    p.cancel.disabled = this.saving; this.node.inert = this.saving;
    this.showHead();
  }
  edgeWords(i) { const W = this.W, words = i === 0 ? W.start : i === this.edges.length - 1 ? W.end : i % 2 ? W.cutStarts : W.cutEnds; return words + ' ' + exact(this.edges[i]); }
  showHead() { const h = this.parts.head; h.hidden = this.head === null; h.style.left = (this.head || 0) / this.full * 100 + '%'; }
}
