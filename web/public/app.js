"use strict";
const TEXT = {
    de: {
        ruler: "Herrschaft & Politik", religion: "Religion", philosophy: "Philosophie", arts: "Kunst", science: "Wissenschaft",
        bc: "v. Chr.", ca: "um", reset: "Gesamt", zoomIn: "Hineinzoomen", zoomOut: "Herauszoomen", other: "English",
        legendary: "Historisch nicht gesichert, traditionelle Datierung", estimated: "Lebensdaten geschätzt oder ungenau",
        image: "Bild", close: "Schließen", empty: "In diesem Zeitraum gibt es keine Einträge.",
        error: "Die Daten konnten nicht geladen werden.", chart: "Zeitleiste historischer Personen",
        foot: (m) => `${m.count.toLocaleString("de")} Personen · Daten: Wikidata (CC0), Stand ${m.built} · Mausrad oder +/− zoomt, Ziehen verschiebt`,
    },
    en: {
        ruler: "Rulers & politics", religion: "Religion", philosophy: "Philosophy", arts: "Arts", science: "Science",
        bc: "BC", ca: "c.", reset: "Overview", zoomIn: "Zoom in", zoomOut: "Zoom out", other: "Deutsch",
        legendary: "Not historically attested, traditional dating", estimated: "Dates are estimated or imprecise",
        image: "Image", close: "Close", empty: "There are no entries for this period.",
        error: "The data could not be loaded.", chart: "Timeline of historical people",
        foot: (m) => `${m.count.toLocaleString("en")} people · Data: Wikidata (CC0), as of ${m.built} · Mouse wheel or +/− zooms, dragging pans`,
    },
};
const CATEGORIES = ["ruler", "religion", "philosophy", "arts", "science"];
const MIN_SPAN = 40;
const AXIS_HEIGHT = 30;
const NAME_FONT = "600 15px";
const $ = (id) => document.getElementById(id);
const stage = $("stage"), svg = $("chart"), card = $("card"), message = $("message");
let lang = localStorage.getItem("lang") ?? (navigator.language.startsWith("de") ? "de" : "en");
let meta;
let view = { from: 0, to: 1 };
let people = [];
let selected = null;
const active = new Set(CATEGORIES);
const brokenImages = new Set();
const t = () => TEXT[lang];
const nameOf = (p) => (lang === "de" ? p.name_de : p.name_en);
/** Axis year as text; a wide range of possible years is rounded to decades. */
function year(y, approx = 0, range = 0) {
    const a = Math.round(y), bc = a <= 0;
    let n = bc ? 1 - a : a;
    if (approx && range >= 10 && n > 10)
        n = Math.round(n / 10) * 10;
    const text = bc ? `${n} ${t().bc}` : `${n}`;
    return approx ? `${t().ca} ${text}` : text;
}
const dates = (p) => `${year(p.birth, p.birth_approx, p.birth_hi - p.birth_lo)} – ${year(p.death, p.death_approx, p.death_hi - p.death_lo)}`;
const ruler = document.createElement("canvas").getContext("2d");
function measure(text, font) {
    ruler.font = `${font} system-ui, sans-serif`;
    return Math.ceil(ruler.measureText(text).width);
}
function shorten(text, font, max) {
    if (measure(text, font) <= max)
        return text;
    while (text && measure(text + "…", font) > max)
        text = text.slice(0, -1);
    return text.trimEnd() + "…";
}
function el(tag, attrs, text) {
    const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs))
        e.setAttribute(k, String(v));
    if (text !== undefined)
        e.textContent = text;
    return e;
}
function html(tag, props = {}, ...children) {
    const e = Object.assign(document.createElement(tag), props);
    e.append(...children);
    return e;
}
// ---- drawing ---------------------------------------------------------------
function gradient(defs, p, x) {
    // Uncertain ends fade out over the range of possible years.
    const a = p.birth_approx ? Math.min(p.birth_lo, p.birth) : p.birth;
    const b = p.death_approx ? Math.max(p.death_hi, p.death) : p.death;
    const id = `g-${p.qid}`;
    const g = el("linearGradient", { id, gradientUnits: "userSpaceOnUse", x1: x(a), x2: x(b), y1: 0, y2: 0 });
    const at = (y) => (y - a) / Math.max(b - a, 1);
    const mid = (p.birth + p.death) / 2;
    const stops = [
        [0, p.birth_approx ? 0.1 : 1], [at(Math.min(Math.max(p.birth, p.birth_hi), mid)), 1],
        [at(Math.max(Math.min(p.death, p.death_lo), mid)), 1], [1, p.death_approx ? 0.1 : 1],
    ];
    for (const [offset, opacity] of stops)
        g.append(el("stop", { offset, "stop-opacity": opacity, style: `stop-color:var(--${p.category})` }));
    defs.append(g);
    return `url(#${id})`;
}
function tickStep(span, width) {
    const rough = (span * 90) / width;
    return [5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000].find((s) => s >= rough) ?? 5000;
}
function draw() {
    const w = stage.clientWidth, h = stage.clientHeight;
    if (!meta || w === 0)
        return;
    const focused = document.activeElement?.closest?.(".person")?.getAttribute("data-qid");
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    svg.setAttribute("aria-label", t().chart);
    const x = (y) => ((y - view.from) / (view.to - view.from)) * w;
    const defs = el("defs", {});
    svg.replaceChildren(defs);
    const step = tickStep(view.to - view.from, w);
    // Ticks sit on round historical years, so BC ticks are shifted by the missing year 0.
    for (let n = Math.ceil((view.from - 1) / step) * step; n <= view.to; n += step) {
        const y = n > 0 ? n : n === 0 ? 1 : n + 1;
        const px = x(y);
        if (px < 0 || px > w)
            continue;
        svg.append(el("line", { class: "grid", x1: px, x2: px, y1: 0, y2: h - AXIS_HEIGHT }));
        if (px > 34 && px < w - 34)
            svg.append(el("text", { class: "tick", x: px, y: h - 10 }, year(y)));
    }
    const row = (h - AXIS_HEIGHT) / 12;
    const pic = Math.max(18, Math.min(row - 6, 56));
    const top = ((12 - people.length) * row) / 2;
    people.forEach((p, i) => {
        const y = top + i * row, cy = y + row / 2;
        const g = el("g", { class: "person", tabindex: 0, role: "button", "data-qid": p.qid, "aria-label": `${nameOf(p)}, ${dates(p)}, ${t()[p.category]}` });
        const x1 = x(p.birth_approx ? Math.min(p.birth_lo, p.birth) : p.birth);
        const x2 = x(p.death_approx ? Math.max(p.death_hi, p.death) : p.death);
        const label = shorten(nameOf(p), NAME_FONT, w * 0.6 - pic);
        const twoLines = row >= 34;
        const textWidth = Math.max(measure(label, NAME_FONT), twoLines ? measure(dates(p), "12px") : 0) + 2;
        const block = pic + 8 + textWidth;
        // Beside the bar when there is room, otherwise above it.
        let left, over = false;
        if (x2 + 10 + block < w)
            left = Math.max(x2 + 10, 8);
        else if (x1 - 10 - block > 0)
            left = x1 - 10 - block;
        else {
            over = true;
            left = Math.min(Math.max(x1, 0) + 8, w - block - 8);
        }
        g.append(el("rect", { class: "hit", x: Math.min(left, Math.max(x1, 0)) - 4, y: y + 1, rx: 6, height: row - 2,
            width: Math.max(left + block, Math.min(x2, w)) - Math.min(left, Math.max(x1, 0)) + 8 }));
        const barHeight = over ? 6 : Math.min(16, row * 0.4);
        const bar = el("rect", { x: x1, width: Math.max(x2 - x1, 4), y: over ? y + row - barHeight - 1 : cy - barHeight / 2,
            height: barHeight, rx: Math.min(4, barHeight / 2), fill: x2 - x1 < 4 ? `var(--${p.category})` : gradient(defs, p, x) });
        g.append(bar);
        const size = over ? Math.min(pic, row - 10) : pic;
        const py = over ? y + 1 : cy - size / 2;
        const clip = el("clipPath", { id: `c-${p.qid}` });
        clip.append(el("rect", { x: left, y: py, width: size, height: size, rx: 6 }));
        defs.append(clip);
        g.append(el("rect", { x: left, y: py, width: size, height: size, rx: 6, fill: "var(--grid)" }));
        g.append(el("text", { class: "initial", x: left + size / 2, y: py + size / 2 }, label[0] ?? ""));
        if (p.image && !brokenImages.has(p.qid)) {
            const img = el("image", { href: `api/image/${p.qid}`, x: left, y: py, width: size, height: size,
                preserveAspectRatio: "xMidYMin slice", "clip-path": `url(#c-${p.qid})` });
            img.addEventListener("error", () => { brokenImages.add(p.qid); img.remove(); });
            g.append(img);
        }
        const tx = left + size + 8, ty = py + size / 2;
        g.append(el("text", { class: "name halo", x: tx, y: twoLines ? ty - 2 : ty + 5 }, label));
        if (twoLines)
            g.append(el("text", { class: "dates halo", x: tx, y: ty + 14 }, dates(p)));
        g.addEventListener("mouseenter", () => highlight(p));
        g.addEventListener("mouseleave", () => highlight(null));
        g.addEventListener("focus", () => highlight(p));
        g.addEventListener("blur", () => highlight(null));
        g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            open(p);
        } });
        svg.append(g);
    });
    if (focused)
        svg.querySelector(`[data-qid="${focused}"]`)?.focus();
    $("range").textContent = `${year(view.from)} – ${year(view.to)}`;
}
/** Emphasise everyone whose life overlapped with this person's. */
function highlight(p) {
    svg.querySelector(".shade")?.remove();
    svg.classList.toggle("focus", p !== null);
    if (!p)
        return;
    const w = stage.clientWidth, x = (y) => ((y - view.from) / (view.to - view.from)) * w;
    svg.querySelector("defs").after(el("rect", { class: "shade", x: x(p.birth), width: Math.max(x(p.death) - x(p.birth), 1), y: 0, height: stage.clientHeight - AXIS_HEIGHT }));
    for (const g of svg.querySelectorAll(".person")) {
        const q = people.find((o) => o.qid === g.dataset["qid"]);
        g.classList.toggle("on", !!q && q.birth <= p.death && q.death >= p.birth);
    }
}
// ---- detail card -----------------------------------------------------------
function open(p) {
    selected = p.qid;
    const close = html("button", { className: "close", type: "button", textContent: "×", ariaLabel: t().close });
    close.onclick = closeCard;
    card.replaceChildren(close);
    card.append(html("h2", {}, nameOf(p)), html("p", {}, `${dates(p)} · ${t()[p.category]}`));
    if (p.image && !brokenImages.has(p.qid))
        card.append(html("img", { src: `api/image/${p.qid}`, alt: nameOf(p) }));
    card.append(html("p", {}, lang === "de" ? p.desc_de : p.desc_en));
    const note = lang === "de" ? p.note_de : p.note_en;
    if (note)
        card.append(html("p", { className: "note" }, note));
    else if (p.legendary)
        card.append(html("p", { className: "note" }, t().legendary));
    else if (p.birth_approx || p.death_approx)
        card.append(html("p", { className: "note" }, t().estimated));
    const links = html("p");
    const wikis = [["de", p.wiki_de], ["en", p.wiki_en]];
    if (lang === "en")
        wikis.reverse();
    for (const [code, title] of wikis)
        if (title) {
            if (links.childNodes.length)
                links.append(" · ");
            links.append(html("a", { href: `https://${code}.wikipedia.org/wiki/${encodeURIComponent(title.replaceAll(" ", "_"))}`, target: "_blank", rel: "noopener" }, `Wikipedia (${code})`));
        }
    card.append(links);
    if (p.image && p.image_page) {
        const credit = html("p", { className: "credit" }, html("a", { href: p.image_page, target: "_blank", rel: "noopener" }, t().image), `: ${p.image_author || "Wikimedia Commons"}`);
        if (p.image_license)
            credit.append(", ", p.image_license_url && /^https?:/.test(p.image_license_url)
                ? html("a", { href: p.image_license_url, target: "_blank", rel: "noopener" }, p.image_license) : p.image_license);
        card.append(credit);
    }
    card.hidden = false;
    const box = svg.querySelector(`[data-qid="${p.qid}"]`)?.getBoundingClientRect();
    const onRight = !box || box.left + box.width / 2 < innerWidth / 2;
    card.style.left = onRight ? "auto" : "28px";
    card.style.right = onRight ? "28px" : "auto";
    card.style.top = `${stage.getBoundingClientRect().top + 12}px`;
    close.focus({ preventScroll: true });
}
function closeCard() {
    card.hidden = true;
    if (selected)
        svg.querySelector(`[data-qid="${selected}"]`)?.focus();
    selected = null;
}
// ---- data and view ---------------------------------------------------------
let request;
let timer = 0;
function load(delay = 120) {
    clearTimeout(timer);
    timer = window.setTimeout(async () => {
        request?.abort();
        const mine = (request = new AbortController());
        const q = new URLSearchParams({ from: view.from.toFixed(2), to: view.to.toFixed(2) });
        if (active.size < CATEGORIES.length)
            for (const c of active)
                q.append("category", c);
        try {
            const r = await fetch(`api/people?${q}`, { signal: mine.signal });
            if (!r.ok)
                throw new Error(String(r.status));
            people = await r.json();
            message.textContent = t().empty;
            message.hidden = people.length > 0;
            draw();
        }
        catch (e) {
            if (mine.signal.aborted)
                return;
            console.error(e);
            message.textContent = t().error;
            message.hidden = false;
        }
    }, delay);
}
const full = () => ({ from: meta.start - 60, to: meta.end });
function setView(from, to) {
    const f = full(), max = f.to - f.from;
    const span = Math.min(Math.max(to - from, MIN_SPAN), max);
    const start = Math.min(Math.max((from + to) / 2 - span / 2, f.from), f.to - span);
    view = { from: start, to: start + span };
    draw();
    load();
}
function zoom(factor, px = stage.clientWidth / 2) {
    const span = view.to - view.from, f = full();
    const next = Math.min(Math.max(span * factor, MIN_SPAN), f.to - f.from);
    const at = px / stage.clientWidth, anchor = view.from + at * span;
    setView(anchor - at * next, anchor + (1 - at) * next);
}
function pan(px) {
    const d = (px / stage.clientWidth) * (view.to - view.from);
    setView(view.from + d, view.to + d);
}
function labels() {
    document.documentElement.lang = lang;
    $("reset").textContent = t().reset;
    $("lang").textContent = t().other;
    for (const [id, text] of [["in", t().zoomIn], ["out", t().zoomOut]]) {
        $(id).title = text;
        $(id).ariaLabel = text;
    }
    $("filters").replaceChildren(...CATEGORIES.map((c) => {
        const swatch = html("i");
        swatch.style.setProperty("--c", `var(--${c})`);
        const b = html("button", { type: "button", ariaPressed: String(active.has(c)) }, swatch, t()[c]);
        b.onclick = () => {
            if (active.has(c))
                active.delete(c);
            else
                active.add(c);
            if (active.size === 0)
                CATEGORIES.forEach((k) => active.add(k));
            labels();
            load(0);
        };
        return b;
    }));
    $("foot").textContent = t().foot(meta);
}
function bind() {
    $("in").onclick = () => zoom(0.5);
    $("out").onclick = () => zoom(2);
    $("reset").onclick = () => setView(full().from, full().to);
    $("lang").onclick = () => {
        lang = lang === "de" ? "en" : "de";
        localStorage.setItem("lang", lang);
        labels();
        draw();
        const p = people.find((o) => o.qid === selected);
        if (p)
            open(p);
    };
    stage.addEventListener("wheel", (e) => {
        e.preventDefault();
        const unit = e.deltaMode === 1 ? 30 : 1;
        if (Math.abs(e.deltaX) > Math.abs(e.deltaY))
            pan(e.deltaX * unit);
        else
            zoom(Math.exp(Math.max(-1, Math.min(1, e.deltaY * unit * 0.002))), e.clientX - stage.getBoundingClientRect().left);
    }, { passive: false });
    addEventListener("keydown", (e) => {
        if (e.key === "Escape" && !card.hidden)
            closeCard();
        if (e.ctrlKey || e.metaKey || e.altKey || !stage.contains(document.activeElement))
            return;
        const step = stage.clientWidth / 5;
        const act = { "+": () => zoom(0.7), "=": () => zoom(0.7), "-": () => zoom(1 / 0.7), ArrowLeft: () => pan(-step), ArrowRight: () => pan(step), "0": () => setView(full().from, full().to) }[e.key];
        if (act) {
            e.preventDefault();
            act();
        }
    });
    // One pointer drags, two pinch; a press without movement opens the person.
    const pointers = new Map();
    let moved = 0, pressed = null;
    stage.addEventListener("pointerdown", (e) => {
        if (e.button !== 0)
            return;
        if (pointers.size === 0) {
            moved = 0;
            pressed = e.target.closest(".person")?.getAttribute("data-qid") ?? null;
        }
        pointers.set(e.pointerId, e.clientX);
        stage.setPointerCapture(e.pointerId);
    });
    stage.addEventListener("pointermove", (e) => {
        const before = pointers.get(e.pointerId);
        if (before === undefined)
            return;
        const others = [...pointers].filter(([id]) => id !== e.pointerId).map(([, px]) => px);
        moved += Math.abs(e.clientX - before);
        pointers.set(e.pointerId, e.clientX);
        if (moved < 5)
            return;
        stage.classList.add("drag");
        if (others.length === 0)
            pan(before - e.clientX);
        else {
            const a = Math.abs(before - others[0]), b = Math.abs(e.clientX - others[0]);
            if (a > 10 && b > 10)
                zoom(a / b, (e.clientX + others[0]) / 2 - stage.getBoundingClientRect().left);
        }
    });
    const release = (e) => {
        if (!pointers.delete(e.pointerId) || pointers.size)
            return;
        stage.classList.remove("drag");
        if (e.type === "pointerup" && moved < 5) {
            const p = people.find((o) => o.qid === pressed);
            if (p)
                open(p);
            else if (!card.hidden)
                closeCard();
        }
    };
    stage.addEventListener("pointerup", release);
    stage.addEventListener("pointercancel", release);
    new ResizeObserver(draw).observe(stage);
}
async function start() {
    try {
        const r = await fetch("api/meta");
        if (!r.ok)
            throw new Error(String(r.status));
        meta = await r.json();
    }
    catch (e) {
        console.error(e);
        message.textContent = t().error;
        message.hidden = false;
        return;
    }
    labels();
    bind();
    view = full();
    draw();
    load(0);
}
void start();
