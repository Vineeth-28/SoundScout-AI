/* SoundScout AI — minimal sound-discovery dashboard.
   Two views (Sounds, Favorites). No frameworks, no build step. */

"use strict";

/* ------------------------------ helpers ------------------------------ */
function esc(v) {
    return String(v == null ? "" : v)
        .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}
function truncate(v, n) {
    const s = String(v == null ? "" : v);
    return s.length > n ? s.slice(0, n - 1) + "…" : s;
}
function apiUrl(path) { return (location.origin || "") + path; }
async function j(path) {
    const r = await fetch(apiUrl(path), { headers: { "Accept": "application/json" } });
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
}
let _toastTimer = null;
function toast(msg) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(_toastTimer);
    _toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
}
const GENRE_COLORS = {
    "uk garage": "#7c5cff", "uk bass": "#22d3ee", "dubstep": "#ff5c6c",
    "riddim": "#3ddc84", "trap": "#ffb020", "baile funk": "#ff5c9d"
};
function genreColor(name) {
    const k = String(name || "").toLowerCase();
    for (const g in GENRE_COLORS) if (k.includes(g)) return GENRE_COLORS[g];
    return "#8b8fa3";
}

/* ------------------------ external sound sources ---------------------- */
/* Templates come from /api/sound-sites (unit-tested server-side). */
let SOUND_SITES = {
    freesound: "https://freesound.org/search/?q={q}",
    looperman: "https://www.looperman.com/loops/search?query={q}"
};
function currentQuery() {
    const local = (document.getElementById("q") || {}).value || "";
    const global = (document.getElementById("global-q") || {}).value || "";
    return (local || global).trim();
}
function openSite(site) {
    const tpl = SOUND_SITES[site];
    if (!tpl) { toast("Unknown source"); return; }
    const q = currentQuery();
    window.open(tpl.replace("{q}", encodeURIComponent(q)), "_blank", "noopener");
    toast((site === "freesound" ? "Freesound" : "Looperman") + (q ? " — “" + q + "”" : ""));
}
async function loadSoundSources() {
    try {
        const d = await j("/api/sound-sites");
        if (d.sites) SOUND_SITES = d.sites;
        renderCategories(d.categories || []);
    } catch (e) { /* keep the built-in fallbacks */ }
}
function renderCategories(cats) {
    const box = document.getElementById("categories");
    if (!box || !cats.length) return;
    box.innerHTML = cats.map(c =>
        `<button class="chip" onclick="pickCategory(${JSON.stringify(c.query)})">${esc(c.label)}</button>`
    ).join("");
}
function pickCategory(query) {
    const field = document.getElementById("q");
    if (field) field.value = query;
    searchMine();
}

/* ------------------------------- router ------------------------------- */
const VIEW_LOADERS = {
    sounds: () => { loadResults(); loadStatus(); },
    favorites: () => { loadFavorites(); }
};
function navigate(name) {
    if (!document.getElementById("view-" + name)) name = "sounds";
    document.querySelectorAll(".side-link, .bottom-nav a").forEach(a =>
        a.classList.toggle("active", a.getAttribute("data-view") === name));
    document.querySelectorAll(".view-panel").forEach(p =>
        p.classList.toggle("active", p.id === "view-" + name));
    try { history.replaceState(null, "", "#" + name); } catch (e) { /* ignore */ }
    toggleSidebar(false);
    window.scrollTo(0, 0);
    const fn = VIEW_LOADERS[name];
    if (fn) fn();
}
function toggleSidebar(force) {
    const sb = document.getElementById("sidebar");
    const sc = document.getElementById("scrim");
    if (!sb) return;
    const open = (typeof force === "boolean") ? force : !sb.classList.contains("open");
    sb.classList.toggle("open", open);
    if (sc) sc.classList.toggle("open", open);
}

/* ------------------------------ searches ------------------------------ */
async function loadResults() {
    const q = ((document.getElementById("q") || {}).value || "").trim();
    const box = document.getElementById("results");
    const count = document.getElementById("count");
    if (!box) return;
    box.innerHTML = '<div class="skeleton block"></div>';
    let d;
    try {
        d = await j("/api/findings?limit=60&sort=newest" + (q ? "&q=" + encodeURIComponent(q) : ""));
    } catch (e) {
        box.innerHTML = '<p class="muted">Could not load your discoveries.</p>';
        return;
    }
    const list = d.findings || [];
    if (count) count.textContent = list.length ? list.length + " shown" : "";
    box.innerHTML = list.length
        ? list.map(findingCard).join("")
        : '<p class="muted">Nothing found yet' + (q ? " for “" + esc(q) + "”" : "") +
          '. Use Freesound / Looperman above to preview sounds on the source site.</p>';
}
function searchMine() { navigate("sounds"); loadResults(); }
function globalSearch(e) {
    if (e) e.preventDefault();
    const g = ((document.getElementById("global-q") || {}).value || "").trim();
    const field = document.getElementById("q");
    if (field) field.value = g;
    navigate("sounds");
    loadResults();
    return false;
}

async function loadFavorites() {
    const box = document.getElementById("fav-results");
    const count = document.getElementById("fav-count");
    if (!box) return;
    box.innerHTML = '<div class="skeleton block"></div>';
    let d;
    try { d = await j("/api/findings?bookmarked=1&limit=100&sort=newest"); }
    catch (e) { box.innerHTML = '<p class="muted">Could not load favorites.</p>'; return; }
    const list = d.findings || [];
    if (count) count.textContent = list.length ? list.length + " saved" : "";
    box.innerHTML = list.length
        ? list.map(findingCard).join("")
        : '<p class="muted">No favorites yet — tap ☆ on a discovery.</p>';
}

/* ------------------------------- cards -------------------------------- */
function findingCard(f) {
    const on = !!f.bookmarked;
    const free = f.free_status || "unknown";
    const name = f.genre || f.category || "general";
    const color = genreColor(name);
    const meta = [];
    if (f.category) meta.push(`<span class="tag">${esc(f.category)}</span>`);
    meta.push(`<span class="tag free-${esc(free)}">${esc(free)}</span>`);
    if (f.price) meta.push(`<span>${esc(f.price)}</span>`);
    if (f.producer) meta.push(`<span class="muted">by ${esc(f.producer)}</span>`);
    if (f.sample_count) meta.push(`<span class="muted">${esc(f.sample_count)} samples</span>`);
    if (f.license) meta.push(`<span class="tag lic">${esc(f.license)}</span>`);
    if (f.date_discovered) meta.push(`<span class="muted">${esc(f.date_discovered)} UTC</span>`);
    return `<div class="finding-card" style="--gc:${color}">
        <div class="row-between">
            <h4>${esc(truncate(f.title, 110))}</h4>
            <div class="card-actions">
                <a class="get-btn" href="${esc(f.source_url)}" target="_blank" rel="noopener"
                   title="Open the original page to preview and download">Get ↗</a>
                <button class="bm-btn ${on ? "bm-on" : ""}" title="favorite" aria-label="favorite"
                        onclick="toggleBookmark(${esc(f.id)}, this)">${on ? "★" : "☆"}</button>
            </div>
        </div>
        <div class="tags-row"><span class="genre-chip" style="--gc:${color}">${esc(name)}</span></div>
        <p class="description">${esc(truncate(f.description || "", 240))}</p>
        <div class="meta">${meta.join("")}</div>
        <a class="src" href="${esc(f.source_url)}" target="_blank" rel="noopener">${esc(truncate(f.source_url, 90))}</a>
    </div>`;
}

async function toggleBookmark(id, btn) {
    if (id == null) return;
    try {
        const r = await fetch(apiUrl("/api/bookmark"), {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ id: id })
        });
        const d = await r.json();
        if (!r.ok || !d.success) { toast("Could not update favorite"); return; }
        if (btn) {
            btn.textContent = d.bookmarked ? "★" : "☆";
            btn.classList.toggle("bm-on", !!d.bookmarked);
        }
        toast(d.bookmarked ? "Added to favorites" : "Removed from favorites");
        const fav = document.getElementById("view-favorites");
        if (fav && fav.classList.contains("active")) loadFavorites();
    } catch (e) { toast("Could not update favorite"); }
}

/* ------------------------------ status -------------------------------- */
function money(v) { return v == null ? "₹—" : "₹" + Number(v).toFixed(2); }
async function loadStatus() {
    let st, stats;
    try { st = await j("/api/status"); } catch (e) { st = null; }
    try { stats = await j("/api/stats"); } catch (e) { stats = null; }

    const state = (st && st.state) || "Idle";
    const badge = document.getElementById("state-badge");
    const side = document.getElementById("side-status");
    if (badge) { badge.textContent = state; badge.className = "status-badge st-" + state.toLowerCase(); }
    if (side) side.textContent = state;

    const w = stats && stats.weekly_spend;
    const text = w ? `${money(w.spent_inr)} / ${money(w.limit_inr)} this week`
                   : "budget unavailable";
    const pill = document.getElementById("side-budget");
    if (pill) pill.textContent = text;
    const line = document.getElementById("status-line");
    if (line) {
        const tot = (st && st.totals) || {};
        line.textContent = (tot.findings != null ? tot.findings + " discoveries · " : "") + text;
    }
}

/* ------------------------------- boot --------------------------------- */
document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll('[data-view]').forEach(a => {
        a.addEventListener("click", (ev) => {
            if (a.tagName === "A") ev.preventDefault();
            navigate(a.getAttribute("data-view"));
        });
    });
    const menu = document.getElementById("menu-btn");
    if (menu) menu.addEventListener("click", () => toggleSidebar());
    const q = document.getElementById("q");
    if (q) q.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); searchMine(); } });

    loadSoundSources();
    const hash = (location.hash || "").replace("#", "");
    navigate(hash || "sounds");
});
