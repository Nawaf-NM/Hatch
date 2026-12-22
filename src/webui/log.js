// نافذة السجل: تقرأ العمليات من البرنامج (log_data) وتتحدث كل ثانيتين.
// النصوص عربية، و i18n.js يترجمها عند العرض إذا اللغة إنجليزي.
(function () {
  "use strict";
  const $ = (s, el) => (el || document).querySelector(s);
  const $$ = (s, el) => Array.from((el || document).querySelectorAll(s));
  const NAMES = { open: "الفتح", close: "القفل", stop: "الإيقاف", quarter: "فتح ربع",
                  half: "فتح نصف", partial: "فتح جزئي" };
  const SOURCES = { ui: "الواجهة", tray: "الأيقونة", hotkey: "اختصار", cli: "سطر الأوامر",
                    alert: "التنبيه", calibration: "المعايرة", sensor: "الحساس", camera: "الكاميرا" };
  const ICON = { open: ["l-open", "open"], close: ["l-close", "close"], stop: ["l-stop", "stop"],
                 quarter: ["l-p25", "part"], half: ["l-p50", "part"], partial: ["l-p75", "part"] };
  const BADGE = { ok: ["ok", "✓ نجح"], bad: ["bad", "✕ تعذّر"], cx: ["cx", "⟲ أُلغي"] };
  const PAGE = 300;

  let entries = [], version = null, lang = "ar", busy = false;
  const imgs = new Map();            // اسم اللقطة ← data URL، أو وقت آخر محاولة فاشلة
  const view = { status: "all", range: "day", kind: "all", q: "", limit: PAGE, open: new Set(), stats: false };
  let durations = new Map();         // رقم العملية ← نص مدة الفتحة (من الحساس)

  const api = () => window.pywebview && window.pywebview.api;
  const tr = s => (window.i18n ? window.i18n.tr(s) : s);

  function group(st) {
    if (st === "ok") return "ok";
    if (st === "failed" || st === "rejected") return "bad";
    if (st === "cancelled") return "cx";
    return "ev";                                      // حدث (حساس، تنبيه…): بدون شارة
  }
  function num(x) { return Number.isInteger(x) ? String(x) : String(+x.toFixed(1)); }
  function clock(t) {
    const d = new Date(t * 1000);
    let h = d.getHours();
    const m = String(d.getMinutes()).padStart(2, "0");
    const ap = h < 12 ? "ص" : "م";
    h = h % 12 || 12;
    return `${h}:${m} ${ap}`;
  }
  function dayKey(t) { const d = new Date(t * 1000); return d.getFullYear() * 10000 + d.getMonth() * 100 + d.getDate(); }
  function dayLabel(t) {
    const d = new Date(t * 1000), now = new Date();
    const loc = lang === "ar" ? "ar-u-nu-latn-ca-gregory" : (lang || "en");
    let date;
    try {
      date = new Intl.DateTimeFormat(loc, { weekday: "long", day: "numeric", month: "long",
        year: d.getFullYear() === now.getFullYear() ? undefined : "numeric" }).format(d);
    } catch (e) { date = d.toDateString(); }
    const y = new Date(now); y.setDate(now.getDate() - 1);
    if (dayKey(t) === dayKey(now / 1000)) return `اليوم · ${date}`;
    if (dayKey(t) === dayKey(y / 1000)) return `أمس · ${date}`;
    return date;
  }
  function dur(sec) {
    sec = Math.max(0, Math.round(sec));
    if (sec < 60) return `${sec} ث`;
    const m = Math.round(sec / 60);
    if (m < 60) return `${m} د`;
    const h = Math.floor(m / 60), r = m % 60;
    return r ? `${h} س ${r} د` : `${h} س`;
  }
  // كل «انقفل» من الحساس مع «انفتح» اللي قبله: مدة الفتحة
  function pairOpenings(list) {
    const out = [], map = new Map();
    let openAt = null, openIdx = -1;
    list.forEach((e, i) => {
      if (e.k !== "sensor" || e.a !== "حساس الباب") return;
      if (e.d === "مفتوح") { openAt = e.t; openIdx = i; }
      else if (e.d === "مغلق" && openAt != null) {
        out.push({ from: openAt, to: e.t, sec: e.t - openAt });
        map.set(i, `انقفل بعد ${dur(e.t - openAt)} · انفتح ${clock(openAt)}`);
        openAt = null;
      }
    });
    if (openAt != null) map.set(openIdx, `مفتوح من ${dur(Date.now() / 1000 - openAt)}`);
    return { list: out, map, openNow: openAt };
  }
  function countText(n) {
    if (n === 1) return "عملية واحدة";
    if (n === 2) return "عمليتان";
    if (n >= 3 && n <= 10) return `${n} عمليات`;
    return `${n} عملية`;
  }

  // ---------- وصف كل عملية ----------
  function describe(e) {
    const g = group(e.st), cmd = NAMES[e.a];
    const d = (e.d || "").trim();
    const out = { g, title: "", why: "", more: "", icon: "l-dot", cls: "ev", src: "" };
    if (cmd) {
      [out.icon, out.cls] = ICON[e.a];
      out.title = e.sec != null ? `${cmd} · ${num(e.sec)} ث` : cmd;
      out.src = SOURCES[e.s] || e.s || "";
      if (g === "ok") out.why = (e.a in { quarter: 1, half: 1, partial: 1 }) ? "فتح ثم إيقاف" : "";
      else if (e.st === "rejected") out.why = d ? `ما انرسل: ${d.split("\n")[0]}` : "ما انرسل";
      else if (g === "cx") out.why = d || "أمر أحدث ألغاه";
      else out.why = d.split("\n")[0] || "فشل الإرسال";
      if (g === "bad" && e.st === "failed") out.more = (d ? `السبب: ${d}\n` : "") +
        "ما انعادت المحاولة تلقائياً (للأمان). راقب الباب.";
      else if (d && d.length > 60) out.more = d;
    } else if (e.a === "تأكيد الحركة") {
      out.icon = "l-warn"; out.cls = "warn";
      out.title = "الباب ما تحرك";
      out.why = d; out.more = d.length > 60 ? d : "";
    } else if (e.k === "sensor") {
      out.icon = "l-sensor";
      out.cls = "ev " + (d === "مفتوح" ? "opened" : d === "مغلق" ? "closed" : "");
      out.title = d ? `${e.a}: ${d}` : e.a;
    } else if (e.a === "تنبيه الغياب") {
      out.icon = "l-away"; out.cls = "away";
      out.title = "تنبيه الغياب: الباب انفتح";
      out.why = d;
    } else {
      out.icon = e.a === "المعايرة" ? "l-timer" : e.k === "camera" ? "l-cam" : e.k === "alert" ? "l-alert" : "l-dot";
      out.title = e.a;
      out.why = d;
      if (e.k === "camera" && e.st === "ok" && /\.mp4$/i.test(d)) { out.clip = d; out.why = ""; }
      if (e.k === "cmd") out.src = SOURCES[e.s] || "";
      if (d.length > 60) out.more = d;
    }
    return out;
  }

  // ---------- التصفية ----------
  function since() {
    const now = new Date();
    if (view.range === "day") { now.setHours(0, 0, 0, 0); return now / 1000; }
    if (view.range === "week") return now / 1000 - 7 * 86400;
    if (view.range === "month") return now / 1000 - 30 * 86400;
    return 0;
  }
  function matches(e, info, from, q) {
    if (e.t < from) return false;
    if (view.kind !== "all" && e.k !== view.kind) return false;
    if (q) {
      const hay = [info.title, info.why, info.src, e.d || "", BADGE[info.g] ? BADGE[info.g][1] : ""]
        .map(s => s + " " + tr(s)).join(" ").toLowerCase();
      if (!q.split(/\s+/).every(w => hay.includes(w))) return false;
    }
    return true;
  }

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function icon(id) {
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const u = document.createElementNS("http://www.w3.org/2000/svg", "use");
    u.setAttribute("href", "#" + id);
    s.appendChild(u);
    return s;
  }

  function render() {
    durations = pairOpenings(entries).map;
    if (view.stats) { renderStats(); return; }
    const from = since(), q = view.q.trim().toLowerCase();
    const counts = { all: 0, ok: 0, bad: 0, cx: 0 };
    const rows = [];
    for (let i = entries.length - 1; i >= 0; i--) {          // الأحدث أولاً
      const e = entries[i], info = describe(e);
      if (!matches(e, info, from, q)) continue;
      counts.all++;
      if (counts[info.g] != null) counts[info.g]++;
      if (view.status === "all" || view.status === info.g) rows.push([e, info, i]);
    }
    for (const k in counts) $(`[data-count=${k}]`).textContent = counts[k];

    const list = $("[data-list]");
    list.textContent = "";
    if (!rows.length) {
      const hint = view.range !== "all" ? "ما فيه عمليات في هذي الفترة. جرّب «الكل»." : "ما فيه عمليات.";
      list.appendChild(el("div", "lempty", q || view.status !== "all" || view.kind !== "all" ? "ما فيه نتائج." : hint));
      return;
    }
    const perDay = new Map();
    rows.forEach(([e]) => { const k = dayKey(e.t); perDay.set(k, (perDay.get(k) || 0) + 1); });
    let lastDay = null;
    rows.slice(0, view.limit).forEach(([e, info, i]) => {
      const k = dayKey(e.t);
      if (k !== lastDay) {
        lastDay = k;
        const h = el("div", "lday");
        h.append(el("span", "", dayLabel(e.t)), el("span", "", countText(perDay.get(k))));
        list.appendChild(h);
      }
      const id = `${e.t}-${i}`;
      if (durations.has(i) && !info.why) info.why = durations.get(i);
      const row = el(info.more ? "button" : "div", "litem" + (info.g === "bad" ? " fail" : "") + (info.more ? " more" : ""));
      if (info.more) { row.type = "button"; row.dataset.id = id; }
      const ic = el("div", "lic " + info.cls);
      ic.appendChild(icon(info.icon));
      const mid = el("div", "lmid");
      const t = el("div", "lt", info.title);
      if (info.src) t.appendChild(el("span", "lsrc", info.src));
      mid.appendChild(t);
      if (info.why || info.more || info.clip) {
        // السهم في عنصر لحاله عشان النص يترجم كامل
        const w = el("div", "lwhy");
        if (info.why) w.appendChild(el("span", "", info.why));
        if (info.clip) {
          const p = el("button", "lplay");
          p.type = "button";
          p.dataset.clip = info.clip;
          p.title = info.clip;
          p.append(icon("l-play"), el("span", "", "تشغيل"));
          w.appendChild(p);
        }
        if (info.more) w.appendChild(el("span", "larrow", view.open.has(id) ? " ▴" : " ▾"));
        mid.appendChild(w);
      }
      const end = el("div", "lend");
      end.appendChild(el("div", "ltm", clock(e.t)));
      if (BADGE[info.g]) end.appendChild(el("span", "lbadge " + BADGE[info.g][0], BADGE[info.g][1]));
      row.append(ic, mid);
      if (e.img) row.appendChild(thumb(e, info));
      row.appendChild(end);
      list.appendChild(row);
      if (info.more && view.open.has(id)) list.appendChild(el("div", "lexp", info.more));
    });
    if (rows.length > view.limit) {
      const b = el("button", "lmorebtn", `عرض المزيد (${rows.length - view.limit})`);
      b.type = "button";
      b.dataset.more = "1";
      list.appendChild(b);
    }
  }

  // ---------- الإحصائيات (من نفس السجل، حسب الفترة المختارة) ----------
  function renderStats() {
    const box = $("[data-statsview]");
    box.textContent = "";
    const from = since(), now = Date.now() / 1000;
    const pairs = pairOpenings(entries);
    const inRange = entries.filter(e => e.t >= from);
    const sensorOpens = inRange.filter(e => e.a === "حساس الباب" && e.d === "مفتوح");
    const cmdOpens = inRange.filter(e => NAMES[e.a] && e.a !== "close" && e.a !== "stop" && e.st === "ok");
    const opens = sensorOpens.length ? sensorOpens : cmdOpens;
    const spans = pairs.list.filter(p => p.to >= from);
    const total = spans.reduce((s, p) => s + p.sec, 0);
    const longest = spans.reduce((m, p) => (p.sec > (m ? m.sec : -1) ? p : m), null);
    const cmds = inRange.filter(e => NAMES[e.a]);
    const bad = cmds.filter(e => group(e.st) === "bad").length;
    const grid = el("div", "lsgrid");
    const stat = (big, label, small, wide) => {
      const b = el("div", "lsbox" + (wide ? " wide" : ""));
      b.append(el("b", "", big), el("span", "", label));
      if (small) b.appendChild(el("small", "", small));
      grid.appendChild(b);
    };
    stat(String(opens.length), "مرات الفتح", sensorOpens.length ? "من حساس الباب" : "من أوامر الفتح");
    stat(spans.length ? dur(total / spans.length) : "-", "متوسط مدة الفتح", spans.length ? `من ${countText(spans.length)}` : "");
    stat(longest ? dur(longest.sec) : "-", "أطول فتحة", longest ? `${dayLabel(longest.from)} · ${clock(longest.from)}` : "");
    stat(String(cmds.length), "أوامر من البرنامج", bad ? `${bad} منها تعذّر` : "كلها نجحت");
    if (pairs.openNow != null) stat(dur(now - pairs.openNow), "الباب مفتوح الحين من", clock(pairs.openNow), true);
    box.appendChild(grid);

    // رسم: مرات الفتح لكل يوم
    const days = view.range === "month" || view.range === "all" ? 30 : 7;
    box.appendChild(el("div", "lsh", `مرات الفتح لكل يوم (آخر ${days} يوم)`));
    const chart = el("div", "lchart");
    const counts = [];
    const src = sensorOpens.length || !cmdOpens.length ? entries.filter(e => e.a === "حساس الباب" && e.d === "مفتوح")
      : entries.filter(e => NAMES[e.a] && e.a !== "close" && e.a !== "stop" && e.st === "ok");
    for (let i = days - 1; i >= 0; i--) {
      const d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() - i);
      const a = d / 1000, b = a + 86400;
      counts.push([d, src.filter(e => e.t >= a && e.t < b).length]);
    }
    const max = Math.max(1, ...counts.map(c => c[1]));
    counts.forEach(([d, n], i) => {
      const bar = el("div", "lbar" + (i === counts.length - 1 ? " today" : ""));
      const fill = el("i");
      fill.style.height = `${Math.round((n / max) * 82)}%`;
      bar.title = `${d.toLocaleDateString()} : ${n}`;
      bar.append(el("em", "", n ? String(n) : ""), fill, el("u", "", days <= 7 || i % 5 === 4 || i === counts.length - 1 ? String(d.getDate()) : ""));
      chart.appendChild(bar);
    });
    box.appendChild(chart);

    // الأوامر حسب النوع والمصدر
    const byName = {}, bySrc = {};
    cmds.forEach(e => { byName[e.a] = (byName[e.a] || 0) + 1; bySrc[e.s] = (bySrc[e.s] || 0) + 1; });
    const rows = (title, obj, names) => {
      const keys = Object.keys(obj).sort((a, b) => obj[b] - obj[a]);
      if (!keys.length) return;
      box.appendChild(el("div", "lsh", title));
      keys.forEach(k => {
        const r = el("div", "lsrow");
        r.append(el("span", "", names[k] || k), el("span", "", String(obj[k])));
        box.appendChild(r);
      });
    };
    rows("الأوامر حسب النوع", byName, NAMES);
    rows("الأوامر حسب المصدر", bySrc, SOURCES);
    const extra = { "تنبيه الغياب": "تنبيهات الغياب", "تأكيد الحركة": "مرات ما تحرك الباب", "تنبيه الفتح الطويل": "تنبيهات الفتح الطويل" };
    const ex = {};
    inRange.forEach(e => { if (extra[e.a] && (e.a !== "تنبيه الفتح الطويل" || /^ظهر/.test(e.d || ""))) ex[e.a] = (ex[e.a] || 0) + 1; });
    rows("التنبيهات", ex, extra);
  }

  // ---------- لقطات الكاميرا ----------
  function thumb(e, info) {
    const im = el("img", "lthumb");
    im.alt = "";
    im.dataset.img = e.img;
    im.dataset.cap = `${tr(info.title)} · ${tr(clock(e.t))}`;
    const got = imgs.get(e.img);
    if (typeof got === "string") im.src = got;
    else {
      im.classList.add("wait");
      // اللقطة تنحفظ بعد العملية بثواني: نحاول مرة ثانية إذا العملية جديدة
      const fresh = Date.now() / 1000 - e.t < 40;
      if (got === undefined || (fresh && Date.now() - got > 2500)) loadImg(e.img);
      else if (!fresh) im.hidden = true;            // ما انحفظت لقطة
    }
    return im;
  }
  async function loadImg(name) {
    const a = api();
    if (!a || !a.log_image) return;
    imgs.set(name, Date.now());
    let url = null;
    try { url = await a.log_image(name); } catch (e) { url = null; }
    $$(`img[data-img="${name}"]`).forEach(im => {
      if (url) { im.src = url; im.classList.remove("wait"); im.hidden = false; }
      else {
        const t = +(entries.find(x => x.img === name) || {}).t || 0;
        if (Date.now() / 1000 - t >= 40) im.hidden = true;   // ما انحفظت لقطة
      }
    });
    if (url) imgs.set(name, url);
  }
  function showImg(im) {
    if (!im.src) return;
    const v = $("[data-view]");
    $("img", v).src = im.src;
    $("figcaption", v).textContent = im.dataset.cap || "";
    v.hidden = false;
  }
  $("[data-view]").addEventListener("click", () => { $("[data-view]").hidden = true; });
  document.addEventListener("keydown", e => { if (e.key === "Escape") $("[data-view]").hidden = true; });

  // ---------- البيانات ----------
  async function poll() {
    const a = api();
    if (!a || busy) return;
    busy = true;
    try {
      const r = await a.log_data(version);
      if (!r) return;
      let changed = false;
      if (r.theme && document.body.dataset.theme !== r.theme) document.body.dataset.theme = r.theme;
      if (r.lang && r.lang !== lang) { lang = r.lang; if (window.i18n) window.i18n.setLang(lang); changed = true; }
      if (r.entries) { entries = r.entries; changed = true; }
      version = r.v;
      if (changed) render();
      else $$("img.lthumb.wait").forEach(im => {
        const got = imgs.get(im.dataset.img);
        if (typeof got !== "string" && Date.now() - (got || 0) > 2500) loadImg(im.dataset.img);
      });
    } catch (e) { /* البرنامج مشغول: المحاولة الجاية */ }
    finally { busy = false; }
  }

  let toastTimer = 0;
  function toast(text, err) {
    const t = $("[data-toast]");
    t.textContent = text;
    t.classList.toggle("err", !!err);
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, 4000);
  }

  // ---------- الأزرار ----------
  $$("[data-status]").forEach(b => b.addEventListener("click", () => {
    view.status = b.dataset.status; view.limit = PAGE;
    $$("[data-status]").forEach(x => x.classList.toggle("on", x === b));
    render();
  }));
  ["range", "kind"].forEach(name => $$(`[data-${name}] button`).forEach(b => b.addEventListener("click", () => {
    view[name] = b.dataset.v; view.limit = PAGE;
    $$(`[data-${name}] button`).forEach(x => x.classList.toggle("on", x === b));
    render();
  })));
  let qTimer = 0;
  $("[data-q]").addEventListener("input", e => {
    clearTimeout(qTimer);
    qTimer = setTimeout(() => { view.q = e.target.value; view.limit = PAGE; render(); }, 150);
  });
  $("[data-list]").addEventListener("click", e => {
    const clip = e.target.closest("[data-clip]");
    if (clip) { e.stopPropagation(); const a = api(); if (a && a.open_clip) a.open_clip(clip.dataset.clip); return; }
    const im = e.target.closest("img.lthumb");
    if (im) { e.stopPropagation(); showImg(im); return; }
    const more = e.target.closest("[data-more]");
    if (more) { view.limit += PAGE; render(); return; }
    const row = e.target.closest(".litem.more");
    if (!row) return;
    const id = row.dataset.id;
    if (view.open.has(id)) view.open.delete(id); else view.open.add(id);
    render();
  });
  $("[data-export]").addEventListener("click", async () => {
    const a = api();
    if (!a) return;
    const r = await a.log_export();
    if (r && r.ok) toast(r.text);
    else if (r && r.ok === false) toast(r.error, true);
  });
  $("[data-stats]").addEventListener("click", e => {
    view.stats = !view.stats;
    e.currentTarget.setAttribute("aria-pressed", view.stats);
    $("[data-list]").hidden = view.stats;
    $("[data-statsview]").hidden = !view.stats;
    $$(".lsum, [data-kind], .lsearch").forEach(x => { x.style.display = view.stats ? "none" : ""; });
    render();
  });
  $("[data-textfile]").addEventListener("click", () => { const a = api(); if (a) a.open_log_file(); });

  function start() { poll(); setInterval(() => { if (!document.hidden) poll(); }, 2000); }
  window.logui = { render, set: (list, l) => { entries = list; if (l) lang = l; render(); } };
  if (api()) start(); else window.addEventListener("pywebviewready", start);
})();
