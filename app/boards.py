"""Доски расследования для сценарного моделирования.

Доска хранится как JSON: {"cards": [...], "links": [...]}. Карточка:
  id, kind, title, text, x, y, w, source_url, source_name, source_date, reliability, probability, status, tool_ref, steps
Связь: id, from, to, relation, label.
Формат совместим по смыслу с JSON Canvas (Obsidian): выгрузка в .canvas — canvas_export().
"""
import json
import re
import secrets
import time

from . import db

KINDS = {
    "question": "Вопрос", "plan": "План", "actor": "Участник", "evidence": "Улика",
    "hypothesis": "Версия", "indicator": "Индикатор", "calc": "Расчёт", "note": "Заметка",
}
RELATIONS = {"supports": "подтверждает", "contradicts": "опровергает", "causes": "влияет на",
             "involves": "касается", "related": "связано"}
WIDTH = {"question": 340, "plan": 300}
# Зоны раскладки относительно вопроса (0,0): старт, шаг по столбцу/строке, число в ряду
ZONES = {
    "question": (-170, -60, 0, 0, 1),
    "plan": (-780, -330, 0, 260, 1),
    "actor": (-500, -330, -290, 220, 2),
    "evidence": (-470, 200, 300, 240, 4),
    "hypothesis": (380, -330, 0, 240, 1),
    "indicator": (690, -330, 0, 200, 1),
    "calc": (-170, -330, 290, 0, 3),
    "note": (-470, 700, 300, 220, 4),
}
CARD_H = 200
CANVAS_COLOR = {"question": "2", "plan": "6", "actor": "5", "evidence": "3", "hypothesis": "6",
                "indicator": "1", "calc": "4", "note": None}
EDGE_COLOR = {"supports": "4", "contradicts": "1", "causes": "2", "involves": "5", "related": None}
MAX_CARDS = 400


def _id():
    return secrets.token_hex(4)


def empty():
    return {"cards": [], "links": []}


def load(board_id, user_id, dom):
    b = db.one("SELECT * FROM boards WHERE id=? AND user_id=? AND domain=?", (board_id, user_id, dom))
    if not b:
        return None
    try:
        b["data"] = json.loads(b["data"] or "{}")
    except Exception:
        b["data"] = empty()
    b["data"].setdefault("cards", [])
    b["data"].setdefault("links", [])
    return b


def save(board_id, data):
    db.run("UPDATE boards SET data=?, updated_at=? WHERE id=?", (json.dumps(data, ensure_ascii=False), db.now(), board_id))


def _txt(v, n):
    return (str(v).strip()[:n] if v not in (None, "") else None)


def clean_card(c, existing=None):
    """Нормализует карточку из клиента или от ИИ. Неизвестные поля отбрасываются."""
    out = dict(existing or {})
    kind = c.get("kind") if c.get("kind") in KINDS else out.get("kind", "note")
    out["kind"] = kind
    out["id"] = out.get("id") or (re.sub(r"[^\w-]", "", str(c.get("id") or ""))[:24] or _id())
    for k, n in (("title", 300), ("text", 6000), ("source_name", 200), ("source_date", 40), ("tool_ref", 40), ("status", 40)):
        if k in c:
            out[k] = _txt(c.get(k), n)
    if "source_url" in c:
        u = _txt(c.get("source_url"), 1000)
        out["source_url"] = u if u and re.match(r"^https?://", u) else None
    if "reliability" in c:
        out["reliability"] = c["reliability"] if c.get("reliability") in ("high", "medium", "low") else None
    if "probability" in c:
        p = c.get("probability")
        out["probability"] = max(0, min(100, round(float(p)))) if isinstance(p, (int, float)) else None
    if "steps" in c and isinstance(c.get("steps"), list):
        out["steps"] = [{"text": _txt(s.get("text"), 300) or "", "done": bool(s.get("done"))}
                        for s in c["steps"][:30] if isinstance(s, dict)]
    for k in ("x", "y", "w"):
        if isinstance(c.get(k), (int, float)):
            out[k] = round(float(c[k]))
    out.setdefault("title", "")
    out.setdefault("w", WIDTH.get(kind, 260))
    return out


def clean_link(l, ids):
    if l.get("from") not in ids or l.get("to") not in ids or l.get("from") == l.get("to"):
        return None
    return {"id": re.sub(r"[^\w-]", "", str(l.get("id") or ""))[:24] or _id(), "from": l["from"], "to": l["to"],
            "relation": l.get("relation") if l.get("relation") in RELATIONS else "related",
            "label": _txt(l.get("label"), 80)}


def clean_board(data):
    cards = [clean_card(c) for c in (data.get("cards") or [])[:MAX_CARDS] if isinstance(c, dict)]
    ids = {c["id"] for c in cards}
    links = [x for x in (clean_link(l, ids) for l in (data.get("links") or [])[:MAX_CARDS * 3] if isinstance(l, dict)) if x]
    return {"cards": cards, "links": links}


def _free_spot(data, kind):
    sx, sy, dx, dy, per = ZONES.get(kind, ZONES["note"])
    taken = [(c.get("x", 0), c.get("y", 0), c.get("w", 260)) for c in data["cards"]]
    w = WIDTH.get(kind, 260)
    for n in range(200):
        if per == 1:
            x, y = sx + (n // 6) * (w + 40) * (1 if dx >= 0 else -1), sy + (n % 6) * dy
        elif dy == 0:
            x, y = sx + n * dx, sy - (n // 8) * 230
        else:
            col, row = n % per, n // per
            x, y = sx + col * dx, sy + row * dy
        if all(abs(x - tx) > max(w, tw) - 10 or abs(y - ty) > CARD_H - 20 for tx, ty, tw in taken):
            return x, y
    return sx, sy + 3000


# ---------- операции ИИ ----------

def op_add(data, cards):
    keymap, added = {}, []
    pending_links = []
    for c in (cards or [])[:40]:
        if len(data["cards"]) >= MAX_CARDS:
            break
        card = clean_card({k: v for k, v in c.items() if k not in ("x", "y", "id")})
        if card["kind"] == "question" and any(x["kind"] == "question" for x in data["cards"]):
            card["kind"] = "note"
        card["x"], card["y"] = _free_spot(data, card["kind"])
        data["cards"].append(card)
        if c.get("key"):
            keymap[str(c["key"])] = card["id"]
        added.append({"id": card["id"], "key": c.get("key"), "title": card["title"]})
        for l in c.get("links") or []:
            pending_links.append({"from": card["id"], "to": l.get("to"), "relation": l.get("relation"), "label": l.get("label")})
    made = op_link(data, pending_links, keymap)
    return {"added": added, "links": made}


def op_link(data, links, keymap=None):
    keymap = keymap or {}
    ids = {c["id"] for c in data["cards"]}
    made = 0
    for l in (links or [])[:80]:
        l = {**l, "from": keymap.get(str(l.get("from")), l.get("from")), "to": keymap.get(str(l.get("to")), l.get("to"))}
        x = clean_link(l, ids)
        if x and not any(e["from"] == x["from"] and e["to"] == x["to"] for e in data["links"]):
            data["links"].append(x)
            made += 1
    return made


def op_update(data, cards):
    byid = {c["id"]: i for i, c in enumerate(data["cards"])}
    done = []
    for c in cards or []:
        i = byid.get(c.get("id"))
        if i is None:
            continue
        patch = {k: v for k, v in c.items() if v is not None and k not in ("id", "x", "y")}
        data["cards"][i] = clean_card(patch, data["cards"][i])
        done.append(c["id"])
    return {"updated": done}


def op_plan(data, steps):
    plan = next((c for c in data["cards"] if c["kind"] == "plan"), None)
    patch = {"kind": "plan", "title": "План расследования", "steps": steps}
    if plan:
        op_update(data, [{"id": plan["id"], **patch}])
        return {"plan": plan["id"]}
    return op_add(data, [patch])


def op_remove(data, ids):
    ids = set(ids or [])
    data["cards"] = [c for c in data["cards"] if c["id"] not in ids]
    data["links"] = [l for l in data["links"] if l["from"] not in ids and l["to"] not in ids]
    return {"removed": len(ids)}


def snapshot(data, limit=14000):
    """Компактное описание доски для модели."""
    lines = []
    for c in data["cards"]:
        bits = [f"[{c['id']}] {KINDS.get(c['kind'], c['kind'])}: {c.get('title') or ''}"]
        if c.get("probability") is not None:
            bits.append(f"вероятность {c['probability']}%")
        if c.get("reliability"):
            bits.append(f"достоверность {c['reliability']}")
        if c.get("source_name") or c.get("source_url"):
            bits.append(f"источник {c.get('source_name') or ''} {c.get('source_url') or ''} {c.get('source_date') or ''}".strip())
        if c.get("steps"):
            bits.append("шаги: " + "; ".join(("✓ " if s["done"] else "□ ") + s["text"] for s in c["steps"]))
        if c.get("text"):
            bits.append("— " + re.sub(r"\s+", " ", c["text"])[:400])
        lines.append(" | ".join(bits))
    for l in data["links"]:
        lines.append(f"связь {l['from']} → {l['to']}: {RELATIONS[l['relation']]}" + (f" ({l['label']})" if l.get("label") else ""))
    s = "\n".join(lines) or "(доска пуста)"
    return s if len(s) <= limit else s[:limit] + "\n…(обрезано)"


def run_op(board_id, user_id, name, args, dom):
    b = load(board_id, user_id, dom)
    if not b:
        return {"error": "доска не найдена"}, None
    data = b["data"]
    if name == "board_add":
        res = op_add(data, args.get("cards"))
    elif name == "board_link":
        res = {"links": op_link(data, args.get("links"))}
    elif name == "board_update":
        res = op_update(data, args.get("cards"))
    elif name == "board_plan":
        res = op_plan(data, args.get("steps"))
    elif name == "board_remove":
        res = op_remove(data, args.get("ids"))
    else:
        return {"error": "unknown"}, None
    save(board_id, data)
    return res, data


_N = {"type": ["string", "null"]}
_LINK = {"type": "object", "additionalProperties": False, "required": ["to", "relation", "label"],
         "properties": {"to": {"type": "string", "description": "id карточки на доске или key карточки из этого же вызова"},
                        "relation": {"type": "string", "enum": list(RELATIONS)}, "label": _N}}
BOARD_TOOLS = [{
    "type": "function", "name": "board_add", "strict": True,
    "description": ("Положить карточки на доску расследования. Раскладка по зонам автоматическая. "
                    "Улика — один проверяемый факт с источником и датой. Участник — компания, страна, ведомство или человек в публичной роли и его интересы. "
                    "Версия — сценарий ответа с вероятностью. Индикатор — наблюдаемый признак, что версия сбывается. Расчёт — итог вычисления."),
    "parameters": {"type": "object", "additionalProperties": False, "required": ["cards"], "properties": {"cards": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["key", "kind", "title", "text", "source_url", "source_name", "source_date", "reliability", "probability", "tool_ref", "links"],
        "properties": {
            "key": {"type": "string", "description": "Временная метка, чтобы связать карточки в одном вызове"},
            "kind": {"type": "string", "enum": [k for k in KINDS if k != "plan"]},
            "title": {"type": "string", "description": "Короткий заголовок, до 90 знаков"},
            "text": {"type": "string", "description": "Суть: факт, интересы, условия версии, что именно наблюдать"},
            "source_url": _N, "source_name": _N, "source_date": {"type": ["string", "null"], "description": "Дата публикации или события"},
            "reliability": {"type": ["string", "null"], "enum": ["high", "medium", "low", None]},
            "probability": {"type": ["number", "null"], "description": "Для версии: вероятность, %"},
            "tool_ref": {"type": ["string", "null"], "description": "Для расчёта: ссылка на программу из search_tools ('u12' или 'bvoyage')"},
            "links": {"type": "array", "items": _LINK}}}}}},
}, {
    "type": "function", "name": "board_link", "strict": True,
    "description": "Протянуть нити между карточками: что подтверждает или опровергает версию, кто на что влияет.",
    "parameters": {"type": "object", "additionalProperties": False, "required": ["links"], "properties": {"links": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["from", "to", "relation", "label"],
        "properties": {"from": {"type": "string"}, "to": {"type": "string"}, "relation": {"type": "string", "enum": list(RELATIONS)}, "label": _N}}}}},
}, {
    "type": "function", "name": "board_update", "strict": True,
    "description": "Изменить карточки: уточнить текст, пересчитать вероятность версии, поменять достоверность улики. null — не менять поле.",
    "parameters": {"type": "object", "additionalProperties": False, "required": ["cards"], "properties": {"cards": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "title", "text", "reliability", "probability", "status"],
        "properties": {"id": {"type": "string"}, "title": _N, "text": _N,
                       "reliability": {"type": ["string", "null"], "enum": ["high", "medium", "low", None]},
                       "probability": {"type": ["number", "null"]}, "status": {"type": ["string", "null"], "description": "Для индикатора: 'наблюдается', 'нет', 'неясно'"}}}}}},
}, {
    "type": "function", "name": "board_plan", "strict": True,
    "description": "Записать или обновить план расследования: шаги и отметки о выполнении.",
    "parameters": {"type": "object", "additionalProperties": False, "required": ["steps"], "properties": {"steps": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["text", "done"],
        "properties": {"text": {"type": "string"}, "done": {"type": "boolean"}}}}}},
}, {
    "type": "function", "name": "board_remove", "strict": True,
    "description": "Убрать с доски устаревшие или ошибочные карточки (только по просьбе пользователя или явные дубли).",
    "parameters": {"type": "object", "additionalProperties": False, "required": ["ids"], "properties": {"ids": {"type": "array", "items": {"type": "string"}}}},
}]


# ---------- Obsidian / JSON Canvas ----------

def _card_md(c):
    parts = [f"## {c.get('title') or KINDS.get(c['kind'])}", f"*{KINDS.get(c['kind'], '')}*"]
    if c.get("probability") is not None:
        parts.append(f"Вероятность: **{c['probability']}%**")
    if c.get("text"):
        parts.append(c["text"])
    if c.get("steps"):
        parts.append("\n".join(f"- [{'x' if s['done'] else ' '}] {s['text']}" for s in c["steps"]))
    if c.get("source_url") or c.get("source_name"):
        src = f"[{c.get('source_name') or 'источник'}]({c['source_url']})" if c.get("source_url") else c["source_name"]
        parts.append(f"Источник: {src}" + (f", {c['source_date']}" if c.get("source_date") else ""))
    if c.get("reliability"):
        parts.append("Достоверность: " + {"high": "высокая", "medium": "средняя", "low": "низкая"}[c["reliability"]])
    return "\n\n".join(parts)


def _sides(a, b):
    ax, ay = a["x"] + a["w"] / 2, a["y"] + CARD_H / 2
    bx, by = b["x"] + b["w"] / 2, b["y"] + CARD_H / 2
    if abs(bx - ax) > abs(by - ay):
        return ("right", "left") if bx > ax else ("left", "right")
    return ("bottom", "top") if by > ay else ("top", "bottom")


def canvas_export(data):
    nodes, edges, byid = [], [], {}
    for c in data["cards"]:
        c = {**c, "x": c.get("x", 0), "y": c.get("y", 0), "w": c.get("w", 260)}
        byid[c["id"]] = c
        n = {"id": c["id"], "type": "text", "text": _card_md(c), "x": c["x"], "y": c["y"], "width": c["w"],
             "height": CARD_H + (60 if c.get("steps") else 0), "lotsman": {k: v for k, v in c.items() if k not in ("x", "y", "w")}}
        if CANVAS_COLOR.get(c["kind"]):
            n["color"] = CANVAS_COLOR[c["kind"]]
        nodes.append(n)
    for l in data["links"]:
        if l["from"] in byid and l["to"] in byid:
            fs, ts = _sides(byid[l["from"]], byid[l["to"]])
            e = {"id": l["id"], "fromNode": l["from"], "fromSide": fs, "toNode": l["to"], "toSide": ts,
                 "label": l.get("label") or RELATIONS[l["relation"]]}
            if EDGE_COLOR.get(l["relation"]):
                e["color"] = EDGE_COLOR[l["relation"]]
            edges.append(e)
    return {"nodes": nodes, "edges": edges}


def canvas_import(obj):
    cards, links = [], []
    rel_by_color = {v: k for k, v in EDGE_COLOR.items() if v}
    kind_by_color = {"2": "question", "5": "actor", "3": "evidence", "6": "hypothesis", "1": "indicator", "4": "calc"}
    for n in (obj.get("nodes") or [])[:MAX_CARDS]:
        if n.get("type") == "group":
            continue
        meta = n.get("lotsman") if isinstance(n.get("lotsman"), dict) else None
        if meta:
            c = {**meta}
        else:
            text = n.get("text") or n.get("url") or n.get("file") or ""
            m = re.match(r"^\s*#+\s*(.+)", text)
            title = (m.group(1) if m else text.split("\n")[0])[:200]
            body = text[m.end():].strip() if m else "\n".join(text.split("\n")[1:]).strip()
            c = {"kind": kind_by_color.get(str(n.get("color")), "note"), "title": title, "text": body,
                 "source_url": n.get("url") if n.get("type") == "link" else None}
        c.update({"id": n.get("id"), "x": n.get("x", 0), "y": n.get("y", 0), "w": n.get("width", 260)})
        cards.append(c)
    for e in (obj.get("edges") or [])[:MAX_CARDS * 3]:
        links.append({"id": e.get("id"), "from": e.get("fromNode"), "to": e.get("toNode"),
                      "relation": rel_by_color.get(str(e.get("color")), "related"),
                      "label": e.get("label") if e.get("label") not in RELATIONS.values() else None})
    return clean_board({"cards": cards, "links": links})
