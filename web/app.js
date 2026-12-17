/* CFC Clipping Studio: Home, Library and Review screens. Plain JavaScript, no build step. */
"use strict";

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const view = $("#view");
let INFO = { ai_mode: "paste", clip_min: 30, clip_max: 90, chat: "claude",
  chats: { claude: { name: "Claude", url: "https://claude.ai/new" } } };

// Put `el` at position k of `list`, moving it only when it isn't already there. Moving
// an element takes the focus out of anything inside it: an open dropdown closes and the
// browser can lose its place on the page, so the refresh every 2 seconds must not.
function placeAt(list, el, k) {
  if (list.children[k] !== el) list.insertBefore(el, list.children[k] || null);
}

// ---------- which AI chat the paste step uses ----------
function chatInfo() { const c = INFO.chats || {}; return c[INFO.chat] || c.claude || { name: "Claude", url: "https://claude.ai/new" }; }
// Who makes the picks: Claude through the API, else the chat the volunteer pastes into.
function aiName() { return INFO.ai_mode === "api" ? "Claude" : INFO.chat === "other" ? "the AI" : chatInfo().name; }
function chatPicker() {
  const opts = Object.entries(INFO.chats).map(([k, c]) =>
    `<option value="${k}"${k === INFO.chat ? " selected" : ""}>${k === "other" ? "Another AI chat" : esc(c.name)}</option>`).join("");
  return `<select class="chat-pick" title="The AI chat you paste the prompt into">${opts}</select>`;
}
function wireChatPicker(root, after) {
  $$(".chat-pick", root).forEach(s => s.onchange = async () => {
    try {
      INFO.chat = (await api("/api/chat", { method: "PUT", json: { app: s.value } })).chat;
      drawBadge();
      if (after) after();
    } catch (e) { toast(e.message, true); }
  });
}
function drawBadge() {
  const b = $("#ai-badge");
  if (!b) return;
  b.hidden = false;
  b.textContent = INFO.ai_mode === "api" ? "Claude: API" : `AI: paste into ${chatInfo().name}`;
}
let pollTimer = null;
let pageToken = 0; // bumps on every navigation so stale polls stop

// ---------- helpers ----------
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function fmt(t) {
  t = Math.max(0, Math.round(t || 0));
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}
function fmtDate(d) {
  if (!d) return "";
  const [y, m, day] = d.split("-").map(Number);
  return new Date(y, m - 1, day).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}
async function api(path, opts = {}) {
  const init = { ...opts, headers: { ...(opts.headers || {}) } };
  if (opts.json !== undefined) {
    init.body = JSON.stringify(opts.json);
    init.headers["Content-Type"] = "application/json";
    delete init.json;
  }
  const r = await fetch(path, init);
  let data = null;
  try { data = await r.json(); } catch { /* empty body */ }
  if (!r.ok) throw new Error((data && (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail))) || `Error ${r.status}`);
  return data;
}
function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (err ? " err" : "");
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), err ? 6000 : 2800);
}
function mediaUrl(folder, sub, file, version) {
  return `/media/${encodeURIComponent(folder)}/${sub ? sub + "/" : ""}${encodeURIComponent(file)}?v=${version || 0}`;
}
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; }
  catch {
    const ta = document.createElement("textarea");
    ta.value = text; document.body.appendChild(ta); ta.select();
    const ok = document.execCommand("copy"); ta.remove(); return ok;
  }
}

const STATUS = {
  queued: "Waiting to start", downloading: "Downloading", transcribing: "Transcribing",
  selecting: "Choosing", waiting: "Needs you", cutting: "Cleaning up cuts",
  rendering: "Rendering", ready: "Ready", failed: "Stopped",
};
const ACTIVE = new Set(["queued", "downloading", "transcribing", "selecting", "waiting", "cutting", "rendering"]);
function statusLabel(v) {
  if (v.status === "selecting") return v.mode === "sermon" ? "Finding the sermon" : v.mode === "highlights" ? "Choosing highlights"
    : v.mode === "pack" ? "Choosing the posts" : "Choosing clips";
  return STATUS[v.status] || v.status;
}
function pillClass(s) { return s === "ready" ? "ready" : s === "failed" ? "failed" : s === "waiting" ? "waiting" : ""; }
function progressBar(v) {
  if (!ACTIVE.has(v.status) || v.status === "waiting") return "";
  if (v.progress == null) return `<div class="bar indeterminate"><i></i></div>`;
  return `<div class="bar"><i style="width:${(v.progress * 100).toFixed(1)}%"></i></div>`;
}
const MODE_NAME = { clip: "Clip this", sermon: "Full sermon", captions: "Just add captions", highlights: "Mine for highlights", pack: "Weekly pack" };
const GO_LABEL = { clip: "Make clips", sermon: "Find the sermon", highlights: "Find highlights", pack: "Make the weekly pack" };

// ---------- router ----------
function route() {
  pageToken++;
  clearTimeout(pollTimer);
  const hash = location.hash || "#/";
  $$(".top nav a").forEach(a => a.classList.toggle("active",
    (a.dataset.nav === "home" && hash === "#/") || (a.dataset.nav === "library" && hash.startsWith("#/library"))
    || (a.dataset.nav === "brand" && hash.startsWith("#/brand"))));
  const m = hash.match(/^#\/video\/(\d+)/);
  if (m) return showVideo(Number(m[1]));
  if (hash.startsWith("#/library")) return showLibrary();
  if (hash.startsWith("#/brand")) return showBrand();
  return showHome();
}
window.addEventListener("hashchange", route);

function poll(fn, ms = 2000) {
  const token = pageToken;
  clearTimeout(pollTimer);
  pollTimer = setTimeout(async () => {
    if (token !== pageToken) return;
    try { await fn(); } catch (e) { console.warn(e); }
    if (token === pageToken) poll(fn, ms);
  }, ms);
}

// ---------- Brand kit ----------
const BRAND_FORM = [
  ["Captions", "Word-by-word captions in the lower third. The word being spoken lights up; the AI's emphasis words keep their colour.", [
    ["caption_font", "Font", "font", { upload: true }],
    ["caption_size", "Size", "range", { step: 2, unit: "px" }],
    ["caption_color", "Text colour", "color"],
    ["highlight_color", "Word being spoken", "color"],
    ["emphasis_color", "Emphasis words", "color"],
    ["words_per_line", "Words per line", "range", { step: 1 }],
    ["caption_position", "Height from the bottom", "range", { step: 1, unit: "%" }],
    ["caption_box", "Dark box behind the words", "check"],
    ["box_color", "Box colour", "color", { needs: "caption_box" }],
    ["box_opacity", "Box opacity", "range", { step: 5, unit: "%", needs: "caption_box" }],
    ["uppercase", "ALL CAPS", "check"],
  ]],
  ["Hook title", "The AI's hook title over the first seconds of each clip.", [
    ["hook_on", "Show the hook title", "check"],
    ["hook_font", "Font", "font", { needs: "hook_on" }],
    ["hook_size", "Size", "range", { step: 2, unit: "px", needs: "hook_on" }],
    ["hook_color", "Text colour", "color", { needs: "hook_on" }],
    ["hook_box_color", "Box colour", "color", { needs: "hook_on" }],
    ["hook_seconds", "How long it shows", "range", { step: 0.5, unit: " s", needs: "hook_on" }],
    ["hook_position", "Height from the top", "range", { step: 1, unit: "%", needs: "hook_on" }],
  ]],
  ["Logo", "The CFC logo on every vertical clip: as an end card over the last seconds, or small in a corner the whole time. The preview shows how the end card looks.", [
    ["logo_on", "Show the logo", "check"],
    ["logo_when", "When it shows", "when", { needs: "logo_on" }],
    ["logo_file", "Logo", "logo", { upload: true, needs: "logo_on" }],
    ["logo_width", "Width", "range", { step: 1, unit: "%", needs: "logo_on" }],
    ["logo_opacity", "Opacity", "range", { step: 5, unit: "%", needs: "logo_on" }],
    ["logo_end_seconds", "How long at the end", "range", { step: 0.5, unit: " s", needs: "logo_on", only: ["logo_when", "end"] }],
    ["logo_position", "Corner", "position", { needs: "logo_on", only: ["logo_when", "always"] }],
  ]],
];
const POSITION_LABELS = { "top-left": "Top left", "top-center": "Top centre", "top-right": "Top right", "bottom-left": "Bottom left", "bottom-right": "Bottom right" };

async function showBrand() {
  view.innerHTML = `<p class="muted">Loading…</p>`;
  let st;
  try { st = await api("/api/brand"); } catch (e) { view.innerHTML = `<div class="card error">${esc(e.message)}</div>`; return; }
  const token = pageToken;
  let kit = { ...st.kit }, saved = { ...st.kit };
  view.innerHTML = `
    <div class="section-head"><h1>Brand kit</h1><span class="muted small">Applied to every clip, so each one looks like CFC without styling it by hand.</span></div>
    <div class="brand-grid">
      <div id="brand-form"></div>
      <div class="brand-side">
        <div class="phone"><img id="bprev" alt="Preview of a clip with these settings"><div class="busy" id="bbusy" hidden>Updating…</div></div>
        <p class="small muted" id="bnote">Preview on a frame from your latest clip.</p>
        <div class="row"><button class="primary" id="bsave" disabled>Save</button><button id="bundo" disabled>Undo changes</button><span class="spacer"></span><button class="link" id="breset">Reset to CFC defaults</button></div>
        <p class="msg" id="bmsg"></p>
      </div>
    </div>
    <input type="file" id="bfont" accept=".ttf,.otf,.woff,.woff2" hidden>
    <input type="file" id="blogo" accept=".png,image/png" hidden>`;

  const form = $("#brand-form");
  const draw = () => {
    form.innerHTML = BRAND_FORM.map(([title, help, fields]) => `
      <div class="card brand-sec"><h2>${title}</h2><p class="small muted">${help}</p>
      ${fields.map(([key, label, type, o = {}]) => {
        const off = (o.needs && !kit[o.needs]) || (o.only && kit[o.only[0]] !== o.only[1]) ? " off" : "";
        const v = kit[key];
        let input;
        if (type === "check") return `<label class="check${off}"><input type="checkbox" data-k="${key}" ${v ? "checked" : ""}> ${label}</label>`;
        if (type === "color") input = `<span class="color"><input type="color" data-k="${key}" value="${esc(v)}"><input type="text" data-k="${key}" data-hex value="${esc(v)}" maxlength="7"></span>`;
        if (type === "range") {
          const [lo, hi] = st.limits[key];
          input = `<span class="range"><input type="range" data-k="${key}" min="${lo}" max="${hi}" step="${o.step}" value="${v}"><b data-out="${key}">${v}${o.unit || ""}</b></span>`;
        }
        if (type === "font") input = `<span class="row"><select data-k="${key}">${st.fonts.map(f => `<option value="${esc(f.file)}" ${f.file === v ? "selected" : ""}>${esc(f.label)}</option>`).join("")}</select><button data-up="font">Upload a font</button></span>`;
        if (type === "logo") input = `<div class="logos">${st.logos.map(l => `<button class="logo-pick ${l.file === v ? "on" : ""}" data-logo="${esc(l.file)}" title="${esc(l.label)}"><img src="${esc(l.url)}" alt=""><span>${esc(l.label)}</span></button>`).join("")}<button class="logo-pick add" data-up="logo"><span>+ Upload a PNG</span></button></div>`;
        if (type === "when") input = `<select data-k="${key}">${[["end", "At the end, large in the middle"], ["always", "The whole clip, in a corner"]].map(([k, n]) => `<option value="${k}" ${k === v ? "selected" : ""}>${n}</option>`).join("")}</select>`;
        if (type === "position") input = `<select data-k="${key}">${st.positions.map(p => `<option value="${p}" ${p === v ? "selected" : ""}>${POSITION_LABELS[p]}</option>`).join("")}</select>`;
        const tag = type === "font" || type === "logo" ? "div" : "label";
        return `<${tag} class="bfield${off}"><span>${label}</span>${input}</${tag}>`;
      }).join("")}</div>`).join("");
  };
  const units = Object.fromEntries(BRAND_FORM.flatMap(([, , f]) => f.map(([k, , , o = {}]) => [k, o.unit || ""])));
  const dirty = () => JSON.stringify(kit) !== JSON.stringify(saved);
  const status = () => { $("#bsave").disabled = !dirty(); $("#bundo").disabled = !dirty(); };

  let seq = 0, timer = null, lastUrl = null;
  const refresh = (delay = 350) => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const my = ++seq;
      $("#bbusy").hidden = false;
      try {
        const r = await fetch("/api/brand/preview", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(kit) });
        if (!r.ok) throw new Error((await r.json()).detail || "Preview failed.");
        const blob = await r.blob();
        if (my !== seq || token !== pageToken) return;
        if (lastUrl) URL.revokeObjectURL(lastUrl);
        lastUrl = URL.createObjectURL(blob);
        $("#bprev").src = lastUrl;
        $("#bmsg").textContent = "";
      } catch (e) { if (my === seq) { $("#bmsg").textContent = e.message; $("#bmsg").className = "msg err"; } }
      if (my === seq) $("#bbusy").hidden = true;
    }, delay);
  };

  const set = (key, value, redraw = false) => {
    kit[key] = value;
    if (redraw) draw();
    status(); refresh();
  };
  form.addEventListener("input", e => {
    const el = e.target, key = el.dataset.k;
    if (!key) return;
    if (el.type === "checkbox") return set(key, el.checked, true);
    if (el.type === "range") { $(`[data-out="${key}"]`).textContent = el.value + units[key]; return set(key, Number(el.value)); }
    if (el.type === "color") { $(`[data-k="${key}"][data-hex]`).value = el.value.toUpperCase(); return set(key, el.value.toUpperCase()); }
    if ("hex" in el.dataset) {
      if (/^#[0-9a-fA-F]{6}$/.test(el.value)) { $(`input[type=color][data-k="${key}"]`).value = el.value; set(key, el.value.toUpperCase()); }
      return;
    }
  });
  form.addEventListener("change", e => {
    const el = e.target;
    if (el.tagName === "SELECT" && el.dataset.k) set(el.dataset.k, el.value, el.dataset.k === "logo_when");
  });
  form.addEventListener("click", e => {
    const pick = e.target.closest("[data-logo]");
    if (pick) { e.preventDefault(); return set("logo_file", pick.dataset.logo, true); }
    const up = e.target.closest("[data-up]");
    if (up) { e.preventDefault(); $(up.dataset.up === "font" ? "#bfont" : "#blogo").click(); }
  });
  const uploader = (input, url, field, pickNew) => {
    input.onchange = async () => {
      const f = input.files[0];
      input.value = "";
      if (!f) return;
      const fd = new FormData(); fd.append("file", f);
      try {
        const before = new Set(st[field].map(x => x.file));
        const ns = await api(url, { method: "POST", body: fd });
        st = { ...st, fonts: ns.fonts, logos: ns.logos };
        const added = ns[field].find(x => !before.has(x.file)) || ns[field].find(x => x.file.toLowerCase() === f.name.toLowerCase());
        if (added) kit[pickNew] = added.file;
        draw(); status(); refresh(0);
        toast(field === "fonts" ? "Font added." : "Logo added.");
      } catch (err) { toast(err.message, true); }
    };
  };
  uploader($("#bfont"), "/api/brand/fonts", "fonts", "caption_font");
  uploader($("#blogo"), "/api/brand/logos", "logos", "logo_file");

  $("#bsave").onclick = async () => {
    try {
      const ns = await api("/api/brand", { method: "PUT", json: kit });
      kit = { ...ns.kit }; saved = { ...ns.kit }; draw(); status();
      $("#bmsg").className = "msg";
      $("#bmsg").textContent = "Saved. New clips use it. To restyle clips you already have, open the video and click Re-render all clips.";
    } catch (e) { $("#bmsg").className = "msg err"; $("#bmsg").textContent = e.message; }
  };
  $("#bundo").onclick = () => { kit = { ...saved }; draw(); status(); refresh(0); };
  $("#breset").onclick = async () => {
    if (!confirm("Put every brand kit setting back to the CFC defaults? Uploaded fonts and logos stay available.")) return;
    try {
      const ns = await api("/api/brand/reset", { method: "POST" });
      st = ns; kit = { ...ns.kit }; saved = { ...ns.kit }; draw(); status(); refresh(0);
      toast("Back to the CFC defaults.");
    } catch (e) { toast(e.message, true); }
  };
  draw(); status(); refresh(0);
}

// ---------- Home ----------
// First run: a short "how it works" until the first video is added.
async function showWelcome() {
  const token = pageToken;
  let videos = [];
  try { videos = await api("/api/videos"); } catch { return; }
  if (token !== pageToken || videos.length || !$("#welcome")) return;
  const paste = INFO.ai_mode !== "api";
  $("#welcome").innerHTML = `
    <div class="card welcome">
      <h2>Welcome to Clipping Studio</h2>
      <ol>
        <li><strong>Add a sermon</strong> below: paste the YouTube link to Sunday's service, or upload the video file.</li>
        <li><strong>Pick what to make</strong>: clips, the full sermon, highlights or a whole weekly pack.</li>
        <li>It downloads and transcribes the service. That takes 15 to 30 minutes on most laptops; keep this window and the Clipping Studio window open.</li>
        ${paste ? `<li><strong>When it says "Needs you"</strong>, copy the prompt into a new chat in Claude, ChatGPT or Gemini and paste the reply back. A free or paid account with any of them works.</li>` : ""}
        <li><strong>Review</strong> each post: trim, change the words, then approve. Everything you make is saved in your library folder (shown at the bottom of the page).</li>
      </ol>
      <p class="small muted">The CFC fonts, colours and logo are already set up in the <a href="#/brand">Brand kit</a>.</p>
    </div>`;
}

function showHome() {
  let tab = "link", mode = "clip", file = null;
  view.innerHTML = `
  <div class="home">
    <div id="welcome"></div>
    <h1>Add a sermon</h1>
    <p class="muted">Paste the YouTube link to Sunday's service or sermon, pick what to make, and Clipping Studio does the rest.</p>
    <div class="tabs"><button data-tab="link" class="on">YouTube link</button><button data-tab="upload">Upload a file</button></div>
    <div class="card">
      <div data-pane="link">
        <label class="field">YouTube link<input type="url" id="src" placeholder="https://www.youtube.com/live/..." autocomplete="off"></label>
      </div>
      <div data-pane="upload" hidden>
        <div class="drop" id="drop">Drop a video file here, or click to choose one<br><span class="small">.mp4, .mov, .m4v, .mkv or .webm</span></div>
        <input type="file" id="file" accept="video/*" hidden>
      </div>
      <label class="field">Sermon title <span class="muted">(optional; used in file names)</span>
        <input type="text" id="title" placeholder="e.g. Hope for Advent"></label>
      <div id="series-pick"></div>
      <div class="modes">
        <button class="mode on" data-mode="clip"><h3>Clip this</h3><p>The 3–5 strongest 30–90 second moments as vertical clips for Reels and Shorts.</p></button>
        <button class="mode" data-mode="sermon"><h3>Full sermon</h3><p>Cut just the sermon out of the full livestream, to post on YouTube as its own video.</p></button>
        <div class="mode soon"><span class="tag">Coming soon</span><h3>Just add captions</h3><p>Keep every word, trim it yourself, and add captions.</p></div>
        <button class="mode" data-mode="highlights"><h3>Mine for highlights</h3><p>Up to 2 of the strongest 4–8 minute passages as wide videos for YouTube and Facebook.</p></button>
        <button class="mode wide-card" data-mode="pack"><h3>Weekly pack</h3><p>Everything from one sermon: the full sermon for YouTube, the 3 to 5 strongest reels, a quote graphic, a carousel of the main points and a long clip for YouTube, with captions.</p></button>
      </div>
      <div class="row">
        <button class="primary big" id="go">Make clips</button>
        <span class="muted small" id="ai-note"></span>
      </div>
      <div class="bar" id="upbar" hidden><i></i></div>
      <p class="msg err" id="err"></p>
    </div>
  </div>`;
  if (INFO.ai_mode === "api") $("#ai-note").textContent = "Claude picks the moments automatically (API).";
  else {
    $("#ai-note").innerHTML = `Partway through, you'll paste a prompt into ${chatPicker()} and paste the reply back.`;
    wireChatPicker($("#ai-note"));
  }
  $$(".tabs button").forEach(b => b.onclick = () => {
    tab = b.dataset.tab;
    $$(".tabs button").forEach(x => x.classList.toggle("on", x === b));
    $$("[data-pane]").forEach(p => (p.hidden = p.dataset.pane !== tab));
  });
  $$(".mode[data-mode]").forEach(b => b.onclick = () => {
    mode = b.dataset.mode;
    $$(".mode[data-mode]").forEach(x => x.classList.toggle("on", x === b));
    $("#go").textContent = GO_LABEL[mode] || "Make clips";
  });
  const drop = $("#drop"), input = $("#file");
  const pick = f => { file = f; drop.innerHTML = `<strong>${esc(f.name)}</strong><br><span class="small">${(f.size / 1e6).toFixed(0)} MB · click to choose a different file</span>`; };
  drop.onclick = () => input.click();
  input.onchange = () => input.files[0] && pick(input.files[0]);
  drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove("over"); e.dataTransfer.files[0] && pick(e.dataTransfer.files[0]); };
  $("#src").addEventListener("keydown", e => { if (e.key === "Enter") $("#go").click(); });
  const picker = new SeriesPicker($("#series-pick"), { compact: true });
  showWelcome();

  $("#go").onclick = async () => {
    const err = $("#err"), go = $("#go");
    err.textContent = "";
    const title = $("#title").value.trim();
    try {
      go.disabled = true;
      let res;
      if (tab === "link") {
        const source = $("#src").value.trim();
        if (!source) throw new Error("Paste a YouTube link first.");
        res = await api("/api/videos", { method: "POST", json: { source, mode, title, series_id: picker.value } });
      } else {
        if (!file) throw new Error("Choose a video file first.");
        res = await upload(file, mode, title, picker.value);
      }
      location.hash = `#/video/${res.id}`;
    } catch (e) {
      err.textContent = e.message;
      go.disabled = false;
    }
  };
}

function upload(file, mode, title, seriesId) {
  return new Promise((resolve, reject) => {
    const fd = new FormData();
    fd.append("file", file); fd.append("mode", mode); fd.append("title", title);
    fd.append("series_id", seriesId == null ? "" : String(seriesId));
    const xhr = new XMLHttpRequest();
    const bar = $("#upbar");
    bar.hidden = false;
    xhr.upload.onprogress = e => { if (e.lengthComputable) $("i", bar).style.width = `${(100 * e.loaded / e.total).toFixed(1)}%`; };
    xhr.onload = () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch { /* ignore */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new Error((data && data.detail) || `Upload failed (${xhr.status})`));
    };
    xhr.onerror = () => reject(new Error("Upload failed."));
    xhr.open("POST", "/api/videos/upload");
    xhr.send(fd);
  });
}

// ---------- Library ----------
async function showLibrary() {
  view.innerHTML = `<div class="section-head"><h1>Library</h1><span class="spacer"></span><a class="btn" href="#/">+ Add a video</a></div><div id="lib" class="stack"></div>`;
  const draw = async () => {
    const videos = await api("/api/videos");
    const lib = $("#lib");
    if (!lib) return;
    if (!videos.length) {
      lib.innerHTML = `<div class="card empty">No videos yet. <a href="#/">Add the first sermon</a>.</div>`;
      return;
    }
    lib.innerHTML = videos.map(v => {
      const active = ACTIVE.has(v.status);
      const counts = [v.clip_count ? `${v.clip_count} clips` : "", v.highlight_count ? `${v.highlight_count} highlight${v.highlight_count > 1 ? "s" : ""}` : "",
        (v.clip_count || v.highlight_count) ? `${v.approved_count} approved` : ""].filter(Boolean).join(" · ");
      const sermon = [v.sermon ? "Full sermon cut" : "", v.pack ? "Weekly pack" : ""].filter(Boolean).join(" · ");
      return `
      <div class="card lib-item" data-id="${v.id}">
        <div>
          <h3><a href="#/video/${v.id}">${esc(v.name || v.title || v.source)}</a></h3>
          <div class="row small muted">
            <span class="pill ${pillClass(v.status)}">${esc(statusLabel(v))}</span>
            ${v.date ? `<span>${fmtDate(v.date)}</span>` : ""}
            ${v.duration ? `<span>${fmt(v.duration)}</span>` : ""}
            <span>${esc(MODE_NAME[v.mode] || v.mode)}</span>
            ${counts ? `<span>${counts}</span>` : ""}${sermon ? `<span>${sermon}</span>` : ""}
          </div>
          ${progressBar(v)}
          ${active ? `<div class="small muted">${esc(v.status === "waiting" ? "Waiting for you to paste the AI's reply" : v.detail || "")}</div>` : ""}
          ${v.status === "failed" && v.error ? `<div class="small" style="color:var(--red)">${esc(v.error)}</div>` : ""}
        </div>
        <div class="lib-actions">
          <a class="btn" href="#/video/${v.id}">${v.status === "waiting" ? "Paste reply" : "Open"}</a>
          ${active ? "" : `<select data-rerun title="Run again">
              <option value="">Run again…</option>
              <option value="clip">Find new clips</option>
              <option value="highlights">Find new highlights</option>
              <option value="sermon">Find the full sermon</option>
              <option value="pack">Make a weekly pack</option>
            </select>`}
          <button class="danger" data-del ${active && !["queued", "waiting"].includes(v.status) ? "disabled" : ""}>Delete</button>
        </div>
      </div>`;
    }).join("");
    $$("[data-rerun]", lib).forEach(sel => sel.onchange = async () => {
      const id = sel.closest("[data-id]").dataset.id, mode = sel.value;
      if (!mode) return;
      const what = mode === "clip" ? "ask the AI for new clips, replacing this video's current clips and review choices"
        : mode === "highlights" ? "ask the AI for new highlights, replacing this video's current highlights and review choices"
        : mode === "pack" ? "ask the AI for a new weekly pack, replacing this video's current pack and review choices"
        : "find and cut the full sermon again";
      if (!confirm(`This will ${what}. Continue?`)) { sel.value = ""; return; }
      try { await api(`/api/videos/${id}/rerun`, { method: "POST", json: { mode, reselect: true } }); draw(); }
      catch (e) { toast(e.message, true); sel.value = ""; }
    });
    $$("[data-del]", lib).forEach(b => b.onclick = async () => {
      const card = b.closest("[data-id]");
      const name = $("h3", card).textContent.trim();
      if (!confirm(`Delete "${name}"?\n\nThis removes the downloaded video, transcript and every clip made from it. It can't be undone.`)) return;
      try { await api(`/api/videos/${card.dataset.id}`, { method: "DELETE" }); toast("Deleted."); draw(); }
      catch (e) { toast(e.message, true); }
    });
  };
  await draw();
  poll(async () => {
    // Don't redraw while a "Run again" menu is open.
    if (document.activeElement && document.activeElement.matches("select")) return;
    await draw();
  }, 2500);
}

// ---------- Video / Review ----------
async function showVideo(id) {
  view.innerHTML = `<p class="muted">Loading…</p>`;
  let v;
  try { v = await api(`/api/videos/${id}`); }
  catch (e) { view.innerHTML = `<div class="card error"><p>${esc(e.message)}</p><p><a href="#/library">Back to the Library</a></p></div>`; return; }
  view.innerHTML = `
    <p class="small"><a href="#/library">&larr; Library</a></p>
    <div class="video-head"><div>
      <div class="row title-row"><h1 id="vtitle"></h1><button class="link" id="vrename" title="Change the name shown in the Library and used in file names">Rename</button></div>
      <form class="row rename" id="vrenameform" hidden>
        <input type="text" id="vname" maxlength="80" placeholder="Name shown in the Library">
        <button class="primary" type="submit">Save</button><button type="button" id="vrenamecancel">Cancel</button>
        <span class="small muted">Leave it empty to use the passage again.</span><span class="msg" id="vrenamemsg"></span>
      </form>
      <div class="row small muted" id="vmeta"></div></div></div>
    <div id="status"></div>
    <div id="ask"></div>
    <div id="series"></div>
    <div id="pack"></div>
    <div id="sermon"></div>
    <div id="clips"></div>
    <div id="highlights"></div>`;
  const state = { askKey: null, clipCards: new Map(), hlCards: new Map(), sermonCard: null, pack: null };
  const renameForm = $("#vrenameform"), titleRow = view.querySelector(".title-row");
  const closeRename = () => { renameForm.hidden = true; titleRow.hidden = false; };
  $("#vrename").onclick = () => {
    $("#vname").value = $("#vtitle").textContent;
    $("#vrenamemsg").textContent = "";
    titleRow.hidden = true; renameForm.hidden = false; $("#vname").focus(); $("#vname").select();
  };
  $("#vrenamecancel").onclick = closeRename;
  renameForm.onsubmit = async e => {
    e.preventDefault();
    try {
      const nv = await api(`/api/videos/${id}`, { method: "PATCH", json: { name: $("#vname").value } });
      $("#vtitle").textContent = nv.name || nv.title || nv.source;
      closeRename();
    } catch (err) { $("#vrenamemsg").textContent = err.message; $("#vrenamemsg").className = "msg err"; }
  };
  const draw = v => {
    $("#vtitle").textContent = v.name || v.title || v.source;
    $("#vmeta").innerHTML = [
      v.date && fmtDate(v.date), v.duration && `${fmt(v.duration)} long`,
      /^https?:/.test(v.source) ? `<a href="${esc(v.source)}" target="_blank" rel="noopener">Original video</a>` : null,
    ].filter(Boolean).join(" · ");
    // Show what this video was last run for first.
    const order = v.mode === "pack" ? ["pack", "sermon", "clips", "highlights"]
      : v.mode === "sermon" ? ["sermon", "pack", "highlights", "clips"]
      : v.mode === "highlights" ? ["highlights", "clips", "sermon", "pack"] : ["clips", "highlights", "sermon", "pack"];
    // Only move the sections when the order changes: moving one takes the cursor out of
    // any box inside it, which made typing on the covers and thumbnail impossible.
    const now = [...view.children].map(x => x.id).filter(x => order.includes(x));
    if (now.join() !== order.join()) order.forEach(id => view.appendChild($("#" + id)));
    drawStatus(v);
    drawAsk(v, state);
    drawSermon(v, state);
    drawClips(v, state);
    drawPack(v, state);
  };
  draw(v);
  new SeriesPicker($("#series"), {
    value: v.series_id ?? null,
    onChange: async sid => {
      await api(`/api/videos/${id}`, { method: "PATCH", json: { series_id: sid } });
      toast(sid == null ? "No series for this sermon." : "Series saved for this sermon.");
    },
  });
  poll(async () => draw(await api(`/api/videos/${id}`)), 2000);
}

// ---------- Cover / thumbnail editor ----------
// One for each clip (a 9:16 cover) and one for the full sermon (a 16:9 YouTube
// thumbnail). The image is made in the background; this shows it and its settings.
// Keep in step with THUMB_DESIGNS in studio/thumbnails.py. Covers and thumbnails offer them all.
const THUMB_DESIGNS = [
  ["seats", "Empty seats, title and passage only"],
  ["cinema", "Cinematic, title along the bottom"],
  ["dark", "Navy, speaker cut out"],
  ["light", "Light, speaker cut out"],
  ["red", "Red, speaker cut out"],
  ["photo", "Stage photo, title on the left"],
  ["split", "Light blue panel and photo"],
  ["mono", "Black and gold, black-and-white speaker"],
  ["sand", "Warm sand, speaker cut out"],
  ["cinema_cfc", "Cinematic, CFC slide style"],
  ["tinted", "Navy-tinted stage, speaker in colour"],
  ["words", "Navy, words only (like the event slides)"],
  ["gold", "Teal and gold, speaker cut out"]];

class CoverEditor {
  constructor(root, { title, wide, save, frameTime }) {
    this.root = root; this.save = save; this.frameTime = frameTime; this.wide = wide;
    this.d = null; this.edited = false;
    root.className = "cover-ed" + (wide ? " wide" : "");
    root.innerHTML = `
      <h3>${title}</h3>
      <div class="cover-grid">
        <div class="cover-img"><img alt="" hidden><div class="cover-state" data-state></div></div>
        <div>
          <label class="field">Words on it <span class="muted">(one line per row; with two or more lines the first is smaller)</span>
            <textarea rows="3" data-lines></textarea></label>
          <div class="ideas small" data-ideas hidden><span class="muted">Ideas:</span></div>
          <label class="field">Small label underneath <span class="muted">(scripture or series)</span><input type="text" data-label maxlength="60"></label>
          <div class="row small">
            <label class="check-inline"><input type="checkbox" data-series> Use the series cover</label>
            <select data-theme title="Design when the series cover isn't used">${THUMB_DESIGNS.map(([k, n]) => `<option value="${k}">${n}</option>`).join("")}</select>
          </div>
          <div class="row small cover-frame"><span data-frame></span>
            <button data-pick title="Pause the video above on a good moment, then click">Use the frame the video is paused on</button>
            <button class="link" data-auto hidden>Let the app choose</button></div>
          <div class="row"><button class="primary" data-make disabled>Save and make it again</button>
            <a class="btn" data-dl download hidden>Download</a><span class="msg" data-msg></span></div>
        </div>
      </div>`;
    this.$ = sel => $(sel, root);
    const mark = () => { this.edited = true; this.$("[data-make]").disabled = false; };
    this.$("[data-lines]").oninput = mark;
    this.$("[data-ideas]").onclick = e => {
      const b = e.target.closest("button[data-idea]");
      if (!b) return;
      this.$("[data-lines]").value = b.dataset.idea;
      mark();
      this.$("[data-lines]").focus();
    };
    this.$("[data-label]").oninput = mark;
    this.$("[data-series]").onchange = mark;
    this.$("[data-theme]").onchange = mark;
    this.$("[data-make]").onclick = () => this.send({
      lines: this.$("[data-lines]").value.split("\n"), label: this.$("[data-label]").value,
      use_series: this.useSeries(), theme: this.$("[data-theme]").value });
    this.$("[data-pick]").onclick = () => {
      const t = this.frameTime();
      if (t == null) return this.msg("Wait for the video to finish rendering first.", true);
      this.send({ at: Math.round(t * 100) / 100, lines: this.$("[data-lines]").value.split("\n"), label: this.$("[data-label]").value,
        use_series: this.useSeries(), theme: this.$("[data-theme]").value });
    };
    this.$("[data-auto]").onclick = () => this.send({ at: null });
  }

  drawIdeas(list) {
    const key = JSON.stringify(list);
    if (key === this.ideasKey) return;  // redrawing would jump under the mouse
    this.ideasKey = key;
    const box = this.$("[data-ideas]");
    box.hidden = !list.length;
    box.innerHTML = `<span class="muted">Ideas:</span>` + list.map(lines =>
      `<button class="idea" data-idea="${esc(lines.join("\n"))}" title="Use these words">${esc(lines.join(" "))}</button>`).join("");
  }

  msg(t, err = false) { const m = this.$("[data-msg]"); m.textContent = t; m.className = "msg" + (err ? " err" : ""); }

  // Without a series cover the box is greyed out; keep the saved choice for when one is added.
  useSeries() { return this.$("[data-series]").disabled ? !!this.d.use_series : this.$("[data-series]").checked; }

  async send(body) {
    this.$("[data-make]").disabled = true;
    try {
      const d = await this.save(body);
      this.edited = false;
      this.msg("Making it… this takes about 10 seconds.");
      this.update(this.v, d, true);
    } catch (e) { this.msg(e.message, true); this.$("[data-make]").disabled = false; }
  }

  update(v, d, force = false) {
    if (!d) return;
    const prev = this.d;
    this.v = v; this.d = d;
    const hasArt = !!(v.series && v.series.cover);
    if (!this.edited || force) {
      this.$("[data-lines]").value = (d.lines || []).join("\n");
      this.$("[data-label]").value = d.label || "";
      this.$("[data-series]").checked = !!d.use_series && !!(v.series && v.series.cover);
      this.$("[data-theme]").value = d.theme || "dark";
    }
    this.$("[data-series]").disabled = !hasArt;
    this.$("[data-series]").parentElement.title = hasArt ? "" : "Pick a series with a cover image at the top of this page";
    this.$("[data-theme]").hidden = hasArt && this.$("[data-series]").checked;
    this.$("[data-frame]").textContent = d.at == null ? "Frame: chosen by the app" : `Frame: ${fmt(d.at)} in the video`;
    this.$("[data-auto]").hidden = d.at == null;
    // A save's reply has no ideas; keep the ones shown until the next refresh brings them.
    if (d.suggest) this.drawIdeas(d.suggest);

    const img = this.$("img"), st = this.$("[data-state]");
    if (d.file) {
      const src = mediaUrl(v.folder, "thumbnails", d.file, d.version);
      if (img.getAttribute("src") !== src) img.setAttribute("src", src);
      img.hidden = false;
      const dl = this.$("[data-dl]");
      dl.href = src; dl.hidden = false;
      dl.setAttribute("download", d.file);
    }
    const busy = d.state === "queued" || d.state === "making";
    const mk = this.$("[data-make]");
    mk.textContent = d.file ? "Save and make it again" : "Make it";
    mk.disabled = busy || (!!d.file && !this.edited);
    st.hidden = !(busy || d.state === "failed" || !d.file);
    st.className = "cover-state" + (d.state === "failed" ? " failed" : "");
    st.textContent = d.state === "failed" ? (d.error || "Couldn't make it.")
      : d.state === "making" ? "Making…" : d.state === "queued" ? "Waiting…" : "Not made yet";
    if (prev && (prev.state === "making" || prev.state === "queued") && d.state === "ready") this.msg("Updated.");
    if (d.state === "failed" && prev?.state !== "failed") this.msg("", false);
  }
}

// ---------- Sermon series cover ----------
// The series artwork is the background for this sermon's YouTube thumbnail and clip
// covers, so they change with each series. Set it once; later videos pick it up.
class SeriesPicker {
  constructor(root, { value, onChange, compact = false } = {}) {
    this.root = root; this.onChange = onChange; this.compact = compact;
    this.value = value; this.list = [];
    root.innerHTML = `
      ${compact ? "" : `<div class="section-head"><h2>Series cover</h2><span class="muted small">Optional: tick “Use the series cover” on a thumbnail or cover to put this artwork behind it.</span></div>`}
      <div class="${compact ? "series compact" : "card series"}">
        <div class="series-art" data-art></div>
        <div class="series-side">
          <label class="field">Sermon series<select data-sel></select></label>
          <div class="row" data-acts>
            <button data-new>+ New series</button>
            <button data-replace hidden>Replace the image</button>
            <input type="file" accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp" data-rfile hidden>
          </div>
          <div class="series-new" data-form hidden>
            <label class="field">Series name<input type="text" data-name maxlength="80" placeholder="e.g. Hope for Advent"></label>
            <div class="drop small" data-drop>Drop the series cover image here, or click to choose it<br><span>The wide (16:9) version without text works best · .jpg, .png or .webp</span></div>
            <input type="file" accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp" data-file hidden>
            <div class="row"><button class="primary" data-add>Add series</button><button data-cancel>Cancel</button></div>
          </div>
          <p class="msg" data-msg></p>
        </div>
      </div>`;
    this.$ = sel => $(sel, root);
    this.file = null;
    this.$("[data-sel]").onchange = () => this.choose(this.$("[data-sel]").value === "" ? null : Number(this.$("[data-sel]").value));
    this.$("[data-new]").onclick = () => this.showForm(true);
    this.$("[data-cancel]").onclick = () => this.showForm(false);
    const drop = this.$("[data-drop]"), input = this.$("[data-file]");
    const pick = f => { this.file = f; drop.innerHTML = `<strong>${esc(f.name)}</strong><br><span>Click to choose a different image</span>`; };
    drop.onclick = () => input.click();
    input.onchange = () => input.files[0] && pick(input.files[0]);
    drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = e => { e.preventDefault(); drop.classList.remove("over"); e.dataTransfer.files[0] && pick(e.dataTransfer.files[0]); };
    this.$("[data-add]").onclick = () => this.add();
    this.$("[data-replace]").onclick = () => this.$("[data-rfile]").click();
    this.$("[data-rfile]").onchange = () => this.replace(this.$("[data-rfile]").files[0]);
    this.load();
  }

  msg(text, err = false) { const m = this.$("[data-msg]"); m.textContent = text; m.className = "msg" + (err ? " err" : ""); }

  async load() {
    try {
      const r = await api("/api/series");
      this.list = r.series;
      if (this.value === undefined) this.value = r.current; // a new video: last week's series
    } catch (e) { this.msg(e.message, true); }
    this.paint();
  }

  current() { return this.list.find(x => x.id === this.value) || null; }

  paint() {
    const sel = this.$("[data-sel]");
    sel.innerHTML = this.list.map(x => `<option value="${x.id}">${esc(x.name)}</option>`).join("")
      + `<option value="">${this.list.length ? "No series" : "No series yet"}</option>`;
    sel.value = this.value == null ? "" : String(this.value);
    const cur = this.current();
    this.$("[data-art]").innerHTML = cur && cur.cover
      ? `<img src="/media/series/${encodeURIComponent(cur.cover)}" alt="${esc(cur.name)} series cover">`
      : `<span>${this.list.length ? "No series cover for this sermon" : "Add your series cover image and it's used for the thumbnails"}</span>`;
    this.$("[data-replace]").hidden = !cur;
  }

  showForm(on) {
    this.$("[data-form]").hidden = !on;
    this.$("[data-acts]").hidden = on;
    if (on) this.$("[data-name]").focus();
    this.msg("");
  }

  async choose(sid) {
    const before = this.value;
    this.value = sid; this.paint(); this.msg("");
    try { if (this.onChange) await this.onChange(sid); }
    catch (e) { this.value = before; this.paint(); this.msg(e.message, true); }
  }

  sendImage(method, url, fields) {
    const fd = new FormData();
    Object.entries(fields).forEach(([k, val]) => fd.append(k, val));
    return api(url, { method, body: fd });
  }

  async add() {
    const name = this.$("[data-name]").value.trim();
    if (!name) return this.msg("Give the series a name.", true);
    if (!this.file) return this.msg("Choose the series cover image.", true);
    this.$("[data-add]").disabled = true; this.msg("Uploading…");
    try {
      const s = await this.sendImage("POST", "/api/series", { name, file: this.file });
      this.list.unshift(s);
      this.showForm(false);
      this.$("[data-name]").value = ""; this.file = null;
      this.$("[data-drop]").innerHTML = "Drop the series cover image here, or click to choose it";
      await this.choose(s.id);
      if (!this.$("[data-msg]").textContent) this.msg(`Added "${s.name}".`);
    } catch (e) { this.msg(e.message, true); }
    this.$("[data-add]").disabled = false;
  }

  async replace(file) {
    const cur = this.current();
    if (!file || !cur) return;
    this.msg("Uploading…");
    try {
      const s = await this.sendImage("PUT", `/api/series/${cur.id}/cover`, { file });
      Object.assign(cur, s);
      this.paint();
      this.msg(`New image saved for every sermon in "${cur.name}".`);
    } catch (e) { this.msg(e.message, true); }
    this.$("[data-rfile]").value = "";
  }
}

function stepsFor(v) {
  const list = v.mode === "sermon"
    ? [["downloading", "Download"], ["transcribing", "Transcribe"], ["selecting", "Find the sermon"], ["rendering", "Render"]]
    : [["downloading", "Download"], ["transcribing", "Transcribe"],
       ["selecting", v.mode === "highlights" ? "Choose highlights" : v.mode === "pack" ? "Choose the posts" : "Choose clips"],
       ["cutting", "Clean up cuts"], ["rendering", "Render"]];
  const cur = v.status === "waiting" ? "selecting" : v.status;
  const idx = list.findIndex(([k]) => k === cur);
  return `<ol class="steps">${list.map(([k, label], i) =>
    `<li class="${v.status === "ready" || (idx >= 0 && i < idx) ? "done" : i === idx ? "now" : ""}">${label}</li>`).join("")}</ol>`;
}

function drawStatus(v) {
  const el = $("#status");
  const logOpen = $("details.log", el)?.open;
  if (v.status === "ready" && !v.error) { el.innerHTML = ""; return; }
  if (v.status === "failed") {
    el.innerHTML = `<div class="card error">
      <h2>Stopped</h2><p>${esc(v.error || "Something went wrong.")}</p>
      <div class="row"><button class="primary" id="retry">Try again</button>
      <span class="muted small">Work already done (download, transcript) is kept.</span></div>
      <details class="log"${logOpen ? " open" : ""}><summary>Show details</summary><pre>${esc(v.log || "")}</pre></details></div>`;
    $("#retry").onclick = async () => {
      try { await api(`/api/videos/${v.id}/rerun`, { method: "POST", json: { mode: v.mode, reselect: false } }); }
      catch (e) { toast(e.message, true); }
    };
    return;
  }
  el.innerHTML = `<div class="card">
    <div class="row"><span class="pill ${pillClass(v.status)}">${esc(statusLabel(v))}</span>
    <span class="small muted">${esc(v.status === "waiting" ? "Waiting for you to paste the AI's reply below" : v.detail || "")}</span>
    <span class="spacer"></span>
    ${v.status === "queued" ? `<button id="cancel">Cancel</button>` : ""}</div>
    ${stepsFor(v)}${progressBar(v)}
    <p class="small muted">${v.status === "transcribing" ? "Transcribing takes about a third of the video's length. You can leave this page; it keeps going." : "You can leave this page; it keeps going."}</p>
    <details class="log"${logOpen ? " open" : ""}><summary>Show details</summary><pre>${esc(v.log || "")}</pre></details></div>`;
  const pre = $("details.log pre", el);
  if (pre) pre.scrollTop = pre.scrollHeight;
  $("#cancel")?.addEventListener("click", async () => {
    try { await api(`/api/videos/${v.id}/cancel`, { method: "POST" }); } catch (e) { toast(e.message, true); }
  });
}

function drawAsk(v, state) {
  const el = $("#ask");
  if (v.status !== "waiting" || !v.ask) { el.innerHTML = ""; state.askKey = null; return; }
  const key = `${v.ask.first}:${v.ask.prompt.length}:${v.ask.prompt.slice(0, 200)}`;
  if (state.askKey === key) return; // keep what the volunteer typed
  state.askKey = key;
  const first = v.ask.first;
  const what = v.mode === "sermon" ? "where the sermon starts and ends"
    : v.mode === "highlights" ? "which passages make the best highlights"
    : v.mode === "pack" ? "which posts to make from this sermon" : "which moments to clip";
  const ch = chatInfo(), name = aiName();
  const open = ch.url ? `<a href="${esc(ch.url)}" target="_blank" rel="noopener">${esc(ch.name)}</a>` : "your AI chat";
  el.innerHTML = `<div class="card ask">
    <h2>${first ? `Your turn: ask the AI ${what}` : `${esc(name[0].toUpperCase() + name.slice(1))} needs to fix a few things`}</h2>
    ${first ? `<p class="small muted">Using ${chatPicker()} &nbsp;Claude, ChatGPT and Gemini all work. Pick the one you have an account with.</p>` : ""}
    <ol>
      <li><button class="primary" id="copy">Copy the ${first ? "prompt" : "fix-up message"}</button> <span id="copied" class="small muted"></span></li>
      <li>${first
        ? `Open ${open}, paste it into a <strong>new chat</strong> and send. If it offers a model choice, a thinking or reasoning model gives the best picks.`
        : `Paste it into the <strong>same chat</strong> as before and send.`}</li>
      <li>When it finishes, click the copy button under its reply, then paste it here. (If the reply opens in a side panel such as Canvas, copy from there.)</li>
    </ol>
    <textarea id="reply" placeholder="Paste the AI's whole reply here"></textarea>
    <div class="row" style="margin-top:.6rem">
      <button class="primary" id="send">Send the reply</button>
      <button id="stop">Cancel</button>
      <span class="msg err" id="reply-err"></span>
    </div>
    <details class="log"${first ? "" : " open"}><summary>${first ? `Show the prompt (${Math.max(1, Math.round(v.ask.prompt.length / 1000))}k characters)` : "What needs fixing"}</summary><pre class="prompt">${esc(v.ask.prompt.slice(0, 6000))}${v.ask.prompt.length > 6000 ? "\n…" : ""}</pre></details>
  </div>`;
  $("#copy").onclick = async () => {
    const ok = await copyText(v.ask.prompt);
    $("#copied").textContent = ok ? `Copied. Now paste it into ${chatInfo().name}.` : "Couldn't copy; select the text below instead.";
  };
  wireChatPicker(el, () => { state.askKey = null; const r = $("#reply").value; drawAsk(v, state); $("#reply").value = r; });
  $("#send").onclick = async () => {
    const text = $("#reply").value;
    $("#reply-err").textContent = "";
    try {
      $("#send").disabled = true;
      await api(`/api/videos/${v.id}/reply`, { method: "POST", json: { text } });
      toast("Got it. Checking the reply…");
      el.innerHTML = ""; state.askKey = null;
    } catch (e) {
      $("#reply-err").textContent = e.message;
      $("#send").disabled = false;
    }
  };
  $("#stop").onclick = async () => {
    if (!confirm("Stop this video here? The download and transcript are kept, so you can try again later.")) return;
    try { await api(`/api/videos/${v.id}/cancel`, { method: "POST" }); } catch (e) { toast(e.message, true); }
  };
}

// ---------- clips ----------
function drawClips(v, state) {
  drawClipList($("#clips"), v, v.clips.filter(c => !c.kind || c.kind === "short"), state.clipCards, false);
  drawClipList($("#highlights"), v, v.clips.filter(c => c.kind === "highlight"), state.hlCards, true);
}

function drawClipList(el, v, clips, cards, wide) {
  const noun = wide ? "highlights" : "clips";
  if (!clips.length) { el.innerHTML = ""; cards.clear(); return; }
  if (!$(".section-head", el)) {
    el.innerHTML = `<div class="section-head"><h2>${wide ? "Highlights" : "Clips"}</h2><span class="muted small" data-sum></span><span class="spacer"></span>
      <button data-rerender-all title="Render every one that isn't rejected again, with the current brand kit">Re-render all ${noun}</button></div><div class="stack" data-list></div>`;
    $("[data-rerender-all]", el).onclick = async () => {
      if (!confirm(`Render every clip and highlight that isn't rejected again, with the current brand kit? Trims, titles and approvals are kept.`)) return;
      try { const r = await api(`/api/videos/${v.id}/rerender`, { method: "POST" }); toast(`${r.queued} queued to re-render.`); }
      catch (e) { toast(e.message, true); }
    };
  }
  const approved = clips.filter(c => c.status === "approved").length;
  const rejected = clips.filter(c => c.status === "rejected").length;
  $("[data-sum]", el).textContent = `${clips.length} ${clips.length === 1 ? noun.slice(0, -1) : noun} · ${approved} approved · ${rejected} rejected · `
    + (wide ? "Wide videos for YouTube and Facebook. Trim, retitle, then approve the ones to post." : "Trim, retitle, then approve the ones to post.");
  const list = $("[data-list]", el);
  const ids = new Set(clips.map(c => c.id));
  for (const [cid, card] of cards) if (!ids.has(cid)) { card.el.remove(); cards.delete(cid); }
  clips.forEach((c, k) => {
    let card = cards.get(c.id);
    if (!card) { card = new ClipCard(v, c); cards.set(c.id, card); }
    placeAt(list, card.el, k); // keeps order
    card.update(v, c);
  });
}

class ClipCard {
  constructor(v, c) {
    this.v = v; this.c = c; this.mode = "start"; this.words = null; this.dirty = {};
    this.wide = c.kind === "highlight" || c.kind === "pack_long";
    const el = this.el = document.createElement("article");
    el.className = "card clip" + (this.wide ? " wide" : "");
    el.innerHTML = `
      <div class="player"><video controls preload="metadata" playsinline></video><div class="overlay" hidden></div></div>
      <div>
        <div class="clip-top">
          <span class="num"></span><span class="small muted" data-time></span>
          <span class="pill" data-score></span><span class="pill" data-state></span>
        </div>
        <div class="two">
          <label class="field">${this.wide ? "Title <span class=\"muted\">(shown at the start)</span>" : "Hook title"}<input type="text" data-hook maxlength="80"></label>
          <label class="field">Emphasis words <span class="muted">(comma separated)</span><input type="text" data-emph></label>
        </div>
        <p class="reason" data-reason></p>
        <div class="trim">
          <div class="trim-head">
            <strong>Trim</strong>
            <span>Click a word to set the</span>
            <span class="seg"><button data-m="start" class="on">Start</button><button data-m="end">End</button></span>
            <span class="muted">or drag the handles.</span>
            <span data-len></span>
          </div>
          <div class="track"><div class="sel"></div><div class="handle" data-h="start"></div><div class="handle" data-h="end"></div></div>
          <div class="words"><span class="muted">Loading transcript…</span></div>
        </div>
        <div class="actions">
          <button class="approve" data-approve>✓ Approve</button>
          <button class="reject" data-reject>✕ Reject</button>
          <span class="spacer"></span>
          <button data-preview title="Play the trimmed range from the original video, before re-rendering">▶ Preview trim</button>
          <button data-reset hidden>Undo changes</button>
          <button class="primary" data-save disabled>Save</button>
        </div>
        <p class="msg" data-msg></p>
        <div data-cover></div>
      </div>`;
    this.cover = new CoverEditor($("[data-cover]", el), {
      title: this.wide ? "YouTube thumbnail" : "Cover", wide: this.wide,
      save: body => api(`/api/clips/${this.c.id}/cover`, { method: "PATCH", json: body }).then(c => c.cover),
      frameTime: () => { const vd = $("video", el); return vd.getAttribute("src") ? this.c.start + vd.currentTime : null; },
    });
    $$(".seg button", el).forEach(b => b.onclick = () => {
      this.mode = b.dataset.m;
      $$(".seg button", el).forEach(x => x.classList.toggle("on", x === b));
    });
    $("[data-hook]", el).oninput = () => this.markDirty();
    $("[data-emph]", el).oninput = () => this.markDirty();
    $("[data-approve]", el).onclick = () => this.setStatus(this.c.status === "approved" ? "pending" : "approved");
    $("[data-reject]", el).onclick = () => this.setStatus(this.c.status === "rejected" ? "pending" : "rejected");
    $("[data-save]", el).onclick = () => this.save();
    $("[data-reset]", el).onclick = () => this.reset();
    $("[data-preview]", el).onclick = () => this.preview();
    this.fillText();
    this.loadWords();
  }

  fillText() {
    $("[data-hook]", this.el).value = this.c.hook_title || "";
    $("[data-emph]", this.el).value = (this.c.emphasis_words || []).join(", ");
  }

  async loadWords() {
    try {
      this.words = await api(`/api/clips/${this.c.id}/words`);
      this.resetRange();
      this.drawWords();
      this.bindTrack();
    } catch (e) {
      $(".words", this.el).innerHTML = `<span class="msg err">${esc(e.message)}</span>`;
    }
  }

  resetRange() {
    const ws = this.words.words;
    let a = ws.findIndex(w => w.s >= this.c.start - 0.05);
    let b = -1;
    ws.forEach((w, i) => { if (w.e <= this.c.end + 0.05) b = i; });
    this.a0 = this.a = Math.max(0, a);
    this.b0 = this.b = Math.max(this.a, b);
  }

  drawWords() {
    const box = $(".words", this.el);
    box.innerHTML = this.words.words.map((w, i) =>
      `<span data-i="${i}" class="${w.music ? "music" : ""}" title="${fmt(w.s)}">${esc(w.w)}</span>`).join(" ");
    box.onclick = e => {
      const span = e.target.closest("span[data-i]");
      if (!span || span.classList.contains("music")) return;
      const i = Number(span.dataset.i);
      if (this.mode === "start") { this.a = i; if (this.b < i) this.b = i; this.setMode("end"); }
      else { this.b = i; if (this.a > i) this.a = i; }
      this.paintRange();
    };
    this.paintRange(true);
  }

  setMode(m) {
    this.mode = m;
    $$(".seg button", this.el).forEach(x => x.classList.toggle("on", x.dataset.m === m));
  }

  paintRange(scroll = false) {
    if (!this.words) return;
    const ws = this.words.words;
    $$(".words span[data-i]", this.el).forEach(s => {
      const i = Number(s.dataset.i);
      s.classList.toggle("in", i >= this.a && i <= this.b);
      s.classList.toggle("edge", i === this.a || i === this.b);
    });
    const { from, to } = this.words;
    const pct = t => `${(100 * (t - from) / (to - from)).toFixed(3)}%`;
    const track = $(".track", this.el);
    if (!track.dataset.music) {
      track.dataset.music = "1";
      track.insertAdjacentHTML("afterbegin", this.words.music.map(([s, e]) =>
        `<div class="music" style="left:${pct(Math.max(s, from))};width:calc(${pct(Math.min(e, to))} - ${pct(Math.max(s, from))})" title="Music"></div>`).join(""));
      const step = (to - from) > 200 ? 60 : 30;
      for (let t = Math.ceil(from / step) * step; t < to; t += step) track.insertAdjacentHTML("beforeend", `<span class="tick" style="left:${pct(t)}">${fmt(t)}</span>`);
    }
    const s = ws[this.a].s, e = ws[this.b].e;
    $(".sel", track).style.left = pct(s);
    $(".sel", track).style.width = `calc(${pct(e)} - ${pct(s)})`;
    $("[data-h=start]", track).style.left = pct(s);
    $("[data-h=end]", track).style.left = pct(e);
    const len = e - s;
    const changed = this.a !== this.a0 || this.b !== this.b0;
    const [lo, hi] = this.wide ? [INFO.hl_min, INFO.hl_max] : [INFO.clip_min, INFO.clip_max];
    const outside = len < lo || len > hi;
    $("[data-len]", this.el).innerHTML = `${fmt(s)}–${fmt(e)} · <strong>${fmt(len)}</strong>`
      + (changed ? ` <span class="dirty-note">(not saved)</span>` : "")
      + (outside ? ` <span class="muted">${this.wide ? `Highlights work best at ${lo / 60}–${hi / 60} minutes.` : `Reels and Shorts work best at ${lo}–${hi} s.`}</span>` : "");
    if (changed) this.dirty.range = true; else delete this.dirty.range;
    this.refreshButtons();
    if (scroll) {
      const first = $(".words span.edge", this.el);
      if (first) { const box = $(".words", this.el); box.scrollTop = first.offsetTop - box.offsetTop - 30; }
    }
  }

  bindTrack() {
    const track = $(".track", this.el);
    const ws = this.words.words;
    const timeAt = x => {
      const r = track.getBoundingClientRect();
      return this.words.from + Math.min(1, Math.max(0, (x - r.left) / r.width)) * (this.words.to - this.words.from);
    };
    const nearest = (t, key) => {
      let best = -1, bd = Infinity;
      ws.forEach((w, i) => { if (!w.music && Math.abs(w[key] - t) < bd) { bd = Math.abs(w[key] - t); best = i; } });
      return best;
    };
    $$(".handle", track).forEach(h => {
      h.onpointerdown = e => {
        e.preventDefault();
        h.setPointerCapture(e.pointerId);
        const which = h.dataset.h;
        h.onpointermove = ev => {
          const t = timeAt(ev.clientX);
          if (which === "start") { const i = nearest(t, "s"); if (i >= 0 && i <= this.b) this.a = i; }
          else { const i = nearest(t, "e"); if (i >= 0 && i >= this.a) this.b = i; }
          this.paintRange();
        };
        h.onpointerup = () => { h.onpointermove = null; h.onpointerup = null; };
      };
    });
  }

  markDirty() {
    const hook = $("[data-hook]", this.el).value.trim();
    const emph = $("[data-emph]", this.el).value.split(",").map(s => s.trim()).filter(Boolean);
    if (hook !== (this.c.hook_title || "")) this.dirty.hook = hook; else delete this.dirty.hook;
    if (emph.join("|") !== (this.c.emphasis_words || []).join("|")) this.dirty.emph = emph; else delete this.dirty.emph;
    this.refreshButtons();
  }

  refreshButtons() {
    const any = Object.keys(this.dirty).length > 0;
    const busy = ["queued", "rendering"].includes(this.c.render);
    const save = $("[data-save]", this.el);
    save.disabled = !any || (busy && this.dirty.range);
    save.textContent = this.dirty.range ? "Save & re-render" : "Save";
    $("[data-reset]", this.el).hidden = !any;
  }

  reset() {
    this.dirty = {};
    this.fillText();
    if (this.words) { this.a = this.a0; this.b = this.b0; this.paintRange(true); }
    this.refreshButtons();
    this.msg("");
  }

  msg(text, err = false) {
    const m = $("[data-msg]", this.el);
    m.textContent = text;
    m.className = "msg" + (err ? " err" : "");
  }

  async save() {
    const body = {};
    if ("hook" in this.dirty) body.hook_title = this.dirty.hook;
    if ("emph" in this.dirty) body.emphasis_words = this.dirty.emph;
    if (this.dirty.range) { body.start = this.words.words[this.a].s; body.end = this.words.words[this.b].e; }
    try {
      $("[data-save]", this.el).disabled = true;
      const c = await api(`/api/clips/${this.c.id}`, { method: "PATCH", json: body });
      this.dirty = {};
      this.update(this.v, c, true);
      this.msg(body.start !== undefined ? (this.wide ? "Saved. Re-rendering the highlight; this takes a few minutes." : "Saved. Re-rendering the clip; this takes about a minute.") : "Saved.");
    } catch (e) {
      this.msg(e.message, true);
      this.refreshButtons();
    }
  }

  async setStatus(status) {
    try {
      const c = await api(`/api/clips/${this.c.id}`, { method: "PATCH", json: { status } });
      this.update(this.v, c);
    } catch (e) { this.msg(e.message, true); }
  }

  preview() {
    if (!this.words) return;
    if (!this.v.source_file) {
      this.msg("The original video was deleted to save space, so there's nothing to preview. Save to re-render; it's downloaded again automatically.");
      return;
    }
    const s = this.words.words[this.a].s, e = this.words.words[this.b].e;
    const m = document.createElement("div");
    m.className = "modal";
    m.innerHTML = `<div class="box">
      <div class="row" style="margin-bottom:.6rem"><strong>Preview: ${fmt(s)}–${fmt(e)} of the original video</strong><span class="spacer"></span><button data-close>Close</button></div>
      <video controls autoplay src="${mediaUrl(this.v.folder, "", this.v.source_file, 0)}#t=${s.toFixed(2)},${e.toFixed(2)}"></video>
      <p class="small muted">Shown ${this.wide ? "" : "uncropped and "}without captions. Save to make the ${this.wide ? "highlight" : "vertical clip"}.</p></div>`;
    const close = () => { $("video", m).pause(); m.remove(); };
    m.onclick = ev => { if (ev.target === m || ev.target.matches("[data-close]")) close(); };
    document.body.appendChild(m);
  }

  update(v, c, force = false) {
    const prev = this.c;
    this.v = v;
    this.c = c;
    const el = this.el;
    el.classList.toggle("approved", c.status === "approved");
    el.classList.toggle("rejected", c.status === "rejected");
    $(".num", el).textContent = c.kind === "pack_reel" ? `Reel ${c.n}` : c.kind === "pack_long" ? "Long clip"
      : `${this.wide ? "Highlight" : "Clip"} ${c.n}`;
    $("[data-time]", el).textContent = `${fmt(c.start)}–${fmt(c.end)} in the video · ${fmt(c.end - c.start)}`;
    $("[data-score]", el).textContent = c.score ? `Score ${c.score}/10` : "";
    $("[data-score]", el).hidden = !c.score;
    const st = $("[data-state]", el);
    st.textContent = c.status === "approved" ? "Approved" : c.status === "rejected" ? "Rejected" : "Not reviewed";
    st.className = "pill " + (c.status === "pending" ? "" : c.status);
    $("[data-approve]", el).classList.toggle("on", c.status === "approved");
    $("[data-reject]", el).classList.toggle("on", c.status === "rejected");
    $("[data-reason]", el).textContent = c.reason ? `Why ${aiName()} picked it: ${c.reason}` : "";

    // Player and render state
    const video = $("video", el), ov = $(".overlay", el);
    if (c.render === "ready" && c.file) {
      const src = mediaUrl(v.folder, "clips", c.file, c.version);
      if (video.getAttribute("src") !== src) video.setAttribute("src", src);
      ov.hidden = true;
    } else {
      ov.hidden = false;
      ov.innerHTML = c.render === "failed"
        ? `<strong>Render failed</strong><span class="small">${esc(c.error || "")}</span><button data-rr>Try again</button>`
        : `<strong>${c.render === "rendering" ? "Rendering…" : "Waiting to render"}</strong><span class="small">${this.wide ? "A few minutes each" : "About a minute per clip"}</span>`;
      $("[data-rr]", ov)?.addEventListener("click", async () => {
        try { this.update(v, await api(`/api/clips/${c.id}/render`, { method: "POST" })); } catch (e) { toast(e.message, true); }
      });
      if (c.render !== "ready" && video.getAttribute("src")) { video.pause(); video.removeAttribute("src"); video.load(); }
    }
    if (prev && prev.version > 0 && prev.render !== "ready" && c.render === "ready" && prev.version !== c.version) this.msg("Re-rendered.");

    // Range moved on the server (after a save): re-anchor the trim.
    if (this.words && (force || Math.abs(prev.start - c.start) > 0.01 || Math.abs(prev.end - c.end) > 0.01)) {
      if (!this.dirty.range) { this.c = c; this.loadWords(); }
    }
    if (force) this.fillText();
    this.refreshButtons();
    this.cover.update(v, c.cover);
  }
}

// ---------- weekly content pack ----------
// Every post on one screen, in order: the full sermon, the reels, the quote, the carousel
// and the long clip. The reels and the long clip are clip cards; the quote and carousel
// are images with their text to edit; the full sermon is reviewed in its own section.
// Each post has its caption, Regenerate, and Approve or Reject. Export copies the approved ones.
const PACK_LABEL = { sermon: "Full sermon", quote: "Quote graphic", carousel: "Carousel", long: "YouTube long clip" };
function packLabel(a) { return a.startsWith("reel_") ? `Reel ${a.slice(5)}` : PACK_LABEL[a]; }

function packClip(v, asset) {
  if (asset === "long") return v.clips.find(c => c.kind === "pack_long");
  return v.clips.find(c => c.kind === "pack_reel" && c.n === Number(asset.slice(5)));
}
function packStatus(v, asset) {
  if (["quote", "carousel", "sermon"].includes(asset)) return (v.pack[asset] || {}).status || "pending";
  const c = packClip(v, asset);
  return c ? c.status : "missing";
}

function drawPack(v, state) {
  const el = $("#pack");
  if (!v.pack) { el.innerHTML = ""; state.pack = null; return; }
  if (!state.pack) state.pack = new PackView(el, v);
  state.pack.update(v);
}

class PackView {
  constructor(el, v) {
    this.el = el; this.v = v; this.items = new Map(); this.settings = null;
    el.innerHTML = `
      <div class="section-head"><h2>Weekly pack</h2><span class="muted small" data-sum></span><span class="spacer"></span>
        <button class="primary" data-export>Export approved posts</button></div>
      <div class="card pack-plan">
        <p class="small muted">The full sermon, the reels, a quote graphic, a carousel and a long clip, to post whenever suits. Exported files are numbered in this order.</p>
        <details data-closing><summary>Closing slide of the carousel</summary>
          <div class="two">
            <label class="field">Church name<input type="text" data-set="church"></label>
            <label class="field">Big words<input type="text" data-set="invite"></label>
            <label class="field">Service times<input type="text" data-set="times"></label>
            <label class="field">Website<input type="text" data-set="web"></label>
          </div>
          <div class="row"><button data-save-closing>Save and remake carousels</button><span class="msg" data-closing-msg></span></div>
        </details>
        <div data-export-result></div>
      </div>
      <div class="stack" data-items></div>`;
    $("[data-export]", el).onclick = () => this.export();
    $("[data-save-closing]", el).onclick = () => this.saveClosing();
    this.loadSettings();
  }

  async loadSettings() {
    try { this.settings = await api("/api/pack/settings"); } catch (e) { toast(e.message, true); return; }
    $$("[data-set]", this.el).forEach(i => (i.value = this.settings[i.dataset.set] || ""));
  }

  async saveClosing() {
    const body = {};
    $$("[data-set]", this.el).forEach(i => (body[i.dataset.set] = i.value));
    const msg = $("[data-closing-msg]", this.el);
    try {
      this.settings = await api("/api/pack/settings", { method: "PUT", json: body });
      msg.className = "msg"; msg.textContent = "Saved. The carousels are being remade.";
    } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  }

  async export() {
    const btn = $("[data-export]", this.el);
    btn.disabled = true;
    try {
      await api(`/api/videos/${this.v.id}/pack/export`, { method: "POST" });
      this.update(await api(`/api/videos/${this.v.id}`));
      toast("Exported.");
    } catch (e) { toast(e.message, true); }
    btn.disabled = false;
  }

  update(v) {
    this.v = v;
    const order = v.pack.order || [];
    const approved = order.filter(a => packStatus(v, a) === "approved").length;
    $("[data-sum]", this.el).textContent = `${approved} of ${order.length} approved · Every pick is a suggestion until you approve it. Only approved posts are exported.`;
    const ex = v.pack.export;
    $("[data-export-result]", this.el).innerHTML = ex ? `<p class="small">Last exported ${esc(ex.at.replace("T", " "))}: ${ex.files.length} files in
      <code>${esc(ex.folder)}</code> · <a href="/api/videos/${v.id}/pack/zip">Download as .zip</a>${ex.left_out.length ? ` · Left out (not approved): ${ex.left_out.map(a => esc(packLabel(a))).join(", ")}` : ""}</p>` : "";
    const list = $("[data-items]", this.el);
    for (const [asset, item] of this.items) if (!order.includes(asset)) { item.el.remove(); this.items.delete(asset); }
    order.forEach((asset, k) => {
      let item = this.items.get(asset);
      if (!item) { item = new PackItem(v, asset); this.items.set(asset, item); }
      placeAt(list, item.el, k);
      item.update(v, k + 1);
    });
  }
}

class PackItem {
  constructor(v, asset) {
    this.asset = asset; this.v = v; this.body = null; this.bodyKey = null;
    const el = this.el = document.createElement("section");
    el.className = "pack-item";
    el.innerHTML = `
      <div class="pack-head"><span class="pack-num"></span><div><h3 data-title></h3><span class="small muted" data-when></span></div>
        <span class="spacer"></span><span class="small muted" data-regen-note></span><button data-regen title="Ask the AI for a different pick for this post">↻ Regenerate</button></div>
      <div class="pack-caption">
        <label class="field">Post caption<textarea data-caption rows="3"></textarea></label>
        <div class="row"><button data-save-caption disabled>Save caption</button><button data-copy-caption>Copy</button><span class="msg" data-cap-msg></span></div>
      </div>
      <div data-body></div>`;
    const ta = $("[data-caption]", el);
    ta.oninput = () => { ta.dataset.dirty = "1"; $("[data-save-caption]", el).disabled = false; };
    $("[data-save-caption]", el).onclick = () => this.saveCaption();
    $("[data-copy-caption]", el).onclick = async () => { await copyText(ta.value); toast("Caption copied."); };
    $("[data-regen]", el).onclick = () => this.regenerate();
  }

  async saveCaption() {
    const ta = $("[data-caption]", this.el), msg = $("[data-cap-msg]", this.el);
    try {
      await api(`/api/videos/${this.v.id}/pack`, { method: "PATCH", json: { captions: { [this.asset]: ta.value } } });
      delete ta.dataset.dirty; $("[data-save-caption]", this.el).disabled = true;
      msg.className = "msg"; msg.textContent = "Saved.";
    } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  }

  async regenerate() {
    const what = packLabel(this.asset).replace(/ \d+$/, "").toLowerCase();
    if (!confirm(`Ask ${aiName()} for a different ${what}? This replaces the current one, its caption and its approval.`)) return;
    try { await api(`/api/videos/${this.v.id}/pack/regenerate`, { method: "POST", json: { asset: this.asset } }); toast(`Asking ${aiName()} for a new one…`); }
    catch (e) { toast(e.message, true); }
  }

  update(v, n) {
    this.v = v;
    const a = this.asset, el = this.el;
    $(".pack-num", el).textContent = n;
    $("[data-title]", el).textContent = packLabel(a);
    $("[data-when]", el).textContent = a === "sermon" ? "For YouTube, as its own video" : "";
    const st = packStatus(v, a);
    el.classList.toggle("approved", st === "approved");
    el.classList.toggle("rejected", st === "rejected");
    const busy = ACTIVE.has(v.status);
    const regenNow = busy && v.pack.regen === a;
    $("[data-regen]", el).disabled = busy;
    $("[data-regen-note]", el).textContent = regenNow ? "Choosing a new one…" : "";
    const ta = $("[data-caption]", el);
    if (!ta.dataset.dirty && document.activeElement !== ta) ta.value = (v.pack.captions || {})[a] || "";

    // The post itself.
    const box = $("[data-body]", el);
    if (a === "sermon") {  // reviewed in the Full sermon section; here it is approved for export
      $("[data-regen]", el).hidden = true;
      $(".pack-caption", el).hidden = true;
      if (!this.body) { this.body = new PackSermonCard(v); box.appendChild(this.body.el); }
      this.body.update(v);
      return;
    }
    if (a === "quote" || a === "carousel") {
      if (!this.body) { this.body = a === "quote" ? new QuoteCard(v) : new CarouselCard(v); box.appendChild(this.body.el); }
      this.body.update(v);
      return;
    }
    const c = packClip(v, a);
    const key = c ? c.id : null;
    if (key !== this.bodyKey) {
      box.innerHTML = "";
      this.body = c ? new ClipCard(v, c) : null;
      this.bodyKey = key;
      if (this.body) box.appendChild(this.body.el);
      else box.innerHTML = `<div class="card empty small">${regenNow ? "Choosing a new one…" : "No usable pick for this post. Use Regenerate to ask the AI for another."}</div>`;
    }
    if (this.body) this.body.update(v, c);
  }
}

class PackSermonCard {
  constructor(v) {
    this.v = v;
    const el = this.el = document.createElement("article");
    el.className = "card";
    el.innerHTML = `<div class="clip-top"><span class="pill" data-state></span><strong data-title></strong><span class="small muted" data-info></span></div>
      <p class="small muted">Watch it, trim the start and end, edit the YouTube title and description and make the thumbnail in the
        <a href="#" data-goto>Full sermon section below</a>.</p>
      <div class="actions"><button class="approve" data-approve>✓ Approve</button><button class="reject" data-reject>✕ Reject</button></div>`;
    $("[data-goto]", el).onclick = e => { e.preventDefault(); $("#sermon").scrollIntoView({ behavior: "smooth" }); };
    $("[data-approve]", el).onclick = () => this.setStatus("approved");
    $("[data-reject]", el).onclick = () => this.setStatus("rejected");
  }

  async setStatus(st) {
    const cur = packStatus(this.v, "sermon");
    try {
      this.update(await api(`/api/videos/${this.v.id}/pack`, { method: "PATCH", json: { sermon_status: cur === st ? "pending" : st } }));
    } catch (e) { toast(e.message, true); }
  }

  update(v) {
    this.v = v;
    const s = v.sermon || {}, el = this.el, st = packStatus(v, "sermon");
    const busy = ["queued", "rendering"].includes(s.render) || (!s.file && ACTIVE.has(v.status));
    $("[data-state]", el).textContent = busy ? "Rendering" : st === "approved" ? "Approved" : st === "rejected" ? "Rejected" : "Ready to review";
    $("[data-title]", el).textContent = s.title || "";
    $("[data-info]", el).textContent = s.start != null ? ` · ${fmt(s.end - s.start)} long` : "";
    $("[data-approve]", el).classList.toggle("on", st === "approved");
    $("[data-reject]", el).classList.toggle("on", st === "rejected");
    $("[data-approve]", el).disabled = !s.file;
  }
}

class GfxCard {
  constructor(v, asset) {
    this.v = v; this.asset = asset; this.dirty = false;
    const el = this.el = document.createElement("article");
    el.className = "card pack-gfx";
    el.innerHTML = `<div class="gfx-imgs" data-imgs></div>
      <div>
        <div class="clip-top"><span class="pill" data-state></span><span class="small muted" data-info></span></div>
        <div data-fields></div>
        <div class="actions">
          <button class="approve" data-approve>✓ Approve</button>
          <button class="reject" data-reject>✕ Reject</button>
          <span class="spacer"></span>
          <button data-reset hidden>Undo changes</button>
          <button class="primary" data-save disabled>Save and remake</button>
        </div>
        <p class="msg" data-msg></p>
      </div>`;
    $("[data-approve]", el).onclick = () => this.setStatus(this.g.status === "approved" ? "pending" : "approved");
    $("[data-reject]", el).onclick = () => this.setStatus(this.g.status === "rejected" ? "pending" : "rejected");
    $("[data-save]", el).onclick = () => this.save();
    $("[data-reset]", el).onclick = () => { this.dirty = false; this.fill(); this.refresh(); };
    $("[data-fields]", el).addEventListener("input", () => { this.dirty = true; this.refresh(); });
  }
  get g() { return this.v.pack[this.asset] || {}; }
  designHtml() {
    const list = (this.v.pack.designs || {})[this.asset] || [];
    return `<label class="field">Design <span class="muted">(new packs start with the last one picked)</span>
      <select data-design>${list.map(([k, n]) => `<option value="${k}">${esc(n)}</option>`).join("")}</select></label>`;
  }
  msg(text, err = false) { const m = $("[data-msg]", this.el); m.textContent = text; m.className = "msg" + (err ? " err" : ""); }
  refresh() { $("[data-save]", this.el).disabled = !this.dirty; $("[data-reset]", this.el).hidden = !this.dirty; }
  async setStatus(status) {
    try { this.update(await api(`/api/videos/${this.v.id}/pack`, { method: "PATCH", json: { [`${this.asset}_status`]: status } })); }
    catch (e) { this.msg(e.message, true); }
  }
  async save() {
    try {
      $("[data-save]", this.el).disabled = true;
      const v = await api(`/api/videos/${this.v.id}/pack`, { method: "PATCH", json: this.body() });
      this.dirty = false; this.update(v, true);
      this.msg("Saved. Making the new image…");
    } catch (e) { this.msg(e.message, true); this.refresh(); }
  }
  update(v, force = false) {
    const prev = this.g;
    this.v = v;
    const g = this.g, el = this.el;
    el.classList.toggle("approved", g.status === "approved");
    el.classList.toggle("rejected", g.status === "rejected");
    const st = $("[data-state]", el);
    st.textContent = g.status === "approved" ? "Approved" : g.status === "rejected" ? "Rejected" : "Not reviewed";
    st.className = "pill " + (g.status === "pending" ? "" : g.status || "");
    $("[data-approve]", el).classList.toggle("on", g.status === "approved");
    $("[data-reject]", el).classList.toggle("on", g.status === "rejected");
    const files = this.asset === "quote" ? (g.file ? [g.file] : []) : (g.files || []);
    const making = ["queued", "making"].includes(g.state);
    const key = `${g.version}:${files.join()}:${g.state}`;
    if (key !== this.imgKey) {
      this.imgKey = key;
      const imgs = $("[data-imgs]", el);
      imgs.style.minHeight = imgs.offsetHeight ? `${imgs.offsetHeight}px` : "";
      setTimeout(() => (imgs.style.minHeight = ""), 3000);  // by then the new images have loaded
      imgs.innerHTML = (files.length ? files.map((f, i) =>
        `<a href="${mediaUrl(v.folder, "pack", f, g.version)}" target="_blank" rel="noopener" title="Open full size"><img src="${mediaUrl(v.folder, "pack", f, g.version)}" alt="Slide ${i + 1}"></a>`).join("")
        : `<div class="gfx-empty"></div>`)
        + (making ? `<div class="gfx-note">Making the image…</div>` : g.state === "failed" ? `<div class="gfx-note err">${esc(g.error || "Couldn't make it.")}</div>` : "");
      if (prev.state && prev.state !== "ready" && g.state === "ready") this.msg("Image updated.");
    }
    if (force || (!this.dirty && !el.contains(document.activeElement))) this.fill();
    this.info();
    this.refresh();
  }
}

class QuoteCard extends GfxCard {
  constructor(v) {
    super(v, "quote");
    $("[data-fields]", this.el).innerHTML = this.designHtml() + `<label class="field">Quote <span class="muted">(the preacher's own words; at most 40)</span><textarea data-text rows="3"></textarea></label>`;
  }
  fill() { $("[data-text]", this.el).value = this.g.text || ""; $("[data-design]", this.el).value = this.g.design || "navy"; }
  body() { return { quote_text: $("[data-text]", this.el).value, quote_design: $("[data-design]", this.el).value }; }
  info() { $("[data-info]", this.el).textContent = this.g.at != null ? `Said at ${fmt(this.g.at)} in the video · 4:5 image` : "4:5 image"; }
}

class CarouselCard extends GfxCard {
  constructor(v) {
    super(v, "carousel");
    const f = $("[data-fields]", this.el);
    f.innerHTML = this.designHtml() + `<label class="field">Title slide<input type="text" data-title maxlength="80"></label>
      <div data-points class="points"></div>
      <button data-add>+ Add a point</button>`;
    $("[data-add]", f).onclick = () => {
      if ($$(".point", f).length >= 6) return toast("Six points at most.", true);
      $("[data-points]", f).insertAdjacentHTML("beforeend", this.pointHtml({ heading: "", one_line: "" }, $$(".point", f).length + 1));
      this.dirty = true; this.refresh();
    };
    f.addEventListener("click", e => {
      const rm = e.target.closest("[data-rm]");
      if (!rm) return;
      rm.closest(".point").remove();
      $$(".point .pnum", f).forEach((x, i) => (x.textContent = i + 1));
      this.dirty = true; this.refresh();
    });
  }
  pointHtml(p, n) {
    return `<div class="point"><span class="pnum">${n}</span>
      <input type="text" data-h placeholder="Point heading" value="${esc(p.heading)}" maxlength="70">
      <input type="text" data-l placeholder="One sentence that explains it" value="${esc(p.one_line)}" maxlength="200">
      <button data-rm title="Remove this point">✕</button></div>`;
  }
  fill() {
    $("[data-title]", this.el).value = this.g.title || "";
    $("[data-design]", this.el).value = this.g.design || "navy";
    $("[data-points]", this.el).innerHTML = (this.g.points || []).map((p, i) => this.pointHtml(p, i + 1)).join("");
  }
  body() {
    return { carousel_design: $("[data-design]", this.el).value, carousel_title: $("[data-title]", this.el).value,
      carousel_points: $$(".point", this.el).map(p => ({ heading: $("[data-h]", p).value, one_line: $("[data-l]", p).value })) };
  }
  info() { $("[data-info]", this.el).textContent = `${(this.g.points || []).length + 2} slides, 4:5 · title, one per point, then service times`; }
}

// ---------- full sermon ----------
function drawSermon(v, state) {
  const el = $("#sermon");
  const s = v.sermon;
  if (!s) { el.innerHTML = ""; state.sermonCard = null; return; }
  if (!state.sermonCard) state.sermonCard = new SermonCard(el, v);
  state.sermonCard.update(v);
}

class SermonCard {
  constructor(root, v) {
    this.v = v; this.s = v.sermon; this.edge = null; this.ns = null;
    root.innerHTML = `
      <div class="section-head"><h2>Full sermon</h2><span class="muted small">To post on YouTube as its own video.</span></div>
      <div class="card">
        <div class="sermon-grid">
          <div>
            <div class="sermon-player"><video controls preload="metadata"></video><div class="overlay" hidden></div></div>
            <p class="small muted" data-range></p>
            <div class="row small" data-dl></div>
          </div>
          <div>
            <label class="field">YouTube title<input type="text" data-title maxlength="100"></label>
            <label class="field">Description<textarea data-desc rows="6"></textarea></label>
            <div class="row"><button data-savetext disabled>Save title and description</button><button data-copy>Copy both</button><span class="msg" data-tmsg></span></div>
          </div>
        </div>
        <div data-warn></div>
        <h3 style="margin-top:1.2rem">Adjust where it starts and ends</h3>
        <p class="small muted">Click the first word of the sermon on the left and the last word on the right, then save. Crossed-out words are music.</p>
        <div class="edges">
          <div><strong class="small">Starts at <span data-sat></span></strong><div class="words" data-edge="start">Loading…</div></div>
          <div><strong class="small">Ends at <span data-eat></span></strong><div class="words" data-edge="end">Loading…</div></div>
        </div>
        <div class="actions"><span class="spacer"></span><button data-ereset hidden>Undo changes</button><button class="primary" data-esave disabled>Save & re-render</button></div>
        <p class="msg" data-emsg></p>
        <div data-thumb></div>
      </div>`;
    this.root = root;
    this.thumb = new CoverEditor($("[data-thumb]", root), {
      title: "YouTube thumbnail", wide: true,
      save: body => api(`/api/videos/${this.v.id}/thumb`, { method: "PATCH", json: body }),
      frameTime: () => { const vd = $("video", root); return vd.getAttribute("src") ? this.s.start + vd.currentTime : null; },
    });
    $("[data-title]", root).value = this.s.title || "";
    $("[data-desc]", root).value = this.s.description || "";
    const textChanged = () => {
      $("[data-savetext]", root).disabled = $("[data-title]", root).value === (this.s.title || "")
        && $("[data-desc]", root).value === (this.s.description || "");
    };
    $("[data-title]", root).oninput = textChanged;
    $("[data-desc]", root).oninput = textChanged;
    $("[data-savetext]", root).onclick = async () => {
      try {
        this.s = await api(`/api/videos/${this.v.id}/sermon`, { method: "PATCH", json: { title: $("[data-title]", root).value, description: $("[data-desc]", root).value } });
        $("[data-tmsg]", root).textContent = "Saved.";
        textChanged();
      } catch (e) { $("[data-tmsg]", root).textContent = e.message; }
    };
    $("[data-copy]", root).onclick = async () => {
      await copyText(`${$("[data-title]", root).value}\n\n${$("[data-desc]", root).value}`);
      toast("Title and description copied.");
    };
    $("[data-esave]", root).onclick = () => this.saveEdges();
    $("[data-ereset]", root).onclick = () => { this.ns = { ...this.n0 }; this.paintEdges(); };
    this.loadEdges();
  }

  async loadEdges() {
    try {
      this.edge = await api(`/api/videos/${this.v.id}/sermon/words`);
    } catch (e) { $("[data-emsg]", this.root).textContent = e.message; return; }
    const st = this.edge.start.words, en = this.edge.end.words;
    const a = st.findIndex(w => w.s >= this.s.start - 0.05);
    let b = -1; en.forEach((w, i) => { if (w.e <= this.s.end + 0.05) b = i; });
    this.n0 = { a: Math.max(0, a), b: Math.max(0, b) };
    this.ns = { ...this.n0 };
    for (const side of ["start", "end"]) {
      const box = $(`[data-edge=${side}]`, this.root);
      box.innerHTML = this.edge[side].words.map((w, i) =>
        `<span data-i="${i}" class="${w.music ? "music" : ""}" title="${fmt(w.s)}">${esc(w.w)}</span>`).join(" ");
      box.onclick = e => {
        const sp = e.target.closest("span[data-i]");
        if (!sp || sp.classList.contains("music")) return;
        this.ns[side === "start" ? "a" : "b"] = Number(sp.dataset.i);
        this.paintEdges();
      };
    }
    this.paintEdges(true);
  }

  paintEdges(scroll = false) {
    if (!this.edge) return;
    const { a, b } = this.ns;
    $$("[data-edge=start] span[data-i]", this.root).forEach(s => {
      const i = Number(s.dataset.i); s.classList.toggle("in", i >= a); s.classList.toggle("edge", i === a);
    });
    $$("[data-edge=end] span[data-i]", this.root).forEach(s => {
      const i = Number(s.dataset.i); s.classList.toggle("in", i <= b); s.classList.toggle("edge", i === b);
    });
    $("[data-sat]", this.root).textContent = fmt(this.edge.start.words[a]?.s);
    $("[data-eat]", this.root).textContent = fmt(this.edge.end.words[b]?.e);
    const changed = a !== this.n0.a || b !== this.n0.b;
    const busy = ["queued", "rendering"].includes(this.s.render);
    $("[data-esave]", this.root).disabled = !changed || busy;
    $("[data-ereset]", this.root).hidden = !changed;
    if (scroll) for (const side of ["start", "end"]) {
      const box = $(`[data-edge=${side}]`, this.root), edge = $("span.edge", box);
      if (edge) box.scrollTop = edge.offsetTop - box.offsetTop - 50;
    }
  }

  async saveEdges() {
    const start = this.edge.start.words[this.ns.a].s, end = this.edge.end.words[this.ns.b].e;
    try {
      $("[data-esave]", this.root).disabled = true;
      this.s = await api(`/api/videos/${this.v.id}/sermon`, { method: "PATCH", json: { start, end } });
      $("[data-emsg]", this.root).className = "msg";
      $("[data-emsg]", this.root).textContent = "Saved. Re-rendering the sermon; this takes several minutes.";
      this.update({ ...this.v, sermon: this.s });
      this.loadEdges();
    } catch (e) {
      $("[data-emsg]", this.root).className = "msg err";
      $("[data-emsg]", this.root).textContent = e.message;
      this.paintEdges();
    }
  }

  update(v) {
    const prev = this.s;
    this.v = v; this.s = v.sermon;
    const s = this.s, root = this.root;
    const video = $("video", root), ov = $(".overlay", root);
    const busy = ["queued", "rendering"].includes(s.render);
    if (!busy && s.file) {
      const src = mediaUrl(v.folder, "sermon", s.file, s.version);
      if (video.getAttribute("src") !== src) video.setAttribute("src", src);
      ov.hidden = true;
    } else {
      ov.hidden = false;
      ov.innerHTML = s.render === "failed" ? `<strong>Render failed</strong><span class="small">${esc(s.error || "")}</span>`
        : `<strong>Rendering the sermon…</strong><span class="small">This takes several minutes</span>`;
      if (busy && video.getAttribute("src")) { video.pause(); video.removeAttribute("src"); video.load(); }
    }
    if (s.render === "failed") { ov.hidden = false; }
    $("[data-range]", root).textContent = `${fmt(s.start)} to ${fmt(s.end)} of the service · ${fmt(s.end - s.start)} long`;
    if (s.file) {
      const stem = s.file.replace(/\.mp4$/, "");
      $("[data-dl]", root).innerHTML = ["mp4|Video", "srt|Captions (.srt)", "txt|Title & description (.txt)"].map(x => {
        const [ext, label] = x.split("|");
        return `<a class="btn" href="${mediaUrl(v.folder, "sermon", `${stem}.${ext}`, s.version)}" download>${label}</a>`;
      }).join("");
    }
    const warn = s.music_warning && s.music_warning.length ? s.music_warning : null;
    $("[data-warn]", root).innerHTML = warn
      ? `<div class="warn">Music was detected inside the sermon at ${warn.map(([a, b]) => `${fmt(a)}–${fmt(b)}`).join(", ")}. Listen to those spots before posting; song licenses don't cover re-posting.</div>` : "";
    if (prev && busy !== ["queued", "rendering"].includes(prev.render) && this.edge) this.paintEdges();
    if (v.thumb) this.thumb.update(v, v.thumb);
  }
}

// ---------- updates ----------
async function checkUpdate(force = false) {
  let u;
  try { u = await api(`/api/update${force ? "?force=1" : ""}`); } catch { return null; }  // older server or offline
  const bar = $("#update-bar");
  if (!bar) return u;
  if (!u.available) { bar.hidden = true; return u; }
  bar.hidden = false;
  bar.innerHTML = u.can_update
    ? `<span>Clipping Studio ${esc(u.latest)} is available (you have ${esc(u.current)}).</span>
       <button class="btn" id="update-go">Update now</button>`
    : `<span>Clipping Studio ${esc(u.latest)} is available. This copy wasn't installed with the installer: update it with <code>git pull</code>.</span>`;
  const go = $("#update-go");
  if (go) go.onclick = async () => {
    if (!confirm(`Update to ${u.latest}?\n\nClipping Studio closes, a window shows the update (a minute or two), ` +
                 "then it opens again. Anything in progress picks up where it left off.")) return;
    go.disabled = true;
    try {
      await api("/api/update", { method: "POST", json: { go: true } });
      bar.innerHTML = "<span>Updating… Leave the update window open. This page comes back by itself when it's done.</span>";
    } catch (e) {
      go.disabled = false;
      toast(e.message, true);
    }
  };
  return u;
}

// ---------- start ----------
(async () => {
  try {
    INFO = { ...INFO, ...await api("/api/info") };  // keep the defaults for anything an older server leaves out
    drawBadge();
    $("#foot").innerHTML = `Clipping Studio ${esc(INFO.version || "")} · <a href="#" id="check-update">Check for updates</a>` +
      ` · Your library: <code>${esc(INFO.media_dir)}</code>`;
    $("#check-update").onclick = async e => {
      e.preventDefault();
      const u = await checkUpdate(true);
      if (!u || !u.latest) toast("Couldn't reach GitHub to check. Try again later.", true);
      else if (!u.available) toast(`You have the newest version (${u.current}).`);
      else {  // the bar is at the top of the page: say so, and bring it into view
        toast(`Version ${u.latest} is available: see the bar at the top of the page.`);
        $("#update-bar").scrollIntoView({ behavior: "smooth", block: "start" });
      }
    };
    checkUpdate();
  } catch { /* the page still works */ }
  route();
  // After the server restarts with an update, reload so the page runs the new screens.
  // Waits while you're typing in a box, so nothing you're writing is lost.
  setInterval(async () => {
    try {
      const now = await api("/api/info");
      const typing = document.activeElement && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
      if (INFO && INFO.boot && now.boot !== INFO.boot && !typing) location.reload();
    } catch { /* server restarting; try again next time */ }
  }, 10000);
})();
