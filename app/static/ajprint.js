"use strict";
/* Кнопка «Печать или PDF» на странице выпуска: печать средствами браузера, PDF — через «Сохранить как PDF». */
const ajPrintBtn = document.getElementById("print");
if (ajPrintBtn) { ajPrintBtn.hidden = false; ajPrintBtn.addEventListener("click", () => window.print()); }
