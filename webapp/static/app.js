/* One page, no build step. The server is the source of truth; this only draws it and
   sends button presses. Every setting is visible: a collapsed group still shows its
   current values on one line, and every setting and stage has an (i).
   Strings come from i18n.js through t(). */

const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const enc = encodeURIComponent;
let HELP = {};

async function api(path, opts = {}) {
  const r = await fetch(path, opts.body && !(opts.body instanceof FormData)
    ? { ...opts, headers: { "Content-Type": "application/json" }, body: JSON.stringify(opts.body) } : opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch (e) {}
    const err = new Error(typeof msg === "string" && STR.ru[msg] ? t(msg) : msg);
    err.code = msg;
    throw err;
  }
  return r.json();
}

/* ---------- interface language ---------- */
async function setLang(l) {
  LANG = l;
  try { localStorage.setItem("ui_lang", l); } catch (e) {}
  document.documentElement.lang = l;
  $("#uilang").value = l;
  $("#uil").title = t("ui_lang");
  $("#setl").textContent = t("settings");
  $("#n_tracks").textContent = t("tracks");
  $("#n_new").textContent = t("new_track");
  $("#queue").title = t("queue_title");
  try { HELP = await api(`/api/help?lang=${l}`); } catch (e) {}
}

/* ---------- help popovers ---------- */
const tip = text => `<button class="i" data-tip="${esc(text)}" type="button" aria-label="${LANG === "en" ? "Help" : "Подсказка"}">i</button>`;
const info = key => `<button class="i" data-help="${key}" type="button" aria-label="?">i</button>`;
document.addEventListener("click", e => {
  const pop = $("#pop");
  const b = e.target.closest(".i");
  if (!b) { pop.hidden = true; return; }
  e.preventDefault();
  pop.textContent = b.dataset.tip || HELP[b.dataset.help] || b.dataset.help;
  pop.hidden = false;
  const r = b.getBoundingClientRect();
  pop.style.left = Math.max(8, Math.min(r.left, innerWidth - 400)) + "px";
  pop.style.top = (r.bottom + 6) + "px";
});

/* ---------- progress ---------- */
const fmtDur = s => s >= 3600 ? `${Math.floor(s / 3600)}:${String(Math.floor(s % 3600 / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`
  : `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
// "phase 2 of 4: separation · ≈40% · ~3:10 left"; ≈ marks an estimate from earlier runs
function progressText(j) {
  const parts = [];
  if (j.phases && j.phases.length && j.phase_i >= 0)
    parts.push(t("phase_of", j.phase_i + 1, j.phases.length, t("ph_" + j.phases[j.phase_i])));
  if (j.progress != null && j.status === "running") parts.push(`${j.kind === "estimated" ? "≈" : ""}${j.progress}%`);
  if (j.status === "running") {
    if (j.eta > 0) parts.push(t("eta", fmtDur(j.eta)));
    else if (j.progress == null && j.started) parts.push(t("elapsed", fmtDur(Math.max(0, Math.round(Date.now() / 1000 - j.started)))));
  }
  return parts.join(" · ");
}

/* ---------- queue indicator ---------- */
const STATUS = s => t("s_" + s);
async function pollQueue() {
  try {
    const jobs = await api("/api/jobs");
    const run = jobs.find(j => j.status === "running");
    const waiting = jobs.filter(j => j.status === "queued").length;
    $("#queue").innerHTML = (run
      ? `<span class="st-running">● ${esc(t("tab_" + run.step))}</span> <span>${esc(run.base)}</span> · ${esc(progressText(run))}`
      : `<span>${t("gpu_free")}</span>`) + (waiting ? ` · ${t("queued_n", waiting)}` : "");
  } catch (e) { $("#queue").textContent = t("no_server"); }
}
setInterval(pollQueue, 2000);

/* ---------- routing ---------- */
const STAGES = ["audio", "sheet", "stems", "aligned", "verified", "subs", "built"];
const STAGE_TAB = { audio: "start", sheet: "sheet", stems: "separate", aligned: "align",
  verified: "timing", subs: "subs", built: "outputs" };
const chips = (st, base) => STAGES.map(k => base
  ? `<a class="chip click ${st[k] ? "on" : ""}" href="#/t/${enc(base)}/${STAGE_TAB[k]}">${t("st_" + k)}</a>`
  : `<span class="chip ${st[k] ? "on" : ""}">${t("st_" + k)}</span>`).join("");

async function route() {
  const h = location.hash.slice(1) || "/";
  const v = $("#view");
  document.querySelectorAll(".nav a").forEach(a => a.classList.toggle("on", a.dataset.nav === h));
  $("#setl").classList.toggle("on", h === "/settings");
  scrollTo(0, 0);
  try {
    if (h === "/") await viewTracks(v);
    else if (h === "/new") await viewNew(v);
    else if (h === "/settings") await viewSettings(v);
    else if (h.startsWith("/t/")) {
      const [, , base, tab] = h.split("/");
      await viewTrack(v, decodeURIComponent(base), tab || "start");
    }
  } catch (e) {
    // any failed screen keeps a way out: back to the list or a new track
    const missing = e.code === "no_track";
    const name = missing ? decodeURIComponent(h.split("/")[2] || "") : "";
    v.innerHTML = `<div class="panel" style="max-width:640px;margin:40px auto">
      <h2>${missing ? t("track_gone_title") : t("error_title")}</h2>
      <p class="${missing ? "muted" : "bad"}">${missing ? esc(t("track_gone", name)) : esc(e.message)}</p>
      <div class="row"><a class="btn" href="#/">${t("to_tracks")}</a>
        <a class="btn" href="#/new" style="background:var(--accent);border-color:var(--accent);color:#fff">${t("new_track")}</a></div></div>`;
  }
}
addEventListener("hashchange", route);

/* ---------- tracks ---------- */
async function viewTracks(v) {
  const rows = await api("/api/tracks");
  v.innerHTML = `
    <div class="row"><h1 class="grow">${t("tracks")}</h1>
      <input id="q" placeholder="${t("search")}" style="width:280px">
      <select id="sort"><option value="upd">${t("sort_upd")}</option><option value="az">${t("sort_az")}</option></select>
      <a class="btn" href="#/new" style="background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600">${t("new_track")}</a></div>
    <p class="muted">${t("tracks_hint")}</p>
    <div class="tracks" id="list"></div>`;
  const draw = () => {
    const q = $("#q").value.toLowerCase();
    const list = rows.filter(r => r.base.toLowerCase().includes(q));
    list.sort($("#sort").value === "az" ? (a, b) => a.base.localeCompare(b.base) : (a, b) => b.updated - a.updated);
    $("#list").innerHTML = list.map(r => `
      <a class="track" href="#/t/${enc(r.base)}">
        <div><b>${esc(r.base)}</b><div class="muted" style="font-size:12px">${esc(r.style || t("no_style"))}</div></div>
        <div class="row"><div class="chips">${chips(r.stages)}<span class="chip ${r.stages.verified ? "on" : ""}">${t("tab_timing")}: ${r.manual ? r.manual.pct : 0}%</span></div>
          <button class="small" type="button" data-folder="${esc(r.base)}" title="${t("open_folder")}">📂</button></div>
      </a>`).join("") || `<p class="muted">${t("nothing_found")}</p>`;
    $("#list").querySelectorAll("[data-folder]").forEach(b => b.onclick = e => {
      e.preventDefault(); e.stopPropagation();
      openFolder(b.dataset.folder);
    });
  };
  $("#q").oninput = draw; $("#sort").onchange = draw; draw();
}

/* ---------- lyrics auto-fix (new track and lyrics tab) ---------- */
function caseLine(line, mode) {
  if (mode === "upper") return line.toUpperCase();
  if (mode === "lower") return line.toLowerCase();
  if (mode === "sentence") return line.toLowerCase().replace(/\p{L}/u, c => c.toUpperCase());
  if (mode === "title") return line.toLowerCase().replace(/(^|[\s(«"-])(\p{L})/gu, (m, a, c) => a + c.toUpperCase());
  return line;
}
// keep letters, digits, spaces, apostrophes and the three marks asked to keep
const cleanSymbols = l => l.replace(/[^\p{L}\p{N}\s\-,.'’]/gu, "").replace(/ {2,}/g, " ").trim();
// punctuation out, but an in-word hyphen is a word boundary, not punctuation
const cleanPunct = l => l.replace(/(\p{L})-(?=\p{L})/gu, "$1\u0000").replace(/[\p{P}\p{S}]/gu, "")
  .replace(/\u0000/g, "-").replace(/ {2,}/g, " ").trim();

function autoEditBox(textarea, host) {
  host.innerHTML = `
    <div class="row" style="margin:6px 0">
      <span class="muted">${t("autoedit")}</span>${info("f.autoedit")}
      <select data-k="case"><option value="">${t("case_keep")}</option><option value="upper">${t("case_upper")}</option>
        <option value="lower">${t("case_lower")}</option><option value="sentence">${t("case_sentence")}</option>
        <option value="title">${t("case_title")}</option></select>
      <label class="row"><input type="checkbox" data-k="sym"> ${t("clean_sym")}</label>
      <label class="row"><input type="checkbox" data-k="punct"> ${t("clean_punct")}</label>
      <button class="small" data-k="preview" type="button">${t("show_diff")}</button>
    </div><div class="diff" hidden></div>`;
  const diff = $(".diff", host);
  const transform = () => textarea.value.split("\n").map(l => {
    if (!l.trim()) return l;
    let x = l;
    if ($("[data-k=sym]", host).checked) x = cleanSymbols(x);
    if ($("[data-k=punct]", host).checked) x = cleanPunct(x);
    return caseLine(x, $("[data-k=case]", host).value);
  });
  $("[data-k=preview]", host).onclick = () => {
    const before = textarea.value.split("\n"), after = transform();
    const changed = before.map((b, i) => [b, after[i]]).filter(([b, a]) => b !== a);
    diff.hidden = false;
    diff.innerHTML = changed.length
      ? `<div class="row" style="margin-bottom:6px"><b>${t("n_changed", changed.length)}</b><button class="small primary" type="button" data-k="apply">${t("apply")}</button></div>` +
        changed.slice(0, 200).map(([b, a]) => `<div class="del">− ${esc(b)}</div><div class="add">+ ${esc(a)}</div>`).join("")
      : `<span class="muted">${t("no_change")}</span>`;
    const ap = $("[data-k=apply]", diff);
    if (ap) ap.onclick = () => { textarea.value = after.join("\n"); diff.hidden = true; textarea.dispatchEvent(new Event("input")); };
  };
}

/* LRCLIB hits: "text" fills the lyrics; "timing" (synced hits only) hands the LRC to
   onTimings, which either remembers it for the new track or runs it on this one */
async function combinedLyricsSearch(artist, title, host, onPick) {
  const token = {}; host._searchToken = token;
  const sources = [["USDB", "/api/usdb/search"], ["LRCLIB", "/api/lyrics/search"], ["LyricDown", "/api/lyricdown/search"]];
  const state = Object.fromEntries(sources.map(([name]) => [name, { pending: true, rows: [] }]));
  const draw = () => {
    if (host._searchToken !== token) return;
    const rows = sources.flatMap(([source]) => state[source].rows.map(row => ({...row, source})));
    host.innerHTML = `<div class="row provider-status">${sources.map(([source]) => `<span class="${state[source].error ? "warn" : "muted"}" title="${esc(state[source].error || "")}">${source}: ${state[source].pending ? "…" : state[source].error ? esc(state[source].error) : state[source].rows.length}</span>`).join("")}</div>${rows.length ? `<div class="result-scroll"><table class="aud"><tr><th>${t("a_source")}</th><th>${t("a_title")}</th><th>${t("tab_timing")}</th><th></th></tr>${rows.map((row, i) => `<tr><td>${row.source}</td><td><b>${esc(row.artist)} — ${esc(row.title)}</b><div class="muted">${esc(row.album || row.edition || "")}${row.duration ? " · " + mmss(row.duration) : ""}</div></td><td>${row.source === "USDB" ? t("lyrics_syllables") : row.synced ? t("lyrics_lines") : row.source === "LyricDown" ? t("lyrics_text_lrc") : t("take_text")}</td><td><button class="small" type="button" data-lyrics="${i}">${t("take_text")}</button>${row.source === "USDB" || row.source === "LyricDown" || row.synced ? ` <button type="button" class="small primary" data-lyrics-timed="${i}">${t("take_timing")}</button>` : ""}</td></tr>`).join("")}</table></div>` : ""}`;
    const choose = (button, timed) => async () => {
      button.disabled = true;
      try {
        let row = rows[button.dataset[ timed ? "lyricsTimed" : "lyrics"]];
        if (row.source === "LyricDown") row = { ...row, ...await api(`/api/lyricdown/lyrics?path=${enc(row.path)}`) };
        if (row.source === "USDB") row = { ...row, ...await api(`/api/usdb/${row.id}/lyrics`) };
        await onPick(row, timed);
      } catch (error) { button.textContent = error.message; }
      finally { button.disabled = false; }
    };
    host.querySelectorAll('[data-lyrics]').forEach(button => button.onclick = choose(button, false));
    host.querySelectorAll('[data-lyrics-timed]').forEach(button => button.onclick = choose(button, true));
  };
  draw();
  await Promise.allSettled(sources.map(async ([source, path]) => {
    try { state[source].rows = await api(`${path}?artist=${enc(artist)}&title=${enc(title)}`); }
    catch (error) { state[source].error = error.code === "usdb_no_login" ? t("usdb_need_login") : error.message; }
    finally { state[source].pending = false; draw(); }
  }));
}

/* ---------- new track ---------- */
const LANGS = [["", "lang_none"], ["en", "английский|English"], ["ru", "русский|Russian"], ["uk", "украинский|Ukrainian"],
  ["be", "белорусский|Belarusian"], ["mk", "македонский|Macedonian"], ["sr", "сербский|Serbian"], ["bg", "болгарский|Bulgarian"],
  ["pl", "польский|Polish"], ["cs", "чешский|Czech"], ["de", "немецкий|German"], ["fr", "французский|French"],
  ["es", "испанский|Spanish"], ["it", "итальянский|Italian"]];
const langName = n => n.includes("|") ? n.split("|")[LANG === "en" ? 1 : 0] : t(n);
const langOptions = sel => LANGS.map(([c, n]) => `<option value="${c}" ${c === sel ? "selected" : ""}>${langName(n)}${c ? " (" + c + ")" : ""}</option>`).join("");

/* USDB: search, then a small form per hit. attachBase = add to an existing track folder */
/* Artist suggestion, as in a shell or a browser address bar: the rest of the name shows
   grey inside the field and → at the end of the text takes it. Names come from the tracks
   already made, most tracks first; an empty field suggests DEFAULT_ARTIST. */
const DEFAULT_ARTIST = "Marilyn Manson";
let ARTISTS = null;
function artistSuggest(input) {
  const wrap = document.createElement("span"), ghost = document.createElement("span");
  wrap.className = "ghost-wrap"; ghost.className = "ghost"; ghost.setAttribute("aria-hidden", "true");
  input.replaceWith(wrap);
  wrap.append(input, ghost);
  input.removeAttribute("placeholder");
  input.autocomplete = "off";
  let names = [], hint = "";
  const draw = () => {
    const v = input.value, low = v.toLowerCase();
    hint = !v ? DEFAULT_ARTIST : names.find(n => n.length > v.length && n.toLowerCase().startsWith(low)) || "";
    ghost.innerHTML = hint && !input.scrollLeft ? `<span class="typed">${esc(v)}</span>${esc(hint.slice(v.length))}` : "";
  };
  // values set from code (search, album, USDB) redraw too, not only typing
  const own = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
  Object.defineProperty(input, "value", { get() { return own.get.call(this); }, set(x) { own.set.call(this, x); draw(); } });
  input.addEventListener("input", draw);
  input.addEventListener("keydown", e => {
    const end = input.value.length;
    if (e.key !== "ArrowRight" || !hint || input.selectionStart !== end || input.selectionEnd !== end) return;
    e.preventDefault();
    input.value = hint;
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  ARTISTS = ARTISTS || api("/api/artists").catch(() => []);
  ARTISTS.then(list => { names = list; draw(); });
  draw();
}

/* Album rip, CUE first: the .cue is read here in the browser, so the track list is there
   at once and nothing is uploaded yet. The album audio can be picked with it or after it.
   Only when the track is actually taken (create / use) does the album go to the server
   (albums/, tools/cue_track.py cuts it there); an album sent once stays in the list.
   onPick({track, t, a, resolve}) - resolve() uploads if needed and returns the album id.
   The parsing mirrors tools/cue_track.py, which stays the authority for the cut. */
function decodeCue(buf) {
  try { return new TextDecoder("utf-8", { fatal: true }).decode(buf).replace(/^﻿/, ""); } catch (e) {}
  const text = new TextDecoder("windows-1251").decode(buf);
  // 1252 accents read as 1251 turn into Cyrillic inside Latin words ("Beyoncй")
  return /[A-Za-z][А-Яа-яЁё]|[А-Яа-яЁё][A-Za-z]/.test(text) ? new TextDecoder("windows-1252").decode(buf) : text;
}

function parseCue(text) {
  const al = { performer: "", title: "", tracks: [] };
  let file = null, tr = null;
  const unq = s => {
    s = s.trim();
    if (s[0] !== '"') return s.split(/\s+/)[0] || "";
    const e = s.indexOf('"', 1);
    return e > 0 ? s.slice(1, e) : s.slice(1);
  };
  for (const line of text.split(/\r?\n/)) {
    const m = line.trim().match(/^(\S+)\s*(.*)$/);
    if (!m) continue;
    const key = m[1].toUpperCase(), rest = m[2];
    if (key === "FILE") file = rest.trim()[0] === '"' ? unq(rest) : rest.trim().replace(/\s+\S+$/, "");
    else if (key === "TRACK") al.tracks.push(tr = { n: parseInt(rest), title: "", performer: "", file, start: null, end: null, audio: /AUDIO/i.test(rest) });
    else if (key === "TITLE" || key === "PERFORMER") (tr || al)[key.toLowerCase()] = unq(rest);
    else if (key === "INDEX" && tr) {
      const [num, at] = rest.trim().split(/\s+/);
      if (+num === 1 && at) { const [mm, ss, ff] = at.split(":").map(Number); tr.start = mm * 60 + ss + ff / 75; }
    }
  }
  al.tracks = al.tracks.filter(x => x.audio && x.start != null);
  al.tracks.forEach((x, i) => {
    const nx = al.tracks[i + 1];
    x.end = nx && nx.file === x.file ? nx.start : null;
    x.performer = x.performer || al.performer;
    x.title = x.title || `Track ${String(x.n).padStart(2, "0")}`;
  });
  return al;
}

const AUDIO_EXT = /\.(flac|wav|ape|wv|tta|m4a|alac|mp3|ogg|opus|aiff?)$/i;
// same loose matching as cue_track.py: exact, any case, same stem, the only audio file
function cueAudio(name, files, single) {
  const all = [...files.keys()], stem = s => s.replace(/\.[^.]*$/, "").toLowerCase();
  return all.find(n => n === name) || all.find(n => n.toLowerCase() === (name || "").toLowerCase())
    || all.find(n => AUDIO_EXT.test(n) && stem(n) === stem(name || ""))
    || (single && all.filter(n => AUDIO_EXT.test(n)).length === 1 ? all.find(n => AUDIO_EXT.test(n)) : null);
}

const fileSeconds = file => new Promise(ok => {
  const a = new Audio(), url = URL.createObjectURL(file);
  const done = v => { URL.revokeObjectURL(url); ok(v); };
  a.preload = "metadata";
  a.onloadedmetadata = () => done(isFinite(a.duration) ? a.duration : null);
  a.onerror = () => done(null);
  a.src = url;
});

async function albumPicker(host, onPick) {
  host.innerHTML = `<div class="row">
      <label class="btn small">${t("album_choose")}<input type="file" multiple accept=".cue,.flac,.wav,.ape,.wv,.tta,.m4a,audio/*" data-files hidden></label>${info("f.album")}
      <select data-alb hidden></select>
      <button class="small" type="button" data-del hidden title="${t("album_delete")}">🗑</button>
      <span data-am></span></div>
    <div data-tr hidden style="margin-top:6px"><select data-trk></select></div>`;
  const sel = $("[data-alb]", host), trk = $("[data-trk]", host), msg = $("[data-am]", host);
  const files = new Map();      // picked on this computer, by name
  let local = null;             // the CUE read here: {performer, title, tracks, id?}
  let albums = [];              // already on the server
  const current = () => sel.value === "local" ? local : albums.find(x => x.id === sel.value);
  const missing = () => !local ? [] : [...new Set(local.tracks.map(x => x.file))]
    .filter(n => !cueAudio(n, files, new Set(local.tracks.map(x => x.file)).size === 1));
  const label = a => `${a.performer || "?"} — ${a.title || "?"} (${t("tracks_n", a.tracks.length)}${a.size_mb != null ? `, ${a.size_mb} MB` : ""})`;
  const fill = keep => {
    const opts = (local ? [`<option value="local">📄 ${esc(label(local))}</option>`] : [])
      .concat(albums.map(a => `<option value="${a.id}">${esc(label(a))}</option>`));
    sel.innerHTML = `<option value="">${t(opts.length ? "album_staged" : "album_none")}</option>` + opts.join("");
    sel.hidden = !opts.length;
    sel.value = keep || "";
    show();
  };
  const show = () => {
    const a = current(), keep = trk.value;
    $("[data-del]", host).hidden = !a || a === local;
    $("[data-tr]", host).hidden = !a;
    const miss = a === local ? missing() : [];
    msg.innerHTML = miss.length ? ` <span class="warn">${esc(t("album_need_audio", miss.join(", ")))}</span>` : "";
    if (!a) return;
    trk.innerHTML = `<option value="">${t("album_pick_track")}</option>` + a.tracks.map(x =>
      `<option value="${x.n}">${String(x.n).padStart(2, "0")}. ${esc(x.title)}${x.performer !== a.performer ? " — " + esc(x.performer) : ""}${x.end != null ? ` (${mmss(x.end - x.start)})` : ""}</option>`).join("");
    trk.value = keep;
  };
  const resolve = async a => {
    if (a.id) return a.id;
    const miss = missing();
    if (miss.length) throw new Error(t("album_need_audio", miss.join(", ")));
    const fd = new FormData(), single = new Set(a.tracks.map(x => x.file)).size === 1;
    fd.append("files", files.get(a.cue));
    for (const n of new Set(a.tracks.map(x => cueAudio(x.file, files, single)))) fd.append("files", files.get(n));
    msg.textContent = " " + t("album_sending");
    const res = await api("/api/albums", { method: "POST", body: fd });
    msg.textContent = "";
    a.id = res.id;
    return res.id;
  };
  sel.onchange = () => { trk.value = ""; show(); };
  trk.onchange = () => {
    const a = current(), x = a && a.tracks.find(x => String(x.n) === trk.value);
    if (x) onPick({ track: x.n, t: x, a, resolve: () => resolve(a) });
  };
  $("[data-files]", host).onchange = async e => {
    const picked = [...e.target.files];
    e.target.value = "";
    picked.forEach(f => files.set(f.name, f));
    const cue = picked.find(f => /\.cue$/i.test(f.name));
    if (cue) {
      const al = parseCue(decodeCue(await cue.arrayBuffer()));
      if (!al.tracks.length) { msg.innerHTML = ` <span class="bad">${t("album_bad_cue")}</span>`; return; }
      local = { ...al, cue: cue.name };
      fill("local");
    } else if (!local) { msg.innerHTML = ` <span class="bad">${t("album_need_cue")}</span>`; return; }
    else { local.id = null; show(); }
    // the last track of each file ends where the file does: ask the audio itself
    const single = new Set(local.tracks.map(x => x.file)).size === 1;
    for (const x of local.tracks.filter(x => x.end == null)) {
      const f = files.get(cueAudio(x.file, files, single));
      if (f) x.end = await fileSeconds(f);
    }
    if (sel.value === "local") show();
  };
  $("[data-del]", host).onclick = async () => {
    const a = current();
    if (!a || a === local || !confirm(t("album_delete_q", label(a)))) return;
    await api(`/api/albums/${a.id}`, { method: "DELETE" });
    albums = albums.filter(x => x.id !== a.id);
    fill();
  };
  try { albums = await api("/api/albums"); } catch (e) {}
  fill();
}

function usdbTakeForm(r, host, attachBase) {
  host.innerHTML = `<form class="panel" style="margin-top:8px">
    <h2>${t("usdb_take_title", r.id)} ${info("step.usdb")}</h2>
    <div class="fields">
      ${field(t("audio_from"), "f.usdb_audio", `<span class="row">
        <label class="row"><input type="radio" name="src" value="link" checked> ${t("audio_link")}</label>
        <label class="row"><input type="radio" name="src" value="upload"> ${t("audio_upload")}</label>
        <label class="row"><input type="radio" name="src" value="apple"> ${t("apple_title")}</label>
        <label class="row"><input type="radio" name="src" value="album"> ${t("audio_album")}</label>
        <input type="file" name="audio" accept="audio/*,video/*" hidden></span>`)}
      ${field(t("language"), "f.language", `<select name="language">${langOptions(USDB_LANG[(r.language || "").toLowerCase()] || "")}</select>`)}
    </div>
    <div data-apple hidden style="margin-bottom:10px"></div>
    <div data-album hidden style="margin-bottom:10px"></div>
    <div class="row"><button class="primary">${t("create_usdb")}</button><span data-msg></span></div></form>`;
  const f = $("form", host);
  let pick = null, apple = null;
  f.querySelectorAll("[name=src]").forEach(x => x.onchange = () => {
    f.audio.hidden = f.src.value !== "upload";
    const appleBox = $('[data-apple]', f);
    appleBox.hidden = f.src.value !== "apple";
    if (!appleBox.hidden && !appleBox.innerHTML) applePicker(appleBox, row => { apple = row; $('[data-msg]', f).textContent = row.artist + " — " + row.title; }, `${r.artist} ${r.title}`);
    const box = $("[data-album]", f);
    box.hidden = f.src.value !== "album";
    if (!box.hidden && !box.innerHTML) albumPicker(box, p => { pick = p; });
  });
  const send = async attach => {
    const fd = new FormData();
    fd.append("song_id", r.id);
    fd.append("artist", attachBase ? attachBase.split(" - ")[0] : r.artist);
    fd.append("title", attachBase ? attachBase.split(" - ").slice(1).join(" - ") : r.title);
    fd.append("language", f.language.value);
    if (attach) fd.append("attach", "1");
    if (f.src.value === "apple") {
      if (!apple) { $('[data-msg]', f).textContent = t("apple_choose"); return; }
      fd.append("library_id", apple.id);
    }
    if (f.src.value === "upload" && f.audio.files[0]) fd.append("audio", f.audio.files[0]);
    if (f.src.value === "album") {
      if (!pick) { $("[data-msg]", f).innerHTML = `<span class="bad">${t("album_pick_track")}</span>`; return; }
    }
    $("[data-msg]", f).textContent = t("uploading");
    try {
      if (f.src.value === "album") { fd.append("album", await pick.resolve()); fd.append("album_track", pick.track); }
      const res = await api("/api/usdb/create", { method: "POST", body: fd });
      selJob = res.job;
      location.hash = `#/t/${enc(res.base)}/timing`;
    } catch (e) {
      if (String(e.code).startsWith("exists:")) {
        const b = e.code.slice(7);
        $("[data-msg]", f).innerHTML = `<span class="warn">${esc(t("exists_attach", b))}</span> <button class="small" type="button" data-att>${t("attach")}</button>`;
        $("[data-att]", f).onclick = () => send(true);
      } else $("[data-msg]", f).innerHTML = `<span class="bad">${esc(e.message)}</span>`;
    }
  };
  f.onsubmit = e => { e.preventDefault(); send(!!attachBase); };
}
const USDB_LANG = { english: "en", englisch: "en", russian: "ru", russisch: "ru", german: "de", deutsch: "de",
  french: "fr", spanish: "es", italian: "it", polish: "pl", czech: "cs", ukrainian: "uk", serbian: "sr",
  bulgarian: "bg", macedonian: "mk" };

/* Audio and cover search, shared by the new-track page and the track's start screen */
const mmss = d => d ? `${Math.floor(d / 60)}:${String(Math.round(d % 60)).padStart(2, "0")}` : "?";
/* Audio candidates with what is known before download. expect = a Promise of the length
   (seconds) of the version the timing is for, from LRCLIB; it only feeds the Δ column */
async function applePicker(host, onPick, initial = "", replace = false) {
  host.innerHTML = `<div class="row apple-tools"><input data-apple-query placeholder="${t("apple_query")}" value="${esc(initial)}"><button type="button" data-apple-refresh>${t("itunes_update")}</button><details><summary>iTunes <span data-store-code></span></summary><label>${t("itunes_country")} <input data-apple-country maxlength="2" placeholder="KZ" size="2"></label></details><span data-apple-status class="muted"></span></div><div class="result-scroll" data-apple-rows></div><p class="muted apple-flow">${t("itunes_flow")}</p>`;
  const query = $('[data-apple-query]', host), rows = $('[data-apple-rows]', host), status = $('[data-apple-status]', host), country = $('[data-apple-country]', host);
  let request = 0;
  const search = async () => {
    const version = ++request, text = query.value.trim();
    if (!text) { rows.innerHTML = ""; status.textContent = t("apple_query"); return; }
    let local = [], remote = [], localError = "", storeError = "", pending = 2;
    const draw = () => {
      if (request !== version) return;
      const merged = remote.map(row => ({...row, local: row.local || local.find(file => file.store_track_id === row.id)}));
      for (const file of local) if (!merged.some(row => row.local?.id === file.id)) merged.push({artist:file.artist,title:file.title,duration:file.duration,local:file});
      status.textContent = [pending ? "…" : `${merged.length}`,localError,storeError].filter(Boolean).join(" · ");
      rows.innerHTML = merged.length ? `<table class="aud"><tr><th>${t("a_title")}</th><th>${t("a_len")}</th><th>${t("itunes_price")}</th><th></th></tr>${merged.map((row,i)=>`<tr><td><b>${esc(row.artist)} — ${esc(row.title)}</b>${row.album ? `<div class="muted">${esc(row.album)}</div>` : ""}</td><td>${mmss(row.duration)}</td><td>${row.local ? `<span class="ok">${t("itunes_downloaded")}</span>` : row.purchasable ? esc(row.price+" "+row.currency) : "—"}</td><td>${row.local ? `<button type="button" class="small primary" data-apple-pick="${i}" ${row.local.playable ? "" : "disabled"}>${t(replace ? "replace_audio" : "take")}</button>` : `<a class="btn small" href="${esc(row.buy_url)}" target="_blank" rel="noopener noreferrer">${t("itunes_buy_download")}</a>`}</td></tr>`).join("")}</table>` : pending ? "" : `<span class="muted">${t("itunes_none")}</span>`;
      rows.querySelectorAll('[data-apple-pick]').forEach(button => button.onclick = async () => {
        button.disabled = true;
        try { await onPick(merged[button.dataset.applePick].local); }
        catch(error) { status.textContent = error.message; }
        finally { button.disabled = false; }
      });
    };
    draw();
    await Promise.allSettled([
      api(`/api/apple-library?q=${enc(text)}`).then(data => {local=data.items;},error=>{localError=error.message;}).finally(()=>{pending--;draw();}),
      api(`/api/itunes/search?q=${enc(text)}&country=${enc(country.value.trim())}`).then(data=>{remote=data.items;country.value=data.country.toUpperCase();$('[data-store-code]',host).textContent=country.value;},error=>{storeError=error.message;}).finally(()=>{pending--;draw();})
    ]);
  };
  $('[data-apple-refresh]',host).onclick=search;
  query.onkeydown=country.onkeydown=event=>{if(event.key==="Enter"){event.preventDefault();search();}};
  await search();
  return {search:value=>{query.value=value;return search();}};
}

async function audioSearch(q, host, onPick, expect) {
  host.innerHTML = `<span class="muted">${t("searching_audio")}</span>`;
  try {
    const want = expect ? await expect.catch(() => 0) : 0;
    const rows = await api(`/api/audio/search?q=${enc(q)}${want ? `&expect=${want}` : ""}`);
    const num = v => v == null ? "—" : v;
    const views = v => v == null ? "—" : v >= 1e6 ? (v / 1e6).toFixed(1) + "M" : v >= 1e3 ? Math.round(v / 1e3) + "K" : v;
    host.innerHTML = rows.length ? `<table class="aud">
      <tr><th></th><th>${t("a_source")}</th><th>${t("a_title")}</th><th>${t("a_len")}</th><th>${t("a_quality")}</th><th>${t("a_size")}</th><th>${t("a_views")}</th><th></th></tr>
      ${rows.map((r, i) => `<tr>
        <td><img src="${esc(r.thumb || "")}" alt="" loading="lazy"></td>
        <td><span class="src src-${esc(r.source.toLowerCase())}">${esc(r.source)}</span></td>
        <td><b>${esc(r.title)}</b><div class="muted">${esc(r.channel)}${r.official ? ` · <span class="ok">★ ${t("official")}</span>` : ""}${r.verified ? " ✓" : ""}${r.album ? ` · ${esc(r.album)}` : ""}${r.year ? ` · ${esc(r.year)}` : ""}</div></td>
        <td>${mmss(r.duration)}${r.delta != null ? `<div class="${Math.abs(r.delta) <= 2 ? "ok" : "warn"}">Δ ${r.delta > 0 ? "+" : ""}${r.delta} с</div>` : ""}</td>
        <td>${esc(r.codec || "?")} ${num(r.kbps)} kbps<div class="muted">${r.hz ? r.hz / 1000 + " kHz" : ""}${r.ch ? " · " + (r.ch === 2 ? "стерео" : r.ch === 1 ? "моно" : r.ch + " кан.") : ""}</div></td>
        <td>${r.mb ? r.mb + " " + t("mb") : "—"}</td>
        <td>${views(r.views)}</td>
        <td class="row"><a class="btn small" href="${esc(r.url)}" target="_blank">${t("listen")}</a><button class="small primary" type="button" data-pick="${i}">${t("take")}</button></td>
      </tr>`).join("")}</table>
      <p class="muted" style="font-size:12px">${t("lossy_note")}</p>`
      : `<span class="muted">${t("nothing_found")}</span>`;
    host.querySelectorAll("[data-pick]").forEach(b => b.onclick = () => onPick(rows[b.dataset.pick], host));
  } catch (e) { host.innerHTML = `<span class="bad">${esc(e.message)}</span>`; }
}

async function coverSearch(artist, title, host, onPick) {
  host.innerHTML = `<span class="muted">${t("searching_covers")}</span>`;
  try {
    const r = await api(`/api/cover/search?artist=${enc(artist)}&title=${enc(title)}`);
    host.innerHTML = (r.covers.length ? `<div class="covers">${r.covers.map((c, i) => `
      <button type="button" class="cover" data-pick="${i}" title="${esc(c.album || "")}">
        <img src="${esc(c.preview)}" alt="" loading="lazy" onerror="this.closest('.cover').remove()">
        <span>${esc(c.source)} · ${esc(c.size)}</span><span class="muted">${esc(c.album || "")}${c.year ? " · " + esc(c.year) : ""}</span></button>`).join("")}</div>`
      : `<span class="muted">${t("nothing_found")}</span>`) +
      (r.errors.length ? `<p class="muted" style="font-size:12px">${t("sources_down")}: ${esc(r.errors.map(e => e.split(":")[0]).join(", "))}</p>` : "");
    host.querySelectorAll("[data-pick]").forEach(b => b.onclick = () => {
      host.querySelectorAll(".cover").forEach(x => x.classList.remove("on"));
      b.classList.add("on");
      onPick(r.covers[b.dataset.pick], host);
    });
  } catch (e) { host.innerHTML = `<span class="bad">${esc(e.message)}</span>`; }
}

/* One form for a new track. Every part - artist and title, audio, lyrics and timing,
   cover - has its sources side by side: the databases (filled by one search over the
   artist and title above), a file on this computer, or the clipboard. Whatever is picked
   anywhere lands in the same fields, so nothing is typed twice. */
const SPLIT_DASH = /\s+[-–—]\s+/;
// LRC: "[01:23.45]line" -> line timing; "[ar:...]" tags are metadata, not lyrics
const isLrc = s => /^\s*\[\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]/m.test(s);
const lrcPlain = s => s.split(/\r?\n/).filter(l => !/^\s*\[[a-z]+:.*\]\s*$/i.test(l))
  .map(l => l.replace(/\[\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]/g, "").replace(/<\d{1,2}:\d{2}(?:[.:]\d{1,3})?>/g, "").trim()).join("\n").trim();

/* Source tabs: [data-tab] buttons switch the [data-pane] blocks of one group */
function sourceTabs(host, onShow) {
  const show = k => {
    host.querySelectorAll("[data-tab]").forEach(b => b.classList.toggle("active", b.dataset.tab === k));
    host.querySelectorAll("[data-pane]").forEach(p => { p.hidden = p.dataset.pane !== k; });
    if (onShow) onShow(k);
  };
  host.querySelectorAll("[data-tab]").forEach(b => b.onclick = () => show(b.dataset.tab));
  show(host.querySelector("[data-tab]").dataset.tab);
  return show;
}

/* Clipboard: the 📋 button reads it through the browser; the zone also takes Ctrl+V, which
   works even when the browser does not let the page read the clipboard by itself.
   onData({text, image}) gets whatever was there. */
function pasteZone(zone, onData, wantImage) {
  zone.tabIndex = 0;
  zone.addEventListener("paste", e => {
    e.preventDefault();
    const item = [...e.clipboardData.items].find(i => i.type.startsWith("image/"));
    if (wantImage && item) return onData({ image: item.getAsFile() });
    onData({ text: e.clipboardData.getData("text") });
  });
  $("button", zone).onclick = async () => {
    try {
      if (wantImage && navigator.clipboard.read) {
        for (const it of await navigator.clipboard.read()) {
          const type = it.types.find(x => x.startsWith("image/"));
          if (type) {
            const blob = await it.getType(type);
            return onData({ image: new File([blob], "clipboard." + type.split("/")[1], { type }) });
          }
        }
      }
      onData({ text: await navigator.clipboard.readText() });
    } catch (e) { onData({ error: true }); }
  };
}
const pasteBox = hint => `<div class="paste"><button class="small" type="button">📋 ${t("paste")}</button><span class="muted">${hint}</span></div>`;

async function viewNew(v, existing = null) {
  v.innerHTML = `
    ${existing ? "" : `<h1>${t("new_title")}</h1>`}
    <form class="newform compact-track" id="f" autocomplete="off">
      <div class="track-fields">
        <label>${t("f_artist")}<input name="artist" value="${esc(existing?.state.artist || existing?.base.split(" - ")[0] || "")}" autofocus></label>
        <label>${t("f_title")}<input name="title" value="${esc(existing?.state.title || existing?.base.split(" - ").slice(1).join(" - ") || "")}"></label>
        <label>${t("language")}<select name="language">${langOptions(existing?.language || "")}</select></label>
        <button class="primary" id="find" type="button">${t("find_all")}</button>
        <span id="pt"></span><span id="nm" hidden></span>
      </div>
      <section class="part" id="pa">
        <h2>${t("sec_audio")} ${info("f.audio")}</h2>
        <div class="row tabs-row">
          <button type="button" class="btn small tab" data-tab="search">${t("src_search")}</button>
          <button type="button" class="btn small tab" data-tab="file">${t("src_file")}</button>
          <button type="button" class="btn small tab" data-tab="apple">${t("apple_title")}</button>
          <button type="button" class="btn small tab" data-tab="album">${t("src_album")}</button>
          <button type="button" class="btn small tab" data-tab="clip">${t("src_clip")}</button>
          <span class="grow"></span><span id="audsel" class="sel"></span></div>
        <div data-pane="search"><div id="aud"><span class="muted">${t("search_first")}</span></div></div>
        <div data-pane="file"><input type="file" id="afile" accept="audio/*,video/*"></div>
        <div data-pane="apple"><div id="apple"></div></div>
        <div data-pane="album"><div id="alb"></div></div>
        <div data-pane="clip"><div class="row"><input id="aurl" placeholder="${t("audio_url_ph")}" style="flex:1;min-width:260px">
          ${pasteBox("")}</div></div>
      </section>

      <section class="part" id="pl">
        <h2>${t("sec_lyrics")} ${info("step.sheet")}</h2>
        <div class="row tabs-row">
          <button type="button" class="btn small tab" data-tab="search">${t("src_search")}: USDB · LRCLIB · LyricDown</button>
          <button type="button" class="btn small tab" data-tab="file">${t("src_file")}</button>
          <button type="button" class="btn small tab" data-tab="clip">${t("src_clip")}</button>
          <span class="grow"></span><span id="lrcsel" class="sel"></span></div>
        <div data-pane="search"><div class="results" id="lyric-results"></div></div>
        <div data-pane="file"><input type="file" id="lfile" accept=".txt,.lrc,text/plain"> <span class="muted">${t("lyrics_file")}</span></div>
        <div data-pane="clip">${pasteBox(t("paste_text_hint"))}</div>
        <div class="import-text-tools" id="ae"></div>
        <details class="lyrics-editor" ${existing?.sheet ? "" : "open"}><summary>${t("tab_sheet")}</summary>
        <textarea name="lyrics" rows="6" placeholder="${t("lyrics_ph")}">${esc(existing?.sheet || "")}</textarea></details>
        ${existing?.qwen_draft || existing?.whisper_draft ? `<div class="row draft-links">${existing.qwen_draft ? `<a href="${fileLink(existing.base, "lyrics/"+existing.base+" (Qwen draft).txt")}" target="_blank">${t("qwen_draft")}</a>` : ""}${existing.whisper_draft ? `<a href="${fileLink(existing.base, "lyrics/"+existing.base+" (Whisper draft).txt")}" target="_blank">${t("whisper_draft")}</a>` : ""}</div>` : ""}
        ${existing?.lrc_anchors ? `<a class="small" href="#/t/${enc(existing.base)}/align">${t("anchors_saved")}</a>` : ""}
      </section>

      <details class="part" id="pc"><summary>${t("sec_cover")} <span id="covsel" class="sel"></span></summary>
        <div class="row tabs-row">
          <button type="button" class="btn small tab" data-tab="search">${t("src_search")}</button>
          <button type="button" class="btn small tab" data-tab="file">${t("src_file")}</button>
          <button type="button" class="btn small tab" data-tab="clip">${t("src_clip")}</button>
          </div>
        <div data-pane="search"><div id="cov"><span class="muted">${t("search_first")}</span></div></div>
        <div data-pane="file"><input type="file" id="cfile" accept="image/*"></div>
        <div data-pane="clip">${pasteBox(t("paste_image_hint"))}</div>
      </details>

      <div class="row form-save"><button class="primary" id="go">${t(existing ? "save_changes" : "create")}</button><span id="msg"></span></div>
    </form>`;
  const f = $("#f");
  artistSuggest(f.artist);
  autoEditBox(f.lyrics, $("#ae"));
  const audioTab = sourceTabs($("#pa")); sourceTabs($("#pc"));
  const lyrTab = sourceTabs($("#pl"));

  // what is chosen for each part; the status line on the right of each part shows it
  let audio = null;      // {url, label} | {file} | {album: pick}
  let cover = null;      // {url, label, preview} | {file}
  let usdb = null;       // a USDB chart: text and timing come from it
  let lrc = null;        // {lrc, id, label}: line timing from LRCLIB, a file or the clipboard

  const status = (el, html, clear) => {
    el.innerHTML = html ? `${html} <button class="small" type="button" title="${t("cancel")}">✕</button>` : `<span class="muted">${t("nothing_chosen")}</span>`;
    if (html) $("button", el).onclick = clear;
  };
  const drawAudio = () => {
    if (!audio && existing?.source) { $("#audsel").innerHTML = `<span class="muted">${esc(existing.source)}</span>`; return; }
    status($("#audsel"), !audio ? (usdb ? `<span class="muted">${t("usdb_audio_note")}</span>` : "")
    : audio.album ? `<span class="ok">${t("album_chosen", String(audio.album.track).padStart(2, "0"), esc(audio.album.t.title))}</span>`
    : audio.library ? `<span class="ok">♫ ${esc(audio.library.artist)} — ${esc(audio.library.title)}</span>`
    : audio.file ? `<span class="ok">📁 ${esc(audio.file.name)}</span>`
    : `<span class="ok">🔗 ${esc(audio.label || audio.url)}</span>`, () => { audio = null; $("#afile").value = ""; drawAudio(); });
  };
  const drawLyrics = () => {
    status($("#lrcsel"), usdb ? `<span class="ok">${esc(t("usdb_chosen", usdb.id, usdb.artist + " — " + usdb.title))}</span>`
      : lrc ? `<span class="ok">⏱ ${esc(lrc.label)}</span>` : "", () => { usdb = lrc = null; drawLyrics(); drawAudio(); });
    f.lyrics.disabled = !!usdb;
    f.lyrics.placeholder = usdb ? t("usdb_text_note") : t("lyrics_ph");
  };
  const drawCover = () => {
    if (!cover && existing?.cover) { $("#covsel").innerHTML = `<img class="thumb" src="${fileLink(existing.base, existing.cover)}" alt="">`; return; }
    status($("#covsel"), !cover ? ""
    : `<span class="ok">${cover.preview ? `<img src="${esc(cover.preview)}" alt="" class="thumb">` : ""}${esc(cover.label || cover.file?.name || "")}</span>`,
    () => { cover = null; $("#cfile").value = ""; drawCover(); });
  };
  drawAudio(); drawLyrics(); drawCover();
  // text taken from LRCLIB (or anywhere) after a USDB pick means the user changed their mind
  f.lyrics.addEventListener("input", () => { if (usdb) { usdb = null; drawLyrics(); drawAudio(); } });

  const name = async () => {
    if (!f.artist.value || !f.title.value) { $("#nm").textContent = "—"; return; }
    const r = await api(`/api/name?artist=${enc(f.artist.value)}&title=${enc(f.title.value)}`);
    $("#nm").innerHTML = `${esc(r.base)} ${r.exists && r.base !== existing?.base ? `<span class="bad">${t("exists")}</span>` : ""}`;
  };
  f.artist.addEventListener("input", name);
  f.title.addEventListener("input", name);
  // fill artist / title only where the user has not typed yet - or overwrite on an explicit pick
  const setNames = (artist, title, force) => {
    if (artist && (force || !f.artist.value.trim())) f.artist.value = artist;
    if (title && (force || !f.title.value.trim())) f.title.value = title;
    name();
  };

  /* artist and title from the clipboard: "Artist - Title" */
  $("#pt").innerHTML = pasteBox(t("paste_names_hint"));
  pasteZone($("#pt .paste"), ({ text, error }) => {
    if (error || !text) { $("#msg").innerHTML = `<span class="bad">${t("clip_empty")}</span>`; return; }
    const line = text.trim().split(/\r?\n/)[0], parts = line.split(SPLIT_DASH);
    if (parts.length > 1) setNames(parts[0].trim(), parts.slice(1).join(" - ").trim(), true);
    else setNames("", line, true);
  });

  /* audio */
  const apple = applePicker($("#apple"), row => { audio = { library: row }; if (!existing) setNames(row.artist, row.title, true); drawAudio(); });
  $('#apple [data-apple-query]').hidden = true;
  $("#afile").onchange = e => { if (e.target.files[0]) { audio = { file: e.target.files[0] }; drawAudio(); } };
  albumPicker($("#alb"), p => { audio = { album: p }; if (!existing) setNames(p.t.performer, p.t.title, true); drawAudio(); });
  const takeUrl = text => {
    const url = (text || "").trim().match(/https?:\/\/\S+/);
    if (!url) { $("#audsel").innerHTML = `<span class="bad">${t("clip_no_url")}</span>`; return; }
    $("#aurl").value = url[0];
    audio = { url: url[0] }; drawAudio();
  };
  $("#aurl").onchange = () => takeUrl($("#aurl").value);
  pasteZone($("#pa [data-pane=clip] .paste"), ({ text, error }) => error ? ($("#audsel").innerHTML = `<span class="bad">${t("clip_empty")}</span>`) : takeUrl(text));

  /* lyrics: plain text into the box; LRC also gives line timing */
  const takeText = (text, label) => {
    if (!text || !text.trim()) { $("#lrcsel").innerHTML = `<span class="bad">${t("clip_empty")}</span>`; return; }
    usdb = null;
    if (isLrc(text)) { lrc = { lrc: text, id: "", label }; f.lyrics.value = lrcPlain(text); }
    else { f.lyrics.value = text.trim(); }
    f.lyrics.dispatchEvent(new Event("input"));
    drawLyrics(); drawAudio();
  };
  $("#lfile").onchange = async e => { const x = e.target.files[0]; if (x) takeText(await x.text(), x.name); };
  pasteZone($("#pl [data-pane=clip] .paste"), ({ text, error }) => error ? ($("#lrcsel").innerHTML = `<span class="bad">${t("clip_empty")}</span>`) : takeText(text, t("from_clip")));

  /* cover */
  const coverFile = file => { cover = { file, preview: URL.createObjectURL(file), label: file.name }; drawCover(); };
  $("#cfile").onchange = e => { if (e.target.files[0]) coverFile(e.target.files[0]); };
  pasteZone($("#pc [data-pane=clip] .paste"), ({ text, image, error }) => {
    if (image) return coverFile(image);
    const url = (text || "").trim().match(/https?:\/\/\S+/);
    if (error || !url) { $("#covsel").innerHTML = `<span class="bad">${t("clip_no_image")}</span>`; return; }
    cover = { url: url[0], preview: url[0], label: t("from_clip") }; drawCover();
  }, true);

  /* one search over the artist and title above fills every "search" pane */
  $("#find").onclick = () => {
    const a = f.artist.value.trim(), ti = f.title.value.trim();
    if (!a && !ti) { $("#msg").innerHTML = `<span class="bad">${t("need_artist")}</span>`; return; }
    $("#msg").textContent = "";
    apple.then(picker => picker.search(`${a} ${ti}`));
    audioTab("apple");
    combinedLyricsSearch(a, ti, $("#lyric-results"), (row, timed) => {
      if (row.source === "USDB" && timed && !f.lyrics.value.trim()) {
        usdb = row; lrc = null;
        const code = USDB_LANG[(row.language || "").toLowerCase()];
        if (code && !f.language.value) f.language.value = code;
      } else {
        usdb = null;
        lrc = timed && row.lrc ? { lrc: row.lrc, id: String(row.id), source: row.source, chart: row.chart, label: `${row.source}: ${row.artist} — ${row.title}` } : null;
        if (!timed || !f.lyrics.value.trim()) f.lyrics.value = row.plain || "";
        $('.lyrics-editor', f).open = true;
      }
      drawLyrics(); drawAudio();
    });
    lyrTab("search");
    const lengthOf = api(`/api/lyrics/search?artist=${enc(a)}&title=${enc(ti)}`).then(rows => (rows[0] || {}).duration || 0);
    audioSearch(`${a} ${ti}`, $("#aud"), r => { audio = { url: r.url, label: `${r.title} (${mmss(r.duration)})` }; drawAudio(); }, lengthOf);
    coverSearch(a, ti, $("#cov"), c => { cover = { url: c.url, preview: c.preview, label: `${c.source} · ${c.album || ""}` }; drawCover(); });

  };
  f.artist.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); $("#find").click(); } });
  f.title.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); $("#find").click(); } });

  /* create: a USDB chart goes through /api/usdb/create, everything else through /api/tracks;
     both take the same audio and cover, whatever their source */
  const send = async attach => {
    const msg = $("#msg");
    if (!f.artist.value.trim() || !f.title.value.trim()) { msg.innerHTML = `<span class="bad">${t("need_artist")}</span>`; return; }
    if (!audio && !usdb && !existing?.source) { msg.innerHTML = `<span class="bad">${t("need_audio")}</span>`; return; }
    $("#go").disabled = true; msg.textContent = t("uploading");
    try {
      const fd = new FormData();
      fd.append("artist", f.artist.value.trim()); fd.append("title", f.title.value.trim());
      fd.append("language", f.language.value);
      if (audio?.library) fd.append("library_id", audio.library.id);
      if (audio?.file) fd.append("audio", audio.file);
      if (audio?.url) fd.append("audio_url", audio.url);
      // the album goes to the server only now, when the track is really taken
      if (audio?.album) { fd.append("album", await audio.album.resolve()); fd.append("album_track", audio.album.track); }
      if (cover?.file) fd.append("cover", cover.file);
      if (cover?.url) fd.append("cover_url", cover.url);
      let r;
      if (existing) {
        let job = null;
        if (usdb) {
          fd.set("artist", existing.base.split(" - ")[0]);
          fd.set("title", existing.base.split(" - ").slice(1).join(" - "));
          fd.append("song_id", usdb.id); fd.append("attach", "1");
          r = await api("/api/usdb/create", { method: "POST", body: fd }); job = r.job;
        } else {
          if (audio?.url) job = (await api(`/api/tracks/${enc(existing.base)}/fetch-audio`, { method: "POST", body: { url: audio.url } })).id;
          else if (audio) await api(`/api/tracks/${enc(existing.base)}/audio`, { method: "POST", body: fd });
          if (f.lyrics.value !== existing.sheet) await api(`/api/tracks/${enc(existing.base)}/sheet`, { method: "POST", body: { text: f.lyrics.value } });
          if (cover) { const image = new FormData(); if (cover.file) image.append("image", cover.file); if (cover.url) image.append("url", cover.url); await api(`/api/tracks/${enc(existing.base)}/cover`, { method: "POST", body: image }); }
          if (lrc) await api(`/api/tracks/${enc(existing.base)}/anchors`, { method: "POST", body: { lrc: lrc.lrc, id: lrc.id, source: lrc.source || "LRC", chart: lrc.chart } });
        }
        await api(`/api/tracks/${enc(existing.base)}/state`, { method: "POST", body: { artist: f.artist.value.trim(), title: f.title.value.trim(), language: f.language.value } });
        if (job) selJob = job;
        if (job) location.hash = `#/t/${enc(existing.base)}/timing`;
        else if (lrc) location.hash = `#/t/${enc(existing.base)}/align`;
        else await route();
        return;
      }
      if (usdb) {
        fd.append("song_id", usdb.id);
        if (attach) fd.append("attach", "1");
        r = await api("/api/usdb/create", { method: "POST", body: fd });
      } else {
        fd.append("lyrics", f.lyrics.value);
        if (lrc) { fd.append("lrc", lrc.lrc); fd.append("lrc_id", lrc.id); fd.append("anchor_source", lrc.source || "LRC"); if (lrc.chart) fd.append("anchor_chart", lrc.chart); }
        r = await api("/api/tracks", { method: "POST", body: fd });
      }
      if (r.job) selJob = r.job;
      location.hash = `#/t/${enc(r.base)}/${r.job ? "timing" : f.lyrics.value.trim() ? "separate" : "sheet"}`;
    } catch (err) {
      $("#go").disabled = false;
      if (String(err.code).startsWith("exists:")) {
        msg.innerHTML = `<span class="warn">${esc(t("exists_attach", err.code.slice(7)))}</span> <button class="small" type="button" data-att>${t("attach")}</button>`;
        $("[data-att]", msg).onclick = () => send(true);
      } else msg.innerHTML = `<span class="bad">${esc(err.message)}</span>`;
    }
  };
  f.onsubmit = e => { e.preventDefault(); send(false); };
}

/* ---------- track workspace ---------- */
/* Timing is one tab with two parts: auto timing (the "align" pane) and manual correction
   (the "timing" pane); both keep their own address, so links to either still land. */
const TABS = [["start", "audio"], ["separate", "stems"], ["whisper", null],
  ["timing", "verified"], ["title", "title"], ["subs", "subs"], ["build", "built"], ["outputs", "built"]];
const NEXT = { separate: "align", whisper: "align", align: "timing", timing: "timing",
  aegisub: "timing", subs: "build", build: "outputs", usdb: "timing", lrclib: "timing", fetch_audio: "separate" };

async function viewSettings(v) {
  const s = await api("/api/settings/usdb");
  v.innerHTML = `<h1>${t("settings")}</h1>
    <form class="panel" id="f"><h2>${t("usdb_login_title")} ${info("f.usdb")}</h2>
      <p class="muted">${t("creds_note")}</p>
      <div class="fields">
        ${field(t("usdb_user"), null, `<input name="user" value="${esc(s.user)}" autocomplete="username">`)}
        ${field(t("usdb_pass"), null, `<input name="password" type="password" autocomplete="current-password" placeholder="${s.has_password ? t("usdb_pass_saved") : ""}">`)}
      </div>
      <div class="row"><button class="primary">${t("save_check")}</button><span id="msg"></span>
        <a href="https://usdb.animux.de/index.php?link=register" target="_blank">${t("register")}</a></div></form>`;
  $("#f").onsubmit = async e => {
    e.preventDefault();
    const f = e.target;
    $("#msg").textContent = "…";
    try {
      await api("/api/settings/usdb", { method: "POST", body: { user: f.user.value, password: f.password.value } });
      f.password.value = "";
      $("#msg").innerHTML = `<span class="ok">${t("login_ok")}</span>`;
    } catch (err) { $("#msg").innerHTML = `<span class="bad">${esc(err.message)}</span>`; }
  };
}

let T = null;          // current track payload
let selJob = null;     // job shown in the log
let stream = null;

async function viewTrack(v, base, tab) {
  if (tab === "sheet") tab = "start";
  T = await api(`/api/tracks/${enc(base)}`);
  v.innerHTML = `
    <div class="row track-head"><div class="grow"><h1>${esc(base)}</h1><div class="chips">${chips(T.stages, base)}</div></div>
      <label class="row muted">${t("language")} ${info("f.language")}<select id="lang">${langOptions(T.language)}</select>
        ${T.language_guessed && T.language ? `<span class="warn" title="${t("guessed")}">?</span>` : ""}</label>
      <span class="chip">${T.slavic ? t("slavic") : t("not_slavic")}</span>
      <button class="small" id="folder" type="button">📂 ${t("open_folder")}</button>
      <button class="small" id="report" type="button">🩺 ${t("report")}</button>
      <a href="#/">${t("all_tracks")}</a></div>
    <div class="ws">
      <nav class="tabs">${TABS.map(([k, s]) => k === "timing"
        ? `<a class="btn tab ${tab === "timing" || tab === "align" ? "active" : ""}" href="#/t/${enc(base)}/${T.stages.aligned ? "timing" : "align"}">${t("tab_timing")}${timingMarks()}</a>`
        : `<a class="btn tab ${k === tab ? "active" : ""}" href="#/t/${enc(base)}/${k}">${t("tab_" + k)}${s ? `<span class="dot ${T.stages[s] ? "on" : ""}"></span>` : ""}</a>`).join("")}</nav>
      <section class="panel" id="pane"></section>
      <aside class="side">
        <div class="panel"><h2>${t("log")}</h2>
          <div class="row"><span id="jt" class="grow muted">${t("no_job")}</span><button class="small" id="cancel" hidden>${t("stop")}</button></div>
          <div class="bar" id="bar" style="margin:8px 0 4px"><div></div></div>
          <div class="muted" id="prog" style="font-size:12px;min-height:16px;margin-bottom:6px"></div>
          <div class="log" id="log"></div></div>
        <div class="panel"><h2>${t("track_jobs")}</h2><div class="jobs" id="jobs"></div></div>
      </aside></div>`;
  $("#lang").onchange = async e => { await api(`/api/tracks/${enc(base)}/state`, { method: "POST", body: { language: e.target.value } }); route(); };
  $("#folder").onclick = () => openFolder(base);
  $("#report").onclick = () => reportBox(base);
  await (PANES[tab] || PANES.start)($("#pane"), base);
  drawJobs(base);
}

async function drawJobs(base) {
  const jobs = (await api("/api/jobs")).filter(j => j.base === base);
  $("#jobs").innerHTML = jobs.map(j => `<div class="job ${selJob === j.id ? "sel" : ""}" data-id="${j.id}">
    <span>${esc(t("tab_" + j.step) || j.title)}</span><span class="st-${j.status}">${STATUS(j.status)}</span></div>`).join("")
    || `<span class="muted">${t("no_jobs", esc(base))}</span>`;
  $("#jobs").querySelectorAll(".job").forEach(el => el.onclick = () => follow(el.dataset.id, base));
  if (jobs.length && !jobs.some(j => j.id === selJob)) follow(jobs[0].id, base);
  else if (selJob && jobs.some(j => j.id === selJob) && !$("#log").childElementCount) follow(selJob, base);
}

function follow(id, base) {
  selJob = id;
  if (stream) stream.close();
  const log = $("#log"); log.innerHTML = "";
  api("/api/jobs").then(js => { const j = js.find(x => x.id === id); if (j) $("#jt").textContent = t("log_file", j.log); });
  stream = new EventSource(`/api/jobs/${id}/stream`);
  let last = null;
  stream.onmessage = ev => {
    const m = JSON.parse(ev.data);
    if (m.line !== undefined) {
      const d = document.createElement("div");
      d.textContent = m.line;
      if (m.line.startsWith("$ ")) d.className = "cmd"; else if (m.line.startsWith("# ")) d.className = "head";
      const stick = log.scrollTop + log.clientHeight >= log.scrollHeight - 30;
      log.appendChild(d);
      if (stick) log.scrollTop = log.scrollHeight;
      return;
    }
    const bar = $("#bar");
    bar.classList.toggle("indet", m.status === "running" && m.progress == null);
    bar.classList.toggle("est", m.kind === "estimated");
    $("div", bar).style.width = (m.progress ?? (m.status === "done" ? 100 : 0)) + "%";
    $("#prog").textContent = progressText(m);
    $("#prog").title = m.kind === "estimated" ? t("estimated") : "";
    $("#cancel").hidden = !(m.status === "running" || m.status === "queued");
    $("#cancel").onclick = () => api(`/api/jobs/${id}/cancel`, { method: "POST" });
    if (m.status !== last) {
      const was = last;
      last = m.status;
      drawJobs(base);
      if (["done", "failed", "cancelled"].includes(m.status)) {
        stream.close();
        if (m.status === "done" && was) onJobDone(id, base, m.result);   // was=null: replaying an old job
      }
    }
  };
}

async function onJobDone(id, base, result) {
  const j = (await api("/api/jobs")).find(x => x.id === id);
  if (!j) return;
  const tab = NEXT[j.step];
  const tabNow = location.hash.split("/")[3] || "sheet";
  await viewTrack($("#view"), base, tabNow);
  if (!tab || j.step === "timing" || (j.params && j.params.dry_run)) return;
  const h = document.createElement("div");
  h.className = "hint";
  h.innerHTML = `<span>${t("next_" + j.step)}${result && result.url ? ` — <a href="${result.url}" target="_blank">${t("open_editor")}</a>` : ""}</span>
    <span class="row">${tab !== tabNow ? `<a class="btn small" href="#/t/${enc(base)}/${tab}">${t("go_to")}</a>` : ""}<button class="small">${t("got_it")}</button></span>`;
  $("button", h).onclick = () => h.remove();
  $("#pane").prepend(h);
}

async function run(base, step, params) {
  const j = await api(`/api/tracks/${enc(base)}/run/${step}`, { method: "POST", body: params });
  follow(j.id, base);
  drawJobs(base);
}

/* a group of settings: collapsed it still shows the values it holds */
function group(title, help, inner, open = false) {
  return `<details class="group" ${open ? "open" : ""}><summary><b>${title}</b>${help ? info(help) : ""}<span class="sum"></span></summary><div class="fields">${inner}</div></details>`;
}
function summarize(root) {
  root.querySelectorAll("details.group").forEach(d => {
    const vals = [...d.querySelectorAll("input:not(:disabled),select:not(:disabled)")].map(el => {
      if (el.type === "checkbox") return el.checked ? el.dataset.on || el.name : "";
      if (el.tagName === "SELECT") return el.selectedOptions[0]?.textContent.split(" — ")[0] || "";
      return el.value ? (el.dataset.label ? el.dataset.label + " " : "") + el.value : "";
    }).filter(Boolean);
    $(".sum", d).textContent = vals.join(" · ");
  });
}
/* One player for every audio file of the track: picking another stem keeps the place
   and carries on playing, so the same moment can be heard as mix, vocal and minus. */
const stemName = s => t("st_" + s.kind) + (s.detail && s.detail.toLowerCase() !== "original" ? " · " + s.detail : "")
  + (s.label.match(/ · (WAV|FLAC|MP3|M4A|OGG|OPUS)$/) || [""])[0];
function stemPlayer(base) {
  if (!T.stems || !T.stems.length) return "";
  return `<div class="stems"><b>${t("stems_title")}</b> ${info("f.stems")}
    <audio id="stem-a" controls preload="none" src="${fileLink(base, T.stems[0].path)}"></audio>
    <div class="stem-list">${T.stems.map((s, i) => `<div class="stem-row">
      <button class="small stem${i ? "" : " on"}" data-i="${i}" title="${esc(s.path)}">▶ ${esc(stemName(s))}</button>
      <span class="muted">${s.mb} ${t("mb")}</span>
      <a class="muted" href="${fileLink(base, s.path)}">${t("download")}</a></div>`).join("")}</div></div>`;
}
function wireStems(base) {
  const a = $("#stem-a");
  if (!a) return;
  document.querySelectorAll("button.stem").forEach(b => b.onclick = () => {
    const s = T.stems[+b.dataset.i], url = fileLink(base, s.path);
    document.querySelectorAll("button.stem").forEach(x => x.classList.toggle("on", x === b));
    if (a.getAttribute("src") === url) { a.paused ? a.play() : a.pause(); return; }
    const at = a.currentTime, go = !a.paused || a.currentTime === 0;
    a.src = url;
    a.addEventListener("loadedmetadata", () => { a.currentTime = Math.min(at, a.duration || at); if (go) a.play(); }, { once: true });
    a.load();
  });
}
function liveSummary(root) { summarize(root); root.addEventListener("input", () => summarize(root)); root.addEventListener("change", () => summarize(root)); }
function collect(root) {
  const p = {};
  root.querySelectorAll("[name]").forEach(el => { p[el.name] = el.type === "checkbox" ? el.checked : el.value; });
  return p;
}
const field = (label, help, control) => `<label>${label}${help ? info(help) : ""}</label>${control}`;
const reason = w => w.code ? t("g_" + w.code, w.n) : w.text;
const blockedBox = (items, base) => items.length ? `<div class="blocked"><b class="warn">${t("cannot_run")}</b><ul>${items.map(w =>
  `<li>${esc(reason(w))}${w.go ? ` — <a href="#/t/${enc(base)}/${w.go}">${t("fix")}</a>` : ""}${w.detail ? `<pre class="muted" style="white-space:pre-wrap">${esc(w.detail)}</pre>` : ""}</li>`).join("")}</ul></div>` : "";
const opt = (v, cur, label) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(label)}</option>`;
const fileLink = (base, path) => `/api/tracks/${enc(base)}/file?path=${enc(path)}`;

/* A report for whoever helps later: the operator says what went wrong, the server adds
   state, history and log tails, and the file stays in the track folder's logs/ */
function reportBox(base) {
  const box = document.createElement("div");
  box.className = "panel";
  box.style.marginBottom = "12px";
  box.innerHTML = `<h2>${t("report")} ${info("f.report")}</h2>
    <textarea rows="3" placeholder="${t("report_ph")}"></textarea>
    <div class="row" style="margin-top:8px"><button class="primary" type="button" data-make>${t("report_make")}</button>
      <button class="small" type="button" data-close>${t("cancel")}</button></div><div data-out></div>`;
  $("[data-close]", box).onclick = () => box.remove();
  $("[data-make]", box).onclick = async () => {
    const r = await api(`/api/tracks/${enc(base)}/report`, { method: "POST", body: { note: $("textarea", box).value } });
    $("[data-out]", box).innerHTML = `<p class="ok">${t("report_done")}</p>
      <p><code style="user-select:all">${esc(r.windows)}</code></p>
      <div class="row"><button class="small" type="button" data-cp="path">${t("copy_path")}</button>
        <button class="small" type="button" data-cp="text">${t("copy_text")}</button>
        <button class="small" type="button" data-folder>📂 ${t("open_folder")}</button></div>
      <p class="muted">${t("report_how")}</p>`;
    $("[data-cp=path]", box).onclick = () => navigator.clipboard.writeText(r.windows);
    $("[data-cp=text]", box).onclick = () => navigator.clipboard.writeText(r.text);
    $("[data-folder]", box).onclick = () => openFolder(base);
  };
  $("#pane").prepend(box);
  $("textarea", box).focus();
}

async function openFolder(base) {
  try { await api(`/api/tracks/${enc(base)}/open-folder`, { method: "POST" }); }
  catch (e) { alert(e.message); }
}

/* Two indicators on the Timing tab: a dot for auto timing, a percent for the manual pass
   (a tick once the timing is signed off by ear). */
function timingMarks() {
  const m = T.manual, ver = T.stages.verified;
  return `<span class="tmarks"><span class="dot ${T.stages.aligned ? "on" : ""}" title="${t("tab_align")}"></span>
    <span class="pct ${ver ? "on" : ""}" title="${t("tm_title")}">${(ver ? 100 : (m ? m.pct : 0)) + "%"}${ver ? " ✓" : ""}</span></span>`;
}

async function timingPart(p, base) {
  p.classList.add("timing-pane");
  p.innerHTML = '<section class="timing-section" id="auto-timing"></section><section class="timing-section" id="manual-timing"></section>';
  await PANES.autoTiming($("#auto-timing", p), base);
  await PANES.manualTiming($("#manual-timing", p), base);
}

// A named window returns to the same editor without reloading unsaved edits.
const editorWindows = new Map();
async function openTimingEditor(base, button) {
  const name = "dkm-timing-" + enc(base);
  let editor = editorWindows.get(base);
  if (!editor || editor.closed) editor = window.open("", name);
  editorWindows.set(base, editor);
  let blank = false;
  try { blank = editor && editor.location.href === "about:blank"; } catch {}
  if (blank) {
    editor.document.title = LANG === "en" ? "Loading editor…" : "Загрузка редактора…";
    editor.document.body.textContent = LANG === "en" ? "Preparing the timing editor…" : "Готовим редактор таймингов…";
  }
  editor?.focus();
  if (button) button.disabled = true;
  try {
    const result = await api(`/api/tracks/${enc(base)}/timing-session`, {method: "POST"});
    if (result.job && $("#jobs") && T?.base === base) {
      follow(result.job.id, base);
      drawJobs(base);
    }
    let session = result.session;
    for (let i = 0; i < 600; i++) {
      if (session?.status === "ready") {
        if (blank && editor && !editor.closed) editor.location.replace(session.url);
        if (!editor) alertBox(LANG === "en" ? "Allow pop-ups, then open the editor again." : "Разреши всплывающие окна и открой редактор ещё раз.");
        return;
      }
      if (result.job) {
        const job = (await api('/api/jobs')).find(j => j.id === result.job.id);
        if (job && ["failed", "cancelled"].includes(job.status)) throw new Error(LANG === "en" ? "Editor failed to start. See the log." : "Редактор не запустился. См. журнал.");
      }
      await new Promise(resolve => setTimeout(resolve, 1000));
      session = (await api('/api/timing/sessions')).find(row => row.base === base);
      if (session?.status === "closed") throw new Error(LANG === "en" ? "Editor closed" : "Редактор закрыт");
    }
    throw new Error(LANG === "en" ? "Editor is still preparing. See the log." : "Редактор ещё готовится. См. журнал.");
  } catch (e) {
    if (blank && editor && !editor.closed) editor.document.body.textContent = e.message;
    alertBox(e.message);
  } finally {
    if (button?.isConnected) button.disabled = false;
  }
}

function previewLineTiming(base, row, host) {
  const label = (ru, en) => LANG === "en" ? en : ru;
  const lines = row.lrc.split(/\r?\n/).flatMap(line => {
    const words = line.replace(/\[[^\]]*\]/g, "").trim();
    return words ? [...line.matchAll(/\[(\d+):(\d+(?:\.\d+)?)\]/g)].map(match => ({
      time: Number(match[1]) * 60 + Number(match[2]), words,
    })) : [];
  }).sort((a, b) => a.time - b.time);
  const track = T.vocal_stem ? "stems/" + T.vocal_stem : T.source;
  if (!track || !lines.length) {
    host.textContent = label("Для примерки нужны аудио и строки с метками времени.", "Preview requires audio and timestamped lyrics.");
    return;
  }
  host.innerHTML = `<h3>${label("Примерка таймингов строк", "Preview line timings")}</h3>
    <audio controls preload="metadata" style="width:100%" src="${esc(fileLink(base, track))}"></audio>
    <p class="muted">${label("Нажми метку или строку, чтобы послушать место вступления.", "Click a marker or line to hear its entry.")}</p>
    <div data-lrc-rail style="position:relative;height:32px;background:#20242f;border-radius:5px"></div>
    <div class="row" style="margin:10px 0">
      <label>${label("Общий сдвиг, с", "Global shift, s")} <input data-lrc-shift type="number" required min="-3600" max="3600" step="any" value="${Number(row.offset ?? 0)}"></label>
      <label>${label("Масштаб времени, %", "Time scale, %")} <input data-lrc-scale type="number" required min="25" max="400" step="any" value="${Number(row.scale ?? 1) * 100}"></label>
      <span data-lrc-status class="muted" aria-live="polite"></span>
    </div>
    <div data-lrc-lines style="max-height:160px;overflow:auto"></div>
`;
  const audio = $("audio", host), rail = $("[data-lrc-rail]", host);
  const shift = $("[data-lrc-shift]", host), scale = $("[data-lrc-scale]", host);
  const status = $("[data-lrc-status]", host), list = $("[data-lrc-lines]", host);
  const cursor = document.createElement("span");
  cursor.style.cssText = "position:absolute;top:0;bottom:0;width:2px;background:white;pointer-events:none";
  const seek = time => {
    audio.currentTime = Math.max(0, Math.min(audio.duration, time));
    audio.play().catch(() => {});
  };
  function redraw() {
    const duration = audio.duration;
    const times = lines.map(line => line.time * scale.valueAsNumber / 100 + shift.valueAsNumber);
    const valid = Number.isFinite(duration) && shift.validity.valid && scale.validity.valid
      && times.every(time => time >= 0 && time < duration);
    status.textContent = !Number.isFinite(duration) ? label("Загрузка аудио…", "Loading audio…")
      : valid ? label("Дорожка ", "Track ") + mmss(duration)
      : label("Проверь сдвиг и масштаб: метки должны быть внутри трека.", "Check shift and scale: anchors must fit inside the track.");
    const backendReady = Object.hasOwn(T, "lrc_anchors");
    host.dataset.valid = String(valid && backendReady);
    host.dispatchEvent(new CustomEvent("anchor-preview-change", {bubbles:true}));
    if (!backendReady) status.textContent = label("Для запуска с подгонкой перезапусти Dumont.", "Restart Dumont to apply adjusted anchors.");
    if (Number.isFinite(shift.valueAsNumber) && Number.isFinite(scale.valueAsNumber)) {
      try {
        localStorage.setItem("dkm.lrc." + base, JSON.stringify({
          ...row, offset: shift.valueAsNumber, scale: scale.valueAsNumber / 100,
        }));
      } catch {}
    }
    rail.replaceChildren();
    list.replaceChildren();
    times.forEach((time, i) => {
      if (!Number.isFinite(time)) return;
      const item = document.createElement("button");
      item.type = "button";
      item.className = "small";
      item.style.cssText = "display:block;width:100%;text-align:left";
      item.textContent = time.toFixed(2) + " с · " + lines[i].words;
      item.disabled = !(time >= 0 && time < duration);
      item.onclick = () => seek(time);
      list.append(item);
      if (item.disabled) return;
      const marker = document.createElement("button");
      marker.type = "button";
      marker.title = item.textContent;
      marker.setAttribute("aria-label", item.textContent);
      marker.style.cssText = "position:absolute;top:3px;height:26px;width:7px;padding:0;background:#77a9ff;transform:translateX(-50%);left:" + (100 * time / duration) + "%";
      marker.onclick = item.onclick;
      rail.append(marker);
    });
    rail.append(cursor);
    updateCursor();
  }
  function updateCursor() {
    cursor.style.left = (audio.duration ? 100 * audio.currentTime / audio.duration : 0) + "%";
  }
  audio.onloadedmetadata = shift.oninput = scale.oninput = redraw;
  audio.ontimeupdate = updateCursor;
  audio.onerror = () => { status.textContent = label("Не удалось открыть аудио для предпрослушивания.", "Could not open audio for preview."); };
  redraw();
}


const PANES = {
  /* The track's own start screen: audio, then the database search - the same first steps
     as a new track, reachable at any time */
  async start(p, base) {
    await viewNew(p, T);
  },

  async separate(p, base) {
    p.innerHTML = `<h2>${t("sep_title")} ${info("step.separate")}</h2>
      <p class="muted">${t("source")}: ${esc(T.source || t("none"))} · ${t("vocal")}: ${esc(T.vocal_stem || t("none"))} · ${t("instrumentals")}: ${esc(T.instrumentals.join(", ") || t("none"))}</p>
      ${stemPlayer(base)}
      <div id="g">${group(t("g_model"), "f.sep_model", `
        ${field(t("f_model"), "f.sep_model", `<select name="model">
          ${opt("model_bs_roformer_ep_317_sdr_12.9755.ckpt", "", t("m_bs"))}
          ${opt("melband_roformer_inst_v2.ckpt", "", t("m_inst"))}
          ${opt("mel_band_roformer_karaoke_becruily.ckpt", "", t("m_becruily"))}
          ${opt("mel_band_roformer_karaoke_gabox.ckpt", "", t("m_gabox"))}
          ${opt("mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt", "", t("m_aufr"))}</select>`)}
        ${field(t("f_autocast"), "f.autocast", `<input type="checkbox" name="autocast" data-on="autocast">`)}`, true)}</div>
      <div class="row"><button class="primary" id="go" ${T.source ? "" : "disabled"}>${t("separate")}</button>
        ${T.source ? "" : `<span class="warn">${t("no_source")}</span>`}</div>`;
    liveSummary($("#g"));
    wireStems(base);
    $("#go").onclick = () => run(base, "separate", collect($("#g")));
  },

  async whisper(p, base) {
    p.innerHTML = `<h2>${t("wh_title")} ${info("step.whisper")}</h2>
      <p class="muted">${t("wh_hint")}</p>
      <div class="row">${T.qwen_draft ? `<a class="btn" href="${fileLink(base, "lyrics/" + base + " (Qwen draft).txt")}" target="_blank">${t("qwen_draft")}</a>` : ""}
      ${T.whisper_draft ? `<a class="btn" href="${fileLink(base, "lyrics/" + base + " (Whisper draft).txt")}" target="_blank">${t("whisper_draft")}</a>` : ""}</div>
      <div id="g">${group(t("asr_settings"), "step.whisper", `
        ${field(t("asr_engine"), "f.asr_engine", `<select name="engine">${opt("qwen", (T.state || {}).asr_engine || "whisper", "Qwen3-ASR 1.7B")}${opt("whisper", (T.state || {}).asr_engine || "whisper", "Whisper")}</select>`)}
        ${field(t("f_wsize"), "f.whisper_size", `<select name="size">${opt("small", "", t("w_small"))}${opt("large-v3", "", t("w_large"))}${opt("turbo", "", t("w_turbo"))}</select>`)}
        ${field(t("f_device"), "f.whisper_device", `<select name="device">${opt("cpu", "", t("d_cpu"))}${opt("cuda", "", t("d_cuda"))}</select>`)}
        ${field(t("language"), "f.language", `<select name="language">${langOptions(T.language)}</select>`)}`, true)}</div>
      <div class="row"><button class="primary" id="go" ${T.vocal_stem ? "" : "disabled"}>${t("recognize")}</button>
        ${T.vocal_stem ? "" : `<span class="warn">${t("no_vocal")} — <a href="#/t/${enc(base)}/separate">${t("to_separate")}</a></span>`}</div>`;
    if (T.qwen_timings) {
      $('#go').parentElement.insertAdjacentHTML("afterend", `<div class="row"><button id="qwen-apply">${t("qwen_apply")}</button><a class="btn" href="#/t/${enc(base)}/timing">${t("qwen_edit")}</a></div><p class="muted">${t("qwen_apply_hint")}</p>`);
      $('#qwen-apply').onclick = () => run(base, "qwen_apply", {});
    }
    const engine = $('#g [name="engine"]'), size = $('#g [name="size"]'), lang = $('#g [name="language"]');
    const updateEngine = () => {
      const qwen = engine.value === "qwen";
      size.disabled = qwen;
      size.style.display = qwen ? "none" : "";
      size.previousElementSibling.style.display = qwen ? "none" : "";
      const unsupported = qwen && ["uk", "be", "sr", "bg"].includes(lang.value);
      $("#go").disabled = !T.vocal_stem || unsupported;
      const textOnly = qwen && lang.value && !["en", "ru", "zh", "yue", "de", "es", "fr", "it", "pt", "ko", "ja"].includes(lang.value);
      $("#asr-warning").textContent = unsupported ? t("qwen_unsupported") : textOnly ? t("qwen_text_only") : "";
    };
    $('#g').insertAdjacentHTML("afterend", '<p id="asr-warning" class="warn"></p>');
    engine.addEventListener("change", updateEngine);
    lang.addEventListener("change", updateEngine);
    updateEngine();
    liveSummary($("#g"));
    $("#go").onclick = () => run(base, "whisper", collect($("#g")));
  },

  align: (p, base) => timingPart(p, base, "align"),
  timing: (p, base) => timingPart(p, base, "timing"),

  async autoTiming(p, base) {
    const st = T.state || {};
    let anchors = T.lrc_anchors;
    try { const cached = JSON.parse(localStorage.getItem("dkm.lrc." + base)); if (anchors && cached?.lrc === anchors.lrc) anchors = cached; } catch {}
    const hasAnchors = !!anchors?.lrc;
    const mode = hasAnchors && st.alignment_mode !== "fresh" ? "anchors" : "fresh";
    p.innerHTML = `<h2>${t("timing_setup")} ${info("step.align")}</h2>
      <div id="g"><div class="fields">
        <label>${LANG === "en" ? "Line markers" : "Метки строк"} <span id="anchor-mode-help"></span></label><select name="mode"><option value="anchors" ${mode === "anchors" ? "selected" : ""} ${hasAnchors ? "" : "disabled"}>${LANG === "en" ? "Use imported" : "Из импорта"}</option><option value="fresh" ${mode === "fresh" ? "selected" : ""}>${LANG === "en" ? "Align from scratch" : "С нуля"}</option></select>
        </div>
      ${group(t("g_params"), null, `
        ${field(t("f_ignore"), "f.align_ignore", `<input name="ignore" placeholder="52.4-53.8,61.6-62.9">`)}
        ${field(t("f_hyphens"), "f.hyphens", `<input type="checkbox" name="hyphens" checked data-on="${t("on_hyphens")}">`)}
        ${field(t("f_dry"), "f.dry_run", `<input type="checkbox" name="dry_run" data-on="${t("on_dry")}">`)}`, false)}</div>
      <div class="warn" id="anchor-issue"></div>
      <details id="timing-lrc-preview" ${hasAnchors ? "open" : ""}><summary>${t("import_lrc_preview")}</summary><div id="lrc-preview"></div></details>
      <div class="row timing-actions"><button class="primary" id="go">${t("align")}</button>${T.stages.aligned ? tip(t("al_warn")) : ""}</div>`;
    if (hasAnchors) previewLineTiming(base, anchors, $('#lrc-preview'));
    const modeSelect = $('#g [name="mode"]'), ignore = $('#g [name="ignore"]');
    const update = () => {
      const use = modeSelect.value === "anchors";
      ignore.disabled = use; if (use) ignore.value = "";
      $('#timing-lrc-preview').hidden = !use;
      let hint = use ? t("timing_anchor_hint") : hasAnchors ? t("timing_fresh_hint") : t("timing_no_anchors");
      const currentLines = T.sheet.split(/\r?\n/).filter(line=>line.trim()).length;
      const importedLines = (anchors?.lrc || "").split(/\r?\n/).reduce((n,line)=>n+(line.replace(/\[[^\]]*\]/g,"").trim() ? [...line.matchAll(/\[\d+:\d+(?:\.\d+)?\]/g)].length : 0),0);
      let issue = !T.vocal_stem ? t("no_vocal") : !use && !T.sheet.trim() ? t("no_sheet") : "";
      if (use && T.anchor_status?.compatible === false) issue = T.anchor_status.message;
      if (use && currentLines !== importedLines && T.anchor_status?.compatible) hint += " " + t("timing_reflow",currentLines,importedLines);
      $('#anchor-mode-help').innerHTML = tip(hint);
      $('#anchor-issue').textContent = issue;
      $('#go').disabled = !!issue || (use && $('#lrc-preview').dataset.valid !== "true");
    };
    modeSelect.onchange = update;
    p.addEventListener("anchor-preview-change", update);
    update();
    $('#go').onclick = () => {
      const use = modeSelect.value === "anchors", params = collect($('#g'));
      return run(base, "align", {...params, use_imported: use,
        ...(use ? {offset: $('[data-lrc-shift]',p).valueAsNumber, scale:$('[data-lrc-scale]',p).valueAsNumber/100} : {})});
    };
  },

  async manualTiming(p, base) {
    const en = LANG === "en";
    p.innerHTML = `<h2>${en ? "Manual timing" : "Ручная правка"} ${info("step.timing")}</h2>
      <div class="timing-progress"><span id="mpct">0%</span><div class="bar" id="mbar"><div></div></div><span class="muted" id="mtxt"></span>${info("f.manual_progress")}</div>
      <div class="row timing-actions"><button class="primary" id="open" ${T.stages.aligned ? "" : "disabled"}>${t("open_tool")}</button>
        ${tip(en ? "Each track has its own editor and port. Opening it again returns to the existing window. Complete the review inside the editor. Closing a slot stops its server; save your edits first." : "У каждого трека свой редактор и порт. Повторное открытие возвращает в то же окно. Завершение проверки — внутри редактора. Крестик останавливает сервер: сначала сохрани правки.")}</div>
      ${T.stages.aligned ? "" : `<p class="muted timing-note">${en ? "Run auto timing first" : "Сначала запусти автотайминг"}</p>`}
      <div class="timing-slots-head"><b>${en ? "Open editors" : "Открытые редакторы"}</b>${tip(en ? "Slot numbers correspond to ports from 8080. Different tracks have independent data. Closing the browser tab does not stop its server." : "Слоты соответствуют портам начиная с 8080. Данные разных треков независимы. Закрытие вкладки браузера не останавливает сервер.")}</div>
      <div id="timing-slots" class="timing-slots" aria-live="polite"></div>`;
    $("#open", p).onclick = e => openTimingEditor(base, e.currentTarget);
    const drawProgress = m => {
      const verified = !!m?.verified;
      $("#mpct", p).textContent = (m?.pct || 0) + "%";
      $("#mpct", p).classList.toggle("ok", verified);
      $("#mbar > div", p).style.width = (m?.pct || 0) + "%";
      $("#mtxt", p).textContent = verified ? (en ? "Reviewed ✓" : "Проверено ✓") : `${m?.done || 0} / ${m?.total || 0} ${en ? "words" : "слов"}`;
    };
    const drawSlots = rows => {
      const host = $("#timing-slots", p);
      const labels = en ? {ready:"Ready", loading:"Loading", queued:"Queued", error:"Error"} : {ready:"Готов", loading:"Загрузка", queued:"В очереди", error:"Ошибка"};
      host.innerHTML = rows.length ? rows.map(row => `<div class="timing-slot ${row.base === base ? "current" : ""}">
        <span class="timing-slot-number">${row.slot ? `№${row.slot}` : "…"}</span>
        <div class="timing-slot-info"><b>${esc(row.base)}</b><span><code>${row.port || "—"}</code><span class="timing-slot-status ${row.status}">${esc(labels[row.status] || row.status)}</span></span></div>
        ${row.status === "ready" ? `<a class="timing-slot-link" href="${esc(row.url)}" data-open-track="${esc(row.base)}" aria-label="${en ? "Open" : "Открыть"} ${esc(row.base)}" title="${en ? "Open" : "Открыть"}">↗</a>` : ""}
        <button class="timing-slot-close" ${row.port ? `data-close-port="${row.port}"` : `data-cancel-job="${esc(row.job)}"`} aria-label="${en ? "Close" : "Закрыть"} ${row.port || esc(row.base)}" title="${en ? "Stop editor" : "Остановить редактор"}">×</button></div>`).join("") : `<span class="muted">${en ? "No open editors" : "Нет открытых редакторов"}</span>`;
      host.querySelectorAll('[data-open-track]').forEach(link => link.onclick = e => {
        e.preventDefault(); openTimingEditor(link.dataset.openTrack);
      });
      host.querySelectorAll('[data-close-port], [data-cancel-job]').forEach(button => button.onclick = async () => {
        button.disabled = true;
        try {
          if (button.dataset.closePort) await api(`/api/timing/sessions/${button.dataset.closePort}`, {method:"DELETE"});
          else await api(`/api/jobs/${button.dataset.cancelJob}/cancel`, {method:"POST"});
          await refresh();
        } catch(e) { alertBox(e.message); button.disabled = false; }
      });
    };
    const refresh = async () => {
      const [rows, fresh] = await Promise.all([api('/api/timing/sessions'), api(`/api/tracks/${enc(base)}`)]);
      if (!p.isConnected || T?.base !== base) return;
      drawSlots(rows);
      drawProgress(fresh.manual);
      T.manual = fresh.manual; T.stages = fresh.stages;
      const tab = document.querySelector('.tabs .tab.active .tmarks');
      if (tab) tab.outerHTML = timingMarks();
    };
    drawProgress(T.manual);
    await refresh();
    const iv = setInterval(async () => {
      if (!p.isConnected || T?.base !== base) return clearInterval(iv);
      try { await refresh(); } catch {}
    }, 3000);
  },

  // subs: the Subtitles tab, look and run together, lives in design.js

  async build(p, base) {
    const g = await api(`/api/tracks/${enc(base)}/gate`);
    const a = T.last_build_args || {};
    const inst = T.instrumentals, cur = (T.state && T.state.instrumental) || a.instrumental || "";
    p.innerHTML = `<h2>${t("bd_title")} ${info("step.build")}</h2>
      ${blockedBox(g.blocked, base)}
      <div id="g">
      ${group(t("g_output"), null, `
        ${field(t("f_inst"), "f.instrumental", `<select name="instrumental"><option value="">${inst.length === 1 ? t("only_one") : t("choose")}</option>${inst.map(n => opt(n, cur, n)).join("")}</select>`)}
        ${field(t("f_endcard"), "f.no_end_card", `<select name="no_end_card"><option value="">${T.slavic ? t("auto_no") : t("auto_yes")}</option><option value="1">${t("no_card")}</option><option value="0">${t("with_card")}</option></select>`)}
        ${field(t("f_720"), "f.auto_720", `<input type="checkbox" name="auto_720" checked data-on="${t("on_720")}">`)}
        ${field(t("f_target"), "f.target_mb", `<input name="target_mb" value="20" data-label="720p">`)}`, true)}
      ${group(t("g_override"), "f.extra_build", ["fx", "glow_sigma", "glow_gain", "glow_colour", "audio_kbps", "lyrics_end", "title_seconds", "promo_seconds", "fade", "tail_black"]
        .map(k => field(k, null, `<input name="${k}" placeholder="${esc(a[k] ?? t("from_style"))}" data-label="${k}">`)).join(""))}
      </div>
      <div class="row"><button class="primary" id="go" ${g.blocked.length ? "disabled" : ""}>${t("build")}</button>
        <span class="muted">${t("bd_note", esc(T.style || "—"))}</span></div>`;
    liveSummary($("#g"));
    $("#go").onclick = async () => {
      const prm = collect($("#g"));
      prm.no_end_card = prm.no_end_card === "" ? null : prm.no_end_card === "1";
      if (prm.instrumental) await api(`/api/tracks/${enc(base)}/state`, { method: "POST", body: { instrumental: prm.instrumental } });
      run(base, "build", prm);
    };
  },

  async outputs(p, base) {
    p.innerHTML = `<h2>${t("out_title")} ${info("step.outputs")}</h2>
      ${T.outputs.length ? `<table class="out">${T.outputs.map(o => `<tr><td>${esc(o.name)}</td><td class="muted">${o.mb} ${t("mb")}</td><td class="muted">${o.time}</td>
        <td><a class="btn small" href="${fileLink(base, o.name)}">${t("download")}</a></td></tr>`).join("")}</table>` : `<p class="muted">${t("no_outputs")}</p>`}
      <h2 style="margin-top:16px">${t("subs_text")}</h2>
      <div class="row">
        <a class="btn small" href="${fileLink(base, "lyrics/" + base + " (Karaoke).ass")}">Karaoke .ass</a>
        <a class="btn small" href="${fileLink(base, "lyrics/" + base + " (Aegisub).ass")}">Aegisub .ass</a>
        <a class="btn small" href="${fileLink(base, "lyrics/" + base + " (Lyrics File).txt")}">${t("lyrics_txt")}</a></div>`;
  },
};

function alertBox(msg) {
  const h = document.createElement("div");
  h.className = "blocked"; h.textContent = msg;
  $("#pane").prepend(h);
  setTimeout(() => h.remove(), 8000);
}

(async () => {
  await setLang(LANG);
  $("#uilang").onchange = async e => { await setLang(e.target.value); route(); };
  pollQueue();
  route();
})();
