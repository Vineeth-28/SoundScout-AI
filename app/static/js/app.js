// SoundScout AI — dashboard client. Polls the DB-backed API and renders a
// premium, mobile-first music-intelligence view (KPIs, live progress, charts,
// discovery cards, filters). No framework, no build step, no dependencies.

let POLL_MS = 3000;
let lastState = null;
let timer = null;

// Genre accent palette (kept in sync with --g-* CSS variables).
const GENRE_HEX = {
    'UK Garage': '#8b5cf6',
    'UK Bass': '#22d3ee',
    'Dubstep': '#ff5c6c',
    'Riddim': '#35d07f',
    'Trap': '#f5a623',
    'Baile Funk': '#ff7ac4',
    _default: '#8b8ba7',
};

document.addEventListener('DOMContentLoaded', () => {
    initShell();
    initFilterControls();
    initPackControls();
    loadCategories();
    loadTopics();
    refreshStatus();
    loadFindings();
    loadStats();
    loadRail();
    schedulePoll();
});

// ----------------------------------------------------------------- helpers
function apiUrl(path) {
    if (/^[a-z]+:\/\//i.test(path)) return path;
    return (location.origin || '') + path;
}
async function j(url, opts) {
    const r = await fetch(apiUrl(url), opts);
    if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
    return r.json();
}
function esc(s) {
    return String(s == null ? '' : s)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
}
function truncate(s, n) {
    s = String(s == null ? '' : s);
    return s.length > n ? s.slice(0, n - 1) + '…' : s;
}
function fmtElapsed(sec) {
    if (sec == null) return '-';
    const s = Math.max(0, Math.floor(sec));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const ss = s % 60;
    if (h > 0) return `${h}h ${m}m`;
    return `${m}m ${String(ss).padStart(2, '0')}s`;
}
function toast(msg) {
    const el = document.getElementById('toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove('show'), 2200);
}
function genreColor(name) {
    return GENRE_HEX[name] || GENRE_HEX._default;
}

// --------------------------------------------------------------- chrome
function initShell() {
    const sidebar = document.getElementById('sidebar');
    const scrim = document.getElementById('scrim');
    const menuBtn = document.getElementById('menu-btn');
    if (menuBtn && sidebar) {
        menuBtn.addEventListener('click', () => {
            const open = sidebar.classList.toggle('open');
            if (scrim) scrim.classList.toggle('open', open);
        });
    }
    if (scrim && sidebar) {
        scrim.addEventListener('click', () => {
            sidebar.classList.remove('open');
            scrim.classList.remove('open');
        });
    }
    document.querySelectorAll('[data-view]').forEach(el =>
        el.addEventListener('click', (e) => {
            e.preventDefault();
            navigate(el.getAttribute('data-view'));
        }));
    const hash = (location.hash || '').replace('#', '');
    navigate(hash || 'overview');
}

const VIEW_LOADERS = {
    overview: () => { refreshStatus(); loadStats(); loadRail(); loadOverviewExtras(); },
    search: () => { loadFindings(); },
    packs: () => { loadPacks(); },
    trends: () => { loadTrends(); },
    analyzer: () => { loadAnalyzer(); },
    library: () => { loadLibrary(); },
    radar: () => { loadRadar(); },
    favorites: () => { loadBookmarked(); },
    history: () => { loadSessions(); loadRuns(); },
    reports: () => { loadReports(); },
    settings: () => { loadSettings(); },
};

function navigate(name) {
    if (!document.getElementById('view-' + name)) name = 'overview';
    document.querySelectorAll('.side-link, .bottom-nav a').forEach(a =>
        a.classList.toggle('active', a.getAttribute('data-view') === name));
    document.querySelectorAll('.view-panel').forEach(p =>
        p.classList.toggle('active', p.id === 'view-' + name));
    try { history.replaceState(null, '', '#' + name); } catch (e) { /* ignore */ }
    const sidebar = document.getElementById('sidebar');
    const scrim = document.getElementById('scrim');
    if (sidebar) sidebar.classList.remove('open');
    if (scrim) scrim.classList.remove('open');
    window.scrollTo(0, 0);
    const fn = VIEW_LOADERS[name];
    if (fn) fn();
}

// ---- find sounds on official catalogues (deep links, new tab) -----------
const SOUND_SITES = {
    freesound: q => 'https://freesound.org/search/?q=' + encodeURIComponent(q),
    loopmasters: q => 'https://www.loopmasters.com/search?q=' + encodeURIComponent(q),
    splice: q => 'https://splice.com/sounds/search?q=' + encodeURIComponent(q),
    looperman: q => 'https://www.looperman.com/loops/search?query=' + encodeURIComponent(q),
};

function soundQuery() {
    const pick = id => ((document.getElementById(id) || {}).value || '').trim();
    return pick('sound-q') || pick('nl-q') || pick('f-q') ||
           ((document.getElementById('global-q') || {}).value || '').trim();
}

function openSoundSite(site) {
    const fn = SOUND_SITES[site];
    if (!fn) return;
    const q = soundQuery();
    window.open(fn(q), '_blank', 'noopener');
    toast('Opening ' + site + (q ? ' for “' + q + '”' : ''));
}

// ---- in-app Freesound search (free / CC-licensed) ----------------------
async function runFreesoundSearch() {
    const q = soundQuery();
    const out = document.getElementById('freesound-results');
    if (!out) return;
    if (!q) { toast('Type a search term first'); return; }
    out.innerHTML = '<div class="skeleton block"></div>';
    let d;
    try { d = await j('/api/freesound?q=' + encodeURIComponent(q) + '&limit=12'); }
    catch (e) { out.innerHTML = '<p class="muted">Freesound search failed.</p>'; return; }
    if (!d.configured) {
        out.innerHTML = '<p class="muted">' + esc(d.message || 'Freesound is not configured.') + '</p>';
        return;
    }
    if (d.error) { out.innerHTML = '<p class="muted">Freesound: ' + esc(d.error) + '</p>'; return; }
    const list = d.results || [];
    if (!list.length) {
        out.innerHTML = '<p class="muted">No sounds found for “' + esc(q) + '”.</p>';
        return;
    }
    out.innerHTML = '<div class="fs-head muted">' + list.length +
        ' free/CC sound(s) — previews stream from Freesound</div>' +
        list.map(freesoundCard).join('');
}

function freesoundCard(r) {
    const dur = r.duration ? r.duration + 's' : '';
    const tags = (r.tags || []).map(t => `<span class="tag">${esc(t)}</span>`).join('');
    const audio = r.preview
        ? `<audio controls preload="none" src="${esc(r.preview)}"></audio>` : '';
    return `<div class="fs-card">
        <div class="row-between">
            <h4>${esc(r.name)}</h4>
            <a class="get-btn" href="${esc(r.page)}" target="_blank" rel="noopener"
               title="Open the sound page on Freesound">Open ↗</a>
        </div>
        <div class="meta">
            <span class="muted">by ${esc(r.username)}</span>
            ${dur ? `<span>${esc(dur)}</span>` : ''}
            <span class="tag lic">${esc(r.license)}</span>
        </div>
        ${tags ? `<div class="tags-row">${tags}</div>` : ''}
        ${audio}
    </div>`;
}

// ---- global search + Find Me a Sound ------------------------------------
function globalSearch(e) {
    if (e) e.preventDefault();
    const q = ((document.getElementById('global-q') || {}).value || '').trim();
    navigate('search');
    const fq = document.getElementById('f-q');
    if (fq) fq.value = q;
    loadFindings();
    return false;
}
function openFind() {
    const m = document.getElementById('find-modal');
    if (m) { m.classList.add('open'); const q = document.getElementById('find-q'); if (q) q.focus(); }
}
function closeFind() {
    const m = document.getElementById('find-modal');
    if (m) m.classList.remove('open');
}
async function runFind() {
    const q = ((document.getElementById('find-q') || {}).value || '').trim();
    const msg = document.getElementById('find-msg');
    const res = document.getElementById('find-results');
    if (!q) { if (msg) msg.textContent = 'Describe a sound first.'; return; }
    if (msg) msg.textContent = 'interpreting…';
    if (res) res.innerHTML = '<div class="skeleton block"></div>';
    try {
        const d = await j('/api/search/nl?limit=12&q=' + encodeURIComponent(q));
        const list = d.findings || [];
        if (msg) msg.textContent = list.length ? `${list.length} match(es)` : 'no matches yet';
        if (res) res.innerHTML = list.length
            ? renderParsed(d.parsed, d.count) + list.map(findingCard).join('')
            : '<p class="muted">No matches yet — try broader words.</p>';
    } catch (e) {
        if (msg) msg.textContent = 'error: ' + e.message;
        if (res) res.innerHTML = '';
    }
}

// ---- right rail ----------------------------------------------------------
async function loadRail() {
    const el = document.getElementById('rail-bookmarks');
    if (!el) return;
    let d;
    try { d = await j('/api/findings?bookmarked=1&limit=5&sort=newest'); } catch (e) { return; }
    const list = d.findings || [];
    el.innerHTML = list.length ? list.map(f => `
        <div class="rail-item">
            <b>${esc(truncate(f.title, 46))}</b>
            <div class="muted">${esc(f.category || '')}</div>
            <a href="${esc(f.source_url)}" target="_blank" rel="noopener">open source ↗</a>
        </div>`).join('') : '<p class="muted">Nothing bookmarked yet.</p>';
}

// ---- settings & budget ---------------------------------------------------
async function loadSettings() {
    let st;
    try { st = await j('/api/stats'); } catch (e) { return; }
    const s = st.weekly_spend;
    if (!s) return;
    setText('set-spent', '₹' + Number(s.spent_inr || 0).toFixed(2));
    setText('set-remaining', '₹' + Number(s.remaining_inr || 0).toFixed(2));
    setText('set-cap', '₹' + Math.round(s.limit_inr || 0));
    setText('set-calls', s.calls || 0);
    const pct = s.limit_usd ? Math.min(100, Math.round((s.spent_usd / s.limit_usd) * 100)) : 0;
    const fill = document.getElementById('budget-fill');
    if (fill) fill.style.width = pct + '%';
}

function toggleStart() {
    const body = document.getElementById('start-body');
    const btn = document.getElementById('start-toggle');
    if (!body) return;
    const open = body.style.display === 'none' || !body.style.display;
    body.style.display = open ? 'block' : 'none';
    if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
}
function toggleFilters() {
    const el = document.getElementById('adv-filters');
    const btn = document.getElementById('filters-toggle');
    const open = el.classList.toggle('open');
    if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
}
function initFilterControls() {
    ['f-category', 'f-free', 'f-verified', 'f-date', 'f-sort', 'f-genre', 'f-sound'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.addEventListener('change', loadFindings);
    });
    ['f-maxprice', 'f-score', 'f-tag', 'f-creator', 'f-source'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.addEventListener('change', loadFindings);
    });
    const q = document.getElementById('f-q');
    if (q) q.addEventListener('keydown', e => { if (e.key === 'Enter') loadFindings(); });
    const nlq = document.getElementById('nl-q');
    if (nlq) nlq.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); runNlSearch(); } });
    const bm = document.getElementById('f-bookmarked');
    if (bm) bm.addEventListener('change', loadFindings);
}

// ---- natural-language discovery search ----------------------------------
async function runNlSearch() {
    const q = ((document.getElementById('nl-q') || {}).value || '').trim();
    const parsedEl = document.getElementById('nl-parsed');
    const out = document.getElementById('saved-findings');
    if (!q) { if (parsedEl) parsedEl.innerHTML = ''; return; }
    if (parsedEl) parsedEl.innerHTML = '<span class="muted">interpreting…</span>';
    if (out) out.innerHTML = '<div class="skeleton block"></div>';
    let d;
    try { d = await j('/api/search/nl?q=' + encodeURIComponent(q) + '&limit=30'); }
    catch (e) { if (parsedEl) parsedEl.innerHTML = '<span class="muted">search error</span>'; return; }
    if (parsedEl) parsedEl.innerHTML = renderParsed(d.parsed, d.count);
    const list = d.findings || [];
    if (out) out.innerHTML = list.length
        ? list.map(findingCard).join('')
        : '<p class="muted">No matches — try broader wording.</p>';
    setText('saved-count', list.length ? `(${list.length} interpreted)` : '');
}
function renderParsed(parsed, count) {
    if (!parsed) return '';
    const chips = [];
    (parsed.genres || []).forEach(g => chips.push(`<span class="filter-pill">genre: ${esc(g)}</span>`));
    (parsed.categories || []).forEach(c => chips.push(`<span class="filter-pill">type: ${esc(c)}</span>`));
    if (parsed.free) chips.push('<span class="filter-pill">free only</span>');
    (parsed.keywords || []).slice(0, 8).forEach(k => chips.push(`<span class="tag">${esc(k)}</span>`));
    const head = `<span class="muted">interpreted → ${count} match(es)</span>`;
    return head + ' ' + chips.join(' ');
}

// ---------------------------------------------------------------- status
async function refreshAll() {
    await refreshStatus();
    await loadFindings();
    await loadRuns();
    await loadSessions();
    await loadReports();
}
function schedulePoll() {
    if (timer) clearInterval(timer);
    timer = setInterval(refreshStatus, POLL_MS);
}

async function refreshStatus() {
    let s;
    try { s = await j('/api/status'); }
    catch (e) {
        document.getElementById('foot-updated').textContent = 'API error: ' + e.message;
        return;
    }
    const running = !!s.running || (s.state || '').toLowerCase() === 'running';

    const badge = document.getElementById('state-badge');
    const stateCls = { Running: 'st-running', Completed: 'st-completed', Stopped: 'st-stopped',
                       Failed: 'st-failed', Idle: 'st-idle' }[s.state] || 'st-idle';
    badge.textContent = s.state || 'Idle';
    badge.className = 'status-badge ' + stateCls;
    const sp = document.getElementById('status-pill');
    if (sp) { sp.textContent = s.state || 'Idle'; sp.className = 'pill ' + stateCls; }
    setText('side-status', s.state || 'Idle');
    setText('rail-status', s.state || 'Idle');
    setText('rail-progress', s.running ? (s.progress || 'running…') : (s.last_run_state || 'idle'));

    document.getElementById('round').textContent =
        s.total_rounds ? `${s.round_number || 0}/${s.total_rounds}` : '-';
    document.getElementById('topic').textContent = s.current_topic || '-';
    document.getElementById('category').textContent = s.current_category || '-';
    document.getElementById('phase').textContent = s.phase || '-';

    const ses = s.session || {};
    document.getElementById('searches').textContent = ses.searches_completed ?? 0;
    document.getElementById('sources').textContent = ses.sources_processed ?? 0;
    document.getElementById('discovered').textContent = ses.findings_discovered ?? 0;
    document.getElementById('saved').textContent = ses.new_findings_saved ?? 0;
    document.getElementById('duplicates').textContent = ses.duplicates_skipped ?? 0;
    document.getElementById('rejected').textContent = ses.irrelevant_rejected ?? 0;
    document.getElementById('errors').textContent = ses.errors ?? 0;
    document.getElementById('started').textContent = s.started_at ? s.started_at + ' UTC' : '-';
    document.getElementById('elapsed').textContent = fmtElapsed(s.elapsed_seconds);

    const totals = s.totals || {};
    setText('kpi-total', totals.findings ?? 0);
    setText('kpi-today', totals.new_today ?? 0);
    setText('kpi-bookmarked', totals.bookmarked ?? 0);

    document.getElementById('schedule').textContent =
        s.scheduled ? (s.next_run_at || '-') : 'Daily 00:00 IST';
    const prog = s.progress || 'idle';
    const det = (s.detail && s.detail !== prog) ? ' — ' + s.detail : '';
    document.getElementById('progress').textContent = prog + det;
    updateProgressBar(s);

    // Buttons reflect the live session.
    const runBtn = document.getElementById('run-btn');
    const stopBtn = document.getElementById('stop-btn');
    if (running) {
        runBtn.disabled = true;
        stopBtn.disabled = !!s.stop_requested;
        if (s.stop_requested) document.getElementById('run-msg').textContent = 'stopping…';
    } else {
        runBtn.disabled = false;
        stopBtn.disabled = true;
    }

    const eb = document.getElementById('error-box');
    if (s.last_error) { eb.style.display = 'block'; eb.textContent = '⚠ ' + s.last_error; }
    else { eb.style.display = 'none'; }

    document.getElementById('foot-updated').textContent = 'updated ' + new Date().toLocaleTimeString();
    renderRounds(s.current_rounds || []);

    if (running && lastState !== 'Running') { POLL_MS = 2000; schedulePoll(); }
    if (!running && lastState === 'Running') {
        POLL_MS = 3000; schedulePoll();
        loadFindings(); loadRuns(); loadReports(); loadStats();
    }
    if (running) loadFindings();
    lastState = s.state;
}

function setText(id, value) {
    const el = document.getElementById(id);
    if (el) el.textContent = value;
}

function updateProgressBar(s) {
    const fill = document.getElementById('progress-fill');
    if (!fill) return;
    let pct = 0;
    if (s.running && s.total_rounds) {
        pct = Math.min(100, Math.round(((s.round_number || 0) / s.total_rounds) * 100));
    } else if (s.state === 'Completed') {
        pct = 100;
    }
    fill.style.width = pct + '%';
    fill.style.opacity = s.state === 'Idle' ? '0.25' : '1';
}

function renderRounds(rounds) {
    const body = document.getElementById('rounds-body');
    if (!rounds.length) {
        body.innerHTML = '<tr><td colspan="10" class="muted">No active run.</td></tr>';
        return;
    }
    body.innerHTML = rounds.map(r => `
        <tr>
            <td>${esc(r.round_number)}</td>
            <td>${esc(r.topic)}</td>
            <td>${esc(r.category)}</td>
            <td class="s-${esc((r.status || '').toLowerCase())}">${esc(r.status)}</td>
            <td>${esc(r.sources_discovered)}</td>
            <td>${esc(r.sources_fetched)}</td>
            <td>${esc(r.findings_accepted)}</td>
            <td>${esc(r.findings_rejected)}</td>
            <td>${esc(r.findings_duplicate)}</td>
            <td>${esc(r.errors)}</td>
        </tr>`).join('');
}

// ------------------------------------------------------------- overview stats
async function loadStats() {
    let d;
    try { d = await j('/api/stats'); } catch (e) { return; }
    const genres = d.genres || [];
    const quality = d.quality || [];
    const activity = d.activity || [];

    setText('kpi-quality', avgQuality(quality));
    setText('kpi-week', activity.slice(-7).reduce((a, x) => a + (x.accepted || 0), 0));
    const spend = d.weekly_spend;
    if (spend) {
        const spent = Number(spend.spent_inr || 0);
        const cap = Math.round(spend.limit_inr || 0);
        const rem = Number(spend.remaining_inr || 0);
        setText('kpi-spend', '₹' + spent.toFixed(2));
        setText('kpi-spend-sub', `of ₹${cap} · ${spend.calls || 0} calls`);
        setText('kpi-remaining', '₹' + rem.toFixed(0));
        setText('budget-pill', `₹${spent.toFixed(2)} / ₹${cap}`);
        setText('side-budget', `₹${rem.toFixed(0)} left this week`);
    }
    try {
        const pk = await j('/api/samplepacks?limit=500');
        setText('kpi-packs', pk.count || 0);
    } catch (e) { /* non-fatal */ }

    const gt = genres.reduce((sum, g) => sum + (g.count || 0), 0);
    setText('genre-total', gt ? `${gt} total` : '');

    document.getElementById('genre-chart').innerHTML = genreChart(genres);
    document.getElementById('quality-chart').innerHTML = qualityChart(quality);
    document.getElementById('activity-chart').innerHTML = activityChart(activity);
}

function avgQuality(hist) {
    let total = 0, weighted = 0;
    hist.forEach(b => {
        total += b.count || 0;
        weighted += (b.count || 0) * (((b.lo || 0) + (b.hi || 0)) / 2);
    });
    return total ? (weighted / total).toFixed(1) : '—';
}

function genreChart(rows) {
    if (!rows || !rows.length) return '<div class="chart-empty">No findings yet.</div>';
    const data = rows.slice().sort((a, b) => b.count - a.count).slice(0, 8);
    const max = Math.max(...data.map(d => d.count), 1);
    const rowH = 26, pad = 6, labelW = 106, barMax = 150, H = data.length * rowH + pad * 2;
    let s = `<svg viewBox="0 0 320 ${H}" role="img" aria-label="Genre distribution">`;
    data.forEach((d, i) => {
        const y = pad + i * rowH;
        const w = Math.max(3, Math.round((d.count / max) * barMax));
        const color = genreColor(d.genre);
        s += `<text class="gbar-label" x="0" y="${y + 15}">${esc(truncate(d.genre, 15))}</text>`;
        s += `<rect x="${labelW}" y="${y + 3}" width="${barMax}" height="15" rx="7" fill="#22222f"/>`;
        s += `<rect x="${labelW}" y="${y + 3}" width="${w}" height="15" rx="7" fill="${color}"/>`;
        s += `<text class="gbar-count" x="${labelW + barMax + 8}" y="${y + 15}">${d.count}</text>`;
    });
    return s + '</svg>';
}

function qualityChart(hist) {
    if (!hist || !hist.length) return '<div class="chart-empty">No findings yet.</div>';
    const max = Math.max(...hist.map(h => h.count), 1);
    const W = 320, H = 168, padL = 10, padB = 24, padT = 16;
    const plotH = H - padT - padB;
    const bw = (W - padL * 2) / hist.length;
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Quality distribution">`;
    s += `<line class="chart-grid-line" x1="${padL}" y1="${padT + plotH}" x2="${W - padL}" y2="${padT + plotH}"/>`;
    hist.forEach((h, i) => {
        const bh = Math.round((h.count / max) * plotH);
        const x = padL + i * bw + bw * 0.16;
        const w = bw * 0.68;
        const y = padT + plotH - bh;
        s += `<rect x="${x.toFixed(1)}" y="${y}" width="${w.toFixed(1)}" height="${Math.max(2, bh)}" rx="5" fill="#6366f1" opacity="${0.45 + 0.55 * (h.count / max)}"/>`;
        s += `<text class="axis-label" x="${(x + w / 2).toFixed(1)}" y="${padT + plotH + 15}" text-anchor="middle">${h.lo}–${h.hi}</text>`;
        if (h.count) s += `<text class="gbar-count" x="${(x + w / 2).toFixed(1)}" y="${y - 4}" text-anchor="middle">${h.count}</text>`;
    });
    return s + '</svg>';
}

function activityChart(rows) {
    const data = (rows || []).slice(-30);
    if (!data.length) return '<div class="chart-empty">No research runs yet.</div>';
    const max = Math.max(...data.map(d => d.accepted), 1);
    const W = 320, H = 168, padL = 10, padB = 24, padT = 18;
    const plotH = H - padT - padB;
    const slot = (W - padL * 2) / data.length;
    const bw = Math.min(26, Math.max(4, slot * 0.6));
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Research activity">`;
    s += `<line class="chart-grid-line" x1="${padL}" y1="${padT + plotH}" x2="${W - padL}" y2="${padT + plotH}"/>`;
    data.forEach((d, i) => {
        const bh = Math.max(2, Math.round((d.accepted / max) * plotH));
        const x = padL + i * slot + (slot - bw) / 2;
        const y = padT + plotH - bh;
        s += `<rect x="${x.toFixed(1)}" y="${y}" width="${bw.toFixed(1)}" height="${bh}" rx="4" fill="#22d3ee" opacity="0.85"/>`;
        if (d.accepted) {
            s += `<text class="gbar-count" x="${(x + bw / 2).toFixed(1)}" y="${y - 4}" text-anchor="middle">${esc(d.accepted)}</text>`;
        }
        if (data.length <= 16 || i % 5 === 0) {
            s += `<text class="axis-label" x="${(x + bw / 2).toFixed(1)}" y="${padT + plotH + 15}" text-anchor="middle">${esc((d.day || '').slice(5))}</text>`;
        }
    });
    return s + '</svg>';
}

// -------------------------------------------------------------- findings
async function loadCategories() {
    let cats = { categories: [], counts: [] };
    try { cats = await j('/api/categories'); } catch (e) { /* non-fatal */ }
    let topics = { genres: [], resource_types: [] };
    try { topics = await j('/api/topics'); } catch (e) { /* non-fatal */ }

    const counts = {};
    (cats.counts || []).forEach(c => { counts[c.category] = c.count; });
    const sel = document.getElementById('f-category');
    const known = new Set();
    function addGroup(label, names) {
        if (!names || !names.length) return;
        const og = document.createElement('optgroup');
        og.label = label;
        names.forEach(n => {
            known.add(n);
            const o = document.createElement('option');
            o.value = n;
            o.textContent = `${n} (${counts[n] || 0})`;
            og.appendChild(o);
        });
        sel.appendChild(og);
    }
    addGroup('Genres', topics.genres);
    addGroup('Resource types', topics.resource_types);
    const extra = (cats.categories || []).map(c => c.name).filter(n => !known.has(n));
    addGroup('Other', extra);

    fillSelect('f-genre', topics.genres || []);
    fillSelect('f-sound', topics.resource_types || []);
}

function fillSelect(id, names) {
    const sel = document.getElementById(id);
    if (!sel || sel.options.length > 1) return;
    names.forEach(n => {
        const o = document.createElement('option');
        o.value = n; o.textContent = n; sel.appendChild(o);
    });
}

function filterParams() {
    const p = new URLSearchParams();
    const q = document.getElementById('f-q').value.trim();
    const cat = document.getElementById('f-category').value;
    const date = document.getElementById('f-date').value;
    const free = document.getElementById('f-free').value;
    const verified = document.getElementById('f-verified').value;
    const maxprice = document.getElementById('f-maxprice').value;
    const score = document.getElementById('f-score').value;
    const tag = document.getElementById('f-tag').value.trim();
    const genre = (document.getElementById('f-genre') || {}).value || '';
    const sound = (document.getElementById('f-sound') || {}).value || '';
    const creator = ((document.getElementById('f-creator') || {}).value || '').trim();
    const source = ((document.getElementById('f-source') || {}).value || '').trim();
    const sort = document.getElementById('f-sort').value;
    if (q) p.set('q', q);
    if (cat) p.set('category', cat);
    if (date) p.set('date', date);
    if (free) p.set('free_status', free);
    if (verified !== '') p.set('verified', verified);
    if (maxprice) p.set('max_price', maxprice);
    if (score) p.set('min_score', score);
    if (tag) p.set('tag', tag);
    if (genre) p.set('genre', genre);
    if (sound) p.set('sound_category', sound);
    if (creator) p.set('creator', creator);
    if (source) p.set('source', source);
    if (sort) p.set('sort', sort);
    if (document.getElementById('f-bookmarked').checked) p.set('bookmarked', '1');
    return p;
}

const FILTER_LABELS = {
    q: 'Search', category: 'Category', date: 'Date', free_status: 'Price',
    verified: 'Verified', max_price: 'Max $', min_score: 'Min relevance',
    tag: 'Tag', genre: 'Genre', sound_category: 'Sound type', creator: 'Creator',
    source: 'Source', bookmarked: 'Bookmarked',
};

function renderActiveFilters(p) {
    const el = document.getElementById('active-filters');
    if (!el) return;
    const items = [];
    for (const [key, value] of p.entries()) {
        if (key === 'limit' || key === 'sort') continue;
        const label = FILTER_LABELS[key] || key;
        items.push(`<span class="filter-pill">${esc(label)}: ${esc(value)}
            <button title="remove" onclick="removeFilter('${esc(key)}')">&times;</button></span>`);
    }
    if (p.get('sort')) {
        items.push(`<span class="filter-pill">Sort: ${esc(p.get('sort'))}
            <button title="remove" onclick="removeFilter('sort')">&times;</button></span>`);
    }
    el.innerHTML = items.join('');
}

function removeFilter(key) {
    const map = {
        q: 'f-q', category: 'f-category', date: 'f-date', free_status: 'f-free',
        verified: 'f-verified', max_price: 'f-maxprice', min_score: 'f-score',
        tag: 'f-tag', sort: 'f-sort',
    };
    const id = map[key];
    if (!id) return;
    const el = document.getElementById(id);
    if (el) el.value = '';
    if (key === 'bookmarked') {
        const bm = document.getElementById('f-bookmarked');
        if (bm) bm.checked = false;
    }
    loadFindings();
}

function clearFilters() {
    ['f-q', 'f-date', 'f-score', 'f-maxprice', 'f-tag', 'f-creator', 'f-source'].forEach(
        id => { const el = document.getElementById(id); if (el) el.value = ''; });
    ['f-category', 'f-free', 'f-verified', 'f-sort', 'f-genre', 'f-sound'].forEach(
        id => { const el = document.getElementById(id); if (el) el.value = ''; });
    document.getElementById('f-bookmarked').checked = false;
    loadFindings();
}

async function loadFindings() {
    const p = filterParams();
    p.set('limit', '200');
    if (!p.has('sort')) p.set('sort', 'newest');
    const sig = p.toString();
    if (sig !== _lastFilterSig) { FIND_LIMIT = 24; _lastFilterSig = sig; }
    renderActiveFilters(p);
    let d;
    try { d = await j('/api/findings?' + sig); }
    catch (e) { return; }
    _findingsAll = d.findings || [];
    renderFindings();
    await loadBookmarked();
}

let FIND_LIMIT = 24;
let _findingsAll = [];
let _lastFilterSig = null;

function renderFindings() {
    const today = new Date().toISOString().slice(0, 10);
    const fresh = _findingsAll.filter(f => (f.date_discovered || '').startsWith(today));
    document.getElementById('new-discoveries').innerHTML =
        fresh.length ? fresh.slice(0, 6).map(findingCard).join('')
                     : '<p class="muted">No new discoveries today yet.</p>';

    const shown = _findingsAll.slice(0, FIND_LIMIT);
    document.getElementById('saved-findings').innerHTML =
        shown.length ? shown.map(findingCard).join('')
                     : '<p class="muted">No findings match these filters.</p>';
    const cnt = document.getElementById('saved-count');
    if (cnt) cnt.textContent = _findingsAll.length
        ? `(${Math.min(FIND_LIMIT, _findingsAll.length)} of ${_findingsAll.length})` : '';
    const more = document.getElementById('saved-more');
    if (more) more.style.display = _findingsAll.length > FIND_LIMIT ? '' : 'none';
}

function showMoreFindings() { FIND_LIMIT += 24; renderFindings(); }

async function loadBookmarked() {
    let d;
    try { d = await j('/api/findings?bookmarked=1&limit=50&sort=newest'); }
    catch (e) { return; }
    const list = d.findings || [];
    document.getElementById('bm-count').textContent = list.length ? `(${list.length})` : '';
    document.getElementById('bookmarked-findings').innerHTML =
        list.length ? list.slice(0, 8).map(findingCard).join('')
                    : '<p class="muted">No bookmarks yet — tap ☆ on a finding.</p>';
}

async function toggleBookmark(id, btn) {
    if (id == null) return;
    try {
        const r = await fetch(apiUrl('/api/bookmark'), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ id: id }),
        });
        const d = await r.json();
        if (!r.ok || !d.success) return;
        if (btn) {
            btn.textContent = d.bookmarked ? '★' : '☆';
            btn.classList.toggle('bm-on', !!d.bookmarked);
        }
        toast(d.bookmarked ? 'Bookmarked' : 'Removed bookmark');
        await loadBookmarked();
        await loadRail();
        const bm = document.getElementById('kpi-bookmarked');
        if (bm && typeof d.bookmarked_total === 'number') bm.textContent = d.bookmarked_total;
    } catch (e) { /* non-fatal */ }
}

// ---- personal sound library --------------------------------------------
const LIB_LABELS = { want: 'Want', owned: 'Owned', passed: 'Passed' };
let _libStatus = '';

function initLibraryFilters() {
    const wrap = document.getElementById('lib-filters');
    if (!wrap || wrap.dataset.wired) return;
    wrap.dataset.wired = '1';
    wrap.querySelectorAll('button[data-lib]').forEach(b => b.addEventListener('click', () => {
        wrap.querySelectorAll('button').forEach(x => x.classList.toggle('active', x === b));
        _libStatus = b.getAttribute('data-lib') || '';
        loadLibrary();
    }));
}

async function loadLibrary() {
    initLibraryFilters();
    const el = document.getElementById('library-list');
    const cnt = document.getElementById('lib-count');
    if (!el) return;
    el.innerHTML = '<div class="skeleton block"></div>';
    let d;
    try { d = await j('/api/library' + (_libStatus ? '?status=' + encodeURIComponent(_libStatus) : '')); }
    catch (e) { el.innerHTML = '<p class="muted">Could not load library.</p>'; return; }
    const items = d.items || [];
    if (cnt) cnt.textContent = items.length ? `${items.length} item(s)` : '';
    el.innerHTML = items.length
        ? items.map(libraryCard).join('')
        : '<p class="muted">Nothing in your library yet — tap ＋ on any finding.</p>';
}

function libraryCard(f) {
    const status = f.library_status || 'want';
    const opts = ['want', 'owned', 'passed'].map(s =>
        `<option value="${s}"${s === status ? ' selected' : ''}>${LIB_LABELS[s]}</option>`).join('');
    return `<div class="lib-card">
        ${findingCard(f)}
        <div class="lib-controls">
            <label class="field">Status
                <select onchange="setLibStatus(${esc(f.id)}, this.value)">${opts}</select></label>
            <label class="field grow">Note
                <input type="text" value="${esc(f.library_note || '')}" placeholder="your note…"
                       onchange="setLibNote(${esc(f.id)}, this.value)"></label>
            <button class="ghost" onclick="removeFromLibrary(${esc(f.id)})">Remove</button>
        </div>
    </div>`;
}

async function addToLibrary(id, btn) {
    if (id == null) return;
    try {
        const r = await fetch(apiUrl('/api/library'), {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ finding_id: id, status: 'want' }),
        });
        const d = await r.json();
        if (!r.ok || !d.success) return;
        if (btn) { btn.textContent = '▣'; btn.classList.add('lib-on'); }
        toast('Added to library');
        const lib = document.getElementById('view-library');
        if (lib && lib.classList.contains('active')) loadLibrary();
    } catch (e) { /* non-fatal */ }
}

async function setLibStatus(id, status) {
    try {
        await fetch(apiUrl('/api/library/' + id), {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ status: status }),
        });
        toast('Updated');
        loadLibrary();
    } catch (e) { /* non-fatal */ }
}

async function setLibNote(id, note) {
    try {
        await fetch(apiUrl('/api/library/' + id), {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ note: note }),
        });
        toast('Note saved');
    } catch (e) { /* non-fatal */ }
}

async function removeFromLibrary(id) {
    try {
        await fetch(apiUrl('/api/library/' + id), { method: 'DELETE' });
        toast('Removed from library');
        loadLibrary();
    } catch (e) { /* non-fatal */ }
}

// ---- AI sound analyzer (attribute-based matching) ----------------------
const ANALYZER_CHARS = ['dark', 'metallic', 'distorted', 'warm', 'clean',
                        'aggressive', 'gritty', 'wet', 'raw', 'analog',
                        'sub', 'growl', 'wobble', 'reese'];

let _topicsCache = null;
async function _topics() {
    if (_topicsCache) return _topicsCache;
    try { _topicsCache = await j('/api/categories'); }
    catch (e) { _topicsCache = {}; }
    return _topicsCache;
}

async function loadAnalyzer() {
    const box = document.getElementById('az-chars');
    if (box && !box.dataset.wired) {
        box.dataset.wired = '1';
        box.innerHTML = ANALYZER_CHARS.map(c =>
            `<button class="chip" data-char="${c}" onclick="this.classList.toggle('active')">${c}</button>`).join('');
    }
    await _topics();
    fillSelect('az-genre', (_topicsCache && _topicsCache.genres) || []);
    fillSelect('az-sound', (_topicsCache && _topicsCache.resource_types) || []);
}

function _analyzerQuery() {
    const chars = Array.from(document.querySelectorAll('#az-chars .chip.active'))
        .map(b => b.getAttribute('data-char'));
    const genre = (document.getElementById('az-genre') || {}).value || '';
    const sound = (document.getElementById('az-sound') || {}).value || '';
    const parts = chars.concat(genre ? [genre] : [], sound ? [sound] : []);
    return { q: parts.join(' ').trim(), genre, sound };
}

async function runAnalyze() {
    const { q, genre, sound } = _analyzerQuery();
    const msg = document.getElementById('az-msg');
    const pe = document.getElementById('az-parsed');
    const out = document.getElementById('az-results');
    if (!q) { if (msg) msg.textContent = 'Pick a character, genre or type first.'; return; }
    if (msg) msg.textContent = 'matching…';
    if (out) out.innerHTML = '<div class="skeleton block"></div>';
    let d;
    try { d = await j('/api/search/nl?limit=40&q=' + encodeURIComponent(q)); }
    catch (e) { if (msg) msg.textContent = 'error'; return; }
    let list = d.findings || [];
    if (genre) list = list.filter(f => (f.genre || '').toLowerCase() === genre.toLowerCase());
    if (sound) list = list.filter(f =>
        `${f.category || ''} ${f.sound_category || ''}`.toLowerCase().includes(sound.toLowerCase()));
    list = list.slice(0, 18);
    if (msg) msg.textContent = list.length ? `${list.length} match(es)` : 'no matches';
    if (pe) pe.innerHTML = renderParsed(d.parsed, list.length);
    if (out) out.innerHTML = list.length ? list.map(findingCard).join('')
        : '<p class="muted">No matches — try fewer filters.</p>';
}

function clearAnalyze() {
    document.querySelectorAll('#az-chars .chip.active').forEach(b => b.classList.remove('active'));
    ['az-genre', 'az-sound', 'az-free'].forEach(id => { const el = document.getElementById(id); if (el) el.value = ''; });
    const pe = document.getElementById('az-parsed'); if (pe) pe.innerHTML = '';
    const out = document.getElementById('az-results'); if (out) out.innerHTML = '';
    const msg = document.getElementById('az-msg'); if (msg) msg.textContent = '';
}

// ---- overview extras (top creators + recently discovered) --------------
async function loadOverviewExtras() {
    const rel = document.getElementById('recent-list');
    if (rel) {
        rel.innerHTML = '<div class="skeleton block"></div>';
        try {
            const d = await j('/api/findings?limit=5&sort=newest');
            const list = d.findings || [];
            rel.innerHTML = list.length ? list.map(findingCard).join('')
                                        : '<p class="muted">No discoveries yet.</p>';
        } catch (e) { rel.innerHTML = ''; }
    }
    const cr = document.getElementById('creators-list');
    if (cr) {
        let d;
        try { d = await j('/api/stats'); } catch (e) { return; }
        const rows = d.top_creators || [];
        cr.innerHTML = rows.length
            ? rows.map(r => `<div class="mini-row"><span>${esc(r.creator)}</span><b>${r.count}</b></div>`).join('')
            : '<p class="muted">No creators recorded yet.</p>';
    }
}

// ---- radar (plugins + Max for Live) ------------------------------------
const RADAR_STATE = { kind: 'plugin', status: '', free: '', watchlist: false,
                      category: '', genre: '', os: '', format: '', developer: '',
                      sort: 'relevance', q: '', since: '', productsOnly: false };
const RADAR_GENRES = ['UK Garage', 'UK Bass', 'Dubstep', 'Riddim', 'Trap', 'Baile Funk'];
let _radarWired = false;

function initRadarControls() {
    if (_radarWired) return;
    _radarWired = true;
    const kindWrap = document.getElementById('radar-kind');
    if (kindWrap) {
        kindWrap.querySelectorAll('button').forEach(b => b.addEventListener('click', () => {
            kindWrap.querySelectorAll('button').forEach(x => x.classList.toggle('active', x === b));
            RADAR_STATE.kind = b.getAttribute('data-kind') || 'plugin';
            RADAR_STATE.category = '';
            const cat = document.getElementById('radar-category');
            if (cat) cat.value = '';
            loadRadar();
        }));
    }
    const statWrap = document.getElementById('radar-status');
    if (statWrap) {
        statWrap.querySelectorAll('button').forEach(b => b.addEventListener('click', () => {
            if (b.hasAttribute('data-rstatus')) {
                statWrap.querySelectorAll('button[data-rstatus]').forEach(x =>
                    x.classList.toggle('active', x === b));
                RADAR_STATE.status = b.getAttribute('data-rstatus') || '';
                RADAR_STATE.watchlist = false;
                const wb = statWrap.querySelector('button[data-rwatch]');
                if (wb) wb.classList.remove('active');
            } else if (b.hasAttribute('data-rfree') || b.hasAttribute('data-rpaid')) {
                const on = b.classList.toggle('active');
                const otherSel = b.hasAttribute('data-rfree')
                    ? 'button[data-rpaid]' : 'button[data-rfree]';
                const other = statWrap.querySelector(otherSel);
                if (other) other.classList.remove('active');
                RADAR_STATE.free = on
                    ? (b.getAttribute('data-rfree') || b.getAttribute('data-rpaid')) : '';
            } else if (b.hasAttribute('data-rart')) {
                RADAR_STATE.productsOnly = b.classList.toggle('active');
            } else if (b.hasAttribute('data-rwatch')) {
                const on = b.classList.toggle('active');
                RADAR_STATE.watchlist = on;
                if (on) {
                    statWrap.querySelectorAll('button[data-rstatus]').forEach(x => x.classList.remove('active'));
                    RADAR_STATE.status = '';
                    const all = statWrap.querySelector('button[data-rstatus=""]');
                    if (all) all.classList.add('active');
                }
            }
            loadRadar();
        }));
    }
    const fieldMap = { 'radar-os': 'os', 'radar-format': 'format', 'radar-sort': 'sort',
                       'radar-category': 'category', 'radar-genre': 'genre',
                       'radar-developer': 'developer', 'radar-q': 'q',
                       'radar-since': 'since' };
    Object.keys(fieldMap).forEach(id => {
        const el = document.getElementById(id);
        if (!el) return;
        const key = fieldMap[id];
        el.addEventListener('change', () => { RADAR_STATE[key] = (el.value || '').trim(); loadRadar(); });
        if (key === 'q' || key === 'developer') {
            el.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); loadRadar(); } });
        }
    });
}

function radarParams() {
    const p = new URLSearchParams();
    p.set('kind', RADAR_STATE.kind);
    ['status', 'free', 'category', 'genre', 'os', 'format', 'developer', 'q', 'sort',
     'since'].forEach(k => {
        if (RADAR_STATE[k]) p.set(k, RADAR_STATE[k]);
    });
    if (RADAR_STATE.watchlist) p.set('watchlist', '1');
    if (RADAR_STATE.productsOnly) p.set('articles', '0');
    p.set('limit', '300');
    return p;
}

async function loadRadar() {
    initRadarControls();
    const list = document.getElementById('radar-list');
    const meta = document.getElementById('radar-meta');
    if (!list) return;
    list.innerHTML = '<div class="skeleton block"></div>';
    let d;
    try { d = await j('/api/radar?' + radarParams().toString()); }
    catch (e) { list.innerHTML = '<p class="muted">Could not load the radar.</p>'; return; }
    _populateRadarSelects(d);
    renderRadarStats(d.stats);
    // Recently discovered — independent of the active filters, so there is
    // always a "what's new" strip even while a narrow filter is applied.
    const recent = document.getElementById('radar-recent');
    if (recent) {
        try {
            const r = await j('/api/radar?kind=' + encodeURIComponent(RADAR_STATE.kind) +
                              '&sort=newest&limit=5');
            const ritems = r.items || [];
            recent.innerHTML = ritems.length ? ritems.map(radarCard).join('')
                : '<p class="muted">Nothing discovered yet.</p>';
        } catch (e) { recent.innerHTML = ''; }
    }
    const items = d.items || [];
    if (meta) meta.textContent = d.scanning ? 'scanning…' : (items.length + ' item(s)');
    list.innerHTML = items.length
        ? items.map(radarCard).join('')
        : '<p class="muted">Nothing here yet — press “Scan now” to discover plugins / devices from official sources.</p>';
}

function _populateRadarSelects(d) {
    const cat = document.getElementById('radar-category');
    if (cat && cat.options.length <= 1 && d && d.categories) {
        d.categories.forEach(c => {
            const o = document.createElement('option');
            o.value = c; o.textContent = c; cat.appendChild(o);
        });
    }
    const g = document.getElementById('radar-genre');
    if (g && g.options.length <= 1) {
        RADAR_GENRES.forEach(c => {
            const o = document.createElement('option');
            o.value = c; o.textContent = c; g.appendChild(o);
        });
    }
}

function renderRadarStats(s) {
    const el = document.getElementById('radar-stats');
    if (!el || !s) return;
    const byk = s.by_kind || {}, bys = s.by_status || {};
    el.innerHTML = [
        ['Total', s.total], ['Plugins', byk.plugin || 0], ['Max devices', byk.m4l || 0],
        ['Free', s.free], ['New', bys.new || 0], ['Updates', bys.update || 0],
        ['Watchlist', s.watched], ['Developers', s.developers_followed || 0],
    ].map(([l, v]) => `<div class="kpi"><span class="kpi-label">${l}</span>` +
                       `<span class="kpi-value">${v}</span></div>`).join('');
}

function radarCard(it) {
    const badges = [];
    if (it.status === 'new') badges.push('<span class="rb rb-new">NEW</span>');
    if (it.status === 'update') badges.push('<span class="rb rb-upd">UPDATED</span>');
    if (it.status === 'upcoming') badges.push('<span class="rb rb-upc">UPCOMING</span>');
    if (it.status === 'discount') badges.push('<span class="rb rb-disc">DISCOUNT</span>');
    if (it.free_status === 'free') badges.push('<span class="rb rb-free">FREE</span>');
    else if (it.free_status === 'paid') badges.push('<span class="rb rb-paid">PAID</span>');
    const rel = Number(it.relevance_score || 0);
    if (rel >= 6) badges.push('<span class="rb rb-hot">HIGH RELEVANCE</span>');
    if (Number(it.article || 0) === 1) badges.push('<span class="rb rb-art">ARTICLE</span>');
    const meta = [];
    if (it.developer) meta.push(`<span class="muted">by ${esc(it.developer)}</span>`);
    if (it.version) meta.push(`<span>v${esc(it.version)}</span>`);
    if (it.release_date) meta.push(`<span>${esc(it.release_date)}</span>`);
    if (it.os) meta.push(`<span>${esc(it.os)}</span>`);
    if (it.formats) meta.push(`<span>${esc(it.formats)}</span>`);
    if (it.price) meta.push(`<span>${esc(it.price)}</span>`);
    if (it.discount) meta.push(`<span class="tag warn">${esc(it.discount)}</span>`);
    if (it.ableton_compat) meta.push(`<span class="muted">Ableton ${esc(it.ableton_compat)}</span>`);
    if (it.max_compat) meta.push(`<span class="muted">Max ${esc(it.max_compat)}</span>`);
    if (it.source_domain) meta.push(`<span class="muted">via ${esc(it.source_domain)}</span>`);
    const on = it.watched ? 'bm-on' : '';
    return `<div class="finding-card radar-card">
        <div class="row-between">
            <h4>${esc(it.name)}</h4>
            <div class="card-actions">
                <a class="get-btn" href="${esc(it.official_url)}" target="_blank" rel="noopener"
                   title="Open the authorised source page">Get ↗</a>
                <button class="bm-btn ${on}" title="watchlist" aria-label="watchlist"
                        onclick="toggleWatch(${esc(it.id)}, this)">${it.watched ? '★' : '☆'}</button>
            </div>
        </div>
        <div class="tags-row">${badges.join('')}
            ${it.category ? `<span class="genre-chip">${esc(it.category)}</span>` : ''}
            ${it.genre ? `<span class="tag">${esc(it.genre)}</span>` : ''}
        </div>
        <p class="description">${esc(it.description || '')}</p>
        <div class="meta">${meta.join('')}</div>
        <div class="rel-bar"><span style="width:${Math.max(0, Math.min(100, rel * 10))}%"></span></div>
        <span class="muted rel-label">relevance ${rel.toFixed(1)}/10</span>
        <a class="src" href="${esc(it.official_url)}" target="_blank" rel="noopener">${esc(it.official_url)}</a>
        ${it.developer ? `<div class="follow-row"><button class="ghost tiny"
            onclick="followDev('${esc(it.developer).replace(/'/g, "")}')">Follow ${esc(it.developer)}</button></div>` : ''}
    </div>`;
}

async function toggleWatch(id, btn) {
    const isOn = btn && btn.classList.contains('bm-on');
    try {
        const r = await fetch(apiUrl('/api/radar/watchlist'), {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ id: id, remove: isOn }),
        });
        const d = await r.json();
        if (!r.ok || !d.success) return;
        toast(isOn ? 'Removed from watchlist' : 'Added to watchlist');
        loadRadar();
    } catch (e) { /* non-fatal */ }
}

async function followDev(name) {
    try {
        await fetch(apiUrl('/api/radar/developers'), {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ developer: name }),
        });
        toast('Following ' + name);
    } catch (e) { /* non-fatal */ }
}

async function startRadarScan() {
    const meta = document.getElementById('radar-meta');
    if (meta) meta.textContent = 'starting scan…';
    try {
        const r = await fetch(apiUrl('/api/radar/scan'), {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ kind: 'all' }),
        });
        const d = await r.json();
        if (!r.ok || !d.success) {
            toast(d.message || 'Scan not started');
            if (meta) meta.textContent = '';
            return;
        }
        toast('Radar scan started — discovery runs in the background.');
        setTimeout(loadRadar, 6000);
        setTimeout(loadRadar, 20000);
    } catch (e) { toast('Scan error'); }
}

function findingCard(f) {
    const score = (f.relevance_score != null) ? Number(f.relevance_score).toFixed(1) : '?';
    const free = f.free_status || 'unknown';
    const color = genreColor(f.genre || f.category);
    const verified = f.verified ? '<span class="tag ok">verified</span>'
                                : '<span class="tag warn">unverified</span>';
    const on = !!f.bookmarked;
    const tagList = String(f.tags || '').split(',').map(s => s.trim()).filter(Boolean);
    const tagChips = tagList.length
        ? `<div class="tags-row">${tagList.map(t =>
            `<span class="tag sound">${esc(t)}</span>`).join('')}</div>`
        : '';
    const meta = [`<span>rel <b>${score}</b></span>`];
    if (f.quality_score) meta.push(`<span>qual <b>${Number(f.quality_score).toFixed(1)}</b></span>`);
    meta.push(`<span class="tag free-${esc(free)}">${esc(free)}</span>`);
    meta.push(`<span>${esc(f.price || 'N/A')}</span>`);
    if (f.sound_category) meta.push(`<span class="muted">${esc(f.sound_category)}</span>`);
    if (f.formats) meta.push(`<span class="muted">${esc(f.formats)}</span>`);
    if (f.sample_count) meta.push(`<span class="muted">${esc(f.sample_count)} samples</span>`);
    if (f.producer) meta.push(`<span class="muted">by ${esc(f.producer)}</span>`);
    if (f.license) meta.push(`<span class="tag lic">${esc(f.license)}</span>`);
    if (f.royalty_free === 'yes') meta.push('<span class="tag ok">royalty-free</span>');
    meta.push(verified);
    meta.push(`<span class="muted">${esc(f.date_discovered)} UTC</span>`);
    const genreName = f.genre || f.category || 'general';
    return `
    <div class="finding-card" data-genre="${esc(genreName)}" style="--gc:${color}">
        <div class="row-between">
            <h4>${esc(f.title)}</h4>
            <div class="card-actions">
                <a class="get-btn" href="${esc(f.source_url)}" target="_blank" rel="noopener"
                   title="Open the official source page to download or buy">Get ↗</a>
                <button class="lib-btn ${f.library_status ? 'lib-on' : ''}" title="library"
                        aria-label="add to library"
                        onclick="addToLibrary(${esc(f.id)}, this)">${f.library_status ? '▣' : '＋'}</button>
                <button class="bm-btn ${on ? 'bm-on' : ''}" title="bookmark"
                        aria-label="bookmark"
                        onclick="toggleBookmark(${esc(f.id)}, this)">${on ? '★' : '☆'}</button>
            </div>
        </div>
        <div class="tags-row">
            <span class="genre-chip">${esc(genreName)}</span>
            ${f.category && f.category !== genreName ? `<span class="tag">${esc(f.category)}</span>` : ''}
            ${f.library_status ? `<span class="tag lib-tag">library: ${esc(f.library_status)}</span>` : ''}
        </div>
        <p class="description">${esc(f.description || '')}</p>
        ${tagChips}
        <div class="meta">${meta.join('')}</div>
        <a class="src" href="${esc(f.source_url)}" target="_blank" rel="noopener">
            ${esc(f.source_url)}</a>
    </div>`;
}

// ---------------------------------------------------------------- runs
async function loadRuns() {
    let d;
    try { d = await j('/api/runs'); } catch (e) { return; }
    const body = document.getElementById('history-body');
    if (!d.history || !d.history.length) {
        body.innerHTML = '<tr><td colspan="8" class="muted">No runs yet.</td></tr>';
        return;
    }
    body.innerHTML = d.history.map(h => `
        <tr>
            <td>${esc(h.day)}</td>
            <td>${esc(h.rounds)}</td>
            <td>${esc(h.completed)}</td>
            <td>${esc(h.failed)}</td>
            <td>${esc(h.accepted)}</td>
            <td>${esc(h.fetched)}</td>
            <td>${esc(h.first_at)}</td>
            <td>${esc(h.last_at)}</td>
        </tr>`).join('');
}

// ------------------------------------------------------------ sessions
async function loadSessions() {
    let d;
    try { d = await j('/api/sessions'); } catch (e) { return; }
    const body = document.getElementById('sessions-body');
    const topicsEl = document.getElementById('sessions-topics');
    const s = d.sessions || [];
    if (!s.length) {
        body.innerHTML = '<tr><td colspan="9" class="muted">No sessions yet.</td></tr>';
        if (topicsEl) topicsEl.textContent = '';
        return;
    }
    body.innerHTML = s.map(x => `
        <tr>
            <td>${esc(x.started_at)}</td>
            <td>${esc(x.finished_at)}</td>
            <td class="s-${esc((x.state || '').toLowerCase())}">${esc(x.state)}</td>
            <td>${esc(x.rounds)}</td>
            <td>${esc(x.accepted)}</td>
            <td>${esc(x.saved)}</td>
            <td>${esc(x.duplicate)}</td>
            <td>${esc(x.errors)}</td>
            <td>${esc(x.trigger)}</td>
        </tr>`).join('');
    if (topicsEl) {
        topicsEl.innerHTML = s.map(x =>
            `<div><b>${esc(x.started_at)}</b> — ${esc(x.topics || '(none)')}</div>`
        ).join('');
    }
}

// ------------------------------------------------------------- reports
async function loadReports() {
    let d;
    try { d = await j('/api/reports'); } catch (e) { return; }
    const el = document.getElementById('reports-list');
    if (!d.reports || !d.reports.length) {
        el.innerHTML = '<p class="muted">No reports yet.</p>';
        return;
    }
    el.innerHTML = d.reports.map(r => `
        <a class="report-link" href="${esc(r.url)}" target="_blank" rel="noopener">
            <span class="tag">${esc(r.kind)}</span> ${esc(r.name)}
            <span class="muted">(${esc(r.modified)} UTC)</span>
        </a>`).join('');
}

// ------------------------------------------------------------- trigger
async function startSession() {
    const msg = document.getElementById('run-msg');
    const payload = {
        rounds: parseInt(document.getElementById('cfg-rounds').value, 10) || 3,
        duration_minutes: parseFloat(document.getElementById('cfg-duration').value) || 15,
        max_results: parseInt(document.getElementById('cfg-results').value, 10) || 12,
        max_pages: parseInt(document.getElementById('cfg-pages').value, 10) || 8,
        categories: selectedCategories(),
    };
    const cats = payload.categories.length ? payload.categories.join(', ') : 'default genres';
    if (!confirm(`Start a research session?\n\nRounds: ${payload.rounds}\n` +
                 `Max duration: ${payload.duration_minutes} min\nCategories: ${cats}`)) return;
    document.getElementById('run-btn').disabled = true;
    msg.textContent = 'starting…';
    try {
        const r = await fetch(apiUrl('/api/run'), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        const d = await r.json();
        msg.textContent = d.message || (r.ok ? 'started' : 'failed');
        if (r.ok) { POLL_MS = 2000; schedulePoll(); refreshStatus(); }
        else { document.getElementById('run-btn').disabled = false; }
    } catch (e) {
        msg.textContent = 'error: ' + e.message;
        document.getElementById('run-btn').disabled = false;
    }
}

async function stopSession() {
    const msg = document.getElementById('run-msg');
    if (!confirm('Stop the running research session?')) return;
    document.getElementById('stop-btn').disabled = true;
    msg.textContent = 'stopping…';
    try {
        const r = await fetch(apiUrl('/api/stop'), { method: 'POST' });
        const d = await r.json();
        msg.textContent = d.message || (r.ok ? 'stopping…' : 'failed');
        refreshStatus();
    } catch (e) {
        msg.textContent = 'error: ' + e.message;
        document.getElementById('stop-btn').disabled = false;
    }
}

function selectedCategories() {
    return Array.from(
        document.querySelectorAll('#controls .chip input[type=checkbox]:checked')
    ).map(i => i.value);
}

// ------------------------------------------------------------- topics
async function loadTopics() {
    let d;
    try { d = await j('/api/topics'); } catch (e) { return; }
    if (typeof d.rounds !== 'undefined')
        document.getElementById('cfg-rounds').value = d.rounds;
    if (typeof d.duration_minutes !== 'undefined')
        document.getElementById('cfg-duration').value = d.duration_minutes;
    if (typeof d.max_results !== 'undefined')
        document.getElementById('cfg-results').value = d.max_results;
    if (typeof d.max_pages !== 'undefined')
        document.getElementById('cfg-pages').value = d.max_pages;
    renderChips('cfg-genres', d.genres || []);
    renderChips('cfg-resources', d.resource_types || []);
}

function renderChips(containerId, names) {
    const el = document.getElementById(containerId);
    if (!el) return;
    el.innerHTML = names.map(n => `
        <label class="chip">
            <input type="checkbox" value="${esc(n)}">
            <span>${esc(n)}</span>
        </label>`).join('');
}

// ---------------------------------------------------- sample pack intelligence
function initPackControls() {
    ['sp-type', 'sp-genre', 'sp-free', 'sp-sort', 'sp-date'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.addEventListener('change', loadPacks);
    });
    ['sp-creator', 'sp-maxprice', 'sp-quality'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.addEventListener('change', loadPacks);
    });
    const q = document.getElementById('sp-q');
    if (q) q.addEventListener('keydown', e => { if (e.key === 'Enter') loadPacks(); });
    const bm = document.getElementById('sp-bm');
    if (bm) bm.addEventListener('change', loadPacks);
}
function togglePackFilters() {
    const el = document.getElementById('sp-adv');
    const btn = document.getElementById('sp-filters-toggle');
    const open = el.classList.toggle('open');
    if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
}
async function loadPackFacets() {
    // Populate pack-type + genre dropdowns from the topic strategy.
    let topics = { genres: [], resource_types: [] };
    try { topics = await j('/api/topics'); } catch (e) { return; }
    const typeEl = document.getElementById('sp-type');
    const genreEl = document.getElementById('sp-genre');
    if (typeEl && typeEl.options.length <= 1) {
        (topics.resource_types || []).forEach(n => {
            const o = document.createElement('option');
            o.value = n; o.textContent = n; typeEl.appendChild(o);
        });
    }
    if (genreEl && genreEl.options.length <= 1) {
        (topics.genres || []).forEach(n => {
            const o = document.createElement('option');
            o.value = n; o.textContent = n; genreEl.appendChild(o);
        });
    }
}
function packFilterParams() {
    const p = new URLSearchParams();
    const g = id => { const el = document.getElementById(id); return el ? el.value : ''; };
    const gv = id => { const el = document.getElementById(id); return el ? el.value.trim() : ''; };
    if (gv('sp-q')) p.set('q', gv('sp-q'));
    if (g('sp-type')) p.set('pack_type', g('sp-type'));
    if (g('sp-genre')) p.set('genre', g('sp-genre'));
    if (gv('sp-creator')) p.set('creator', gv('sp-creator'));
    if (g('sp-free')) p.set('free_status', g('sp-free'));
    if (g('sp-date')) p.set('date', g('sp-date'));
    if (g('sp-maxprice')) p.set('max_price', g('sp-maxprice'));
    if (g('sp-quality')) p.set('min_quality', g('sp-quality'));
    if (g('sp-sort')) p.set('sort', g('sp-sort'));
    if (document.getElementById('sp-bm') && document.getElementById('sp-bm').checked) {
        p.set('bookmarked', '1');
    }
    return p;
}
const PACK_LABELS = {
    q: 'Search', pack_type: 'Type', genre: 'Genre', creator: 'Creator',
    free_status: 'Price', date: 'Date', max_price: 'Max $', min_quality: 'Min quality',
    bookmarked: 'Bookmarked', sort: 'Sort',
};
function renderPackActiveFilters(p) {
    const el = document.getElementById('sp-active');
    if (!el) return;
    const items = [];
    for (const [key, value] of p.entries()) {
        if (key === 'limit') continue;
        items.push(`<span class="filter-pill">${esc(PACK_LABELS[key] || key)}: ${esc(value)}
            <button title="remove" onclick="removePackFilter('${esc(key)}')">&times;</button></span>`);
    }
    el.innerHTML = items.join('');
}
function removePackFilter(key) {
    const map = {
        q: 'sp-q', pack_type: 'sp-type', genre: 'sp-genre', creator: 'sp-creator',
        free_status: 'sp-free', date: 'sp-date', max_price: 'sp-maxprice',
        min_quality: 'sp-quality', sort: 'sp-sort',
    };
    if (key === 'bookmarked') {
        const bm = document.getElementById('sp-bm'); if (bm) bm.checked = false;
    } else if (map[key]) {
        const el = document.getElementById(map[key]); if (el) el.value = '';
    }
    loadPacks();
}
function clearPackFilters() {
    ['sp-q', 'sp-creator', 'sp-date', 'sp-maxprice', 'sp-quality'].forEach(
        id => { const el = document.getElementById(id); if (el) el.value = ''; });
    ['sp-type', 'sp-genre', 'sp-free'].forEach(
        id => { const el = document.getElementById(id); if (el) el.value = ''; });
    const bm = document.getElementById('sp-bm'); if (bm) bm.checked = false;
    const sort = document.getElementById('sp-sort'); if (sort) sort.value = 'quality';
    loadPacks();
}
async function loadPacks() {
    await loadPackFacets();
    const p = packFilterParams();
    p.set('limit', '300');
    const sig = p.toString();
    if (sig !== _lastPackSig) { PACK_LIMIT = 24; _lastPackSig = sig; }
    renderPackActiveFilters(p);
    const el = document.getElementById('pack-results');
    el.innerHTML = '<div class="skeleton block"></div>';
    let d;
    try { d = await j('/api/samplepacks?' + sig); }
    catch (e) { el.innerHTML = '<p class="muted">Could not load packs.</p>'; return; }
    _packsAll = d.findings || [];
    renderPacks();
}

let PACK_LIMIT = 24;
let _packsAll = [];
let _lastPackSig = null;

function renderPacks() {
    const el = document.getElementById('pack-results');
    const shown = _packsAll.slice(0, PACK_LIMIT);
    el.innerHTML = shown.length ? shown.map(findingCard).join('')
                 : '<p class="muted">No sample packs match these filters yet. New research runs will add more.</p>';
    const cnt = document.getElementById('pack-count');
    if (cnt) cnt.textContent = _packsAll.length
        ? `(${Math.min(PACK_LIMIT, _packsAll.length)} of ${_packsAll.length})` : '';
    const more = document.getElementById('pack-more');
    if (more) more.style.display = _packsAll.length > PACK_LIMIT ? '' : 'none';
}

function showMorePacks() { PACK_LIMIT += 24; renderPacks(); }

// ------------------------------------------------------------ splice trends
async function loadTrends() {
    const newEl = document.getElementById('trends-new');
    const movEl = document.getElementById('trends-movers');
    const relEl = document.getElementById('trends-releases');
    let d;
    try { d = await j('/api/trends'); } catch (e) { return; }
    const packs = (d.charts && d.charts.packs) || { available: false };
    const meta = document.getElementById('trends-meta');
    const listEl = document.getElementById('trends-packs');
    const spotEl = document.getElementById('trends-spotlight');

    if (!packs.available) {
        meta.textContent = 'no snapshot yet';
        listEl.innerHTML = '<p class="muted">No verified Splice trend data captured yet — '
            + 'it is fetched with the weekly report (Sunday 09:00 IST).</p>';
        spotEl.innerHTML = '<p class="muted">—</p>';
        if (newEl) newEl.innerHTML = '<p class="muted">—</p>';
        if (movEl) movEl.innerHTML = '<p class="muted">—</p>';
    } else {
        meta.textContent = `snapshot ${packs.snapshot_date}`;
        const rows = packs.rows || [];
        listEl.innerHTML = `<div class="trend-list">` + rows.slice(0, 15).map(trendRow).join('') + `</div>`;

        const entrants = rows.filter(r => r.is_new).slice(0, 8);
        if (newEl) newEl.innerHTML = !packs.has_previous
            ? '<p class="muted">First snapshot captured — comparisons start next week.</p>'
            : (entrants.length ? `<div class="trend-list">${entrants.map(trendRow).join('')}</div>`
                               : '<p class="muted">No new entrants this week.</p>');

        const movers = rows.filter(r => r.wow != null && r.wow !== 0)
                           .sort((a, b) => b.wow - a.wow).slice(0, 8);
        if (movEl) movEl.innerHTML = !packs.has_previous
            ? '<p class="muted">Week-over-week movement appears once a second snapshot is captured.</p>'
            : (movers.length ? `<div class="trend-list">${movers.map(trendRow).join('')}</div>`
                             : '<p class="muted">No week-over-week changes yet.</p>');

        const spot = d.spotlight || {};
        const keys = Object.keys(spot);
        spotEl.innerHTML = keys.length
            ? keys.map(g => {
                const names = spot[g].map(x =>
                    `<a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(truncate(x.name, 30))}</a>`).join(', ');
                return `<div class="spotlight-row"><span class="genre-chip" style="--gc:${genreColor(g)}">${esc(g)}</span> ${names}</div>`;
            }).join('')
            : '<p class="muted">No genre matches in this week\'s official chart.</p>';
    }

    // Newly released packs from our own research (last 7 days), newest first.
    if (relEl) {
        relEl.innerHTML = '<div class="skeleton block"></div>';
        let s;
        try { s = await j('/api/samplepacks?limit=100&sort=newest'); }
        catch (e) { relEl.innerHTML = ''; return; }
        const cutoff = Date.now() - 7 * 864e5;
        const recent = (s.findings || []).filter(f => {
            const t = Date.parse(((f.date_discovered || '').replace(' ', 'T')) + 'Z');
            return !isNaN(t) && t >= cutoff;
        }).slice(0, 6);
        relEl.innerHTML = recent.length
            ? recent.map(findingCard).join('')
            : '<p class="muted">No new packs discovered in the last 7 days yet.</p>';
    }
}

function trendRow(r) {
    const arrow = { up: '↑', down: '↓', same: '→' }[r.direction] || '→';
    const cls = { up: 'trend-up', down: 'trend-down', same: 'trend-same' }[r.direction] || 'trend-same';
    const move = (r.direction === 'up' || r.direction === 'down')
        ? `${arrow}${r.delta ? r.delta : ''}` : arrow;
    const meta = [];
    if (r.creator) meta.push(esc(r.creator));
    if (r.samples) meta.push(`${esc(r.samples)} samples`);
    if (r.presets) meta.push(`${esc(r.presets)} presets`);
    const badges = [];
    if (r.genre) badges.push(`<span class="genre-chip" style="--gc:${genreColor(r.genre)}">${esc(r.genre)}</span>`);
    if (r.is_new) badges.push('<span class="tag ok">new</span>');
    if (r.wow != null && r.wow !== 0) {
        badges.push(`<span class="tag ${r.wow > 0 ? 'ok' : 'warn'}">vs last wk ${r.wow > 0 ? '+' : ''}${r.wow}</span>`);
    }
    return `
    <div class="trend-row">
        <span class="trend-rank">#${esc(r.rank)}</span>
        <div class="trend-main">
            <a class="trend-name" href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.name)}</a>
            <div class="meta">${meta.join(' · ')} ${badges.join(' ')}</div>
        </div>
        <span class="trend-move ${cls}" title="Splice chart movement">${move}</span>
        <span class="trend-score" title="rank + direction score">${esc(r.score)}</span>
    </div>`;
}
