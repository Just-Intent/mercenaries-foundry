// Placement (0.441): where things can stand and the ways between them, as a
// mod's own generators work them out: the nearest open ground (off buildings,
// trees, the drawn roads and water), a sight line between two points, a path
// along the drawn roads, and a building of an unnamed layer (GIS buildings:
// no names in game) made a named target. The same helpers are on the API
// (POST /api/place/open, /sight, /roadpath, /name).

export function createPlacement(ctx) {
  const {$, status, post, mapName} = ctx;
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const fmt = (p) => p ? p.map((v) => Math.round(v * 10) / 10).join(', ') : '(not set)';
  const st = {a: null, b: null, near: 0, far: 60, clear: 1.5, roads: true, open: null, sight: null, path: null,
              pathName: 'foundry_road1', file: '', step: 12, target: '', layer: '', named: null};
  const box = document.createElement('div');
  box.id = 'placement';
  box.hidden = true;
  $('panel').prepend(box);

  function draw() {
    if (box.hidden) return;
    const sel = ctx.selectedObject();
    const files = ctx.encounterFiles();
    box.innerHTML = `<div class="panel-head"><h2>Placement</h2><button id="pl-close">Close</button></div>
      <p class="hint">Where things can stand and the ways between them. Footprints are each model's own box (buildings,
        walls, trees, parked vehicles) on this map's layers; roads are the ones drawn with Terrain; water is the map's
        water zones. The same helpers are on the API: POST /api/place/open, /sight, /roadpath and /name.</p>
      <h3>Points</h3>
      <div class="buttons"><b>A</b> <span class="ms-tag">${fmt(st.a)}</span>
        <button id="pl-a-view" title="The view's centre, on the ground">View centre</button>
        <button id="pl-a-sel" title="The selected object's position">Selected</button>
        ${st.a ? '<button id="pl-a-look">Look</button>' : ''}</div>
      <div class="buttons"><b>B</b> <span class="ms-tag">${fmt(st.b)}</span>
        <button id="pl-b-view">View centre</button>
        <button id="pl-b-sel" title="The selected object's position">Selected</button>
        ${st.b ? '<button id="pl-b-look">Look</button>' : ''}</div>
      <h3>Open ground near A</h3>
      <div class="buttons">
        <label title="At least this far from A">Near <input id="pl-near" type="number" min="0" step="1" value="${st.near}" style="width:4em"></label>
        <label title="At most this far from A">Far <input id="pl-far" type="number" min="1" max="500" step="5" value="${st.far}" style="width:4em"></label>
        <label title="Metres kept clear all round">Clear <input id="pl-clear" type="number" min="0" max="30" step="0.5" value="${st.clear}" style="width:4em"></label>
        <label><input id="pl-roads" type="checkbox"${st.roads ? ' checked' : ''}> Off the roads</label>
        <button id="pl-open"${st.a ? '' : ' disabled'}>Find</button></div>
      ${st.open ? `<p class="${st.open.error ? 'warn' : 'hint'}">${st.open.error ? esc(st.open.error) : `Open ground at <b>${fmt(st.open.position)}</b>`}</p>
        ${st.open.position ? `<div class="buttons"><button id="pl-open-look">Look</button>
          <button id="pl-open-move" title="Move the selected object there (Undo puts it back)">Move the selected object there</button>
          <button id="pl-open-a">Make it A</button><button id="pl-open-b">Make it B</button>
          <button id="pl-open-copy" title="[x, y, z] for a mission or tool">Copy</button></div>` : ''}` : ''}
      <h3>Sight line A to B</h3>
      <div class="buttons"><button id="pl-sight"${st.a && st.b ? '' : ' disabled'} title="From 1.7 m above A to 1.7 m above B: a footprint across it or a hill in the way">Check</button></div>
      ${st.sight ? `<p class="${st.sight.clear ? 'hint' : 'warn'}">${st.sight.error ? esc(st.sight.error) : st.sight.clear
        ? `Clear (${st.sight.distance} m).` : `Blocked by ${esc(st.sight.blocked_by)}${st.sight.layer ? ` (${esc(st.sight.layer)})` : ''} at ${fmt(st.sight.at)}, ${st.sight.distance} m line.`}</p>` : ''}
      <h3>Road path A to B</h3>
      <div class="buttons">
        <label>Step <input id="pl-step" type="number" min="2" max="100" step="1" value="${st.step}" style="width:4em"></label>
        <button id="pl-path"${st.a && st.b ? '' : ' disabled'} title="Along the drawn roads, from the road nearest A to the one nearest B">Find</button></div>
      ${st.path ? st.path.error ? `<p class="warn">${esc(st.path.error)}</p>` : `<p class="hint">${st.path.points.length} points,
          ${st.path.length} m along the roads (A is ${st.path.from_road} m from its road, B ${st.path.to_road} m).</p>
        <div class="buttons"><input id="pl-path-name" value="${esc(st.pathName)}" title="The path's name">
          <select id="pl-path-file"><option value="">(the editor's layer)</option>${files.map((f) =>
            `<option${f === st.file ? ' selected' : ''}>${esc(f)}</option>`).join('')}</select>
          <button id="pl-path-add" title="A new path with these points (Save keeps it; Undo takes it away)">Add as a path</button></div>` : ''}
      <h3>Name a map building</h3>
      <p class="hint">A building of an unnamed layer (GIS buildings have no names in game) moved to a named layer, so
        destroy objectives, strikes and moments can name it. Select it on the map, or it takes the nearest one to A.
        Its own file changes at once (the map reloads).</p>
      <div class="buttons"><input id="pl-target" value="${esc(st.target)}" placeholder="its new name, e.g. sw_allies24_barracks">
        <input id="pl-layer" value="${esc(st.layer)}" placeholder="${esc(mapName() || 'map')}_targets" title="The named layer it moves to (made if it's new; loads with the map)">
        <button id="pl-name"${st.target ? '' : ' disabled'}>Name it</button></div>
      ${sel ? `<p class="hint">Selected: ${esc(sel.name || sel.model || '(no name)')}</p>` : ''}
      ${st.named ? `<p class="${st.named.error ? 'warn' : 'hint'}">${st.named.error ? esc(st.named.error)
        : `${esc(st.named.model || '')} is now <b>${esc(st.named.name)}</b> in encounters/${esc(st.named.layer)}.json (from ${esc(st.named.from_layer)}).`}</p>` : ''}`;
    bind();
  }

  const at = (p) => p && [p[0], p[1], p[2]];
  async function call(what, body) {
    try {
      return await post(`/api/place/${what}`, {map: mapName(), ...body});
    } catch (e) {
      return {error: String(e.message || e)};
    }
  }
  function selPos() {
    const p = ctx.selectedPosition();
    if (!p) status('Select an object first', true);
    return p;
  }
  function bind() {
    const on = (id, f) => { const e = $(id); if (e) e.onclick = f; };
    on('pl-close', () => show(false));
    on('pl-a-view', () => { st.a = ctx.viewCentre(); draw(); });
    on('pl-b-view', () => { st.b = ctx.viewCentre(); draw(); });
    on('pl-a-sel', () => { const p = selPos(); if (p) { st.a = p; draw(); } });
    on('pl-b-sel', () => { const p = selPos(); if (p) { st.b = p; draw(); } });
    on('pl-a-look', () => ctx.lookAt(st.a));
    on('pl-b-look', () => ctx.lookAt(st.b));
    for (const [id, k] of [['pl-near', 'near'], ['pl-far', 'far'], ['pl-clear', 'clear'], ['pl-step', 'step']]) {
      const e = $(id);
      if (e) e.onchange = () => { st[k] = +e.value || 0; };
    }
    if ($('pl-roads')) $('pl-roads').onchange = () => { st.roads = $('pl-roads').checked; };
    on('pl-open', async () => {
      status('Looking for open ground...');
      st.open = await call('open', {at: at(st.a), near: st.near, far: st.far, clear: st.clear, roads: st.roads});
      status('');
      draw();
    });
    on('pl-open-look', () => ctx.lookAt(st.open.position));
    on('pl-open-move', () => {
      if (ctx.moveSelectedTo(st.open.position)) status('Moved (Undo puts it back)');
      else status('Select one object to move', true);
    });
    on('pl-open-a', () => { st.a = st.open.position; draw(); });
    on('pl-open-b', () => { st.b = st.open.position; draw(); });
    on('pl-open-copy', () => { navigator.clipboard && navigator.clipboard.writeText(JSON.stringify(st.open.position)); status('Copied'); });
    on('pl-sight', async () => { st.sight = await call('sight', {from: at(st.a), to: at(st.b)}); draw(); });
    on('pl-path', async () => {
      status('Finding a way along the roads...');
      st.path = await call('roadpath', {from: at(st.a), to: at(st.b), step: st.step});
      status('');
      draw();
    });
    if ($('pl-path-name')) $('pl-path-name').oninput = () => { st.pathName = $('pl-path-name').value.trim(); };
    if ($('pl-path-file')) $('pl-path-file').onchange = () => { st.file = $('pl-path-file').value; };
    on('pl-path-add', () => {
      try {
        ctx.addPath(st.pathName, st.path.points, st.file);
        status(`Added the path ${st.pathName}: Save keeps it`);
        st.pathName = st.pathName.replace(/(\d+)$/, (m) => String(+m + 1));
      } catch (e) {
        status(String(e.message || e), true);
      }
      draw();
    });
    if ($('pl-target')) $('pl-target').oninput = () => { st.target = $('pl-target').value.trim(); $('pl-name').disabled = !st.target; };
    if ($('pl-layer')) $('pl-layer').oninput = () => { st.layer = $('pl-layer').value.trim(); };
    on('pl-name', async () => {
      const sel = ctx.selectedObject();
      if (ctx.isDirty() && !confirm('Naming it reloads the map: unsaved changes are lost. Go on?')) return;
      const body = {name: st.target, layer: st.layer || undefined};
      if (sel && sel.name) body.object = sel.name;
      else body.at = st.a ? [st.a[0], st.a[2]] : undefined;
      st.named = await call('name', body);
      if (!st.named.error) { st.target = ''; await ctx.reloadMap(); }
      draw();
    });
  }

  function show(on) {
    box.hidden = !on;
    $('placement-mode').classList.toggle('on', on);
    if (on) draw();
  }
  $('placement-mode').onclick = () => show(box.hidden);
  return {redraw: draw};
}
