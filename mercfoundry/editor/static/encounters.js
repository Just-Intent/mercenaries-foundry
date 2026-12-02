// Squads and spawn points in the Foundry editor.
//
// An encounter has named spawn point sets ("points": {"A": [[x, y, z], ...]})
// and squads, each using some of the sets and holding members: copies of a
// template ("from") placed at a position and heading ("yaw"). The game's own
// encounters are shown read-only; the mod's (in its encounters/*.json layers)
// can be edited and created.
import * as THREE from 'three';

const MEMBER_GEO = new THREE.CapsuleGeometry(0.4, 1.0, 4, 8).translate(0, 0.9, 0);
const NOSE_GEO = new THREE.BoxGeometry(0.25, 0.25, 0.5).translate(0, 1.45, -0.45);   // faces the heading
const POINT_GEO = new THREE.ConeGeometry(0.7, 1.6, 10).rotateX(Math.PI).translate(0, 0.8, 0);
const COLOURS = {'game-member': 0x8fb8ff, 'mod-member': 0xff5ad7, 'game-point': 0xd8c060,
                 'mod-point': 0xff9a3c, selected: 0xffffff};

export function createEncounters(ctx) {
  const {scene, gizmo, heightAt, threePos, gamePos, status, $} = ctx;
  const group = new THREE.Group();
  scene.add(group);
  const mats = {};
  // The game's spawn points are many (hundreds on a map): small and faint.
  const mat = (key) => (mats[key] ||= new THREE.MeshLambertMaterial(
    key === 'game-point' ? {color: COLOURS[key], transparent: true, opacity: 0.45, depthWrite: false}
                         : {color: COLOURS[key]}));
  const st = {map: null, game: [], mod: [], templates: [], selected: null, dirty: new Set(), gameDirty: new Set(),
              place: null, show: true, wholeSquad: true};
  // What can be edited: everything of the mod's, including squads it adds to
  // the game's encounters ("added"); of the game's, spawn points only (members
  // are world objects, moved as objects; squads and encounters stay).
  const ours = (sel) => sel && (sel.source === 'mod' || sel.added);
  const editable = (sel) => sel && (ours(sel) || (sel.source === 'game' && !sel.member && sel.set !== undefined));

  // The squad picker: templates the running game has loaded here first (the
  // game can spawn those live), then the rest.
  function fillTemplates() {
    const loaded = new Set((st.loaded || []).map((n) => n.toLowerCase()));
    const label = (x) => `${loaded.has(x.name.toLowerCase()) ? 'loaded here, ' : ''}${x.type}${x.faction ? ', ' + x.faction : ''} (${x.model})`;
    const list = [...st.templates].sort((a, b) => loaded.has(b.name.toLowerCase()) - loaded.has(a.name.toLowerCase()));
    $('templates').innerHTML = list.map((x) => `<option value="${x.name}">${label(x)}</option>`).join('');
  }
  function setLoaded(names) {
    st.loaded = names;
    fillTemplates();
    status(`The game has ${names.length} templates loaded here; they're first in the squad list.`);
  }

  // ---------------------------------------------------------------- data access
  // A selection: {source, file, enc, squad?, member?, set?, index?}.
  function all() {
    const out = [];
    for (const enc of st.game) out.push({source: 'game', file: null, layer: enc.layer, enc});
    for (const f of st.mod) for (const enc of f.encounters) out.push({source: 'mod', file: f.file, layer: f.layer, enc});
    return out;
  }
  const same = (a, b) => a && b && a.enc === b.enc && a.member === b.member && a.set === b.set && a.index === b.index;

  // ---------------------------------------------------------------- drawing
  function rebuild() {
    group.clear();
    if (!st.show) return;
    for (const {source, file, layer, enc} of all()) {
      for (const [set, pts] of Object.entries(enc.points || {})) {
        pts.forEach((p, index) => {
          const sel = {source, file, layer, enc, set, index};
          const m = new THREE.Mesh(POINT_GEO, mat(same(sel, st.selected) ? 'selected' : `${source}-point`));
          m.position.copy(threePos(p));
          if (source === 'game') m.scale.setScalar(0.5);
          m.userData.pick = sel;
          group.add(m);
        });
      }
      for (const squad of enc.squads || []) {
        for (const member of squad.members || []) {
          const sel = squad.file ? {source, file: squad.file, added: true, layer, enc, squad, member}
                                 : {source, file, layer, enc, squad, member};
          const key = same(sel, st.selected) ? 'selected' : `${source}-member`;
          const g = new THREE.Group();
          g.add(new THREE.Mesh(MEMBER_GEO, mat(key)), new THREE.Mesh(NOSE_GEO, mat(key)));
          g.position.copy(threePos(member.position));
          g.rotation.y = THREE.MathUtils.degToRad(member.yaw || 0);
          for (const c of g.children) c.userData.pick = sel;
          g.userData.pick = sel;
          group.add(g);
          if (same(sel, st.selected)) sel.node = g;
        }
      }
    }
    if (st.selected && !st.selected.member) {
      st.selected.node = group.children.find((c) => same(c.userData.pick, st.selected));
    }
    const sel = st.selected;
    if (wholeSquad(sel)) {
      // The gizmo sits at the squad's middle: drag to move everyone, turn (E)
      // to turn the formation and every member's facing.
      const ms = sel.squad.members;
      const pivot = new THREE.Object3D();
      const mid = [0, 1, 2].map((k) => ms.reduce((s, m) => s + m.position[k], 0) / ms.length);
      pivot.position.copy(threePos(mid));
      pivot.userData.pick = sel;
      pivot.userData.squadPivot = {centre: pivot.position.clone(),
                                   members: ms.map((m) => ({m, at: threePos(m.position), yaw: m.yaw || 0}))};
      group.add(pivot);
      const turn = gizmo.getMode() === 'rotate';
      gizmo.showX = gizmo.showZ = !turn; gizmo.showY = true;
      gizmo.attach(pivot);
    } else if (editable(sel) && sel.node) {
      ctx.setMode('translate');
      gizmo.attach(sel.node);
    }
  }
  // A member of one of the mod's squads, with "Whole squad" on.
  const wholeSquad = (sel) => st.wholeSquad && ours(sel) && sel.member && sel.squad && (sel.squad.members || []).length > 1;

  // The squad pivot moved or turned: place every member from where it was.
  function squadMoved(pivot) {
    const {centre, members} = pivot.userData.squadPivot;
    const f = new THREE.Vector3(0, 0, 1).applyQuaternion(pivot.quaternion);
    const turn = Math.atan2(f.x, f.z), c = Math.cos(turn), s = Math.sin(turn);
    const shift = pivot.position.clone().sub(centre);
    for (const {m, at, yaw} of members) {
      const dx = at.x - centre.x, dz = at.z - centre.z;
      const x = centre.x + shift.x + dx * c + dz * s, z = centre.z + shift.z + dz * c - dx * s;
      const p = gamePos(new THREE.Vector3(x, 0, z));
      p[1] = Math.round(heightAt(p[0], p[2]) * 1000) / 1000;
      m.position = p;
      let h = (yaw + THREE.MathUtils.radToDeg(turn)) % 360;
      if (h < 0) h += 360;
      m.yaw = Math.round(h * 10) / 10;
      const node = group.children.find((g) => g.userData.pick && g.userData.pick.member === m && g !== pivot);
      if (node) { node.position.copy(threePos(p)); node.rotation.y = THREE.MathUtils.degToRad(m.yaw); }
    }
    markEdited(st.selected);
  }
  // A drag ended: move the members in the running game, and put the gizmo
  // back at the squad's (new) middle.
  function dragEnded() {
    const sel = st.selected;
    if (!wholeSquad(sel) || !(gizmo.object && gizmo.object.userData.squadPivot)) return;
    for (const m of sel.squad.members) ctx.live().moveNamed(m, m.name, m.position, m.yaw);
    rebuild();
    showPanel();
  }

  // ---------------------------------------------------------------- loading
  async function load(map) {
    select(null);
    const [r, t] = await Promise.all([fetch(`/api/encounters/${map}`), st.templates.length ? null : fetch('/api/templates')]);
    const doc = await r.json();
    if (!r.ok) throw new Error(doc.error || r.statusText);
    if (t) {
      st.templates = await t.json();
      fillTemplates();
    }
    st.map = map;
    st.game = doc.game;
    st.mod = doc.mod;
    st.dirty.clear();
    st.gameDirty.clear();
    rebuild();
    return st.game.length + st.mod.reduce((n, f) => n + f.encounters.length, 0);
  }

  // ---------------------------------------------------------------- selection
  function select(sel) {
    if (gizmo.object && gizmo.object.userData.pick) gizmo.detach();
    st.selected = sel;
    rebuild();
    showPanel();
  }

  function pick(ray) {
    if (st.place) return null;
    const hit = ray.intersectObjects(group.children, true)[0];
    if (!hit) return null;
    const sel = hit.object.userData.pick;
    return {distance: hit.distance, apply: () => { ctx.deselectOthers(); select({...sel}); }};
  }

  // Hover text for whatever is under the ray, or null.
  function hoverText(ray) {
    if (!st.show) return null;
    const hit = ray.intersectObjects(group.children, true)[0];
    if (!hit) return null;
    const sel = hit.object.userData.pick;
    const who = sel.source === 'game' ? 'game' : 'mod';
    if (sel.member) {
      return {distance: hit.distance, title: sel.member.name || '(squad member)',
              text: `${who} squad member of ${sel.squad.name}, encounter ${sel.enc.name}`};
    }
    return {distance: hit.distance, title: `Spawn point ${sel.set}${sel.index}`,
            text: `${who} encounter ${sel.enc.name}: where its squads appear`};
  }

  function moved(node) {
    const sel = st.selected;
    if (!editable(sel)) return;
    if (node.userData.squadPivot) { squadMoved(node); return; }
    const p = gamePos(node.position);
    if (sel.member) {
      sel.member.position = p;
      ctx.live().moveNamed(sel.member, sel.member.name, p, sel.member.yaw);
    } else {
      sel.enc.points[sel.set][sel.index] = p;
    }
    markEdited(sel);
    showPanel();
  }

  function edited(file) {
    st.dirty.add(file);
    ctx.setDirty(true);
  }
  function markEdited(sel) {
    if (sel.source === 'game' && !sel.added) { st.gameDirty.add(sel.enc); ctx.setDirty(true); }
    else edited(sel.file);
  }

  // ---------------------------------------------------------------- panel
  function showPanel() {
    const sel = st.selected;
    $('enc').hidden = !sel;
    if (!sel) return;
    const mod = ours(sel);
    if (sel.member) {
      $('enc-title').textContent = sel.member.name || '(unnamed member)';
      $('enc-what').textContent = `${mod ? 'Mod' : 'Game'} squad member`;
      $('enc-from').textContent = sel.member.from || sel.member.model || '';
    } else {
      $('enc-title').textContent = `Spawn point ${sel.set}${sel.index}`;
      $('enc-what').textContent = `${mod ? 'Mod' : 'Game'} spawn point (set ${sel.set})`;
      $('enc-from').textContent = '';
    }
    $('enc-name').textContent = sel.enc.name;
    $('enc-squad').textContent = sel.squad ? `${sel.squad.name} (spawn points: ${(sel.squad.points || []).join(', ') || 'none'})` : '';
    $('enc-layer').textContent = sel.layer;
    const p = sel.member ? sel.member.position : sel.enc.points[sel.set][sel.index];
    [$('ex').value, $('ey').value, $('ez').value] = p.map((v) => (+v).toFixed(2));
    $('eh-row').hidden = !sel.member;
    if (sel.member) $('eh').value = (sel.member.yaw || 0).toFixed(1);
    for (const id of ['ex', 'ey', 'ez', 'eh']) $(id).disabled = !editable(sel);
    for (const id of ['enc-add-member', 'enc-add-point', 'enc-delete', 'enc-delete-squad', 'enc-delete-enc']) $(id).hidden = !mod;
    if (editable(sel) && !mod) $('enc-add-point').hidden = $('enc-delete').hidden = false;
    $('enc-add-member').hidden = !mod || !sel.member;
    $('enc-delete-squad').hidden = !mod || !sel.squad;
    $('enc-turn-row').hidden = !mod || !sel.squad;
    // 0.435: a mod squad's size and a member's own properties
    $('enc-size-row').hidden = !mod || !sel.squad || !!sel.added;
    if (sel.squad) $('enc-size').value = sel.squad.size ?? '';
    $('enc-set-row').hidden = !mod || !sel.member;
    if (sel.member) $('enc-set').value = Object.entries(sel.member.set || {}).map(([k, v]) => `${k} = ${v}`).join('\n');
    $('enc-delete-enc').hidden = sel.source !== 'mod';
    $('enc-note').textContent = sel.added
      ? `The mod's squad in the game's encounter ${sel.enc.name}: its members are saved in encounters/${sel.file} `
        + `(which loads with the map), the squad added to the encounter when the mod builds. `
        + `Scripts send it with Squad_Command('${sel.enc.name}', '${sel.squad.name}', ...).`
      : mod
      ? `Saved in encounters/${sel.file}. A script loads the layer with Utility_ReadLevelFile('${sel.layer}') and sends squads with Squad_Command.`
      : sel.member ? 'A game squad member: move it as an object (click it with Squads hidden, or find it by name).'
      : `A game encounter's spawn point: drag it, add points to set ${sel.set} or delete them. Saved as `
        + `layout/${sel.layer}.encounter.changes.json. Squads move to these points when scripts send them.`;
  }

  function fromPanel() {
    const sel = st.selected;
    if (!editable(sel)) return;
    const p = [$('ex').value, $('ey').value, $('ez').value].map((v) => (v.trim() === '' ? NaN : +v));
    if (p.some((v) => !Number.isFinite(v))) return showPanel();
    if (sel.member) {
      sel.member.position = p;
      const h = +$('eh').value;
      if (Number.isFinite(h)) sel.member.yaw = Math.round(h * 10) / 10;
      ctx.live().moveNamed(sel.member, sel.member.name, p, sel.member.yaw);
    } else {
      sel.enc.points[sel.set][sel.index] = p;
    }
    markEdited(sel);
    select(sel);
  }

  function squadSize() {
    const sel = st.selected;
    if (!ours(sel) || !sel.squad) return;
    const n = Math.round(+$('enc-size').value);
    if ($('enc-size').value.trim() === '' || !(n > 0)) delete sel.squad.size; else sel.squad.size = n;
    markEdited(sel);
  }
  function memberSet() {
    const sel = st.selected;
    if (!ours(sel) || !sel.member) return;
    const set = Object.fromEntries($('enc-set').value.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
      const i = l.indexOf('=');
      return i < 0 ? [l, ''] : [l.slice(0, i).trim(), l.slice(i + 1).trim()];
    }).filter(([k]) => k));
    if (Object.keys(set).length) sel.member.set = set; else delete sel.member.set;
    markEdited(sel);
  }

  // ---------------------------------------------------------------- editing
  function names() {
    const out = new Set(ctx.objectNames());
    for (const {enc} of all()) for (const sq of enc.squads || []) for (const m of sq.members || []) out.add((m.name || '').toLowerCase());
    return out;
  }
  function freshName(base) {
    const taken = names();
    let k = 1;
    while (taken.has(`${base}${k}`.toLowerCase())) k++;
    return `${base}${k}`;
  }

  function addMember() {
    const sel = st.selected;
    if (!ours(sel) || !sel.member) return;
    const m = {...sel.member, position: [sel.member.position[0] + 2, 0, sel.member.position[2]],
               name: freshName(`${sel.enc.name}_${sel.squad.name}_`)};
    m.position[1] = Math.round(heightAt(m.position[0], m.position[2]) * 1000) / 1000;
    sel.squad.members.push(m);
    ctx.live().spawn(m.from, m.name, m.position, m.yaw);
    edited(sel.file);
    select({...sel, member: m});
  }

  function deleteSelected() {
    const sel = st.selected;
    if (!editable(sel)) return;
    if (sel.source === 'game' && !sel.added) {
      const pts = sel.enc.points[sel.set];
      if (pts.length <= 1) return status(`Set ${sel.set} needs a point: the game's squads name it`, true);
      pts.splice(sel.index, 1);
      markEdited(sel);
      select(null);
      return;
    }
    if (sel.member) {
      sel.squad.members = sel.squad.members.filter((m) => m !== sel.member);
      ctx.live().removeNamed(sel.member.name);
    } else {
      const pts = sel.enc.points[sel.set];
      pts.splice(sel.index, 1);
      if (!pts.length) {
        delete sel.enc.points[sel.set];
        for (const sq of sel.enc.squads || []) sq.points = (sq.points || []).filter((s) => s !== sel.set);
      }
    }
    edited(sel.file);
    select(null);
  }

  // Turn a whole squad about its middle: the formation and every member's
  // facing (game heading: forward is (sin h, cos h) in x, z).
  function turnSquad() {
    const sel = st.selected;
    const d = +$('enc-turn').value;
    if (!ours(sel) || !sel.squad || !Number.isFinite(d) || !d) return;
    const ms = sel.squad.members || [];
    if (!ms.length) return;
    const cx = ms.reduce((s, m) => s + m.position[0], 0) / ms.length;
    const cz = ms.reduce((s, m) => s + m.position[2], 0) / ms.length;
    const r = THREE.MathUtils.degToRad(d), c = Math.cos(r), s = Math.sin(r);
    for (const m of ms) {
      const dx = m.position[0] - cx, dz = m.position[2] - cz;
      const x = cx + dx * c + dz * s, z = cz + dz * c - dx * s;
      m.position = [Math.round(x * 1000) / 1000, Math.round(heightAt(x, z) * 1000) / 1000, Math.round(z * 1000) / 1000];
      m.yaw = Math.round((((m.yaw || 0) + d) % 360) * 10) / 10;
      ctx.live().moveNamed(m, m.name, m.position, m.yaw);
    }
    markEdited(sel);
    select(sel);
    status(`${sel.squad.name} turned ${d} degrees`);
  }

  function deleteSquad() {
    const sel = st.selected;
    if (!ours(sel) || !sel.squad) return;
    if (!confirm(`Delete squad ${sel.squad.name} and its ${sel.squad.members.length} members?`)) return;
    sel.enc.squads = sel.enc.squads.filter((s) => s !== sel.squad);
    for (const m of sel.squad.members) ctx.live().removeNamed(m.name);
    edited(sel.file);
    select(null);
  }

  function deleteEncounter() {
    const sel = st.selected;
    if (!sel || sel.source !== 'mod') return;
    if (!confirm(`Delete encounter ${sel.enc.name}, its squads and spawn points?`)) return;
    const f = st.mod.find((x) => x.file === sel.file);
    f.encounters = f.encounters.filter((e) => e !== sel.enc);
    for (const sq of sel.enc.squads || []) for (const m of sq.members || []) ctx.live().removeNamed(m.name);
    edited(sel.file);
    select(null);
  }

  // Click-to-place modes: a new spawn point, or a new squad.
  function startAddPoint() {
    const sel = st.selected;
    if (!editable(sel)) return;
    const set = sel.set || (sel.squad && (sel.squad.points || [])[0]) || Object.keys(sel.enc.points || {})[0] || 'A';
    st.place = {kind: 'point', sel, set};
    status(`Click the ground to add a spawn point to set ${set}; Esc cancels.`);
  }

  function startNewSquad(file) {
    // With one of the game's encounters selected, the squad can join it.
    const sel = st.selected;
    st.newFor = sel && sel.source === 'game' ? sel.enc : null;
    ctx.deselectOthers();
    select(null);
    const fresh = `${ctx.slug(ctx.modName())}_${st.map}.json`;
    const want = typeof file === 'string' ? file : null;
    const files = [...new Set([...st.mod.map((f) => f.file), ...ctx.layoutFiles(), fresh, ...(want ? [want] : [])])];
    $('sq-file').innerHTML = files.map((f) => `<option>${f}</option>`).join('');
    $('sq-file').value = want || files[0];
    fillEncounters();
    $('sq-name').value = 'Squad1';
    $('sq-count').value = 3;
    if (!$('sq-template').value) $('sq-template').value = 'template_A6_NK_Soldier';
    $('squad-form').hidden = false;
    ctx.live().askLoaded();
  }

  function fillEncounters() {
    const f = st.mod.find((x) => x.file === $('sq-file').value);
    const encs = f ? f.encounters.map((e) => e.name) : [];
    const game = st.newFor ? `<option value="game:">${st.newFor.name} (the game's, in ${st.newFor.layer})</option>` : '';
    $('sq-enc').innerHTML = game + encs.map((n) => `<option>${n}</option>`).join('') + '<option value="">New encounter...</option>';
    $('sq-enc-new-row').hidden = encs.length > 0 || !!st.newFor;
    $('sq-enc-new').value = `${ctx.slug(ctx.modName())}_enc1`.replace(/^(\d)/, 'e$1');
  }

  function placeSquad() {
    const template = $('sq-template').value.trim();
    if (!st.templates.some((t) => t.name.toLowerCase() === template.toLowerCase()) && !ctx.objectNames().has(template.toLowerCase())) {
      return status(`No template or named object called ${template}`, true);
    }
    const notLoaded = st.loaded && ctx.live().isOn() &&
      !st.loaded.some((n) => n.toLowerCase() === template.toLowerCase());
    const count = Math.max(1, Math.min(40, +$('sq-count').value || 1));
    const forGame = $('sq-enc').value === 'game:' && st.newFor;
    const encName = forGame ? st.newFor.name : $('sq-enc').value || $('sq-enc-new').value.trim();
    const squadName = $('sq-name').value.trim();
    if (!/^[A-Za-z0-9_]+$/.test(encName) || !/^[A-Za-z0-9_]+$/.test(squadName)) {
      return status('Encounter and squad names use letters, digits and _ only', true);
    }
    // A game encounter's squad: members in the mod's layer that loads with the map.
    const file = forGame ? (ctx.layerFile() || $('sq-file').value) : $('sq-file').value;
    st.place = {kind: 'squad', file, encName, squadName, template, count, game: forGame ? st.newFor : null};
    $('squad-form').hidden = true;
    status(`Click the ground to place ${count} member${count > 1 ? 's' : ''} of ${squadName}; Esc cancels.` +
           (notLoaded ? ` (${template} isn't loaded here: it shows in the game after a rebuild.)` : ''));
  }

  function placeClick(ray) {
    if (!st.place) return false;
    const hit = ray.intersectObject(ctx.terrain())[0];
    if (!hit) return true;
    const at = gamePos(hit.point);
    const pl = st.place;
    st.place = null;
    if (pl.kind === 'point') {
      const enc = pl.sel.enc;
      enc.points = enc.points || {};
      (enc.points[pl.set] ||= []).push(at);
      if (pl.sel.source === 'mod' && pl.sel.squad && !(pl.sel.squad.points || []).includes(pl.set)) {
        (pl.sel.squad.points ||= []).push(pl.set);
      }
      markEdited(pl.sel);
      select({...pl.sel, member: undefined, squad: pl.sel.squad, set: pl.set, index: enc.points[pl.set].length - 1});
      status('Spawn point added');
      return true;
    }
    // A new squad: members in a row across the view, facing the camera.
    let f = st.mod.find((x) => x.file === pl.file);
    if (!f) { f = {file: pl.file, layer: pl.file.replace(/\.json$/, ''), encounters: []}; st.mod.push(f); }
    let enc = pl.game || f.encounters.find((e) => e.name === pl.encName);
    if (!enc) {
      enc = {name: pl.encName, points: {A: [[at[0], at[1], at[2] - 10]]}, squads: []};
      enc.points.A[0][1] = Math.round(heightAt(at[0], at[2] - 10) * 1000) / 1000;
      f.encounters.push(enc);
    }
    if (enc.squads.some((s) => s.name === pl.squadName)) return status(`${pl.encName} already has a squad ${pl.squadName}`, true);
    const cam = ctx.camera.position;
    const toCam = Math.atan2(cam.x - hit.point.x, cam.z - hit.point.z);       // three.js angle to the camera
    const yaw = Math.round(THREE.MathUtils.radToDeg(toCam) * 10) / 10;   // facing the camera
    const side = new THREE.Vector3(Math.cos(toCam), 0, -Math.sin(toCam));
    const back = new THREE.Vector3(-Math.sin(toCam), 0, -Math.cos(toCam));    // away from the camera
    const squad = {name: pl.squadName, points: Object.keys(enc.points || {}).slice(0, 1), members: []};
    if (pl.game) squad.file = pl.file;
    enc.squads.push(squad);
    // Rows of up to 8, 2.5 m apart, the first row where you clicked.
    const perRow = Math.min(pl.count, 8);
    for (let i = 0; i < pl.count; i++) {
      const row = Math.floor(i / perRow), col = i % perRow;
      const inRow = Math.min(perRow, pl.count - row * perRow);
      const p = hit.point.clone().addScaledVector(side, (col - (inRow - 1) / 2) * 2.5).addScaledVector(back, row * 2.5);
      const g = gamePos(p);
      g[1] = Math.round(heightAt(g[0], g[2]) * 1000) / 1000;
      // Each name is fresh against the members already added.
      squad.members.push({from: pl.template, name: freshName(`${pl.encName}_${pl.squadName}_`), position: g, yaw});
    }
    for (const m of squad.members) ctx.live().spawn(m.from, m.name, m.position, m.yaw);
    edited(pl.file);
    select(pl.game ? {source: 'game', added: true, file: pl.file, layer: enc.layer, enc, squad, member: squad.members[0]}
                   : {source: 'mod', file: f.file, layer: f.layer, enc, squad, member: squad.members[0]});
    status(`${pl.squadName} placed with ${pl.count} members`);
    return true;
  }

  function cancelPlace() {
    st.place = null;
    $('squad-form').hidden = true;
  }

  // ---------------------------------------------------------------- saving
  function saveBody() {
    if (!st.dirty.size && !st.gameDirty.size) return null;
    const files = {};
    for (const file of st.dirty) {
      const f = st.mod.find((x) => x.file === file);
      files[file] = f ? f.encounters : [];
    }
    const game = [...st.gameDirty].map((enc) => ({layer: enc.layer, name: enc.name, points: enc.points}));
    // The mod's squads in the game's encounters, by the file that keeps them.
    const gameSquads = {};
    for (const file of st.dirty) {
      gameSquads[file] = [];
      for (const enc of st.game) {
        for (const sq of enc.squads || []) {
          if (sq.file === file) {
            gameSquads[file].push({layer: enc.layer, encounter: enc.name, name: sq.name, points: sq.points || [],
                                   members: sq.members});
          }
        }
      }
    }
    return {map: st.map, files, game, game_squads: gameSquads};
  }

  function saved() { st.dirty.clear(); st.gameDirty.clear(); }

  // ---------------------------------------------------------------- undo
  // Encounters are plain data: the whole of it before and after an edit is
  // one undo step on the editor's history. Putting a state back marks
  // whatever differs as changed (so an undo after saving is saved again).
  const snapState = () => JSON.stringify({game: st.game, mod: st.mod});
  const gameKey = (e) => `${e.layer}:${e.name}`;
  function putState(json) {
    const next = JSON.parse(json);
    const was = {game: st.game, mod: st.mod};
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    for (const f of next.mod) {
      const old = was.mod.find((x) => x.file === f.file);
      if (!old || !same(old, f)) st.dirty.add(f.file);
    }
    for (const f of was.mod) if (!next.mod.find((x) => x.file === f.file)) st.dirty.add(f.file);
    const dirtyKeys = new Set([...st.gameDirty].map(gameKey));
    st.gameDirty.clear();
    next.game.forEach((e, i) => {
      const old = was.game[i];
      if (!old) return;
      if (dirtyKeys.has(gameKey(e)) || !same(old.points, e.points)) st.gameDirty.add(e);
      // the mod's squads in the game's encounters: their files
      if (!same(old.squads, e.squads)) for (const sq of [...(old.squads || []), ...(e.squads || [])]) if (sq.file) st.dirty.add(sq.file);
    });
    st.game = next.game;
    st.mod = next.mod;
    st.selected = null;
    if (gizmo.object && gizmo.object.userData.pick) gizmo.detach();
    ctx.setDirty(true);
    rebuild();
    showPanel();
  }
  const undoable = (what, fn) => (...args) => {
    const before = snapState();
    const r = fn(...args);
    const done = () => {
      const after = snapState();
      if (after !== before && ctx.remember) ctx.remember(what, () => putState(before), () => putState(after));
    };
    if (r && typeof r.then === 'function') return r.then((v) => { done(); return v; });
    done();
    return r;
  };
  let dragBefore = null;
  function dragStart() { dragBefore = snapState(); }
  function dragStop() {
    if (dragBefore === null || !ctx.remember) return;
    const before = dragBefore, after = snapState();
    dragBefore = null;
    if (after !== before) ctx.remember('Moved a squad member or spawn point', () => putState(before), () => putState(after));
  }

  function find(q) {
    q = q.toLowerCase();
    // A squad: "encounter:squad", or a squad's name.
    const [qe, qs] = q.includes(':') ? q.split(':', 2) : [null, q];
    for (const s of all()) {
      if (qe !== null && s.enc.name.toLowerCase() !== qe) continue;
      const sq = (s.enc.squads || []).find((x) => x.name.toLowerCase() === qs && (x.members || []).length);
      if (sq) return {...s, ...(sq.file ? {file: sq.file, added: true} : {}), squad: sq, member: sq.members[0], at: sq.members[0].position};
    }
    for (const s of all()) {
      if (s.enc.name.toLowerCase().includes(q)) {
        const sq = (s.enc.squads || []).find((x) => (x.members || []).length);
        if (sq) return {...s, squad: sq, member: sq.members[0], at: sq.members[0].position};
        const set = Object.keys(s.enc.points || {})[0];
        if (set) return {...s, set, index: 0, at: s.enc.points[set][0]};
      }
      for (const sq of s.enc.squads || []) {
        for (const m of sq.members || []) {
          if ((m.name || '').toLowerCase().includes(q)) return {...s, squad: sq, member: m, at: m.position};
        }
      }
    }
    return null;
  }

  // ---------------------------------------------------------------- wiring
  // the edits, each one undo step
  addMember = undoable('Added a squad member', addMember);
  turnSquad = undoable('Turned a squad', turnSquad);
  deleteSelected = undoable('Deleted a squad member or spawn point', deleteSelected);
  deleteSquad = undoable('Deleted a squad', deleteSquad);
  deleteEncounter = undoable('Deleted an encounter', deleteEncounter);
  fromPanel = undoable('Changed a squad member or spawn point', fromPanel);
  squadSize = undoable('Changed a squad\'s size', squadSize);
  memberSet = undoable('Changed a squad member\'s properties', memberSet);
  placeClick = undoable('Placed a squad or spawn point', placeClick);
  $('new-squad').onclick = startNewSquad;
  $('sq-file').addEventListener('change', fillEncounters);
  $('sq-enc').addEventListener('change', () => { $('sq-enc-new-row').hidden = $('sq-enc').value !== ''; });
  $('sq-place').onclick = placeSquad;
  $('sq-cancel').onclick = cancelPlace;
  $('enc-add-member').onclick = addMember;
  $('enc-turn-squad').onclick = turnSquad;
  $('enc-whole').onchange = () => { st.wholeSquad = $('enc-whole').checked; rebuild(); };
  $('enc-mode-move').onclick = () => ctx.setMode('translate');
  $('enc-mode-turn').onclick = () => ctx.setMode('rotate');
  $('enc-add-point').onclick = startAddPoint;
  $('enc-delete').onclick = deleteSelected;
  $('enc-delete-squad').onclick = deleteSquad;
  $('enc-delete-enc').onclick = deleteEncounter;
  for (const id of ['ex', 'ey', 'ez', 'eh']) $(id).addEventListener('change', fromPanel);
  $('enc-size').addEventListener('change', () => squadSize());
  $('enc-set').addEventListener('change', () => memberSet());
  $('show-squads').addEventListener('change', (e) => { st.show = e.target.checked; if (!st.show) select(null); rebuild(); });

  return {
    load, pick, select, moved, dragEnded, placeClick, hoverText, cancelPlace, saveBody, saved, find, deleteSelected, setLoaded,
    dragStart, dragStop,
    isPlacing: () => !!st.place,
    // Names search can find: encounters and their squads ("encounter:squad").
    names: () => all().flatMap((s) => [s.enc.name, ...(s.enc.squads || []).map((q) => `${s.enc.name}:${q.name}`)]),
    startNewSquad,
    files: () => st.mod.map((f) => f.file),
    hasSelection: () => !!st.selected,
    templates: () => st.templates,
  };
}
