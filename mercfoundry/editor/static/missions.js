// Missions: contracts made in the editor. A mission is
// missions/<map>_<faction><n>.json (title, description, briefing mail, fee and
// objectives) plus its layer, encounters/<same name>.json, where its squads and
// zones go (the mission loads it). With objectives and no script of the mod's
// own, the build writes the mission's script: main objectives one after
// another, bonus objectives alongside, then the contract completes. A mission
// giver offers it: a contact at the faction's HQ, someone placed on the map,
// or no one (started by the Lua line).
import * as THREE from 'three';

export function createMissions(ctx) {
  const {$, status, setDirty} = ctx;
  const st = {map: null, list: [], next: {}, current: null, dirty: false, start: null,
              giver: {mode: 'hq'}};

  // ---------------------------------------------------------------- placed points
  // Markers you place, drag over the ground and turn with the gizmo: the
  // player's start (a yellow arrow) and a placed mission giver (a cyan figure
  // with an arrow). Each points along +z, the game's forward at heading 0.
  function makeMarker(kind, colour, figure) {
    const g = new THREE.Group();
    const mat = new THREE.MeshLambertMaterial({color: colour});
    const body = figure
      ? new THREE.Mesh(new THREE.CapsuleGeometry(0.45, 1.1, 4, 10), mat)
      : new THREE.Mesh(new THREE.CylinderGeometry(0.25, 0.25, 3, 8), mat);
    body.position.y = figure ? 1.0 : 1.5;
    const arrow = new THREE.Mesh(new THREE.ConeGeometry(figure ? 0.5 : 0.8, figure ? 1.2 : 2, 12), mat);
    arrow.rotation.x = Math.PI / 2;
    arrow.position.set(0, figure ? 2.6 : 3.2, figure ? 0.4 : 0.6);
    // A larger see-through shell, so the marker is easy to click from afar.
    const hit = new THREE.Mesh(new THREE.CylinderGeometry(1.6, 1.6, 4.2, 10),
                               new THREE.MeshBasicMaterial({transparent: true, opacity: 0, depthWrite: false}));
    hit.position.y = 2.1;
    g.add(body, arrow, hit);
    g.userData.missionMarker = kind;
    g.visible = false;
    ctx.scene.add(g);
    return g;
  }
  const markers = {start: makeMarker('start', 0xffd23f, false), giver: makeMarker('giver', 0x3fd7ff, true)};
  // The point a marker stands for: {position, heading}, or null.
  const pointOf = (kind) => kind === 'start' ? st.start
    : (st.giver.mode === 'placed' && st.giver.position ? st.giver : null);
  const describe = (p) => `At ${p.position.map((v) => (+v).toFixed(1)).join(', ')}, facing ${(+p.heading || 0).toFixed(0)} degrees.`;

  function drawMarker(kind) {
    const p = pointOf(kind), m = markers[kind];
    m.visible = !!p && !$('missions').hidden;
    if (!m.visible) ctx.release(m);
    if (!p) return;
    m.position.copy(ctx.threePos(p.position));
    m.rotation.set(0, THREE.MathUtils.degToRad(+p.heading || 0), 0);
  }
  function drawStart() {
    drawMarker('start');
    const s = st.start;
    $('ms-start-at').textContent = s ? describe(s) : 'Not set: the player begins where the contract leaves them (the HQ).';
    if (s) $('ms-start-heading').value = +s.heading || 0;
  }
  function drawReturn() {
    const r = st.returnTo;
    const mode = !r ? 'stay' : typeof r === 'string' ? 'hq' : 'spot';
    $('ms-return-mode').value = mode;
    $('ms-return-hq').hidden = mode !== 'hq';
    $('ms-return-spot').hidden = mode !== 'spot';
    if (mode === 'hq') $('ms-return-hq').value = r;
    if (mode === 'spot') {
      $('ms-return-heading').value = +r.heading || 0;
      $('ms-return-at').textContent = r.position ? r.position.map((v) => (+v).toFixed(1)).join(', ') : '';
    }
  }
  function drawGiver() {
    const g = st.giver;
    $('ms-giver-mode').value = g.mode;
    $('ms-giver-who').hidden = g.mode === 'none' || g.mode === 'interior';
    $('ms-giver-placed').hidden = g.mode !== 'placed';
    $('ms-giver-interior').hidden = !(g.mode === 'interior' || (g.mode === 'placed' && g.interior));
    $('ms-giver-room').checked = !!g.interior;
    $('ms-giver-map-row').hidden = g.mode === 'none' || g.mode === 'sequence';
    $('ms-giver-map').value = g.map || '';
    $('ms-mission-ids').innerHTML = st.list.map((x) => `<option value="${x.id}">${esc(x.doc.title || '')}</option>`).join('');
    $('ms-giver-int-faction').value = g.interior || 'allies';
    $('ms-giver-briefing').value = g.briefing || '';
    $('ms-req-suit').value = (st.requiresCards && st.requiresCards.suit) || 'clubs';
    $('ms-req-cards').querySelectorAll('[data-card]').forEach((b) => {
      b.checked = !!(st.requiresCards && (st.requiresCards.cards || []).map(String).includes(b.dataset.card));
    });
    $('ms-giver-template').value = g.template || '';
    $('ms-giver-side').value = g.side || 'civ';
    $('ms-giver-marker').value = g.marker || 'gold';
    $('ms-giver-stay').checked = !!g.stay;
    $('ms-giver-invincible').checked = !!g.invincible;
    $('ms-giver-lose').checked = !!g.lose_if_killed;
    $('ms-giver-requires').hidden = g.mode === 'none' || g.mode === 'sequence';   // the sequence decides when
    // Other missions of this map, as "Available after" ticks.
    const others = st.list.filter((x) => !st.current || x.id !== st.current.id);
    $('ms-requires').innerHTML = others.map((x) => `<label class="ms-req"><input type="checkbox" data-req="${x.id}"
        ${(st.requires || []).includes(x.id) ? 'checked' : ''}> ${x.id}: ${esc(x.doc.title || '(untitled)')}</label>`).join('')
      // a milestone (mod.json) or another map's contract, as the file has it
      + (st.requires || []).filter((r) => !others.some((x) => x.id === r)).map((r) => `<label class="ms-req"><input type="checkbox"
        data-req="${esc(r)}" checked> ${esc(r)}</label>`).join('')
      || '<span class="hint">No other missions on this map yet.</span>';
    $('ms-giver-name').value = g.name || '';
    $('ms-giver-prompt').value = g.prompt || '';
    $('ms-giver-at').textContent = g.position ? describe(g) : 'Not placed yet: Set here puts them in the middle of the view.';
    if (g.position) $('ms-giver-heading').value = +g.heading || 0;
    drawMarker('giver');
  }

  // Grabbing a marker: the gizmo on it, and how to use it.
  function grab(kind) {
    if (!pointOf(kind)) return status(kind === 'start' ? 'Set the start first' : 'Place the giver first (Set here)', true);
    drawMarker(kind);
    ctx.grab(markers[kind]);
    status(`${kind === 'start' ? 'Player start' : 'Mission giver'} selected: drag the arrows to move it; `
           + 'press E and drag the ring to turn it; W to move again');
  }
  // Clicking a marker grabs it; dragging moves it over the ground, turning sets the heading.
  function pick(ray) {
    let best = null;
    for (const [kind, m] of Object.entries(markers)) {
      if (!m.visible) continue;
      const h = ray.intersectObject(m, true)[0];
      if (h && (!best || h.distance < best.distance)) {
        best = {distance: h.distance, apply: () => grab(kind)};
      }
    }
    return best;
  }
  function markerMoved(m) {
    const kind = m.userData.missionMarker, p = pointOf(kind);
    if (!p) return;
    const g = ctx.gamePos(m.position);
    const y = ctx.groundAt(g[0], g[2]);
    m.position.y = ctx.threePos([g[0], y, g[2]]).y;
    p.position = [g[0], y, g[2]].map((v) => Math.round(v * 100) / 100);
    const f = new THREE.Vector3(0, 0, 1).applyQuaternion(m.quaternion);   // forward: (sin h, cos h)
    let h = THREE.MathUtils.radToDeg(Math.atan2(f.x, f.z));
    if (h < 0) h += 360;
    p.heading = Math.round(h);
    m.rotation.set(0, THREE.MathUtils.degToRad(p.heading), 0);
    if (kind === 'start') { $('ms-start-at').textContent = describe(p); $('ms-start-heading').value = p.heading; }
    else { $('ms-giver-at').textContent = describe(p); $('ms-giver-heading').value = p.heading; }
    edited();
  }

  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));

  // ---------------------------------------------------------------- loading
  async function load(map) {
    st.map = map;
    const r = await fetch(`/api/missions/${map}`);
    const doc = await r.json();
    if (!r.ok) throw new Error(doc.error || r.statusText);
    st.list = doc.missions;
    st.next = doc.next;
    st.arc = doc.arc || map;           // a new map's missions are in SW's arc
    st.shared = {squads: doc.squads || [], zones: doc.zones || [], paths: doc.paths || [], sets: doc.sets || {}};
    st.hq = doc.hq || {};
    if (st.current) st.current = st.list.find((m) => m.id === st.current.id) || null;
    fill();
  }

  function show(on) {
    $('missions').hidden = !on;
    $('missions-mode').classList.toggle('on', on);
    drawMarker('start');
    drawMarker('giver');
    if (on && st.map) load(st.map).catch((e) => status(e.message, true));
  }

  function fill() {
    $('ms-list').innerHTML = st.list.map((m) => `<option value="${m.id}">${m.id}: ${esc(m.doc.title || '(untitled)')}</option>`)
      .join('') + '<option value="">New mission...</option>';
    $('ms-list').value = st.current ? st.current.id : '';
    showCurrent();
  }

  // The mission file's "contact" as the panel's giver: false is no one; one
  // with a position is placed on the map; anything else is the HQ contact.
  // With "hq" the faction's own HQ bouncer offers it in its contract sequence
  // (and an HQ contact as well unless "contact" is false).
  function giverFrom(contact, hq) {
    if (hq && typeof hq === 'object') {
      const c = contact && typeof contact === 'object' ? contact : {};
      return {mode: 'sequence', after: +hq.after || 0, chapter: hq.chapter ?? null, contact: contact !== false,
              name: c.name || '', prompt: c.prompt || ''};
    }
    if (contact === false) return {mode: 'none'};
    const c = contact && typeof contact === 'object' ? contact : {};
    // an HQ interior's briefing: the giver itself (no position), or the room a
    // placed giver takes the player into (retail's ace bouncer)
    const room = c.interior ? {interior: c.interior,
      briefing: (c.briefing || []).map((l) => (typeof l === 'string' ? l : (l.speaker ? `${l.speaker}: ${l.text || ''}` : (l.text || '')))).join('\n')} : {};
    if (c.interior && !c.position) return {mode: 'interior', map: c.map || '', ...room};
    return {mode: c.position ? 'placed' : 'hq', map: c.map || '', ...room, template: c.template || '', name: c.name || '', prompt: c.prompt || '',
            side: c.side || 'civ', marker: c.marker || 'gold',
            stay: !!c.stay, invincible: !!c.invincible, lose_if_killed: !!c.lose_if_killed,
            position: c.position || null, heading: c.heading || 0};
  }

  // "In the faction's HQ contract sequence": which of the faction's retail
  // contracts on this map it follows (the server lists the points the HQ
  // reaches, hqsequence.plan), and whether an HQ contact offers it too.
  // Runs after drawGiver, which shows the contact's fields for any mode but none.
  function drawSequence() {
    const g = st.giver, on = g.mode === 'sequence';
    $('ms-giver-seq').hidden = !on;
    if (!on) return;
    $('ms-giver-who').hidden = !g.contact;
    $('ms-giver-contact').checked = !!g.contact;
    const faction = st.current ? st.current.faction : $('ms-faction').value;
    const points = ((st.hq || {})[faction] || {}).points || [];
    if (!points.length) {
      $('ms-giver-after').innerHTML = '<option value="">(none on this map)</option>';
      $('ms-giver-seq-hint').textContent = 'The HQ bouncers offer no contracts on this map.';
      return;
    }
    const p = points.find((x) => x.after === g.after && x.chapter === g.chapter)
      || points.find((x) => x.after === g.after && x.default) || points.find((x) => x.default) || points[0];
    g.after = p.after;
    g.chapter = p.chapter;
    $('ms-giver-after').innerHTML = points.map((x) => `<option value="${x.after}:${x.chapter}" ${x === p ? 'selected' : ''}>`
      + `${esc(x.label)}</option>`).join('');
    $('ms-giver-seq-hint').textContent = `The ${faction} HQ bouncer offers it at this point, before its next contract `
      + 'on this map, and waits there until it is done. If the chapter ends first, it is skipped.';
  }

  function showCurrent() {
    if (undoTimer) flushUndo();
    const m = st.current;
    const isNew = !m;
    $('ms-new').hidden = !isNew;
    $('ms-file-tools').hidden = isNew;
    $('ms-faction').disabled = !isNew;
    if (isNew) {
      $('ms-faction').value = $('ms-faction').value || 'allies';
      $('ms-number').textContent = `${st.arc}_${$('ms-faction').value}${st.next[$('ms-faction').value] || 9}`;
      for (const id of ['ms-title', 'ms-description', 'ms-briefing']) $(id).value = '';
      $('ms-fee').value = 50000;
      $('ms-bonus').value = 0;
      $('ms-debug').checked = false;
      $('ms-keep-hostile').checked = false;
      st.returnTo = null;
      st.testFrom = 0;
      for (const f of MOOD_FACTIONS) $(`ms-mood-${f}`).value = f === $('ms-faction').value ? 20 : '';
      st.objectives = [];
      st.fails = [];
      st.radio = [];
      st.music = [];
      st.weather = [];
      st.orders = [];
      st.actions = [];
      st.waves = [];
      st.support = [];
      st.unlocks = [];
      st.removeRaw = [];
      $('ms-done-subject').value = '';
      $('ms-done-body').value = '';
      for (const id of ['ms-mail-subject', 'ms-mail-sender', 'ms-closes', 'ms-intel-suit', 'ms-intel-mark', 'ms-delete-mails', 'ms-remove']) $(id).value = '';
      $('ms-deck-mail').checked = true;
      st.start = null;
      st.giver = {mode: 'hq'};
      st.requires = [];
      st.requiresCards = null;
    } else {
      $('ms-faction').value = m.faction;
      $('ms-number').textContent = m.id;
      $('ms-title').value = m.doc.title || '';
      $('ms-description').value = m.doc.description || '';
      $('ms-briefing').value = (m.doc.mail || {}).body || '';
      $('ms-fee').value = (m.doc.ini || {}).ContractFee ?? 50000;
      $('ms-bonus').value = (m.doc.ini || {}).BonusFee ?? 0;
      $('ms-debug').checked = !!m.doc.debug;
      $('ms-keep-hostile').checked = !!m.doc.keep_if_hostile;
      st.returnTo = m.doc.return_to ?? null;
      st.testFrom = +m.doc.test_from || 0;
      for (const f of MOOD_FACTIONS) $(`ms-mood-${f}`).value = (m.doc.mood || {})[f] || '';
      st.objectives = (m.doc.objectives || []).map((o) => ({...o}));
      st.fails = (m.doc.fail || []).map((c) => ({...c}));
      st.radio = (m.doc.radio || []).map((r) => ({...r}));
      st.music = (m.doc.music || []).map((x) => ({...x}));
      st.weather = (m.doc.weather || []).map((x) => ({...x}));
      st.orders = (m.doc.orders || []).map((o) => ({...o}));
      st.actions = (m.doc.actions || []).map((a) => ({...a}));
      st.waves = (m.doc.waves || []).map((w) => ({...w}));
      st.support = (m.doc.support || []).map((s) => ({...s}));
      st.unlocks = [...(m.doc.unlocks || [])];
      $('ms-done-subject').value = (m.doc.done_mail || {}).subject || '';
      $('ms-done-body').value = (m.doc.done_mail || {}).body || '';
      const mail = m.doc.mail || {};
      $('ms-mail-subject').value = mail.subject && mail.subject !== `Contract: '${m.doc.title || m.id}'` ? mail.subject : '';
      $('ms-mail-sender').value = mail.sender && mail.sender !== 'mail.senders.techgal' ? mail.sender : '';
      const ca = m.doc.closes_after;
      $('ms-closes').value = (Array.isArray(ca) ? ca : ca ? [ca] : []).join(', ');
      const ri = m.doc.requires_intel;
      $('ms-intel-suit').value = (typeof ri === 'string' ? ri : (ri && ri.suit)) || '';
      $('ms-intel-mark').value = ri && typeof ri === 'object' && ri.mark ? ri.mark : '';
      $('ms-deck-mail').checked = m.doc.deck_mail !== false;
      $('ms-delete-mails').value = (m.doc.delete_mails || []).join(', ');
      // 0.512: entries may be {"targets": [...], "when", "near", "far"}: shown as names, kept as they are
      st.removeRaw = m.doc.remove || [];
      $('ms-remove').value = removeNames(st.removeRaw).join(', ');
      st.start = m.doc.start ? {...m.doc.start} : null;
      st.giver = giverFrom(m.doc.contact, m.doc.hq);
      st.requires = [...(m.doc.requires || [])];
      st.requiresCards = m.doc.requires_cards ? {suit: m.doc.requires_cards.suit, cards: [...(m.doc.requires_cards.cards || [])]} : null;
    }
    $('ms-layer-tools').hidden = false;
    drawSupport();
    drawUnlocks();
    drawStart();
    drawGiver();
    drawReturn();
    drawSequence();
    $('ms-script-note').hidden = !(m && m.script);
    drawObjectives();
    drawFails();
    drawRadio(); drawMusic(); drawWeather();
    drawOrders();
    drawWaves();
    drawOutline();
    const id = m ? m.id : null;
    // a mission played on a new map: loading the map sets SkipTo_Map to it, so
    // its arc's map goes in foundry_play_arc, and the new map's own script
    // starts it (foundry_play_map)
    const onNew = st.arc !== st.map;
    $('ms-start').textContent = id
      ? `Utility_WriteStringToScribbleMemory('SkipTo_Map','${st.arc}') Utility_WriteStringToScribbleMemory('SkipTo_Faction','${m.faction}') `
        + `Utility_WriteNumberToScribbleMemory('SkipTo_MissionNumber',${m.number}) Utility_WriteStringToScribbleMemory('skipto_via_cheating','true') `
        + (onNew ? `Utility_WriteStringToScribbleMemory('foundry_play_map','${st.map}') Utility_WriteStringToScribbleMemory('foundry_play_arc','${st.arc}') ` : '')
        + `Utility_EraseValueFromScribbleMemory('mission_accepted') Utility_ResetToBaseLayerOnly('${st.map}')`
      : '';
    $('ms-start-row').hidden = !id;
    undoBase = panelState();
  }

  // ---------------------------------------------------------------- objectives
  const MOOD_FACTIONS = ['allies', 'china', 'mafia', 'sk'];
  const OBJ_NAMES = {destroy: 'Destroy squad / objects', goto: 'Go to zone', escort: 'Escort squad (they follow you to the zone)',
                     deliver: 'Deliver vehicle to zone', subdue: 'Capture alive (subdue)', hold: 'Hold zone',
                     use: 'Use object', fast: 'Finish fast', verify: 'Verify target (kill and photograph, or capture)',
                     defend: 'Defend (keep them alive until the clock runs out)', collect: 'Collect items (pick them up)',
                     kill: 'Kill so many of a kind (anywhere)', board: 'Get them aboard a vehicle (all at once)',
                     morale: 'Keep morale up (a meter, as retail\'s Defend Kaesong)',
                     identify: 'Identify (look at them)', sell: 'Sell vehicles at a shop',
                     unless: 'Bonus kept unless lost (no target, no marker)'};
  // 0.432: fields every objective kind can have (data-f: how the value is kept)
  const LOST_KINDS = ['escort', 'deliver', 'subdue', 'use', 'defend', 'board', 'morale'];
  const fieldText = (i, k, v, ph, title) =>
    `<input data-i="${i}" data-k="${k}" data-f="text" type="text" value="${esc(v)}" placeholder="${esc(ph)}" title="${esc(title || ph)}">`;
  const fieldNum = (i, k, v, label, ph, title, step = 1) =>
    `<label title="${esc(title)}">${label} <input data-i="${i}" data-k="${k}" data-f="num" type="number" min="0" step="${step}" value="${v ?? ''}" placeholder="${esc(ph)}"></label>`;
  const fieldBool = (i, k, v, label, title) =>
    `<label title="${esc(title)}"><input data-i="${i}" data-k="${k}" data-f="bool" type="checkbox" ${v ? 'checked' : ''}> ${label}</label>`;
  const fieldList = (i, k, v, ph, title, list) =>
    `<input data-i="${i}" data-k="${k}" data-f="list" type="text" ${list ? `list="${list}"` : ''} value="${esc((Array.isArray(v) ? v : v ? [v] : []).join(', '))}" placeholder="${esc(ph)}" title="${esc(title)}">`;
  function moraleFields(o, i, zones) {
    const zsel = (k, none) => `<select data-i="${i}" data-k="${k}" data-f="text"><option value="">${none}</option>${zones.map((z) =>
      `<option ${z === o[k] ? 'selected' : ''}>${esc(z)}</option>`).join('')}</select>`;
    return `<div class="ms-sub">
      ${fieldText(i, 'meter', o.meter, 'Meter label (Morale)', 'The bar\'s label on the HUD')}
      Foes ${fieldList(i, 'foes', o.foes, 'encounter:squad, ...', 'Their deaths raise morale; one getting into the zone lowers it', 'ms-squad-names')}
      Friends ${fieldList(i, 'friends', o.friends, 'encounter:squad, ...', 'Their deaths lower morale', 'ms-squad-names')}
      <label title="Foes getting in here lower morale (once each)">Zone ${zsel('zone', '(none)')}</label>
      <label title="Once the player has been in it, more than 5 s away lowers morale every second (blank: the zone)">Stay in ${zsel('stay', '(the zone)')}</label>
      ${fieldNum(i, 'seconds', o.seconds, 'Hold out for (s)', 'blank: until the foes are dead', 'Done after this long', 10)}
      ${fieldBool(i, 'foes_dead', o.foes_dead, 'Done when every foe is dead', 'With seconds too: whichever comes first')}
      ${fieldNum(i, 'expect', o.expect, 'Foes in all', 'as placed', '0.517: how many foes there will be, men who join their squads as it runs included (needed when they have no placed men)')}
      ${fieldNum(i, 'start', o.start, 'Start at', 'carry on', 'Where the bar starts (1-100); blank: from the last morale objective (100 for the first)')}
      ${fieldNum(i, 'drain', o.drain, 'Drain/s', '0.5', 'Lost every second', 0.1)}
      ${fieldNum(i, 'gain', o.gain, 'Per foe', '2', 'Gained per foe killed', 0.5)}
      ${fieldNum(i, 'loss', o.loss, 'Per friend', '3', 'Lost per friend killed', 0.5)}
      ${fieldNum(i, 'breach', o.breach, 'Per breach', '12.5', 'Lost per foe getting into the zone', 0.5)}
      ${fieldNum(i, 'abandon', o.abandon, 'Away/s', '10', 'Lost every second the player is away (0: never)', 0.5)}
      ${fieldText(i, 'leave_text', o.leave_text, 'Shown when the player leaves (Get back to the defence!)')}</div>`;
  }
  function moreFields(o, i) {
    const bits = [];
    if (LOST_KINDS.includes(o.type)) bits.push(fieldText(i, 'lost', o.lost, 'Fail message (default for the kind)', 'Shown when this objective fails the contract'));
    if (o.type === 'defend' || o.type === 'escort') {
      bits.push(fieldBool(i, 'on_foot', o.on_foot, 'On foot', o.type === 'defend'
        ? 'The clock runs only while every one of them is out of vehicles' : 'Someone riding into the zone only counts once on foot'));
      if (o.type === 'defend' && o.on_foot) bits.push(fieldText(i, 'foot_text', o.foot_text, 'Shown while one is aboard (Get them out of the vehicle.)'));
      // 0.475: a post to film from: run there out of the vehicle, film "watch", back in after
      if (o.type === 'defend' && o.on_foot) {
        const at = (v) => Array.isArray(v) && typeof v[0] === 'number' ? `<span class="ms-tag">${v.map((n) => Math.round(n)).join(', ')}</span>` : '';
        bits.push(`<span title="Out of the vehicle they run here and the clock runs only while they're here">Post ${at(o.post)}
          <button data-i="${i}" data-a="post">${Array.isArray(o.post) ? 'Move here' : 'Set here'}</button>${o.post ? ` <button data-i="${i}" data-a="unpost">Clear</button>` : ''}</span>`);
        if (o.post) {
          bits.push(`<span title="What they film from the post: a spot, or a zone or actor named below">Watch ${at(o.watch)}
            <button data-i="${i}" data-a="watch">${Array.isArray(o.watch) ? 'Move here' : 'Set here'}</button>
            ${fieldText(i, 'watch_name', Array.isArray(o.watch) ? (typeof o.watch[0] === 'string' ? o.watch.join(', ') : '') : o.watch, 'or actors', 'Actors to film (commas: the first alive), or a zone; the camera aims at people and vehicles only, not a spot')}</span>`);
          bits.push(fieldNum(i, 'post_speed', o.post_speed, 'Run speed', '1', 'move speed to the post, above 0 to 1 (1: a run)', 0.1));
          bits.push(fieldBool(i, 'film_free', o.film_free !== false, 'Own AI films', 'Ticked: no orders while filming, their AI turned to Watch (as the ambient press point their cameras). Unticked: held (Wait), the clip looped, turned back to Watch'));
          if (o.film_free !== false) bits.push(fieldNum(i, 'film_anchor', o.film_anchor, 'Anchor m', '1', 'put on the post and held within this many metres of it while their AI films (Ai_Anchor; the game\'s least is 1)', 0.5));
          bits.push(fieldText(i, 'film_clip', o.film_clip, 'Filming clip (held only)', 'The clip looped at the post'));
          bits.push(fieldText(i, 'post_path', o.post_path, 'Route path (optional)', 'A path in the mission\'s layer ending at the post, instead of straight there'));
          bits.push(fieldText(i, 'vehicle', o.vehicle, 'Back to vehicle (the deliver\'s)', 'The vehicle they get back into as a passenger'));
          bits.push(fieldBool(i, 'back_in', o.back_in !== false, 'Done once back in', 'Unticked: done when the clock runs out, as they head back'));
        }
      }
    }
    // 0.438: retail's "too far from the escortee", a health bar, pay for the time left
    if (o.type === 'escort' && !o.catch_up) bits.push(paceSelect(`data-i="${i}"`, o.follow_speed));
    if (o.type === 'escort') {
      bits.push(fieldNum(i, 'too_far', o.too_far, 'Too far (m)', 'never', 'Farther than this from them warns the player', 10));
      if (+o.too_far > 0) {
        bits.push(fieldNum(i, 'far_fail', o.far_fail, 'Fails after (s)', 'warn only', 'Seconds too far before the contract fails (blank: only a warning)', 5));
        bits.push(fieldText(i, 'far_text', o.far_text, 'Warning (You\'re too far from them: go back.)'));
        if (+o.far_fail > 0) bits.push(fieldText(i, 'far_lost', o.far_lost, 'Fail message (You left them behind.)'));
      }
    }
    if (o.type === 'defend') bits.push(fieldText(i, 'bar', o.bar === true ? 'Health' : o.bar, 'Health bar label (blank: no bar)', 'Their health shown as a bar on the HUD, as retail\'s protected targets'));
    if (o.type === 'fast') bits.push(fieldBool(i, 'scaled', o.scaled, 'Pay for the time left', 'The bonus shrinks as the clock runs down (retail\'s sw_allies5)'));
    if (o.type === 'subdue' && o.deliver) bits.push(fieldText(i, 'deliver_text', o.deliver_text, 'Shown once the captive is down (Bring the prisoner to the marked area.)'));
    if (!['morale', 'goto', 'fast', 'sell', 'unless'].includes(o.type)) bits.push(fieldBool(i, 'label', o.label, 'Text over them', 'The objective text drawn over the people and things it marks'));
    return bits.length ? `<div class="ms-sub">${bits.join(' ')}</div>` : '';
  }
  const BLIPS = {human: 'Person', scope: 'Scope', blip: 'Dot', clubs: 'Clubs', diamond: 'Diamonds', hearts: 'Hearts', spades: 'Spades'};
  // Folded cards: one line each. Which are open is kept by the objective
  // itself (so it survives moving them up and down).
  const openObjs = new WeakSet();
  function objSummary(o) {
    const what = [o.squad, ...(o.targets || []), ...(o.kinds || []), o.vehicle].filter(Boolean);
    const bits = [o.text ? `"${o.text}"` : '(no text)'];
    if (what.length) bits.push(what.length > 2 ? `${what[0]} +${what.length - 1}` : what.join(', '));
    else if (['destroy', 'subdue', 'use', 'verify', 'escort', 'defend', 'collect', 'kill'].includes(o.type)) bits.push('(nothing picked)');
    if (o.zone) bits.push(`to ${o.zone}`);
    else if (['goto', 'escort', 'deliver', 'hold'].includes(o.type)) bits.push('(no zone)');
    if (+o.seconds > 0) bits.push(clock(+o.seconds));
    if (+o.need > 0) bits.push(o.type === 'escort' || o.type === 'defend' ? `at least ${o.need}` : `${o.need} of them`);
    if (+o.bonus > 0) bits.push(money(o.bonus));
    if (o.either) bits.push('or the one before');
    else if (o.together) bits.push('with the one before');
    return bits.join(' · ');
  }
  function pushObjective(o) {           // a new objective, open to fill in
    st.objectives.push(o);
    openObjs.add(o);
  }
  function drawObjectives() {
    const m = st.current;
    const squads = m ? m.squads : (st.shared || {}).squads || [], zones = m ? m.zones : (st.shared || {}).zones || [];
    $('ms-squad-names').innerHTML = squads.map((s) => `<option value="${esc(s)}">`).join('');
    $('ms-objectives').innerHTML = st.objectives.map((o, i) => {
      const squadPick = `<select data-i="${i}" data-k="squad"><option value="">(squad)</option>${squads.map((s) =>
            `<option ${s === o.squad ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select>`;
      const zonePick = `<select data-i="${i}" data-k="zone"><option value="">(${o.type === 'escort' ? 'to zone' : 'zone'})</option>${zones.map((z) =>
            `<option ${z === o.zone ? 'selected' : ''}>${esc(z)}</option>`).join('')}</select>`;
      // Objects picked on the map: destroy targets, or the vehicle to deliver.
      const targets = ['destroy', 'subdue', 'use', 'verify', 'defend', 'collect', 'board', 'identify'].includes(o.type)
        ? `<span class="ms-targets">${(o.targets || []).map((t, j) => `<span class="ms-tag">${esc(t)}
            <button data-i="${i}" data-t="${j}" data-a="untarget" title="Remove">×</button></span>`).join('')}
            <button data-i="${i}" data-a="target" title="Select a named object on the map first">+ Add selected object</button></span>`
        : '';
      const kinds = o.type === 'kill'
        ? `<span class="ms-targets">${(o.kinds || []).map((t, j) => `<span class="ms-tag">${esc(t)}
            <button data-i="${i}" data-t="${j}" data-a="unkind" title="Remove">×</button></span>`).join('')}
            <button data-i="${i}" data-a="kind" title="Select an object of the kind on the map first: every one of its model counts">+ Add selected object's kind</button></span>`
        : '';
      const vehicle = o.type === 'deliver'
        ? `<span class="ms-targets">${o.vehicle ? `<span class="ms-tag">${esc(o.vehicle)}</span>` : '(no vehicle)'}
            <button data-i="${i}" data-a="vehicle" title="Select the vehicle on the map first">Use selected vehicle</button></span>`
        : '';
      const seconds = (o.type === 'hold' || o.type === 'fast' || o.type === 'defend')
        ? `<label>Seconds <input data-i="${i}" data-k="seconds" type="number" min="1" step="10" value="${+o.seconds || ''}"></label>` : '';
      const prompt = o.type === 'use'
        ? `<input data-i="${i}" data-k="prompt" type="text" value="${esc(o.prompt)}" placeholder="Prompt on the object, e.g. Plant charge">
           <label title="Off: the targets can't be destroyed while the objective lasts. On: they can, and destroying one fails the contract (the game's own way)"><input data-i="${i}" data-k="breakable" type="checkbox" ${o.breakable ? 'checked' : ''}> Can be destroyed</label>` : '';
      const verify = o.type === 'verify'
        ? `<label title="The marker on the targets">Marker <select data-i="${i}" data-k="blip">${Object.entries(BLIPS).map(([v, n]) =>
            `<option value="${v}" ${(o.blip || 'human') === v ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
           <label title="Paid on completion for each target captured alive">Alive $
            <input data-i="${i}" data-k="alive" type="number" min="0" step="1000" value="${+o.alive > 0 ? +o.alive : ''}" placeholder="none"></label>
           <label title="A Deck of 52 card (a face card's contract): verified, it's marked in the PDA, the verify screen shows it and its bounty is paid (double alive)">Deck card
            <select data-i="${i}" data-k="card"><option value="">none</option>${['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A'].map((c) =>
              `<option ${String(o.card || '').toUpperCase() === c ? 'selected' : ''}>${c}</option>`).join('')}</select>
            <select data-i="${i}" data-k="suit">${['clubs', 'diamonds', 'hearts', 'spades'].map((s) =>
              `<option ${o.suit === s ? 'selected' : ''}>${s}</option>`).join('')}</select></label>
           ${o.card ? `<label title="Paid when the card is verified (a kill; taken alive pays double)">Card bounty $
            <input data-i="${i}" data-k="bounty" type="number" min="0" step="1000" value="${+o.bounty > 0 ? +o.bounty : ''}"></label>` : ''}` : '';
      const extract = o.type === 'subdue'
        ? `<label title="Done when they're flown out by the extraction chopper, not when knocked down"><input data-i="${i}" data-k="extract" type="checkbox" ${o.extract ? 'checked' : ''}> Extract them</label>`
          + `<label title="Or done when brought alive into this zone: carried, in a vehicle or dropped there (with Extract them, either way counts)">Bring to `
          + `<select data-i="${i}" data-k="deliver"><option value="">(no zone)</option>${zones.map((z) =>
              `<option ${o.deliver === z ? 'selected' : ''}>${esc(z)}</option>`).join('')}</select></label>` : '';
      const firstMain = st.objectives.findIndex((x) => !(+x.bonus > 0));
      const together = !(+o.bonus > 0) && firstMain >= 0 && i > firstMain
        ? `<label title="Starts with the main objective before it, in any order; the next one waits until both are done">`
          + `<input data-i="${i}" data-k="together" type="checkbox" ${o.together ? 'checked' : ''}> Together with the one before</label>`
          + `<label title="0.440: it or the main objective before it: either one done completes the step, and the other is dropped (destroy it, or bring it home)">`
          + `<input data-i="${i}" data-k="either" type="checkbox" ${o.either ? 'checked' : ''}> Or the one before</label>` : '';
      const needText = {destroy: ['Done after this many (blank: all of them)', 'How many', 'all', ''],
                        escort: ['The mission fails once fewer than this many can still arrive (blank: one)', 'At least', '1', ' must arrive'],
                        defend: ['How many must still be alive when the clock runs out (blank: all of them)', 'At least', 'all', ' must live'],
                        collect: ['Done after this many are picked up (blank: all of them)', 'How many', 'all', ''],
                        kill: ['Done after this many of these kinds die, anywhere, however they die', 'How many', '10', ''],
                        sell: ['How many of the kind to sell', 'How many', '1', '']}[o.type];
      const need = needText
        ? `<label title="${needText[0]}">${needText[1]} <input data-i="${i}" data-k="need" type="number" min="1" step="1" value="${+o.need > 0 ? +o.need : ''}" `
          + `placeholder="${needText[2]}">${needText[3]}</label>` : '';
      const pick = o.type === 'use' ? targets + prompt
        : o.type === 'verify' ? squadPick + targets + verify
        : o.type === 'subdue' ? squadPick + targets + extract
        : o.type === 'destroy' ? squadPick + targets
          // 0.517: more squads, and men who join them as it runs
          + `<span class="ms-sub">or squads ${fieldList(i, 'squads', o.squads, 'encounter:squad, ...', 'Every man in these squads, those who join them as the mission runs included (a drop\'s riders, a drive-in)', 'ms-squad-names')}`
          + `${fieldNum(i, 'expect', o.expect, 'In all', 'as placed', 'How many there will be, men who join the squads as it runs included (needed for squads with no placed men)')}</span>`
        : o.type === 'defend' ? squadPick + targets + seconds
        : o.type === 'collect' ? targets
        : o.type === 'kill' ? kinds
        : o.type === 'escort' ? squadPick + zonePick
        : o.type === 'board' ? squadPick + targets
        : o.type === 'identify' ? squadPick + targets
        : o.type === 'sell' ? fieldText(i, 'kind', o.kind, 'Vehicle kind (model), e.g. nk_veh_frog7', 'Sold at a shop: one of this model counts')
        : o.type === 'morale' ? moraleFields(o, i, zones)
        : o.type === 'deliver' ? vehicle + zonePick
        : o.type === 'unless' ? '<span class="hint">Paid when the contract completes, unless an action ("Lose a bonus") or a fail condition ("Instead lose bonus") takes it first. Nothing is marked.</span>'
        : o.type === 'fast' ? seconds
        : o.type === 'hold' ? `${zonePick + seconds}<label title="The clock runs only while the player and every living one of them is in the zone">With (names) <input data-i="${i}" data-k="with" data-f="list" type="text" value="${esc((o.with || []).join(', '))}" placeholder="nobody"></label>
            <label title="Shown once the player has been in the zone 2 seconds without them">Line while they're missing <input data-i="${i}" data-k="with_text" data-f="text" type="text" value="${esc(o.with_text || '')}" placeholder="Bring everyone into the zone."></label>`
        : zonePick + seconds;
      const head = `<b class="ms-fold" data-i="${i}" data-a="fold" title="${openObjs.has(o) ? 'Fold' : 'Open'}">`
        + `${openObjs.has(o) ? '▾' : '▸'} ${i + 1}. ${OBJ_NAMES[o.type] || o.type}${+o.bonus > 0 ? ' (bonus)' : ''}</b>`;
      if (!openObjs.has(o)) {
        return `<div class="ms-obj ms-folded">${head} <span class="ms-summary" data-i="${i}" data-a="fold">${esc(objSummary(o))}</span></div>`;
      }
      return `<div class="ms-obj">${head}
        <input data-i="${i}" data-k="text" type="text" value="${esc(o.text)}" placeholder="What the player reads">
        ${pick} ${need} ${together} ${moreFields(o, i)}
        <label class="ms-bonus" title="A reward makes this a bonus objective: optional, active from the start alongside the main ones, paid on completion if done">Bonus $
          <input data-i="${i}" data-k="bonus" type="number" min="0" step="1000" value="${+o.bonus > 0 ? +o.bonus : ''}" placeholder="none"></label>
        ${+o.bonus > 0 ? revealPick(o, i, zones) : ''}
        <span class="buttons"><button data-i="${i}" data-a="show" title="Look at it on the map">Show</button>
        <button data-i="${i}" data-a="up">Up</button><button data-i="${i}" data-a="down">Down</button>
        <button data-i="${i}" data-a="del">Delete</button></span></div>`;
    }).join('') || '<p class="hint">No objectives yet.</p>';
  }

  // When a bonus objective is shown: at the start, when another objective
  // starts or is done ("starts:3", "done:3"), or on entering a zone ("zone:name").
  function revealPick(o, i, zones) {
    const r = o.reveal || 'start';
    const opts = [['start', 'At the start']];
    st.objectives.forEach((x, j) => {
      if (j === i) return;
      opts.push([`starts:${j + 1}`, `When objective ${j + 1} starts`], [`done:${j + 1}`, `When objective ${j + 1} is done`]);
    });
    opts.push(['zone', 'When the player enters a zone'], ['dead', 'When a squad is wiped out'],
              ['near', 'When the player comes near a squad'], ['spotted', 'When one of a squad sees the player'],
              ...WORLD_MOMENTS.map((w) => [w[0], w[1]]));
    const isZone = r.startsWith('zone:'), isDead = /^(dead|near|spotted):/.test(r), squadKind = r.split(':')[0];
    const world = WORLD_KINDS.has(r.split(':')[0]) ? r.split(':')[0] : '';
    const sel = (v) => (isZone ? v === 'zone' : isDead ? v === squadKind : world ? v === world : v === r) ? 'selected' : '';
    const zone = isZone ? r.slice(5) : '';
    return `<label class="ms-reveal">Shown <select data-i="${i}" data-k="reveal">${opts.map(([v, t]) =>
        `<option value="${v}" ${sel(v)}>${t}</option>`).join('')}</select></label>${deadPick(r, `data-i="${i}"`, 'revealSquad')}${worldPick(r, `data-i="${i}"`, 'reveal')}${isZone
      ? `<select data-i="${i}" data-k="revealZone"><option value="">(zone)</option>${zones.map((z) =>
          `<option ${z === zone ? 'selected' : ''}>${esc(z)}</option>`).join('')}</select>` : ''}`;
  }
  // After objectives move or go: point "starts:N" / "done:N" at the same
  // objectives (order[k] is the old index now at k); a reveal whose objective
  // is gone shows at the start.
  function renumber(order) {
    for (const o of st.objectives) {
      const m = /^(starts|done):(\d+)$/.exec(o.reveal || '');
      if (!m) continue;
      const k = order.indexOf(+m[2] - 1);
      o.reveal = k < 0 ? 'start' : `${m[1]}:${k + 1}`;
    }
    for (const r of [...st.radio, ...st.music, ...st.weather, ...st.orders, ...st.waves, ...(st.actions || [])]) {
      const m = /^(starts|done):(\d+)$/.exec(r.when || '');
      if (!m) continue;
      const k = order.indexOf(+m[2] - 1);
      r.when = k < 0 ? 'start' : `${m[1]}:${k + 1}`;
    }
    if (st.testFrom) {
      const k = order.indexOf(st.testFrom - 1);
      st.testFrom = k < 0 ? 0 : k + 1;
    }
    for (const c of st.fails) {
      const m = /^(starts|done):(\d+)$/.exec(c.from || '');
      if (!m) continue;
      const k = order.indexOf(+m[2] - 1);
      if (k < 0) delete c.from; else c.from = `${m[1]}:${k + 1}`;
    }
    for (const c of st.fails) {
      const m = /^done:(\d+)$/.exec(c.until || '');
      if (!m) continue;
      const k = order.indexOf(+m[1] - 1);
      if (k < 0) delete c.until; else c.until = `done:${k + 1}`;
    }
  }

  function edited() {
    st.dirty = true;
    setDirty(true);
    queueOutline();
    clearTimeout(undoTimer);
    undoTimer = setTimeout(flushUndo, 700);       // a burst of typing is one undo step
  }

  // ---------------------------------------------------------------- undo
  // The open mission's panel (its fields and its lists) before and after an
  // edit: one step on the editor's history, a moment after the last change.
  const UNDO_FIELDS = ['ms-title', 'ms-description', 'ms-briefing', 'ms-fee', 'ms-bonus', 'ms-done-subject', 'ms-done-body',
                       'ms-mood-allies', 'ms-mood-china', 'ms-mood-mafia', 'ms-mood-sk'];
  const UNDO_CHECKS = ['ms-debug', 'ms-keep-hostile'];
  let undoBase = null, undoTimer = null;
  const openId = () => (st.current ? st.current.id : null);
  function panelState() {
    return JSON.stringify({id: openId(), fields: UNDO_FIELDS.map((id) => $(id).value),
                           checks: UNDO_CHECKS.map((id) => $(id).checked), testFrom: st.testFrom || 0,
                           objectives: st.objectives, fails: st.fails, radio: st.radio, music: st.music,
                           weather: st.weather, orders: st.orders, actions: st.actions, waves: st.waves, support: st.support,
                           unlocks: st.unlocks, start: st.start, giver: st.giver, requires: st.requires,
                           returnTo: st.returnTo ?? null});
  }
  function putPanelState(json) {
    const s = JSON.parse(json);
    if (s.id !== openId()) return status('That undo step is for another mission: open it first', true);
    UNDO_FIELDS.forEach((id, i) => { $(id).value = s.fields[i]; });
    UNDO_CHECKS.forEach((id, i) => { $(id).checked = s.checks[i]; });
    Object.assign(st, {testFrom: s.testFrom, objectives: s.objectives, fails: s.fails, radio: s.radio, music: s.music,
                       weather: s.weather, orders: s.orders, actions: s.actions || [], waves: s.waves, support: s.support, unlocks: s.unlocks,
                       start: s.start, giver: s.giver, requires: s.requires, returnTo: s.returnTo ?? null});
    drawReturn();
    drawSupport(); drawUnlocks(); drawStart(); drawGiver(); drawSequence();
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); drawOutline();
    st.dirty = true;
    setDirty(true);
    undoBase = json;
  }
  function flushUndo() {
    clearTimeout(undoTimer);
    undoTimer = null;
    if (undoBase === null || !st.objectives) return;
    const now = panelState();
    if (now === undoBase) return;
    const before = undoBase, after = now;
    undoBase = now;
    if (ctx.remember) {
      ctx.remember(`Edited mission ${openId() || '(new)'}`, () => putPanelState(before), () => putPanelState(after));
    }
  }

  // ---------------------------------------------------------------- tabs
  // The panel's parts, one at a time; the one last open is opened again.
  // Each tab's label counts what's in it.
  let msTab = 'overview';
  try { msTab = localStorage.getItem('foundry.missionsTab') || 'overview'; } catch (e) { /* no storage */ }
  function showTab(t) {
    if (!document.querySelector(`#missions .ms-tab[data-tab="${t}"]`)) t = 'overview';
    msTab = t;
    try { localStorage.setItem('foundry.missionsTab', t); } catch (e) { /* no storage */ }
    for (const d of document.querySelectorAll('#missions .ms-tab')) d.hidden = d.dataset.tab !== t;
    for (const b of document.querySelectorAll('#ms-tabs button')) b.classList.toggle('on', b.dataset.tab === t);
  }
  const TAB_NAMES = {overview: 'Overview', contract: 'Contract', giver: 'Giver & start', objectives: 'Objectives',
                     events: 'Events', fail: 'Fail', rewards: 'Rewards'};
  function tabCounts() {
    const mail = $('ms-done-subject').value.trim() || $('ms-done-body').value.trim() ? 1 : 0;
    const n = {objectives: st.objectives.length, events: st.waves.length + st.orders.length + (st.actions || []).length + st.radio.length + st.music.length + st.weather.length,
               fail: st.fails.length, rewards: st.support.length + st.unlocks.length + mail};
    for (const b of document.querySelectorAll('#ms-tabs button')) {
      const k = b.dataset.tab;
      b.innerHTML = esc(TAB_NAMES[k]) + (n[k] ? ` <span class="ms-count">${n[k]}</span>` : '');
    }
  }
  $('ms-tabs').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (b && b.dataset.tab) showTab(b.dataset.tab);
  });
  showTab(msTab);

  // ---------------------------------------------------------------- outline
  // The mission as a timeline, in words: what happens at the start, when each
  // objective starts and is done, on entering each zone, and what it pays.
  let outlineQueued = false;
  function queueOutline() {
    if (outlineQueued) return;
    outlineQueued = true;
    setTimeout(() => { outlineQueued = false; drawOutline(); }, 0);   // after the change that called edited()
  }
  const money = (n) => '$' + Math.round(+n || 0).toLocaleString('en-US');
  const clock = (s) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;
  function failWords(c) {
    const who = [c.squad, ...(c.targets || [])].filter(Boolean).join(', ') || '(nobody picked)';
    return {dies: `someone in ${who} dies`, timer: `time runs out (${clock(+c.seconds || 0)})`,
            leave: `the player leaves zone ${c.zone || '(none picked)'}`,
            alarm: `an alarm sounds (${(c.targets || []).join(', ') || 'none picked'})`,
            spotted: `${c.faction ? c.faction.toUpperCase() : '(no faction)'} spots the player trespassing`,
            hostile: `${who} turn hostile`, attacked: `the player attacks ${who}`,
            escapes: `${who} reach zone ${c.zone || '(none picked)'}`}[c.type] || c.type;
  }
  function drawOutline() {
    const box = $('ms-outline');
    if (!box) return;
    tabCounts();
    drawTestFrom();
    const objs = st.objectives;
    const objName = (i) => `${i + 1}. ${OBJ_NAMES[objs[i].type] || objs[i].type}: "${objs[i].text || ''}"`
      + (+objs[i].need > 0 ? (objs[i].type === 'escort' ? ` (at least ${objs[i].need} must arrive)` : ` (${objs[i].need} of them)`) : '')
      + (objs[i].type === 'fast' ? ` (complete within ${clock(+objs[i].seconds || 0)} of it showing)` : '');
    const at = {};
    const add = (when, line) => (at[when || 'start'] = at[when || 'start'] || []).push(line);
    for (const s of st.support) if (s.item) add('start', `Support: ${s.item.replace(/^template_support_/i, '')}${+s.count > 0 ? ` x${s.count}` : ''}`);
    objs.forEach((o, i) => { if (+o.bonus > 0) add(o.reveal || 'start', `Bonus objective shown: ${objName(i)} (${money(o.bonus)})`); });
    st.fails.forEach((c) => {
      add(c.from || 'start', `Fails if ${failWords(c)}${c.until ? ` (until objective ${c.until.slice(5)} is done)` : ''}`);
      if (c.until) add(c.until, `No longer fails if ${failWords(c)}`);
    });
    const later = (x) => (+x.delay > 0 ? ` (${x.delay} s later)` : '');
    st.waves.forEach((w) => add(w.when, (w.objects && w.objects.length ? `${w.objects.join(', ')} appear${w.objects.length > 1 ? '' : 's'}` : `Squad ${w.squad || '(none picked)'} arrives`) + later(w)));
    st.orders.forEach((o) => add(o.when, `${o.squad || '(no squad)'}: ${(ORDER_NAMES[o.do] || o.do || '').toLowerCase()}${o.to ? ` (${o.to})` : ''}${later(o)}`));
    (st.actions || []).forEach((a) => add(a.when, `${ACTION_NAMES[a.do] || a.do}${actionWhat(a)}${later(a)}`));
    st.weather.forEach((x) => add(x.when, `Weather: ${x.preset === 'normal' ? 'back to normal' : x.preset}${later(x)}`));
    st.music.forEach((x) => add(x.when, `Music: ${x.play === 'normal' ? 'back to normal' : String(x.play || '').replace(/^music\./, '')}${later(x)}`));
    st.radio.forEach((r) => add(r.when, `Radio: ${r.text ? `"${r.text}"` : ''}${r.sound ? ` [${r.sound}]` : ''}${later(r)}`));
    const used = new Set();
    const block = (title, key, extra = []) => {
      used.add(key);
      const lines = [...extra, ...(at[key] || [])];
      return `<li><b>${esc(title)}</b>${lines.length ? `<ul>${lines.map((l) => `<li>${esc(l)}</li>`).join('')}</ul>` : ''}</li>`;
    };
    const main = objs.map((o, i) => i).filter((i) => !(+objs[i].bonus > 0));
    const bonus = objs.map((o, i) => i).filter((i) => +objs[i].bonus > 0);
    let html = st.testFrom ? `<li class="ms-problem">TESTING: starts at objective ${st.testFrom}; the main objectives before it are skipped</li>` : '';
    html += block('Mission starts', 'start', [...(st.start ? ['The player starts at the set point'] : []),
      ...($('ms-keep-hostile').checked ? ['The contract goes on even if its faction turns hostile'] : [])]);
    // main objectives in groups: one, then any "together" after it
    const groups = [];
    for (const i of main) {
      if ((objs[i].together || objs[i].either) && groups.length) groups[groups.length - 1].push(i); else groups.push([i]);
    }
    for (const g of groups) {
      for (const i of g) {
        html += block(`Objective ${objName(i)} starts${g.length > 1 && i !== g[0] ? ` (with objective ${g[0] + 1})` : ''}`, `starts:${i + 1}`);
      }
      for (const i of g) html += block(`Objective ${i + 1} is done`, `done:${i + 1}`);
      if (g.length > 1) html += `<li class="ms-note">The next objective waits for ${g.map((i) => i + 1).join(' and ')}, in any order</li>`;
    }
    for (const i of bonus) {
      if (at[`starts:${i + 1}`]) html += block(`Bonus objective ${i + 1} is shown`, `starts:${i + 1}`);
      if (at[`done:${i + 1}`]) html += block(`Bonus objective ${i + 1} is done`, `done:${i + 1}`);
    }
    for (const key of Object.keys(at)) {
      if (key.startsWith('zone:')) html += block(`The player enters zone ${key.slice(5) || '(none picked)'}`, key);
      if (key.startsWith('dead:')) html += block(`Squad ${key.slice(5) || '(none picked)'} is wiped out`, key);
      const near = /^near:([^:]*):(.*)$/.exec(key);
      if (near) html += block(`The player comes within ${near[1]} m of squad ${near[2] || '(none picked)'}`, key);
      const seen = /^spotted:([^:]*):(.*)$/.exec(key);
      if (seen) html += block(`One of squad ${seen[2] || '(none picked)'} sees the player within ${seen[1]} m`, key);
    }
    const flat = +$('ms-bonus').value || 0;
    const extras = objs.reduce((n, o) => n + (+o.bonus > 0 ? +o.bonus : 0), 0);
    const moods = MOOD_FACTIONS.map((f) => [f, +$(`ms-mood-${f}`).value || 0]).filter(([, n]) => n)
      .map(([f, n]) => `${f === 'sk' ? 'SK' : f[0].toUpperCase() + f.slice(1)} ${n > 0 ? '+' : ''}${n}`);
    const pay = [`Pays ${money($('ms-fee').value)}${flat ? ` + ${money(flat)} bonus` : ''}${extras ? ` + up to ${money(extras)} more for bonuses` : ''}`];
    objs.forEach((o, i) => { if (o.type === 'verify' && +o.alive > 0) pay.push(`+ ${money(o.alive)} for each target of objective ${i + 1} taken alive`); });
    if (moods.length) pay.push(`Mood: ${moods.join(', ')}`);
    for (const u of st.unlocks) if (u) pay.push(`Unlocks in the shop: ${u.replace(/^template_support_/i, '')}`);
    if ($('ms-done-subject').value.trim() || $('ms-done-body').value.trim()) pay.push(`Mail: "${$('ms-done-subject').value.trim()}"`);
    if (main.length) at.end = [...(at.end || []), ...pay];     // its radio lines play first, then it pays
    html += block(main.length ? 'Contract complete' : 'No main objective: the mission can\'t complete', 'end');
    const stray = Object.keys(at).filter((k) => !used.has(k));
    if (stray.length) html += `<li class="ms-problem">Nothing triggers ${stray.map(esc).join(', ')} (an objective that isn't there)</li>`;
    box.innerHTML = `<ul class="ms-outline">${html}</ul>`;
  }

  // 0.534: a follower's pace (follow orders, escorts): attrs is its data-o / data-i
  function paceSelect(attrs, v) {
    return `<label title="How they keep up: match runs, then sprints, when behind (vehicles drive flat out when far behind) and walks alongside; run never sprints; walk is the engine's own Follow (slow escorts)">Pace <select ${attrs} data-k="follow_speed" data-f="text">${[['match', 'keep up (default)'], ['run', 'run'], ['walk', 'walk']].map(([k, t]) =>
      `<option value="${k}" ${(v || 'match') === k ? 'selected' : ''}>${t}</option>`).join('')}</select></label>`;
  }
  $('ms-objectives').addEventListener('input', (e) => {
    const i = e.target.dataset.i, k = e.target.dataset.k;
    if (i === undefined || !k) return;
    const o = st.objectives[+i];
    const f = e.target.dataset.f;
    if (k === 'watch_name') {      // 0.475: a zone or actor to film instead of a spot
      const v = e.target.value.trim();
      // 0.508: names with commas: actors to film (the first alive)
      const names = v.split(',').map((s) => s.trim()).filter(Boolean);
      if (names.length > 1) o.watch = names; else if (v) o.watch = v;
      else if (!Array.isArray(o.watch) || typeof o.watch[0] === 'string') delete o.watch;
      queueOutline(); edited(); return;
    }
    if (k === 'back_in' || k === 'film_free') {   // ticked is the default (left out); unticked is false
      if (e.target.checked) delete o[k]; else o[k] = false;
      queueOutline(); edited(); return;
    }
    if (f) {                       // 0.432: the generic fields (moreFields, moraleFields)
      const v = e.target.value;
      if (f === 'bool') { if (e.target.checked) o[k] = true; else delete o[k]; }
      else if (f === 'num') { if (v === '' || isNaN(+v)) delete o[k]; else o[k] = +v; }
      else if (f === 'list') {
        const l = v.split(',').map((s) => s.trim()).filter(Boolean);
        if (l.length) o[k] = l; else delete o[k];
      } else if (v.trim()) o[k] = v; else delete o[k];
      if (k === 'follow_speed' && o.follow_speed === 'match') delete o.follow_speed;   // the default
      if (f === 'bool' || e.target.tagName === 'SELECT') drawObjectives();
      queueOutline(); edited(); return;
    }
    if (k === 'reveal') {
      const zones = st.current ? st.current.zones : (st.shared || {}).zones || [];
      o.reveal = momentOf(e.target.value);
      drawObjectives(); edited(); return;
    }
    if (k === 'revealZone') { o.reveal = `zone:${e.target.value}`; edited(); return; }
    if (k === 'revealName') { o.reveal = worldMoment(o.reveal, e.target.value); queueOutline(); edited(); return; }
    if (k === 'revealSquadMetres') { o.reveal = nearMetres(o.reveal, e.target.value); edited(); return; }
    if (k === 'revealSquad') { o.reveal = squadMoment(o.reveal, e.target.value); edited(); return; }
    const wasBonus = +o.bonus > 0;
    if (k === 'card') {                                  // a Deck card: its suit too (clubs unless chosen)
      if (e.target.value) { o.card = e.target.value; o.suit = o.suit || 'clubs'; } else { delete o.card; delete o.suit; delete o.bounty; }
      drawObjectives(); edited(); return;
    }
    if (k === 'bounty') {
      const n = Math.max(0, Math.round(+e.target.value || 0));
      if (n) o.bounty = n; else delete o.bounty;
      edited(); return;
    }
    if (k === 'extract' || k === 'together' || k === 'breakable' || k === 'either') {
      if (e.target.checked) o[k] = true; else delete o[k];
      queueOutline(); edited(); return;
    }
    if (k === 'deliver') {
      if (e.target.value) o.deliver = e.target.value; else delete o.deliver;
      queueOutline(); edited(); return;
    }
    if (k === 'need') {
      const n = Math.floor(+e.target.value || 0);
      if (n > 0) o.need = n; else delete o.need;
      edited(); return;
    }
    o[k] = (k === 'bonus' || k === 'seconds' || k === 'alive') ? Math.max(0, +e.target.value || 0) : e.target.value;
    if (k === 'bonus' && wasBonus !== +o.bonus > 0) {
      // became a bonus objective or stopped being one: its heading and "Shown"
      if (!(+o.bonus > 0)) delete o.reveal;
      drawObjectives();
      const box = $('ms-objectives').querySelector(`[data-i="${i}"][data-k="bonus"]`);
      if (box) { box.focus(); box.setSelectionRange?.(box.value.length, box.value.length); }
    }
    edited();
  });
  $('ms-objectives').addEventListener('click', (e) => {
    const i = +e.target.dataset.i, a = e.target.dataset.a;
    if (!a) return;
    const o = st.objectives;
    if (a === 'fold') {
      if (openObjs.has(o[i])) openObjs.delete(o[i]); else openObjs.add(o[i]);
      drawObjectives();
      return;
    }
    if (a === 'target' || a === 'vehicle') {
      const sel = ctx.selectedObject();
      if (!sel) return status('Select an object on the map first', true);
      if (!sel.name) return status(`That ${sel.model || 'object'} has no name the game can find: copy or place one to target it`, true);
      if (a === 'target') o[i].targets = [...new Set([...(o[i].targets || []), sel.name])];
      else o[i].vehicle = sel.name;
      drawObjectives(); edited();
      return;
    }
    if (a === 'post' || a === 'watch') {
      o[i][a] = ctx.viewCentre().map((v) => Math.round(v * 100) / 100);
      drawObjectives(); edited();
      return;
    }
    if (a === 'unpost') {
      for (const k of ['post', 'watch', 'post_speed', 'film_free', 'film_anchor', 'film_clip', 'post_path', 'back_in']) delete o[i][k];
      drawObjectives(); edited();
      return;
    }
    if (a === 'untarget') {
      o[i].targets.splice(+e.target.dataset.t, 1);
      drawObjectives(); edited();
      return;
    }
    if (a === 'kind') {
      const sel = ctx.selectedObject();
      const model = sel && (sel.geometry || sel.model);
      if (!model) return status('Select an object of the kind on the map first', true);
      o[i].kinds = [...new Set([...(o[i].kinds || []), String(model).toLowerCase()])];
      drawObjectives(); edited();
      return;
    }
    if (a === 'unkind') {
      o[i].kinds.splice(+e.target.dataset.t, 1);
      drawObjectives(); edited();
      return;
    }
    if (a === 'show') {
      const name = o[i].type === 'goto' ? o[i].zone : o[i].type === 'deliver' ? o[i].vehicle : o[i].squad || (o[i].targets || [])[0] || o[i].zone;
      if (!name) return status('Pick it first', true);
      ctx.show(name);
      return;
    }
    const order = o.map((x, k) => k);
    if (a === 'del') { o.splice(i, 1); order.splice(i, 1); }
    else if (a === 'up' && i > 0) { [o[i - 1], o[i]] = [o[i], o[i - 1]]; [order[i - 1], order[i]] = [order[i], order[i - 1]]; }
    else if (a === 'down' && i < o.length - 1) { [o[i + 1], o[i]] = [o[i], o[i + 1]]; [order[i + 1], order[i]] = [order[i], order[i + 1]]; }
    renumber(order);
    drawObjectives();
    drawFails();
    drawRadio(); drawMusic(); drawWeather();
    drawOrders();
    drawWaves();
    edited();
  });
  $('ms-add-destroy').onclick = () => { pushObjective({type: 'destroy', text: 'Destroy the squad', squad: ''}); drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited(); };
  $('ms-add-goto').onclick = () => { pushObjective({type: 'goto', text: 'Go to the marked area', zone: ''}); drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited(); };
  $('ms-add-fast').onclick = () => {
    pushObjective({type: 'fast', text: 'Finish the contract within 5 minutes', seconds: 300, bonus: 20000});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-unless').onclick = () => {
    pushObjective({type: 'unless', text: 'Don\'t get seen', bonus: 20000});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-verify').onclick = () => {
    pushObjective({type: 'verify', text: 'Verify the target', squad: '', targets: [], blip: 'human'});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-use').onclick = () => {
    pushObjective({type: 'use', text: 'Use the marked object', prompt: 'Use', targets: []});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-subdue').onclick = () => {
    pushObjective({type: 'subdue', text: 'Capture the target alive', squad: '', targets: []});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-hold').onclick = () => {
    pushObjective({type: 'hold', text: 'Hold the area', zone: '', seconds: 60});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-deliver').onclick = () => {
    pushObjective({type: 'deliver', text: 'Deliver the vehicle to the marked area', vehicle: '', zone: ''});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-defend').onclick = () => {
    pushObjective({type: 'defend', text: 'Defend them until help arrives', squad: '', targets: [], seconds: 120});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-identify').onclick = () => {
    pushObjective({type: 'identify', text: 'Find and identify the target', squad: '', targets: []});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-sell').onclick = () => {
    pushObjective({type: 'sell', text: 'Sell the vehicle at the shop', kind: '', need: 1});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-kill').onclick = () => {
    pushObjective({type: 'kill', text: 'Kill 10 enemy soldiers', kinds: [], need: 10});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-collect').onclick = () => {
    pushObjective({type: 'collect', text: 'Collect the marked items', targets: []});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-board').onclick = () => {
    pushObjective({type: 'board', text: 'Get them into the vehicle', squad: '', targets: []});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-morale').onclick = () => {
    pushObjective({type: 'morale', text: 'Keep the defenders\' morale up', foes: [], seconds: 180});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };
  $('ms-add-escort').onclick = () => {
    pushObjective({type: 'escort', text: 'Escort them to the marked area', squad: '', zone: ''});
    drawObjectives(); drawFails(); drawRadio(); drawMusic(); drawWeather(); drawOrders(); drawWaves(); edited();
  };

  // ---------------------------------------------------------------- fail conditions
  // The mission fails if one happens: someone protected dies, time runs out,
  // or the player leaves a zone; each for the whole mission or until an
  // objective is done ("until": "done:N").
  const FAIL_NAMES = {dies: 'Protect squad (fail if one dies)', timer: 'Time limit', leave: 'Stay in zone (fail on leaving)',
                      alarm: 'Alarm raised', spotted: 'Spotted trespassing', hostile: 'Someone turns hostile',
                      attacked: 'The player attacks them',
                      escapes: 'Target escapes (fail if they reach a zone)', casualties: 'Too many casualties'};
  function drawFails() {
    const m = st.current;
    const squads = m ? m.squads : (st.shared || {}).squads || [], zones = m ? m.zones : (st.shared || {}).zones || [];
    $('ms-fails').innerHTML = st.fails.map((c, k) => {
      const squadPick = `<select data-k="squad" data-f="${k}"><option value="">(squad)</option>${squads.map((s) =>
            `<option ${s === c.squad ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select>`;
      // alarm boxes, or people, picked on the map
      const targets = `<span class="ms-targets">${(c.targets || []).map((t, j) => `<span class="ms-tag">${esc(t)}
            <button data-f="${k}" data-t="${j}" data-a="untarget" title="Remove">×</button></span>`).join('')}
            <button data-f="${k}" data-a="target" title="Select a named object on the map first">+ Add selected ${c.type === 'alarm' ? 'alarm' : 'object'}</button></span>`;
      const pick = c.type === 'dies' ? squadPick
        : (c.type === 'hostile' || c.type === 'attacked') ? squadPick + targets
        : c.type === 'alarm' ? targets
        : c.type === 'spotted'
          ? `<label>By <select data-k="faction" data-f="${k}"><option value="">(faction)</option>${MOOD_FACTIONS.map((f) =>
              `<option value="${f}" ${f === c.faction ? 'selected' : ''}>${f === 'sk' ? 'SK' : f[0].toUpperCase() + f.slice(1)}</option>`).join('')}</select></label>`
        : c.type === 'casualties'
          ? `<input data-k="kinds" data-f="${k}" type="text" value="${esc((c.kinds || []).join(', '))}" placeholder="kinds that count (models: civ_hum_man, ...)" title="Deaths of these kinds count, however they die">
             <label title="More than this many dead fails">Allowed <input data-k="most" data-f="${k}" type="number" min="0" step="1" value="${c.most ?? ''}"></label>
             <input data-k="label" data-f="${k}" type="text" value="${esc(c.label)}" placeholder="Casualties" title="The counter's label">`
        : c.type === 'leave' || c.type === 'escapes'
          ? (c.type === 'escapes' ? squadPick + targets : '') + `<select data-k="zone" data-f="${k}"><option value="">(${c.type === 'escapes' ? 'zone they run for' : 'zone'})</option>${zones.map((z) =>
              `<option ${z === c.zone ? 'selected' : ''}>${esc(z)}</option>`).join('')}</select>`
            + (c.type === 'escapes' ? ` <label title="How they run while the player chases (on a path order): catchable keeps them faster than a walk but a bit slower than the player, so he gains on them; run at least a run; walk as their orders say">Pace <select data-k="flee_speed" data-f="${k}">${[['catchable', 'catchable (default)'], ['run', 'run'], ['walk', 'as ordered']].map(([v, t]) =>
              `<option value="${v}" ${(c.flee_speed || 'catchable') === v ? 'selected' : ''}>${t}</option>`).join('')}</select></label>` : '')
            + (c.type === 'escapes' ? ` <input data-k="aboard" data-f="${k}" type="text" value="${esc(c.aboard)}" placeholder="aboard vehicle (optional)" title="Only an escape while in this vehicle. Either way a captive (subdued, carried) or one riding while the player rides doesn't escape">` : '')
          : `<label>Seconds <input data-k="seconds" data-f="${k}" type="number" min="1" step="10" value="${+c.seconds || ''}"></label>`;
      const until = `<label>Lasts <select data-k="until" data-f="${k}"><option value="">the whole mission</option>${st.objectives.map((o, j) =>
          `<option value="done:${j + 1}" ${c.until === `done:${j + 1}` ? 'selected' : ''}>until objective ${j + 1} is done</option>`).join('')}</select></label>`;
      return `<div class="ms-obj"><b>${FAIL_NAMES[c.type] || c.type}</b>
        <input data-k="text" data-f="${k}" type="text" value="${esc(c.text)}" placeholder="What the failure screen says">
        ${pick} <label>Begins ${whenPick(c.from, `data-f="${k}"`, zones, 'from')}</label> ${until}
        ${st.objectives.some((o) => +o.bonus > 0) ? `<label title="0.440: instead of failing the contract, it loses this bonus objective">Instead <select data-k="bonus" data-f="${k}"><option value="">fail the contract</option>${st.objectives.map((o, j) =>
          +o.bonus > 0 ? `<option value="${j + 1}" ${+c.bonus === j + 1 ? 'selected' : ''}>lose bonus ${j + 1}</option>` : '').join('')}</select></label>` : ''}
        <span class="buttons"><button data-f="${k}" data-a="del">Delete</button></span></div>`;
    }).join('') || '<p class="hint">None: the mission can only end in success.</p>';
  }
  $('ms-fails').addEventListener('input', (e) => {
    const k = e.target.dataset.f, key = e.target.dataset.k;
    if (k === undefined || !key) return;
    const c = st.fails[+k];
    if (key === 'seconds') c.seconds = Math.max(0, +e.target.value || 0);
    else if (key === 'kinds') {
      const l = e.target.value.split(',').map((s) => s.trim()).filter(Boolean);
      if (l.length) c.kinds = l; else delete c.kinds;
    } else if (key === 'most' || key === 'bonus') {
      if (e.target.value === '' || isNaN(+e.target.value)) delete c[key]; else c[key] = Math.max(0, Math.round(+e.target.value));
    }
    else if (key === 'from') {
      const zones = (st.current || st.shared || {}).zones || [];
      if (e.target.value === 'start') delete c.from;
      else c.from = momentOf(e.target.value);
      drawFails();
    } else if (key === 'fromZone') c.from = `zone:${e.target.value}`;
    else if (key === 'fromName') c.from = worldMoment(c.from, e.target.value);
    else if (key === 'fromSquadMetres') c.from = nearMetres(c.from, e.target.value);
    else if (key === 'fromSquad') c.from = squadMoment(c.from, e.target.value);
    else if (e.target.value) c[key] = e.target.value;
    else delete c[key];
    if (key === 'flee_speed' && c.flee_speed === 'catchable') delete c.flee_speed;   // the default
    edited();
  });
  $('ms-fails').addEventListener('click', (e) => {
    const a = e.target.dataset.a, k = +e.target.dataset.f;
    if (a === 'target') {
      const sel = ctx.selectedObject();
      if (!sel) return status('Select an object on the map first', true);
      if (!sel.name) return status(`That ${sel.model || 'object'} has no name the game can find: copy or place one to use it`, true);
      st.fails[k].targets = [...new Set([...(st.fails[k].targets || []), sel.name])];
      drawFails(); edited(); return;
    }
    if (a === 'untarget') {
      st.fails[k].targets.splice(+e.target.dataset.t, 1);
      drawFails(); edited(); return;
    }
    if (a !== 'del') return;
    st.fails.splice(+e.target.dataset.f, 1);
    drawFails(); edited();
  });
  // ---------------------------------------------------------------- radio lines
  // A line plays when the mission starts, an objective starts or is done, or
  // the player enters a zone: a voice ("<bank>.<cue>", with the text as its
  // subtitle) or, with no voice, the text as an on-screen message.
  // A moment's value from its picker: "zone" and "dead" take the first zone /
  // squad (their own picker beside it changes it).
  // 0.438: moments from the world; all but "filmed" name something (typed beside it)
  const WORLD_MOMENTS = [['alarm', 'When an alarm sounds', 'alarm name'], ['detected', 'When a faction detects the player', 'faction (nk, china...)'],
                         ['trespass', 'When a faction spots the player trespassing on its ground', 'faction (allies, china...)'],
                         ['filmed', 'When the press films the player', ''], ['seen', 'When the player looks at someone', 'actor'],
                         ['arrived', 'When someone reaches a one-way path\'s end (or a drop lands)', 'actor or vehicle'],
                         ['sold', 'When a vehicle of a kind is sold', 'vehicle kind (model)'],
                         ['destroyed', 'When something is destroyed (or someone killed)', 'actor, building or bridge'],
                         ['hostile', 'When someone turns hostile to the player', 'actor'],
                         ['boarded', 'When the player gets into a vehicle', 'vehicle'],
                         ['subdued', 'When someone is taken captive', 'actor'],
                         ['aboard', 'When someone (not the player) is in a vehicle', 'actor:vehicle'],
                         ['unboarded', 'When someone told to board a vehicle could not', 'actor:vehicle'],
                         ['alerted', 'When someone is after the player, seen or not', 'actor or encounter:squad'],
                         ['entered', 'When someone enters a zone', 'zone:actor or zone:encounter:squad']];
  const WORLD_KINDS = new Set(WORLD_MOMENTS.map((w) => w[0]));
  const worldMoment = (old, v) => `${String(old || '').split(':')[0]}:${String(v || '').trim()}`;
  function worldPick(r, attrs, key) {
    const kind = String(r || '').split(':')[0];
    const w = WORLD_MOMENTS.find((x) => x[0] === kind);
    if (!w || !w[2]) return '';
    return `<input ${attrs} data-k="${key}Name" type="text" value="${esc(String(r).slice(kind.length + 1))}" placeholder="${esc(w[2])}" title="${esc(w[2])}">`;
  }
  function momentOf(v) {
    if (v === 'filmed') return v;
    if (v === 'detected') return 'detected:nk';
    if (v === 'trespass') return 'trespass:allies';
    if (WORLD_KINDS.has(v)) return `${v}:`;
    const pool = st.current || st.shared || {};
    if (v === 'zone') return `zone:${(pool.zones || [])[0] || ''}`;
    if (v === 'dead') return `dead:${(pool.squads || [])[0] || ''}`;
    if (v === 'near') return `near:20:${(pool.squads || [])[0] || ''}`;
    if (v === 'spotted') return `spotted:25:${(pool.squads || [])[0] || ''}`;
    return v;
  }
  // a squad picked for a squad's moment: wiped out, or the player near it (keeping its metres)
  function squadMoment(old, sq) {
    const m = /^(near|spotted):([^:]*):/.exec(String(old || ''));
    return m ? `${m[1]}:${m[2] || 20}:${sq}` : `dead:${sq}`;
  }
  function nearMetres(old, v) {
    const m = /^(near|spotted):[^:]*:(.*)$/.exec(String(old || ''));
    return `${m ? m[1] : 'near'}:${Math.max(1, Math.round(+v || 20))}:${m ? m[2] : ''}`;
  }
  // the squad picker for a "dead:" moment
  function deadPick(r, attrs, key) {
    r = String(r || '');
    const near = /^(?:near|spotted):([^:]*):(.*)$/.exec(r);
    if (!r.startsWith('dead:') && !near) return '';
    const squads = (st.current || st.shared || {}).squads || [], sq = near ? near[2] : r.slice(5);
    return (near ? `<label title="${r.startsWith('spotted:') ? 'How far one of the squad sees the player (facing them, a 120° cone; within 4 m any way)' : 'How close the player comes to one of the squad'}">within
        <input ${attrs} data-k="${key}Metres" type="number" min="1" step="5" value="${+near[1] || 20}"> m of</label>` : '')
      + `<select ${attrs} data-k="${key}"><option value="">(squad)</option>${squads.map((s) =>
      `<option ${s === sq ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select>`;
  }
  // "N seconds after" its moment (radio lines, squads that appear later, orders)
  function delayPick(x, attrs) {
    return `<label class="ms-delay" title="Seconds after its moment (blank: straight away)">after
      <input ${attrs} data-k="delay" type="number" min="0" step="5" value="${+x.delay > 0 ? +x.delay : ''}" placeholder="0"> s</label>`;
  }
  // a delay typed in: a number of seconds, or none
  function setDelay(x, v) {
    const n = Math.max(0, +v || 0);
    if (n > 0) x.delay = n; else delete x.delay;
  }
  function whenPick(value, attrs, zones, key = 'when', withEnd = false) {
    const r = value || 'start';
    const opts = [['start', 'When the mission starts']];
    if (withEnd) opts.push(['end', 'When the contract completes']);
    st.objectives.forEach((x, j) => opts.push([`starts:${j + 1}`, `When objective ${j + 1} starts`],
                                              [`done:${j + 1}`, `When objective ${j + 1} is done`]));
    opts.push(['zone', 'When the player enters a zone'], ['dead', 'When a squad is wiped out'],
              ['near', 'When the player comes near a squad'], ['spotted', 'When one of a squad sees the player'],
              ...WORLD_MOMENTS.map((w) => [w[0], w[1]]));
    const isZone = r.startsWith('zone:'), isDead = /^(dead|near|spotted):/.test(r), squadKind = r.split(':')[0];
    const world = WORLD_KINDS.has(r.split(':')[0]) ? r.split(':')[0] : '';
    const zone = isZone ? r.slice(5) : '';
    return `<select ${attrs} data-k="${key}">${opts.map(([v, t]) =>
        `<option value="${v}" ${(isZone ? v === 'zone' : isDead ? v === squadKind : world ? v === world : v === r) ? 'selected' : ''}>${t}</option>`).join('')}</select>`
      + deadPick(r, attrs, `${key}Squad`) + worldPick(r, attrs, key) + `${isZone
      ? `<select ${attrs} data-k="${key}Zone"><option value="">(zone)</option>${zones.map((z) =>
          `<option ${z === zone ? 'selected' : ''}>${esc(z)}</option>`).join('')}</select>` : ''}`;
  }
  // Voice lines: the game's own (searched by what's said, or cue), and the
  // mod's new ones; ▶ plays one, Use puts it on the radio line.
  let voices = null, voiceFor = null, voiceAudio = null;
  async function loadVoices() {
    if (!voices) {
      try { voices = await (await fetch('/api/voices')).json(); } catch (e) { voices = []; }
    }
    return voices;
  }
  function voiceText(cue) {
    const low = String(cue || '').toLowerCase();
    const v = (voices || []).find((x) => x.cue.toLowerCase() === low);
    return v ? v.text : '';
  }
  function drawVoices() {
    const q = $('ms-voice-q').value.trim().toLowerCase();
    const words = q.split(/\s+/).filter(Boolean);
    const hits = (voices || []).filter((v) => words.every((w) => v.text.toLowerCase().includes(w) || v.cue.toLowerCase().includes(w)));
    $('ms-voice-list').innerHTML = hits.slice(0, 60).map((v) => `<div class="ms-voice">
        <button data-play="${esc(v.cue)}" title="Listen">▶</button><button data-use="${esc(v.cue)}">Use</button>
        <b>${esc(v.cue)}</b>${v.mod ? ' (this mod)' : ''} ${esc(v.text)}</div>`).join('')
      + `<p class="hint">${hits.length > 60 ? `${hits.length} lines: showing 60, search for more words` : `${hits.length} line${hits.length === 1 ? '' : 's'}`}.`
      + ` With one of the game's voices, leave the line's text empty to keep its own subtitle: text there replaces that subtitle wherever the game plays the line.</p>`;
  }
  async function openVoices(k) {
    voiceFor = k;
    $('ms-voice-find').hidden = false;
    $('ms-voice-list').innerHTML = '<p class="hint">Loading the game\'s voice lines...</p>';
    // under the line it's for
    document.querySelectorAll('#ms-radio .ms-obj')[k].after($('ms-voice-find'));
    await loadVoices();
    drawVoices();
    $('ms-voice-q').focus();
  }
  $('ms-voice-q').addEventListener('input', drawVoices);
  $('ms-voice-list').addEventListener('click', (e) => {
    const play = e.target.dataset.play, use = e.target.dataset.use;
    if (play) {
      if (voiceAudio) voiceAudio.pause();
      voiceAudio = new Audio(`/api/voice/${encodeURIComponent(play)}.wav`);
      voiceAudio.play().catch((err) => status(`Couldn't play ${play}: ${err.message}`, true));
    } else if (use && voiceFor !== null && st.radio[voiceFor]) {
      st.radio[voiceFor].sound = use;
      $('ms-voice-find').hidden = true;
      $('ms-radio').after($('ms-voice-find'));
      drawRadio(); drawMusic(); drawWeather(); edited();
    }
  });

  // ---------------------------------------------------------------- music
  // A track at a moment (the game's own: card themes, faction action and
  // explore themes), or back to normal; ▶ plays it here.
  let tracks = null, trackAudio = null;
  async function drawMusic() {
    if (!tracks) {
      try { tracks = await (await fetch('/api/music')).json(); } catch (e) { tracks = []; }
    }
    const zones = (st.current || st.shared || {}).zones || [];
    $('ms-music').innerHTML = st.music.map((x, k) => `<div class="ms-obj"><b>Music ${k + 1}</b>
        ${whenPick(x.when, `data-m="${k}"`, zones, 'when', true)}${x.when === 'end' ? '' : delayPick(x, `data-m="${k}"`)}
        <select data-m="${k}" data-k="play"><option value="normal" ${x.play === 'normal' ? 'selected' : ''}>Back to normal (the faction's music)</option>
          ${tracks.map((t) => `<option value="${esc(t)}" ${t.toLowerCase() === String(x.play || '').toLowerCase() ? 'selected' : ''}>${esc(t.replace(/^music\./, ''))}</option>`).join('')}</select>
        <span class="buttons">${x.play && x.play !== 'normal' ? `<button data-m="${k}" data-a="play" title="Listen (a long track takes a moment)">▶</button>` : ''}
          <button data-m="${k}" data-a="del">Delete</button></span></div>`).join('')
      || '<p class="hint">No music changes: the faction\'s own plays.</p>';
  }
  $('ms-music').addEventListener('input', (e) => {
    const k = e.target.dataset.m, key = e.target.dataset.k;
    if (k === undefined || !key) return;
    const x = st.music[+k];
    if (key === 'delay') { setDelay(x, e.target.value); edited(); return; }
    if (key === 'when') x.when = momentOf(e.target.value);
    else if (key === 'whenZone') x.when = `zone:${e.target.value}`;
    else if (key === 'whenName') { x.when = worldMoment(x.when, e.target.value); edited(); return; }
    else if (key === 'whenSquadMetres') x.when = nearMetres(x.when, e.target.value);
    else if (key === 'whenSquad') x.when = squadMoment(x.when, e.target.value);
    else x[key] = e.target.value;
    drawMusic(); edited();
  });
  $('ms-music').addEventListener('click', (e) => {
    const k = e.target.dataset.m, a = e.target.dataset.a;
    if (k === undefined || !a) return;
    if (a === 'del') { st.music.splice(+k, 1); drawMusic(); edited(); return; }
    if (a === 'play') {
      if (trackAudio) trackAudio.pause();
      status('Loading the track...');
      trackAudio = new Audio(`/api/voice/${encodeURIComponent(st.music[+k].play)}.wav`);
      trackAudio.play().then(() => status('')).catch((err) => status(`Couldn't play it: ${err.message}`, true));
    }
  });
  // ---------------------------------------------------------------- weather
  // One of the map's atmosphere presets at a moment (forced, as retail's
  // prison), or back to normal (the map's weather zones decide again).
  function drawWeather() {
    const zones = (st.current || st.shared || {}).zones || [];
    const presets = (ctx.skyPresets && ctx.skyPresets()) || [];
    $('ms-weather').innerHTML = st.weather.map((x, k) => `<div class="ms-obj"><b>Weather ${k + 1}</b>
        ${whenPick(x.when, `data-s="${k}"`, zones, 'when', true)}${x.when === 'end' ? '' : delayPick(x, `data-s="${k}"`)}
        <select data-s="${k}" data-k="preset"><option value="normal" ${x.preset === 'normal' ? 'selected' : ''}>Back to normal (the map's own)</option>
          ${presets.map((p) => `<option ${String(p).toLowerCase() === String(x.preset || '').toLowerCase() ? 'selected' : ''}>${esc(p)}</option>`).join('')}
          ${x.preset && x.preset !== 'normal' && !presets.some((p) => p.toLowerCase() === x.preset.toLowerCase()) ? `<option selected>${esc(x.preset)}</option>` : ''}</select>
        <span class="buttons"><button data-s="${k}" data-a="del">Delete</button></span></div>`).join('')
      || '<p class="hint">No weather changes: the map\'s own (its weather zones) decides.</p>';
  }
  $('ms-weather').addEventListener('input', (e) => {
    const k = e.target.dataset.s, key = e.target.dataset.k;
    if (k === undefined || !key) return;
    const x = st.weather[+k];
    if (key === 'delay') { setDelay(x, e.target.value); edited(); return; }
    if (key === 'when') x.when = momentOf(e.target.value);
    else if (key === 'whenZone') x.when = `zone:${e.target.value}`;
    else if (key === 'whenName') { x.when = worldMoment(x.when, e.target.value); edited(); return; }
    else if (key === 'whenSquadMetres') x.when = nearMetres(x.when, e.target.value);
    else if (key === 'whenSquad') x.when = squadMoment(x.when, e.target.value);
    else x[key] = e.target.value;
    drawWeather(); edited();
  });
  $('ms-weather').addEventListener('click', (e) => {
    if (e.target.dataset.a !== 'del') return;
    st.weather.splice(+e.target.dataset.s, 1);
    drawWeather(); edited();
  });
  $('ms-add-weather').onclick = () => {
    const presets = (ctx.skyPresets && ctx.skyPresets()) || [];
    st.weather.push({when: 'start', preset: presets[0] || 'normal'});
    drawWeather(); edited();
  };
  $('ms-add-music').onclick = () => { st.music.push({when: 'start', play: 'music.Card_miniboss'}); drawMusic(); edited(); };

  function drawRadio() {
    if ($('ms-voice-find').parentElement === $('ms-radio')) $('ms-radio').after($('ms-voice-find'));
    const m = st.current;
    const zones = m ? m.zones : (st.shared || {}).zones || [];
    $('ms-radio').innerHTML = st.radio.map((r, k) => `<div class="ms-obj"><b>Line ${k + 1}</b>
        ${whenPick(r.when, `data-r="${k}"`, zones, 'when', true)}${r.when === 'end' ? '' : delayPick(r, `data-r="${k}"`)}
        <input data-r="${k}" data-k="sound" type="text" value="${esc(r.sound)}" placeholder="Voice (optional): fio.S10START"
          title="A voice cue as bank.cue: the game's own, or one your mod adds as sounds/<bank>/new/<cue>.wav">
        <button data-r="${k}" data-a="voice" title="Search the game's voice lines">Find voice</button>
        <input data-r="${k}" data-k="text" type="text" value="${esc(r.text)}"
          placeholder="${esc(r.sound && voiceText(r.sound) ? `Subtitle: ${voiceText(r.sound)}` : 'Subtitle, or the message with no voice')}">
        <span class="buttons"><button data-r="${k}" data-a="up">Up</button><button data-r="${k}" data-a="del">Delete</button></span></div>`)
      .join('') || '<p class="hint">No radio lines.</p>';
  }
  $('ms-radio').addEventListener('input', (e) => {
    const k = e.target.dataset.r, key = e.target.dataset.k;
    if (k === undefined || !key) return;
    const r = st.radio[+k];
    if (key === 'delay') { setDelay(r, e.target.value); edited(); return; }
    if (key === 'when') {
      const zones = st.current ? st.current.zones : (st.shared || {}).zones || [];
      r.when = momentOf(e.target.value);
      drawRadio(); drawMusic(); drawWeather(); edited(); return;
    }
    if (key === 'whenZone') r.when = `zone:${e.target.value}`;
    else if (key === 'whenName') r.when = worldMoment(r.when, e.target.value);
    else if (key === 'whenSquadMetres') r.when = nearMetres(r.when, e.target.value);
    else if (key === 'whenSquad') r.when = squadMoment(r.when, e.target.value);
    else r[key] = e.target.value.trim();
    edited();
  });
  $('ms-radio').addEventListener('click', (e) => {
    if (e.target.dataset.a === 'voice') { openVoices(+e.target.dataset.r); return; }
    const k = +e.target.dataset.r, a = e.target.dataset.a;
    if (!a) return;
    if (a === 'del') st.radio.splice(k, 1);
    else if (a === 'up' && k > 0) [st.radio[k - 1], st.radio[k]] = [st.radio[k], st.radio[k - 1]];
    drawRadio(); drawMusic(); drawWeather(); edited();
  });
  // ---------------------------------------------------------------- squads that appear later
  // Only the mission's own squads (its layer is split at build time).
  function drawWaves() {
    const m = st.current;
    const own = m ? (m.squads || []).filter((s) => (m.own || []).includes(s)) : [];
    const zones = (m || st.shared || {}).zones || [];
    $('ms-waves').innerHTML = st.waves.map((w, k) => `<div class="ms-obj"><b>Squad ${k + 1}</b>
        <select data-w="${k}" data-k="squad"><option value="">(squad)</option>${own.map((s) =>
          `<option ${s === w.squad ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select>
        appears ${whenPick(w.when, `data-w="${k}"`, zones)}${delayPick(w, `data-w="${k}"`)}
        <label title="Also these named objects of the mission's layer (vehicles, props) arrive with it, or alone without a squad">Objects
          <input data-w="${k}" data-k="objects" type="text" value="${esc((w.objects || []).join(', '))}" placeholder="name, name"></label>
        <span class="buttons"><button data-w="${k}" data-a="del">Delete</button></span></div>`)
      .join('') || '<p class="hint">None: every squad is there from the start.</p>';
  }
  $('ms-waves').addEventListener('input', (e) => {
    const k = e.target.dataset.w, key = e.target.dataset.k;
    if (k === undefined || !key) return;
    const w = st.waves[+k];
    if (key === 'delay') { setDelay(w, e.target.value); edited(); return; }
    if (key === 'objects') {
      const l = e.target.value.split(',').map((s) => s.trim()).filter(Boolean);
      if (l.length) w.objects = l; else delete w.objects;
      edited(); return;
    }
    if (key === 'when') {
      const zones = (st.current || st.shared || {}).zones || [];
      w.when = momentOf(e.target.value);
    } else if (key === 'whenZone') w.when = `zone:${e.target.value}`;
    else if (key === 'whenName') { w.when = worldMoment(w.when, e.target.value); edited(); return; }
    else if (key === 'whenSquadMetres') w.when = nearMetres(w.when, e.target.value);
    else if (key === 'whenSquad') w.when = squadMoment(w.when, e.target.value);
    else w[key] = e.target.value;
    drawWaves(); edited();
  });
  $('ms-waves').addEventListener('click', (e) => {
    if (e.target.dataset.a !== 'del') return;
    st.waves.splice(+e.target.dataset.w, 1);
    drawWaves(); edited();
  });
  $('ms-add-wave').onclick = () => { st.waves.push({when: 'start', squad: ''}); drawWaves(); edited(); };

  // ---------------------------------------------------------------- support
  // Support items for the mission (airstrikes, vehicle drops, crates), as
  // retail's tSupport: added when it starts, the default back when it ends.
  let supportItems = null;
  async function drawSupport() {
    if (!supportItems) {
      supportItems = [];
      try {
        const all = await (await fetch('/api/templates')).json();
        supportItems = all.map((t) => t.name).filter((n) => /^template_support_/i.test(n)).sort((a, b) => a.localeCompare(b));
      } catch (e) { /* the list stays empty: names can still be typed */ }
      $('ms-support-items').innerHTML = supportItems.map((n) => `<option value="${esc(n)}">`).join('');
    }
    $('ms-support').innerHTML = st.support.map((s, k) => `<div class="ms-obj"><b>Item ${k + 1}</b>
        <input data-s="${k}" data-k="item" type="text" list="ms-support-items" value="${esc(s.item)}" placeholder="template_support_...">
        <label title="How many uses it gives (blank: retail's default)">Count <input data-s="${k}" data-k="count" type="number" min="0" step="1"
          value="${+s.count > 0 ? +s.count : ''}" placeholder="default"></label>
        <span class="buttons"><button data-s="${k}" data-a="del">Delete</button></span></div>`)
      .join('') || '<p class="hint">None: the player has their usual support.</p>';
  }
  $('ms-support').addEventListener('change', (e) => {
    const k = e.target.dataset.s, key = e.target.dataset.k;
    if (k === undefined || !key) return;
    st.support[+k][key] = key === 'count' ? Math.max(0, Math.floor(+e.target.value || 0)) : e.target.value.trim();
    edited();
  });
  $('ms-support').addEventListener('click', (e) => {
    if (e.target.dataset.a !== 'del') return;
    st.support.splice(+e.target.dataset.s, 1);
    drawSupport(); edited();
  });
  $('ms-add-support').onclick = () => { st.support.push({item: 'template_support_gunship', count: 1}); drawSupport(); edited(); };

  // ---------------------------------------------------------------- shop unlocks
  function drawUnlocks() {
    drawSupport();      // (fills the support items list the inputs share)
    $('ms-unlocks').innerHTML = st.unlocks.map((u, k) => `<div class="ms-obj">
        <input data-u="${k}" type="text" list="ms-support-items" value="${esc(u)}" placeholder="template_support_...">
        <span class="buttons"><button data-u="${k}" data-a="del">Delete</button></span></div>`).join('')
      || '<p class="hint">No shop unlocks.</p>';
  }
  $('ms-unlocks').addEventListener('change', (e) => {
    if (e.target.dataset.u === undefined || e.target.tagName !== 'INPUT') return;
    st.unlocks[+e.target.dataset.u] = e.target.value.trim();
    edited();
  });
  $('ms-unlocks').addEventListener('click', (e) => {
    if (e.target.dataset.a !== 'del') return;
    st.unlocks.splice(+e.target.dataset.u, 1);
    drawUnlocks(); edited();
  });
  $('ms-add-unlock').onclick = () => { st.unlocks.push('template_support_deliverH2'); drawUnlocks(); edited(); };
  for (const id of ['ms-done-subject', 'ms-done-body']) $(id).addEventListener('input', edited);

  // ---------------------------------------------------------------- squad orders
  // At a moment (as radio lines), a squad attacks the player, holds, moves to
  // one of its encounter's point sets, closes in on the player, or walks a path.
  const ORDER_NAMES = {attack: 'Attack (the player, someone or a squad)', hold: 'Hold position', move: 'Move to point set',
                       close: 'Close in on the player', path: 'Walk / drive a path', follow: 'Follow someone',
                       board: 'Get into a vehicle', exit: 'Get out of their vehicle', strike: 'Blow up (scripted strike)'};
  // 0.432: an order's other fields (data-f as the objectives': text, num, bool, list)
  const oText = (k, key, v, ph, title) =>
    `<input data-o="${k}" data-k="${key}" data-f="text" type="text" value="${esc(v)}" placeholder="${esc(ph)}" title="${esc(title || ph)}">`;
  const oNum = (k, key, v, label, ph, title, step = 0.1) =>
    `<label title="${esc(title)}">${label} <input data-o="${k}" data-k="${key}" data-f="num" type="number" min="0" step="${step}" value="${v ?? ''}" placeholder="${esc(ph)}"></label>`;
  function orderFields(o, k, squads) {
    const bits = [];
    bits.push(`<label title="Named people or vehicles (crewed tanks, placed objects) instead of a squad">or named
      <input data-o="${k}" data-k="targets" data-f="list" type="text" value="${esc((o.targets || []).join(', '))}" placeholder="actor, actor"></label>`);
    if (o.do === 'attack') {
      bits.push(oText(k, 'target', o.target, 'Target actor (player0)', 'Someone to attack instead of the player'));
      bits.push(`<label title="Attack this squad's members one at a time, the next once the last is down">or squad
        <select data-o="${k}" data-k="target_squad" data-f="text"><option value="">(none)</option>${squads.map((s) =>
          `<option ${s === o.target_squad ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select></label>`);
      if (o.target_squad) {
        // 0.515: the nearest foe one of them can see, picked again every 3 s
        bits.push(`<label title="In list order: the first living member until he's down. Seen: every 3 s the nearest living one any of them can see (a clear line), else the nearest">Pick
          <select data-o="${k}" data-k="pick" data-f="text">${['', 'seen'].map((s) =>
            `<option value="${s}" ${(o.pick || '') === s ? 'selected' : ''}>${s || 'in list order'}</option>`).join('')}</select></label>`);
        if (o.pick) {
          bits.push(`<label title="The player is one of the foes too"><input data-o="${k}" data-k="player" data-f="bool" type="checkbox" ${o.player ? 'checked' : ''}> and the player</label>`);
          bits.push(oNum(k, 'range', o.range, 'Look (m)', '150', 'How far they look for a foe (10 to 400)', 10));
        }
      }
    }
    if (o.do === 'follow') {
      bits.push(oText(k, 'target', o.target, 'Who to follow (player0)'));
      // 0.534: how they keep up
      bits.push(paceSelect(`data-o="${k}"`, o.follow_speed));
      // 0.511: vehicles park round the target and are never lost
      bits.push(`<label title="Vehicles gather round the target and stop when it stops, instead of circling it; one left far behind is brought up on its route"><input data-o="${k}" data-k="park" data-f="bool" type="checkbox" ${o.park !== false ? 'checked' : ''}> Vehicles park round it</label>`);
      if (o.park !== false) {
        const ring = Array.isArray(o.ring) ? o.ring : [];
        bits.push(oNum(k, 'ring_near', ring[0], 'Ring from (m)', '10', 'The nearest follower stops this far from the target', 1),
                  oNum(k, 'ring_far', ring[1], 'to (m)', '20', 'The farthest follower stops this far from the target (the others between)', 1),
                  oNum(k, 'resume', o.resume, 'Resume past (m)', '30', 'Parked ones follow again once the target is this far off', 5),
                  oNum(k, 'catch_up', o.catch_up === false ? '' : o.catch_up, 'Bring up from (m)', '150', 'One this far behind is put on the target\'s route 60 to 120 m back', 10));
      }
    }
    if (o.do === 'board') {
      bits.push(oText(k, 'vehicle', o.vehicle, 'Vehicle name', 'The vehicle they get into'));
      bits.push(`<label>Seat <select data-o="${k}" data-k="seat" data-f="text">${['passenger', 'driver', 'gunner'].map((s) =>
        `<option ${(o.seat || 'passenger') === s ? 'selected' : ''}>${s}</option>`).join('')}</select></label>`);
    }
    if (o.do === 'path') {
      bits.push(oNum(k, 'speed', o.speed, 'Speed', '1', '0 to 4 (1: their normal pace)'));
      bits.push(`<label title="Drive it once to the end, not round and round"><input data-o="${k}" data-k="oneway" data-f="bool" type="checkbox" ${o.oneway ? 'checked' : ''}> One way</label>`);
      if (o.oneway) bits.push(oNum(k, 'anchor', o.anchor, 'Anchor (m)', 'none', 'A vehicle held within so many metres of where it stops (retail: 45)', 5));
      // 0.513: PathMove's words (the priority, where on the path it starts, given at once or queued)
      bits.push(`<label title="hiPri (default), medPri, loPri, or none (retail's drive-ins give none)">Priority <select data-o="${k}" data-k="priority" data-f="text">${['', 'med', 'lo', 'none'].map((s) =>
        `<option value="${s}" ${(o.priority || '') === s ? 'selected' : ''}>${s || 'hi'}</option>`).join('')}</select></label>`);
      bits.push(`<label title="From the path's nearest point (default) or its first">Start <select data-o="${k}" data-k="node" data-f="text">${['', 'first'].map((s) =>
        `<option value="${s}" ${(o.node || '') === s ? 'selected' : ''}>${s || 'closest'}</option>`).join('')}</select></label>`);
      bits.push(`<label title="Ai_Command (replaces what it's doing) instead of Ai_CommandQueue (after it)"><input data-o="${k}" data-k="now" data-f="bool" type="checkbox" ${o.now ? 'checked' : ''}> At once</label>`);
    }
    if (o.do === 'move') {
      // 0.514: no priority, as retail's advances (they fight whoever they meet on the way)
      bits.push(`<label title="hi (default): they walk through fire. none: queued with no priority, as retail's advances, so they fight on the way">Priority <select data-o="${k}" data-k="priority" data-f="text">${['', 'med', 'lo', 'none'].map((s) =>
        `<option value="${s}" ${(o.priority || '') === s ? 'selected' : ''}>${s || 'hi'}</option>`).join('')}</select></label>`);
    }
    if (o.do === 'strike') bits.push(oNum(k, 'spacing', o.spacing, 'Seconds apart', '1', 'Between one blast and the next', 0.5));
    bits.push(`<label title="They change sides first (a friendly party turning on the player)">Side <select data-o="${k}" data-k="faction" data-f="text">
      <option value="">(as they are)</option>${['allies', 'china', 'mafia', 'sk', 'nk', 'civ'].map((f) =>
        `<option ${o.faction === f ? 'selected' : ''}>${f}</option>`).join('')}</select></label>`);
    return `<div class="ms-sub">${bits.join(' ')}</div>`;
  }
  function drawOrders() {
    const m = st.current;
    const pool = m || st.shared || {};
    const squads = pool.squads || [], zones = pool.zones || [], paths = pool.paths || [], sets = pool.sets || {};
    $('ms-orders').innerHTML = st.orders.map((o, k) => {
      const to = o.do === 'move'
        ? `<select data-o="${k}" data-k="to"><option value="">(point set)</option>${(sets[o.squad] || ['A', 'B', 'C']).map((x) =>
            `<option ${x === o.to ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select>`
        : o.do === 'path'
          ? `<select data-o="${k}" data-k="to"><option value="">(path)</option>${paths.map((x) =>
              `<option ${x === o.to ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select>` : '';
      return `<div class="ms-obj"><b>Order ${k + 1}</b>
        ${whenPick(o.when, `data-o="${k}"`, zones)}${delayPick(o, `data-o="${k}"`)}
        <select data-o="${k}" data-k="squad"><option value="">(squad)</option>${squads.map((s) =>
          `<option ${s === o.squad ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select>
        <select data-o="${k}" data-k="do">${Object.entries(ORDER_NAMES).map(([v, t]) =>
          `<option value="${v}" ${v === o.do ? 'selected' : ''}>${t}</option>`).join('')}</select>
        ${to}
        ${orderFields(o, k, squads)}
        <span class="buttons"><button data-o="${k}" data-a="del">Delete</button></span></div>`;
    }).join('') || '<p class="hint">No orders: squads stand where they are placed.</p>';
    drawActions();
  }
  $('ms-orders').addEventListener('input', (e) => {
    const k = e.target.dataset.o, key = e.target.dataset.k;
    if (k === undefined || !key) return;
    const o = st.orders[+k];
    const f = e.target.dataset.f;
    if (f) {
      const v = e.target.value;
      if (f === 'bool' && key === 'park') { if (e.target.checked) delete o.park; else o.park = false; }
      else if (f === 'bool') { if (e.target.checked) o[key] = true; else delete o[key]; }
      else if (f === 'num' && (key === 'ring_near' || key === 'ring_far')) {
        const ring = Array.isArray(o.ring) ? o.ring.slice() : [10, 20];
        ring[key === 'ring_near' ? 0 : 1] = v === '' || isNaN(+v) ? (key === 'ring_near' ? 10 : 20) : +v;
        if (ring[0] === 10 && ring[1] === 20) delete o.ring; else o.ring = ring;
      }
      else if (f === 'num') { if (v === '' || isNaN(+v)) delete o[key]; else o[key] = +v; }
      else if (f === 'list') {
        const l = v.split(',').map((s) => s.trim()).filter(Boolean);
        if (l.length) { o[key] = l; if (key === 'targets') delete o.squad; } else delete o[key];
      } else if (v.trim()) o[key] = v.trim(); else delete o[key];
      if (key === 'follow_speed' && o.follow_speed === 'match') delete o.follow_speed;   // the default
      if (key === 'target' && o.target) delete o.target_squad;
      if (!o.target_squad) { delete o.pick; delete o.player; delete o.range; }
      if (key === 'pick' && !o.pick) { delete o.player; delete o.range; }
      if (key === 'target_squad' && o.target_squad) delete o.target;
      if (f === 'bool' || e.target.tagName === 'SELECT') drawOrders();
      edited(); return;
    }
    if (key === 'delay') { setDelay(o, e.target.value); edited(); return; }
    if (key === 'when') {
      const zones = (st.current || st.shared || {}).zones || [];
      o.when = momentOf(e.target.value);
    } else if (key === 'whenZone') o.when = `zone:${e.target.value}`;
    else if (key === 'whenName') { o.when = worldMoment(o.when, e.target.value); edited(); return; }
    else if (key === 'whenSquadMetres') o.when = nearMetres(o.when, e.target.value);
    else if (key === 'whenSquad') o.when = squadMoment(o.when, e.target.value);
    else {
      o[key] = e.target.value;
      if (key === 'do' || key === 'squad') delete o.to;     // a different list of places
      if (key === 'squad' && o.squad) delete o.targets;     // a squad or named ones, not both
    }
    drawOrders(); edited();
  });
  $('ms-orders').addEventListener('click', (e) => {
    if (e.target.dataset.a !== 'del') return;
    st.orders.splice(+e.target.dataset.o, 1);
    drawOrders(); edited();
  });
  $('ms-add-order').onclick = () => { st.orders.push({when: 'start', squad: '', do: 'attack'}); drawOrders(); edited(); };

  // ---------------------------------------------------------------- world events (0.438)
  // Things done to the world at a moment, as retail's contracts do: troop
  // buildings switched, an alarm sounded, an airstrike or flyby, traffic
  // changed, money paid, someone hurt, a landing troop drop, soldiers spawned
  // (again and again until a moment).
  const ACTION_NAMES = {spawner: 'Troop buildings', alarm: 'Sound alarms', airstrike: 'Airstrike', flyby: 'Plane flies over',
                        traffic: 'Traffic', pay: 'Pay the player', damage: 'Hurt someone', drop: 'Troop drop (lands, they get out)',
                        spawn: 'Soldiers appear (repeating)', mail: 'Send a mail', popup: 'Tutorial popup',
                        relation: 'Two factions\' relation', mood: 'Faction mood now', invincible: 'Invincible',
                        zones: 'Zones on or off', jammer: 'GPS jammer', shop: 'Shop open or closed',
                        time: 'Add time to the clock', complete: 'Objective done now (skip ahead)', lose: 'Bonus objective lost',
                        clear: 'Remove a squad\'s survivors'};
  const SPAWNER_STATES = {on: 'On', off: 'Off', danger: 'On alert (danger)', normal: 'Calm (normal)', reset: 'Reset'};
  const AIRSTRIKES = ['template_sam_artillery', 'template_sam_artillery3', 'template_sam_cruisemissile', 'template_sam_smartbomb',
                      'template_sam_tankbuster', 'template_sam_airsuperiority'];
  const PLANES = ['F22', 'template_f22_for_killbox', 'template_china_support_frogfoot', 'template_c17_ext'];
  const list = (v) => (Array.isArray(v) ? v : v ? [v] : []).join(', ');
  function actionWhat(a) {
    const t = a.targets || a.zones || [];
    if (a.do === 'pay') return a.amount ? `: ${money(a.amount)}` : '';
    if (a.do === 'spawn') return a.template ? `: ${a.count || 1} x ${a.template}${a.path ? ` driving in on ${a.path}` : ''}${a.every ? ` every ${a.every} s` : ''}` : '';
    if (a.do === 'drop') return a.vehicle ? `: ${a.vehicle}` : '';
    if (a.do === 'mail') return a.id ? `: ${a.id}` : a.subject ? `: "${a.subject}"` : '';
    if (a.do === 'popup') return a.title || a.text ? `: "${a.title || a.text}"` : '';
    return t.length ? `: ${t.join(', ')}` : a.target ? `: on ${a.target}` : '';
  }
  const aText = (k, key, v, ph, title, dl) =>
    `<input data-a="${k}" data-k="${key}" data-f="text" type="text" ${dl ? `list="${dl}"` : ''} value="${esc(v)}" placeholder="${esc(ph)}" title="${esc(title || ph)}">`;
  const aArea = (k, key, v, ph, title) =>
    `<textarea data-a="${k}" data-k="${key}" data-f="text" rows="3" placeholder="${esc(ph)}" title="${esc(title || ph)}">${esc(v)}</textarea>`;
  const aList = (k, key, v, ph, title) =>
    `<input data-a="${k}" data-k="${key}" data-f="list" type="text" value="${esc(list(v))}" placeholder="${esc(ph)}" title="${esc(title || ph)}">`;
  const aNum = (k, key, v, label, ph, title, step = 1, min = 0) =>
    `<label title="${esc(title)}">${label} <input data-a="${k}" data-k="${key}" data-f="num" type="number" min="${min}" step="${step}" value="${v ?? ''}" placeholder="${esc(ph)}"></label>`;
  const aBool = (k, key, v, label, title) =>
    `<label title="${esc(title)}"><input data-a="${k}" data-k="${key}" data-f="bool" type="checkbox" ${v ? 'checked' : ''}> ${label}</label>`;
  const aSel = (k, key, v, opts, none) => `<select data-a="${k}" data-k="${key}" data-f="text">${none !== undefined ? `<option value="">${esc(none)}</option>` : ''}${opts.map(([o, t]) =>
    `<option value="${esc(o)}" ${o === v ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select>`;
  // where: a spot set from the view, or an actor
  const aPlace = (a, k) => `<span title="Where: the view's centre when set, or an actor's position">at
      ${Array.isArray(a.at) ? `<span class="ms-tag">${a.at.map((v) => Math.round(v)).join(', ')}</span>` : ''}
      <button data-a="${k}" data-act="here">${Array.isArray(a.at) ? 'Move here' : 'Set here'}</button> or ${aText(k, 'target', a.target, 'an actor', 'An actor where it happens (instead of a spot)')}</span>`;
  function actionFields(a, k, squads, zones) {
    const b = [];
    if (a.do === 'spawner') {
      b.push(aList(k, 'targets', a.targets, 'spawner buildings', 'The troop buildings (their names)'));
      b.push(`<label>State ${aSel(k, 'state', a.state, Object.entries(SPAWNER_STATES), '(as it is)')}</label>`);
      b.push(aText(k, 'template', a.template, 'who they send out (template_...)', 'Who the buildings send out from now on'));
    } else if (a.do === 'alarm') {
      b.push(aList(k, 'targets', a.targets, 'alarms', 'The alarms sounded (their names)'));
    } else if (a.do === 'airstrike') {
      b.push(`<label>Strike ${aSel(k, 'template', a.template || AIRSTRIKES[0], AIRSTRIKES.map((t) => [t, t.replace('template_sam_', '')]))}</label>`);
      b.push(aPlace(a, k), aNum(k, 'heading', a.heading, 'Heading', '0', 'Where it comes from (degrees)', 15, -360));
    } else if (a.do === 'flyby') {
      b.push(`<label>Plane ${aSel(k, 'plane', a.plane || 'F22', PLANES.map((t) => [t, t]))}</label>`);
      b.push(aPlace(a, k), aNum(k, 'heading', a.heading, 'Heading', '0', 'Its direction (degrees)', 15, -360),
             aNum(k, 'height', a.height, 'Height', '40', 'Metres above the spot', 5));
    } else if (a.do === 'traffic') {
      b.push(aList(k, 'zones', a.zones, 'traffic zones', 'The map\'s traffic zones it changes'));
      b.push(aList(k, 'paths', a.paths, 'traffic paths', 'Traffic routes switched on or off'));
      b.push(`<label>Turn ${aSel(k, 'on', a.on === undefined ? '' : String(a.on), [['true', 'on'], ['false', 'off']], '(leave)')}</label>`);
      b.push(aNum(k, 'density', a.density, 'Density', '(as it is)', 'How many it keeps alive near the player', 10));
      b.push(aList(k, 'spawn', a.spawn, 'adds who spawns (template_...)', 'Templates added to the zones'));
    } else if (a.do === 'pay') {
      b.push(aNum(k, 'amount', a.amount, 'Amount $', '25000', 'Paid now (less than 0: taken)', 1000, -10000000));
    } else if (a.do === 'damage') {
      b.push(aList(k, 'targets', a.targets, 'who (actors)', 'Named people or vehicles'));
      b.push(`<label>or squad <select data-a="${k}" data-k="squad" data-f="text"><option value="">(none)</option>${squads.map((s) =>
        `<option ${s === a.squad ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select></label>`);
      b.push(aNum(k, 'lose', a.lose, 'Lose %', '50', 'A share of their health taken (or set hit points)', 5, 1));
      b.push(aNum(k, 'hp', a.hp, 'or set HP', '', 'Their hit points set to this', 10, 1));
    } else if (a.do === 'drop') {
      b.push(aText(k, 'vehicle', a.vehicle, 'vehicle (crewed, riders aboard)', 'A helicopter or truck with its riders aboard (a board order first)'));
      b.push(aText(k, 'path', a.path, 'path to where it lands', 'It follows the path one way; a helicopter lands at its end', 'path-names'));
      b.push(aNum(k, 'speed', a.speed, 'Speed', '0.8', '0.1 to 4', 0.1, 0.1));
      b.push(aBool(k, 'attack', a.attack, 'They attack', 'Once out, the riders attack the player'));
      if (!a.out) b.push(aNum(k, 'anchor', a.anchor, 'Anchor (m)', 'none', 'The vehicle held within so many metres of where it stops (retail: 45)', 5, 1));
      // 0.516: as retail's APCDrop: the riders' squad and where they go, and the vehicle leaving
      b.push(aText(k, 'squad', a.squad, 'riders join squad (enc:squad)', 'Each rider joins this squad (Ai_SetSquad) before getting out'));
      if (a.squad) b.push(aText(k, 'node', a.node, 'then to point set', 'Once out, they TacticalMove to this point set of the squad\'s encounter'));
      if (!a.anchor) b.push(aText(k, 'out', a.out, 'then leaves on path', 'After the drop the vehicle drives this path (PathMove, hiPri) and is gone when it sleeps', 'path-names'));
      if (a.out) b.push(aNum(k, 'out_speed', a.out_speed, 'Leaving speed', '0.8', '0.1 to 4', 0.1, 0.1));
    } else if (a.do === 'spawn') {
      b.push(aText(k, 'template', a.template, 'who (template_...)', 'Who appears', 'templates'));
      b.push(aPlace(a, k), aNum(k, 'count', a.count, 'How many', '1', 'Each time (1 to 20)', 1, 1),
             aNum(k, 'every', a.every, 'Every (s)', 'once', 'Again after so many seconds (5 or more)', 5, 5),
             aNum(k, 'most', a.most, 'At most', '', 'How many in all', 1, 1));
      if (+a.every > 0) b.push(`<label>until ${whenPick(a.until || '', `data-a="${k}"`, zones, 'until')}</label>`);
      // 0.508: a drive-in, as retail's sw_sk1 SpawnVeh: a crewed vehicle made on a path, driving it
      b.push(aText(k, 'path', a.path, 'drives in on path (optional)', 'A crewed vehicle template made on this path, the given distance from the player, and driving it one way (retail\'s drive-ins); the spot above is used if no point is found', 'path-names'));
      if (a.path) {
        b.push(aNum(k, 'distance', a.distance, 'From the player (m)', '150', 'Made on the path this far from the player (retail: 180 to 200)', 10, 0),
               aNum(k, 'speed', a.speed, 'Speed', '0.5', '0.1 to 1 (retail: 0.5)', 0.1, 0.1),
               aText(k, 'name', a.name, 'name (optional)', 'What the vehicle is called, for moments such as arrived:<name> (one vehicle)'),
               aNum(k, 'anchor', a.anchor, 'Anchor (m)', 'none', 'Held within so many metres of where it stops (retail: 45)', 5, 1),
               // 0.516: retail SpawnVeh's Ai_SetSquad
               aText(k, 'squad', a.squad, 'joins squad (enc:squad)', 'The vehicle joins this squad (Ai_SetSquad), as retail\'s drive-ins'));
        b.push(aBool(k, 'attack', a.attack === true, 'They attack', 'The vehicle also attacks the player'));
      } else {
        b.push(aBool(k, 'attack', a.attack !== false, 'They attack', 'Each attacks the player'));
        // 0.517: each one made joins a squad (counted by its destroy, morale, attack...)
        b.push(aText(k, 'squad', a.squad, 'joins squad (enc:squad)', 'Each one made joins this squad (Ai_SetSquad), and counts for it'));
      }
    } else if (a.do === 'mail') {
      // 0.439: a mail in the PDA's inbox mid-contract (retail's Mail_Post), new or one the game has
      b.push(aText(k, 'subject', a.subject, 'subject', 'The new mail\'s subject'));
      b.push(aText(k, 'sender', a.sender, 'sender (as the contract mail\'s)', 'Who it\'s from (a text key)', 'ms-mail-senders'));
      b.push(aArea(k, 'body', a.body, 'what it says', 'The new mail\'s text'));
      b.push(`<label title="Post a mail the game or the mod already has instead (retail's help mails)">or existing
        ${aText(k, 'id', a.id, 'mail id (help_support, ...)', 'A mail in emails.ini', 'ms-help-mails')}</label>`);
    } else if (a.do === 'relation') {
      // 0.440: for the contract (put back after, unless kept)
      b.push(aList(k, 'factions', a.factions, 'two factions (china, nk)', 'allies, china, mafia, sk or nk'));
      b.push(aNum(k, 'value', a.value, 'Relation', '-100', '-100 (war) to 100', 10, -100));
      b.push(aBool(k, 'keep', a.keep, 'Keep after', 'Not put back when the contract ends'));
    } else if (a.do === 'mood') {
      b.push(`<label>Faction ${aSel(k, 'faction', a.faction, MOOD_FACTIONS.map((x) => [x, x === 'sk' ? 'SK' : x[0].toUpperCase() + x.slice(1)]), '(faction)')}</label>`);
      b.push(aNum(k, 'amount', a.amount, 'Change', '-10', 'Its mood toward the player, -100 to 100', 5, -100));
    } else if (a.do === 'invincible') {
      b.push(aList(k, 'targets', a.targets, 'who (actors)', 'Named people or vehicles'));
      b.push(`<label>or squad <select data-a="${k}" data-k="squad" data-f="text"><option value="">(none)</option>${squads.map((s) =>
        `<option ${s === a.squad ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select></label>`);
      b.push(aSel(k, 'on', a.on === false ? 'false' : '', [['false', 'Can be killed again']], 'Can\'t be killed'));
    } else if (a.do === 'clear') {
      // 0.471: a squad's survivors removed quietly, none near the player or in front of them
      b.push(`<label>Squad <select data-a="${k}" data-k="squad" data-f="text"><option value="">(none)</option>${squads.map((s) =>
        `<option ${s === a.squad ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select></label>`);
      b.push(aNum(k, 'beyond', a.beyond, 'Not within (m)', '40', 'Anyone nearer the player stays (tried again later)', 5));
      b.push(aNum(k, 'view', a.view, 'Not in front within (m)', '120', 'Anyone in front of the player this near stays', 10));
      b.push(aNum(k, 'retry', a.retry, 'Try again every (s)', '5', 'Seconds between tries for those who stayed; 0: once', 1));
    } else if (a.do === 'zones') {
      b.push(aList(k, 'zones', a.zones, 'zones', 'Their events (and moments) on or off: a trigger armed later'));
      b.push(aSel(k, 'on', a.on === false ? 'false' : '', [['false', 'Off']], 'On'));
      if (a.on !== false) {
        b.push(aText(k, 'faction', a.faction, 'owner faction (allies, sk, china, mafia...)', 'The zone\'s owner: its spotting the player trespassing is logged'));
        // 0.509: guarded ground, as retail's sw_sk2: warned, attacked while inside, stood down after
        b.push(aBool(k, 'guards', a.guards === true, 'Guarded by the faction', 'The owner faction\'s people near the player warn him when they see him inside, attack while he stays, and stand down once he leaves'));
        b.push(aList(k, 'guards', Array.isArray(a.guards) ? a.guards : [], 'or guards (actors, encounter:squad)', 'Only these people and squads guard it'));
        if (a.guards) {
          b.push(aNum(k, 'warn', a.warn, 'Warning (s)', '5', 'Seconds to leave after the warning', 1, 0),
                 aNum(k, 'see', a.see, 'Sight (m)', '40', 'How far a guard sees him (a clear line, a 120 degree cone; 4 m any way)', 5, 1),
                 aNum(k, 'range', a.range, 'Near (m)', '60', 'The faction\'s people this near the player guard it', 10, 5),
                 aNum(k, 'calm', a.calm, 'Stand down (s)', '3', 'Seconds out before they stand down', 1, 0),
                 aText(k, 'warn_voice', a.warn_voice, 'warning voice cue (optional)', 'A voice cue the guard says (retail: cso.541515cso)'));
        }
      }
    } else if (a.do === 'jammer') {
      b.push(aSel(k, 'on', a.on === false ? 'false' : '', [['false', 'Off']], 'On (GPS jammed; off when the contract ends)'));
    } else if (a.do === 'shop') {
      b.push(aSel(k, 'open', a.open === false ? 'false' : '', [['false', 'Closed']], 'Open'));
    } else if (a.do === 'time') {
      b.push(aNum(k, 'seconds', a.seconds, 'Seconds', '30', 'Added to the time limit and finish-fast clocks (less than 0: taken)', 5, -3600));
    } else if (a.do === 'complete' || a.do === 'lose') {
      b.push(`<label>Objective <select data-a="${k}" data-k="objective" data-f="obj"><option value="">(pick)</option>${st.objectives.map((o, j) =>
        a.do === 'lose' && !(+o.bonus > 0) ? '' : `<option value="${j + 1}" ${+a.objective === j + 1 ? 'selected' : ''}>${j + 1}: ${esc(o.text || OBJ_NAMES[o.type] || o.type)}</option>`).join('')}</select></label>`);
    } else if (a.do === 'popup') {
      // 0.439: retail's tutorial box (Utility_MessageBox); the game waits for the player to close it
      b.push(aText(k, 'title', a.title, 'title', 'The box\'s title'));
      b.push(aArea(k, 'text', a.text, 'what it says', 'The box\'s text; the game pauses until the player closes it'));
    }
    return `<div class="ms-sub">${b.join(' ')}</div>`;
  }
  function drawActions() {
    const pool = st.current || st.shared || {};
    const squads = pool.squads || [], zones = pool.zones || [];
    $('ms-actions').innerHTML = (st.actions || []).map((a, k) => `<div class="ms-obj"><b>Event ${k + 1}</b>
        ${whenPick(a.when, `data-a="${k}"`, zones)}${delayPick(a, `data-a="${k}"`)}
        <select data-a="${k}" data-k="do">${Object.entries(ACTION_NAMES).map(([v, t]) =>
          `<option value="${v}" ${v === a.do ? 'selected' : ''}>${t}</option>`).join('')}</select>
        ${actionFields(a, k, squads, zones)}
        <span class="buttons"><button data-a="${k}" data-act="del">Delete</button></span></div>`).join('')
      || '<p class="hint">No world events: buildings, alarms and traffic stay as the map has them.</p>';
  }
  $('ms-actions').addEventListener('input', (e) => {
    const k = e.target.dataset.a, key = e.target.dataset.k;
    if (k === undefined || !key) return;
    const a = st.actions[+k];
    const f = e.target.dataset.f, v = e.target.value;
    if (f) {
      if (f === 'bool') {
        if (key === 'attack' && a.do === 'spawn' && !a.path) { if (e.target.checked) delete a.attack; else a.attack = false; }
        else if (e.target.checked) a[key] = true; else delete a[key];
      } else if (f === 'num') { if (v === '' || isNaN(+v)) delete a[key]; else a[key] = +v; }
      else if (f === 'list') {
        const l = v.split(',').map((s) => s.trim()).filter(Boolean);
        if (l.length) a[key] = l; else delete a[key];
      } else if (key === 'on' || key === 'open') { if (v === '') delete a[key]; else a[key] = v === 'true'; }
      else if (f === 'obj') { if (v === '') delete a.objective; else a.objective = +v; }
      else if (v.trim()) a[key] = v.trim(); else delete a[key];
      if (key === 'target' && a.target) delete a.at;
      if (key === 'lose' && a.lose) delete a.hp;
      if (key === 'hp' && a.hp) delete a.lose;
      // a spawn that repeats stops at a moment: the last objective done, to begin with
      if (key === 'every' && a.every && !a.until && !a.most) a.until = st.objectives.length ? `done:${st.objectives.length}` : 'start';
      if (key === 'every') drawActions();
      if (f === 'bool' || e.target.tagName === 'SELECT') drawActions();
      queueOutline(); edited(); return;
    }
    if (key === 'delay') { setDelay(a, v); edited(); return; }
    if (key === 'when') a.when = momentOf(v);
    else if (key === 'whenZone') a.when = `zone:${v}`;
    else if (key === 'whenSquadMetres') a.when = nearMetres(a.when, v);
    else if (key === 'whenSquad') a.when = squadMoment(a.when, v);
    else if (key === 'whenName') { a.when = worldMoment(a.when, v); edited(); return; }
    else if (key === 'until') { if (v) a.until = momentOf(v); else delete a.until; }
    else if (key === 'untilZone') a.until = `zone:${v}`;
    else if (key === 'untilSquadMetres') a.until = nearMetres(a.until, v);
    else if (key === 'untilSquad') a.until = squadMoment(a.until, v);
    else if (key === 'untilName') { a.until = worldMoment(a.until, v); edited(); return; }
    else if (key === 'do') {
      const keep = {when: a.when, do: v};
      if (a.delay) keep.delay = a.delay;
      st.actions[+k] = keep;
    }
    drawActions(); queueOutline(); edited();
  });
  // 0.508: a spawn given a path (or cleared) shows its drive-in fields once typed
  $('ms-actions').addEventListener('change', (e) => {
    const k = e.target.dataset.a;
    const a = k !== undefined && st.actions[+k], key = e.target.dataset.k;
    if (a && ((key === 'path' && a.do === 'spawn') || (key === 'guards' && a.do === 'zones' && e.target.dataset.f === 'list'))) drawActions();
  });
  $('ms-actions').addEventListener('click', (e) => {
    const k = e.target.dataset.a, act = e.target.dataset.act;
    if (k === undefined || !act) return;
    if (act === 'del') st.actions.splice(+k, 1);
    else if (act === 'here') {
      const a = st.actions[+k];
      a.at = ctx.viewCentre().map((v) => Math.round(v * 100) / 100);
      delete a.target;
    }
    drawActions(); queueOutline(); edited();
  });
  $('ms-add-action').onclick = () => { (st.actions = st.actions || []).push({when: 'start', do: 'spawner', state: 'danger'}); drawActions(); edited(); };

  $('ms-add-radio').onclick = () => { st.radio.push({when: 'start', sound: '', text: ''}); drawRadio(); drawMusic(); drawWeather(); edited(); };

  $('ms-add-protect').onclick = () => { st.fails.push({type: 'dies', squad: ''}); drawFails(); edited(); };
  $('ms-add-timer').onclick = () => { st.fails.push({type: 'timer', seconds: 300}); drawFails(); edited(); };
  $('ms-add-leave').onclick = () => { st.fails.push({type: 'leave', zone: ''}); drawFails(); edited(); };
  $('ms-add-alarm').onclick = () => { st.fails.push({type: 'alarm', targets: []}); drawFails(); edited(); };
  $('ms-add-spotted').onclick = () => { st.fails.push({type: 'spotted', faction: ''}); drawFails(); edited(); };
  $('ms-add-hostile').onclick = () => { st.fails.push({type: 'hostile', squad: '', targets: []}); drawFails(); edited(); };
  $('ms-add-attacked').onclick = () => { st.fails.push({type: 'attacked', squad: '', targets: []}); drawFails(); edited(); };
  $('ms-add-escapes').onclick = () => { st.fails.push({type: 'escapes', squad: '', targets: [], zone: ''}); drawFails(); edited(); };
  $('ms-add-casualties').onclick = () => { st.fails.push({type: 'casualties', kinds: [], most: 3}); drawFails(); edited(); };

  // ---------------------------------------------------------------- the rest of the panel
  for (const id of ['ms-title', 'ms-description', 'ms-briefing', 'ms-fee', 'ms-bonus', ...MOOD_FACTIONS.map((f) => `ms-mood-${f}`)]) {
    $(id).addEventListener('input', edited);
  }
  $('ms-outline-box').addEventListener('toggle', drawOutline);
  $('ms-debug').addEventListener('change', edited);
  $('ms-keep-hostile').addEventListener('change', edited);
  $('ms-test-from').addEventListener('change', () => { st.testFrom = +$('ms-test-from').value || 0; edited(); });
  // the main objectives it can start at (testing); redrawn with the outline
  function drawTestFrom() {
    const main = st.objectives.map((o, i) => [o, i]).filter(([o]) => !(+o.bonus > 0));
    if (st.testFrom && !main.some(([, i]) => i + 1 === st.testFrom)) st.testFrom = 0;   // gone, or now a bonus
    $('ms-test-from').innerHTML = '<option value="0">The first objective (normal)</option>'
      + main.slice(1).map(([o, i]) => `<option value="${i + 1}" ${st.testFrom === i + 1 ? 'selected' : ''}>`
        + `Objective ${i + 1}: ${esc(o.text || OBJ_NAMES[o.type] || o.type)}</option>`).join('');
    $('ms-test-from').classList.toggle('ms-warn', !!st.testFrom);
  }
  // A new mission's faction picks its number only; what's typed stays.
  $('ms-faction').onchange = () => {
    // a new mission's own-faction mood (20 by default) goes with the faction
    const own = $('ms-faction').value, set = MOOD_FACTIONS.filter((f) => $(`ms-mood-${f}`).value !== '');
    const from = set.length === 1 && set[0] !== own && $(`ms-mood-${set[0]}`).value === '20' ? set[0] : null;
    if (from) { $(`ms-mood-${own}`).value = $(`ms-mood-${from}`).value; $(`ms-mood-${from}`).value = ''; }
    $('ms-number').textContent = `${st.arc}_${$('ms-faction').value}${st.next[$('ms-faction').value] || 9}`;
    edited();
  };
  $('ms-list').onchange = () => {
    $('ms-check-out').hidden = true;
    st.current = st.list.find((m) => m.id === $('ms-list').value) || null;
    showCurrent();
  };
  // The mission's own layer (made when the mission is saved, first in Save).
  const layerFile = () => `${st.current ? st.current.id : `${st.arc}_${$('ms-faction').value}${st.next[$('ms-faction').value] || 9}`}.json`;
  $('ms-add-squad').onclick = () => ctx.newSquadIn(layerFile());
  $('ms-add-zone').onclick = () => ctx.drawZoneIn(layerFile());

  $('ms-start-set').onclick = () => {
    st.start = {position: ctx.viewCentre(), heading: +$('ms-start-heading').value || 0};
    drawStart(); edited();
    grab('start');
  };
  $('ms-start-grab').onclick = () => grab('start');
  $('ms-start-heading').addEventListener('input', () => {
    if (!st.start) return;
    st.start.heading = +$('ms-start-heading').value || 0;
    drawStart(); edited();
  });
  $('ms-start-clear').onclick = () => { st.start = null; drawStart(); edited(); };
  $('ms-start-show').onclick = () => st.start ? ctx.lookAt(st.start.position) : status('No start set', true);

  $('ms-giver-mode').onchange = () => {
    st.giver.mode = $('ms-giver-mode').value;
    if (st.giver.mode === 'interior' && !st.giver.interior) st.giver.interior = 'allies';
    drawGiver(); drawSequence(); edited();
  };
  for (const [id, k] of [['ms-giver-template', 'template'], ['ms-giver-name', 'name'], ['ms-giver-prompt', 'prompt']]) {
    $(id).addEventListener('input', () => { st.giver[k] = $(id).value.trim(); edited(); });
  }
  $('ms-giver-side').onchange = () => { st.giver.side = $('ms-giver-side').value; edited(); };
  $('ms-giver-marker').onchange = () => { st.giver.marker = $('ms-giver-marker').value; edited(); };
  for (const [id, k] of [['ms-giver-stay', 'stay'], ['ms-giver-invincible', 'invincible'], ['ms-giver-lose', 'lose_if_killed']]) {
    $(id).onchange = () => { st.giver[k] = $(id).checked; edited(); };
  }
  // inside a faction's HQ interior: which faction, and the contract's briefing lines
  $('ms-giver-room').onchange = () => {
    st.giver.interior = $('ms-giver-room').checked ? (st.giver.interior || 'allies') : '';
    if (!st.giver.interior) st.giver.briefing = '';
    drawGiver(); edited();
  };
  $('ms-giver-map').addEventListener('input', () => { st.giver.map = $('ms-giver-map').value.trim(); edited(); });
  // the contract's other rules: read from their fields on save
  for (const id of ['ms-mail-subject', 'ms-mail-sender', 'ms-closes', 'ms-intel-mark', 'ms-delete-mails', 'ms-remove']) {
    $(id).addEventListener('input', edited);
  }
  for (const id of ['ms-intel-suit', 'ms-deck-mail']) $(id).addEventListener('change', edited);
  $('ms-giver-int-faction').onchange = () => { st.giver.interior = $('ms-giver-int-faction').value; edited(); };
  $('ms-giver-briefing').onchange = () => { st.giver.briefing = $('ms-giver-briefing').value; edited(); };
  // Deck cards that must be verified first ("requires_cards")
  const readCards = () => {
    const cards = [...$('ms-req-cards').querySelectorAll('[data-card]')].filter((b) => b.checked).map((b) => b.dataset.card);
    st.requiresCards = cards.length ? {suit: $('ms-req-suit').value, cards} : null;
    edited();
  };
  $('ms-req-suit').onchange = readCards;
  $('ms-req-cards').addEventListener('change', readCards);
  $('ms-requires').addEventListener('change', (e) => {
    const id = e.target.dataset.req;
    if (!id) return;
    st.requires = (st.requires || []).filter((r) => r !== id);
    if (e.target.checked) st.requires.push(id);
    edited();
  });
  $('ms-giver-set').onclick = () => {
    st.giver.position = ctx.viewCentre();
    st.giver.heading = +$('ms-giver-heading').value || 0;
    drawGiver(); edited();
    grab('giver');
  };
  $('ms-giver-grab').onclick = () => grab('giver');
  // After the contract: stay, back outside an HQ ("return_to": faction) or a spot ({position, heading}).
  $('ms-return-mode').addEventListener('change', () => {
    const mode = $('ms-return-mode').value;
    if (mode === 'stay') st.returnTo = null;
    else if (mode === 'hq') st.returnTo = $('ms-return-hq').value;
    else st.returnTo = {position: ctx.viewCentre(), heading: +$('ms-return-heading').value || 0};
    drawReturn(); edited();
  });
  $('ms-return-hq').addEventListener('change', () => { st.returnTo = $('ms-return-hq').value; drawReturn(); edited(); });
  $('ms-return-set').onclick = () => {
    st.returnTo = {position: ctx.viewCentre(), heading: +$('ms-return-heading').value || 0};
    drawReturn(); edited();
  };
  $('ms-return-heading').addEventListener('input', () => {
    if (!st.returnTo || typeof st.returnTo !== 'object') return;
    st.returnTo.heading = +$('ms-return-heading').value || 0;
    edited();
  });
  $('ms-giver-heading').addEventListener('input', () => {
    if (!st.giver.position) return;
    st.giver.heading = +$('ms-giver-heading').value || 0;
    drawGiver(); edited();
  });
  $('ms-giver-show').onclick = () => st.giver.position ? ctx.lookAt(st.giver.position) : status('Not placed yet', true);

  // Check: the build's own checks on the saved mission.
  $('ms-check').onclick = async () => {
    const out = $('ms-check-out');
    out.hidden = false;
    if (!st.current) { out.innerHTML = '<p class="hint">Save the mission first: Check reads the saved file.</p>'; return; }
    out.innerHTML = '<p class="hint">Checking...</p>';
    try {
      const r = await fetch(`/api/missions/check/${st.current.id}`);
      const doc = await r.json();
      if (!r.ok) throw new Error(doc.error || r.statusText);
      const list = (items, cls) => items.map((x) => `<li class="${cls}">${esc(x)}</li>`).join('');
      out.innerHTML = (st.dirty ? '<p class="hint">You have unsaved changes: this checks the saved mission.</p>' : '')
        + (doc.problems.length ? `<p><b>${doc.problems.length} problem${doc.problems.length > 1 ? 's' : ''}</b>: the build won't write its script until they're fixed.</p>`
          : '<p><b>No problems</b>: the build writes its script.</p>')
        + `<ul>${list(doc.problems, 'ms-problem')}${list(doc.notes, 'ms-note')}</ul>`;
    } catch (e) {
      out.innerHTML = `<p class="hint">Couldn't check: ${esc(e.message)}</p>`;
    }
  };
  // Duplicate and delete: the server copies or moves the saved files.
  async function post(url, body) {
    const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const doc = await r.json();
    if (!r.ok) throw new Error(doc.error || r.statusText);
    return doc;
  }
  const makeTest = async (which) => {
    if (!confirm(`Make feature test${which > 1 ? ` ${which}` : ''} around the middle of the view? It adds a mission and its layer to the mod (about 150 m of flat-ish ground works best).`)) return;
    try {
      const doc = await post('/api/missions/testmission', {map: st.map, centre: ctx.viewCentre(), which});
      st.current = {id: doc.id};
      await load(st.map);
      status(`Made ${doc.id}: save is done; start the game through the launcher, then take the contract at the HQ or run its Lua line (Overview)`);
    } catch (e) { status(e.message, true); }
  };
  $('ms-testmission').onclick = () => makeTest(1);
  $('ms-testmission2').onclick = () => makeTest(2);
  $('ms-testmission3').onclick = () => makeTest(3);
  $('ms-duplicate').onclick = async () => {
    if (!st.current) return;
    if (st.dirty && !confirm('Duplicate copies the saved mission: your unsaved changes aren\'t in the copy. Go on?')) return;
    try {
      const doc = await post('/api/missions/duplicate', {id: st.current.id, faction: $('ms-dup-faction').value || undefined});
      st.current = {id: doc.id};
      st.dirty = false;   // (the editor's other unsaved edits stay)
      await load(st.map);
      status(`Copied to ${doc.id}${doc.notes.length ? ': ' + doc.notes.join('; ') : ''}`);
    } catch (e) { status(e.message, true); }
  };
  $('ms-delete').onclick = async () => {
    if (!st.current) return;
    const id = st.current.id;
    if (!confirm(`Delete ${id}? Its files move to the mod's .trash folder (move them back to undo).`)) return;
    try {
      const doc = await post('/api/missions/delete', {id});
      st.current = null;
      st.dirty = false;   // (the editor's other unsaved edits stay)
      await load(st.map);
      status(`Deleted ${id}: moved to ${doc.trash}`
        + (doc.required_by.length ? `. Still named by ${doc.required_by.join(', ')}` : ''),
        doc.required_by.length > 0);
    } catch (e) { status(e.message, true); }
  };
  $('missions-mode').onclick = () => show($('missions').hidden);
  $('ms-close').onclick = () => show(false);

  // ---------------------------------------------------------------- saving
  const splitNames = (v) => v.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean);
  function saveBody() {
    if (!st.dirty) return null;
    const isNew = !st.current;
    const faction = isNew ? $('ms-faction').value : st.current.faction;
    const number = isNew ? st.next[faction] : st.current.number;
    if (!$('ms-title').value.trim()) {
      // Nothing worth keeping yet: don't hold up saving everything else.
      if (isNew && !st.objectives.length && !$('ms-description').value.trim() && !$('ms-briefing').value.trim()) return null;
      throw new Error('Give the mission a title');
    }
    if (st.giver.mode === 'placed' && !st.giver.position) throw new Error('Place the mission giver (Set here), or pick another giver');
    return {map: st.map, mission: {
      faction, number, title: $('ms-title').value.trim(), description: $('ms-description').value.trim(),
      briefing: $('ms-briefing').value.trim(), fee: +$('ms-fee').value || 0, bonus: +$('ms-bonus').value || 0, debug: $('ms-debug').checked, keep_if_hostile: $('ms-keep-hostile').checked, test_from: st.testFrom || 0,
      mood: Object.fromEntries(MOOD_FACTIONS.map((f) => [f, Math.max(-100, Math.min(100, Math.round(+$(`ms-mood-${f}`).value || 0)))])), objectives: st.objectives,
      return_to: st.returnTo ?? null,
      start: st.start, giver: st.giver, requires: st.requires || [], requires_cards: st.requiresCards || null, fail: st.fails, radio: st.radio, music: st.music, weather: st.weather, orders: st.orders, actions: st.actions || [], waves: st.waves, support: st.support, unlocks: st.unlocks,
      done_mail: {subject: $('ms-done-subject').value.trim(), body: $('ms-done-body').value.trim()},
      mail_subject: $('ms-mail-subject').value.trim(), mail_sender: $('ms-mail-sender').value.trim(),
      closes_after: splitNames($('ms-closes').value),
      requires_intel: $('ms-intel-suit').value ? {suit: $('ms-intel-suit').value, mark: +$('ms-intel-mark').value || 80} : null,
      deck_mail: $('ms-deck-mail').checked,
      delete_mails: splitNames($('ms-delete-mails').value), remove: removeKept(splitNames($('ms-remove').value)),
    }};
  }
  const removeNames = (raw) => raw.flatMap((r) => (typeof r === 'string' ? [r] : r.targets || []));
  // names typed in the field; an entry with options kept while all its names still are
  function removeKept(names) {
    const out = [], left = new Set(names);
    for (const r of st.removeRaw || []) {
      if (typeof r !== 'string' && (r.targets || []).every((n) => left.has(n))) {
        out.push(r); for (const n of r.targets) left.delete(n);
      }
    }
    return [...names.filter((n) => left.has(n)), ...out];
  }
  async function saved(done) {
    st.dirty = false;
    st.current = {id: done.id};
    await load(st.map);
  }

  return {load, saveBody, saved, show, pick, markerMoved, isOpen: () => !$('missions').hidden, flushUndo};
}
