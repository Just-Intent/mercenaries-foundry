// Ground settings (0.442), in the Terrain pane: at most how many ground
// layers a patch draws and the layers always kept (terrain/<map>.layers.json
// max_patch_layers, keep_patch_layers), and each layer's surface (what
// footsteps, tyres and impacts treat it as), dust, debris and effect (the
// level config's terrainPhysicsType, TerrainDust, Dirt, layereffect, as
// terrain/<map>.surfaces.json). Written at once with Apply; Undo puts back.
export function createGroundSettings(ctx) {
  const {$, status, mapName, remember, reloadGround} = ctx;
  const box = $('terrain-settings-body');
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const FIELDS = [['surface', 'Surface'], ['dust', 'Dust'], ['debris', 'Debris'], ['effect', 'Effect']];
  let cur = null;

  async function load() {
    box.innerHTML = '<p class="hint">Reading the ground settings...</p>';
    try {
      const r = await fetch(`/api/groundset/${mapName()}`);
      cur = await r.json();
      if (!r.ok) throw new Error(cur.error || r.statusText);
      draw();
    } catch (e) { box.innerHTML = `<p class="warn">${esc(e.message)}</p>`; }
  }

  function draw() {
    const keep = new Set((cur.keep_patch_layers || []).map((k) => typeof k === 'number' ? k
      : cur.layers.findIndex((l) => l.texture.toLowerCase() === String(k).toLowerCase())));
    box.innerHTML = `<p class="hint">At most this many ground layers a patch (the game's own patches use 4 at most; more can look wrong),
        keeping the ticked layers wherever they're painted (${esc(cur.layers_file)}).</p>
      <label class="field">Layers a patch <input id="gs-most" type="number" min="1" max="16" step="1" value="${cur.max_patch_layers ?? ''}" placeholder="no limit"></label>
      <table class="gs"><tr><th>Layer</th><th title="Always kept within the limit">Keep</th>${FIELDS.map(([, l]) => `<th>${l}</th>`).join('')}</tr>
      ${cur.layers.map((l) => `<tr><td>${l.slot}: ${esc(l.texture)}</td>
        <td><input type="checkbox" data-keep="${l.slot}"${keep.has(l.slot) ? ' checked' : ''}></td>
        ${FIELDS.map(([f]) => f === 'surface'
          ? `<td><select data-slot="${l.slot}" data-f="surface"${l.surface_own ? ' class="own"' : ''}><option value="">${l.surface && !cur.surfaces.includes(l.surface) ? esc(l.surface) : '(none)'}</option>
              ${cur.surfaces.map((s) => `<option${s === l.surface ? ' selected' : ''}>${s}</option>`).join('')}</select></td>`
          : `<td><input data-slot="${l.slot}" data-f="${f}" value="${esc(l[f] || '')}" spellcheck="false" style="width:7em"${l[f + '_own'] ? ' class="own"' : ''}></td>`).join('')}</tr>`).join('')}
      </table>
      <p class="hint">${cur.has_config ? `Surfaces go in ${esc(cur.surfaces_file)} (the level config's lines; bold: the mod's own).
        Empty: the game's value. Surface decides footsteps, tyre sounds and what a shot into bare ground throws up.` :
        'No level uses this map yet, so its surfaces can\'t be set.'}</p>
      <div class="buttons"><button id="gs-apply">Apply</button><button id="gs-reload">Read again</button></div>`;
    $('gs-reload').onclick = load;
    $('gs-apply').onclick = apply;
  }

  function wanted() {
    const most = $('gs-most').value.trim();
    const keep = [...box.querySelectorAll('[data-keep]')].filter((c) => c.checked)
      .map((c) => cur.layers[+c.dataset.keep].texture);
    const surfaces = {};
    for (const el of box.querySelectorAll('[data-slot]')) {
      const l = cur.layers[+el.dataset.slot], f = el.dataset.f;
      const v = el.value.trim();
      if (v !== (l[f] || '')) (surfaces[l.slot] ||= {})[f] = v;
    }
    return {max_patch_layers: most ? Math.round(+most) : null, keep_patch_layers: keep, surfaces};
  }

  async function send(body) {
    const r = await fetch('/api/groundset', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                             body: JSON.stringify({map: mapName(), ...body})});
    const doc = await r.json();
    if (!r.ok) throw new Error(doc.error || r.statusText);
    cur = doc;
    draw();
    reloadGround && reloadGround().catch(() => {});
    return doc;
  }

  async function apply() {
    const was = cur;
    const body = wanted();
    try {
      const doc = await send(body);
      status(doc.files.length ? `Ground settings in ${doc.files.join(', ')}` : 'Nothing changed');
      // Undo: the limits as they were, and each changed field back to the mod's earlier value ("" if it had none)
      const back = {max_patch_layers: was.max_patch_layers ?? null, keep_patch_layers: was.keep_patch_layers || [], surfaces: {}};
      for (const [slot, fields] of Object.entries(body.surfaces)) {
        const l = was.layers[+slot];
        back.surfaces[slot] = Object.fromEntries(Object.keys(fields).map((f) => [f, l[f + '_own'] ? (l[f] || '') : '']));
      }
      remember && remember('Ground settings', () => send(back), () => send(body));
    } catch (e) { status(e.message, true); }
  }

  $('terrain-settings').addEventListener('toggle', () => { if ($('terrain-settings').open) load(); });
  return {reset: () => { cur = null; if ($('terrain-settings').open) load(); else box.innerHTML = ''; }};
}
