// Generators: what a mod's tools did by script, in the editor.
// - Kits: a selection of objects saved as a kit (kits/<name>.json), stamped
//   on the nearest free ground to the view's centre (no object or road under
//   it, gentle ground, above a height if you give one), or filling a zone.
// - Traffic from roads: walkers along the kerbs or cars in lanes, on a new
//   map's drawn roads around the view's centre, clear of buildings: a traffic
//   zone in an encounters layer.
// - The map's traffic zones (0.437): density, urgency, civilians' share, who
//   spawns and how often (weights), for walkers, cars and air zones alike.
// - The game's traffic budgets (routes and names) per map.

const ASPHALT = 0.44;
const SPAWN = {
  walkers: 'template_civ_civilian01, template_civ_civilian02, template_civ_civilian03, template_civ_civilian04',
  cars: 'template_civ_80civic, template_civ_lada124, template_civ_markettruck, template_civ_generictruck',
};

export function createGenerators(ctx) {
  const {$, status, post, records, boundsOf, heightAt, viewCentre, selection, entryOf, placeMany, mapName, layerFile,
         findZone, reloadMap, lookAt} = ctx;
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const st = {zones: [], zonesMap: null, kits: [], roads: null, roadsMap: null, counts: null, kit: '', yaw: 0, slope: 0.25, above: '', search: 150,
              fill: {zone: '', spacing: 35, most: 20}, kerb: {every: 20, gap: 1, sides: 'both', radius: 200, zone: '', turn: 0, most: 40}, traffic: {kind: 'walkers', radius: 400, zone: '', layer: '', density: '', spawn: '', most: 26}};
  const box = document.createElement('div');
  box.id = 'gen';
  box.hidden = true;
  $('panel').prepend(box);

  // ---------------------------------------------------------------- footprints
  const yawRows = (deg) => {
    const a = deg * Math.PI / 180, c = Math.cos(a), s = Math.sin(a);
    return [c, 0, -s, 0, 1, 0, s, 0, c].map((v) => Math.round(v * 1e6) / 1e6);
  };
  const headingOf = (m3) => Math.atan2(-m3[2], m3[0]) * 180 / Math.PI;
  // local (x, z) turned by a heading, as the game turns an object's axes
  const turn = (lx, lz, deg) => {
    const a = deg * Math.PI / 180, c = Math.cos(a), s = Math.sin(a);
    return [lx * c + lz * s, -lx * s + lz * c];
  };
  function halfOf(rec) {
    const b = boundsOf(rec.geometry || rec.model);
    if (!b) return null;
    return [Math.max(Math.abs(b[0]), Math.abs(b[3])), Math.max(Math.abs(b[2]), Math.abs(b[5]))];
  }
  // every object's footprint near a point: [x, z, heading, half x, half z]
  function footprints(cx, cz, reach) {
    const out = [];
    for (const r of records()) {
      if (r.removed || r.deleted) continue;
      const p = r.position;
      if (Math.abs(p[0] - cx) > reach || Math.abs(p[2] - cz) > reach) continue;
      if (/^(human|location|marker|spawn|trigger)/i.test(r.type || '')) continue;
      const h = halfOf(r);
      if (!h || (h[0] < 0.4 && h[1] < 0.4)) continue;
      out.push([p[0], p[2], headingOf(r.rotation), h[0], h[1]]);
    }
    return out;
  }
  class Blocked {
    constructor(items, roads, margin = 1.5) {
      this.margin = margin;
      this.cell = new Map();
      this.add = (x, z, yaw, hx, hz) => {
        const ob = [x, z, yaw * Math.PI / 180, hx, hz], r = Math.max(hx, hz) + margin;
        for (let cx = Math.floor((x - r) / 50); cx <= Math.floor((x + r) / 50); cx++)
          for (let cz = Math.floor((z - r) / 50); cz <= Math.floor((z + r) / 50); cz++) {
            const k = `${cx},${cz}`;
            if (!this.cell.has(k)) this.cell.set(k, []);
            this.cell.get(k).push(ob);
          }
      };
      for (const it of items) this.add(...it);
      this.segs = new Map();             // roads: segments by 50 m cell, with their half width
      for (const r of roads || []) {
        const half = r.span * ASPHALT / 2 + 1;
        for (let i = 0; i + 1 < r.points.length; i++) {
          const [a, b] = [r.points[i], r.points[i + 1]];
          for (let cx = Math.floor((Math.min(a[0], b[0]) - half) / 50); cx <= Math.floor((Math.max(a[0], b[0]) + half) / 50); cx++)
            for (let cz = Math.floor((Math.min(a[1], b[1]) - half) / 50); cz <= Math.floor((Math.max(a[1], b[1]) + half) / 50); cz++) {
              const k = `${cx},${cz}`;
              if (!this.segs.has(k)) this.segs.set(k, []);
              this.segs.get(k).push([a, b, half]);
            }
        }
      }
    }
    hit(x, z) {
      const k = `${Math.floor(x / 50)},${Math.floor(z / 50)}`;
      for (const [ox, oz, yaw, hx, hz] of this.cell.get(k) || []) {
        const dx = x - ox, dz = z - oz;
        const lx = dx * Math.cos(yaw) - dz * Math.sin(yaw), lz = dx * Math.sin(yaw) + dz * Math.cos(yaw);
        if (Math.abs(lx) <= hx + this.margin && Math.abs(lz) <= hz + this.margin) return 'object';
      }
      for (const [a, b, half] of this.segs.get(k) || []) {
        const vx = b[0] - a[0], vz = b[1] - a[1], len2 = vx * vx + vz * vz || 1;
        const t = Math.max(0, Math.min(1, ((x - a[0]) * vx + (z - a[1]) * vz) / len2));
        if (Math.hypot(x - (a[0] + vx * t), z - (a[1] + vz * t)) <= half) return 'road';
      }
      return null;
    }
  }
  // whether a kit's rectangle at (x, z, heading) stands on free, gentle ground
  function freeAt(blocked, x, z, yaw, half) {
    const [hx, hz] = half;
    const hs = [];
    for (let i = -hx; i <= hx + 0.01; i += Math.max(1.5, hx / 4))
      for (let k = -hz; k <= hz + 0.01; k += Math.max(1.5, hz / 4)) {
        const [dx, dz] = turn(i, k, yaw);
        const why = blocked.hit(x + dx, z + dz);
        if (why) return why;
        hs.push(heightAt(x + dx, z + dz));
      }
    const lo = Math.min(...hs), hi = Math.max(...hs);
    if (st.above !== '' && lo < +st.above) return 'low';
    if (hi - lo > st.slope * 2 * Math.hypot(hx, hz)) return 'slope';
    return null;
  }
  // the nearest free spot to (x, z): rings out from it
  function nearestFree(blocked, x, z, yaw, half, reach) {
    const step = Math.max(4, Math.min(half[0], half[1]));
    if (!freeAt(blocked, x, z, yaw, half)) return [x, z];
    for (let r = step; r <= reach; r += step) {
      const n = Math.ceil(2 * Math.PI * r / step);
      for (let k = 0; k < n; k++) {
        const a = 2 * Math.PI * k / n;
        const px = x + r * Math.cos(a), pz = z + r * Math.sin(a);
        if (!freeAt(blocked, px, pz, yaw, half)) return [px, pz];
      }
    }
    return null;
  }

  async function roads() {
    if (st.roadsMap !== mapName()) {
      st.roads = await (await fetch(`/api/gen/roads/${encodeURIComponent(mapName())}`)).json();
      st.roadsMap = mapName();
    }
    return st.roads;
  }

  // ---------------------------------------------------------------- kits
  function kitFromSelection() {
    const recs = selection();
    if (recs.length < 1) throw new Error('Select the objects first (Shift+click or Shift+drag for several)');
    const cx = recs.reduce((s, r) => s + r.position[0], 0) / recs.length;
    const cz = recs.reduce((s, r) => s + r.position[2], 0) / recs.length;
    let hx = 1, hz = 1;
    const objects = recs.map((r) => {
      const e = entryOf(r);
      const from = e ? e.template : (r.name ? r.name : `model:${r.model}`);
      const yaw = headingOf(r.rotation);
      const dx = r.position[0] - cx, dz = r.position[2] - cz;
      const h = halfOf(r) || [1, 1];
      for (const [sx, sz] of [[1, 1], [1, -1], [-1, 1], [-1, -1]]) {
        const [ox, oz] = turn(sx * h[0], sz * h[1], yaw);
        hx = Math.max(hx, Math.abs(dx + ox)); hz = Math.max(hz, Math.abs(dz + oz));
      }
      return {from, offset: [dx, r.position[1] - heightAt(r.position[0], r.position[2]), dz], yaw,
              ...(e && e.set ? {set: e.set} : {})};
    });
    return {objects, half: [hx, hz]};
  }

  function stampKit(kit, x, z, yaw, blocked) {
    const items = kit.objects.map((o) => {
      const [dx, dz] = turn(o.offset[0], o.offset[2], yaw);
      const px = x + dx, pz = z + dz;
      return {from: o.from, position: [px, heightAt(px, pz) + o.offset[1], pz].map((v) => Math.round(v * 1000) / 1000),
              rotation: yawRows(yaw + (o.yaw || 0)), set: o.set || null};
    });
    if (blocked) blocked.add(x, z, yaw, kit.half[0], kit.half[1]);
    return items;
  }

  // 0.458: a kit along the roads' edges, facing the road
  function insideOf(pts) {
    return (x, z) => {
      let on = false;
      for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
        const [xi, zi] = pts[i], [xj, zj] = pts[j];
        if ((zi > z) !== (zj > z) && x < (xj - xi) * (z - zi) / (zj - zi) + xi) on = !on;
      }
      return on;
    };
  }
  // spots every `every` m along a road, each side's: [x, z, yaw] (yaw: the kit's +z toward the road)
  function kerbSpots(road, every, off, sides) {
    const out = [], pts = road.points;
    let next = every / 2, run = 0;
    for (let i = 0; i + 1 < pts.length; i++) {
      const [a, b] = [pts[i], pts[i + 1]];
      const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (len < 1e-6) continue;
      const tx = (b[0] - a[0]) / len, tz = (b[1] - a[1]) / len;
      while (next <= run + len) {
        const d = next - run, px = a[0] + tx * d, pz = a[1] + tz * d;
        for (const side of sides === 'both' ? [1, -1] : sides === 'left' ? [1] : [-1]) {
          const nx = -tz * side, nz = tx * side;      // left of the road's direction for side 1
          out.push([px + nx * off, pz + nz * off, Math.atan2(-nx, -nz) * 180 / Math.PI]);
        }
        next += every;
      }
      run += len;
    }
    return out;
  }
  async function lineKerbs() {
    const kit = st.kits.find((x) => x.name === st.kit), kb = st.kerb;
    if (!kit) return status('Choose a kit first', true);
    let inside, cx, cz, reach;
    if (kb.zone) {
      const zone = findZone(kb.zone);
      if (!zone) return status(`No zone called ${kb.zone} on this map`, true);
      const pts = zone.points.map((p) => [p[0], p[2]]);
      inside = insideOf(pts);
      const xs = pts.map((p) => p[0]), zs = pts.map((p) => p[1]);
      cx = (Math.min(...xs) + Math.max(...xs)) / 2; cz = (Math.min(...zs) + Math.max(...zs)) / 2;
      reach = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...zs) - Math.min(...zs)) / 2;
    } else {
      const c = viewCentre();
      [cx, cz, reach] = [c[0], c[2], Math.max(10, kb.radius)];
      inside = (x, z) => Math.hypot(x - cx, z - cz) <= reach;
    }
    const all = await roads();
    if (!all.length) return status('This map has no drawn roads (Terrain > Edit roads)', true);
    const blocked = new Blocked(footprints(cx, cz, reach + 60), all);
    const items = [], why = {};
    let n = 0;
    const every = Math.max(3, kb.every || 20), most = Math.max(1, kb.most || 40);
    for (const road of all) {
      if (n >= most) break;
      const off = road.span * ASPHALT / 2 + 1 + Math.max(0, kb.gap || 0) + kit.half[1];
      for (const [x, z, yaw] of kerbSpots(road, every, off, kb.sides)) {
        if (n >= most) break;
        if (!inside(x, z)) continue;
        const y = yaw + (kb.turn || 0);
        const no = freeAt(blocked, x, z, y, kit.half);
        if (no) { why[no] = (why[no] || 0) + 1; continue; }
        items.push(...stampKit(kit, x, z, y, blocked));
        n++;
      }
    }
    const left = Object.entries(why).map(([k, v]) => `${v} on ${k === 'object' ? 'objects' : k === 'road' ? 'roads' : k === 'low' ? 'low ground' : 'slopes'}`).join(', ');
    if (!n) return status(`No free spot along the kerbs${left ? ` (${left})` : ' (no road there)'}`, true);
    placeMany(items, `Lined the kerbs with ${n} ${kit.name}`);
    status(`${n} ${kit.name} along the kerbs${left ? ` (left out: ${left})` : ''}${n >= most ? ` (stopped at ${most})` : ''}: Save to keep them`);
  }

  // ---------------------------------------------------------------- the panel
  async function load() {
    st.kits = await (await fetch('/api/kits')).json();
    st.counts = await (await fetch('/api/gen/counts')).json();
    await loadZones();
    draw();
  }
  async function loadZones() {
    const m = mapName();
    const r = await fetch(`/api/trafficzones/${encodeURIComponent(m)}`);
    st.zones = r.ok ? await r.json() : [];
    st.zonesMap = m;
  }

  // a traffic zone's settings: who spawns, how many, how keen
  function zoneRow(z, i) {
    const n = (k, ph, title) => `<label class="sky-row" title="${title}"><span>${k === 'density' ? 'Density' : k === 'urgency' ? 'Urgency' : 'Civilians'}</span><input type="number" min="0" data-zk="${k}" value="${esc(z[k] ?? '')}" placeholder="${ph}"></label>`;
    return `<details class="deck-card" data-zone="${i}"><summary><b>${esc(z.zone)}</b> <span class="hint">${esc(z.layer)}, ${z.routes} route(s), ${z.spawn.length} spawn(s)</span></summary>
      ${n('density', '(the game\'s)', 'How many it keeps alive near the player (a big map: 250 cars, 240 walkers, 600 drones)')}
      ${n('urgency', '(the game\'s)', 'How hard it tops itself up (a big map: 10)')}
      ${n('civ_density', '(none)', 'The share of the game\'s civilians among them (a big map: 40 walkers, 0 cars)')}
      <label class="sky-row" title="An encounter whose squads it spawns, instead of templates"><span>Encounter</span><input data-zs="encounter" value="${esc(z.encounter || '')}" placeholder="(none)"></label>
      <label class="sky-row"><span>Squad</span><input data-zs="squad" value="${esc(z.squad || '')}" placeholder="(none)"></label>
      <p class="hint">Who spawns: a template and how often (a weight of 2 is twice as often). 15 at most, weights counted.</p>
      ${z.spawn.map((s, j) => `<div class="sky-row" data-spawn="${j}"><input data-sk="template" value="${esc(s.template)}" list="templates" placeholder="template_...">
        <input type="number" min="1" step="1" data-sk="weight" value="${s.weight}" style="width:4em"><button data-sdel title="Take it out">x</button></div>`).join('')}
      <div class="buttons"><button data-sadd>+ Who spawns</button></div>
      ${Object.keys(z.other).length ? `<p class="hint">Also kept: ${Object.keys(z.other).map(esc).join(', ')}.</p>` : ''}
      <div class="buttons"><button data-zsave>Save the zone</button> <button data-zdel title="The zone and its routes go">Delete</button></div>
    </details>`;
  }

  function draw() {
    if (box.hidden) return;
    const k = st.kits.find((x) => x.name === st.kit);
    const c = (st.counts && st.counts[mapName()]) || {routes: 0, names: 0};
    const t = st.traffic, f = st.fill;
    box.innerHTML = `<div class="panel-head"><h2>Generators</h2><button id="gen-close">Close</button></div>
      <h3>Kits</h3>
      <p class="hint">A kit is a group of objects kept together (a checkpoint, a camp block, a MASH): save a selection
        as one, then stamp it on free ground (no object or road under it, gentle ground) or fill a zone with it.
        Stamped objects go in ${esc(layerFile())} like anything you place, to save with Save.</p>
      <div class="buttons"><input id="gen-kit-name" placeholder="new kit's name"><button id="gen-kit-save">Save the selection as a kit</button></div>
      <label class="sky-row"><span>Kit</span><select id="gen-kit"><option value="">choose</option>
        ${st.kits.map((x) => `<option ${x.name === st.kit ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select></label>
      ${k ? `<p class="hint">${k.objects.length} objects, about ${(2 * k.half[0]).toFixed(0)} x ${(2 * k.half[1]).toFixed(0)} m.</p>` : ''}
      <label class="sky-row"><span>Heading</span><input id="gen-yaw" type="number" step="15" value="${st.yaw}"></label>
      <label class="sky-row" title="How steep the ground under it may be: rise over run"><span>Steepest</span><input id="gen-slope" type="number" step="0.05" value="${st.slope}"></label>
      <label class="sky-row" title="Leave empty for anywhere; e.g. 1 keeps it off the beach"><span>Ground above</span><input id="gen-above" type="number" step="0.5" value="${esc(st.above)}" placeholder="any height"></label>
      <label class="sky-row"><span>Look up to (m)</span><input id="gen-search" type="number" step="25" value="${st.search}"></label>
      <div class="buttons"><button id="gen-stamp" ${k ? '' : 'disabled'}>Stamp near the view's centre</button></div>
      <h4>Fill a zone</h4>
      <label class="sky-row"><span>Zone</span><input id="gen-fill-zone" value="${esc(f.zone)}" placeholder="a zone's name (New zone draws one)"></label>
      <label class="sky-row"><span>Spacing / most</span><span class="hq-trio"><input id="gen-fill-spacing" type="number" value="${f.spacing}">
        <input id="gen-fill-most" type="number" value="${f.most}"></span></label>
      <div class="buttons"><button id="gen-fill" ${k ? '' : 'disabled'}>Fill it</button></div>
      <h4>Along the kerbs</h4>
      <p class="hint">The kit every so many metres along the drawn roads' edges, just off the asphalt, its front
        (the side that faced +z when saved) turned to the road; spots on objects, other roads (junctions) or steep
        ground are skipped. In a zone, or round the view's centre.</p>
      <label class="sky-row"><span>Every / back (m)</span><span class="hq-trio"><input id="gen-kerb-every" type="number" min="3" value="${st.kerb.every}">
        <input id="gen-kerb-gap" type="number" step="0.5" min="0" value="${st.kerb.gap}" title="Metres between the asphalt's edge and the kit"></span></label>
      <label class="sky-row"><span>Sides</span><select id="gen-kerb-sides">${['both', 'left', 'right'].map((v) => `<option ${v === st.kerb.sides ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      <label class="sky-row"><span>Zone</span><input id="gen-kerb-zone" value="${esc(st.kerb.zone)}" placeholder="(none: round the view's centre)"></label>
      <label class="sky-row"><span>Around (m) / most</span><span class="hq-trio"><input id="gen-kerb-radius" type="number" step="25" value="${st.kerb.radius}">
        <input id="gen-kerb-most" type="number" value="${st.kerb.most}"></span></label>
      <label class="sky-row" title="Degrees added to facing the road (180: its back to the road)"><span>Turn</span><input id="gen-kerb-turn" type="number" step="15" value="${st.kerb.turn}"></label>
      <div class="buttons"><button id="gen-kerb" ${k ? '' : 'disabled'}>Line the kerbs</button></div>
      <h3>Traffic from roads</h3>
      <p class="hint">The game's own traffic: walkers along both kerbs, or cars one lane each way, on this map's drawn
        roads around the view's centre, clear of buildings and props. The game spawns them near the player only.
        It writes a traffic zone into an encounters layer (its old paths replaced) and reloads the map.</p>
      <label class="sky-row"><span>Who</span><select id="gen-t-kind"><option value="walkers" ${t.kind === 'walkers' ? 'selected' : ''}>Walkers</option>
        <option value="cars" ${t.kind === 'cars' ? 'selected' : ''}>Cars</option></select></label>
      <label class="sky-row"><span>Around (m)</span><input id="gen-t-radius" type="number" step="50" value="${t.radius}"></label>
      <label class="sky-row"><span>Zone</span><input id="gen-t-zone" value="${esc(t.zone)}" placeholder="${esc(mapName())}-town-${t.kind}"></label>
      <label class="sky-row"><span>Layer</span><input id="gen-t-layer" value="${esc(t.layer)}" placeholder="${esc(mapName())}_traffic"></label>
      <label class="field">Who spawns (templates, comma between)<input id="gen-t-spawn" value="${esc(t.spawn)}" placeholder="${esc(SPAWN[t.kind])}"></label>
      <label class="sky-row"><span>Density / paths</span><span class="hq-trio"><input id="gen-t-density" type="number" value="${esc(t.density)}" placeholder="${t.kind === 'cars' ? 250 : 240}">
        <input id="gen-t-most" type="number" value="${t.most}"></span></label>
      <div class="buttons"><button id="gen-traffic">Lay it</button></div>
      <h3>Traffic zones on ${esc(mapName())}</h3>
      <p class="hint">The mod's traffic: walkers, cars, and air zones (drones, helicopters) flying their routes.
        Their routes are paths named t_&lt;zone&gt;_01 (vehicles) or p_&lt;zone&gt;_01 (people), drawn with New path
        or laid above. Changes save at once and show in game after the next build.</p>
      ${st.zones.length ? st.zones.map(zoneRow).join('') : '<p class="hint">None on this map.</p>'}
      <h3>Budgets on ${esc(mapName())}</h3>
      <p class="hint">Traffic routes: ${c.routes.toLocaleString()} of 4,096. Names (paths and zones in the mod's layers):
        ${c.names.toLocaleString()} of 8,192 (the game's own use some too; the Foundry runtime 0.557 or later: older ones hold 1,024 routes and 2,048 names). Past either, routes stay empty and names are left out.</p>`;
    bind();
  }

  const num = (id) => +$(id).value;
  function bind() {
    $('gen-close').onclick = () => show(false);
    box.querySelectorAll('[data-zone]').forEach((el) => {
      const z = st.zones[+el.dataset.zone];
      el.ontoggle = () => { z.open = el.open; };
      if (z.open) el.open = true;
      const read = () => {
        for (const inp of el.querySelectorAll('[data-zk]')) z[inp.dataset.zk] = inp.value.trim() === '' ? null : +inp.value;
        for (const inp of el.querySelectorAll('[data-zs]')) z[inp.dataset.zs] = inp.value.trim() || null;
        z.spawn = [...el.querySelectorAll('[data-spawn]')].map((row) => ({
          template: row.querySelector('[data-sk="template"]').value.trim(),
          weight: Math.round(+row.querySelector('[data-sk="weight"]').value) || 1}));
      };
      el.querySelector('[data-sadd]').onclick = () => { read(); z.spawn.push({template: '', weight: 1}); draw(); };
      el.querySelectorAll('[data-sdel]').forEach((b) => b.onclick = () => {
        read(); z.spawn.splice(+b.closest('[data-spawn]').dataset.spawn, 1); draw();
      });
      el.querySelector('[data-zsave]').onclick = async () => {
        read();
        try {
          const spec = {density: z.density, urgency: z.urgency, civ_density: z.civ_density, encounter: z.encounter,
                        squad: z.squad, spawn: z.spawn.filter((s) => s.template)};
          const r = await post('/api/trafficzones/save', {layer: z.layer, zone: z.zone, spec});
          status(`Saved ${z.zone} in ${r.file}: shows in game after the next build`);
          await loadZones();
          st.zones.forEach((x) => { if (x.zone === z.zone && x.layer === z.layer) x.open = true; });
          draw();
        } catch (e) { status(e.message, true); }
      };
      el.querySelector('[data-zdel]').onclick = async () => {
        if (!confirm(`Delete the traffic zone ${z.zone} and its ${z.routes} route(s) from ${z.layer}.json?`)) return;
        try {
          const r = await post('/api/trafficzones/save', {layer: z.layer, zone: z.zone, delete: true});
          status(`Deleted ${r.deleted} and ${r.routes} route(s) from ${r.file}; reloading the map...`);
          await reloadMap();
          await loadZones();
          draw();
        } catch (e) { status(e.message, true); }
      };
    });
    $('gen-kit').onchange = () => { st.kit = $('gen-kit').value; draw(); };
    for (const [id, k] of [['gen-yaw', 'yaw'], ['gen-slope', 'slope'], ['gen-search', 'search']]) $(id).onchange = () => { st[k] = num(id); };
    $('gen-above').onchange = () => { st.above = $('gen-above').value; };
    for (const [id, k] of [['gen-fill-zone', 'zone']]) $(id).onchange = () => { st.fill[k] = $(id).value.trim(); };
    for (const [id, k] of [['gen-fill-spacing', 'spacing'], ['gen-fill-most', 'most']]) $(id).onchange = () => { st.fill[k] = num(id); };
    for (const [id, k] of [['gen-kerb-every', 'every'], ['gen-kerb-gap', 'gap'], ['gen-kerb-radius', 'radius'], ['gen-kerb-most', 'most'], ['gen-kerb-turn', 'turn']])
      $(id).onchange = () => { st.kerb[k] = num(id); };
    $('gen-kerb-sides').onchange = () => { st.kerb.sides = $('gen-kerb-sides').value; };
    $('gen-kerb-zone').onchange = () => { st.kerb.zone = $('gen-kerb-zone').value.trim(); };
    $('gen-kerb').onclick = () => lineKerbs().catch((e) => status(e.message, true));
    $('gen-t-kind').onchange = () => { st.traffic.kind = $('gen-t-kind').value; draw(); };
    for (const [id, k] of [['gen-t-zone', 'zone'], ['gen-t-layer', 'layer'], ['gen-t-spawn', 'spawn'], ['gen-t-density', 'density']])
      $(id).onchange = () => { st.traffic[k] = $(id).value.trim(); };
    for (const [id, k] of [['gen-t-radius', 'radius'], ['gen-t-most', 'most']]) $(id).onchange = () => { st.traffic[k] = num(id); };

    $('gen-kit-save').onclick = async () => {
      const name = $('gen-kit-name').value.trim();
      try {
        const kit = kitFromSelection();
        const r = await post('/api/kits/save', {name, doc: kit});
        status(`Saved ${r.objects} objects as ${r.file}`);
        st.kit = name;
        await load();
      } catch (e) { status(e.message, true); }
    };
    $('gen-stamp').onclick = async () => {
      const kit = st.kits.find((x) => x.name === st.kit);
      try {
        const c = viewCentre();
        const reach = st.search + Math.max(...kit.half) + 50;
        const blocked = new Blocked(footprints(c[0], c[2], reach), await roads());
        const at = nearestFree(blocked, c[0], c[2], st.yaw, kit.half, st.search);
        if (!at) return status(`No free ground for ${kit.name} within ${st.search} m of the view's centre`, true);
        placeMany(stampKit(kit, at[0], at[1], st.yaw), `Stamped ${kit.name}`);
        lookAt([at[0], heightAt(at[0], at[1]), at[1]], 60);
        status(`Stamped ${kit.name} at ${at.map((v) => v.toFixed(0)).join(', ')} (${Math.hypot(at[0] - c[0], at[1] - c[2]).toFixed(0)} m from the centre): Save to keep it`);
      } catch (e) { status(e.message, true); }
    };
    $('gen-fill').onclick = async () => {
      const kit = st.kits.find((x) => x.name === st.kit);
      const zone = findZone(st.fill.zone);
      if (!zone) return status(`No zone called ${st.fill.zone || '(none given)'} on this map`, true);
      const pts = zone.points.map((p) => [p[0], p[2]]);
      const inside = (x, z) => {
        let on = false;
        for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
          const [xi, zi] = pts[i], [xj, zj] = pts[j];
          if ((zi > z) !== (zj > z) && x < (xj - xi) * (z - zi) / (zj - zi) + xi) on = !on;
        }
        return on;
      };
      const xs = pts.map((p) => p[0]), zs = pts.map((p) => p[1]);
      const [x0, x1, z0, z1] = [Math.min(...xs), Math.max(...xs), Math.min(...zs), Math.max(...zs)];
      const blocked = new Blocked(footprints((x0 + x1) / 2, (z0 + z1) / 2, Math.max(x1 - x0, z1 - z0) / 2 + 60), await roads());
      const items = [];
      let n = 0, why = {};
      const s = Math.max(5, st.fill.spacing);
      for (let z = z0 + s / 2; z <= z1 && n < st.fill.most; z += s)
        for (let x = x0 + s / 2; x <= x1 && n < st.fill.most; x += s) {
          if (!inside(x, z)) continue;
          const no = freeAt(blocked, x, z, st.yaw, kit.half);
          if (no) { why[no] = (why[no] || 0) + 1; continue; }
          items.push(...stampKit(kit, x, z, st.yaw, blocked));
          n++;
        }
      if (!n) return status(`No free spot in ${st.fill.zone} (${Object.entries(why).map(([k, v]) => `${v} on ${k === 'object' ? 'objects' : k === 'road' ? 'roads' : k === 'low' ? 'low ground' : 'slopes'}`).join(', ') || 'too small'})`, true);
      placeMany(items, `Filled ${st.fill.zone} with ${n} ${kit.name}`);
      status(`${n} ${kit.name} in ${st.fill.zone}${Object.keys(why).length ? ` (left out: ${Object.entries(why).map(([k, v]) => `${v} on ${k}`).join(', ')})` : ''}: Save to keep them`);
    };
    $('gen-traffic').onclick = async () => {
      const t = st.traffic, c = viewCentre();
      const zone = t.zone || `${mapName()}-town-${t.kind}`;
      const layer = t.layer || `${mapName()}_traffic`;
      const spawn = (t.spawn || SPAWN[t.kind]).split(',').map((x) => x.trim()).filter(Boolean);
      try {
        const r = await post('/api/gen/traffic', {map: mapName(), kind: t.kind, area: {centre: [c[0], c[2]], radius: t.radius},
          footprints: footprints(c[0], c[2], t.radius + 60), layer, zone, spawn,
          density: t.density === '' ? null : +t.density, max_paths: t.most});
        status(`${r.zone}: ${r.paths} paths, ${r.km} km, ${r.linked} linked on, in ${r.file}; reloading the map...`);
        await reloadMap();
        st.counts = await (await fetch('/api/gen/counts')).json();
        await loadZones();
        draw();
      } catch (e) { status(e.message, true); }
    };
  }

  function show(on) {
    box.hidden = !on;
    $('gen-mode').classList.toggle('on', on);
    if (on) load().catch((e) => status(e.message, true));
  }
  $('gen-mode').onclick = () => show(box.hidden);
  return {show};
}
