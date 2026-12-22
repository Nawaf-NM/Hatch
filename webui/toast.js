// نافذة الإشعار: تقرأ الإشعار الحالي من البرنامج، والأزرار ترجع الاختيار له.
// «اقفل الآن» يرسل أمر القفل مرة وحدة بس لما تضغطه (ما فيه أي إرسال تلقائي).
(function () {
  "use strict";
  const $ = s => document.querySelector(s);
  const api = () => window.pywebview && window.pywebview.api;
  let info = null, sent = false;

  function render(d) {
    info = d;
    document.body.dataset.theme = d.theme || "night";
    if (window.i18n) window.i18n.setLang(d.lang || "ar");
    $("[data-kind]").dataset.kind = d.kind || "";
    $("[data-title]").textContent = d.title || "";
    $("[data-text]").textContent = d.text || "";
    const box = $("[data-buttons]");
    box.textContent = "";
    (d.buttons || []).forEach(([choice, label], i) => {
      const b = document.createElement("button");
      b.type = "button";
      b.dataset.choice = choice;
      b.textContent = label;
      if (i === 0 && choice !== "ok") b.className = "main" + (choice === "close" ? " close" : "");
      box.appendChild(b);
    });
    if (d.img) loadImg(d.img, 0);
  }

  // اللقطة تنحفظ بعد الإشعار بثانية أو ثنتين
  async function loadImg(name, tries) {
    const a = api();
    let url = null;
    try { url = a && a.log_image ? await a.log_image(name) : null; } catch (e) { url = null; }
    if (url) { const im = $("[data-img]"); im.src = url; im.hidden = false; return; }
    if (tries < 8) setTimeout(() => loadImg(name, tries + 1), 1000);
  }

  document.addEventListener("click", e => {
    const b = e.target.closest("[data-choice]");
    if (!b || !info || sent) return;
    sent = true;                                  // ضغطة وحدة = اختيار واحد
    const a = api();
    if (a) a.toast_choice(info.id, b.dataset.choice);
  });

  async function start() {
    const a = api();
    if (!a) return;
    try { const d = await a.toast_data(); if (d && d.id) render(d); } catch (e) { /* ignore */ }
  }
  if (api()) start(); else window.addEventListener("pywebviewready", start);
  window.toastui = { render };
})();
