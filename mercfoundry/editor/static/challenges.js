// Side contracts (retail's challenges, the $ icons) on a mod's new map:
// challenges/<id>.json (0.435). Race, destroy, deliver, homerun and taxi, run
// by retail's own framework; the build's parser (challenges.parse) checks
// each on save. Every key a file has is kept: the pane edits the document.

const TYPE_TEXT = {
  race: 'Drive through the checkpoints in time (laps optional).',
  destroy: 'Destroy targets placed for it, or any of some kinds of model, in time.',
  deliver: 'Get the starter vehicle (or an object) to a spot in time.',
  homerun: 'Send the starter prop (or an object) as far as it goes; levels are distances.',
  taxi: 'Pick up fares in districts and drive them where they ask.',
};

export function createChallenges(ctx) {
  const {$, status, post, mapName, viewCentre, lookAt} = ctx;
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const st = {map: null, data: null, id: null, doc: null, isNew: false, dirty: false};
  const box = document.createElement('div');
  box.id = 'challenges';
  box.hidden = true;
  $('panel').prepend(box);

  async function load(keep) {
    st.map = mapName();
    const r = await fetch(`/api/challenges/${encodeURIComponent(st.map)}`);
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || r.statusText);
    st.data = d;
    const pick = keep && d.challenges.find((c) => c.id === keep);
    if (pick) choose(pick.id); else { st.id = null; st.doc = null; st.isNew = false; st.dirty = false; draw(); }
  }
  function choose(id) {
    const c = st.data.challenges.find((x) => x.id === id);
    st.id = id; st.doc = c ? JSON.parse(JSON.stringify(c.doc)) : null; st.isNew = false; st.dirty = false;
    draw();
  }
  function edited() { st.dirty = true; const b = $('ch-save'); if (b) b.disabled = false; }

  const here = () => viewCentre().map((v) => Math.round(v * 100) / 100);
  const xyz = (p) => (p || []).map((v) => Math.round(v * 100) / 100).join(', ');
  const parseXyz = (s) => {
    const n = String(s || '').trim().split(/[\s,]+/).map(Number);
    return n.length === 3 && n.every(Number.isFinite) ? n : null;
  };
  function setPath(path, v) {
    const parts = path.split('.');
    const empty = v === undefined || v === '' || (Array.isArray(v) && !v.length);
    if (empty && getPath(parts.slice(0, -1).join('.') || '') === undefined && parts.length > 1) return;   // nothing to clear
    let o = st.doc;
    for (const [i, p] of parts.slice(0, -1).entries()) {
      if (o[p] === undefined || o[p] === null) o[p] = /^\d+$/.test(parts[i + 1]) ? [] : {};
      o = o[p];
    }
    const last = parts[parts.length - 1];
    if (v === undefined || v === '' || (Array.isArray(v) && !v.length)) {
      if (Array.isArray(o)) o[+last] = v; else delete o[last];
    } else o[last] = v;
  }
  const getPath = (path) => path.split('.').reduce((o, p) => (o == null ? undefined : o[p]), st.doc);

  // widgets: a text/number field, lines of text, a spot (position + heading), a list of points
  const field = (path, label, opts = {}) => {
    const v = getPath(path);
    return `<label class="field"${opts.title ? ` title="${esc(opts.title)}"` : ''}>${esc(label)} <input data-p="${esc(path)}"${
      opts.num ? ` type="number" data-type="num" step="${opts.step || 1}"` : ''}${opts.list ? ` list="${opts.list}"` : ''} value="${esc(v ?? '')}" placeholder="${esc(opts.ph || '')}"></label>`;
  };
  const lines = (path, label, ph) => `<label class="field">${esc(label)} (one a line)<textarea rows="2" data-p="${esc(path)}" data-type="lines" placeholder="${esc(ph || '')}">${esc((getPath(path) || []).join('\n'))}</textarea></label>`;
  const check = (path, label, title) => `<label class="field" title="${esc(title || '')}"><input type="checkbox" data-p="${esc(path)}" data-type="bool"${getPath(path) ? ' checked' : ''}> ${esc(label)}</label>`;
  function spot(path, label, withTemplate, optional) {
    const s = getPath(path);
    const pos = s && (Array.isArray(s) ? s : s.position);
    return `<div class="ms-obj"><div class="field"><b>${esc(label)}</b>${pos ? ` <span class="hint">${esc(xyz(pos))}</span>` : ' <span class="hint">not set</span>'}</div>
      ${withTemplate ? field(`${path}.template`, 'Template', {list: 'templates', ph: 'template_...'}) : ''}
      ${s && !Array.isArray(s) ? field(`${path}.heading`, 'Heading', {num: true, step: 5}) : ''}
      <div class="buttons"><button data-here="${esc(path)}" title="The ground at the middle of the view">Set here</button>
        ${pos ? `<button data-show="${esc(xyz(pos))}">Show</button>` : ''}
        ${optional && s ? `<button data-clear="${esc(path)}">Clear</button>` : ''}</div></div>`;
  }
  function points(path, label, hint) {
    const pts = getPath(path) || [];
    return `<div class="ms-obj"><div class="field"><b>${esc(label)}</b> <span class="hint">${esc(hint || '')}</span></div>
      ${pts.map((p, i) => `<div class="field">${i + 1}. <input data-pt="${esc(path)}.${i}" value="${esc(xyz(Array.isArray(p) ? p : p.position))}" style="width:14em">
        <button data-pt-here="${esc(path)}.${i}">Here</button><button data-show="${esc(xyz(Array.isArray(p) ? p : p.position))}">Show</button>
        <button data-pt-del="${esc(path)}.${i}">&times;</button></div>`).join('') || '<p class="hint">None yet.</p>'}
      <div class="buttons"><button data-pt-add="${esc(path)}" title="The ground at the middle of the view">+ Here</button></div></div>`;
  }

  function typeFields(t) {
    const d = st.doc;
    if (t === 'race') {
      return points('checkpoints', 'Checkpoints', 'two or more, in order')
        + field('laps', 'Laps', {num: true, ph: '1'}) + field('radius', 'Checkpoint radius (m)', {num: true, ph: '10'});
    }
    if (t === 'destroy') {
      const kinds = Object.entries(d.kinds || {}).map(([m, n]) => `${m} = ${n}`).join('\n');
      return `<p class="hint">Targets placed for it, and/or any objects of some models (as many of each as it says).</p>
        ${field('targets.template', 'Target template', {list: 'templates', ph: '(none: kinds only)'})}
        ${points('targets.positions', 'Target positions')}
        <label class="field">Kinds (one a line: model = how many)<textarea rows="2" data-kinds>${esc(kinds)}</textarea></label>
        <label class="field">Blip <select data-p="blip"><option value="">car</option>${(st.data.blips || []).map((b) =>
          `<option${d.blip === b ? ' selected' : ''}>${b}</option>`).join('')}</select></label>`;
    }
    if (t === 'deliver') {
      return spot('to', 'Destination') + field('radius', 'Destination radius (m)', {num: true, ph: '5'})
        + spot('object', 'Object to deliver (empty: the starter vehicle)', true, true)
        + check('get_out', 'The player must get out at the destination');
    }
    if (t === 'homerun') {
      const a = d.area;
      return spot('to', 'Measured from (empty: where the thing starts)', false, true)
        + spot('object', 'The thing measured (empty: the starter prop)', true, true)
        + check('closest', 'Closest wins (instead of farthest)')
        + `<div class="ms-obj"><div class="field"><b>Area</b> <span class="hint">${a ? esc(xyz(a.position)) : 'none: anywhere'}</span></div>
          ${a ? field('area.radius', 'Radius (m)', {num: true}) : ''}
          <div class="buttons"><button data-here="area">Set here</button>${a ? '<button data-clear="area">Clear</button>' : ''}</div></div>`;
    }
    if (t === 'taxi') {
      return (d.districts || []).map((x, i) => `<div class="ms-obj"><div class="field"><b>District ${i + 1}</b>
          <button data-dist-del="${i}">Remove</button></div>
        ${field(`districts.${i}.name`, 'Name', {ph: 'shown as a fare\'s destination'})}
        <div class="field">Centre <span class="hint">${esc(xyz(x.centre))}</span> <button data-centre="${i}">Set here</button></div>
        ${field(`districts.${i}.radius`, 'Radius (m)', {num: true, ph: '250'})}
        ${points(`districts.${i}.fares`, 'Fares', 'where riders wait')}
        ${points(`districts.${i}.destinations`, 'Destinations', 'where riders go')}
        ${lines(`districts.${i}.riders`, 'Riders (templates)', '(the default civilians)')}</div>`).join('')
        + `<div class="buttons"><button data-dist-add>+ District</button></div>`
        + field('max_fares', 'Fares to finish', {num: true, ph: '7'}) + field('fare_distance', 'Fare distance (m)', {num: true, ph: '350'})
        + field('pay_per_metre', 'Pay per metre ($)', {num: true, ph: '15'}) + field('metres_per_second', 'Allowed speed (m/s)', {num: true, ph: '13'})
        + field('top_speed', 'Top speed', {num: true, ph: '40'});
    }
    return '';
  }

  function draw() {
    if (box.hidden) return;
    const d = st.data;
    let h = `<div class="panel-head"><h2>Side contracts</h2><button id="ch-close">Close</button></div>`;
    if (!d) { box.innerHTML = h + '<p class="hint">Loading...</p>'; bind(); return; }
    if (!d.new) {
      box.innerHTML = h + '<p class="hint">Side contracts (retail\'s challenges, the $ icons) are for a mod\'s new map.</p>';
      bind();
      return;
    }
    h += `<label class="field">Side contract <select id="ch-list"><option value="">(choose, or make a new one)</option>${
      d.challenges.map((c) => `<option value="${esc(c.id)}"${c.id === st.id ? ' selected' : ''}>${esc(c.doc.title || c.id)} (${esc(c.doc.type)})</option>`).join('')}</select></label>
      <div class="buttons"><select id="ch-new-type">${d.types.map((t) => `<option>${t}</option>`).join('')}</select>
        <button id="ch-new">New</button></div>`;
    const c = st.doc;
    if (c) {
      const gen = (d.generated || []).includes(st.id);
      const rw = c.reward;
      h += `${gen ? '<p class="warn">This side contract is written by the mod\'s own tools: edits here are replaced the next time they run.</p>' : ''}
        ${st.isNew ? `<label class="field">Id (its file name) <input id="ch-id" value="${esc(st.id || '')}" placeholder="lower-case letters, digits and _"></label>`
          : `<p class="hint">challenges/${esc(st.id)}.json: ${esc(c.type)}. ${esc(TYPE_TEXT[c.type] || '')}</p>`}
        ${field('title', 'Title')}
        <label class="field">Description <textarea rows="3" data-p="description">${esc(c.description || '')}</textarea></label>
        ${lines('goals', 'Goals')}${lines('rules', 'Rules')}${lines('bonuses', 'Bonuses')}
        ${spot('starter', 'Starter (a vehicle is entered, a person talked to, a prop examined)', true)}
        ${field('time', c.type === 'homerun' ? 'Time to set up (s)' : 'Time (s)', {num: true, ph: '120'})}
        <div class="field">Reward <select id="ch-reward-kind"><option value="fixed"${typeof rw === 'object' ? '' : ' selected'}>fixed</option>
          <option value="level"${typeof rw === 'object' ? ' selected' : ''}>per level reached</option></select></div>
        ${typeof rw === 'object' ? field('reward.per_level', 'Per level ($)', {num: true, step: 1000}) + field('reward.max_level', 'Up to level', {num: true})
          : field('reward', 'Reward ($)', {num: true, step: 1000})}
        <label class="field" title="Per level: the ${c.type === 'homerun' ? 'distance (m)' : 'time (s)'} to beat">Levels <input data-p="levels" data-type="nums" value="${esc((c.levels || []).join(', '))}" placeholder="e.g. 300, 240, 200"></label>
        <div class="field" title="How each faction's mood changes when it's done (retail: around 5 to 20)">Mood on completion
          <div class="ms-mood">${['allies', 'china', 'mafia', 'sk'].map((f) => `<label>${f} <input type="number" step="5" data-p="faction.${f}" data-type="num" value="${esc((c.faction || {})[f] ?? '')}" placeholder="0"></label>`).join('')}</div></div>
        ${check('honor_attitude', 'Honours faction attitudes', 'Retail\'s honor_attitude: the factions\' moods count toward it')}
        <h3>${esc(c.type)}</h3>${typeFields(c.type)}
        <h3>Spawns</h3><p class="hint">Vehicles or people placed for it (an opponent, an object in the way).</p>
        ${(c.spawns || []).map((s, i) => spot(`spawns.${i}`, `Spawn ${i + 1}`, true) + `<div class="buttons"><button data-spawn-del="${i}">Remove spawn ${i + 1}</button></div>`).join('')}
        <div class="buttons"><button data-spawn-add>+ Spawn here</button></div>
        <div class="buttons sticky-save"><button id="ch-save" ${st.dirty ? '' : 'disabled'}>Save</button>
          ${st.isNew ? '' : '<button id="ch-delete">Delete</button>'}<span id="ch-note" class="hint"></span></div>`;
    }
    const scroll = box.scrollTop;
    box.innerHTML = h;
    box.scrollTop = scroll;
    bind();
  }

  function readInput(el) {
    if (el.dataset.p) {
      const t = el.dataset.type;
      let v = el.type === 'checkbox' ? el.checked : el.value;
      if (t === 'num') v = el.value === '' ? undefined : Number(el.value);
      else if (t === 'nums') v = el.value.trim() ? el.value.trim().split(/[\s,]+/).map(Number) : undefined;
      else if (t === 'lines') v = el.value.split('\n').map((x) => x.trim()).filter(Boolean);
      else if (t === 'bool') v = el.checked ? true : undefined;
      else if (el.tagName !== 'TEXTAREA') v = v.trim();
      setPath(el.dataset.p, v);
      if (el.dataset.p.startsWith('faction.') && st.doc.faction && !Object.keys(st.doc.faction).length) delete st.doc.faction;
      return true;
    }
    if (el.dataset.pt) {
      const p = parseXyz(el.value);
      if (!p) { status('A point is x, y, z', true); return false; }
      const [path, i] = [el.dataset.pt.replace(/\.\d+$/, ''), +el.dataset.pt.split('.').pop()];
      const list = getPath(path);
      if (list[i] && !Array.isArray(list[i])) list[i].position = p; else list[i] = p;
      return true;
    }
    if (el.dataset.kinds !== undefined) {
      const k = Object.fromEntries(el.value.split('\n').map((l) => l.split('=').map((x) => x.trim())).filter(([m, n]) => m && n).map(([m, n]) => [m, Number(n)]));
      if (Object.keys(k).length) st.doc.kinds = k; else delete st.doc.kinds;
      return true;
    }
    return false;
  }

  function newDoc(type) {
    const p = here();
    const doc = {map: st.map, type, title: '', description: '', goals: [], rules: [],
                 starter: {template: '', position: p, heading: 0}, reward: 10000, time: 120};
    if (type === 'race') doc.checkpoints = [];
    if (type === 'deliver') doc.to = {position: p};
    if (type === 'destroy') doc.targets = {template: '', positions: []};
    if (type === 'taxi') doc.districts = [];
    return doc;
  }

  function bind() {
    $('ch-close').onclick = () => show(false);
    if (!st.data || !st.data.new) return;
    $('ch-list').onchange = (e) => {
      if (st.dirty && !confirm('Leave this side contract without saving it?')) { e.target.value = st.id || ''; return; }
      choose(e.target.value);
    };
    $('ch-new').onclick = () => {
      st.isNew = true; st.id = ''; st.doc = newDoc($('ch-new-type').value); st.dirty = true; draw();
    };
    if (!st.doc) return;
    box.oninput = (e) => {
      if (e.target.id === 'ch-id') { st.id = e.target.value.trim().toLowerCase(); edited(); return; }
      if (e.target.dataset.pt) return;           // read on change (a half-typed point isn't one)
      if (readInput(e.target)) edited();
    };
    box.onchange = (e) => {
      if (e.target.id === 'ch-reward-kind') {
        st.doc.reward = e.target.value === 'level' ? {per_level: typeof st.doc.reward === 'number' ? st.doc.reward : 10000} : (st.doc.reward || {}).per_level || 0;
        edited(); draw(); return;
      }
      if (e.target.dataset.pt) { if (readInput(e.target)) { edited(); draw(); } return; }
      if (e.target.tagName === 'SELECT' && readInput(e.target)) edited();
    };
    box.onclick = (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      const ds = b.dataset;
      const at = here();
      let changed = true;
      if (ds.show) { lookAt(parseXyz(ds.show)); return; }
      if (ds.here) {
        const cur = getPath(ds.here);
        if (ds.here === 'area') st.doc.area = {...(st.doc.area || {radius: 50}), position: at};
        else setPath(ds.here, Array.isArray(cur) ? at : {...(cur || {}), position: at});   // [x, y, z] stays one
      } else if (ds.clear) setPath(ds.clear, undefined);
      else if (ds.ptAdd) setPath(ds.ptAdd, [...(getPath(ds.ptAdd) || []), at]);
      else if (ds.ptHere) { const path = ds.ptHere.replace(/\.\d+$/, ''), i = +ds.ptHere.split('.').pop(); const l = getPath(path); if (l[i] && !Array.isArray(l[i])) l[i].position = at; else l[i] = at; }
      else if (ds.ptDel) { const path = ds.ptDel.replace(/\.\d+$/, ''); getPath(path).splice(+ds.ptDel.split('.').pop(), 1); }
      else if (ds.spawnAdd !== undefined) st.doc.spawns = [...(st.doc.spawns || []), {template: '', position: at, heading: 0}];
      else if (ds.spawnDel) { st.doc.spawns.splice(+ds.spawnDel, 1); if (!st.doc.spawns.length) delete st.doc.spawns; }
      else if (ds.distAdd !== undefined) st.doc.districts = [...(st.doc.districts || []), {name: '', centre: at, radius: 250, fares: [], destinations: []}];
      else if (ds.distDel) st.doc.districts.splice(+ds.distDel, 1);
      else if (ds.centre) st.doc.districts[+ds.centre].centre = at;
      else changed = false;
      if (changed) { edited(); draw(); }
    };
    if ($('ch-save')) $('ch-save').onclick = save;
    if ($('ch-delete')) $('ch-delete').onclick = remove;
  }

  async function save() {
    const id = st.id;
    if (!/^[a-z0-9_]+$/.test(id || '')) return status('A side contract\'s id is lower-case letters, digits and _', true);
    if (st.isNew && st.data.challenges.some((c) => c.id === id)) return status(`There's already a side contract ${id}`, true);
    try {
      const r = await post('/api/challenges/save', {id, doc: st.doc});
      status(`Saved ${r.file}; the next build has it`);
      await load(id);
    } catch (e) { $('ch-note').textContent = e.message; status(`Not saved: ${e.message}`, true); }
  }
  async function remove() {
    if (!confirm(`Delete the side contract ${st.id}? (It goes to the mod's .trash folder.)`)) return;
    try {
      const r = await post('/api/challenges/delete', {id: st.id});
      status(`Moved ${r.moved} to ${r.trash}`);
      await load();
    } catch (e) { status(e.message, true); }
  }

  function show(on) {
    box.hidden = !on;
    $('challenges-mode').classList.toggle('on', on);
    if (on && (st.map !== mapName() || !st.data)) load().catch((e) => status(e.message, true));
    else if (on) draw();
  }
  $('challenges-mode').onclick = () => show(box.hidden);
  return {show, load, isDirty: () => st.dirty};
}
