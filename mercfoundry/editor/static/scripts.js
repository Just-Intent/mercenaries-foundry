// Scripts (0.437): the mod's own Lua (scripts/<name>.lua: a game script
// replaced by name, or a new one its missions and maps call), edited and
// checked as the build checks it: the game's Lua 5.0 loses a script that
// doesn't parse, whole and silently, and a misspelt call does nothing. Tools:
// the mod's own generators (tools/*.py) run in its folder, as their author
// runs them, for what they make in bulk (a mod's events, pagers, ruins...).

export function createScripts(ctx) {
  const {$, status, post, reloadMap} = ctx;
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const st = {list: null, name: '', source: '', saved: '', tools: [], problems: null, tool: '', args: '', output: null};
  const box = document.createElement('div');
  box.id = 'scripts';
  box.hidden = true;
  $('panel').prepend(box);

  async function load() {
    const r = await fetch('/api/scripts');
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || r.statusText);
    st.list = d;
    draw();
  }
  async function open(name) {
    const r = await fetch(`/api/scripts/${encodeURIComponent(name)}`);
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || r.statusText);
    Object.assign(st, {name, source: d.source, saved: d.source, tools: d.tools, problems: null});
    draw();
  }
  const dirty = () => st.name && st.source !== st.saved;

  function draw() {
    if (box.hidden) return;
    const l = st.list;
    let html = `<div class="panel-head"><h2>Scripts</h2><button id="scripts-close">Close</button></div>
      <p class="hint">The mod's own Lua: scripts/&lt;name&gt;.lua replaces the game's script of that name, or adds a new
        one. Check finds what the build will warn about: a script that doesn't parse is lost whole in game, and a call
        to a name nothing defines does nothing. Shows in game after the next build.</p>`;
    if (!l) { box.innerHTML = html + '<p class="hint">Loading...</p>'; bind(); return; }
    html += `<label class="sky-row"><span>Script</span><select id="sc-pick"><option value="">choose</option>
        ${l.scripts.map((s) => `<option value="${esc(s.name)}"${s.name === st.name ? ' selected' : ''}>${esc(s.name)}</option>`).join('')}</select></label>
      <div class="buttons"><input id="sc-new-name" placeholder="new script's name, e.g. mymod_market"><button id="sc-new">New script</button></div>
      ${l.diffs.length ? `<p class="hint">Changes to game scripts (made by mod pack; edit the .diff by hand): ${l.diffs.map(esc).join(', ')}.</p>` : ''}`;
    if (st.name) {
      html += `${st.tools.length ? `<p class="warn">Written by ${st.tools.map(esc).join(', ')}: running it again replaces your edits here.</p>` : ''}
        <textarea id="sc-source" rows="24" spellcheck="false" style="width:100%;font-family:monospace;font-size:12px;white-space:pre;tab-size:4">${esc(st.source)}</textarea>
        <div class="buttons"><button id="sc-check">Check</button> <button id="sc-save"${dirty() ? '' : ' disabled'}>Save scripts/${esc(st.name)}.lua</button></div>
        ${st.problems === null ? '' : st.problems.length
          ? `<ul class="warn">${st.problems.map((p) => `<li>${esc(p)}</li>`).join('')}</ul>`
          : '<p class="hint">No problems found: it parses, and everything it calls is defined.</p>'}`;
    }
    html += `<h3>Tools</h3>
      <p class="hint">The mod's own generators (tools/*.py), run with Python in the mod's folder. They write the mod's
        files as they were written to: the map reloads afterwards. Save your edits first.</p>
      ${l.tools.length ? `<label class="sky-row"><span>Tool</span><select id="sc-tool"><option value="">choose</option>
        ${l.tools.map((t) => `<option${t === st.tool ? ' selected' : ''}>${esc(t)}</option>`).join('')}</select></label>
        <label class="sky-row"><span>Arguments</span><input id="sc-args" value="${esc(st.args)}" placeholder="(none)"></label>
        <div class="buttons"><button id="sc-run"${st.tool ? '' : ' disabled'}>Run it</button></div>
        ${st.output ? `<p class="${st.output.code ? 'warn' : 'hint'}">tools/${esc(st.output.tool)} ${st.output.code ? `stopped with code ${st.output.code}` : 'finished'}:</p>
          <pre style="max-height:20em;overflow:auto;font-size:11px;white-space:pre-wrap">${esc(st.output.output || '(no output)')}</pre>` : ''}`
        : '<p class="hint">The mod has no tools/*.py.</p>'}`;
    box.innerHTML = html;
    bind();
  }

  function bind() {
    $('scripts-close').onclick = () => show(false);
    const pick = $('sc-pick');
    if (pick) pick.onchange = () => {
      if (dirty() && !confirm(`Leave ${st.name} without saving?`)) { pick.value = st.name; return; }
      if (!pick.value) { st.name = ''; draw(); return; }
      open(pick.value).catch((e) => status(e.message, true));
    };
    const src = $('sc-source');
    if (src) {
      src.oninput = () => { st.source = src.value; $('sc-save').disabled = !dirty(); };
      src.onkeydown = (e) => {          // Tab indents, as in a code editor
        if (e.key !== 'Tab') return;
        e.preventDefault();
        const a = src.selectionStart;
        src.setRangeText('\t', a, src.selectionEnd, 'end');
        src.oninput();
      };
    }
    const ck = $('sc-check');
    if (ck) ck.onclick = async () => {
      try {
        st.problems = (await post('/api/scripts/check', {name: st.name, source: st.source})).problems;
        draw();
      } catch (e) { status(e.message, true); }
    };
    const sv = $('sc-save');
    if (sv) sv.onclick = async () => {
      try {
        const r = await post('/api/scripts/save', {name: st.name, source: st.source});
        st.saved = st.source;
        st.problems = r.problems;
        status(`Saved ${r.file}${r.problems.length ? `: ${r.problems.length} problem(s) to look at` : ''}`, r.problems.length > 0);
        draw();
      } catch (e) { status(e.message, true); }
    };
    $('sc-new').onclick = async () => {
      const name = $('sc-new-name').value.trim();
      try {
        const r = await post('/api/scripts/save', {name, new: true,
          source: `-- ${name}: the mod's own script\n\nfunction ${name}_Start()\nend\n`});
        await load();
        await open(name);
        status(`Made ${r.file}`);
      } catch (e) { status(e.message, true); }
    };
    const tool = $('sc-tool');
    if (tool) tool.onchange = () => { st.tool = tool.value; draw(); };
    const args = $('sc-args');
    if (args) args.onchange = () => { st.args = args.value; };
    const run = $('sc-run');
    if (run) run.onclick = async () => {
      if (!confirm(`Run tools/${st.tool}? It rewrites the mod's files it makes.`)) return;
      run.disabled = true;
      status(`Running tools/${st.tool}...`);
      try {
        st.output = await post('/api/tools/run', {tool: st.tool, args: st.args});
        status(`tools/${st.tool} ${st.output.code ? `stopped with code ${st.output.code}` : 'finished'}; reloading the map...`, st.output.code !== 0);
        await load();
        if (st.name) await open(st.name).catch(() => { st.name = ''; });
        await reloadMap();
        draw();
      } catch (e) { status(e.message, true); run.disabled = false; }
    };
  }

  function show(on) {
    if (!on && dirty() && !confirm(`Close without saving ${st.name}?`)) return;
    box.hidden = !on;
    $('scripts-mode').classList.toggle('on', on);
    if (on) load().catch((e) => status(e.message, true));
  }
  $('scripts-mode').onclick = () => show(box.hidden);
  return {show};
}
