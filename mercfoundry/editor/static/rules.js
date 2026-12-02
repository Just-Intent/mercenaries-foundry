// Map rules: a new map's own rules in maps/<map>.json (0.433): faction
// relations and moods while it's loaded, captives and fines, the ground's
// detail textures, its soundscapes, the game templates it spawns as its own
// (overrides), its template copies, and its own shop. Saved together, checked
// by the build's own code (content.check_map_rules).

const FACTIONS = ['allies', 'china', 'mafia', 'sk', 'nk', 'civ'];
const HQ = ['allies', 'china', 'mafia', 'sk'];
const KEYS = ['relations', 'own_moods', 'any_captive', 'collateral_fines', 'allied_fines', 'detail', 'ambience', 'ambience_default',
              'ambience_add', 'template_overrides', 'templates', 'use_copies', 'shop', 'shop_url'];
const SHOP_FIELDS = [
  ['id', 'Id', 'letters, digits and _'], ['from', 'Made from', 'a game shop item: template_support_...'],
  ['name', 'Name', ''], ['short', 'Short text', '(the name)'], ['long', 'Long text', '(the short text)'],
  ['price', 'Price ($)', ''], ['unlock', 'Unlocks', 'start, after <contract id>, intel <suit> <n>'],
  ['aircraft', 'Aircraft', 'an airstrike\'s or artillery\'s plane (template_...)'],
  ['helicopter', 'Helicopter', 'a drop\'s helicopter (template_...)'], ['load', 'Load', 'a drop\'s vehicle or crate, or self'],
  ['picture', 'Shop picture', 'a texture'], ['icon', 'Support icon', 'a texture'],
  ['category', 'Shop tab', 'Vehicle, Supply or Weapon (default: from\'s)']];

export function createRules(ctx) {
  const {$, status, post, mapName} = ctx;
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const st = {map: null, data: null, k: {}, dirty: false, filter: '', open: new Set()};
  const box = document.createElement('div');
  box.id = 'rules';
  box.hidden = true;
  $('panel').prepend(box);

  async function load() {
    st.map = mapName();
    const r = await fetch(`/api/maprules/${encodeURIComponent(st.map)}`);
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || r.statusText);
    st.data = d;
    st.k = JSON.parse(JSON.stringify(d.keys || {}));
    st.dirty = false;
    draw();
  }
  function edited() { st.dirty = true; const b = $('rules-save'); if (b) b.disabled = false; }

  // "Property = value" lines <-> {property: value} (the game's properties are text)
  const propsText = (o) => Object.entries(o || {}).map(([k, v]) => `${k} = ${v}`).join('\n');
  const propsOf = (text) => Object.fromEntries(String(text).split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
    const i = l.indexOf('=');
    return i < 0 ? [l, ''] : [l.slice(0, i).trim(), l.slice(i + 1).trim()];
  }).filter(([k]) => k));
  function setPath(path, v) {
    const parts = path.split('.');
    let o = st.k;
    for (const p of parts.slice(0, -1)) {
      if (o[p] === undefined || o[p] === null) o[p] = /^\d+$/.test(p) ? [] : {};
      o = o[p];
    }
    const last = parts[parts.length - 1];
    if (v === undefined || v === '') delete o[last]; else o[last] = v;
  }
  const getPath = (path) => path.split('.').reduce((o, p) => (o == null ? undefined : o[p]), st.k);
  function renameKey(obj, from, to) {
    if (!obj || from === to || !to) return obj;
    return Object.fromEntries(Object.entries(obj).map(([k, v]) => [k === from ? to : k, v]));
  }

  const moodSelect = (path, v, blank) => `<select data-p="${esc(path)}">${blank ? `<option value="">${esc(blank)}</option>` : ''}${
    [...(st.data.moods || []), ...(typeof v === 'number' ? [v] : [])].map((m) => `<option value="${esc(m)}"${String(v) === String(m) ? ' selected' : ''}>${esc(m)}</option>`).join('')}</select>`;
  const field = (path, label, v, ph, attrs = '') => `<label class="field">${esc(label)} <input data-p="${esc(path)}" value="${esc(v ?? '')}" placeholder="${esc(ph || '')}" ${attrs}></label>`;
  const det = (id, summary, body) => `<details data-open="${esc(id)}"${st.open.has(id) ? ' open' : ''}><summary>${summary}</summary>${body}</details>`;

  function draw() {
    if (box.hidden) return;
    const d = st.data;
    let h = `<div class="panel-head"><h2>Map rules</h2><button id="rules-close">Close</button></div>`;
    if (!d) { box.innerHTML = h + '<p class="hint">Loading...</p>'; bindClose(); return; }
    if (!d.new) {
      box.innerHTML = h + '<p class="hint">Map rules are for a mod\'s new map; the game\'s maps keep the game\'s.</p>';
      bindClose();
      return;
    }
    const k = st.k, gen = d.generated || [];
    const genNote = (key) => gen.includes(key) ? `<p class="warn">"${key}" is written by this mod's own tools: edits here are replaced the next time they run.</p>` : '';
    // factions
    const rel = k.relations || {};
    const om = k.own_moods;
    h += det('factions', 'Factions', `
      <p class="hint">How the factions feel about each other while this map is loaded (the game's maps put theirs back). Empty: as the game has it.</p>
      <table class="rules-grid"><tr><th></th>${FACTIONS.map((f) => `<th title="to ${f}">${f}</th>`).join('')}</tr>
        ${FACTIONS.map((a) => `<tr><th>${a}</th>${FACTIONS.map((b) => a === b ? '<td></td>'
          : `<td>${moodSelect(`relations.${a}.${b}`, (rel[a] || {})[b], '-')}</td>`).join('')}</tr>`).join('')}</table>
      <label class="field" title="Off: the player's standing with each faction is the game's. On: this map keeps its own, starting as the game's (or as set here)">Own moods
        <select id="rules-own"><option value="off"${om == null || om === false ? ' selected' : ''}>off: the game's</option>
          <option value="game"${om === true ? ' selected' : ''}>its own, starting as the game's</option>
          <option value="set"${om && typeof om === 'object' ? ' selected' : ''}>its own, starting as set</option></select></label>
      ${om && typeof om === 'object' ? HQ.map((f) => `<label class="field">${f} ${moodSelect(`own_moods.${f}`, om[f], '(the game\'s)')}</label>`).join('') : ''}
      <label class="field" title="While it's loaded, anyone subdued counts as a captive (not only the Deck's)"><input type="checkbox" data-p="any_captive" data-type="bool"${k.any_captive ? ' checked' : ''}> Anyone subdued is a captive</label>
      <label class="field" title="Off: no fine for a death the player causes on this map"><input type="checkbox" data-p="collateral_fines" data-type="bool"${k.collateral_fines === false ? '' : ' checked'}> Collateral damage fines</label>
      <label class="field" title="Off: killing the Allies costs no money on this map (moods, relations and bounties stay; needs Foundry Console)"><input type="checkbox" data-p="allied_fines" data-type="bool"${k.allied_fines === false ? '' : ' checked'}> Allied casualty fines</label>`);
    // ground detail
    const detail = Object.entries(k.detail || {});
    h += det('detail', 'Ground detail', `
      <p class="hint">The detail texture a ground layer (slots 0-15) or decal (16-31) draws close up. Unset: from its texture's name.</p>
      ${detail.map(([slot, t], i) => `<div class="field" data-detail="${i}">Slot <input type="number" min="0" max="31" data-dslot value="${esc(slot)}" style="width:4em">
        <select data-dtype>${(d.detail_types || []).map((n) => `<option${n === t ? ' selected' : ''}>${n}</option>`).join('')}</select>
        <button data-act="detail-remove" data-i="${i}">&times;</button></div>`).join('') || '<p class="hint">None set.</p>'}
      <div class="buttons"><button data-act="detail-add">+ Slot</button></div>`);
    // ambience
    const scapes = Object.entries(k.ambience_add || {});
    h += det('ambience', 'Soundscapes', `
      <p class="hint">The ambient sound by area: a game map's soundscapes to start from, the map's own, and the default where no zone says otherwise.</p>
      ${field('ambience', 'Start from the soundscapes of', k.ambience, '(none) sw, nw or cddn', 'list="rules-amb-maps"')}
      <datalist id="rules-amb-maps"><option value="sw"><option value="nw"><option value="cddn"></datalist>
      ${field('ambience_default', 'Default soundscape', k.ambience_default, '(the map\'s)', 'list="rules-scapes"')}
      <datalist id="rules-scapes">${scapes.map(([n]) => `<option value="${esc(n)}">`).join('')}</datalist>
      ${scapes.map(([n, lines]) => `<div class="ms-obj"><div class="field">Soundscape <input data-rename="ambience_add" data-old="${esc(n)}" value="${esc(n)}">
          <button data-act="scape-remove" data-name="${esc(n)}">&times;</button></div>
        ${(d.ambience_types || []).map((t) => field(`ambience_add.${n}.${t}`, t.replace('TYPE_', '').toLowerCase().replace(/_/g, ' '), lines[t], t === 'TYPE_NORMAL' ? 'bank.cue (needed)' : '(normal\'s)')).join('')}
        <label class="field" title="Three numbers">Thresholds <input data-p="ambience_add.${esc(n)}.thresholds" data-type="nums" value="${esc((lines.thresholds || []).join(' '))}" placeholder="0.3 0.3 0.4"></label></div>`).join('')}
      <div class="buttons"><button data-act="scape-add">+ Soundscape</button></div>`);
    // template overrides
    const over = Object.entries(k.template_overrides || {});
    h += det('overrides', 'Game templates spawned as the map\'s own', `${genNote('template_overrides')}
      <p class="hint">What the game spawns by name (the extraction helicopter, support aircraft, the shop's deliveries) spawns as this map's own while it's loaded: another template, or the game's with properties changed.</p>
      ${over.map(([t, spec]) => `<div class="ms-obj"><div class="field">Game template <input data-rename="template_overrides" data-old="${esc(t)}" value="${esc(t)}" list="templates">
          <button data-act="over-remove" data-name="${esc(t)}">&times;</button></div>
        <label class="field">As <select data-act-change="over-kind" data-name="${esc(t)}"><option value="name"${typeof spec === 'string' ? ' selected' : ''}>another template</option>
          <option value="set"${typeof spec === 'object' ? ' selected' : ''}>itself, with properties</option></select></label>
        ${typeof spec === 'string' ? field(`template_overrides.${t}`, 'Template', spec, 'template_...', 'list="templates"')
          : `<label class="field">Properties (one a line: Property = value)<textarea rows="3" data-props="template_overrides.${esc(t)}">${esc(propsText(spec))}</textarea></label>`}</div>`).join('')
        || '<p class="hint">None.</p>'}
      <div class="buttons"><button data-act="over-add">+ Override</button></div>`);
    // template copies
    const tl = (k.templates || []).map((t, i) => [t, i]).filter(([t]) => !st.filter
      || JSON.stringify(t).toLowerCase().includes(st.filter.toLowerCase()));
    h += det('templates', `Template copies (${(k.templates || []).length})`, `${genNote('templates')}
      <p class="hint">Copies of game templates under a name of their own, with properties of their own (GeometryFile: the model it draws), loaded with this map: its own vehicles, characters, weapons.</p>
      <label class="field" title="0.441: the build swaps each game template this map's missions, encounters and side contracts name for its copy named template_${esc(st.map || '<map>')}_<rest> (template_nk_soldier becomes template_${esc(st.map || '<map>')}_nk_soldier); the files keep the game's names${k.use_copies && typeof k.use_copies === 'object' ? '. This map lists its own pairs: edit them in the json' : ''}"><input type="checkbox" data-p="use_copies" data-type="bool"${k.use_copies ? ' checked' : ''}> Missions, encounters and side contracts use these copies</label>
      <label class="field">Find <input id="rules-tfilter" type="search" value="${esc(st.filter)}" placeholder="name, model, property"></label>
      ${tl.slice(0, 60).map(([t, i]) => typeof t === 'string' ? `<div class="field">${esc(t)} (as it is) <button data-act="tmpl-remove" data-i="${i}">&times;</button></div>`
        : det(`t${i}`, `${esc(t.as || t.template)} <span class="hint">from ${esc(t.template)}</span>`, `
          ${field(`templates.${i}.template`, 'Copy of', t.template, 'template_...', 'list="templates"')}
          ${field(`templates.${i}.as`, 'Named', t.as, 'template_... (empty: the game\'s name)')}
          <label class="field">Properties (one a line: Property = value)<textarea rows="${Math.min(10, Object.keys(t.set || {}).length + 1)}" data-props="templates.${i}.set">${esc(propsText(t.set))}</textarea></label>
          <div class="buttons"><button data-act="tmpl-dup" data-i="${i}">Duplicate</button><button data-act="tmpl-remove" data-i="${i}">Remove</button></div>`)).join('')}
      ${tl.length > 60 ? `<p class="hint">${tl.length - 60} more: narrow it with Find.</p>` : ''}
      <div class="buttons"><button data-act="tmpl-add">+ Template copy</button></div>`);
    // shop
    const shop = k.shop || {};
    const open = shop.open === undefined ? false : shop.open;
    h += det('shop', 'Shop', `
      <p class="hint">The map's own store in the PDA shop, sold only here; each item is made from one of the game's.</p>
      <label class="field">Open <select id="rules-shop-open"><option value="false"${open === false ? ' selected' : ''}>as the game's lock (retail's first Mafia contract)</option>
        <option value="true"${open === true ? ' selected' : ''}>open whatever the game's lock</option>
        <option value="rule"${typeof open === 'string' ? ' selected' : ''}>once a rule is met</option></select></label>
      ${typeof open === 'string' ? field('shop.open', 'Rule', open, 'after <contract id>, intel <suit> <n>, start') : ''}
      ${open !== false ? `<label class="field">Shop faction's mood <select data-p="shop.mood"><option value="">(${open === true ? 'ignored' : 'as the game: a hostile one closes it'})</option>
        <option value="game"${shop.mood === 'game' ? ' selected' : ''}>as the game: a hostile one closes it</option>
        <option value="ignore"${shop.mood === 'ignore' ? ' selected' : ''}>ignored</option></select></label>` : ''}
      ${field('shop_url', 'Address bar', k.shop_url, 'www.menace.ru/%s (at most 23 characters, one %s)')}
      ${(shop.items || []).map((it, i) => det(`s${i}`, `${esc(it.name || it.id || 'item')} <span class="hint">$${esc(it.price ?? '')}</span>`,
        SHOP_FIELDS.map(([f, label, ph]) => f === 'long'
          ? `<label class="field">${label}<textarea rows="2" data-p="shop.items.${i}.long">${esc(it.long || '')}</textarea></label>`
          : field(`shop.items.${i}.${f}`, label, it[f], ph, f === 'price' ? 'type="number" min="0" step="1000" data-type="num"' : '')).join('')
        + `<div class="buttons"><button data-act="shop-remove" data-i="${i}">Remove</button></div>`)).join('')}
      <div class="buttons"><button data-act="shop-add">+ Shop item</button></div>`);
    h += `<div class="buttons sticky-save"><button id="rules-save" ${st.dirty ? '' : 'disabled'}>Save map rules</button>
      <span id="rules-note" class="hint"></span></div>`;
    const scroll = box.scrollTop;
    box.innerHTML = h;
    box.scrollTop = scroll;
    bind();
  }

  function bindClose() { $('rules-close').onclick = () => show(false); }

  function readInput(el) {
    if (el.dataset.p) {
      const t = el.dataset.type;
      let v = el.type === 'checkbox' ? el.checked : el.value;
      if (t === 'num') v = el.value === '' ? undefined : Number(el.value);
      else if (t === 'nums') v = el.value.trim() ? el.value.trim().split(/[\s,]+/).map(Number) : undefined;
      else if (el.tagName === 'SELECT' && /^-?\d+$/.test(v)) v = Number(v);      // a mood given as a number
      else if (typeof v === 'string' && el.tagName !== 'TEXTAREA') v = v.trim();
      if (t === 'bool' && (el.dataset.p === 'collateral_fines' || el.dataset.p === 'allied_fines')) v = el.checked ? undefined : false;
      else if (t === 'bool') v = el.checked ? true : undefined;
      setPath(el.dataset.p, v);
    } else if (el.dataset.props) {
      setPath(el.dataset.props, propsOf(el.value));
    } else if (el.dataset.dslot !== undefined || el.dataset.dtype !== undefined) {
      const rows = [...box.querySelectorAll('[data-detail]')];
      st.k.detail = Object.fromEntries(rows.map((r) => [r.querySelector('[data-dslot]').value, r.querySelector('[data-dtype]').value]));
    } else return false;
    return true;
  }

  function bind() {
    bindClose();
    box.querySelectorAll('details[data-open]').forEach((x) => x.ontoggle = () => {
      if (x.open) st.open.add(x.dataset.open); else st.open.delete(x.dataset.open);
    });
    box.oninput = (e) => {
      if (e.target.id === 'rules-tfilter') return;
      if (readInput(e.target)) edited();
    };
    box.onchange = (e) => {
      const el = e.target;
      if (el.id === 'rules-tfilter') { st.filter = el.value; draw(); return; }
      if (el.dataset.rename) {
        const key = el.dataset.rename, to = el.value.trim();
        if (to && !(to in (st.k[key] || {}))) { st.k[key] = renameKey(st.k[key], el.dataset.old, to); edited(); }
        draw();
        return;
      }
      if (el.id === 'rules-own') {
        st.k.own_moods = el.value === 'off' ? undefined : el.value === 'game' ? true : (typeof st.k.own_moods === 'object' ? st.k.own_moods : {});
        edited(); draw();
        return;
      }
      if (el.id === 'rules-shop-open') {
        st.k.shop = st.k.shop || {items: []};
        if (el.value === 'false') { delete st.k.shop.open; delete st.k.shop.mood; } else st.k.shop.open = el.value === 'true' ? true : 'start';
        edited(); draw();
        return;
      }
      if (el.dataset.actChange === 'over-kind') {
        const n = el.dataset.name;
        st.k.template_overrides[n] = el.value === 'name' ? '' : {};
        edited(); draw();
        return;
      }
      if (readInput(el)) edited();
    };
    box.querySelectorAll('[data-act]').forEach((b) => b.onclick = () => {
      const a = b.dataset.act, i = +b.dataset.i, n = b.dataset.name, k = st.k;
      if (a === 'detail-add') { k.detail = {...(k.detail || {}), [String([...Array(32).keys()].find((s) => !(String(s) in (k.detail || {}))))]: 'grass'}; st.open.add('detail'); }
      if (a === 'detail-remove') { const e = Object.entries(k.detail || {}); e.splice(i, 1); k.detail = Object.fromEntries(e); }
      if (a === 'scape-add') { let m = 'scape1'; for (let j = 1; (k.ambience_add || {})[m]; j++) m = `scape${j}`; k.ambience_add = {...(k.ambience_add || {}), [m]: {TYPE_NORMAL: ''}}; st.open.add('ambience'); }
      if (a === 'scape-remove') delete k.ambience_add[n];
      if (a === 'over-add') { k.template_overrides = {...(k.template_overrides || {}), template_: ''}; st.open.add('overrides'); }
      if (a === 'over-remove') delete k.template_overrides[n];
      if (a === 'tmpl-add') { k.templates = [...(k.templates || []), {template: '', as: '', set: {}}]; st.open.add('templates'); st.open.add(`t${k.templates.length - 1}`); st.filter = ''; }
      if (a === 'tmpl-dup') { const c = JSON.parse(JSON.stringify(k.templates[i])); c.as = `${c.as || c.template}_copy`; k.templates.splice(i + 1, 0, c); st.open.add(`t${i + 1}`); }
      if (a === 'tmpl-remove') k.templates.splice(i, 1);
      if (a === 'shop-add') { k.shop = k.shop || {}; k.shop.items = [...(k.shop.items || []), {id: '', from: '', name: '', price: 0}]; st.open.add('shop'); st.open.add(`s${k.shop.items.length - 1}`); }
      if (a === 'shop-remove') k.shop.items.splice(i, 1);
      edited(); draw();
    });
    $('rules-save').onclick = save;
  }

  // empty rows and sections dropped; null removes a key from the file
  function cleaned() {
    const k = JSON.parse(JSON.stringify(st.k));
    if (k.relations) {
      for (const f of Object.keys(k.relations)) if (!Object.keys(k.relations[f] || {}).length) delete k.relations[f];
    }
    if (k.own_moods && typeof k.own_moods === 'object' && !Object.keys(k.own_moods).length) k.own_moods = true;
    if (k.template_overrides) for (const [t, v] of Object.entries(k.template_overrides)) if (!v || (typeof v === 'object' && !Object.keys(v).length)) delete k.template_overrides[t];
    if (k.templates) k.templates = k.templates.filter((t) => typeof t === 'string' || t.template).map((t) => {
      if (typeof t === 'string') return t;
      const o = {template: t.template};
      if (t.as) o.as = t.as;
      if (t.set) o.set = t.set;
      return {...t, ...o, ...(t.as ? {} : {as: undefined})};
    });
    if (k.shop) {
      k.shop.items = (k.shop.items || []).filter((it) => it.id || it.from || it.name);
      if (!k.shop.items.length && k.shop.open === undefined) k.shop = null;
    }
    return Object.fromEntries(KEYS.map((key) => [key, k[key] === undefined || k[key] === '' ? null : k[key]]));
  }

  async function save() {
    try {
      const r = await post('/api/maprules/save', {map: st.map, changes: cleaned()});
      status(`Saved the map rules to ${r.file}`);
      await load();
    } catch (e) { $('rules-note').textContent = e.message; status(`Not saved: ${e.message}`, true); }
  }

  function show(on) {
    box.hidden = !on;
    $('rules-mode').classList.toggle('on', on);
    if (on && (st.map !== mapName() || !st.data)) load().catch((e) => status(e.message, true));
    else if (on) draw();
  }
  $('rules-mode').onclick = () => show(box.hidden);
  return {show, load, isDirty: () => st.dirty};
}
