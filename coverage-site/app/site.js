// The Capability Matrix application. index.html embeds the matrix; build_site.py writes the details of each engine to
// data/<version>/<engine>.json and the code examples to data/<version>/<engine>.code.json, which are loaded when a panel
// needs them. The whole view is kept in the hash of the URL.
(function () {
  "use strict";

  const STATUS = ["native", "concealed", "unsupported", "not applicable"];
  const GLYPH = ["#g-native", "#g-concealed", "#g-unsupported", "#g-na"];
  const PART = 1;
  const PENDING = 2;
  const FILTERS = [["all", "All"], ["runs", "Runs"], ["unsupported", "Unsupported"], ["pending", "Pending"]];
  const HOSTS = [["python", "Python"], ["typescript", "TypeScript"], ["java", "Java"]];

  const $ = (selector, root) => (root || document).querySelector(selector);
  const $$ = (selector, root) => Array.from((root || document).querySelectorAll(selector));
  const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" };
  const esc = (text) => String(text).replace(/[&<>"]/g, (character) => ESCAPES[character]);
  const slug = (construct) => construct.replace(/[^A-Za-z0-9.]+/g, "-");
  const count = (n, noun) => `${n} ${noun}${n === 1 ? "" : "s"}`;

  const SITE = JSON.parse($("#matrix").textContent);
  const CURRENT = prepare(SITE);
  const models = new Map([[SITE.version, CURRENT]]);
  let D = CURRENT;
  let rows = [];
  let host = "python";
  let focusCell = { construct: null, column: 1 };

  const state = {
    q: "", area: null, engines: new Set(), status: "all", diff: false, colour: false,
    picked: new Set(), only: false, sel: null, versions: false, version: SITE.version,
  };
  let unknown = 0;

  // ---------- data ----------
  /** A matrix document: `cells` has one character per construct, status + 4 * pending as a hexadecimal digit. */
  function prepare(matrix) {
    const constructs = matrix.areas.flatMap((area) => area.constructs);
    const position = new Map(constructs.map((construct, i) => [construct, i]));
    const engines = Object.keys(matrix.cells);
    return {
      version: matrix.version, areas: matrix.areas, engines, constructs, position,
      cell(engine, construct) {
        const code = parseInt((matrix.cells[engine] || "")[position.get(construct)], 16);
        return Number.isNaN(code) ? null : { status: code % 4, pending: code >> 2 };
      },
    };
  }
  const runs = (cell) => cell !== null && cell.status <= 1 && cell.pending !== PENDING;
  const refused = (cell) => cell !== null && cell.status === 2;
  function words(cell) {
    if (!cell) return "not in this version";
    if (cell.pending === PENDING) return "supported by the engine, not generated yet";
    return STATUS[cell.status] + (cell.pending === PART ? ", a part not generated yet" : "");
  }
  function counts(engine) {
    const result = { statuses: [0, 0, 0, 0], pending: 0 };
    for (const construct of D.constructs) {
      const cell = D.cell(engine, construct);
      if (cell && cell.pending === PENDING) result.pending++;
      else if (cell) result.statuses[cell.status]++;
    }
    return result;
  }

  const loaded = new Map();
  function load(path) {
    if (!loaded.has(path)) {
      const request = fetch(path).then((response) => {
        if (!response.ok) throw new Error(`${path}: ${response.status}`);
        return response.json();
      });
      request.catch(() => loaded.delete(path));
      loaded.set(path, request);
    }
    return loaded.get(path);
  }
  const details = (engine) => load(`data/${SITE.version}/${engine}.json`);
  const examples = (engine) => load(`data/${SITE.version}/${engine}.code.json`);
  async function model(version) {
    if (!models.has(version)) models.set(version, prepare(await load(`data/${version}/matrix.json`)));
    return models.get(version);
  }
  const FAILED = location.protocol === "file:"
    ? "<p>The details are loaded over HTTP. Serve the folder, for example with <code>python -m http.server</code>.</p>"
    : "<p>The details could not be loaded. Reload the page to try again.</p>";

  // ---------- URL ----------
  function readHash() {
    const p = new URLSearchParams(location.hash.slice(1));
    const list = (name) => (p.get(name) || "").split(",").map((item) => item.trim()).filter(Boolean);
    const versions = [SITE.version, ...SITE.releases.map((release) => release.tag)];
    state.version = versions.includes(p.get("version")) ? p.get("version") : SITE.version;
    state.q = p.get("q") || "";
    state.area = p.get("area");
    state.engines = new Set(list("engines"));
    state.status = FILTERS.some(([id]) => id === p.get("status")) ? p.get("status") : "all";
    state.diff = p.get("diff") === "1";
    state.colour = p.get("colour") === "1";
    state.picked = new Set(list("constructs"));
    state.only = p.get("only") === "1";
    state.versions = p.get("versions") === "1";
    state.sel = p.get("cell") ? p.get("cell").split("|") : null;
  }
  /** Drops what the shown version does not have. */
  function validate() {
    const known = (construct) => D.position.has(construct);
    if (!D.areas.some((area) => area.id === state.area)) state.area = null;
    state.engines = new Set(D.engines.filter((engine) => state.engines.has(engine)));
    unknown = Array.from(state.picked).filter((construct) => !known(construct)).length;
    state.picked = new Set(D.constructs.filter((construct) => state.picked.has(construct)));
    if (state.sel && (!D.engines.includes(state.sel[0]) || (state.sel.length > 1 && !known(state.sel[1])))) state.sel = null;
  }
  function hash() {
    const p = [];
    const put = (name, value) => p.push(`${name}=${encodeURIComponent(value).replace(/%2C/g, ",").replace(/%20/g, "+")}`);
    if (state.version !== SITE.version) put("version", state.version);
    if (state.q) put("q", state.q);
    if (state.area) put("area", state.area);
    if (state.engines.size) put("engines", Array.from(state.engines).join(","));
    if (state.status !== "all") put("status", state.status);
    if (state.diff) put("diff", "1");
    if (state.colour) put("colour", "1");
    if (state.picked.size) put("constructs", Array.from(state.picked).join(","));
    if (state.only && state.picked.size) put("only", "1");
    if (state.versions) put("versions", "1");
    if (state.sel) put("cell", state.sel.join("|"));
    return p.join("&");
  }
  function writeHash() {
    const text = hash();
    history.replaceState(null, "", text ? `#${text}` : location.pathname + location.search);
  }

  // ---------- sidebar ----------
  function renderSide() {
    const areas = D.areas.map((area) => `<button type="button" class="item" data-area="${area.id}">
        <span>${esc(area.name)}</span><span class="n">${area.constructs.length}</span></button>`).join("");
    const engines = D.engines.map((engine) => `<button type="button" class="item" data-engine="${engine}">
        <span class="sw" aria-hidden="true"></span><span class="mono">${engine}</span>
        <span class="share" aria-hidden="true"><i></i></span><span class="n"></span></button>`).join("");
    $(".side").innerHTML = `
      <div class="search"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><circle cx="7" cy="7" r="4.5"/><path d="M10.5 10.5 14 14"/></svg>
        <input id="q" type="search" placeholder="Find a construct" aria-label="Find a construct" autocomplete="off" spellcheck="false"><kbd aria-hidden="true">/</kbd></div>
      <h2>Areas of the language</h2>${areas}
      <h2>Engines <span id="engines-note"></span></h2>
      <div id="engines">${engines}</div>
      <div class="foot">Select engines to compare them side by side. Tick constructs to see which engines run all of them.
        Click a cell for the call, the reference and the test. Click an engine name for its versions.</div>`;
  }
  function updateSide() {
    const wanted = state.picked.size ? Array.from(state.picked) : D.constructs;
    const score = new Map(D.engines.map((engine) => [engine, wanted.filter((c) => runs(D.cell(engine, c))).length]));
    const order = state.picked.size ? D.engines.slice().sort((a, b) => score.get(b) - score.get(a)) : D.engines;
    const list = $("#engines");
    order.forEach((engine, i) => {
      const item = $(`[data-engine="${engine}"]`, list);
      if (list.children[i] !== item) list.insertBefore(item, list.children[i]);
      item.setAttribute("aria-pressed", state.engines.has(engine));
      $(".share i", item).style.width = `${(100 * score.get(engine)) / wanted.length}%`;
      $(".n", item).textContent = state.picked.size ? `${score.get(engine)}/${wanted.length}` : score.get(engine);
      item.title = `${score.get(engine)} of ${count(wanted.length, state.picked.size ? "ticked construct" : "construct")} run`;
    });
    $("#engines-note").textContent = state.picked.size
      ? "(ticked constructs that run)" : `(constructs that run, of ${D.constructs.length})`;
    $$(".side [data-area]").forEach((item) => item.setAttribute("aria-pressed", item.dataset.area === state.area));
    if ($("#q").value.trim() !== state.q) $("#q").value = state.q;
  }

  // ---------- toolbar ----------
  function renderBar() {
    $(".bar").innerHTML = `
      <div class="seg" role="group" aria-label="Status">
        ${FILTERS.map(([id, label]) => `<button type="button" data-filter="${id}">${label}</button>`).join("")}
      </div>
      <label class="toggle"><input type="checkbox" id="diff"> Differences only</label>
      <label class="toggle"><input type="checkbox" id="colour"> Colour</label>
      <label class="toggle" id="only-label" hidden><input type="checkbox" id="only"> Ticked only</label>
      <button type="button" class="clear" id="clear" hidden>Clear filters</button>
      <span class="status" id="count" role="status"></span>
      <details class="export"><summary>Export</summary><div>
        <button type="button" data-export="markdown">Copy as Markdown</button>
        <button type="button" data-export="csv">Download CSV</button>
        <button type="button" data-export="link">Copy link</button></div></details>`;
    $$("[data-filter]").forEach((button) => button.addEventListener("click", () => { state.status = button.dataset.filter; update(); }));
    for (const id of ["diff", "colour", "only"]) {
      $(`#${id}`).addEventListener("change", (event) => { state[id] = event.target.checked; update(); });
    }
    $("#clear").addEventListener("click", clear);
    $$("[data-export]").forEach((button) => button.addEventListener("click", () => exportView(button.dataset.export)));
  }
  function clear() {
    Object.assign(state, { q: "", area: null, status: "all", diff: false, only: false });
    state.engines.clear();
    state.picked.clear();
    unknown = 0;
    update();
  }

  // ---------- export ----------
  function table() {
    const engines = shownEngines();
    const lines = [["construct", ...engines]];
    for (const row of rows) if (!row.hidden) lines.push([row.dataset.c, ...engines.map((engine) => words(D.cell(engine, row.dataset.c)))]);
    return lines;
  }
  async function copy(text) {
    try {
      await navigator.clipboard.writeText(text);
    } catch (error) {
      const area = document.createElement("textarea");
      area.value = text;
      area.className = "unseen";
      document.body.append(area);
      area.select();
      const done = document.execCommand("copy");
      area.remove();
      if (!done) throw error;
    }
  }
  async function exportView(kind) {
    const summary = $(".export summary");
    let said = "Copied";
    try {
      if (kind === "link") {
        await copy(location.href);
      } else if (kind === "markdown") {
        const [head, ...body] = table();
        const line = (cells) => `| ${cells.join(" | ")} |`;
        await copy([line(head), line(head.map(() => "---")), ...body.map(line)].join("\n") + "\n");
      } else {
        const quote = (value) => (/[",\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value);
        const link = document.createElement("a");
        link.href = URL.createObjectURL(new Blob([table().map((line) => line.map(quote).join(",")).join("\r\n") + "\r\n"], { type: "text/csv" }));
        link.download = `vecdsl-capabilities-${state.version}.csv`;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        said = "Saved";
      }
    } catch (error) {
      said = "Not copied";
    }
    $(".export").open = false;
    summary.textContent = said;
    setTimeout(() => { summary.textContent = "Export"; }, 1600);
  }

  // ---------- matrix ----------
  function glyph(cell, label) {
    const icon = !cell ? "" : `<svg aria-hidden="true"><use href="${cell.pending === PENDING ? "#g-pending" : GLYPH[cell.status]}"/></svg>`;
    const plus = cell && cell.pending === PART ? '<span class="plus" aria-hidden="true">+</span>' : "";
    return icon + plus + (label ? `<span class="unseen">${label}</span>` : "");
  }
  function renderGrid() {
    const head = D.engines.map((engine) => `<th class="e" data-engine="${engine}" scope="col"><button type="button" tabindex="-1" data-head="${engine}" title="${engine}: summary and versions"><span>${engine}</span></button></th>`).join("");
    const body = D.areas.map((area) => {
      const lines = area.constructs.map((construct) => {
        const cells = D.engines.map((engine) => {
          const cell = D.cell(engine, construct);
          return `<td class="s${cell ? cell.status : 3}" data-engine="${engine}"><button type="button" tabindex="-1" data-engine-cell="${engine}" aria-label="${esc(construct)} on ${engine}: ${words(cell)}">${glyph(cell)}</button></td>`;
        }).join("");
        return `<tr data-area="${area.id}" data-c="${esc(construct)}"><th scope="row"><label><input type="checkbox" tabindex="-1" aria-label="Tick ${esc(construct)}"><span class="name">${esc(construct)}</span></label></th>${cells}<td class="fill"></td></tr>`;
      }).join("");
      return `<tr class="area" data-area="${area.id}"><th scope="rowgroup">${esc(area.name)}</th><td colspan="${D.engines.length + 1}"></td></tr>${lines}`;
    }).join("");
    $(".grid-wrap").innerHTML = `<table class="grid" role="grid" aria-label="Constructs by engine"><thead><tr><th class="c" scope="col">construct</th>${head}<td class="fill"></td></tr></thead><tbody>${body}</tbody></table><div class="empty" hidden>No construct matches. <button type="button" class="linkish" id="clear2">Clear filters</button></div>`;
    $("#clear2").addEventListener("click", clear);
    rows = $$(".grid tbody tr[data-c]");
  }
  const shownEngines = () => (state.engines.size ? D.engines.filter((engine) => state.engines.has(engine)) : D.engines);
  function visible(row, shown, query) {
    const construct = row.dataset.c;
    if (state.only && state.picked.size && !state.picked.has(construct)) return false;
    if (state.area && row.dataset.area !== state.area) return false;
    if (query && !construct.toLowerCase().includes(query)) return false;
    const cells = shown.map((engine) => D.cell(engine, construct));
    if (state.status === "runs" && !cells.some(runs)) return false;
    if (state.status === "unsupported" && !cells.some(refused)) return false;
    if (state.status === "pending" && !cells.some((cell) => cell && cell.pending)) return false;
    return !(state.diff && shown.length > 1 && new Set(cells.map((cell) => words(cell))).size === 1);
  }
  function marked(construct, query) {
    const at = query ? construct.toLowerCase().indexOf(query) : -1;
    if (at < 0) return esc(construct);
    const end = at + query.length;
    return `${esc(construct.slice(0, at))}<mark>${esc(construct.slice(at, end))}</mark>${esc(construct.slice(end))}`;
  }
  function updateGrid() {
    const query = state.q.toLowerCase();
    const shown = shownEngines();
    const areas = new Set();
    let total = 0;
    $$(".grid [data-engine]").forEach((cell) => cell.classList.toggle("eng-hide", !shown.includes(cell.dataset.engine)));
    $$(".grid thead th.e").forEach((cell) => cell.classList.toggle("sel", state.engines.has(cell.dataset.engine)));
    for (const row of rows) {
      const ticked = state.picked.has(row.dataset.c);
      row.hidden = !visible(row, shown, query);
      row.classList.toggle("picked", ticked);
      $("input", row).checked = ticked;
      $(".name", row).innerHTML = marked(row.dataset.c, query);
      if (!row.hidden) { total++; areas.add(row.dataset.area); }
    }
    $$(".grid tr.area").forEach((row) => {
      row.hidden = !areas.has(row.dataset.area);
      $("td", row).colSpan = shown.length + 1;
    });
    $(".empty").hidden = total > 0;
    $$(".grid td.sel").forEach((cell) => cell.classList.remove("sel"));
    if (state.sel && state.sel.length === 2) {
      const row = rows.find((candidate) => candidate.dataset.c === state.sel[1]);
      $(`[data-engine="${state.sel[0]}"]`, row).classList.add("sel");
    }
    updateBar(total, shown);
    rove();
  }
  function updateBar(total, shown) {
    $$("[data-filter]").forEach((button) => button.setAttribute("aria-pressed", button.dataset.filter === state.status));
    $("#diff").checked = state.diff;
    $("#diff").disabled = shown.length < 2;
    $("#diff").parentElement.style.opacity = shown.length < 2 ? 0.45 : 1;
    $("#colour").checked = state.colour;
    document.body.classList.toggle("colour", state.colour);
    $("#only-label").hidden = !state.picked.size;
    $("#only").checked = state.only;
    $("#clear").hidden = !(state.q || state.area || state.engines.size || state.status !== "all" || state.diff || state.picked.size);
    const area = D.areas.find((candidate) => candidate.id === state.area);
    $("#count").textContent = `${total} of ${count(D.constructs.length, "construct")}${area ? ` in ${area.name}` : ""}`
      + (state.q ? ` matching “${state.q}”` : "")
      + (shown.length < D.engines.length ? `, ${count(shown.length, "engine")}` : "")
      + (state.picked.size ? `, ${state.picked.size} ticked` : "")
      + (unknown ? `, ${unknown} of the link not in ${D.version}` : "");
  }

  // ---------- keyboard in the matrix ----------
  /** The focusable parts of a row: its checkbox (or nothing in the header) and the cells of the shown engines. */
  function parts(row) {
    const buttons = $$("[data-engine]:not(.eng-hide) button", row);
    return [$("input", row), ...buttons];
  }
  const line = () => [$(".grid thead tr"), ...rows.filter((row) => !row.hidden)];
  /** Exactly one part of the matrix can be reached with Tab; the arrow keys move from there. */
  function rove() {
    $$(".grid [tabindex='0']").forEach((part) => { part.tabIndex = -1; });
    const lines = line();
    if (lines.length < 2) return;
    const row = lines.find((candidate) => candidate.dataset.c === focusCell.construct) || lines[1];
    const choices = parts(row);
    choices[Math.min(focusCell.column, choices.length - 1)].tabIndex = 0;
  }
  function moveTo(row, column) {
    const choices = parts(row);
    let at = Math.max(0, Math.min(column, choices.length - 1));
    if (!choices[at]) at = 1;
    focusCell = { construct: row.dataset.c || null, column: at };
    $$(".grid [tabindex='0']").forEach((part) => { part.tabIndex = -1; });
    choices[at].tabIndex = 0;
    choices[at].focus();
  }
  function onGridKey(event) {
    const row = event.target.closest("tr");
    if (!row || event.altKey || event.metaKey) return;
    const lines = line();
    const at = lines.indexOf(row);
    const column = parts(row).indexOf(event.target);
    if (at < 0 || column < 0) return;
    const go = {
      ArrowUp: () => moveTo(lines[Math.max(0, at - 1)], column),
      ArrowDown: () => moveTo(lines[Math.min(lines.length - 1, at + 1)], column),
      ArrowLeft: () => moveTo(row, column - 1),
      ArrowRight: () => moveTo(row, column + 1),
      PageUp: () => moveTo(lines[Math.max(1, at - 15)], column),
      PageDown: () => moveTo(lines[Math.min(lines.length - 1, at + 15)], column),
      Home: () => moveTo(event.ctrlKey ? lines[1] : row, event.ctrlKey ? column : 0),
      End: () => moveTo(event.ctrlKey ? lines[lines.length - 1] : row, event.ctrlKey ? column : D.engines.length),
    }[event.key];
    if (go) { event.preventDefault(); go(); }
  }

  // ---------- panel ----------
  const CLOSE = '<button type="button" class="close" aria-label="Close" id="close">&#x2715;</button>';
  const share = (parts) => `<div class="bar-share" aria-hidden="true">${parts.map((n, i) => `<i class="n${i}" style="width:${(100 * n) / D.constructs.length}%"></i>`).join("")}</div>`;
  const go = (engine, construct, text) => `<button type="button" class="linkish" data-go="${esc([engine, construct].join("|"))}">${text}</button>`;
  let turn = 0;

  async function renderPanel() {
    const mine = ++turn;
    const panel = $(".panel");
    const open = Boolean(state.sel || state.versions);
    document.body.classList.toggle("panel-open", open);
    panel.inert = !open;
    if (!open) return;
    const view = state.versions ? versionsPanel : state.sel.length === 1 ? enginePanel : cellPanel;
    const key = JSON.stringify([state.version, state.versions, state.sel]);
    if (panel.dataset.key !== key) { panel.scrollTop = 0; panel.dataset.key = key; }
    await view((html) => {
      if (mine !== turn) return;
      panel.innerHTML = CLOSE + html;
      $$('a[href^="http"]', panel).forEach((link) => { link.target = "_blank"; link.rel = "noopener"; });
    });
  }

  async function cellPanel(show) {
    const [engine, construct] = state.sel;
    const cell = D.cell(engine, construct);
    const area = D.areas.find((candidate) => candidate.constructs.includes(construct));
    const others = D.engines.filter((other) => other !== engine).map((other) => {
      const theirs = D.cell(other, construct);
      return `<div>${go(other, construct, glyph(theirs) + other)}<span>${words(theirs)}</span></div>`;
    }).join("");
    const top = `<p class="kicker">${esc(area.name)}</p><h1>${esc(construct)}</h1><p class="sub">on <span class="mono">${engine}</span></p>
      <div class="st">${glyph(cell)}<span>${words(cell)}</span></div>`;
    const bottom = `<h3>The same construct on the other engines</h3><div class="engines-list">${others}</div>
      <p><a href="constructs/${slug(construct)}.html">Page of this construct</a></p>`;
    if (state.version !== SITE.version) {
      const file = `${SITE.repository}/blob/${state.version}/${SITE.matrices.replace("*", engine)}`;
      show(`${top}<h3>Details</h3><p>The calls and references of this version are in the <a href="${file}">coverage matrix of ${engine}</a>.</p>${bottom}`);
      return;
    }
    show(top + bottom);
    try {
      const [all, code] = await Promise.all([details(engine), examples(engine)]);
      const entry = all[construct];
      const calls = HOSTS.filter(([id]) => entry.calls[id]);
      show(`${top}
        ${entry.reason ? `<h3>Reason</h3><p>${entry.reason}</p>` : ""}${entry.notes ? `<h3>Notes</h3><p>${entry.notes}</p>` : ""}
        ${calls.length ? `<h3>The call the generated code makes</h3>${calls.map(([id, name]) => `<pre><span class="lang">${name}</span>${entry.calls[id]}</pre>`).join("")}` : ""}
        ${example(code, engine, construct, cell)}
        ${entry.reference ? `<h3>Reference</h3><p class="ref">${entry.reference}</p>` : ""}
        ${entry.test ? `<h3>Test</h3><p class="test">${esc(entry.test)}</p>` : ""}${bottom}`);
    } catch (error) {
      show(top + FAILED + bottom);
    }
  }
  /** The statement of a sample program that uses the construct, and the code generated for it. */
  function example(code, engine, construct, cell) {
    const title = "<h3>In a sample program</h3>";
    if (!code.statements) return `${title}<p>This copy of the site was built without the code examples.</p>`;
    const statement = code.statements[code.constructs[construct]];
    if (!statement) return `${title}<p>${refused(cell) ? `No sample uses it: ${engine} refuses it.` : `There is no example of this construct for ${engine} yet.`}</p>`;
    const program = statement.program;
    const writtenFor = Object.keys(SITE.engines).find((name) => program.startsWith(`${name}_`));
    const file = writtenFor
      ? `${SITE.repository}/blob/${SITE.ref}/${SITE.samples}/${program}#L${statement.line}-L${statement.endLine}`
      : `samples/${program.replace(/\.vecDSL$/, "")}.html#L${statement.line}`;
    const page = (id) => (writtenFor === engine ? `<p class="where"><a href="generated/${program.replace(/\.vecDSL$/, "")}.${id}.html#L${statement[id].line}">The whole generated program, line ${statement[id].line}</a></p>` : "");
    const origin = writtenFor && writtenFor !== engine
      ? `<p class="where">The samples of ${engine} do not use this construct. This statement is from a sample of ${writtenFor}; the code below is what vecDSL generates from it for ${engine}.</p>` : "";
    const tabs = HOSTS.map(([id, name]) => `<button type="button" role="tab" data-host="${id}" aria-selected="${id === host}">${name}</button>`).join("");
    return `${title}<pre>${esc(statement.vecdsl)}</pre>
      <p class="where"><a href="${file}">${program}, line ${statement.line}</a></p>${origin}
      <h3>The code generated for this statement</h3>
      <div class="tabs" role="tablist" aria-label="Host language">${tabs}</div>
      ${HOSTS.map(([id]) => `<div role="tabpanel" data-code="${id}"${id === host ? "" : " hidden"}><pre class="code">${esc(statement[id].code)}</pre>${page(id)}</div>`).join("")}`;
  }

  async function enginePanel(show) {
    const engine = state.sel[0];
    const { statuses, pending } = counts(engine);
    const info = state.version === SITE.version ? SITE.engines[engine] : null;
    const picked = Array.from(state.picked);
    const missing = picked.filter((construct) => !runs(D.cell(engine, construct)));
    const ticked = (all) => (picked.length ? `<h3>The ticked constructs</h3>
      <p>${missing.length ? `${engine} runs ${picked.length - missing.length} of ${picked.length}. It does not run:` : `${engine} runs all ${picked.length}.`}</p>
      ${missing.length ? `<ul class="plain">${missing.map((construct) => `<li>${go(engine, construct, esc(construct))}${all && all[construct].reason ? `<p>${all[construct].reason}</p>` : ""}</li>`).join("")}</ul>` : ""}` : "");
    const page = (all) => `<p class="kicker">Engine</p><h1 class="mono">${engine}</h1>
      <p class="sub">${statuses[0] + statuses[1]} of ${D.constructs.length} constructs run${info && info.tier ? `, tier ${info.tier}` : ""}</p>
      ${share(statuses)}
      ${STATUS.map((name, i) => `<div class="row"><span>${name}</span><b>${statuses[i]}</b></div>`).join("")}
      <div class="row"><span>pending (supported, not generated yet)</span><b>${pending}</b></div>
      ${ticked(all)}
      ${info ? `<h3>Versions this matrix describes</h3><p>${info.versions}</p>
      <h3>Sample programs</h3><p class="mono">${info.samples.map((name) => `<a href="samples/${name}.html">${name}</a>`).join("<br>")}</p>` : ""}
      <h3>Show</h3><p><button type="button" class="linkish" data-show="all">Only this engine in the matrix</button><br>
      <button type="button" class="linkish" data-show="unsupported">Its unsupported constructs</button><br>
      <a href="vendors/${engine}.html">Every construct with its call, on one page</a></p>`;
    show(page(null));
    if (missing.length && info) {
      try { show(page(await details(engine))); } catch (error) { /* the names are shown without the reasons */ }
    }
  }

  async function versionsPanel(show) {
    const known = SITE.releases.some((release) => release.tag === SITE.version) ? [] : [{ tag: SITE.version, date: SITE.date }];
    const versions = known.concat(SITE.releases);
    const at = versions.findIndex((version) => version.tag === state.version);
    const previous = versions[at + 1];
    const list = versions.length < 2 ? "" : `<h3>Versions</h3>${versions.map((version) => `<div class="row"><span>${version.tag === state.version ? `<b>${version.tag}</b>, shown now` : `<button type="button" class="linkish" data-version="${version.tag}">${version.tag}</button>`}</span><span>${version.date}</span></div>`).join("")}`;
    const top = `<p class="kicker">Version</p><h1 class="mono">${state.version}</h1><p class="sub">${versions[at].date}</p>`;
    if (!previous) {
      show(`${top}<h3>Changes</h3><p>${state.version} is the first release with a recorded matrix, so there is nothing to compare yet.
        With the next release, this panel lists what changed for each engine.</p>${list}`);
      return;
    }
    try {
      show(top + changes(await model(previous.tag), previous.tag) + list);
    } catch (error) {
      show(top + FAILED + list);
    }
  }
  function changes(before, tag) {
    const added = D.constructs.filter((construct) => !before.position.has(construct));
    const removed = before.constructs.filter((construct) => !D.position.has(construct));
    const common = D.constructs.filter((construct) => before.position.has(construct));
    const names = (list) => `<p class="mono">${list.map(esc).join("<br>")}</p>`;
    const engines = D.engines.map((engine) => {
      if (!before.engines.includes(engine)) return `<h3 class="mono">${engine}</h3><p>New engine.</p>`;
      const moved = common.filter((construct) => words(before.cell(engine, construct)) !== words(D.cell(engine, construct)));
      return moved.length ? `<h3 class="mono">${engine}, ${count(moved.length, "change")}</h3><ul class="plain">${moved.map((construct) => `<li>${go(engine, construct, esc(construct))}<p>${words(before.cell(engine, construct))} &rarr; ${words(D.cell(engine, construct))}</p></li>`).join("")}</ul>` : "";
    }).join("");
    const gone = before.engines.filter((engine) => !D.engines.includes(engine));
    const body = (added.length ? `<h3>New constructs</h3>${names(added)}` : "") + (removed.length ? `<h3>Removed constructs</h3>${names(removed)}` : "")
      + (gone.length ? `<h3>Removed engines</h3>${names(gone)}` : "") + engines;
    return `<h2>Changes since ${tag}</h2>${body || "<p>The matrix is the same.</p>"}`;
  }

  // ---------- events ----------
  function select(sel) { state.sel = sel; state.versions = false; update(); }
  function toggle(set, item) { if (!set.delete(item)) set.add(item); update(); }
  function close() {
    const inside = $(".panel").contains(document.activeElement);
    state.sel = null;
    state.versions = false;
    update();
    if (inside) { const cell = $(".grid [tabindex='0']"); if (cell) cell.focus({ preventScroll: true }); }
  }
  function listen() {
    const side = $(".side");
    side.addEventListener("input", (event) => { if (event.target.id === "q") { state.q = event.target.value.trim(); update(); } });
    side.addEventListener("click", (event) => {
      const item = event.target.closest(".item");
      if (!item) return;
      if (item.dataset.engine) toggle(state.engines, item.dataset.engine);
      else { state.area = state.area === item.dataset.area ? null : item.dataset.area; update(); }
    });
    const grid = $(".grid-wrap");
    grid.addEventListener("click", (event) => {
      const row = event.target.closest("tr[data-c]");
      if (row && event.shiftKey && event.target.type !== "checkbox") {
        event.preventDefault();
        toggle(state.picked, row.dataset.c);
        return;
      }
      const cell = event.target.closest("[data-engine-cell]");
      const head = event.target.closest("[data-head]");
      if (cell) {
        focusCell = { construct: row.dataset.c, column: parts(row).indexOf(cell) };
        select([cell.dataset.engineCell, row.dataset.c]);
      } else if (head) select([head.dataset.head]);
    });
    grid.addEventListener("mousedown", (event) => { if (event.shiftKey) event.preventDefault(); });  // no text selection
    grid.addEventListener("change", (event) => toggle(state.picked, event.target.closest("tr").dataset.c));
    grid.addEventListener("keydown", onGridKey);
    $(".panel").addEventListener("click", (event) => {
      const button = event.target.closest("button");
      if (!button) return;
      if (button.id === "close") close();
      else if (button.dataset.go) select(button.dataset.go.split("|"));
      else if (button.dataset.show) { state.engines = new Set([state.sel[0]]); state.status = button.dataset.show; update(); }
      else if (button.dataset.version) { state.version = button.dataset.version; switchVersion(); }
      else if (button.dataset.host) {
        host = button.dataset.host;
        $$("[data-host]").forEach((tab) => tab.setAttribute("aria-selected", tab.dataset.host === host));
        $$("[data-code]").forEach((code) => { code.hidden = code.dataset.code !== host; });
      }
    });
    $(".top .ver").addEventListener("click", () => { state.versions = !state.versions; state.sel = null; update(); });
    $(".top .menu").addEventListener("click", (event) => {
      event.target.setAttribute("aria-expanded", document.body.classList.toggle("side-open"));
    });
    document.addEventListener("click", (event) => { if (!event.target.closest(".export")) $(".export").open = false; });
    document.addEventListener("keydown", (event) => {
      const typing = event.target.matches("input[type=search]");
      if (event.key === "/" && !typing && !event.ctrlKey && !event.metaKey && !event.altKey) {
        event.preventDefault();
        document.body.classList.add("side-open");
        $("#q").focus();
      } else if (event.key === "ArrowDown" && typing) {
        event.preventDefault();
        const lines = line();
        if (lines.length > 1) moveTo(lines[1], 1);
      } else if (event.key === "Escape") {
        if ($(".export").open) $(".export").open = false;
        else if (typing && state.q) { event.preventDefault(); state.q = ""; update(); }
        else if (state.sel || state.versions) close();
      }
    });
    window.addEventListener("hashchange", () => { readHash(); switchVersion(true); });
  }

  // ---------- start ----------
  function update() {
    updateSide();
    updateGrid();
    $(".top .ver").textContent = state.version;
    renderPanel();
    writeHash();
  }
  /** Shows the matrix of state.version; `arrived` when the view came from a link, whose rows are then scrolled to. */
  async function switchVersion(arrived) {
    try {
      D = await model(state.version);
    } catch (error) {
      state.version = SITE.version;
      D = CURRENT;
    }
    validate();
    renderSide();
    renderGrid();
    update();
    const wanted = state.sel && state.sel.length > 1 ? state.sel[1] : Array.from(state.picked)[0];
    const row = arrived && wanted && rows.find((candidate) => candidate.dataset.c === wanted && !candidate.hidden);
    if (row) row.scrollIntoView({ block: "center" });
  }

  readHash();
  renderBar();
  listen();
  switchVersion(true);
})();
