// Models: the mod's own models (models/<name>.new.json) and their build
// settings. A new model (a .glb on a game model's skeleton) gets a collision
// box fitted to each of its pieces unless it keeps its base's own collision:
// right for aircraft, whose base has tuned boxes (a box fitted round a rotor
// held a mod's extraction Black Hawk off the ground and its passengers out),
// or uses its pieces' own triangles ("mesh": walls you walk inside). Its
// shadow is the base's shadow mesh, or none. 0.437: pieces without
// collision, joint positions, wheel models, locked models, and re-skins (a
// game model under a new name drawing the mod's textures).

export function createModels(ctx) {
  const {$, status, post} = ctx;
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const SHOWN = 80;
  const st = {specs: null, filter: '', open: new Set()};
  const box = document.createElement('div');
  box.id = 'models';
  box.hidden = true;
  $('panel').prepend(box);

  async function load() {
    const r = await fetch('/api/modelspecs');
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || r.statusText);
    st.specs = d;
    draw();
  }

  // a base's kind, for the hint: aircraft want the base's collision
  const aircraft = (base) => /_veh_(apache|blackhawk|chinook|littlebird|oh6littlebird|mi2hoplite|hind|hokum|a10|cobra|seahawk|support|.*heli)/i.test(base || '');

  const linesOf = (obj, fmt) => Object.entries(obj || {}).map(fmt).join('\n');
  const jointsText = (j) => linesOf(j, ([k, v]) => `${k} = ${v.join(', ')}`);
  const texText = (t) => linesOf(t, ([k, v]) => `${k} = ${v}`);
  function parsePairs(text) {
    return text.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
      const i = l.indexOf('=');
      if (i < 0) throw new Error(`"${l}": write name = value`);
      return [l.slice(0, i).trim(), l.slice(i + 1).trim()];
    });
  }
  function parseJoints(text) {
    return Object.fromEntries(parsePairs(text).map(([k, v]) => {
      const xyz = v.split(/[,\s]+/).filter(Boolean).map(Number);
      if (xyz.length !== 3 || xyz.some((n) => !Number.isFinite(n))) throw new Error(`joint ${k}: three numbers, x, y, z`);
      return [k, xyz];
    }));
  }

  function row(s) {
    const air = aircraft(s.base);
    const advice = s.kind === 'new' && air && s.collision !== 'base'
      ? '<span class="warn" title="An aircraft keeps its base\'s tuned collision best: fitted boxes round a rotor make it hover, block landing and keep passengers out">aircraft: keep the base\'s collision</span>' : '';
    const flags = [s.nocoll.length ? `${s.nocoll.length} without collision` : '', Object.keys(s.joints).length ? 'joints moved' : '',
      s.centre_line ? 'wheel' : '', s.locked ? 'locked' : '', Object.keys(s.textures).length ? `${Object.keys(s.textures).length} texture(s) swapped` : '']
      .filter(Boolean).join(', ');
    return `<div class="mdl-row" data-model="${esc(s.name)}">
      <div class="mdl-name"><b>${esc(s.name)}</b> <span class="hint">${s.kind === 'copy' ? 'a copy of' : 'on'} ${esc(s.base)}${s.kind === 'new' && !s.has_glb ? ' (no .glb yet)' : ''}</span> ${advice}</div>
      <div class="mdl-opts">
        ${s.kind === 'new'
          ? `<label title="fitted: a box round each new piece. base: the base model's own shapes, whole (aircraft, anything hand-tuned). mesh: the pieces' own triangles (walls you walk inside, ruins)">Collision <select data-coll>
              ${['fitted', 'base', 'mesh'].map((c) => `<option value="${c}"${s.collision === c ? ' selected' : ''}>${c === 'fitted' ? 'a box per piece' : c === 'base' ? 'the base\'s own' : 'its own triangles'}</option>`).join('')}
            </select></label>
            ${s.collision === 'mesh' ? `<label title="Each piece's triangles are cut down to this many (retail's own: 400 at most)">Triangles <input type="number" data-tris min="4" max="5000" step="1" value="${esc(s.mesh_triangles ?? '')}" placeholder="400"></label>` : ''}`
          : '<span class="hint">keeps its base\'s collision</span>'}
        <label class="check" title="Cast the base model's shadow (a vehicle's shadow is its base's outline; turn it off when that outline is wrong)"><input type="checkbox" data-shadow ${s.shadow ? 'checked' : ''}> Shadow</label>
      </div>
      <details data-more${st.open.has(s.name) ? ' open' : ''}><summary>More <span class="hint">${esc(flags)}</span></summary>
        ${s.kind === 'new' ? `<label class="field" title="Pieces with no collision at all (names or globs, comma between): signs, wires, foliage you walk through">No collision for <input data-nocoll value="${esc(s.nocoll.join(', '))}" placeholder="(every piece has some) e.g. sign*, wire_01"></label>
        <label class="field" title="A joint's position from its parent, where the .glb moved it (one a line: joint = x, y, z)">Joints moved<textarea data-joints rows="2" placeholder="(as the base) e.g. turret = 0, 1.4, 0.2">${esc(jointsText(s.joints))}</textarea></label>
        <label class="check" title="A wheel model: drawn on the vehicle's centre line (x 0), as the game's wheels are"><input type="checkbox" data-centre ${s.centre_line ? 'checked' : ''}> Wheel (centre line)</label>` : ''}
        <label class="check" title="Loaded with the map, not streamed, and its collision kept all level (in locked.dsk, with a KeepVehicle line): for what moves, aircraft above all. The game has room for 1,024 models' collision, buildings included"><input type="checkbox" data-locked ${s.locked ? 'checked' : ''}> Always loaded</label>
        <label class="field" title="Textures it draws instead of the base's (one a line: the base's texture = the mod's texture, from textures/)">Textures swapped<textarea data-tex rows="2" placeholder="(the base's) e.g. veh_hmmwv_body = mymod_hmmwv_body">${esc(texText(s.textures))}</textarea></label>
        <div class="buttons"><button data-save-more>Save these</button></div>
      </details></div>`;
  }

  function draw() {
    if (box.hidden) return;
    let html = `<div class="panel-head"><h2>Models</h2><button id="models-close">Close</button></div>
      <p class="hint">This mod's own models and how the build makes them. A new model (your .glb on a game model's
        skeleton) gets a collision box fitted round each piece; aircraft should keep their base's collision, and
        walls you walk inside want their own triangles. A re-skin is a game model under a new name drawing your
        textures. Changes save at once and show in game after the next build.</p>`;
    if (!st.specs) {
      box.innerHTML = html + '<p class="hint">Loading...</p>';
      bind();
      return;
    }
    const q = st.filter.toLowerCase();
    const list = st.specs.filter((s) => !q || s.name.toLowerCase().includes(q) || s.base.toLowerCase().includes(q));
    const needs = st.specs.filter((s) => s.kind === 'new' && aircraft(s.base) && s.collision !== 'base').length;
    html += `<details class="mdl-new"><summary><b>+ Re-skin a game model</b></summary>
        <p class="hint">The game model as it is (collision, skeleton, animation) under a new name, drawing the textures you name.
          Put the textures in textures/ (the Look pane, or your own .png files).</p>
        <label class="sky-row"><span>New name</span><input id="mdl-copy-name" placeholder="e.g. mymod_veh_hmmwv"></label>
        <label class="sky-row"><span>Game model</span><input id="mdl-copy-base" placeholder="e.g. veh_hmmwv"></label>
        <label class="field">Textures swapped (the base's = yours)<textarea id="mdl-copy-tex" rows="2" placeholder="veh_hmmwv_body = mymod_hmmwv_body"></textarea></label>
        <div class="buttons"><button id="mdl-copy">Make it</button></div>
      </details>
      <input id="models-filter" type="search" value="${esc(st.filter)}" placeholder="find a model or its base, e.g. blackhawk">
      ${needs ? `<p class="warn">${needs} aircraft model(s) still have fitted collision.</p>` : ''}
      <p class="hint">${list.length} of ${st.specs.length} model(s)${list.length > SHOWN ? `: the first ${SHOWN} shown, find to narrow` : ''}.</p>
      <div class="mdl-list">${list.slice(0, SHOWN).map(row).join('') || '<p class="hint">No models of the mod\'s own.</p>'}</div>`;
    box.innerHTML = html;
    bind();
  }

  function bind() {
    $('models-close').onclick = () => show(false);
    const f = $('models-filter');
    if (f) f.oninput = () => {
      st.filter = f.value;
      const at = f.selectionStart;
      draw();
      $('models-filter').focus();
      $('models-filter').setSelectionRange(at, at);
    };
    const mk = $('mdl-copy');
    if (mk) mk.onclick = async () => {
      try {
        const name = $('mdl-copy-name').value.trim(), base = $('mdl-copy-base').value.trim();
        const textures = Object.fromEntries(parsePairs($('mdl-copy-tex').value));
        const r = await post('/api/modelspecs/copy', {name, base, textures});
        st.specs = [...st.specs.filter((s) => s.name !== name), r.spec].sort((a, b) => a.name.localeCompare(b.name));
        st.filter = name;
        status(`Made ${r.file}: shows in game after the next build`);
        draw();
      } catch (e) { status(e.message, true); }
    };
    box.querySelectorAll('.mdl-row').forEach((rowEl) => {
      const name = rowEl.dataset.model;
      const save = async (body, undo) => {
        try {
          const r = await post('/api/modelspecs/save', {name, ...body});
          const i = st.specs.findIndex((s) => s.name === name);
          if (i >= 0) st.specs[i] = r.spec;
          status(`Saved ${r.file}: shows in game after the next build`);
          draw();
        } catch (e) {
          if (undo) undo();
          status(e.message, true);
        }
      };
      const more = rowEl.querySelector('[data-more]');
      more.ontoggle = () => { if (more.open) st.open.add(name); else st.open.delete(name); };
      const c = rowEl.querySelector('[data-coll]');
      if (c) c.onchange = () => save({collision: c.value}, () => draw());
      const t = rowEl.querySelector('[data-tris]');
      if (t) t.onchange = () => save({mesh_triangles: t.value.trim() === '' ? null : Math.round(+t.value)}, () => draw());
      const s = rowEl.querySelector('[data-shadow]');
      if (s) s.onchange = () => save({shadow: s.checked}, () => { s.checked = !s.checked; });
      rowEl.querySelector('[data-save-more]').onclick = () => {
        const body = {};
        try {
          const nc = rowEl.querySelector('[data-nocoll]');
          if (nc) body.nocoll = nc.value.split(',').map((x) => x.trim()).filter(Boolean);
          const j = rowEl.querySelector('[data-joints]');
          if (j) body.joints = parseJoints(j.value);
          const w = rowEl.querySelector('[data-centre]');
          if (w) body.centre_line = w.checked;
          body.locked = rowEl.querySelector('[data-locked]').checked;
          body.textures = Object.fromEntries(parsePairs(rowEl.querySelector('[data-tex]').value));
        } catch (e) { status(e.message, true); return; }
        save(body);
      };
    });
  }

  function show(on) {
    box.hidden = !on;
    $('models-mode').classList.toggle('on', on);
    if (on && !st.specs) load().catch((e) => status(e.message, true));
    else if (on) draw();
  }
  $('models-mode').onclick = () => show(box.hidden);
  return {show, load};
}
