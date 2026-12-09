"""«А ты знал?» — выпуск для чтения и скачивания: одна самодостаточная HTML-страница на белом фоне.

Всё внутри файла: стили, графики (SVG, нарисованные здесь же по данным дела), графики моделей (PNG в base64).
Поэтому скачанный файл открывается без сети и печатается в PDF средствами браузера.
Markdown выпуска переводится в HTML здесь же: сначала всё экранируется, ссылки допускаются только http(s).
"""
import base64
import html
import json
import math
import re
import time
from pathlib import Path

from . import ajgraph, db

E = html.escape
LBL = {"факт": "fact", "расчёт": "calc", "прогноз": "fc", "версия": "ver"}
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]


def ru_date(ts):
    t = time.gmtime(ts + 3 * 3600)
    return f"{t.tm_mday} {MONTHS[t.tm_mon - 1]} {t.tm_year}"


# ---------- Markdown → HTML ----------

def inline(s):
    s = E(s, quote=False)
    codes = []
    s = re.sub(r"`([^`]+)`", lambda m: codes.append(m.group(1)) or f"\x00{len(codes) - 1}\x00", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
               lambda m: f'<a href="{m.group(2).replace(chr(34), "%22")}">{m.group(1)}</a>', s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\*\w])\*(?![\s*])([^*\n]+?)(?<!\s)\*(?![\*\w])", r"<em>\1</em>", s)
    s = re.sub(r"\[(факт|расчёт|прогноз|версия)\](?!\()", lambda m: f'<span class="lbl l-{LBL[m.group(1)]}">{m.group(1)}</span>', s, flags=re.I)
    s = re.sub(r"(?<=\d) (?=\d{3}\b)", "\u202f", s)     # 1 545 851 не разрывается по строкам
    return re.sub(r"\x00(\d+)\x00", lambda m: f"<code>{codes[int(m.group(1))]}</code>", s)


def md(text):
    lines = (text or "").replace("\r", "").split("\n")
    out, i, para = [], 0, []

    def flush():
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
            para.clear()

    while i < len(lines):
        ln = lines[i].rstrip()
        st = ln.strip()
        if st.startswith("```"):
            flush()
            j = i + 1
            buf = []
            while j < len(lines) and not lines[j].strip().startswith("```"):
                buf.append(lines[j])
                j += 1
            out.append("<pre>" + E("\n".join(buf)) + "</pre>")
            i = j + 1
            continue
        if st.startswith("|") and i + 1 < len(lines) and re.match(r"^\|?\s*:?-{2,}", lines[i + 1].strip()):
            flush()
            cells = lambda r: [c.strip() for c in r.strip().strip("|").split("|")]  # noqa: E731
            head, al = cells(st), cells(lines[i + 1])
            align = ["r" if a.endswith(":") and not a.startswith(":") else "c" if a.startswith(":") and a.endswith(":") else "" for a in al]
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(cells(lines[i]))
                i += 1
            th = "".join(f'<th class="{align[k] if k < len(align) else ""}">{inline(c)}</th>' for k, c in enumerate(head))
            body = "".join("<tr>" + "".join(f'<td class="{align[k] if k < len(align) else ""}">{inline(c)}</td>' for k, c in enumerate(r)) + "</tr>" for r in rows)
            out.append(f'<div class="tbl"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>')
            continue
        m = re.match(r"^(#{1,4})\s+(.+)$", st)
        if m:
            flush()
            lv = min(4, max(2, len(m.group(1))))   # «#» в тексте выпуска — раздел: заголовок страницы уже есть
            out.append(f"<h{lv}>{inline(m.group(2))}</h{lv}>")
            i += 1
            continue
        if re.match(r"^(-{3,}|\*{3,})$", st):
            flush()
            out.append("<hr>")
            i += 1
            continue
        if st.startswith(">"):
            flush()
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip().lstrip(">").strip())
                i += 1
            out.append("<blockquote>" + inline(" ".join(buf)) + "</blockquote>")
            continue
        if re.match(r"^([-*+]|\d+[.)])\s+", st):
            flush()
            ordered = bool(re.match(r"^\d", st))
            items = []
            while i < len(lines):
                s2 = lines[i].strip()
                mm = re.match(r"^([-*+]|\d+[.)])\s+(.*)$", s2)
                if mm:
                    items.append(mm.group(2))
                elif s2 and items and lines[i].startswith((" ", "\t")):
                    items[-1] += " " + s2
                else:
                    break
                i += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{inline(x)}</li>" for x in items) + f"</{tag}>")
            continue
        if not st:
            flush()
        else:
            para.append(st)
        i += 1
    flush()
    return "\n".join(out)


def split_sections(body_html):
    """Делит HTML выпуска по заголовкам второго уровня: [(заголовок, html)]."""
    parts = re.split(r"(?=<h2>)", body_html)
    out = []
    for p in parts:
        m = re.match(r"<h2>(.*?)</h2>", p)
        out.append((re.sub(r"<[^>]+>", "", m.group(1)) if m else "", p))
    return out


# ---------- рисунки ----------

COL = {"company": "#2F5FB3", "asset": "#8A5A2B", "facility": "#C27A12", "vessel": "#16877F", "route": "#5E8A1E", "region": "#6B7B8A",
       "commodity": "#C2412F", "market": "#7B4FBF", "technology": "#1F86B8", "concept": "#8C7A3A", "regulation": "#A8325A", "person": "#C25A8F",
       "event": "#C25A1F", "metric": "#2E8B57"}


def _wrap(text, n):
    words, lines, cur = str(text).split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > n and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return lines


def _fmt(v):
    if v is None:
        return "—"
    a = abs(v)
    s = f"{v:,.0f}" if a >= 100 else f"{v:,.1f}" if a >= 10 else f"{v:,.2f}"
    return s.replace(",", " ").replace(".", ",")


def fig_probabilities(fcs):
    rows = [f for f in fcs if f.get("probability") is not None and (f.get("low") is None or f.get("high") is None)]
    if not rows:
        return ""
    W, lh = 720, 50
    H = 30 + lh * len(rows)
    x0, x1 = 300, 640
    g = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Вероятности событий по оценке редакции">']
    for t in (0, 25, 50, 75, 100):
        x = x0 + (x1 - x0) * t / 100
        g.append(f'<line x1="{x:.1f}" y1="18" x2="{x:.1f}" y2="{H - 6}" class="grid"/><text x="{x:.1f}" y="12" class="ax" text-anchor="middle">{t}%</text>')
    for k, f in enumerate(rows):
        y = 26 + k * lh
        p = max(0.0, min(1.0, f["probability"]))
        for j, ln in enumerate(_wrap(f["question"], 42)[:2]):
            g.append(f'<text x="0" y="{y + 15 + j * 16}" class="q">{E(ln)}</text>')
        g.append(f'<rect x="{x0}" y="{y + 6}" width="{x1 - x0}" height="18" rx="3" class="track"/>')
        g.append(f'<rect x="{x0}" y="{y + 6}" width="{(x1 - x0) * p:.1f}" height="18" rx="3" class="bar"/>')
        g.append(f'<text x="{x0 + (x1 - x0) * p + 6:.1f}" y="{y + 20}" class="val">{round(p * 100)}%</text>' if p < 0.9 else
                 f'<text x="{x0 + (x1 - x0) * p - 6:.1f}" y="{y + 20}" class="val in" text-anchor="end">{round(p * 100)}%</text>')
    g.append("</svg>")
    return "".join(g)


def fig_ranges(fcs):
    rows = [f for f in fcs if f.get("low") is not None and f.get("high") is not None and f["high"] > f["low"]]
    if not rows:
        return ""
    W, lh = 720, 54
    H = 10 + lh * len(rows)
    x0, x1 = 300, 690
    g = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Диапазоны количественных прогнозов">']
    for k, f in enumerate(rows):
        y = 8 + k * lh
        lo, hi, v = f["low"], f["high"], f.get("value")
        pad = (hi - lo) * 0.25
        a, b = lo - pad, hi + pad
        X = lambda z: x0 + (x1 - x0) * (z - a) / (b - a)  # noqa: E731
        for j, ln in enumerate(_wrap(f["question"], 42)[:2]):
            g.append(f'<text x="0" y="{y + 15 + j * 16}" class="q">{E(ln)}</text>')
        g.append(f'<line x1="{x0}" y1="{y + 22}" x2="{x1}" y2="{y + 22}" class="axis"/>')
        g.append(f'<rect x="{X(lo):.1f}" y="{y + 16}" width="{X(hi) - X(lo):.1f}" height="12" rx="6" class="rng"/>')
        g.append(f'<text x="{X(lo):.1f}" y="{y + 44}" class="ax" text-anchor="middle">{_fmt(lo)}</text>'
                 f'<text x="{X(hi):.1f}" y="{y + 44}" class="ax" text-anchor="middle">{_fmt(hi)}</text>')
        if v is not None and lo <= v <= hi:
            g.append(f'<circle cx="{X(v):.1f}" cy="{y + 22}" r="6" class="dot"/><text x="{X(v):.1f}" y="{y + 10}" class="val" text-anchor="middle">{_fmt(v)} {E(f.get("unit") or "")}</text>')
        else:
            g.append(f'<text x="{(X(lo) + X(hi)) / 2:.1f}" y="{y + 10}" class="val" text-anchor="middle">{E(f.get("unit") or "")}</text>')
    g.append("</svg>")
    return "".join(g)


def fig_labels(body):
    cnt = {k: len(re.findall(r"\[" + k + r"\]", body, re.I)) for k in LBL}
    tot = sum(cnt.values())
    if not tot:
        return ""
    W, x = 720, 0.0
    g = [f'<svg viewBox="0 0 {W} 54" role="img" aria-label="Из чего сделан выпуск: доли пометок">']
    for k, n in cnt.items():
        if not n:
            continue
        w = W * n / tot
        g.append(f'<rect x="{x:.1f}" y="0" width="{w:.1f}" height="22" class="l-{LBL[k]}"/>')
        if w > 70:
            g.append(f'<text x="{x + 8:.1f}" y="40" class="ax">{k} · {n}</text>')
        x += w
    g.append("</svg>")
    return "".join(g)


def _center(case_id, plan):
    t = ajgraph.target_id(plan)
    if t:
        return t
    r = db.one("SELECT n.id FROM aj_nodes n JOIN aj_node_cases nc ON nc.node_id=n.id WHERE nc.case_id=? AND n.layer='k' AND n.type IN ('company','asset') "
               "ORDER BY (SELECT COUNT(*) FROM aj_edges e WHERE e.src=n.id OR e.dst=n.id) DESC LIMIT 1", (case_id,))
    return r["id"] if r else None


def fig_graph(case_id, plan):
    """Объект и его ближайшие связи из картотеки: радиальная схема, классы — цветом."""
    c = _center(case_id, plan)
    if not c:
        return "", None
    center = db.one("SELECT id,name,type FROM aj_nodes WHERE id=?", (c,))
    rows = db.q("SELECT e.src,e.dst,e.rel,e.n,a.name an,a.type at,b.name bn,b.type bt FROM aj_edges e JOIN aj_nodes a ON a.id=e.src JOIN aj_nodes b ON b.id=e.dst "
                "WHERE (e.src=? OR e.dst=?) AND a.layer='k' AND b.layer='k' AND a.type!='metric' AND b.type!='metric' ORDER BY e.n DESC LIMIT 18", (c, c))
    if len(rows) < 2:
        return "", center
    nb = []
    for r in rows:
        out = r["src"] == c
        nb.append({"id": r["dst"] if out else r["src"], "name": r["bn"] if out else r["an"], "type": r["bt"] if out else r["at"],
                   "rel": ajgraph.RELATIONS.get(r["rel"], {}).get("label", r["rel"]), "out": out})
    nb.sort(key=lambda x: (x["type"], x["name"]))
    W, H, cx, cy, R = 720, 470, 360, 235, 175
    g = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Связи объекта в картотеке редакции">']
    pos = []
    for k, n in enumerate(nb):
        a = -math.pi / 2 + 2 * math.pi * k / len(nb)
        pos.append((cx + R * math.cos(a), cy + R * math.sin(a), a))
    for (x, y, a), n in zip(pos, nb):
        g.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" class="edge"/>')
        mx, my = cx + (x - cx) * 0.55, cy + (y - cy) * 0.55
        g.append(f'<text x="{mx:.1f}" y="{my:.1f}" class="rel" text-anchor="middle">{E(n["rel"] if n["out"] else "← " + n["rel"])}</text>')
    for (x, y, a), n in zip(pos, nb):
        col = COL.get(n["type"], "#777")
        g.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="8" fill="{col}"/>')
        right = math.cos(a) >= -0.05
        tx = x + (13 if right else -13)
        for j, ln in enumerate(_wrap(n["name"], 24)[:2]):
            g.append(f'<text x="{tx:.1f}" y="{y + 4 + j * 14 - (7 if len(_wrap(n["name"], 24)) > 1 else 0):.1f}" class="nm" text-anchor="{"start" if right else "end"}">{E(ln)}</text>')
    g.append(f'<circle cx="{cx}" cy="{cy}" r="15" fill="{COL.get(center["type"], "#333")}" class="ctr"/>')
    for j, ln in enumerate(_wrap(center["name"], 22)[:2]):
        g.append(f'<text x="{cx}" y="{cy + 34 + j * 15}" class="nm b" text-anchor="middle">{E(ln)}</text>')
    g.append("</svg>")
    types = sorted({n["type"] for n in nb} | {center["type"]})
    legend = " ".join(f'<span class="lg"><i style="background:{COL.get(t, "#777")}"></i>{E(ajgraph.CLASSES[t]["label"])}</span>' for t in types if t in ajgraph.CLASSES)
    return "".join(g) + f'<div class="legend">{legend}</div>', center


def tool_images(case_id):
    out = []
    for t in db.q("SELECT id,name,files FROM aj_tools WHERE case_id=? AND ok=1 ORDER BY id", (case_id,)):
        for f in json.loads(t["files"] or "[]")[:2]:
            p = Path(db.DATA_DIR) / "files" / f
            if re.fullmatch(r"u0_[0-9a-f]{12}_[\w.\- ()]+\.png", f) and p.exists() and p.stat().st_size < 3_000_000:
                out.append((t["name"], "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()))
    return out


# ---------- страница ----------

CSS = """
:root{--ink:#16191d;--ink2:#4a525c;--ink3:#7a838d;--line:#e3e1dc;--paper:#ffffff;--tint:#f6f4ef;--acc:#a3322a;
  --fact:#2f5fb3;--calc:#2e7d5b;--fc:#7b4fbf;--ver:#b4432f}
*{box-sizing:border-box}
html{background:#fff;color:var(--ink);-webkit-text-size-adjust:100%}
body{margin:0;font:18px/1.62 "Iowan Old Style","Charter","Georgia","Times New Roman",serif;font-kerning:normal}
.tools{position:sticky;top:0;z-index:5;background:rgba(255,255,255,.94);backdrop-filter:blur(6px);border-bottom:1px solid var(--line);
  font:14px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif}
.tools .in{max-width:1040px;margin:0 auto;padding:10px 24px;display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.tools b{font:italic 700 18px Georgia,serif;margin-right:auto}
.tools a,.tools button{font:inherit;color:var(--ink);text-decoration:none;border:1px solid var(--line);background:#fff;border-radius:8px;padding:6px 12px;cursor:pointer}
.tools a:hover,.tools button:hover{border-color:var(--ink3)}
.tools a:focus-visible,.tools button:focus-visible,a:focus-visible{outline:2px solid #d08a1e;outline-offset:2px}
main{max-width:1040px;margin:0 auto;padding:40px 24px 80px}
.mast{display:flex;align-items:baseline;justify-content:space-between;border-bottom:3px double var(--ink);padding-bottom:8px;margin-bottom:36px;
  font:13px/1.3 system-ui,sans-serif;color:var(--ink2)}
.mast span:first-child{font:italic 700 26px Georgia,serif;color:var(--ink)}
header.cover{max-width:760px;margin:0 auto 34px}
h1{font-size:44px;line-height:1.1;margin:0 0 20px;letter-spacing:-.012em;font-weight:700}
.lead{font-size:21px;line-height:1.55;color:var(--ink2);margin:0}
.meta{font:13px/1.4 system-ui,sans-serif;color:var(--ink3);margin-top:18px}
.legendline{font:13px/1.6 system-ui,sans-serif;color:var(--ink2);margin:18px 0 0}
article{max-width:700px;margin:0 auto}
article h2{font-size:28px;line-height:1.2;margin:52px 0 14px;padding-top:14px;border-top:1px solid var(--line)}
article h3{font-size:21px;margin:32px 0 10px}
article h4{font-size:18px;margin:24px 0 8px}
article p{margin:0 0 16px;hyphens:auto}
article a,.cover a{color:var(--ink);text-decoration-color:#b8b2a6;text-underline-offset:3px}
article a:hover,.cover a:hover{text-decoration-color:var(--ink)}
article ul,article ol{padding-left:22px;margin:0 0 16px}
article li{margin:0 0 8px}
blockquote{margin:22px 0;padding:4px 0 4px 18px;border-left:3px solid var(--acc);font-size:20px;color:var(--ink2)}
code{font:15px ui-monospace,Menlo,Consolas,monospace;background:var(--tint);padding:1px 4px;border-radius:3px}
pre{font:14px/1.5 ui-monospace,Menlo,Consolas,monospace;background:var(--tint);padding:14px;overflow:auto;border-radius:6px}
hr{border:0;border-top:1px solid var(--line);margin:32px 0}
.tbl{margin:22px -100px 26px;overflow-x:auto}
table{border-collapse:collapse;width:100%;font:14.5px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
th{text-align:left;font-weight:600;color:var(--ink2);border-bottom:2px solid var(--ink);padding:8px 10px;vertical-align:bottom}
td{border-bottom:1px solid var(--line);padding:9px 10px;vertical-align:top}
th.r,td.r{text-align:right;font-variant-numeric:tabular-nums}
th.c,td.c{text-align:center}
.lbl{display:inline-block;font:600 10.5px/1 system-ui,sans-serif;letter-spacing:.02em;padding:3px 6px 3px;border-radius:4px;vertical-align:2px;margin-right:2px}
.l-fact{background:#e7eef9;color:var(--fact)}.l-calc{background:#e4f2ea;color:var(--calc)}.l-fc{background:#efe8f8;color:var(--fc)}
.l-ver{background:#fff;color:var(--ver);box-shadow:inset 0 0 0 1px var(--ver)}
figure{margin:34px -100px 38px;padding:20px 24px 16px;background:var(--tint);border-radius:10px;break-inside:avoid}
figure svg{display:block;width:100%;height:auto}
figure img{display:block;max-width:100%;margin:0 auto;border-radius:4px;background:#fff}
figcaption{font:14px/1.5 system-ui,sans-serif;color:var(--ink2);margin-top:12px}
figcaption b{color:var(--ink)}
svg text{font-family:system-ui,-apple-system,"Segoe UI",sans-serif}
svg .q{font-size:13px;fill:var(--ink)}svg .ax{font-size:11.5px;fill:var(--ink3)}svg .val{font-size:13px;font-weight:600;fill:var(--ink)}
svg .val.in{fill:#fff}svg .grid{stroke:#dcd8cf;stroke-dasharray:2 3}svg .track{fill:#e9e5dc}svg .bar{fill:var(--fc)}
svg .axis{stroke:#cfcac0}svg .rng{fill:#d8cdee}svg .dot{fill:var(--fc);stroke:#fff;stroke-width:2}
svg .edge{stroke:#bdb6a8;stroke-width:1.2}svg .rel{font-size:10.5px;fill:var(--ink3)}svg .nm{font-size:12.5px;fill:var(--ink)}
svg .nm.b{font-weight:700;font-size:14px}svg .ctr{stroke:#fff;stroke-width:3}
svg rect.l-fact{fill:var(--fact)}svg rect.l-calc{fill:var(--calc)}svg rect.l-fc{fill:var(--fc)}svg rect.l-ver{fill:var(--ver)}
.legend{font:12.5px system-ui,sans-serif;color:var(--ink2);display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:8px}
.lg i{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px}
.facts{font:14.5px/1.5 system-ui,sans-serif}
.src{font:14px/1.55 system-ui,sans-serif;color:var(--ink2);word-break:break-word}
.src li{margin-bottom:4px}
.colophon{max-width:700px;margin:50px auto 0;padding-top:16px;border-top:3px double var(--ink);font:13px/1.6 system-ui,sans-serif;color:var(--ink3)}
@media (max-width:980px){.tbl,figure{margin-left:0;margin-right:0}}
@media (max-width:640px){body{font-size:17px}main{padding:24px 16px 60px}h1{font-size:32px}.lead{font-size:18.5px}
  article h2{font-size:24px}figure{padding:14px 12px;margin:26px -8px}.tools{position:static}.tools .in{padding:8px 16px;gap:6px}.tools b{display:none}
  .tools a,.tools button{padding:5px 9px;font-size:13px}.mast span:first-child{font-size:21px}.mast{flex-wrap:wrap;gap:4px}}
@media print{.tools{display:none}main{padding:0;max-width:none}body{font-size:11pt}h1{font-size:28pt}
  figure,table,blockquote{break-inside:avoid}article h2{break-after:avoid}a{color:inherit}
  .tbl,figure{margin-left:0;margin-right:0}@page{margin:18mm 16mm}}
"""


def render(iid, offline=False):
    i = db.one("SELECT * FROM aj_issues WHERE id=?", (iid,))
    if not i:
        return None
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (i["case_id"],)) or {}
    plan = json.loads(c.get("plan") or "{}")
    fcs = db.q("SELECT * FROM aj_forecasts WHERE case_id=? ORDER BY id", (i["case_id"],))
    sources = json.loads(i["sources"] or "[]")
    body_html = md(i["body"])
    secs = split_sections(body_html)
    figs = {"forecast": [], "physics": [], "start": [], "method": []}
    n = 0

    def figure(svg, cap):
        nonlocal n
        n += 1
        return f'<figure>{svg}<figcaption><b>Рис. {n}.</b> {cap}</figcaption></figure>'

    # порядок нумерации — порядок появления в тексте
    plan_fig = []
    g_svg, center = fig_graph(i["case_id"], plan)
    if g_svg:
        plan_fig.append(("start", g_svg, f"Что редакция знает об объекте «{E(center['name'])}»: ближайшие связи из картотеки. "
                                         "Каждая связь в картотеке хранит источник; подписи — тип связи по онтологии редакции."))
    for name, src in tool_images(i["case_id"]):
        plan_fig.append(("physics", f'<img src="{src}" alt="График модели «{E(name)}»">', f"График модели редакции «{E(name)}». Посчитано на сервере, без сети."))
    pr = fig_probabilities(fcs)
    if pr:
        plan_fig.append(("forecast", pr, "Прогнозы-события: вероятность по оценке редакции. Проверка — после наступления срока."))
    rg = fig_ranges(fcs)
    if rg:
        plan_fig.append(("forecast", rg, "Количественные прогнозы: полоса — диапазон P10–P90, точка — центральная оценка."))
    lb = fig_labels(i["body"])
    if lb:
        plan_fig.append(("method", lb, "Из чего сделан выпуск: сколько утверждений помечены как факт, расчёт, прогноз и версия."))

    def slot(title):
        t = title.lower()
        if "прогноз" in t:
            return "forecast"
        if "физик" in t or "арифмет" in t or "модел" in t:
            return "physics"
        if "начал" in t:
            return "start"
        if "считал" in t or "метод" in t:
            return "method"
        return None

    placed, parts = set(), []
    for title, h in secs:
        parts.append(h)
        s = slot(title)
        if s:
            for k, (where, svg, cap) in enumerate(plan_fig):
                if where == s and k not in placed:
                    parts.append(figure(svg, cap))
                    placed.add(k)
    rest = [figure(svg, cap) for k, (where, svg, cap) in enumerate(plan_fig) if k not in placed]
    article = "".join(parts) + "".join(rest)
    src_html = ("<h2>Все источники дела</h2><ol class=\"src\">" + "".join(f'<li><a href="{E(u)}">{E(u)}</a></li>' for u in sources if re.match(r"https?://", u)) + "</ol>") if sources else ""
    title = E(i["title"])
    links = "" if offline else (f'<a href="/#/journal">← Журнал</a><a href="/api/aj/issues/{iid}/read?download=1">Скачать HTML</a>'
                                f'<a href="/api/aj/issues/{iid}/docx">Скачать Word</a>'
                                f'<button type="button" id="print" hidden>Печать или PDF</button>')
    script = "" if offline else '<script src="/static/ajprint.js"></script>'
    return f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} — А ты знал?</title><style>{CSS}</style></head>
<body>
{'' if offline else f'<nav class="tools" aria-label="Действия с выпуском"><div class="in"><b>А ты знал?</b>{links}</div></nav>'}
<main>
<div class="mast"><span>А ты знал?</span><span>Журнал расследований · {ru_date(i['published_at'])}</span></div>
<header class="cover">
<h1>{title}</h1>
{f'<p class="lead">{inline(i["lead"])}</p>' if i['lead'] else ''}
<p class="legendline"><span class="lbl l-fact">факт</span> со ссылкой на источник · <span class="lbl l-calc">расчёт</span> по модели редакции ·
<span class="lbl l-fc">прогноз</span> с диапазоном и сроком · <span class="lbl l-ver">версия</span> — гипотеза редакции</p>
</header>
<article>
{article}
{src_html}
</article>
<footer class="colophon">Выпуск подготовили Детектив, Журналист и Ева — ИИ-агенты редакции «А ты знал?» на платформе Лоцман.
Только открытые источники. Каждое утверждение помечено: факт, расчёт, прогноз или версия. Сохранено {ru_date(time.time())}.</footer>
</main>
{script}
</body></html>"""


def to_markdown(iid):
    """Для Word: текст выпуска с лидом и источниками, пометки — словами в скобках."""
    i = db.one("SELECT * FROM aj_issues WHERE id=?", (iid,))
    if not i:
        return None, None
    fcs = db.q("SELECT * FROM aj_forecasts WHERE case_id=? ORDER BY id", (i["case_id"],))
    s = (f"> {i['lead']}\n\n" if i["lead"] else "") + i["body"]
    if fcs and "| Вопрос" not in i["body"]:
        s += "\n\n## Прогнозы редакции\n\n| Вопрос | Прогноз | Диапазон | Вероятность | Срок |\n|---|---|---|---:|---|\n" + "\n".join(
            f"| {f['question']} | {f['answer']} | {_fmt(f['low']) + '–' + _fmt(f['high']) + ' ' + (f['unit'] or '') if f['low'] is not None and f['high'] is not None else '—'} | "
            f"{str(round(f['probability'] * 100)) + '%' if f['probability'] is not None else '—'} | {f['horizon'] or '—'} |" for f in fcs)
    src = json.loads(i["sources"] or "[]")
    if src:
        s += "\n\n## Все источники дела\n\n" + "\n".join(f"- {u}" for u in src)
    return i["title"], s
