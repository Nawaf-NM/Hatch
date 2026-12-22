// ترجمة الصفحة: نفس طريقة i18n.py بالضبط. النصوص في الصفحة والبرنامج عربية،
// وأي نص عربي يظهر (ثابت أو يتغير) يترجم لحظة ما ينكتب. الرجوع للعربي يرجّع النص الأصلي.
(function () {
  "use strict";
  const DATA = window.I18N || {};
  const AR = /[\u0600-\u06FF]/;
  const TIME = /^(\d{1,2}:\d{2})\s*([\u0635\u0645])$/;
  const SEP = " · ";
  const ATTRS = ["title", "aria-label", "placeholder"];
  let lang = "ar", D = null, PATS = [], cache = new Map();
  const recs = new WeakMap();          // عقدة نص ← {src, out}
  const arecs = new WeakMap();         // عنصر ← {اسم الخاصية: {src, out}}

  function esc(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }
  function compile(text) {
    const pats = [];
    Object.keys(text).forEach(k => {
      if (k.includes("{}")) pats.push([k.replace(/\{\}/g, "").length,
        new RegExp("^" + esc(k).replace(/\\\{\\\}/g, "([\\s\\S]+?)") + "$"), text[k]]);
    });
    pats.sort((a, b) => b[0] - a[0]);
    return pats.map(p => [p[1], p[2]]);
  }
  function fill(t, groups) {
    const parts = t.split("{}");
    let out = parts[0];
    for (let i = 1; i < parts.length; i++) out += (groups[i - 1] || "") + parts[i];
    return out;
  }
  function tr(s) {
    if (!D || typeof s !== "string" || !AR.test(s)) return s;
    let hit = cache.get(s);
    if (hit === undefined) { hit = tr1(s); cache.set(s, hit); }
    return hit;
  }
  function tr1(s) {
    s = s.replace(/\u00a0/g, " ");            // مسافة ثابتة (للعربي) = مسافة عادية
    const core = s.trim();
    if (!core) return s;
    const lead = s.slice(0, s.length - s.trimStart().length), trail = s.slice(s.trimEnd().length);
    const text = D.text;
    if (Object.prototype.hasOwnProperty.call(text, core)) return lead + text[core] + trail;
    let m = TIME.exec(core);
    if (m) return lead + m[1] + " " + ((D.time || {})[m[2]] || m[2]) + trail;
    if (core.includes("\n")) return lead + core.split("\n").map(tr).join("\n") + trail;
    for (const [rx, val] of PATS) {
      m = rx.exec(core);
      if (m) return lead + fill(val, m.slice(1).map(tr)) + trail;
    }
    if (core.includes(SEP)) return lead + core.split(SEP).map(tr).join(SEP) + trail;
    return s;
  }

  // ---------- الصفحة ----------
  function doText(n) {
    const r = recs.get(n);
    const src = r && n.nodeValue === r.out ? r.src : n.nodeValue;
    if (!AR.test(src) && !r) return;
    const out = tr(src);
    recs.set(n, { src, out });
    if (n.nodeValue !== out) n.nodeValue = out;
  }
  function doAttrs(el) {
    let rs = arecs.get(el);
    ATTRS.forEach(a => {
      if (!el.hasAttribute(a)) return;
      const v = el.getAttribute(a), r = rs && rs[a];
      const src = r && v === r.out ? r.src : v;
      if (!AR.test(src) && !r) return;
      const out = tr(src);
      if (!rs) arecs.set(el, rs = {});
      rs[a] = { src, out };
      if (v !== out) el.setAttribute(a, out);
    });
  }
  function walk(root) {
    if (!root) return;
    if (root.nodeType === 3) { doText(root); return; }
    if (root.nodeType !== 1 && root.nodeType !== 11) return;
    if (root.nodeType === 1) {
      if (root.tagName === "SCRIPT" || root.tagName === "STYLE") return;
      doAttrs(root);
    }
    const it = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode: n => n.nodeType === 1 && (n.tagName === "SCRIPT" || n.tagName === "STYLE")
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
    let n;
    while ((n = it.nextNode())) { if (n.nodeType === 3) doText(n); else doAttrs(n); }
  }
  const obs = new MutationObserver(list => {
    for (const m of list) {
      if (m.type === "characterData") doText(m.target);
      else if (m.type === "attributes") doAttrs(m.target);
      else m.addedNodes.forEach(walk);
    }
  });

  function setLang(code) {
    const want = code && DATA[code] ? code : "ar";
    if (want === lang && obs._on) return lang;
    lang = want; D = DATA[want] || null; PATS = D ? compile(D.text) : []; cache = new Map();
    const html = document.documentElement;
    html.lang = lang;
    html.dir = D ? (D.dir || "ltr") : "rtl";
    document.body.dataset.lang = lang;
    walk(document.body);
    if (!obs._on) {
      obs.observe(document.body, { subtree: true, childList: true, characterData: true,
                                   attributes: true, attributeFilter: ATTRS });
      obs._on = true;
    }
    return lang;
  }
  window.i18n = { tr: s => tr(s), setLang, lang: () => lang,
                  names: () => Object.assign({ ar: "العربية" },
                    ...Object.keys(DATA).map(k => ({ [k]: DATA[k].name || k }))) };
})();
