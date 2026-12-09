"use strict";
/* Кнопка «Печать или PDF» на странице выпуска: печать средствами браузера, PDF — через «Сохранить как PDF». */
const ajPrintBtn = document.getElementById("print");
if (ajPrintBtn) { ajPrintBtn.hidden = false; ajPrintBtn.addEventListener("click", () => window.print()); }

/* Карта доказательств: нажатие на метку «факт» показывает, что нашлось на странице источника. */
(() => {
  const data = document.getElementById("evmap");
  if (!data) return;
  const facts = JSON.parse(data.textContent);
  const TV = { ok: "подтверждено", part: "частично", fail: "не подтверждено", other: "о другом участнике", contra: "опровергнуто", closed: "нет доступа к источнику" };
  let pop = null, from = null;
  const close = () => { if (pop) { pop.remove(); pop = null; if (from) from.setAttribute("aria-expanded", "false"); } };
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const open = lbl => {
    const f = facts[+lbl.dataset.k];
    if (!f) return;
    close();
    pop = el("div", "evpop"); pop.setAttribute("role", "dialog"); pop.setAttribute("aria-label", "Доказательство");
    pop.append(el("span", "tv v-" + f.verdict, TV[f.verdict] + (f.trust != null ? " · " + f.trust.toFixed(2).replace(".", ",") : "")));
    pop.append(el("div", "", f.claim));
    if (f.quote) pop.append(el("blockquote", "", f.quote));
    else pop.append(el("small", "", f.verdict === "closed" ? "Страница не открылась серверу — сверить не удалось." : "Подходящей цитаты на странице не нашлось."));
    if (f.note) pop.append(el("small", "", f.note));
    if (/^https?:\/\//.test(f.url || "")) { const a = el("a", "", "Открыть источник"); a.href = f.url; a.target = "_blank"; a.rel = "noopener noreferrer"; const s = el("small"); s.append(a); pop.append(s); }
    document.body.append(pop);
    const r = lbl.getBoundingClientRect(), w = pop.offsetWidth;
    pop.style.left = Math.max(8, Math.min(window.scrollX + r.left - 12, window.scrollX + document.documentElement.clientWidth - w - 8)) + "px";
    pop.style.top = (window.scrollY + r.bottom + 8) + "px";
    from = lbl; lbl.setAttribute("aria-expanded", "true");
  };
  document.addEventListener("click", e => {
    const lbl = e.target.closest(".lbl.ev");
    if (lbl) { e.preventDefault(); return pop && from === lbl ? close() : open(lbl); }
    if (pop && !pop.contains(e.target)) close();
  });
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") { const f = from; close(); if (f) f.focus(); }
    const lbl = e.target.closest && e.target.closest(".lbl.ev");
    if (lbl && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); open(lbl); }
  });
})();
