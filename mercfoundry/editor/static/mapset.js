// New maps: make one (a copy of a game map, blank by default), and a new
// map's settings: where the player arrives, a message on arrival, and which
// of the mod's layers on it load with it (its master script loads them).

export function createMapSettings(ctx) {
  const {$, status, post, viewCentre, switchToMap, reloadMarks, remember} = ctx;
  const st = {map: null, data: null};
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));

  // Undo: the Map panel saves straight away, so a step puts the files back
  // as they were (posting the settings or the pilot again).
  const settingsOf = (d) => ({
    start: d.start && d.start.position ? {position: d.start.position, heading: d.start.heading ?? 0} : null,
    message: d.message || '', weather: d.weather || '',
    layers: Object.fromEntries((d.layers || []).map((l) => [l.name, !!l.loads])),
    return: d.return && d.return.position ? d.return : null,
    scripts: d.scripts || [], travel: (d.travel || []).map((t) => ({prompt: t.prompt || '', question: t.question || ''})),
    tunnels: d.tunnels || []});
  const clone = (x) => JSON.parse(JSON.stringify(x ?? null));
  const xyz = (p) => (p || []).map((v) => Math.round(v * 100) / 100).join(', ');
  const parseXyz = (raw, what) => {
    const s = String(raw || '').trim();
    if (!s) return null;
    const nums = s.split(/[\s,]+/).map(Number);
    if (nums.length !== 3 || nums.some((n) => !Number.isFinite(n))) throw new Error(`${what} is x, y, z`);
    return nums;
  };

  // A new map's tunnels: two ends each, the player uses one and comes out of
  // the other (missions.tunnels). Edited in st.tunnels, saved with the rest.
  function drawTunnels() {
    const box = $('mapset-tunnels');
    if (!box) return;
    box.innerHTML = (st.tunnels || []).map((t, i) => `
      <div class="ms-obj"><div class="field"><b>Tunnel ${i + 1}</b> <button data-tunnel-remove="${i}">Remove</button></div>
        <label class="field">Name <input data-t="${i}" data-k="name" value="${esc(t.name || '')}" placeholder="letters, digits and _"></label>
        <label class="field">Title <input data-t="${i}" data-k="title" value="${esc(t.title || '')}" placeholder="Tunnel"></label>
        <label class="field" title="Neither end is offered or marked until this contract is done">Opens after <input data-t="${i}" data-k="after" value="${esc(t.after || '')}" placeholder="(open from the start) a contract id"></label>
        <label class="field" title="The travel pilots' marker (GPS, PDA map, world) at both ends once open"><input type="checkbox" data-t="${i}" data-k="marker"${t.marker === false ? '' : ' checked'}> Marked</label>
        ${(t.ends || []).map((e, j) => `
          <div class="field"><b>End ${j + 1}</b></div>
          <label class="field">Position <input data-t="${i}" data-e="${j}" data-k="position" value="${esc(xyz(e.position))}" placeholder="x, y, z"></label>
          <div class="buttons"><button data-tunnel-here="${i}:${j}:position" title="The ground at the middle of the view">Set here</button>
            <button data-tunnel-here="${i}:${j}:arrive" title="Where the player comes out at this end: the middle of the view">Come out here</button></div>
          <label class="field">Heading <input type="number" step="5" data-t="${i}" data-e="${j}" data-k="heading" value="${esc(e.heading ?? 0)}"></label>
          <label class="field" title="Where the player comes out at this end (empty: 2 m out of its mouth along its heading)">Come out at <input data-t="${i}" data-e="${j}" data-k="arrive" value="${esc(xyz(e.arrive))}" placeholder="(2 m out along its heading)"></label>
          <label class="field">Prompt <input data-t="${i}" data-e="${j}" data-k="prompt" value="${esc(e.prompt || '')}" placeholder="Go through the tunnel"></label>
          <label class="field">Question <input data-t="${i}" data-e="${j}" data-k="question" value="${esc(e.question || '')}" placeholder="Go through the tunnel?"></label>`).join('')}
      </div>`).join('') || '<p class="hint">No tunnels.</p>';
  }
  function readTunnel(el) {
    const t = st.tunnels[+el.dataset.t];
    if (!t) return;
    const target = el.dataset.e !== undefined ? t.ends[+el.dataset.e] : t;
    const k = el.dataset.k;
    if (el.type === 'checkbox') target[k] = el.checked;
    else if (k === 'position' || k === 'arrive') {
      try { target[k] = parseXyz(el.value, k === 'position' ? 'A tunnel end' : 'Where the player comes out'); }
      catch (err) { status(err.message, true); }
    } else if (k === 'heading') target[k] = Number(el.value) || 0;
    else target[k] = el.value.trim();
  }
  async function apply(map, url, body, done) {
    try {
      const out = await post(url, body);
      if (st.map === map) { st.data = {...out, game_maps: st.data.game_maps}; draw(); }
      reloadMarks();
      if (done) status(done);
    } catch (err) { status(err.message, true); }
  }
  const putSettings = (map, doc) => apply(map, '/api/maps/save', {map, doc});
  const samePos = (a, b) => !!a && !!b && a.length === b.length && a.every((v, i) => Math.abs(v - b[i]) < 0.01);
  async function addPilot(map, to, position, heading) {
    await apply(map, '/api/maps/travel', {op: 'add', to, on: map, position, heading});
  }
  async function removePilot(map, to, position) {
    // find it by where it stands: indices move as pilots come and go
    let d = st.data;
    if (st.map !== map) d = await (await fetch(`/api/mapsettings/${map}`)).json();
    const p = (d.pilots || []).find((q) => q.to === to && samePos(q.position, position));
    if (!p) return status(`No pilot to ${to} there any more`, true);
    await apply(map, '/api/maps/travel', {op: 'remove', to, index: p.index, on: map});
  }

  // 0.435: the mod's layers on this map and their options (any map)
  const LOAD_KINDS = 'model, animtable, texture...';
  function layerOptions() {
    const ls = st.layers || [];
    if (!ls.length) return '';
    return `<h3>Layer options</h3>
      <p class="hint">The mod's layers on this map. On a new map a contract can bring a layer in ("opens after") or take it
        away ("gone after": an outpost that changes hands).</p>
      ${ls.map((l, i) => `<details class="mapset-layer" data-li="${i}"${st.openLayer === l.name ? ' open' : ''}><summary>${esc(l.name)}
          <span class="hint">${l.objects} objects, ${l.encounters} encounters${l.mission ? ', a mission\'s' : ''}${l.after ? `, after ${esc(l.after)}` : ''}${l.until ? `, until ${esc(l.until)}` : ''}</span></summary>
        <label class="field" title="Loaded only once this contract is done (a new map's layer)">Opens after <input data-lo="after" value="${esc(l.after || '')}" placeholder="(from the start) a contract id"></label>
        <label class="field" title="Its named objects are removed once this contract is done (a new map's layer)">Gone after <input data-lo="until" value="${esc(l.until || '')}" placeholder="(never) a contract id"></label>
        <label class="field">Note <input data-lo="note" value="${esc(l.note || '')}" placeholder="(for you: what it is, what made it)"></label>
        <label class="field" title="Its objects are written without names, as retail's scenery is: the game's named-object table holds 2048"><input type="checkbox" data-lo="unnamed"${l.unnamed ? ' checked' : ''}> Objects without names</label>
        <label class="field" title="Off: the objects it copies don't bring their source layers' load lists (each draws its own model)"><input type="checkbox" data-lo="copy_loads"${l.copy_loads === false ? '' : ' checked'}> Copy the sources' load lists</label>
        <label class="field" title="What else loads with it, one kind a line: kind: name, name (${LOAD_KINDS})">Also loads<textarea rows="2" data-lo="loads">${esc(Object.entries(l.loads || {}).map(([k, v]) => `${k}: ${v.join(', ')}`).join('\n'))}</textarea></label>
      </details>`).join('')}
      <div class="buttons"><button id="mapset-layers-save">Save layer options</button></div>`;
  }
  const loadsOf = (text) => Object.fromEntries(String(text).split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
    const i = l.indexOf(':');
    return [l.slice(0, i).trim(), l.slice(i + 1).split(',').map((x) => x.trim()).filter(Boolean)];
  }).filter(([k, v]) => k && v.length));
  function readLayers() {
    return Object.fromEntries([...$('mapset').querySelectorAll('.mapset-layer')].map((d) => {
      const l = st.layers[+d.dataset.li];
      const v = (k) => d.querySelector(`[data-lo="${k}"]`);
      const loads = loadsOf(v('loads').value);
      return [l.name, {after: v('after').value.trim() || null, until: v('until').value.trim() || null,
                       note: v('note').value.trim() || null, unnamed: v('unnamed').checked || null,
                       copy_loads: v('copy_loads').checked ? null : false, loads: Object.keys(loads).length ? loads : null}];
    }));
  }
  async function putLayers(map, layers) {
    try {
      const out = await post('/api/layers/save', {map, layers});
      if (st.map === map) { st.layers = out.layers; draw(); }
      status(`Saved ${map}'s layer options`);
    } catch (err) { status(err.message, true); }
  }

  async function load(map) {
    st.map = map;
    fetch(`/api/layers/${map}`).then((r) => r.json()).then((d) => {
      if (st.map === map) { st.layers = d.layers || []; draw(); }
    }).catch((e) => console.warn('layers:', e));
    try {
      const r = await fetch(`/api/mapsettings/${map}`);
      st.data = await r.json();
      if (!r.ok) throw new Error(st.data.error || r.statusText);
    } catch (e) {
      st.data = {new: false, game_maps: []};
      console.warn('map settings:', e);
    }
    draw();
    // the weather presets come on their own (they may wait for the map's ground)
    if (st.data.new) {
      try {
        const {presets} = await (await fetch(`/api/mappresets/${map}`)).json();
        if (st.map !== map || !st.data.new) return;
        st.data.presets = presets || [];
        const box = $('mapset-weather');
        if (box) {
          const keep = box.value;
          box.innerHTML = '<option value="">(none: whatever was on before)</option>' + [...new Set([...st.data.presets,
            ...(st.data.weather ? [st.data.weather] : [])])].map((n) => `<option value="${esc(n)}">${esc(n)}</option>`).join('');
          box.value = keep;
        }
      } catch (e) { console.warn('weather presets:', e); }
    }
  }

  function show(on) {
    $('mapset').hidden = !on;
    $('mapset-mode').classList.toggle('on', on);
    if (on) draw();
  }

  function draw() {
    const d = st.data;
    if (!d || $('mapset').hidden) return;
    $('mapset-map').textContent = st.map || '';
    const games = (d.game_maps || []).map((m) => `<option${m === 'blank' ? ' selected' : ''}>${esc(m)}</option>`).join('');
    const make = `
      <h3>New map</h3>
      <label class="field">Name <input id="mapset-name" placeholder="letters, digits and _"></label>
      <label class="field">Copy of <select id="mapset-from">${games}</select></label>
      <label class="field">Ground <select id="mapset-size">
        <option value="">as the map it copies (blank: 512 cells, 4 km)</option>
        <option value="256">flat, 256 cells a side (2 km)</option>
        <option value="512">flat, 512 cells a side (4 km)</option>
        <option value="1024">flat, 1024 cells a side (8 km; untried in game)</option></select></label>
      <p class="hint">blank is flat ground and next to nothing else: shape it in Terrain, set its sky in Sky.
        A copy is the same size as the map it copies.</p>
      <div class="buttons"><button id="mapset-make">Make the map</button></div>`;
    if (!d.new) {
      // a free-roam map: travel pilots standing here, to the mod's new maps
      let travel = '';
      if (d.free_roam && (d.new_maps || []).length) {
        const here = (d.pilots || []).map((p) => `
          <div class="field">To ${esc(p.to)} at ${esc((p.position || []).join(', '))}
            <button data-remove-pilot="${esc(p.to)}:${p.index}">Remove</button></div>`).join('')
          || '<p class="hint">None yet.</p>';
        travel = `
          <h3>Travel pilots here</h3>
          <p class="hint">A pilot you use to travel to one of the mod's new maps (a question, then the game
            saves and goes there, to the map's arrival point). Retail's quadrant pilot by default.</p>
          ${here}
          <label class="field">To <select id="mapset-pilot-to">${d.new_maps.map((m) => `<option>${esc(m)}</option>`).join('')}</select></label>
          <label class="field">Heading <input id="mapset-pilot-heading" type="number" step="1" value="0"></label>
          <div class="buttons"><button id="mapset-pilot-add" title="The ground at the middle of the view">Put a pilot at the middle of the view</button></div>`;
      }
      $('mapset-body').innerHTML = `<p class="hint">${esc(st.map)} is one of the game's maps.</p>${travel}${layerOptions()}${make}`;
      return;
    }
    const s = d.start || {};
    const back = d.return || {};
    const pos = s.position ? s.position.join(', ') : '';
    const layers = (d.layers || []).map((l) => `
      <label class="field"><input type="checkbox" data-layer="${esc(l.name)}"${l.loads ? ' checked' : ''}> ${esc(l.name)}</label>`).join('')
      || '<p class="hint">No layers on this map yet (objects you place here go in one, which loads with it).</p>';
    $('mapset-body').innerHTML = `
      <p class="hint">A copy of ${esc(d.from)} (maps/${esc(d.name)}.json). Enter it from Foundry Console with
        <code>Utility_ResetToBaseLayerOnly('${esc(d.name)}')</code>.</p>
      ${d.own_script ? `<p class="hint">scripts/${esc(d.name)}.lua is its master script, so these settings
        don't apply: load your layers and place the player in it.</p>` : ''}
      <h3>Arrival</h3>
      <label class="field">Position <input id="mapset-pos" value="${esc(pos)}" placeholder="x, y, z (empty: where the map puts you)"></label>
      <label class="field">Heading <input id="mapset-heading" type="number" step="1" value="${esc(s.heading ?? 0)}"></label>
      <div class="buttons"><button id="mapset-here" title="The ground at the middle of the view">Arrive at the middle of the view</button>
        <button id="mapset-clear">Clear</button></div>
      <label class="field">Message on arrival <input id="mapset-msg" value="${esc(d.message)}" placeholder="(none)"></label>
      <label class="field" title="Weather seems to carry over a map switch: this switches to a preset of your choosing on arrival (Mission_EnableAtmosphere)">Weather on arrival
        <select id="mapset-weather"><option value="">(none: whatever was on before)</option>${
          [...new Set([...(d.presets || []), ...(d.weather ? [d.weather] : [])])].map((n) => `<option value="${esc(n)}"${
            n === d.weather ? ' selected' : ''}>${esc(n)}</option>`).join('')}</select></label>
      <p class="hint">Presets from ${esc(d.name)}'s config and SW's, and the ones this mod adds in Sky.</p>
      <h3>Layers that load with it</h3>
      ${layers}
      <h3>Pilot back</h3>
      <p class="hint">A pilot on this map that takes the player back to free roam (beside the pilot that
        brought them, if there is one there). Put pilots that bring the player here on SW or NW (Map, there).</p>
      <label class="field">Position <input id="mapset-back-pos" value="${esc(back.position ? back.position.join(', ') : '')}" placeholder="x, y, z (empty: no pilot back)"></label>
      <label class="field">Heading <input id="mapset-back-heading" type="number" step="1" value="${esc(back.heading ?? 0)}"></label>
      <label class="field">Back to <select id="mapset-back-to">${['sw', 'nw'].map((m) => `<option${(back.to || 'sw') === m ? ' selected' : ''}>${m}</option>`).join('')}</select></label>
      <label class="field">Prompt <input id="mapset-back-prompt" value="${esc(back.prompt || '')}" placeholder="(the game's pilot prompt)"></label>
      <label class="field">Question <input id="mapset-back-question" value="${esc(back.question || '')}" placeholder="(the game's question)"></label>
      <div class="buttons"><button id="mapset-back-here" title="The ground at the middle of the view">Pilot at the middle of the view</button>
        <button id="mapset-back-clear">Clear</button></div>
      <h3>Pilots that bring the player here</h3>
      ${(d.travel || []).map((t, k) => `
        <div class="field">On ${esc(t.map || 'sw')} at ${esc(xyz(t.position))} (place or remove them on that map, in Map)</div>
        <label class="field">Prompt <input data-travel="${k}" data-k="prompt" value="${esc(t.prompt || '')}" placeholder="(the game's pilot prompt)"></label>
        <label class="field">Question <input data-travel="${k}" data-k="question" value="${esc(t.question || '')}" placeholder="(the game's question)"></label>`).join('')
        || '<p class="hint">None yet: open SW or NW and add one in Map.</p>'}
      <h3>Scripts</h3>
      <p class="hint">Scripts that run on this map besides its master script (scripts/*.lua: the mod's own, or a game script's name).</p>
      ${[...new Set([...(d.scripts || []), ...(d.mod_scripts || [])])].map((n) => `
        <label class="field"><input type="checkbox" data-script="${esc(n)}"${(d.scripts || []).includes(n) ? ' checked' : ''}> ${esc(n)}${
          (d.mod_scripts || []).includes(n) ? '' : ' <span class="hint">(not in this mod)</span>'}</label>`).join('')
        || '<p class="hint">The mod has no scripts yet.</p>'}
      <label class="field">Another (a game script) <input id="mapset-script-more" placeholder="script name"></label>
      <h3>Tunnels</h3>
      <p class="hint">Two-way travel on foot on this map: the player uses one end and comes out of the other.</p>
      <div id="mapset-tunnels"></div>
      <div class="buttons"><button id="mapset-tunnel-add" title="Both ends at the middle of the view: move them with Set here">+ Tunnel</button></div>
      <div class="buttons"><button id="mapset-save">Save map settings</button></div>
      <p class="hint">Saved straight away (Undo puts the settings back); the next game start (through the launcher) uses them.</p>
      ${layerOptions()}
      ${make}`;
    st.tunnels = clone(d.tunnels || []);
    drawTunnels();
  }
  $('mapset').addEventListener('input', (e) => { if (e.target.dataset.t !== undefined) readTunnel(e.target); });
  $('mapset').addEventListener('toggle', (e) => {          // (toggle doesn't bubble: caught on the way down)
    if (e.target.classList && e.target.classList.contains('mapset-layer') && e.target.open) st.openLayer = (st.layers[+e.target.dataset.li] || {}).name;
  }, true);
  $('mapset').addEventListener('change', (e) => { if (e.target.dataset.t !== undefined) readTunnel(e.target); });

  $('mapset').addEventListener('click', async (e) => {
    const id = e.target.id;
    if (id === 'mapset-here') {
      $('mapset-pos').value = viewCentre().map((v) => Math.round(v * 100) / 100).join(', ');
    }
    if (id === 'mapset-clear') $('mapset-pos').value = '';
    const here = () => viewCentre().map((v) => Math.round(v * 100) / 100);
    if (id === 'mapset-back-here') $('mapset-back-pos').value = here().join(', ');
    if (id === 'mapset-back-clear') $('mapset-back-pos').value = '';
    if (id === 'mapset-layers-save') {
      const map = st.map;
      const before = Object.fromEntries((st.layers || []).map((l) => [l.name, Object.fromEntries(
        ['after', 'until', 'note', 'unnamed', 'copy_loads', 'loads'].map((k) => [k, l[k] ?? null]))]));
      const after = readLayers();
      await putLayers(map, after);
      remember && remember(`Saved ${map}'s layer options`, () => putLayers(map, before), () => putLayers(map, after));
    }
    if (id === 'mapset-tunnel-add') {
      const p = here();
      st.tunnels.push({name: `tunnel${st.tunnels.length + 1}`, ends: [{position: p, heading: 0}, {position: [p[0] + 10, p[1], p[2]], heading: 0}]});
      drawTunnels();
    }
    if (e.target.dataset.tunnelRemove !== undefined) {
      st.tunnels.splice(+e.target.dataset.tunnelRemove, 1);
      drawTunnels();
    }
    if (e.target.dataset.tunnelHere) {
      const [i, j, k] = e.target.dataset.tunnelHere.split(':');
      st.tunnels[+i].ends[+j][k] = here();
      drawTunnels();
    }
    if (id === 'mapset-pilot-add') {
      const map = st.map, to = $('mapset-pilot-to').value, heading = Number($('mapset-pilot-heading').value) || 0;
      const before = (st.data.pilots || []).length;
      try {
        st.data = {...await post('/api/maps/travel', {op: 'add', to, on: map, position: here(), heading}),
                   game_maps: st.data.game_maps};
        draw();
        reloadMarks();
        status(`Added a pilot to ${to}; the next game start has it`);
        const p = (st.data.pilots || []).filter((q) => q.to === to).pop();
        if (p && (st.data.pilots || []).length > before) {
          remember && remember(`Added a pilot to ${to}`, () => removePilot(map, to, p.position),
                               () => addPilot(map, to, p.position, p.heading));
        }
      } catch (err) { status(err.message, true); }
    }
    if (e.target.dataset.removePilot) {
      const [to, index] = e.target.dataset.removePilot.split(':');
      const map = st.map, gone = (st.data.pilots || []).find((q) => q.to === to && q.index === Number(index));
      try {
        st.data = {...await post('/api/maps/travel', {op: 'remove', to, index: Number(index), on: st.map}),
                   game_maps: st.data.game_maps};
        draw();
        reloadMarks();
        status(`Removed the pilot to ${to}`);
        if (gone) {
          remember && remember(`Removed the pilot to ${to}`, () => addPilot(map, to, gone.position, gone.heading),
                               () => removePilot(map, to, gone.position));
        }
      } catch (err) { status(err.message, true); }
    }
    if (id === 'mapset-save') {
      const raw = $('mapset-pos').value.trim();
      const nums = raw ? raw.split(/[\s,]+/).map(Number) : [];
      if (raw && (nums.length !== 3 || nums.some((n) => !Number.isFinite(n)))) return status('Position is x, y, z', true);
      const layers = {};
      for (const box of $('mapset').querySelectorAll('[data-layer]')) layers[box.dataset.layer] = box.checked;
      const rawBack = $('mapset-back-pos').value.trim();
      const backNums = rawBack ? rawBack.split(/[\s,]+/).map(Number) : [];
      if (rawBack && (backNums.length !== 3 || backNums.some((n) => !Number.isFinite(n)))) return status('The position of the pilot back is x, y, z', true);
      const map = st.map, before = settingsOf(st.data);
      const scripts = [...$('mapset').querySelectorAll('[data-script]')].filter((b) => b.checked).map((b) => b.dataset.script);
      const more = $('mapset-script-more').value.trim();
      if (more) scripts.push(more);
      const travel = (st.data.travel || []).map((_, k) => Object.fromEntries(['prompt', 'question'].map((f) => {
        const el = $('mapset').querySelector(`[data-travel="${k}"][data-k="${f}"]`);
        return [f, el ? el.value.trim() : ''];
      })));
      try {
        st.data = {...await post('/api/maps/save', {map, doc: {
          start: nums.length ? {position: nums, heading: Number($('mapset-heading').value) || 0} : null,
          message: $('mapset-msg').value, weather: $('mapset-weather').value, layers,
          return: backNums.length ? {position: backNums, heading: Number($('mapset-back-heading').value) || 0,
                                     to: $('mapset-back-to').value, prompt: $('mapset-back-prompt').value.trim(),
                                     question: $('mapset-back-question').value.trim()} : null,
          scripts, travel, tunnels: st.tunnels}}), game_maps: st.data.game_maps};
        draw();
        reloadMarks();
        status(`Saved ${map}'s settings; the next game start uses them`);
        const after = settingsOf(st.data);
        if (JSON.stringify(after) !== JSON.stringify(before)) {
          remember && remember(`Saved ${map}'s settings`, () => putSettings(map, before), () => putSettings(map, after));
        }
      } catch (err) { status(err.message, true); }
    }
    if (id === 'mapset-make') {
      const name = $('mapset-name').value.trim();
      if (!/^[A-Za-z0-9_]+$/.test(name)) return status('A map name is letters, digits and _', true);
      try {
        const r = await post('/api/maps/new', {name, from: $('mapset-from').value,
                                               size: Number($('mapset-size').value) || null});
        status(`Made ${r.name}; loading it...`);
        await switchToMap(r.name);
      } catch (err) { status(err.message, true); }
    }
  });

  $('mapset-mode').onclick = () => show($('mapset').hidden);
  $('mapset-close').onclick = () => show(false);
  return {load, show};
}
