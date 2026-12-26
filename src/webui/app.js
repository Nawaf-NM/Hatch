(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const COOLDOWN = 1500;
  const PRESET_CMD = { 25: "quarter", 50: "half", 75: "partial" };     // الزر الكبير يتعطل لحظة بعد ما يتبدل (فتح ↔ قفل) عشان ما ينضغط بالغلط

  let S = null;              // آخر حالة من بايثون
  let api = null;
  let layout = document.body.dataset.layout;
  let primary = null, primaryAt = 0;
  let message = null;        // {kind, title, text}
  let settingsOpen = false;
  let previewing = false;    // معاينة ثيم من نافذة الإعدادات قبل الحفظ
  const PAGE = document.body.dataset.page || "main";
  // خيارات نعم/لا في الإعدادات (نفس forms.TOGGLES): تنقرأ وتنحفظ كلها
  const TOGGLES = ["hotkeys_enabled", "notifications", "autostart", "start_minimized", "auto_layout",
                   "camera_live_limit", "camera_stats", "verify_move", "door_sound", "door_snapshots",
                   "clip_on_outside_open", "away_mode", "door_light"];   // "settings" = نافذة الإعدادات المستقلة

  // ---------- تركيب القوالب ----------
  $$(".slot-modes").forEach(el => el.appendChild($("#modes-tpl").content.cloneNode(true)));
  $$(".slot-partial").forEach(el => el.appendChild($("#partial-tpl").content.cloneNode(true)));
  $$(".slot-cam").forEach(el => el.appendChild($("#cam-tpl").content.cloneNode(true)));

  // ---------- رسمة الباب ----------
  // الألوان من الثيم (متغيرات --da-*)، الشكل واحد
  function doorArt(state) {
    const n = state === "open" ? 2 : 5;
    let slats = "";
    for (let i = 0; i < n; i++) {
      const h = state !== "open" && i === 4 ? 10 : 14;
      slats += `<rect class="da-slat" x="38" y="${60 + i * 18}" width="114" height="${h}" rx="3"/>`;
    }
    if (state === "open") slats += `<rect class="da-gap" x="38" y="96" width="114" height="44" rx="3"/>`;
    return `<svg viewBox="0 0 190 150" role="img" aria-label="رسم الباب">
      <path class="da-roof" d="M10 52 L95 8 L180 52" fill="none" stroke-width="6" stroke-linejoin="round" stroke-linecap="round"/>
      <circle class="da-light" cx="95" cy="34" r="6"/>
      <rect class="da-frame" x="28" y="50" width="134" height="96" rx="6" stroke-width="3"/>${slats}</svg>`;
  }

  // ---------- الثيمات: الأيقونات تتبدل مع الثيم ----------
  const ORIG = {};
  $$("svg symbol[id]").forEach(sym => { ORIG[sym.id] = sym.innerHTML; });
  const STROKE = (w, cap, body) => `<g fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="${cap}" stroke-linejoin="round">${body}</g>`;
  const NEON = body => `<g fill="none" style="stroke:var(--ip,url(#g-neon))" stroke-width="1.7" stroke-linecap="square" stroke-linejoin="miter">${body}</g>`;
  const GLOSS = body => `<g style="fill:var(--ip,url(#g-gloss))" stroke="rgba(255,255,255,.55)" stroke-width=".6">${body}</g>`;
  const BOLD = (body, w = 3.2) => STROKE(w, "round", body);
  const CHEVRONS = {
    "i-up": BOLD(`<path d="M6 15l6-6 6 6"/>`), "i-down": BOLD(`<path d="M6 9l6 6 6-6"/>`),
    "i-stop": `<rect x="6.5" y="6.5" width="11" height="11" rx="2.5" fill="currentColor"/>`,
  };
  const SOLID = {
    "i-up": `<path d="M12 5.5c.6 0 1.1.2 1.5.6l6 6.2a2 2 0 0 1-2.9 2.8L12 10.4l-4.6 4.7a2 2 0 0 1-2.9-2.8l6-6.2c.4-.4.9-.6 1.5-.6z" fill="currentColor"/>`,
    "i-down": `<path d="M12 18.5c-.6 0-1.1-.2-1.5-.6l-6-6.2a2 2 0 0 1 2.9-2.8l4.6 4.7 4.6-4.7a2 2 0 0 1 2.9 2.8l-6 6.2c-.4.4-.9.6-1.5.6z" fill="currentColor"/>`,
    "i-stop": `<rect x="5" y="5" width="14" height="14" rx="4" fill="currentColor"/>`,
    "i-lock": `<path fill="currentColor" fill-rule="evenodd" d="M7 10V7.5a5 5 0 0 1 10 0V10h.5A2.5 2.5 0 0 1 20 12.5v7a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 19.5v-7A2.5 2.5 0 0 1 6.5 10zm2.5 0h5V7.5a2.5 2.5 0 0 0-5 0z"/>`,
    "i-unlock": `<path fill="currentColor" fill-rule="evenodd" d="M7 10V7.5a5 5 0 0 1 9.6-2l-2.3 1A2.5 2.5 0 0 0 9.5 7.5V10h8A2.5 2.5 0 0 1 20 12.5v7a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 19.5v-7A2.5 2.5 0 0 1 6.5 10z"/>`,
    "i-gear": `<path fill="currentColor" fill-rule="evenodd" d="M10.3 2h3.4l.6 2.6 1.8.8 2.3-1.4 2.4 2.4-1.4 2.3.8 1.8 2.6.6v3.4l-2.6.6-.8 1.8 1.4 2.3-2.4 2.4-2.3-1.4-1.8.8-.6 2.6h-3.4l-.6-2.6-1.8-.8-2.3 1.4-2.4-2.4 1.4-2.3-.8-1.8L1 13.7v-3.4l2.6-.6.8-1.8L3 5.6 5.4 3.2l2.3 1.4 1.8-.8zM12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z"/>`,
    "i-timer": `<path fill="currentColor" fill-rule="evenodd" d="M9 1.5h6v2.2h-2v1.4a8.5 8.5 0 1 1-2 0V3.7H9zM12 8a1 1 0 0 0-1 1v4.4l2.8 2.8 1.4-1.4L13 12.6V9a1 1 0 0 0-1-1z"/>`,
    "i-list": `<rect x="3" y="4" width="18" height="4" rx="2" fill="currentColor"/><rect x="3" y="10" width="18" height="4" rx="2" fill="currentColor" opacity=".75"/><rect x="3" y="16" width="12" height="4" rx="2" fill="currentColor" opacity=".5"/>`,
    "i-user": `<circle cx="12" cy="7.5" r="4.5" fill="currentColor"/><path d="M3.5 21a8.5 7 0 0 1 17 0z" fill="currentColor"/>`,
    "i-cam": `<path fill="currentColor" d="M5 6h9a3 3 0 0 1 3 3v.5l3.6-2.2A1 1 0 0 1 22 8v8a1 1 0 0 1-1.4.9L17 14.5v.5a3 3 0 0 1-3 3H5a3 3 0 0 1-3-3V9a3 3 0 0 1 3-3z"/>`,
  };
  // الليلي: بطاقات وأيقونات باب قراج، والتنقل بلونين
  const DUO = (bg, body) => `<g fill="currentColor" opacity=".22">${bg}</g>${STROKE(2, "round", body)}`;
  const GARAGE = `<path d="M3 10l9-6 9 6v11H3z"/>`;
  const CARDS = {
    "i-up": STROKE(2.1, "round", `<path d="M3 10l9-6 9 6v11M3 10v11"/><path d="M6.5 12h11M6.5 15h11" opacity=".55"/><path d="M12 21v-4.5M9.8 18.6l2.2-2.2 2.2 2.2"/>`),
    "i-down": STROKE(2.1, "round", `${GARAGE}<path d="M6.5 12h11M6.5 15h11M6.5 18h11"/>`),
    "i-stop": STROKE(2.1, "round", GARAGE) + `<rect x="8.5" y="12" width="7" height="6" rx="1" fill="currentColor"/>`,
    "i-gear": DUO(`<circle cx="12" cy="12" r="9.5"/>`, `<circle cx="12" cy="12" r="3.2"/><path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5"/>`),
    "i-timer": DUO(`<circle cx="12" cy="13" r="8.5"/>`, `<path d="M12 8.5V13l3 2M9 2.5h6"/>`),
    "i-list": DUO(`<rect x="3.5" y="3.5" width="17" height="17" rx="4"/>`, `<path d="M8 9h8M8 13h8M8 17h5"/>`),
    "i-cam": DUO(`<rect x="3" y="7" width="13" height="11" rx="3"/>`, `<path d="M16 11l5-3v9l-5-3z"/>`),
    "i-user": DUO(`<circle cx="12" cy="12" r="10"/>`, `<circle cx="12" cy="9.5" r="3.2"/><path d="M6.5 18.5c1.2-2.3 3.2-3.5 5.5-3.5s4.3 1.2 5.5 3.5"/>`),
    "i-lock": STROKE(2, "round", `${GARAGE}<path d="M6.5 12h11M6.5 15h11M6.5 18h11"/>`),
    "i-unlock": STROKE(2, "round", `<path d="M3 21V10l9-6 9 6v11"/><path d="M6.5 12h11" /><path d="M6.5 15h11" opacity=".5"/>`),
  };
  const ICONS = { night: CARDS, remote: CHEVRONS };
  // شعار البرنامج بلون الثيم: [خلفية، الإطار، الفتحة، الشرائح]
  const LOGO = {
    night: ["#2c5caa", "#fff", "#10224a", "#e2ecfc"], remote: ["#2a2e35", "#cfd6e2", "#121418", "#4ee6a5"],
  };
  const THEMES = Object.keys(LOGO);
  let theme = null;
  function applyTheme(name) {
    if (!THEMES.includes(name)) name = "night";
    if (name === theme) return;
    theme = name;
    document.body.dataset.theme = name;
    const set = ICONS[name] || {};
    Object.keys(ORIG).forEach(id => {
      if (id === "logo") return;
      const sym = document.getElementById(id);
      if (sym) sym.innerHTML = set[id] || ORIG[id];
    });
    const [bg, frame, gap, slat] = LOGO[name];
    const logo = document.getElementById("logo");
    if (logo) logo.innerHTML = `<rect x="1" y="1" width="30" height="30" rx="${name === "remote" ? 15 : 8}" fill="${bg}"/><rect x="7" y="8" width="18" height="17" rx="2" fill="${frame}"/><rect x="9" y="11" width="14" height="14" fill="${gap}"/><rect x="10" y="12" width="12" height="2.6" rx="1" fill="${slat}"/><rect x="10" y="16" width="12" height="2.6" rx="1" fill="${slat}"/><rect x="10" y="20" width="12" height="2.6" rx="1" fill="${slat}"/>`;
  }

  function minutes(n) {
    if (n < 1) return "أقل من دقيقة";
    if (n === 1) return "دقيقة";
    if (n === 2) return "دقيقتين";
    if (n <= 10) return `${n} دقائق`;
    return `${n} دقيقة`;
  }

  // ---------- اختيار الوضع ----------
  // نفس القاعدة في app.py (pick_layout)
  function pick(w, h, cur) {
    if (cur === "grid" && w >= 700 && h >= 450) return "grid";   // وضع الكاميرات: بالاختيار بس
    if (w >= 700 && h >= 400 && w > h * 1.15) return "wide";
    if (w >= 380 && h >= 560) return "main";
    return "mini";
  }
  // بعد اختيار وضع: النافذة تتغير بالحجم المحفوظ له، وما نخلي التبديل التلقائي يرجّعها
  // لين تستقر. بعدها الحجم الحالي هو اللي يقرر.
  const SETTLE = 1200;
  let lockUntil = 0;
  let reported = null, reportedAt = 0;   // آخر شكل بلّغنا عنه بايثون (قبل ما يرد)
  // ---------- حجم الخط ----------
  // ثابت: zoom بالنسبة المختارة. تلقائي: يكبر مع النافذة (من 100% إلى 180%) حسب حجم كل وضع.
  const REF = { mini: [344, 290], main: [404, 720], wide: [804, 480], grid: [1294, 704] };
  function baseZoom() { return S && typeof S.ui_scale === "number" ? S.ui_scale : 1; }
  function zoomFor(name) {
    if (S && typeof S.ui_scale === "number") return S.ui_scale;
    if (PAGE === "settings") return 1;
    const [rw, rh] = REF[name] || REF.main;
    return Math.max(1, Math.min(1.8, innerWidth / rw, innerHeight / rh));
  }
  function applyZoom() {
    const z = zoomFor(layout), h = innerHeight / z;
    document.body.style.zoom = z;
    document.documentElement.style.setProperty("--vh", (h / 100) + "px");
    const c = document.body.classList;
    c.toggle("lt660", h < 660); c.toggle("lt640", h < 640);
    c.toggle("lt500", h < 500); c.toggle("lt420", h < 420);
  }
  // الوضع المناسب لمساحة النافذة (بالبكسل بعد التكبير الثابت)
  function fit() { const z = baseZoom(); return pick(innerWidth / z, innerHeight / z, layout); }

  function setLayout(name) {
    layout = name;
    document.body.dataset.layout = name;
    $$("[data-mode]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.mode === name)));
    applyZoom();
    if (S && PAGE !== "settings") { renderCam(S.camera); renderGrid(S); }
  }

  // ---------- وضع الكاميرات ----------
  // لوحة التحكم أول مربع (فوق يمين)، وبعدها مربع لكل كاميرا مفعّلة.
  function recText(since) {
    const d = Math.max(0, Math.floor(Date.now() / 1000 - since));
    const m = Math.floor(d / 60), x = d % 60;
    return `● تسجيل ${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}`;
  }
  function markRec(el, since, btn) {
    el.classList.toggle("recording", !!since);
    if (since) el.dataset.rec = since; else delete el.dataset.rec;
    if (btn) btn.title = since ? "إيقاف التسجيل وحفظ الفيديو" : "تسجيل فيديو";
  }
  setInterval(() => {
    $$("[data-rec]").forEach(el => {
      const t = $("[data-tile-state]", el) || $("[data-cam-badge]", el);
      if (t) t.textContent = recText(+el.dataset.rec);
    });
  }, 1000);
  function tileState(t) {
    if (t.rec) return recText(t.rec);
    if (t.state === "auth") return "تحتاج دخول";
    if (t.state === "error") return "خطأ";
    if (t.live) return t.state === "live" ? "● مباشر" : "جاري فتح البث...";
    if (t.still_at) return `صورة ${t.still_at}`;
    return t.state === "loading" ? "جاري جلب صورة..." : "";
  }
  function renderGrid(s) {
    const grid = $("#grid");
    const list = (s && s.cameras) || [];
    const n = list.length + 1;
    grid.style.setProperty("--cols", n <= 4 ? 2 : n <= 9 ? 3 : 4);
    $("[data-grid-empty]").hidden = list.length > 0;
    const have = new Map($$("[data-tile]", grid).map(el => [el.dataset.cid, el]));
    let prev = $(".gpanel", grid);
    list.forEach(t => {
      let el = have.get(t.id);
      have.delete(t.id);
      if (!el) {
        el = $("#tile-tpl").content.firstElementChild.cloneNode(true);
        el.dataset.cid = t.id;
      }
      if (prev.nextElementSibling !== el) prev.after(el);
      prev = el;
      const on = layout === "grid";
      const nl = on && t.live && nativeVideo();
      setSrc($("[data-cam-img]", el), on ? (t.live && !nl ? t.live_url : t.still) : null);
      el.classList.toggle("nlive", !!nl);
      el.dataset.state = t.state;
      el.classList.toggle("live", !!t.live);
      $("[data-tile-name]", el).textContent = t.name;
      $("[data-tile-state]", el).textContent = tileState(t);
      markLight($("[data-tiletool=light]", el), t.light);
      markRec(el, t.rec, $("[data-tiletool=rec]", el));
      $("[data-tiletool=rec]", el).hidden = !t.live && !t.rec;
      $("[data-cam-msg]", el).textContent = camMessage(t);
      $("[data-tile-hint]", el).textContent = t.state === "auth" || t.state === "error" ? ""
        : t.live ? "اضغط للإيقاف · العجلة للزوم" : "اضغط للبث المباشر · العجلة للزوم";
      applyZoomTo(el);
    });
    have.forEach(el => { setSrc($("[data-cam-img]", el), null); el.remove(); });
    fitPanel();
    requestAnimationFrame(fitPanel);         // بعد ما يتطبق الخط
  }
  // اللوحة تعرض كل شي يكفي له مكان؛ لو ما كفى نخفي بالترتيب (الأقل أهمية أول)
  // حالة الباب ما تنخفى أبداً: تصغر بس (f-door). اللي ينخفى: سطر الحالة، الوصف، الأزرار السفلية، الفتح الجزئي
  const PANEL_STEPS = ["f-status", "f-sub", "f-small", "f-door", "f-nav", "f-partial"];
  function fitPanel() {
    const g = $(".gpanel");
    if (!g || layout !== "grid" || !g.offsetParent) return;
    PANEL_STEPS.forEach(c => g.classList.remove(c));
    for (const c of PANEL_STEPS) {
      if (g.scrollHeight <= g.clientHeight + 1) break;
      g.classList.add(c);
    }
  }
  addEventListener("resize", () => requestAnimationFrame(fitPanel));
  // زر نور الكاميرا: يظهر بس للكاميرات اللي نورها مفعّل
  function markLight(btn, l) {
    if (!btn) return;
    btn.hidden = !l;
    if (!l) return;
    btn.classList.toggle("on", l.on === true);
    btn.classList.toggle("busy", !!l.busy);
    btn.classList.toggle("err", !!l.error);
    btn.disabled = !!l.busy;
    btn.title = l.error ? "نور الكاميرا: " + l.error : l.on ? "طفّ النور" : "شغّل النور";
  }
  function tileClick(el) {
    const t = ((S && S.cameras) || []).find(c => c.id === el.dataset.cid);
    if (!t) return;
    if (t.state === "auth") call("camera", "login", t.id);
    else if (t.live) { t.live = false; renderGrid(S); call("camera", "still", t.id); }
    else if (t.state === "error" && !t.still) call("camera", "refresh", t.id);
    else call("camera", "live", t.id);
  }

  // ---------- الزوم بعجلة الماوس ----------
  // لكل كاميرا زوم خاص (والمكان تحت المؤشر يبقى ثابت). السحب يحرّك الصورة وهي مكبّرة.
  const ZOOM_MAX = 8;
  const zooms = new Map();          // مفتاح الكاميرا → {z, x, y} (x وy كنسبة من حجم الصورة)
  function zoomKey(el) {
    if (el.dataset.cid) return "g:" + el.dataset.cid;
    const c = S && S.camera;
    return c ? `${layout}:${c.id}` : null;
  }
  function zoomHost(target) { return target.closest("[data-tile], .cam-view"); }
  function applyZoomTo(host) {
    const key = zoomKey(host), z = (key && zooms.get(key)) || { z: 1, x: 0, y: 0 };
    const img = $("[data-cam-img]", host);
    img.style.transform = z.z > 1 ? `translate(${z.x * 100}%, ${z.y * 100}%) scale(${z.z})` : "";
    host.classList.toggle("zoomed", z.z > 1);
    const badge = $("[data-zoomreset]", host);
    if (badge) { badge.hidden = z.z <= 1; badge.textContent = `×${z.z.toFixed(1)} · رجوع`; }
  }
  function clampZoom(z) {
    z.x = Math.min(0, Math.max(1 - z.z, z.x));
    z.y = Math.min(0, Math.max(1 - z.z, z.y));
    return z;
  }
  document.addEventListener("wheel", e => {
    const host = zoomHost(e.target);
    if (!host || !$("[data-cam-img]", host).getAttribute("src")) return;
    const key = zoomKey(host);
    if (!key) return;
    e.preventDefault();
    const box = $("[data-zoombox]", host).getBoundingClientRect();
    const fx = (e.clientX - box.left) / box.width, fy = (e.clientY - box.top) / box.height;
    const z = zooms.get(key) || { z: 1, x: 0, y: 0 };
    const nz = Math.min(ZOOM_MAX, Math.max(1, z.z * Math.exp(-e.deltaY * 0.0018)));
    const px = (fx - z.x) / z.z, py = (fy - z.y) / z.z;     // النقطة تحت المؤشر في الصورة
    const next = nz < 1.02 ? { z: 1, x: 0, y: 0 } : clampZoom({ z: nz, x: fx - nz * px, y: fy - nz * py });
    zooms.set(key, next);
    applyZoomTo(host);
  }, { passive: false });
  let drag = null, dragged = false;
  document.addEventListener("mousedown", e => {
    const host = zoomHost(e.target);
    if (e.button !== 0 || !host || !host.classList.contains("zoomed") || e.target.closest("[data-zoomreset], .tile-tools, .cam-tools, .cam-tabs")) return;
    const key = zoomKey(host), box = $("[data-zoombox]", host).getBoundingClientRect();
    drag = { host, key, sx: e.clientX, sy: e.clientY, w: box.width, h: box.height, start: Object.assign({}, zooms.get(key)) };
    dragged = false;
  });
  document.addEventListener("mousemove", e => {
    if (!drag) return;
    const dx = e.clientX - drag.sx, dy = e.clientY - drag.sy;
    if (!dragged && Math.hypot(dx, dy) < 4) return;
    dragged = true;
    drag.host.classList.add("dragging");
    zooms.set(drag.key, clampZoom({ z: drag.start.z, x: drag.start.x + dx / drag.w, y: drag.start.y + dy / drag.h }));
    applyZoomTo(drag.host);
  });
  addEventListener("mouseup", () => {
    if (drag) drag.host.classList.remove("dragging");
    drag = null;
    if (dragged) setTimeout(() => { dragged = false; }, 0);   // السحب ما يُحسب ضغطة
  });
  function resetZoom(host) { const key = zoomKey(host); if (key) zooms.delete(key); applyZoomTo(host); }

  // ---------- البث برسم مباشر من النظام ----------
  // المحرك يحجز مئات الميقات لو عرض الفيديو، فالبرنامج يرسمه فوق المربع مباشرة.
  // الصفحة تبلغ بس عن مكان كل مربع (والصورة الثابتة تبقى تحته).
  function nativeVideo() { return !!(S && S.native_video); }
  let sentRects = "";
  function videoRects() {
    if (!nativeVideo() || $$(".modal").some(m => !m.hidden)) return [];
    const full = $(".tile.full");
    const hosts = full ? [full].filter(h => h.classList.contains("nlive")) : $$(".nlive");
    const out = [];
    hosts.forEach(host => {
      const box = $("[data-zoombox]", host);
      if (!box || !box.offsetParent || !host.dataset.cid) return;
      // البث يعبّي المربع كامل؛ الاسم وشارة «مباشر» يرسمها البرنامج فوقه
      const r = box.getBoundingClientRect();
      // زوايا البث مثل إطار الثيم (الإطار على المربع الخارجي)
      const frame = host.matches("[data-tile]") ? host : ($(".cam-view", host) || host);
      const cs = getComputedStyle(frame);
      const rad = Math.max(0, (parseFloat(cs.borderTopLeftRadius) || 0) - (parseFloat(cs.borderTopWidth) || 0));
      const x = Math.max(r.left, 0), y = Math.max(r.top, 0);
      const x2 = Math.min(r.right, innerWidth), y2 = Math.min(r.bottom, innerHeight);
      if (x2 - x > 16 && y2 - y > 16)
        out.push({ cid: host.dataset.cid, key: zoomKey(host.matches("[data-tile]") ? host : $(".cam-view", host)) || "",
                   name: camName(host.dataset.cid), x: x, y: y, w: x2 - x, h: y2 - y, r: host.classList.contains("full") ? 0 : rad });
    });
    return out;
  }
  function camName(cid) {
    const c = ((S && S.cameras) || []).find(t => t.id === cid);
    return c ? c.name : "";
  }
  // ضغطتين على البث: تكبير/تصغير (من البرنامج)
  function videoFull(cid) {
    if (layout === "grid") {
      const el = $$("#grid [data-tile]").find(t => t.dataset.cid === String(cid));
      if (!el) return;
      const on = !el.classList.contains("full");
      $$("#grid .tile.full").forEach(t => t.classList.remove("full"));
      if (on) el.classList.add("full");
    } else camFull(!document.body.classList.contains("cam-full"));
    requestAnimationFrame(sendRects);
  }
  function sendRects() {
    if (PAGE === "settings") return;
    const list = videoRects(), k = JSON.stringify(list) + devicePixelRatio;
    if (k === sentRects) return;
    sentRects = k;
    try { window.pywebview.api.video_rects(list, devicePixelRatio); } catch (e) { sentRects = ""; }
  }
  setInterval(sendRects, 300);
  addEventListener("resize", () => requestAnimationFrame(sendRects));

  // ---------- الكاميرا ----------
  // الصورة تجي من سيرفر محلي (127.0.0.1). البث بس في الشكل الظاهر، وإزالة src تقفل الاتصال.
  function setSrc(img, src) {
    src = src || "";
    if (img.dataset.src === src) return;
    img.dataset.src = src;
    if (src) img.src = src; else img.removeAttribute("src");
  }
  function camMessage(c) {
    if (c.state === "auth") return (c.error || "الكاميرا تطلب اسم المستخدم وكلمة المرور") + "\nاضغط هنا للدخول";
    if (c.state === "error") return c.error + "\nاضغط للمحاولة مرة ثانية";
    if (c.state === "connecting" && !c.still) return "جاري فتح البث المباشر...";
    if (c.state === "loading" && !c.still) return "جاري جلب صورة من الكاميرا...";
    if (!c.still && !c.live) return "اضغط لعرض الكاميرا";
    return "";
  }
  function renderCam(c) {
    document.body.classList.toggle("has-cam", !!c);
    if (!c) document.body.classList.remove("cam-full");
    $$("[data-cam]").forEach(box => {
      const on = !!c && !!box.closest("#" + layout);
      box.hidden = !c;
      box.classList.toggle("on", on);
      const img = $("[data-cam-img]", box);
      if (!c) { setSrc(img, null); return; }
      const nl = on && c.live && nativeVideo();
      setSrc(img, on ? (c.live && !nl ? c.live_url : c.still) : null);
      box.classList.toggle("nlive", !!nl);
      box.dataset.cid = c.id;
      box.dataset.state = c.state;
      box.classList.toggle("live", !!c.live);
      $("[data-cam-msg]", box).textContent = camMessage(c);
      markLight($("[data-camtool=light]", box), c.light);
      markRec(box, c.rec, $("[data-camtool=rec]", box));
      $("[data-camtool=rec]", box).hidden = !c.live && !c.rec;
      $("[data-cam-badge]", box).textContent = c.rec ? recText(c.rec) : c.live
        ? (c.state === "live" ? "● مباشر · اضغط للإيقاف" : "جاري فتح البث...")
        : c.still ? `صورة ${c.still_at} · اضغط للبث المباشر` : "";
      $("[data-camtool=full]", box).title = document.body.classList.contains("cam-full") ? "تصغير" : "تكبير";
      applyZoomTo($(".cam-view", box));
      // أزرار التنقل بين الكاميرات (إذا أكثر من وحدة مفعّلة)
      const tabs = $("[data-camtabs]", box), list = (S && S.cameras) || [];
      tabs.hidden = list.length < 2;
      const key = list.map(t => [t.id, t.name, t.state, t.live, t.id === c.id].join(":")).join("|");
      if (!tabs.hidden && tabs.dataset.key !== key) {
        tabs.dataset.key = key;
        tabs.replaceChildren(...list.map(t => {
          const b = document.createElement("button");
          b.type = "button"; b.dataset.camsel = t.id; b.textContent = t.name;
          b.className = "cam-tab" + (t.id === c.id ? " active" : "") + (t.live ? " live" : "")
            + (t.state === "error" || t.state === "auth" ? " bad" : "");
          b.setAttribute("aria-pressed", String(t.id === c.id));
          return b;
        }));
      }
    });
  }
  function camClick() {
    const c = S && S.camera;
    if (!c) return;
    if (c.state === "auth") call("camera", "login");
    else if (c.live) { c.live = false; renderCam(c); call("camera", "still"); }
    else if (c.state === "error" && !c.still) call("camera", "refresh");
    else call("camera", "live");
  }
  function camFull(on) {
    document.body.classList.toggle("cam-full", on);
    if (S) renderCam(S.camera);
  }

  // ---------- العرض ----------
  function texts(s) {
    const door = s.door === true ? "open" : s.door === false ? "closed" : "unknown";
    let sub;
    if (door === "closed") sub = `من حساس القطعة · منذ ${s.door_since}`;
    else if (door === "open") {
      const m = s.door_minutes || 0;
      sub = `منذ ${minutes(m)}`;
      if (s.alert_minutes > 0 && m < s.alert_minutes) sub += ` · تنبيه بعد ${minutes(s.alert_minutes - m)}`;
    } else sub = s.conn === "offline" ? "غير متصل بالقطعة" : "ما وصلت قراءة من الحساس";
    const p = s.presets || {};
    return {
      door,
      t: {
        conn_text: s.conn_text,
        conn_line: s.conn_text,
        status: s.status,
        door_title: { open: "الباب مفتوح", closed: "الباب مغلق", unknown: "حالة الباب غير معروفة" }[door],
        door_short: { open: "مفتوح", closed: "مغلق", unknown: "غير معروف" }[door],
        door_sub: sub && sub.split(" · ").map(x => x.replace(/ /g, "\u00a0")).join(" · "),
        mini_sub: s.door_since ? `Hatch · منذ ${s.door_since}` : "Hatch",
        full_text: s.full ? `الفتح الكامل ${s.full} ث` : "بدون معايرة",
        sec_quarter: p.quarter ? `${p.quarter} ث` : "",
        sec_half: p.half ? `${p.half} ث` : "",
        sec_partial: p.partial ? `${p.partial} ث` : "",
        account_text: s.logged_in ? "تغيير الحساب" : "الحساب",
        alert_title: s.alert ? `الباب مفتوح من ${minutes(s.alert.minutes)}` : "",
        alert_text: s.alert ? (s.alert.sensor
          ? "حساس القطعة يقول إن الباب مفتوح."
          : "آخر أمر أُرسل كان «فتح»، ولم يُرسل قفل.") : "",
        alert_note: s.alert ? (s.alert.sensor
          ? "يختفي هذا التنبيه وحده لما ينقفل الباب."
          : "الحساس ما أرسل قراءة، فهذا مبني على آخر أمر. تأكد من الكاميرا.") : "",
        calib_note: s.calibration ? s.calibration.note || "" : "",
        calib_timer: calibTimer(s.calibration),
        cam_login_text: s.camera && s.camera.login_error ? s.camera.login_error : "الكاميرا تطلب اسم المستخدم وكلمة المرور.",
        cam_login_title: s.camera && s.camera.login_name && (s.cameras || []).length > 1 ? `دخول ${s.camera.login_name}` : "دخول الكاميرا",
      },
    };
  }

  function calibTimer(c) {
    if (!c) return "";
    if (c.phase === "running") return (c.elapsed || 0).toFixed(1);
    if (c.phase === "sending") return "جاري إرسال الفتح...";
    return c.current;
  }

  function render(s) {
    if (!s || typeof s !== "object") return;
    S = s;
    if (!previewing) { applyTheme(s.theme); setLang(s.lang); }
    if (PAGE === "settings") { applyZoom(); return; }
    requestAnimationFrame(sendRects);
    const v = texts(s);
    document.body.dataset.door = v.door;
    document.body.dataset.conn = s.conn;
    const waitingForPython = reported === layout && Date.now() - reportedAt < 1500;
    if (s.mode !== layout && !waitingForPython) { lockUntil = Date.now() + SETTLE; setLayout(s.mode); }
    else setLayout(layout);

    $$("[data-t]").forEach(el => { const k = el.dataset.t; if (k in v.t) el.textContent = v.t[k]; });
    $$("[data-t=status]").forEach(el => {
      el.title = el.textContent;                                        // لو انقص النص
      // «متصل وجاهز» تكرار لـ«متصل» اللي جنبها: نخفيها
      el.classList.toggle("dup", el.textContent.trim() === "متصل وجاهز");
    });
    $$("[data-away]").forEach(b => { b.hidden = !s.away; });
    renderCam(s.camera);
    renderGrid(s);
    $$("[data-art]").forEach(el => { if (el.dataset.state !== v.door) { el.innerHTML = doorArt(v.door); el.dataset.state = v.door; } });
    const icon = { open: "#i-unlock", closed: "#i-lock", unknown: "#i-help" }[v.door];
    $$("[data-icon]").forEach(u => u.setAttribute("href", icon));
    $$("[data-hk]").forEach(k => { k.textContent = (s.hotkeys || {})[k.dataset.hk] || ""; });

    // الزر الكبير في الوضع الطولي: عكس حالة الباب
    const want = s.door === true ? "close" : "open";
    if (want !== primary) {
      if (primary !== null) primaryAt = Date.now();
      primary = want;
    }
    const pb = $("[data-primary]");
    pb.classList.toggle("close", want === "close");
    $("[data-primary-text]").textContent = want === "close" ? "قفل الباب" : "فتح الباب";
    $("[data-primary-icon]").setAttribute("href", want === "close" ? "#i-down" : "#i-up");
    const other = want === "close" ? "open" : "close";
    const sb = $("[data-secondary]");
    sb.classList.toggle("open", other === "open");
    $("[data-secondary-text]").textContent = other === "close" ? "قفل" : "فتح";
    $("[data-secondary-icon]").setAttribute("href", other === "close" ? "#i-down" : "#i-up");
    cooldown();

    // الفتح الجزئي
    const ps = s.presets || {};
    $$("[data-show=manual]").forEach(el => { el.hidden = !!ps.quarter; });
    $$("[data-preset]").forEach(b => {
      const locked = !ps[PRESET_CMD[b.dataset.preset]] && b.dataset.preset !== "25";
      b.disabled = locked;
      b.title = locked ? "سوِّ المعايرة أول" : "";
    });
    $$(".box").forEach(b => { if (document.activeElement !== b) b.value = s.box; });

    // آخر العمليات
    const ul = $("[data-recent]");
    ul.replaceChildren(...(s.recent.length ? s.recent : [null]).map(r => {
      const li = document.createElement("li");
      if (!r) { li.className = "empty"; li.textContent = "لا توجد عمليات بعد"; return li; }
      if (!r.ok) li.className = "fail";
      const a = document.createElement("span"), b = document.createElement("span");
      a.textContent = r.text; b.textContent = r.time;
      li.append(a, b);
      return li;
    }));

    // المعايرة
    const c = s.calibration;
    if (c) {
      const ol = $("[data-steps]");
      if (!ol.children.length) ol.replaceChildren(...c.steps.map(t => { const li = document.createElement("li"); li.textContent = t; return li; }));
      ol.hidden = c.phase === "running";
      $("[data-calib=start]").hidden = c.phase === "running";
      $("[data-calib=start]").disabled = c.phase === "sending";
      $("[data-calib=finish]").hidden = c.phase !== "running";
      $(".timer").classList.toggle("running", c.phase === "running");
    }
    modals();
  }

  function cooldown() {
    const pb = $("[data-primary]");
    const left = COOLDOWN - (Date.now() - primaryAt);
    pb.classList.toggle("cooling", left > 0);
    if (left > 0) setTimeout(cooldown, left + 20);
  }

  function modals() {
    const s = PAGE === "settings" ? {} : (S || {});     // نافذة الإعدادات: النموذج فقط
    const show = {
      "m-alert": !!s.alert,
      "m-login": !!s.login,
      "m-camlogin": !!(s.camera && s.camera.login),
      "m-message": !!message,
      "m-calibration": !!s.calibration,
      "m-settings": settingsOpen,
    };
    // واحدة فقط ظاهرة، حسب الأهمية
    const top = Object.keys(show).find(k => show[k]);
    Object.keys(show).forEach(k => { $("#" + k).hidden = k !== top; });
    $("#overlay").hidden = !top;
    if (top === "m-login" && !$("#m-login").contains(document.activeElement)) $("#m-login [name=email]").focus();
    if (top === "m-camlogin" && !$("#m-camlogin").contains(document.activeElement)) $("#m-camlogin [name=user]").focus();
    if (top) document.body.classList.remove("cam-full");
  }

  // ---------- رسائل من بايثون ----------
  function showMessage(m) {
    message = m;
    $("[data-msg-title]").textContent = m.title || "";
    $("[data-msg-text]").textContent = m.text || "";
    $("#m-message h2").className = m.kind === "error" ? "danger" : "warn";
    modals();
  }

  // ---------- الأحداث ----------
  const call = (name, ...args) => api && api[name] && api[name](...args);
  const box = () => { const b = $(`#${layout} .box`) || $(".box"); return b ? b.value : null; };

  document.addEventListener("click", e => {
    if (dragged) { dragged = false; return; }            // كان سحب للصورة المكبّرة
    const reset = e.target.closest("[data-zoomreset]");
    if (reset) { resetZoom(zoomHost(reset)); return; }
    const tile = e.target.closest("[data-tile]");
    const tool = e.target.closest("[data-tiletool]");
    if (tool && tile) {
      if (tool.dataset.tiletool === "refresh") call("camera", "refresh", tile.dataset.cid);
      else if (tool.dataset.tiletool === "rec") call("camera", "record", tile.dataset.cid);
      else if (tool.dataset.tiletool === "light") call("camera", "light", tile.dataset.cid);
      else { tile.classList.toggle("full"); }
      return;
    }
    if (tile) { tileClick(tile); return; }
    const t = e.target.closest("button");
    if (!t || t.disabled) return;
    const d = t.dataset;
    if (d.camsel) { if (!S || !S.camera || S.camera.id !== d.camsel) call("camera", "select", d.camsel); }
    else if ("camview" in d) camClick();
    else if ("camdel" in d) { t.closest(".cam-item").remove(); camCount(); }
    else if ("camadd" in d) addCam();
    else if (d.camtool === "refresh") call("camera", "refresh");
    else if (d.camtool === "rec") call("camera", "record");
    else if (d.camtool === "light") call("camera", "light");
    else if (d.camtool === "full") camFull(!document.body.classList.contains("cam-full"));
    else if (d.cmd) call("command", d.cmd, box());
    else if ("primary" in d) {
      if (Date.now() - primaryAt < COOLDOWN) return;
      call("command", primary, box());
    } else if ("secondary" in d) call("command", primary === "close" ? "open" : "close", box());
    else if (d.preset) {
      if (S && S.presets && S.presets[PRESET_CMD[d.preset]]) call("preset", Number(d.preset));
      else if (d.preset === "25") call("command", "quarter", box());
    } else if (d.mode) {
      lockUntil = Date.now() + SETTLE;
      reported = null;
      setLayout(d.mode);
      call("set_mode", d.mode);
    }
    else if (d.action === "settings") call("open_settings");
    else if (d.action === "calibration") call("calibration", "open");
    else if (d.action === "log") call("open_log");
    else if (d.action === "account") {
      if (S && S.logged_in) call("forget");
      else showMessage({ kind: "info", title: "الحساب", text: "يطلب منك البرنامج الإيميل وكلمة المرور مع أول أمر ترسله." });
    } else if (d.alert) { if (S) S.alert = null; modals(); call("alert", d.alert); }
    else if (d.calib) {
      if (d.calib === "close" && S) { S.calibration = null; modals(); }
      call("calibration", d.calib);
    }
    else if ("close" in d) closeTop();
  });

  document.addEventListener("input", e => {
    if (!e.target.classList.contains("box")) return;
    $$(".box").forEach(b => { if (b !== e.target) b.value = e.target.value; });
    call("set_box", e.target.value);
  });

  function closeTop() {
    if (PAGE === "settings") { call("close_settings"); return; }
    const open = $(".modal:not([hidden])");
    if (!open) {
      const full = $(".tile.full");
      if (full) full.classList.remove("full");
      else if (document.body.classList.contains("cam-full")) camFull(false);
      return;
    }
    if (open.id === "m-alert") { if (S) S.alert = null; call("alert", "snooze"); }
    else if (open.id === "m-login") { if (S) S.login = false; $("#m-login").reset(); call("cancel_login"); }
    else if (open.id === "m-camlogin") { if (S && S.camera) S.camera.login = false; $("#m-camlogin").reset(); call("cancel_camera_login"); }
    else if (open.id === "m-message") message = null;
    else if (open.id === "m-calibration") { if (S) S.calibration = null; call("calibration", "close"); }
    else if (open.id === "m-settings") { settingsOpen = false; endPreview(); }
    modals();
  }
  document.addEventListener("keydown", e => { if (e.key === "Escape") closeTop(); });

  $("#m-login").addEventListener("submit", e => {
    e.preventDefault();
    const f = e.target;
    const email = f.email.value.trim(), password = f.password.value;
    f.reset();                                   // ما نخلي كلمة المرور في الصفحة
    if (S) S.login = false;
    modals();
    call("login", email, password);
  });

  $("#m-camlogin").addEventListener("submit", e => {
    e.preventDefault();
    const f = e.target;
    const user = f.user.value.trim(), password = f.password.value;
    f.reset();
    if (S && S.camera) S.camera.login = false;
    modals();
    call("camera_login", user, password);
  });

  // ---------- التحديث ----------
  function note(text, ok) {
    const err = $("[data-settings-error]");
    err.textContent = text; err.className = ok ? "ok" : "error"; err.hidden = !text;
  }

  // ---------- النسخة الاحتياطية ----------
  function runBackup(kind, btn) {
    if (!api || !api.backup) return;
    btn.disabled = true;
    Promise.resolve(api.backup(kind)).then(r => {
      btn.disabled = false;
      if (!r || r.ok === null) return;            // ما اختار ملف
      if (!r.ok) { note(r.error); return; }
      if (kind === "import") openSettings();      // النموذج يتعبى بالقيم المسترجعة
      setTimeout(() => note(r.text + (r.warnings && r.warnings.length ? " (" + r.warnings.join(" / ") + ")" : ""), true), 50);
    }, () => { btn.disabled = false; note("صار خطأ، جرب مرة ثانية"); });
  }
  document.addEventListener("click", e => {
    if (e.target.closest("[data-away]")) { call("set_away", false); return; }
    const b = e.target.closest("[data-backup]");
    if (b) runBackup(b.dataset.backup, b);
    if (e.target.closest("[data-open-recordings]") && api) api.open_recordings();
    const lc = e.target.closest("[data-lightcheck]");
    if (lc && api) {
      const it = lc.closest(".cam-item");
      if (!it || !it.dataset.id) return;
      if (PAGE === "settings") call("close_settings");               // نافذة مستقلة: تنقفل
      else { settingsOpen = false; endPreview(); modals(); }        // نقفل الإعدادات عشان تشوف البث
      api.light_check(it.dataset.id);
    }
  });


  // ---------- الإعدادات ----------
  let camForm = null;
  function camItem(c) {
    const el = $("#cam-item-tpl").content.firstElementChild.cloneNode(true);
    el.dataset.id = c.id || "";
    const q = $("[data-k=quality]", el);
    q.replaceChildren(...((camForm && camForm.qualities) || []).map(([v, label]) => {
      const o = document.createElement("option"); o.value = v; o.textContent = label; return o;
    }));
    $$("[data-k]", el).forEach(i => {
      const k = i.dataset.k;
      if (i.type === "checkbox") i.checked = !!c[k];
      else if (k !== "password") i.value = c[k] == null ? "" : c[k];
    });
    q.value = c.quality || "sub";
    const pw = $("[data-k=password]", el);
    pw.value = ""; pw.placeholder = c.has_password ? "محفوظة · اتركها فاضية" : "";
    const lp = $("[data-k=light_password]", el);
    lp.value = ""; lp.placeholder = c.has_light_password ? "محفوظة · اتركها فاضية" : "";
    const lightOn = () => { $$(".cam-light-pw", el).forEach(x => { x.hidden = !$("[data-k=light]", el).checked; }); };
    $("[data-k=light]", el).addEventListener("change", lightOn);
    lightOn();
    return el;
  }
  function camCount() {
    const n = $$("[data-camlist] .cam-item").length, max = (camForm && camForm.max_cameras) || 8;
    $("[data-camadd]").disabled = n >= max;
    $("[data-camadd]").textContent = n >= max ? `أقصى عدد ${max} كاميرات` : "+ إضافة كاميرا";
  }
  function addCam() {
    const list = $("[data-camlist]"), n = list.children.length + 1;
    const el = camItem({ name: `كاميرا ${n}`, port: "2020", quality: "sub", enabled: true });
    list.appendChild(el);
    camCount();
    $("[data-k=host]", el).focus();
    el.scrollIntoView({ block: "nearest" });
  }
  function openSettings() {
    if (!api) return;
    Promise.resolve(api.get_settings()).then(form => {
      const f = $("#m-settings");
      const keys = $("[data-keys]");
      keys.replaceChildren();
      Object.keys(form.hotkeys).forEach(cmd => {
        const l = document.createElement("span"); l.textContent = form.labels[cmd];
        const i = document.createElement("input"); i.name = "hk_" + cmd; i.value = form.hotkeys[cmd]; i.spellcheck = false;
        i.setAttribute("aria-label", "اختصار " + form.labels[cmd]);
        keys.append(l, i);
      });
      TOGGLES.forEach(k => { f[k].checked = !!form[k]; });
      camForm = form;
      $("[data-camlist]").replaceChildren(...(form.cameras || []).map(camItem));
      camCount();
      f.ui_scale.replaceChildren(...(form.scales || []).map(([v, label]) => {
        const o = document.createElement("option"); o.value = v; o.textContent = label; return o;
      }));
      f.ui_scale.value = form.ui_scale || "auto";
      f.theme.value = form.theme || "night";
      f.language.replaceChildren(...(form.languages || [["ar", "العربية"]]).map(([v, label]) => {
        const o = document.createElement("option"); o.value = v; o.textContent = label; return o;
      }));
      f.language.value = form.language || "ar";
      if (PAGE === "settings") setLang(form.language);
      ["min_interval", "full_open_seconds", "quarter_seconds", "half_seconds", "alert_minutes", "night_lat", "night_lon"].forEach(k => { f[k].value = form[k]; });
      $("[data-settings-error]").hidden = true;
      $("[data-version]").textContent = "الإصدار " + (form.version || "");
      settingsOpen = true;
      modals();
    });
  }

  // اللغة: i18n.js يترجم الصفحة؛ الاتجاه يتغير معها
  function setLang(code) {
    if (!window.i18n) return;
    const before = window.i18n.lang();
    if (window.i18n.setLang(code || "ar") !== before) { fitPanel(); requestAnimationFrame(fitPanel); }
  }
  function endPreview() { previewing = false; if (S) { applyTheme(S.theme); setLang(S.lang); } }
  $$("#m-settings [name=theme]").forEach(r => r.addEventListener("change", () => { previewing = true; applyTheme(r.value); }));
  $("#m-settings [name=language]").addEventListener("change", e => { previewing = true; setLang(e.target.value); });

  $("#m-settings").addEventListener("submit", e => {
    e.preventDefault();
    const f = e.target, form = { hotkeys: {} };
    $$("[data-keys] input").forEach(i => { form.hotkeys[i.name.slice(3)] = i.value; });
    TOGGLES.forEach(k => { form[k] = f[k].checked; });
    form.cameras = $$("[data-camlist] .cam-item").map(el => {
      const o = { id: el.dataset.id || "" };
      $$("[data-k]", el).forEach(i => { o[i.dataset.k] = i.type === "checkbox" ? i.checked : i.value; });
      return o;
    });
    $$("[data-camlist] [data-k=password], [data-camlist] [data-k=light_password]").forEach(i => { i.value = ""; });   // ما نخليها في الصفحة
    ["min_interval", "full_open_seconds", "quarter_seconds", "half_seconds", "alert_minutes", "night_lat", "night_lon"].forEach(k => { form[k] = f[k].value; });
    form.ui_scale = f.ui_scale.value;
    form.theme = f.theme.value || "night";
    form.language = f.language.value || "ar";
    Promise.resolve(api.save_settings(form)).then(r => {
      const err = $("[data-settings-error]");
      if (!r.ok) { note(r.error); return; }
      if (PAGE === "settings") {
        if (r.warnings && r.warnings.length) { note("انحفظت، بس: " + r.warnings.join(" / ")); return; }
        call("close_settings");
        return;
      }
      settingsOpen = false; previewing = false;
      if (r.warnings && r.warnings.length) showMessage({ kind: "warn", title: "تنبيه", text: r.warnings.join("\n") });
      modals();
    });
  });

  // ---------- تغيير حجم النافذة ----------
  let resizeTimer = null;
  function settle() {
    const wait = lockUntil - Date.now();
    if (wait > 0) { resizeTimer = setTimeout(settle, wait + 30); return; }
    if (!S || PAGE === "settings") return;   // نافذة الإعدادات ما تغيّر شكل النافذة الرئيسية
    const l = S.auto_layout ? fit() : layout;
    if (l !== layout) { setLayout(l); S.mode = l; }
    reported = l; reportedAt = Date.now();
    call("layout", l);              // بايثون يحفظ الحجم الحالي تحت الشكل الظاهر
  }
  addEventListener("resize", () => {
    applyZoom();
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(settle, 250);
  });

  // ---------- الربط مع بايثون ----------
  window.ui = { render, message: showMessage, videoFull };
  function connect() {
    api = window.pywebview && window.pywebview.api;
    if (!api) return;
    Promise.resolve(api.ready()).then(render);
    if (PAGE === "settings") openSettings();
  }
  if (window.pywebview && window.pywebview.api) connect();
  else addEventListener("pywebviewready", connect);
  setLayout(layout);
})();
