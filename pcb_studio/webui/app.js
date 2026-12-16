// PCB Studio local web UI. Talks only to the Studio server that served this page.
// Data is always inserted with textContent / DOM nodes (never innerHTML) so project text cannot run as code.
'use strict';
(() => {
  const SVGNS = 'http://www.w3.org/2000/svg';
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));
  const token = (() => {
    const m = location.hash.match(/token=([A-Za-z0-9_-]+)/);
    if (m) { sessionStorage.setItem('pcbToken', m[1]); history.replaceState(null, '', location.pathname); }
    return sessionStorage.getItem('pcbToken') || '';
  })();
  let info = null, proj = null, side = 'front', selected = null;
  const imgCache = {};

  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === 'class') e.className = v; else if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
    }
    for (const k of kids) e.append(k instanceof Node ? k : document.createTextNode(k == null ? '' : String(k)));
    return e;
  }
  function svg(tag, attrs) {
    const e = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
    return e;
  }
  function status(msg, err) { const s = $('#status'); s.textContent = msg; s.className = err ? 'err' : ''; }

  async function api(path, body) {
    const opt = { headers: { 'X-PCB-Token': token }, cache: 'no-store' };
    if (body !== undefined) { opt.method = 'POST'; opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    const r = await fetch('/api/v1/' + path, opt);
    const ct = r.headers.get('Content-Type') || '';
    const data = ct.includes('json') ? await r.json() : await r.blob();
    if (!r.ok) { const e = new Error((data && data.error) || r.statusText); e.status = r.status; e.data = data; throw e; }
    return data;
  }
  const pidPath = () => 'projects/' + encodeURIComponent(proj.id);

  async function act(action, args) {
    try {
      const r = await api(pidPath() + '/action', { rev: proj.rev, action, args });
      proj = r.project; render(); status('Saved: ' + action.replace(/_/g, ' '));
      return true;
    } catch (e) {
      status(e.message, true);
      if (e.status === 409) { await loadProject(proj.id); status('The project changed elsewhere and was reloaded. Nothing was saved; check and try again.', true); }
      return false;
    }
  }

  // ---------- loading
  async function init() {
    if (!token) { $('#tokenwarn').hidden = false; return; }
    try { info = await api('info'); } catch (e) { $('#tokenwarn').hidden = false; status(e.message, true); return; }
    $('#ver').textContent = info.version + ' • API ' + info.api;
    for (const s of $$('select.states')) for (const [k, v] of Object.entries(info.states)) {
      // A new link is always a candidate first; verification happens through "Change…" with evidence.
      if (s.closest('#addconn') && k === 'electrical') continue;
      s.append(el('option', { value: k }, v));
    }
    for (const m of info.measurement_modes) $('#modes').append(el('option', { value: m }, m));
    for (const m of info.power_states) $('#powers').append(el('option', { value: m }, m));
    $('#addconn').state.value = 'visual';
    const list = await api('projects');
    const sel = $('#project'); sel.replaceChildren();
    for (const p of list.projects) sel.append(el('option', { value: p.id }, p.error ? p.id + ' (cannot open: ' + p.error + ')' : p.name));
    if (!list.projects.length) { status('No projects in this folder. Create one in the desktop app first.', true); return; }
    sel.onchange = () => loadProject(sel.value);
    await loadProject(sel.value);
  }
  async function loadProject(id) {
    try { proj = await api('projects/' + encodeURIComponent(id)); selected = null; render(); status('Opened ' + proj.name); }
    catch (e) { status(e.message, true); }
  }
  async function image(s) {
    const key = proj.id + '/' + s + '/' + ((proj.overlay[s] || {}).size || []).join('x');
    if (!(key in imgCache)) {
      try { imgCache[key] = URL.createObjectURL(await api(pidPath() + '/image/' + s)); } catch (e) { imgCache[key] = null; }
    }
    return imgCache[key];
  }

  // ---------- rendering
  function render() {
    renderBoard(); renderConns(); renderMeas(); renderProps(); renderNets();
    $('#notes').notes.value = proj.notes || '';
  }
  async function renderBoard() {
    const ov = proj.overlay[side], c = $('#canvas');
    const [w, h] = ov.size || [1000, 700];
    c.setAttribute('viewBox', `0 0 ${w} ${h}`); c.replaceChildren();
    c.append(svg('rect', { width: w, height: h, fill: '#20302a' }));
    const url = ov.has_image ? await image(side) : null;
    if (url) c.append(svg('image', { href: url, width: w, height: h }));
    $('#imgnote').textContent = (ov.has_image ? (url ? '' : 'Photo could not be loaded. ') : 'No photo for this side. ')
      + (proj.images_changed.length ? 'Warning: ' + proj.images_changed.join('; ') : '');
    const showCand = $('#showcand').checked;
    for (const l of ov.lines) {
      if (!showCand && l.state !== 'electrical') continue;
      const ln = svg('line', { x1: l.x1 * w, y1: l.y1 * h, x2: l.x2 * w, y2: l.y2 * h, class: l.state + (l.id === selected ? ' sel' : '') });
      const t = svg('title'); t.textContent = l.id + ' — ' + info.states[l.state]; ln.append(t);
      ln.addEventListener('click', () => { selected = l.id; render(); });
      c.append(ln);
    }
    const r = Math.max(6, Math.min(w, h) / 90);
    for (const p of ov.parts) {
      const g = svg('g', { class: 'part' + (p.own_side ? '' : ' other') });
      g.append(svg('circle', { cx: p.x * w, cy: p.y * h, r }));
      const t = svg('text', { x: p.x * w + r + 3, y: p.y * h - r }); t.textContent = p.ref; g.append(t);
      const tt = svg('title'); tt.textContent = p.ref + ' ' + p.label + (p.own_side ? '' : ' (other side, via registration)'); g.append(tt);
      c.append(g);
    }
  }
  function endpointSelects() {
    for (const s of $$('select.ends')) {
      const v = s.value; s.replaceChildren(...proj.endpoints.map((e) => el('option', { value: e }, e)));
      if (proj.endpoints.includes(v)) s.value = v;
    }
  }
  function pill(state, e) {
    if (e && state === 'electrical' && e.quarantine) return el('span', { class: 'pill quarantined', title: e.quarantine.reason }, info.quarantined);
    return el('span', { class: 'pill ' + state }, info.states[state]);
  }
  function renderConns() {
    endpointSelects();
    const tb = $('#conns'); tb.replaceChildren();
    for (const e of proj.connections) {
      const tr = el('tr', { class: e.id === selected ? 'sel' : '' },
        el('td', {}, e.a), el('td', {}, e.b), el('td', {}, pill(e.state, e)), el('td', {}, e.source), el('td', {}, e.evidence),
        el('td', {}, el('button', { type: 'button', onclick: () => openReclass(e) }, 'Change…'), ' ',
          el('button', { type: 'button', onclick: () => { if (confirm(`Delete connection ${e.a} – ${e.b}? It stays in the audit trail.`)) act('delete_connection', { id: e.id }); } }, 'Delete')));
      tr.addEventListener('click', (ev) => { if (ev.target.tagName !== 'BUTTON') { selected = e.id; render(); } });
      tb.append(tr);
    }
  }
  function openReclass(e) {
    const f = $('#reclass'); f.hidden = false; f.cid.value = e.id; f.state.value = e.state; f.evidence.value = '';
    f.reference.value = ''; f.exception.value = ''; f.path_inspected.checked = false;
    $('#reclass-name').textContent = e.a + ' – ' + e.b;
    const ms = f.measurement_ids; ms.replaceChildren();
    for (const m of proj.measurements) {
      if (!m.retracted && new Set([m.a, m.b]).size === 2 && [m.a, m.b].includes(e.a) && [m.a, m.b].includes(e.b))
        ms.append(el('option', { value: m.id }, `${m.mode} ${m.value} ${m.unit} [${m.power_state}]`));
    }
    f.evidence.focus();
  }
  function renderMeas() {
    const tb = $('#meas'); tb.replaceChildren();
    for (const m of proj.measurements) {
      const cell = el('td', {}, m.retracted ? 'retracted: ' + m.retracted.reason : el('button', { type: 'button', onclick: () => {
        const reason = prompt(`Retract reading ${m.a} – ${m.b} (${m.value} ${m.unit})? Give the reason (it stays in the record):`);
        if (reason) act('retract_measurement', { id: m.id, reason });
      } }, 'Retract…'));
      tb.append(el('tr', { class: m.retracted ? 'retracted' : '' }, el('td', {}, m.a), el('td', {}, m.b), el('td', {}, m.mode), el('td', {}, `${m.value} ${m.unit}`),
        el('td', {}, m.power_state), el('td', {}, m.conditions), cell));
    }
  }
  function describe(p) { return p.description + (p.evidence ? ' — ' + p.evidence : ''); }
  function renderProps() {
    const tb = $('#props'); tb.replaceChildren();
    for (const p of proj.proposals) {
      const cell = el('td', {});
      if (p.status === 'pending') {
        const note = el('input', { placeholder: 'review note', maxlength: '500', 'aria-label': 'Review note' });
        cell.append(note, ' ', el('button', { type: 'button', onclick: () => act('decide_proposal', { id: p.id, accept: true, note: note.value }) }, 'Accept as candidate'),
          ' ', el('button', { type: 'button', onclick: () => act('decide_proposal', { id: p.id, accept: false, note: note.value }) }, 'Reject'));
      } else cell.append(p.note || '');
      tb.append(el('tr', {}, el('td', {}, p.kind), el('td', {}, describe(p)), el('td', {}, (p.origin || {}).label || ''), el('td', {}, p.status), cell));
    }
    if (!proj.proposals.length) tb.append(el('tr', {}, el('td', { colspan: '5' }, 'No AI proposals in this project.')));
  }
  function renderNets() {
    const c = $('#contradiction'); c.hidden = !proj.contradiction; c.textContent = proj.contradiction ? 'Contradiction: ' + proj.contradiction : '';
    $('#nets').replaceChildren(...Object.entries(proj.nets).map(([n, v]) => el('li', {}, el('b', {}, n), ': ' + v.join(', '))));
    if (!Object.keys(proj.nets).length) $('#nets').append(el('li', {}, 'No verified nets yet.'));
    $('#unresolved').textContent = proj.unresolved.join('  ') || 'none';
    $('#queue').replaceChildren(...proj.queue.slice(0, 50).map((q) => el('li', {}, el('b', {}, q.title), ' — ', q.detail || '', el('br'), el('span', { class: 'hint' }, 'Next check: ' + (q.check || '')))));
    $('#audit').replaceChildren(...proj.audit_tail.slice().reverse().map((a) => el('li', {}, `${a.time || ''} ${a.action || ''} ${a.detail || ''}`)));
  }

  // ---------- events
  for (const b of $$('button.side')) b.addEventListener('click', () => { side = b.dataset.side; $$('button.side').forEach((x) => x.classList.toggle('on', x === b)); renderBoard(); });
  $('#showcand').addEventListener('change', renderBoard);
  for (const b of $$('nav button')) b.addEventListener('click', () => {
    $$('nav button').forEach((x) => { x.classList.toggle('on', x === b); x.setAttribute('aria-selected', x === b); });
    $$('.tab').forEach((t) => { t.hidden = t.id !== 'tab-' + b.dataset.tab; });
  });
  $('#addconn').addEventListener('submit', async (ev) => {
    ev.preventDefault(); const f = ev.target;
    if (await act('add_connection', { a: f.a.value, b: f.b.value, state: f.state.value, evidence: f.evidence.value })) f.evidence.value = '';
  });
  $('#reclass').addEventListener('submit', async (ev) => {
    ev.preventDefault(); const f = ev.target;
    const ids = Array.from(f.measurement_ids.selectedOptions).map((o) => o.value);
    const args = { id: f.cid.value, state: f.state.value, evidence: f.evidence.value, measurement_ids: ids };
    if (f.state.value === 'electrical') {
      Object.assign(args, { reviewer: f.reviewer.value, evidence_type: f.evidence_type.value, reference: f.reference.value,
        exception: f.exception.value, path_inspected: f.path_inspected.checked });
      if (!confirm('Record as VERIFIED electrical connectivity? The evidence is checked against the verification policy.')) return;
    }
    if (await act('set_connection_state', args)) f.hidden = true;
  });
  $('#reclass-cancel').addEventListener('click', () => { $('#reclass').hidden = true; });
  $('#addmeas').addEventListener('submit', async (ev) => {
    ev.preventDefault(); const f = ev.target;
    const ok = await act('add_measurement', { a: f.a.value, b: f.b.value, mode: f.mode.value, value: Number(f.value.value), unit: f.unit.value,
      conditions: f.conditions.value, power_state: f.power_state.value, instrument: f.instrument.value });
    if (ok) f.value.value = '';
  });
  $('#notes').addEventListener('submit', (ev) => { ev.preventDefault(); act('set_notes', { notes: ev.target.notes.value }); });
  $('#runanalysis').addEventListener('click', async () => {
    try { const r = await api(pidPath() + '/analysis'); $('#analysisout').textContent = r.summary; status('Analysis done'); } catch (e) { status(e.message, true); }
  });
  $('#dlreport').addEventListener('click', async () => {
    try {
      const blob = await api(pidPath() + '/report'); const a = el('a', { href: URL.createObjectURL(blob), download: (proj.name || 'project') + '-report.html' });
      document.body.append(a); a.click(); a.remove(); status('Report downloaded');
    } catch (e) { status(e.message, true); }
  });
  $('#export').addEventListener('click', async () => {
    for (const overwrite of [false, true]) {
      try { const r = await api(pidPath() + '/export', { overwrite }); status('Exported ' + r.files.length + ' files to ' + r.folder); return; } catch (e) {
        if (!(e.data && e.data.needs_overwrite) || overwrite || !confirm(e.message + '\n\nOverwrite the existing export files?')) { status(e.message, true); return; }
      }
    }
  });
  init();
})();
