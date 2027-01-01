// The screens. The rules and the files live in Python, this only shows them.
let S = null;                       // what Python last told us
let drives = [];
// sel is what she clicked: {drive, ids}. No drive means the list of all songs, no ids means the drive's name.
const V = { tab: 'music', sel: null, did: null, list: null, fold: 0, mode: '', hold: null, scope: 'one', day: null, drive: null, loaded: null, fresh: [], note: '', trim: null };
const api = () => window.pywebview.api;
const $ = (id) => document.getElementById(id);

// Make an element. Text always goes in as text, so a song name can never act as code.
function el(tag, props = {}, ...kids) {
  const node = document.createElementNS(tag === 'svg' || tag === 'g' || tag === 'path' || tag === 'circle' ? 'http://www.w3.org/2000/svg' : 'http://www.w3.org/1999/xhtml', tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith('on')) node.addEventListener(key.slice(2), value); else node.setAttribute(key, value === true ? '' : value);
  }
  node.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
  return node;
}
const btn = (cls, text, onclick, more = {}) => el('button', { class: cls, onclick, ...more }, text);
const clock = (s) => Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
const song = (id) => S.songs.find((s) => s.id === id);
const seconds = (ids) => ids.reduce((sum, id) => sum + song(id).seconds, 0);
const minutes = (ids) => Math.round(seconds(ids) / 60);
const weekly = () => S.songs.filter((s) => s.kind < 3);
const list = (id) => S.lists.find((d) => d.id === id);
const loading = () => S.job && S.job.kind === 'load';

function take(state) {
  S = state;
  const W = WORDS[S.language];
  if (V.hold && !(S.week[V.hold.at] || []).includes(V.hold.id)) V.hold = null;
  if (V.sel) {
    const { drive, ids } = V.sel, left = ids.filter((id) => song(id) && (!drive || (list(drive) && list(drive).songs.includes(id))));
    if ((drive && !list(drive)) || (ids.length && !left.length)) V.sel = null; else V.sel.ids = left;
  }
  if (V.list && !list(V.list)) V.list = null;
  if (V.day === null || V.day >= S.days.length) V.day = Math.max(0, S.days.findIndex((d) => d >= S.today));
  if (S.report) {
    const r = S.report;
    if (r.kind === 'add') {
      V.fresh = r.added.length ? r.added : V.fresh;
      const lines = [r.added.length && W.added(r.added.length, S.planned), r.again.length && W.twice(r.again.length), r.failed.length && W.failed(r.failed.slice(0, 5).join(', ') + (r.failed.length > 5 ? '…' : ''))].filter(Boolean);
      V.note = lines.length ? lines.join('\n') : W.nothing;
    } else if (r.problem) { V.note = r.song ? W.problem[r.problem](r.song) : W.problem[r.problem]; V.loaded = null; } else V.loaded = { one: r.one, list: r.list, ejected: r.ejected };
    S.report = null;
    api().seen();
  }
  draw();
}
const ask = (name, ...args) => api()[name](...args).then(take);
const change = (name, ...args) => { V.loaded = null; return ask(name, ...args); };
const go = (tab) => { V.tab = tab; V.hold = V.sel = V.list = null; V.mode = V.note = ''; V.did = null; if (tab === 'usb') findDrives(); draw(); };
const watching = () => V.tab === 'usb' || (V.tab === 'lists' && V.list);  // the screens that show which drive is plugged in

function draw() {
  if (dropZone.what) { dropZone.wait = true; return; }  // a song she is dragging must stay on the screen
  const W = WORDS[S.language], keep = {};
  document.documentElement.lang = S.language;
  $('language').textContent = W.other;
  $('language').onclick = () => ask('set_language', S.language === 'en' ? 'zh' : 'en');
  $('language').disabled = !!loading() || !!(V.trim && V.trim.saving);
  $('message').hidden = !V.note;
  $('message').replaceChildren(el('p', {}, V.note), btn('', W.ok, () => { V.note = ''; draw(); }));
  $('tabs').hidden = !!V.trim;
  $('title').hidden = !V.trim;
  $('message').classList.toggle('top', !!V.trim);  // the play button must stay free
  if (V.trim) {
    $('title').textContent = W.trimTitle(V.trim.song.name);
    if (V.trim.W !== W) V.trim.language(W);
    if (!V.trim.node.isConnected) $('screen').replaceChildren(V.trim.node);
    return;
  }
  document.querySelectorAll('[data-keep]').forEach((n) => { keep[n.dataset.keep] = [n.scrollTop, n.scrollLeft]; });
  const box = $('name'), typed = box && box.value, about = box && box.dataset.about, wasTyping = document.activeElement === box, marked = box && [box.selectionStart, box.selectionEnd];
  const tabs = S.planned ? ['music', 'week', 'usb'] : ['music', 'lists'];
  if (!tabs.includes(V.tab)) V.tab = 'music';
  $('tabs').replaceChildren(...tabs.map((tab) => btn('', W.tabs[tab], () => go(tab), { 'aria-current': V.tab === tab && 'page' })));
  $('screen').replaceChildren({ music, week, usb, lists }[V.tab](W));
  document.querySelectorAll('[data-keep]').forEach((n) => { [n.scrollTop, n.scrollLeft] = keep[n.dataset.keep] || [0, 0]; });
  const now = $('name'), same = now && box && now.dataset.about === about;
  if (same) now.value = typed;
  if (now && (!same || wasTyping)) { now.focus(); if (same) now.setSelectionRange(...marked); else now.select(); }
  // a new drive name counts as soon as she goes on to something else
  if (box && !same && list(about) && typed.trim() && typed !== list(about).name) ask('rename_list', about, typed);
}

function openTrim(id) {
  V.note = '';
  V.trim = new Trim(song(id), WORDS[S.language], async (pieces) => {
    let state;
    try { state = await api().trim(id, pieces); } catch (e) { console.error(e); }
    const worked = !!state && !state.trim_failed, now = WORDS[S.language];
    if (worked) { S = state; V.loaded = null; V.sel = null; }
    V.note = worked ? now.trimmed(song(id).name, clock(song(id).seconds)) : now.trimFailed;
    draw();
    return worked;
  }, () => { V.trim = null; V.sel = null; draw(); });
  draw();
}

// Dragging a song inside the window
function dropZone(node, onDrop) {
  node.addEventListener('dragover', (e) => { if (dropZone.what) { e.preventDefault(); node.classList.add('target'); } });
  node.addEventListener('dragleave', (e) => { if (!node.contains(e.relatedTarget)) node.classList.remove('target'); });
  node.addEventListener('drop', () => { node.classList.remove('target'); if (dropZone.what) onDrop(dropZone.what); });
  return node;
}
function dragOver() {
  if (!dropZone.what) return;
  dropZone.what = null;
  document.querySelectorAll('.line').forEach((n) => n.classList.remove('line'));
  if (dropZone.wait) { dropZone.wait = false; draw(); }
}
const carry = (what, label) => ({ draggable: 'true', ondragstart: (e) => {
  dropZone.what = what; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', '');
  if (label) {  // several songs at once: show how many under the pointer
    const tag = el('div', { class: 'carried' }, label);
    document.body.append(tag); e.dataTransfer.setDragImage(tag, 12, 12); setTimeout(() => tag.remove());
  }
}, ondragend: dragOver });

// One song in a list, with a Trim button beside it when it is new
const songRow = (W, s, on, pick, fresh, { time = true, same = false, box = null, drag = carry({ id: s.id }) } = {}) => el('div', { class: 'song-row' + (fresh ? ' fresh' : '') },
  el('button', { class: 'song' + (same ? ' same' : ''), title: s.name, 'aria-pressed': String(on), onclick: pick, ...drag }, box, el('span', {}, s.name), time && el('span', {}, clock(s.seconds))),
  fresh && btn('trim-one', W.trim, () => openTrim(s.id), { 'aria-label': W.trimTitle(s.name), disabled: !!loading() }));
// Without the week, songs are sorted by whether they are on a drive, whatever the week knows about them
function piles(W) {
  const used = new Set(S.lists.flatMap((d) => d.songs));
  return [[W.notYet, '#A81F68', S.songs.filter((s) => !used.has(s.id))], [W.placed, '#17324A', S.songs.filter((s) => used.has(s.id))]].filter((g, i) => i === 0 || g[2].length);
}

// Picking songs, the same way on the Music and the USB drives screen. Every click adds a song or takes it back, so she never
// needs a key for it. What she picks is in one place: in the list of all songs or on one drive.
function picking(W) {
  const busy = loading(), { drive: at = null, ids = [] } = V.sel || {}, one = ids.length === 1 ? ids[0] : null;
  const choose = (next) => { V.sel = next; V.mode = V.note = ''; V.did = null; draw(); };
  const isOn = (id, drive = null) => at === drive && ids.includes(id);
  const pick = (id, drive = null) => () => { const before = at === drive ? ids : [], now = isOn(id, drive) ? before.filter((x) => x !== id) : before.concat(id); choose(now.length ? { drive, ids: now } : null); };
  // A song she drags takes the other picked ones along. From a drive they keep their order, from the list they go in the order she clicked.
  const along = (id, drive = null) => { const all = !isOn(id, drive) ? [id] : drive ? list(drive).songs.filter((x) => ids.includes(x)) : ids; return carry({ ids: all, drive }, all.length > 1 && W.songs(all.length)); };
  // The box shows her order where it matters, which is when the songs can go on a drive
  const box = (id, drive = null) => { const on = isOn(id, drive), number = on && !drive && !S.planned; return el('i', { class: 'box' + (on && !number ? ' tick' : ''), 'aria-hidden': 'true' }, number ? ids.indexOf(id) + 1 : ''); };
  // all: the songs in the same groups as the picked ones
  const rest = (...groups) => { const all = groups.filter((g) => g.some((id) => ids.includes(id))).flat(); return all.length > ids.length && btn('plain', W.pickAll(all.length), () => choose({ drive: at, ids: ids.concat(all.filter((id) => !ids.includes(id))) })); };
  // What just happened, in the bar until her next click. The picks are cleared, so the next songs start fresh.
  const tell = (words, songs, d) => { const n = songs.length, name = song(songs[0]).name; V.sel = null; V.mode = ''; V.did = busy ? null : (W) => W[words](n === 1 ? name : W.songs(n), d && list(d.id).name, n); };
  const show = (d) => { const n = document.querySelector(`[data-keep="drive${d.id}"]`); if (n) { n.scrollTop = 1e6; n.closest('.stick').scrollIntoView({ block: 'nearest', inline: 'nearest' }); } };
  const putOn = (d, songs) => { tell('nowOn', songs, d); change('put', songs, d.id).then(() => show(d)); };
  const takeOff = (songs, d) => { tell('nowOff', songs, d); change('take_off', songs, d.id); };
  const remove = (songs) => { tell('nowGone', songs); change('remove', songs); };
  // A button for each drive. One that has all the picked songs already is ticked.
  const putButtons = () => S.lists.map((d) => { const songs = ids.filter((id) => !d.songs.includes(id)); return btn(songs.length ? 'strong' : 'plain', d.name + (songs.length ? '' : ' ✓'), () => putOn(d, songs), { disabled: !!busy || !songs.length }); });
  return { at, ids, one, isOn, choose, pick, along, box, rest, takeOff, remove, putButtons };
}

// --- 1. Music
function music(W) {
  const adding = S.job && S.job.kind === 'add' && S.job;
  const box = (big) => el('div', { class: 'drop' + (big ? ' big' : '') },
    el('div', {}, el('h1', {}, big ? W.first : W.drop), el('p', { class: 'soft' }, adding ? W.adding(Math.min(adding.done + 1, adding.total), adding.total, adding.name) : big ? W.firstHint : W.dropHint)),
    adding ? el('div', { class: 'meter' }, el('i', { style: 'width:' + Math.round((adding.done + .5) / Math.max(1, adding.total) * 100) + '%' })) : btn('main', W.choose, () => ask('choose')));
  if (!S.songs.length) return el('div', { class: 'page' }, box(true));
  const { ids, one, isOn, choose, pick, along, box: tick, rest, remove, putButtons } = picking(W), busy = !!loading();
  const group = (title, note, tone, songs, at) => el('div', { class: 'group', style: '--tone:' + tone },
    el('div', {}, el('h2', {}, title), el('span', { class: 'soft' }, note)),
    el('div', { class: 'songs', 'data-keep': 'group' + at }, songs.map((s) => { const fresh = V.fresh.includes(s.id); return songRow(W, s, isOn(s.id), pick(s.id), fresh, { time: !(fresh && S.planned), box: tick(s.id), drag: along(s.id) }); })));
  const sets = S.planned ? W.kinds.map((_, kind) => S.songs.filter((s) => s.kind === kind)) : piles(W).map((g) => g[2]);
  const groups = !S.planned ? piles(W).map(([title, tone, songs], at) => group(title, songs.length, tone, songs, at))
    : W.kinds.map((title, kind) => { const songs = sets[kind]; return dropZone(group(title, kind < 3 ? W.often[kind] : songs.length, ['#A81F68', '#EBA0C3', '#7D90A0', '#17324A'][kind], songs, kind), (what) => { V.sel = null; change('set_kind', what.ids, kind); }); });
  const stop = () => { V.mode = ''; draw(); };
  let bar;
  if (one && V.mode === 'rename') {
    const save = () => { const name = $('name').value; V.mode = ''; change('rename', one, name); };
    bar = [el('label', { class: 'row' }, el('strong', {}, W.newName), el('input', { id: 'name', 'data-about': one, value: song(one).name, maxlength: 80, onkeydown: (e) => { if (e.key === 'Enter' && !e.isComposing) save(); if (e.key === 'Escape') stop(); } })), el('div', { class: 'row' }, btn('plain', W.cancel, stop), btn('strong', W.save, save))];
  } else if (ids.length && V.mode === 'remove') {
    bar = [el('div', { class: 'words' }, el('strong', {}, one ? W.sure(song(one).name) : W.sureAll(ids.length))), el('div', { class: 'row' }, btn('plain', W.cancel, stop), btn('main', one ? W.remove : W.removeAll(ids.length), () => remove(ids), { disabled: busy }))];
  } else if (ids.length) {
    const name = one && song(one).name, same = (kind) => ids.every((id) => song(id).kind === kind);
    const kinds = () => W.kinds.map((label, kind) => btn('plain', label, () => { V.sel = null; change('set_kind', ids, kind); }, { 'aria-pressed': String(same(kind)), disabled: busy }));
    bar = [el('div', { class: 'words' }, el('strong', {}, S.planned ? (one ? W.know(name) : W.knowThese(ids.length)) : one ? W.putOn(name) : W.putThese(ids.length))),
      el('div', { class: 'row wrap' }, S.planned ? kinds() : putButtons(), el('span', { style: 'width:4px' }), rest(...sets.map((g) => g.map((s) => s.id))),
        one && btn('plain accent', W.trim, () => openTrim(one), { disabled: busy }), one && btn('plain accent', W.rename, () => { V.mode = 'rename'; draw(); }), btn('plain accent', W.remove, () => { V.mode = 'remove'; draw(); }, { disabled: busy }), !one && btn('plain', W.cancel, () => choose(null)))];
  } else {
    const plan = el('button', { class: 'check', role: 'checkbox', 'aria-checked': String(S.planned), disabled: busy, onclick: () => { V.did = null; change('set_planned', !S.planned); } }, el('i', { 'aria-hidden': 'true' }), W.plan);
    bar = [el('div', { class: 'words' }, V.did && el('strong', {}, V.did(W), ' '), S.planned ? W.pickHint : W.pickHintFree), el('div', { class: 'row' }, plan, btn('strong', S.planned ? W.toWeek : W.toLists, () => go(S.planned ? 'week' : 'lists')))];
  }
  return el('div', { class: 'page' }, box(false), el('div', { class: 'groups n' + groups.length }, groups), el('div', { class: 'bar music' }, bar));
}
const noSongs = (W, why = W.noSongs) => el('div', { class: 'empty' }, el('div', {}, why), btn('main', W.toMusic, () => go('music')));

// --- 2. Week
function week(W) {
  if (!weekly().length) return noSongs(W, S.songs.length ? W.noWeek : W.noSongs);
  const hold = V.hold, times = hold ? S.week.filter((c) => c.includes(hold.id)).length : 0;
  const days = W.days.map((label, d) => {
    const at = S.days.indexOf(d), on = at >= 0, ids = on ? S.week[at] : [], long = on && minutes(ids) > S.minutes + 3;
    const canTake = on && hold && hold.at !== at && !ids.includes(hold.id);
    const top = canTake ? el('button', { class: 'here', onclick: () => { const h = hold; V.hold = { at, id: h.id }; change('move', h.id, h.at, at); } }, el('span', {}, label), el('span', {}, W.moveHere))
      : el('button', { class: on ? (long ? 'over' : '') : 'off', 'aria-pressed': String(on), onclick: () => { V.hold = null; change('set_days', on ? S.days.filter((x) => x !== d) : S.days.concat(d)); } }, el('span', {}, label), el('span', {}, on ? minutes(ids) + W.min : W.noClass));
    const node = el('div', { class: 'day' }, top, ids.map((id) => { const s = song(id), same = hold && hold.id === id; return el('button', { class: 'block k' + s.kind + (same ? ' same' : ''), style: 'height:' + Math.max(22, Math.round(s.seconds / 60 * 9) - 2) + 'px', title: s.name + ' ' + clock(s.seconds), 'aria-pressed': String(!!same && hold.at === at), onclick: () => { V.hold = same && hold.at === at ? null : { at, id }; draw(); }, ...carry({ id, at }) }, s.name); }));
    return on ? dropZone(node, (what) => { if (what.at !== undefined) change('move', what.id, what.at, at); }) : node;
  });
  const thin = S.week.some((c) => minutes(c) < S.minutes - 3);
  const bar = hold ? [el('div', { class: 'words' }, el('strong', {}, song(hold.id).name), W.held(W.longDays[S.days[hold.at]], times)), el('div', { class: 'row' }, btn('plain', W.takeOut, () => { V.hold = null; change('take_out', hold.id, hold.at); }), btn('strong', W.done, () => { V.hold = null; draw(); }))]
    : [el('div', { class: 'words' }, S.stale ? W.stale : S.left_out ? W.leftOut(S.left_out) : thin ? W.short(S.minutes) : W.allIn(weekly().length)), el('div', { class: 'row' }, [45, 60, 90].map((m) => btn('plain', m + W.min, () => change('set_minutes', m), { 'aria-pressed': String(S.minutes === m) })), el('span', { style: 'width:4px' }), btn('plain accent', W.mix, () => change('mix')), btn('strong', W.toDrive, () => go('usb')))];
  return el('div', { class: 'page', style: 'padding-top:14px;gap:12px' }, el('div', { class: 'week', 'data-keep': 'week' }, days), el('div', { class: 'bar' }, bar));
}

// --- 3. USB drive
function fold(i, n, done, chosen) {
  const spread = Math.min(168, n * 26), step = spread / n, a0 = -90 - spread / 2 + i * step, m = a0 + step / 2, rad = Math.PI / 180;
  const cx = 300, cy = 328, r0 = 88, r1 = 246, lift = chosen ? 12 : 0, ox = cx + lift * Math.cos(m * rad), oy = cy + lift * Math.sin(m * rad);
  const at = (r, deg) => (ox + r * Math.cos(deg * rad)).toFixed(1) + ' ' + (oy + r * Math.sin(deg * rad)).toFixed(1);
  const a = (r) => 'M' + at(r0, a0 + .4) + 'L' + at(r, a0 + .4) + 'L' + at(r - 8, m) + 'L' + at(r0, m) + 'Z';
  const b = (r) => 'M' + at(r0, m) + 'L' + at(r - 8, m) + 'L' + at(r, a0 + step - .4) + 'L' + at(r0, a0 + step - .4) + 'Z';
  const r = Math.max(r0 + 6, r0 + (r1 - r0) * done);
  return { shapes: [[a(r1), chosen ? '#F3B6D2' : '#F8D6E6'], [b(r1), chosen ? '#EBA0C3' : '#F1C2D8'], ...(done > 0 ? [[a(r), '#CF3A86'], [b(r), '#B62871']] : [])], rib: 'M' + cx + ' ' + cy + 'L' + at(r0 + 4, m), x: cx + 278 * Math.cos(m * rad) - 32, y: cy + 278 * Math.sin(m * rad) - 22 };
}
// The fan, with a label over each fold. shares says how full each fold is.
function fan(W, names, shares, chosen, pick, text, crowded = 1) {
  const folds = names.map((name, i) => ({ ...fold(i, names.length, shares[i], i === chosen), name, i }));
  return el('div', { class: 'fan' },
    el('svg', { width: 600, height: 350, viewBox: '0 0 600 350', role: 'img', 'aria-label': text }, folds.map((f) => el('g', { onclick: pick(f.i) }, f.shapes.map(([d, fill]) => el('path', { d, fill })), el('path', { d: f.rib, stroke: '#17324A', 'stroke-width': (f.i === chosen ? 8 : 5) / crowded, 'stroke-linecap': 'round' }))), el('circle', { cx: 300, cy: 328, r: 11, fill: '#17324A' })),
    folds.filter((f) => f.i === chosen || (f.i % crowded === 0 && Math.abs(f.i - chosen) >= crowded)).map((f) => el('button', { style: `left:${f.x}px;top:${f.y}px`, 'aria-label': f.name[1], 'aria-pressed': String(f.i === chosen), onclick: pick(f.i) }, el('span', {}, f.name[0]))));
}
const files = (title, ids, chosen, W) => el('div', { class: 'files' },
  el('div', {}, el('h2', {}, title), el('span', { class: 'soft' }, W.facts(ids.length, minutes(ids)))),
  el('ol', { 'data-keep': 'files' }, ids.map((id, n) => el('li', { class: n === chosen && 'chosen' }, el('span', {}, String(n + 1).padStart(2, '0') + ' ' + song(id).name), el('span', {}, clock(song(id).seconds))))));
// What she should know about the drive that is plugged in: songs that aren't from here, or a format speakers can't read
const warnings = (W, drive) => [!drive.fat && W.notFat, drive.others > 0 && W.others(drive.others), drive.others > 0 && btn('', W.show, () => api().show_drive(drive.path))];
const driveButtons = (W, drive) => el('div', { class: 'row' }, drives.map((d) => btn('plain', d.list && list(d.list) ? list(d.list).name : d.name, () => { V.drive = d.path; V.loaded = null; draw(); }, { 'aria-pressed': String(d === drive) })));

function usb(W) {
  if (!weekly().length) return noSongs(W, S.songs.length ? W.noWeek : W.noSongs);
  const busy = loading(), whole = busy ? S.job.one === null : V.scope === 'whole', ids = S.week[V.day], day = W.longDays[S.days[V.day]];
  const drive = drives.find((d) => d.path === V.drive) || (drives.length === 1 && drives[0]), ready = !busy && V.loaded && !V.loaded.list && (V.loaded.one === null) === whole && (whole || V.loaded.one === V.day);
  const share = (i) => { const done = busy ? S.job.done : ready ? S.days.length : 0; return whole ? Math.max(0, Math.min(1, done - i)) : i === V.day ? Math.min(1, done) : 0; };
  const pickDay = (i) => () => { if (!busy) { V.day = i; if (!whole) V.loaded = null; draw(); } };
  const title = busy ? W.copying : ready ? (V.loaded.ejected ? W.ready : W.readyEject) : drive ? W.found(drive.name) : drives.length ? W.which : W.plugIn;
  const hint = busy ? W.foundHint : ready ? (V.loaded.ejected ? W.readyHint : W.readyEjectHint) : !drive ? (drives.length ? W.whichHint : W.plugInHint)
    : drive.others || !drive.fat || drive.list ? [drive.list && list(drive.list) && W.hasList(list(drive.list).name), ...warnings(W, drive)] : W.foundHint;
  return el('div', { class: 'drive' },
    el('div', { class: 'left' },
      el('div', {}, el('h1', {}, title), el('div', { class: 'words soft' }, hint)),
      fan(W, S.days.map((d) => [W.days[d], W.longDays[d]]), S.days.map((d, i) => share(i)), V.day, pickDay, W.fan),
      el('div', { class: 'controls' },
        drives.length > 1 && !busy && !ready && driveButtons(W, drive),
        el('div', { class: 'row' }, [['one', W.oneClass], ['whole', W.wholeWeek]].map(([id, label]) => btn('plain', label, () => { V.scope = id; V.loaded = null; draw(); }, { 'aria-pressed': String(whole === (id === 'whole')), disabled: busy }))),
        btn('main', busy ? W.wait : ready ? W.again : whole ? W.putAll : W.put(day), () => { V.loaded = null; V.note = ''; ask('load', drive.path, whole ? null : V.day); }, { disabled: busy || !drive || !(whole ? S.week.some((c) => c.length) : ids.length) }))),
    files(whole ? W.folder(V.day + 1, day) : day, ids, null, W));
}

// --- 2. USB drives, when the week is off: a list of songs for each drive
function lists(W) {
  if (!S.songs.length) return noSongs(W);
  if (V.list && list(V.list).songs.length) return loadList(W, list(V.list));
  V.list = null;
  const busy = loading(), { at, ids, one, isOn, choose, pick, along, box, rest, takeOff, putButtons } = picking(W);
  const move = (songs, to, place, from = null) => { V.sel = V.did = null; change('put', songs, to, place, from); };
  const pile = piles(W).map(([title, tone, songs]) => el('div', { class: 'pile', style: '--tone:' + tone }, el('div', {}, el('h2', {}, title), el('span', { class: 'soft' }, songs.length)),
    songs.map((s) => songRow(W, s, isOn(s.id), pick(s.id), V.fresh.includes(s.id) && title === W.notYet, { same: !!at && ids.includes(s.id), box: box(s.id), drag: along(s.id) }))));
  const from = el('div', { class: 'piles', 'data-keep': 'piles' }, pile);
  from.addEventListener('dragover', (e) => { if (dropZone.what && dropZone.what.drive) { e.preventDefault(); from.classList.add('target'); } });
  from.addEventListener('dragleave', (e) => { if (!from.contains(e.relatedTarget)) from.classList.remove('target'); });
  from.addEventListener('drop', () => { from.classList.remove('target'); const x = dropZone.what; if (x && x.drive) takeOff(x.ids, list(x.drive)); });
  const columns = S.lists.map((d) => {
    const slots = d.songs.map((id, i) => el('div', { class: 'slot' }, el('button', { class: 'on-drive' + (at !== d.id && ids.includes(id) ? ' same' : ''), title: song(id).name, 'aria-pressed': String(isOn(id, d.id)), onclick: pick(id, d.id), ...along(id, d.id) }, box(id, d.id), el('b', {}, i + 1), el('span', {}, song(id).name), el('span', {}, clock(song(id).seconds)))));
    const end = el('div', { class: 'slot end' }, d.songs.length ? '' : W.dragHere), all = [...slots, end];
    const node = el('div', { class: 'stick' }, el('div', { class: 'plug', 'aria-hidden': 'true' }, el('i'), el('i')),
      el('div', { class: 'body' },
        el('button', { class: 'name', 'aria-pressed': String(at === d.id && !ids.length), 'aria-label': W.driveName + ' ' + d.name, onclick: () => choose(at === d.id && !ids.length ? null : { drive: d.id, ids: [] }) }, el('span', {}, d.name), el('svg', { width: 16, height: 16, viewBox: '0 0 16 16', 'aria-hidden': 'true' }, el('path', { d: 'M2 14l1-4 8-8 3 3-8 8z', fill: 'none', stroke: '#FFFFFF', 'stroke-width': 1.8, 'stroke-linejoin': 'round' })), el('span', {}, d.songs.length ? minutes(d.songs) + W.min : '')),
        el('div', { class: 'slots', 'data-keep': 'drive' + d.id }, all),
        el('div', { class: 'foot' }, el('div', { class: d.standing }, d.songs.length ? W.standing[d.standing] : ''),
          btn(d.standing === 'same' ? 'plain' : 'strong', W.loadThis(d.name), () => { V.list = d.id; V.fold = 0; V.sel = V.loaded = null; V.note = ''; V.did = null; findDrives(); draw(); }, { disabled: !!busy || !d.songs.length }))));
    const place = (e) => { const i = slots.findIndex((n) => { const r = n.getBoundingClientRect(); return e.clientY < r.top + r.height / 2; }); return i < 0 ? slots.length : i; };
    const clear = () => all.forEach((n) => n.classList.remove('line'));
    node.addEventListener('dragover', (e) => { if (dropZone.what) { e.preventDefault(); clear(); all[place(e)].classList.add('line'); } });
    node.addEventListener('dragleave', (e) => { if (!node.contains(e.relatedTarget)) clear(); });
    node.addEventListener('drop', (e) => { clear(); const x = dropZone.what; if (x) move(x.ids, d.id, place(e), x.drive); });
    return node;
  });
  const done = btn('strong', W.done, () => choose(null)), cancel = btn('plain', W.cancel, () => choose(null));
  const trim = one && btn('plain accent', W.trim, () => openTrim(one), { disabled: !!busy });
  let bar;
  if (busy) bar = [el('div', { class: 'words' }, W.listsWait), btn('strong', W.showLoad, () => { V.list = busy ? S.job.list : null; V.sel = null; draw(); })];
  else if (at && ids.length) {
    const d = list(at), n = d.songs.indexOf(one), step = (place) => change('put', [one], at, place);
    bar = one ? [el('div', { class: 'words' }, el('strong', {}, W.spot(song(one).name, n + 1, d.name))), el('div', { class: 'row' }, btn('plain', W.up, () => step(n - 1), { disabled: n === 0 }), btn('plain', W.down, () => step(n + 2), { disabled: n === d.songs.length - 1 }), btn('plain', W.takeOff, () => takeOff([one], d)), rest(d.songs), trim, done)]
      : [el('div', { class: 'words' }, el('strong', {}, W.pickedOn(ids.length, d.name))), el('div', { class: 'row' }, rest(d.songs), btn('strong', W.takeOff, () => takeOff(ids, d)), cancel)];
  } else if (ids.length) {
    bar = [el('div', { class: 'words' }, el('strong', {}, one ? W.putOn(song(one).name) : W.putThese(ids.length))), el('div', { class: 'row wrap' }, putButtons(), rest(...piles(W).map((g) => g[2].map((s) => s.id))), trim, cancel)];
  } else if (at) {
    const d = list(at);
    const keys = (e) => { if (e.key === 'Escape') e.target.value = d.name; if (e.key === 'Escape' || (e.key === 'Enter' && !e.isComposing)) choose(null); };
    bar = [el('label', { class: 'row' }, el('strong', {}, W.driveName), el('input', { id: 'name', 'data-about': d.id, value: d.name, maxlength: 24, onkeydown: keys })), el('div', { class: 'row' }, S.lists.length > 1 && btn('plain', W.removeDrive, () => { V.sel = null; change('remove_list', d.id); }), done)];
  } else bar = [el('div', { class: 'words' }, V.did && el('strong', {}, V.did(W), ' '), W.listsHint)];
  return el('div', { class: 'page' }, el('div', { class: 'lists' }, from, el('div', { class: 'sticks', 'data-keep': 'sticks' }, columns, el('button', { class: 'add-drive', disabled: !!busy, onclick: () => { V.sel = null; change('add_list').then(() => { document.querySelector('.sticks').scrollLeft = 9999; }); } }, el('b', { 'aria-hidden': 'true' }, '+'), W.addDrive))), el('div', { class: 'bar' }, bar));
}

// Loading one of her lists: a fold for each song. The app knows a drive it has filled before.
function loadList(W, d) {
  const busy = loading() && S.job.list === d.id, ready = !busy && V.loaded && V.loaded.list === d.id, n = d.songs.length, me = d.name;
  const own = drives.filter((x) => x.list === d.id);
  const drive = drives.find((x) => x.path === V.drive) || (drives.length === 1 ? drives[0] : own.length === 1 ? own[0] : null);
  const mine = drive && drive.list === d.id, other = drive && !mine && drive.list && list(drive.list), same = mine && drive.same;
  const title = busy ? W.copying : ready ? (V.loaded.ejected ? W.ready : W.readyEject) : !drive ? (drives.length ? W.which : W.plugInThis(me)) : mine ? W.found(me) : other ? W.isOther(other.name) : drive.used ? W.isOld : W.isNew;
  const line = busy ? W.leaveIn : ready ? (V.loaded.ejected ? W.readyList : W.readyEjectHint) : !drive ? (drives.length ? W.whichHint : d.standing === 'never' ? W.anyDrive(me) : W.plugInHint)
    : same ? W.upToDate : mine ? (drive.whole && d.standing === 'changed' ? W.changed : W.notWhole) : other ? W.swap(me) : drive.used ? W.replaces(me) : W.becomes(me);
  const turn = !busy && !ready && other, pick = (i) => () => { V.fold = i; draw(); };
  const shares = d.songs.map((id, i) => (busy ? Math.max(0, Math.min(1, S.job.done - i)) : ready || same ? 1 : 0));
  V.fold = Math.min(V.fold, n - 1);
  return el('div', { class: 'drive' },
    el('div', { class: 'left' },
      el('button', { class: 'plain back', onclick: () => { V.list = null; V.note = ''; ask('state'); } }, el('svg', { width: 10, height: 16, viewBox: '0 0 10 16', 'aria-hidden': 'true' }, el('path', { d: 'M8 2L2 8L8 14', stroke: '#17324A', 'stroke-width': 2.5, fill: 'none', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' })), W.back),
      el('div', {}, el('h1', {}, title), el('div', { class: 'words soft' }, line, ' ', !busy && !ready && drive && warnings(W, drive))),
      fan(W, d.songs.map((id, i) => [String(i + 1), i + 1 + ' ' + song(id).name]), shares, V.fold, pick, W.fanSongs, Math.ceil(n / 16)),
      el('div', { class: 'controls' },
        drives.length > 1 && !busy && !ready && driveButtons(W, drive),
        btn(turn ? 'main outline' : 'main', busy ? W.wait : ready || same ? W.again : turn ? W.turnInto(me) : W.loadInto(me), () => { V.loaded = null; V.note = ''; ask('load_list', drive.path, d.id); }, { disabled: !!busy || !drive }))),
    files(me, d.songs, V.fold, W));
}

// --- keeping up with Python
let asking = false;
async function findDrives() {
  if (asking) return;
  asking = true;
  try {
    const found = await api().drives(), before = JSON.stringify(drives);
    const paths = (all) => all.map((d) => d.path), news = paths(found).filter((p) => !paths(drives).includes(p));
    if (V.loaded && news.length) V.loaded = null;  // another drive went in after the last one was ready
    if (!paths(found).includes(V.drive)) V.drive = null;
    drives = found;
    if (JSON.stringify(found) !== before && watching()) draw();
  } finally { asking = false; }
}
async function watch() {
  try { if (S && S.job) take(await api().state()); } catch (e) { console.error(e); }
  setTimeout(watch, S && S.job ? 200 : 500);
}
async function begin() {
  take(await api().state());
  watch();
  setInterval(() => { if (watching() && !loading()) findDrives(); }, 2500);
}
let overTimer;
document.addEventListener('dragover', (e) => { e.preventDefault(); if (!dropZone.what) { document.body.classList.add('over'); clearTimeout(overTimer); overTimer = setTimeout(() => document.body.classList.remove('over'), 200); } });
document.addEventListener('drop', (e) => { e.preventDefault(); if (!dropZone.what) { if (!V.trim) go('music'); setTimeout(() => ask('state'), 300); } });
document.addEventListener('drop', () => setTimeout(dragOver));       // and in case the drag's own end never arrives:
document.addEventListener('mousemove', (e) => { if (!e.buttons) dragOver(); });
if (window.pywebview && window.pywebview.api) begin(); else window.addEventListener('pywebviewready', begin);
