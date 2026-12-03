// Edit roads (0.442): the map's drawn roads as a whole (terrain/<map>.decals.json
// "roads", "ribbons" and "junctions_at"), not only new ones. Click a road to
// select it; drag its points (points of other roads at the same spot, and a
// listed junction there, move with it); Shift+click on it adds a point;
// Delete takes the selected point off. Its texture, width, kind and priority,
// and the map's mesh and junction settings, are in the pane. Save writes the
// file (each road's own extra keys, as a mod's "tidy" and "unsquared", stay).
import * as THREE from 'three';

const KINDS = ['', 'paved', 'street', 'alley', 'track'];
const SAME = 0.3;              // metres: points this close are one join
const COLOURS = {roads: 0x3399ff, ribbons: 0x33ddcc, hidden: 0x777777, sel: 0xffcc33};

export function createRoadEditor(ctx) {
  const {$, status, setDirty, remember, threePos, heightAt, scene, mapName} = ctx;
  const st = {doc: null, map: null, sel: null, pt: null, drag: null, dirty: false, lines: {roads: [], ribbons: []}};
  const group = new THREE.Group();
  group.visible = false;
  scene.add(group);
  let marks = null, jmarks = null;
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const road = (s = st.sel) => s && st.doc[s.key][s.i];
  const all = () => [...st.doc.roads, ...st.doc.ribbons];
  const snap = () => JSON.stringify({roads: st.doc.roads, ribbons: st.doc.ribbons, junctions_at: st.doc.junctions_at,
                                     mesh: st.doc.mesh, junctions: st.doc.junctions, junction_texture: st.doc.junction_texture});

  async function load() {
    const map = mapName();
    if (!map) return;
    if (st.doc && st.map === map) return;
    const r = await fetch(`/api/roadset/${map}`);
    const doc = await r.json();
    if (!r.ok) { status(doc.error || r.statusText, true); return; }
    st.doc = doc; st.map = map; st.sel = null; st.pt = null; st.dirty = false;
    drawAll();
    panel();
  }

  // ---------------------------------------------------------------- drawing
  function lineFor(r, colour) {
    const pts = r.points.map(([x, z]) => threePos([x, heightAt(x, z) + 0.5, z]));
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts),
                                new THREE.LineBasicMaterial({color: colour, depthTest: false}));
    line.renderOrder = 3;
    return line;
  }
  const colourOf = (key, r, sel) => sel ? COLOURS.sel : Number(r.priority || 0) < 0 ? COLOURS.hidden : COLOURS[key];
  function redrawRoad(key, i) {
    const old = st.lines[key][i];
    if (old) { group.remove(old); old.geometry.dispose(); }
    const sel = st.sel && st.sel.key === key && st.sel.i === i;
    st.lines[key][i] = lineFor(st.doc[key][i], colourOf(key, st.doc[key][i], sel));
    group.add(st.lines[key][i]);
  }
  function drawAll() {
    for (const key of ['roads', 'ribbons']) {
      for (const l of st.lines[key]) if (l) { group.remove(l); l.geometry.dispose(); }
      st.lines[key] = [];
      st.doc[key].forEach((_, i) => redrawRoad(key, i));
    }
    drawMarks();
  }
  function pointsObj(list, colour, size) {
    const geo = new THREE.BufferGeometry().setFromPoints(list.map(([x, z]) => threePos([x, heightAt(x, z) + 0.6, z])));
    const p = new THREE.Points(geo, new THREE.PointsMaterial({color: colour, size, sizeAttenuation: false, depthTest: false}));
    p.renderOrder = 4;
    group.add(p);
    return p;
  }
  function drawMarks() {
    for (const m of [marks, jmarks]) if (m) { group.remove(m); m.geometry.dispose(); }
    marks = jmarks = null;
    jmarks = pointsObj(st.doc.junctions_at.map((j) => [j.x, j.z]), 0xff44ff, 7);
    const r = road();
    if (r) {
      marks = pointsObj(r.points, 0xffffff, 7);
      if (st.pt !== null && r.points[st.pt]) {
        const one = pointsObj([r.points[st.pt]], 0xff3333, 10);
        group.remove(one);
        marks.add(one);
      }
    }
  }

  // ---------------------------------------------------------------- picking
  function segDist(x, z, [ax, az], [bx, bz]) {
    const vx = bx - ax, vz = bz - az;
    const t = Math.max(0, Math.min(1, ((x - ax) * vx + (z - az) * vz) / ((vx * vx + vz * vz) || 1)));
    return [Math.hypot(x - ax - vx * t, z - az - vz * t), t];
  }
  function nearestRoad(x, z) {
    let best = null;
    for (const key of ['roads', 'ribbons']) {
      st.doc[key].forEach((r, i) => {
        const reach = Math.max(6, (r.span || 25) / 2);
        for (let k = 0; k + 1 < r.points.length; k++) {
          const [d] = segDist(x, z, r.points[k], r.points[k + 1]);
          if (d <= reach && (!best || d < best.d)) best = {key, i, d};
        }
      });
    }
    return best;
  }
  const reachPt = () => Math.max(3, (ctx.viewDistance ? ctx.viewDistance() : 200) / 60);

  function select(s, pt = null) {
    const before = st.sel;
    st.sel = s; st.pt = pt;
    if (before) redrawRoad(before.key, before.i);
    if (s) redrawRoad(s.key, s.i);
    drawMarks();
    panel();
  }

  // ---------------------------------------------------------------- edits
  // One edit: the doc before and after on the editor's history.
  function edit(label, fn) {
    const before = snap();
    fn();
    const after = snap();
    if (before === after) return;
    mark();
    remember && remember(label, () => restore(before), () => restore(after));
  }
  function restore(text) {
    Object.assign(st.doc, JSON.parse(text));
    if (st.sel && !road()) st.sel = null;
    if (st.sel && st.pt !== null && !road().points[st.pt]) st.pt = null;
    mark();
    drawAll();
    panel();
  }
  function mark() { st.dirty = true; setDirty(true); }

  // Road indices in junctions_at follow the roads: `change` edits the lists,
  // then each junction's roads are found again by identity (a split road's
  // junction goes to the half nearest it; one left with fewer than 2 goes).
  function keepingJunctions(change) {
    const before = all();
    const extra = change() || {};
    const after = all();
    st.doc.junctions_at = st.doc.junctions_at.map((j) => {
      const roads = [];
      for (const k of j.roads || []) {
        const o = before[k];
        let n = after.indexOf(o);
        if (extra.split && o === extra.split[0]) {
          const near = (r) => Math.min(...r.points.map(([x, z]) => Math.hypot(x - j.x, z - j.z)));
          n = near(extra.split[0]) <= near(extra.split[1]) ? after.indexOf(extra.split[0]) : after.indexOf(extra.split[1]);
        }
        if (n >= 0 && !roads.includes(n)) roads.push(n);
      }
      return {...j, roads};
    }).filter((j) => j.roads.length >= 2);
  }

  function addRoad(r) {
    if (!st.doc) return false;
    edit('Laid a road', () => { st.doc.roads.push({texture: r.texture, span: r.span, points: r.points}); });
    const i = st.doc.roads.length - 1;
    redrawRoad('roads', i);
    select({key: 'roads', i});
    return true;
  }
  function deleteRoad() {
    const s = st.sel;
    if (!s) return;
    edit(`Deleted ${s.key === 'roads' ? 'road' : 'ribbon'} ${s.i}`, () => keepingJunctions(() => { st.doc[s.key].splice(s.i, 1); }));
    st.sel = null; st.pt = null;
    drawAll();
    panel();
  }
  function deletePoint() {
    const r = road();
    if (!r || st.pt === null) return false;
    if (r.points.length <= 2) { status('A road keeps two points at least: Delete road takes it all off', true); return true; }
    const k = st.pt;
    edit('Deleted a road point', () => { r.points.splice(k, 1); });
    st.pt = Math.min(k, r.points.length - 1);
    redrawRoad(st.sel.key, st.sel.i);
    drawMarks();
    panel();
    return true;
  }
  function splitAtPoint() {
    const r = road(), k = st.pt, s = st.sel;
    if (!r || k === null || k === 0 || k === r.points.length - 1) return status('Pick a middle point to split the road at', true);
    edit('Split a road', () => keepingJunctions(() => {
      const second = {...JSON.parse(JSON.stringify(r)), points: r.points.slice(k)};
      delete second.unsquared;
      r.points = r.points.slice(0, k + 1);
      st.doc[s.key].splice(s.i + 1, 0, second);
      return {split: [r, second]};
    }));
    drawAll();
    select({key: s.key, i: s.i + 1}, 0);
  }
  function reverse() {
    const r = road();
    if (!r) return;
    edit('Reversed a road', () => { r.points.reverse(); });
    st.pt = st.pt === null ? null : r.points.length - 1 - st.pt;
    drawMarks();
    panel();
  }
  function switchKind() {
    const s = st.sel;
    if (!s) return;
    const to = s.key === 'roads' ? 'ribbons' : 'roads';
    let at = 0;
    edit(to === 'ribbons' ? 'Made a road mesh only' : 'Made a ribbon a road decal too', () => keepingJunctions(() => {
      const [r] = st.doc[s.key].splice(s.i, 1);
      st.doc[to].push(r);
      at = st.doc[to].length - 1;
    }));
    drawAll();
    select({key: to, i: at});
  }

  // ---------------------------------------------------------------- the pointer
  function down(e, at) {
    if (!st.doc || st.map !== mapName()) { load(); return; }       // a map changed with the pane open
    if (!at) return;
    const x = at[0], z = at[2];
    const r = road();
    if (r) {
      // a point of the selected road: drag it (and what's joined there)
      let k = -1, best = reachPt();
      r.points.forEach(([px, pz], j) => { const d = Math.hypot(px - x, pz - z); if (d < best) { best = d; k = j; } });
      if (k >= 0) {
        const [ox, oz] = r.points[k];
        const linked = [];
        for (const key of ['roads', 'ribbons']) {
          st.doc[key].forEach((o, i) => o.points.forEach(([px, pz], j) => {
            if (Math.hypot(px - ox, pz - oz) <= SAME) linked.push([key, i, j]);
          }));
        }
        const joins = st.doc.junctions_at.filter((j) => Math.hypot(j.x - ox, j.z - oz) <= SAME);
        st.drag = {before: snap(), linked, joins, moved: false};
        st.pt = k;
        drawMarks();
        panel();
        return;
      }
      if (e.shiftKey) {
        // a new point on the selected road's nearest segment
        let seg = -1, bestD = Math.max(6, (r.span || 25) / 2);
        for (let j = 0; j + 1 < r.points.length; j++) {
          const [d] = segDist(x, z, r.points[j], r.points[j + 1]);
          if (d < bestD) { bestD = d; seg = j; }
        }
        if (seg < 0) return status('Shift+click on the selected road to add a point', true);
        edit('Added a road point', () => { r.points.splice(seg + 1, 0, [Math.round(x * 100) / 100, Math.round(z * 100) / 100]); });
        st.pt = seg + 1;
        redrawRoad(st.sel.key, st.sel.i);
        drawMarks();
        panel();
        return;
      }
    }
    const hit = nearestRoad(x, z);
    select(hit ? {key: hit.key, i: hit.i} : null);
    status(hit ? `${hit.key === 'roads' ? 'Road' : 'Ribbon'} ${hit.i}: drag its points, Shift+click adds one, Delete takes one off`
               : 'No road there');
  }
  let raf = 0;
  function move(e, at) {
    if (!st.drag || !at) return;
    const x = Math.round(at[0] * 100) / 100, z = Math.round(at[2] * 100) / 100;
    for (const [key, i, j] of st.drag.linked) st.doc[key][i].points[j] = [x, z];
    for (const j of st.drag.joins) { j.x = x; j.z = z; }
    st.drag.moved = true;
    if (!raf) {
      raf = requestAnimationFrame(() => {
        raf = 0;
        if (!st.drag) return;
        for (const ki of new Set(st.drag.linked.map(([k, i]) => `${k}:${i}`))) {
          const [key, i] = ki.split(':');
          redrawRoad(key, +i);
        }
        drawMarks();
      });
    }
  }
  function up() {
    const d = st.drag;
    st.drag = null;
    if (!d) return;
    if (!d.moved) return;
    const after = snap();
    mark();
    const n = new Set(d.linked.map(([k, i]) => `${k}:${i}`)).size;
    remember && remember(n > 1 ? `Moved a join of ${n} roads` : 'Moved a road point', () => restore(d.before), () => restore(after));
    for (const ki of new Set(d.linked.map(([k, i]) => `${k}:${i}`))) {
      const [key, i] = ki.split(':');
      redrawRoad(key, +i);
    }
    drawMarks();
    panel();
  }

  // ---------------------------------------------------------------- the pane
  function panel() {
    const box = $('terrain-roads-row');
    if (!box) return;
    if (!st.doc) { box.innerHTML = '<p class="hint">Loading the roads...</p>'; return; }
    const d = st.doc, r = road();
    const extra = r ? Object.keys(r).filter((k) => !['texture', 'span', 'points', 'kind', 'priority'].includes(k)) : [];
    const p = r && st.pt !== null ? r.points[st.pt] : null;
    box.innerHTML = `<p class="hint">${d.roads.length} roads (decals${d.mesh ? ' and meshes' : ''}), ${d.ribbons.length} ribbons
        (meshes only), ${d.junctions_at.length} listed junctions, in ${esc(d.file)}${st.dirty ? ' (changed: Save writes it)' : ''}.
        Click a road to select it; drag its white points (roads joined there, and a pink listed junction, move with it);
        Shift+click on it adds a point; Delete takes the red one off.</p>
      <label class="check" title="&quot;mesh&quot;: the roads drawn as their own triangles too (the port's road meshes)"><input id="re-mesh" type="checkbox"${d.mesh ? ' checked' : ''}> Roads as meshes</label>
      <label class="check" title="&quot;junctions&quot;: a surface where roads meet (the junction texture)"><input id="re-junctions" type="checkbox"${d.junctions !== false ? ' checked' : ''}> Junction surfaces</label>
      <label class="field">Junction texture <input id="re-jtex" type="text" list="terrain-road-textures" spellcheck="false" value="${esc(d.junction_texture || '')}"></label>
      ${r ? `<h3>${st.sel.key === 'roads' ? 'Road' : 'Ribbon (mesh only)'} ${st.sel.i}: ${r.points.length} points</h3>
        <label class="field">Texture <input id="re-tex" type="text" list="terrain-road-textures" spellcheck="false" value="${esc(r.texture)}"></label>
        <label class="field">Width (m) <input id="re-span" type="number" min="1" max="200" step="0.5" value="${r.span ?? 25}"></label>
        <label class="field" title="How its mesh is drawn over others (meshes only)">Kind <select id="re-kind">${KINDS.map((k) =>
          `<option value="${k}"${(r.kind || '') === k ? ' selected' : ''}>${k || '(paved)'}</option>`).join('')}</select></label>
        <label class="field" title="Decals' order where roads cross (higher on top); below 0 hides the road">Priority <input id="re-prio" type="number" step="1" value="${r.priority ?? 0}"></label>
        ${p ? `<div class="xyz"><b>Point ${st.pt}</b> <label>X <input id="re-px" type="number" step="0.5" value="${p[0]}"></label>
          <label>Z <input id="re-pz" type="number" step="0.5" value="${p[1]}"></label></div>` : ''}
        <div class="buttons"><button id="re-delpt"${p ? '' : ' disabled'}>Delete point</button>
          <button id="re-split"${p && st.pt > 0 && st.pt < r.points.length - 1 ? '' : ' disabled'}>Split here</button>
          <button id="re-rev">Reverse</button>
          <button id="re-switch" title="Roads are decals (and meshes with Roads as meshes); ribbons are meshes only">${st.sel.key === 'roads' ? 'Make mesh only' : 'Make a road decal'}</button>
          <button id="re-del">Delete road</button></div>
        ${extra.length ? `<p class="hint">Also has ${extra.map(esc).join(', ')} (kept as they are; a mod's own tools may read them).</p>` : ''}`
        : ''}
      <div class="buttons"><button id="re-reload" title="Read the file again (unsaved road edits are lost)">Reload roads</button></div>`;
    const on = (id, ev, f) => { const el = $(id); if (el) el[ev] = f; };
    const field = (label, f) => (e) => edit(label, () => f(e.target));
    on('re-mesh', 'onchange', field('Roads as meshes', (t) => { d.mesh = t.checked; }));
    on('re-junctions', 'onchange', field('Junction surfaces', (t) => { d.junctions = t.checked; }));
    on('re-jtex', 'onchange', field('Junction texture', (t) => { d.junction_texture = t.value.trim() || null; }));
    if (r) {
      on('re-tex', 'onchange', field('Road texture', (t) => { if (t.value.trim()) r.texture = t.value.trim(); }));
      on('re-span', 'onchange', field('Road width', (t) => { r.span = Math.max(1, Math.min(200, +t.value || 25)); }));
      on('re-kind', 'onchange', field('Road kind', (t) => { if (t.value) r.kind = t.value; else delete r.kind; }));
      on('re-prio', 'onchange', (e) => {
        edit('Road priority', () => { const v = +e.target.value || 0; if (v) r.priority = v; else delete r.priority; });
        redrawRoad(st.sel.key, st.sel.i);
      });
      const setPt = (axis) => (e) => {
        const [ox, oz] = r.points[st.pt];
        const v = +e.target.value;
        edit('Moved a road point', () => {
          for (const key of ['roads', 'ribbons']) {
            for (const o of d[key]) {
              o.points = o.points.map(([px, pz]) => Math.hypot(px - ox, pz - oz) <= SAME
                ? (axis ? [px, v] : [v, pz]) : [px, pz]);
            }
          }
          for (const j of d.junctions_at) if (Math.hypot(j.x - ox, j.z - oz) <= SAME) j[axis ? 'z' : 'x'] = v;
        });
        drawAll();
      };
      on('re-px', 'onchange', setPt(0));
      on('re-pz', 'onchange', setPt(1));
      on('re-delpt', 'onclick', deletePoint);
      on('re-split', 'onclick', splitAtPoint);
      on('re-rev', 'onclick', reverse);
      on('re-switch', 'onclick', switchKind);
      on('re-del', 'onclick', () => { if (confirm('Delete this road? (Undo brings it back.)')) deleteRoad(); });
    }
    on('re-reload', 'onclick', () => {
      if (st.dirty && !confirm('Unsaved road edits are lost. Read the roads again?')) return;
      reset();
      load();
    });
  }

  function show(on) {
    group.visible = on;
    if (on) load(); else { st.drag = null; }
  }
  function reset() {
    st.doc = null; st.map = null; st.sel = null; st.pt = null; st.drag = null; st.dirty = false;
    for (const key of ['roads', 'ribbons']) { for (const l of st.lines[key]) if (l) group.remove(l); st.lines[key] = []; }
    for (const m of [marks, jmarks]) if (m) group.remove(m);
    marks = jmarks = null;
  }
  function saveBody() {
    if (!st.dirty || !st.doc) return null;
    const d = st.doc;
    return {map: st.map, roads: d.roads, ribbons: d.ribbons, mesh: d.mesh, junctions: d.junctions,
            junction_texture: d.junction_texture, junctions_at: d.junctions_at};
  }
  function saved() {
    const was = st.dirty;
    st.dirty = false;
    if (was) panel();
    return was;
  }

  return {show, load, down, move, up, saveBody, saved, reset, addRoad, deletePoint,
          loaded: () => !!st.doc, dragging: () => !!st.drag};
}
