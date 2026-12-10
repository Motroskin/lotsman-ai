"""Картотека редакции «А ты знал?»: онтология, граф знаний и граф рассуждений.

Зачем. Заметки и улики — это текст; по тексту нельзя спросить «через какие узлы этот завод вывозит продукцию и кто
это подтвердил». Граф хранит то же знание как сущности и связи, у каждой связи — происхождение (ссылка, заметка,
улика, модель). Так редакция:
  * переиспользует знание между делами: один и тот же порт или танкер — один узел, сколько бы дел его ни касалось;
  * подаёт агентам не всю книжку, а подграф вокруг объекта (локальный поиск по графу, как в GraphRAG);
  * видит, чего не знает: компетентностные вопросы онтологии (Grüninger & Fox) показывают пробелы, а Ева
    превращает их в задания для поля;
  * ловит расхождения: одно и то же число из разных источников или из расчёта против заявления.

Два слоя:
  k — знания о мире: компании, активы, объекты, суда, маршруты, регионы, товары, рынки, технологии, понятия,
      регулирование, публичные лица, события и показатели;
  r — рассуждения редакции (в духе Graph of Thoughts): заметки, модели, улики, гипотезы, находки и прогнозы,
      связанные «подтверждает / опровергает / выведено из / предсказывает».

Правила, которые держит код: тип узла и тип связи — только из онтологии; связь, не подходящая по области
определения и значений, отбрасывается (или разворачивается, если подходит наоборот); связь из поиска засчитывается
как факт, только если её ссылка была в материалах этого шага. Рассуждения строит код по номерам улик и моделей.
"""
import json
import re
import time

from . import db

# ---------- онтология ----------

CLASSES = {
    # слой знаний
    "company": {"label": "Компания", "layer": "k", "desc": "Юрлицо или группа: кто владеет, управляет, продаёт"},
    "asset": {"label": "Актив", "layer": "k", "desc": "Месторождение, проект, производственная линия"},
    "facility": {"label": "Объект", "layer": "k", "desc": "Завод, терминал, порт, хранилище, перевалочный комплекс"},
    "vessel": {"label": "Судно / флот", "layer": "k", "desc": "Конкретное судно, серия или класс судов"},
    "route": {"label": "Маршрут", "layer": "k", "desc": "Морской путь, плечо, коридор"},
    "region": {"label": "Регион", "layer": "k", "desc": "Географическое место: море, залив, полуостров, страна"},
    "commodity": {"label": "Товар", "layer": "k", "desc": "СПГ, газовый конденсат, нефть, уголь и т. п."},
    "market": {"label": "Рынок", "layer": "k", "desc": "Рынок сбыта или группа покупателей"},
    "technology": {"label": "Технология", "layer": "k", "desc": "Процесс, оборудование, ледовый класс"},
    "concept": {"label": "Понятие", "layer": "k", "desc": "Понятие из учебника, нужное для расчёта"},
    "regulation": {"label": "Регулирование", "layer": "k", "desc": "Закон, правило, санкции, разрешение"},
    "person": {"label": "Публичное лицо", "layer": "k", "desc": "Только в публичной роли: руководитель, акционер, чиновник"},
    "event": {"label": "Событие", "layer": "k", "desc": "Запуск, авария, сделка, решение с датой"},
    "metric": {"label": "Показатель", "layer": "k", "desc": "Числовая величина сущности; хранит наблюдения с источниками"},
    # слой рассуждений
    "note": {"label": "Заметка", "layer": "r", "desc": "Конспект понятия из записной книжки"},
    "model": {"label": "Модель", "layer": "r", "desc": "Расчёт редакции на Python"},
    "evidence": {"label": "Улика", "layer": "r", "desc": "Утверждение из открытого источника со ссылкой"},
    "hypothesis": {"label": "Гипотеза", "layer": "r", "desc": "Что редакция проверяет физикой и арифметикой"},
    "finding": {"label": "Находка", "layer": "r", "desc": "Вывод сверки: на чём держится и что опровергает"},
    "forecast": {"label": "Прогноз", "layer": "r", "desc": "Прогноз со стороны: ответ, диапазон, вероятность, срок"},
}
K = [k for k, v in CLASSES.items() if v["layer"] == "k"]
R = [k for k, v in CLASSES.items() if v["layer"] == "r"]
ENT = set(K) - {"metric"}

RELATIONS = {
    "owns": {"label": "владеет", "dom": {"company", "person"}, "rng": {"company", "asset", "facility", "vessel"}},
    "operates": {"label": "управляет", "dom": {"company"}, "rng": {"asset", "facility", "vessel", "route"}},
    "produces": {"label": "производит", "dom": {"company", "asset", "facility"}, "rng": {"commodity"}},
    "ships_via": {"label": "вывозит через", "dom": {"company", "asset", "facility", "commodity"}, "rng": {"route", "facility"}},
    "transships_at": {"label": "перевалка в", "dom": {"company", "asset", "vessel", "commodity", "route"}, "rng": {"facility"}},
    "connects": {"label": "соединяет", "dom": {"route"}, "rng": {"facility", "market", "asset", "region"}},
    "serves": {"label": "обслуживает", "dom": {"vessel", "facility"}, "rng": {"route", "asset", "facility", "market", "company"}},
    "sells_to": {"label": "продаёт", "dom": {"company", "asset"}, "rng": {"company", "market"}},
    "located_in": {"label": "находится в", "dom": {"company", "asset", "facility", "route", "event", "market"}, "rng": {"region"}},
    "uses": {"label": "использует", "dom": {"company", "asset", "facility", "vessel"}, "rng": {"technology"}},
    # Только если источник прямо говорит, что ИМЕННО этот участник пользовался объектом. Принадлежность группе — не доступ.
    "uses_infra": {"label": "фактически пользуется", "dom": {"company", "asset", "vessel"}, "rng": {"facility", "route", "vessel"}},
    "constrained_by": {"label": "ограничено", "dom": ENT, "rng": {"regulation", "event", "concept", "region", "technology"}},
    "affects": {"label": "влияет на", "dom": {"event", "regulation"}, "rng": ENT},
    "role_in": {"label": "роль в", "dom": {"person"}, "rng": {"company", "asset", "regulation", "event"}},
    "is_a": {"label": "вид", "dom": {"concept", "technology", "commodity", "vessel"}, "rng": {"concept", "technology", "commodity", "vessel"}},
    "part_of": {"label": "часть", "dom": ENT, "rng": ENT},
    "depends_on": {"label": "зависит от", "dom": ENT, "rng": ENT},
    "has_metric": {"label": "показатель", "dom": ENT, "rng": {"metric"}},
    # рассуждения — строит код
    "about": {"label": "о чём", "dom": set(R), "rng": set(K), "auto": True},
    "supports": {"label": "подтверждает", "dom": {"evidence", "model", "note", "finding"}, "rng": {"hypothesis", "finding", "forecast", "evidence"}, "auto": True},
    "refutes": {"label": "опровергает", "dom": {"evidence", "model", "note", "finding"}, "rng": {"hypothesis", "finding", "forecast", "evidence"}, "auto": True},
    "derives_from": {"label": "выведено из", "dom": {"finding", "forecast", "model"}, "rng": {"model", "evidence", "note", "finding"}, "auto": True},
    "predicts": {"label": "предсказывает", "dom": {"forecast"}, "rng": set(K), "auto": True},
    "computed_by": {"label": "посчитано", "dom": {"metric"}, "rng": {"model"}, "auto": True},
}
GENERIC = {"part_of", "depends_on", "constrained_by", "affects", "has_metric", "about", "predicts"}
LABEL_RANK = {"факт": 0, "расчёт": 1, "прогноз": 2, "версия": 3, "связь": 4}

# Компетентностные вопросы: что картотека обязана уметь ответить про объект расследования.
# (вопрос, связи, типы на другом конце или None, минимум, что искать в поле)
CQ = {
    "company": [
        ("Что производит?", {"produces"}, None, 1, "продукция объём производства"),
        ("Какими активами и объектами владеет или управляет?", {"owns", "operates"}, {"asset", "facility"}, 1, "активы проекты заводы терминалы"),
        ("Как вывозит продукцию: маршруты и узлы?", {"ships_via", "transships_at", "connects"}, None, 1, "маршрут вывоза перевалка терминал"),
        ("Какими объектами фактически пользуется (а не просто существуют рядом)?", {"uses_infra"}, None, 1, "перевалка с судна на судно хранилище терминал фактически"),
        ("Каким флотом?", {"operates", "owns", "serves", "transships_at"}, {"vessel"}, 1, "флот суда танкеры фрахт"),
        ("Кому продаёт?", {"sells_to"}, None, 1, "покупатели контракты поставки"),
        ("Что её ограничивает?", {"constrained_by", "affects"}, None, 1, "санкции ограничения ледовая навигация"),
        ("Ключевые числа (не меньше трёх)?", {"has_metric"}, None, 3, "мощность млн тонн отчёт"),
        ("Кто публично принимает решения?", {"role_in"}, {"person"}, 1, "руководство акционеры"),
    ],
    "asset": [
        ("Кто владеет и управляет?", {"owns", "operates"}, {"company"}, 1, "владелец оператор доли"),
        ("Что производит?", {"produces"}, None, 1, "продукция мощность"),
        ("Как вывозит?", {"ships_via", "transships_at", "connects"}, None, 1, "вывоз маршрут терминал"),
        ("Какими объектами фактически пользуется?", {"uses_infra"}, None, 1, "перевалка хранилище терминал фактически"),
        ("Где находится?", {"located_in"}, None, 1, "расположение"),
        ("Ключевые числа?", {"has_metric"}, None, 2, "мощность объём млн тонн"),
        ("Что ограничивает?", {"constrained_by", "affects"}, None, 1, "ограничения санкции лёд"),
    ],
    "facility": [
        ("Кто владеет и управляет?", {"owns", "operates"}, {"company"}, 1, "оператор владелец"),
        ("Что через него идёт?", {"ships_via", "transships_at", "serves", "produces"}, None, 1, "грузооборот перевалка"),
        ("Где находится?", {"located_in"}, None, 1, "расположение"),
        ("Ключевые числа?", {"has_metric"}, None, 2, "мощность грузооборот"),
    ],
}
CQ_DEFAULT = [("Связи с другими сущностями (не меньше трёх)?", None, None, 3, "что это и как устроено"),
              ("Есть ли числа?", {"has_metric"}, None, 1, "ключевые показатели")]

SCHEMA = """
CREATE TABLE IF NOT EXISTS aj_nodes (
  id INTEGER PRIMARY KEY, type TEXT NOT NULL, name TEXT NOT NULL, norm TEXT NOT NULL, layer TEXT NOT NULL DEFAULT 'k',
  summary TEXT, props TEXT NOT NULL DEFAULT '{}', ref TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS aj_nodes_norm ON aj_nodes(norm);
CREATE INDEX IF NOT EXISTS aj_nodes_ref ON aj_nodes(ref);
CREATE TABLE IF NOT EXISTS aj_aliases (norm TEXT PRIMARY KEY, node_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS aj_edges (
  id INTEGER PRIMARY KEY, src INTEGER NOT NULL, dst INTEGER NOT NULL, rel TEXT NOT NULL, prov TEXT NOT NULL DEFAULT '[]',
  n INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL, updated_at REAL NOT NULL, UNIQUE(src, dst, rel)
);
CREATE INDEX IF NOT EXISTS aj_edges_d ON aj_edges(dst);
CREATE TABLE IF NOT EXISTS aj_node_cases (node_id INTEGER NOT NULL, case_id INTEGER NOT NULL, PRIMARY KEY(node_id, case_id));
CREATE INDEX IF NOT EXISTS aj_node_cases_c ON aj_node_cases(case_id);
CREATE TABLE IF NOT EXISTS aj_history (
  id INTEGER PRIMARY KEY, node_id INTEGER NOT NULL, what TEXT NOT NULL, old TEXT, new TEXT, at TEXT, src TEXT, case_id INTEGER, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS aj_history_node ON aj_history(node_id, id);
"""


def init():
    db.conn().executescript(SCHEMA)
    for t, col in (("aj_notes", "graph_at REAL"), ("aj_evidence", "graph_at REAL"), ("aj_forecasts", "links TEXT")):
        try:
            db.conn().execute(f"ALTER TABLE {t} ADD COLUMN {col}")
        except Exception:  # noqa: BLE001 — столбец уже есть
            pass


# ---------- узлы и связи ----------

_LEGAL = re.compile(r"\b(пао|оао|зао|ао|ооо|нк|гк|llc|ltd|plc|jsc|pjsc|inc|corp|gmbh|ag|sa|nv|bv)\b")


def norm(name):
    s = (name or "").lower().replace("ё", "е")
    s = re.sub(r"[«»\"'“”„()\[\].,:;!?/\\]", " ", s)
    s = re.sub(r"[-–—]", " ", s)
    s = _LEGAL.sub(" ", s)
    return " ".join(s.split())[:120]


def _props(row):
    try:
        return json.loads(row["props"] or "{}")
    except (ValueError, TypeError):
        return {}


def _touch(node_id, case_id):
    if case_id:
        db.run("INSERT OR IGNORE INTO aj_node_cases(node_id, case_id) VALUES(?,?)", (node_id, case_id))


def find(name):
    """Узел знаний по имени или псевдониму."""
    n = norm(name)
    if not n:
        return None
    a = db.one("SELECT node_id FROM aj_aliases WHERE norm=?", (n,))
    if a:
        r = db.one("SELECT * FROM aj_nodes WHERE id=?", (a["node_id"],))
        if r:
            return r
    return db.one("SELECT * FROM aj_nodes WHERE norm=? AND layer='k' AND type!='metric' ORDER BY id LIMIT 1", (n,))


def upsert(type_, name, case_id=None, summary=None, aliases=(), ref=None, props=None):
    """Узел. Знания сливаются по имени и псевдонимам (одна сущность — один узел на все дела); рассуждения — по ref."""
    if type_ not in CLASSES:
        return None
    name = re.sub(r"\s+", " ", str(name or "")).strip()[:160]
    if not name:
        return None
    now = time.time()
    row = db.one("SELECT * FROM aj_nodes WHERE ref=?", (ref,)) if ref else (find(name) if CLASSES[type_]["layer"] == "k" and type_ != "metric" else None)
    if row:
        p = _props(row)
        if row["type"] != type_ and not ref:          # спор о типе: запоминаем голоса, тип — по большинству
            votes = p.setdefault("type_votes", {row["type"]: 1})
            votes[type_] = votes.get(type_, 0) + 1
            # «понятие» — самый общий класс: уточнение (товар, технология…) принимаем сразу; иначе тип — по большинству голосов
            if type_ in ENT and (row["type"] == "concept" or votes[type_] > votes.get(row["type"], 0)):
                db.run("UPDATE aj_nodes SET type=? WHERE id=?", (type_, row["id"]))
        if props:
            p.update(props)
        db.run("UPDATE aj_nodes SET props=?, summary=COALESCE(NULLIF(?,''), summary), name=CASE WHEN ? != '' AND ref IS NOT NULL THEN ? ELSE name END, updated_at=? WHERE id=?",
               (json.dumps(p, ensure_ascii=False), (summary or "")[:800], name if ref else "", name, now, row["id"]))
        nid = row["id"]
    else:
        nid = db.run("INSERT INTO aj_nodes(type,name,norm,layer,summary,props,ref,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                     (type_, name, norm(name) if not ref else (ref + ":" + norm(name))[:160], CLASSES[type_]["layer"], (summary or "")[:800],
                      json.dumps(props or {}, ensure_ascii=False), ref, now, now))
    if CLASSES[type_]["layer"] == "k" and type_ != "metric":
        for a in [name, *aliases]:
            an = norm(a)
            if an and len(an) >= 2:
                db.run("INSERT OR IGNORE INTO aj_aliases(norm,node_id) VALUES(?,?)", (an, nid))
    _touch(nid, case_id)
    return nid


def check_rel(rel, st, dt_):
    r = RELATIONS.get(rel)
    if not r:
        return None
    if st in r["dom"] and dt_ in r["rng"]:
        return "ok"
    if dt_ in r["dom"] and st in r["rng"]:
        return "flip"
    return None


def link(src, dst, rel, prov=None):
    """Связь с проверкой по онтологии. Возвращает (id, создана ли) или (None, False)."""
    if not src or not dst or src == dst:
        return None, False
    s = db.one("SELECT id,type FROM aj_nodes WHERE id=?", (src,))
    d = db.one("SELECT id,type FROM aj_nodes WHERE id=?", (dst,))
    if not s or not d:
        return None, False
    v = check_rel(rel, s["type"], d["type"])
    if not v:
        return None, False
    if v == "flip":
        src, dst = dst, src
    now = time.time()
    e = db.one("SELECT * FROM aj_edges WHERE src=? AND dst=? AND rel=?", (src, dst, rel))
    p = dict(prov or {})
    p.setdefault("l", "связь")
    p["at"] = round(now)
    if e:
        lst = json.loads(e["prov"] or "[]")
        key = lambda x: (x.get("l"), x.get("u"), x.get("note"), x.get("ev"), x.get("tool"), x.get("fc"), x.get("c"))  # noqa: E731
        if key(p) not in {key(x) for x in lst}:
            lst = (lst + [p])[-10:]
            db.run("UPDATE aj_edges SET prov=?, n=?, updated_at=? WHERE id=?", (json.dumps(lst, ensure_ascii=False), len(lst), now, e["id"]))
        return e["id"], False
    eid = db.run("INSERT INTO aj_edges(src,dst,rel,prov,n,created_at,updated_at) VALUES(?,?,?,?,1,?,?)",
                 (src, dst, rel, json.dumps([p], ensure_ascii=False), now, now))
    return eid, True


def _num(x):
    try:
        return float(str(x).replace(",", ".").replace(" ", "").replace(" ", ""))
    except (TypeError, ValueError):
        return None


def metric(entity_id, mname, value, unit, prov, case_id=None, year=""):
    """Наблюдение показателя: узел «сущность · показатель» копит значения из разных источников и расчётов."""
    v = _num(value)
    ent = db.one("SELECT id,name FROM aj_nodes WHERE id=?", (entity_id,))
    if v is None or not ent or not str(mname or "").strip():
        return None
    ref = f"metric:{entity_id}:{norm(mname)}"
    mid = upsert("metric", f"{ent['name']} · {str(mname).strip()[:80]}", case_id=case_id, ref=ref)
    row = db.one("SELECT props FROM aj_nodes WHERE id=?", (mid,))
    p = json.loads(row["props"] or "{}")
    p["of"] = entity_id
    p["metric"] = str(mname).strip()[:80]
    obs = p.setdefault("obs", [])
    # в наблюдении «u» — единицы, «src» — ссылка источника
    o = {k: prov[k] for k in ("l", "c", "note", "ev", "tool") if prov.get(k)}
    o.update(v=v, u=str(unit or "").strip()[:30], y=str(year or "").strip()[:12], src=prov.get("u", ""))
    if not any(abs(x["v"] - v) < 1e-9 and x.get("u") == o["u"] and x.get("src") == o["src"] and x.get("l") == o.get("l") for x in obs):
        obs.append(o)
        p["obs"] = obs[-20:]
        db.run("UPDATE aj_nodes SET props=?, updated_at=? WHERE id=?", (json.dumps(p, ensure_ascii=False), time.time(), mid))
    link(entity_id, mid, "has_metric", {k: prov[k] for k in ("l", "u", "c", "note", "ev", "tool") if prov.get(k)})
    if prov.get("tool"):
        t = db.one("SELECT id FROM aj_nodes WHERE ref=?", (f"tool:{prov['tool']}",))
        if t:
            link(mid, t["id"], "computed_by", {"l": "расчёт", "c": case_id, "tool": prov["tool"]})
    return mid


def history(node_id, what, new, old=None, at="", src="", case_id=None):
    """Запись «было → стало». Повтор того же значения не пишется: история — это изменения, а не наблюдения."""
    last = db.one("SELECT new FROM aj_history WHERE node_id=? AND what=? ORDER BY id DESC LIMIT 1", (node_id, what))
    if last is not None:
        if (last["new"] or "") == (new or ""):
            return None
        old = last["new"] if old is None else old
    return db.run("INSERT INTO aj_history(node_id,what,old,new,at,src,case_id,created_at) VALUES(?,?,?,?,?,?,?,?)",
                  (node_id, what[:120], (old or "")[:300] or None, (new or "")[:300], (at or "")[:40], (src or "")[:400], case_id, time.time()))


def set_sanctions(entity_id, rec):
    """Санкционный статус — свойство юрлица (не группы): список записей {jurisdiction, list, since, url}."""
    row = db.one("SELECT props FROM aj_nodes WHERE id=?", (entity_id,))
    if not row:
        return
    p = json.loads(row["props"] or "{}")
    lst = p.setdefault("sanctions", [])
    key = (rec.get("jurisdiction"), rec.get("list"))
    old = next((x for x in lst if (x.get("jurisdiction"), x.get("list")) == key), None)
    if old is None:
        lst.append({k: rec.get(k) for k in ("jurisdiction", "list", "since", "url")})
        db.run("UPDATE aj_nodes SET props=?, updated_at=? WHERE id=?", (json.dumps(p, ensure_ascii=False), time.time(), entity_id))
        history(entity_id, f"санкции {rec.get('jurisdiction') or ''}".strip(), f"в списке {rec.get('list') or ''}".strip(), old="не в списке",
                at=rec.get("since") or "", src=rec.get("url") or "")
    elif rec.get("since") and old.get("since") and rec["since"] != old["since"]:
        history(entity_id, f"санкции {rec.get('jurisdiction') or ''}: дата".strip(), rec["since"], old=old["since"], src=rec.get("url") or "")


def access_text(ids):
    """Юрлица и доступ: санкции по каждому юрлицу, владельцы объектов, кто фактически ими пользуется."""
    if not ids:
        return ""
    ph = ",".join("?" * len(ids))
    nodes = {r["id"]: r for r in db.q(f"SELECT id,name,type,props FROM aj_nodes WHERE id IN ({ph}) AND type IN ('company','asset','facility','vessel')", tuple(ids))}
    if not nodes:
        return ""
    sanc = []
    for n in nodes.values():
        sx = json.loads(n["props"] or "{}").get("sanctions") or []
        if sx:
            sanc.append(f"- {n['name']}: " + "; ".join(f"{x.get('jurisdiction') or ''} {x.get('list') or ''} с {x.get('since') or '?'}" for x in sx))
    nid = list(nodes)
    ph2 = ",".join("?" * len(nid))
    own = db.q(f"SELECT a.name an, b.name bn, e.rel FROM aj_edges e JOIN aj_nodes a ON a.id=e.src JOIN aj_nodes b ON b.id=e.dst "
               f"WHERE e.rel IN ('owns','operates','uses_infra') AND b.id IN ({ph2}) AND b.type IN ('facility','vessel','route')", tuple(nid))
    owners = [f"- {r['bn']}: {RELATIONS[r['rel']]['label']} — {r['an']}" for r in own]
    out = ("ЮРЛИЦА ПОД САНКЦИЯМИ (статус — свойство юрлица, не группы):\n" + "\n".join(sanc[:30]) + "\n") if sanc else ""
    if owners:
        out += "ОБЪЕКТЫ: КТО ВЛАДЕЕТ, УПРАВЛЯЕТ И ФАКТИЧЕСКИ ПОЛЬЗУЕТСЯ:\n" + "\n".join(owners[:40]) + "\n"
    if out:
        out += ("ПРАВИЛО: объект доступен участнику, только если источник показывает, что этот участник им пользуется, или ничто его не запрещает. "
                "Принадлежность одной группе — не доступ; объект юрлица под санкциями закрыт для участников, которым эти санкции запрещают с ним работать.\n")
    return out


def _unit_key(u):
    return re.sub(r"\s+", "", (u or "").lower().replace("ё", "е"))


def conflicts(node_ids=None, ratio=1.25):
    """Расхождения: одно и то же число из разных источников (или расчёт против заявления) отличается больше чем на 25%."""
    if node_ids is not None and not node_ids:
        return []
    q = "SELECT id,name,props FROM aj_nodes WHERE type='metric'"
    rows = db.q(q + (f" AND id IN ({','.join('?' * len(node_ids))})" if node_ids else ""), tuple(node_ids or ()))
    out = []
    for r in rows:
        p = _props(r)
        groups = {}
        for o in p.get("obs", []):
            if o.get("v", 0) > 0:
                groups.setdefault(_unit_key(o.get("u")), []).append(o)
        for u, obs in groups.items():
            best = None
            for i, a in enumerate(obs):
                for b in obs[i + 1:]:
                    if a.get("y") and b.get("y") and a["y"] != b["y"]:
                        continue                      # разные годы — не расхождение
                    if a.get("src") == b.get("src") and a.get("l") == b.get("l"):
                        continue
                    lo, hi = (a, b) if a["v"] <= b["v"] else (b, a)
                    r_ = hi["v"] / lo["v"]
                    if r_ > ratio and (best is None or r_ > best[0]):
                        best = (r_, lo, hi)
            if best:
                r_, lo, hi = best
                out.append({"metric_id": r["id"], "name": r["name"], "unit": hi.get("u") or "", "year": hi.get("y") or lo.get("y") or "",
                            "low": lo, "high": hi, "ratio": round(r_, 2), "calc_vs_fact": {lo.get("l"), hi.get("l")} == {"факт", "расчёт"}})
    out.sort(key=lambda x: (not x["calc_vs_fact"], -x["ratio"]))
    return out


# ---------- извлечение: текст → тройки ----------

SPEC = ("Классы сущностей: " + "; ".join(f"{k} — {v['label'].lower()} ({v['desc']})" for k, v in CLASSES.items() if v["layer"] == "k" and k != "metric")
        + ".\nСвязи (субъект → объект): " + "; ".join(
            f"{k} «{v['label']}» ({'/'.join(sorted(v['dom'])) if len(v['dom']) < 6 else 'сущность'} → {'/'.join(sorted(v['rng'])) if len(v['rng']) < 6 else 'сущность'})"
            for k, v in RELATIONS.items() if not v.get("auto") and k != "has_metric") + ".")


def known_names(case_id, limit=80):
    """Имена, уже заведённые в картотеке по этому делу: агент берёт их, чтобы не плодить дубли."""
    if not case_id:
        return ""
    rows = db.q("SELECT n.type, n.name, n.props FROM aj_nodes n JOIN aj_node_cases nc ON nc.node_id=n.id WHERE nc.case_id=? AND n.layer='k' "
                "ORDER BY n.updated_at DESC LIMIT ?", (case_id, limit))
    ents = [f"{r['name']} ({r['type']})" for r in rows if r["type"] != "metric"]
    mets = sorted({json.loads(r["props"] or "{}").get("metric", "") for r in rows if r["type"] == "metric"} - {""})
    return ("Сущности: " + "; ".join(ents[:60]) if ents else "") + ("\nПоказатели: " + "; ".join(mets[:40]) if mets else "")


def extract_task(what, text, urls, known=""):
    return f"""Ты ведёшь картотеку редакции — граф знаний. Разбери {what} на сущности, связи и числа строго по онтологии.
{SPEC}

Правила:
- Только то, что прямо сказано в тексте ниже. Ничего не добавляй от себя.
- Субъект — точное юрлицо или проект, о котором сказано. Группа компаний — не один участник: материнская компания, её проекты и операторы — разные сущности. Факт об одном не переносится на другое; если в тексте сказано «проект A пользуется хранилищем X», не пиши этого про проект B или про группу.
- uses_infra («фактически пользуется») — только когда источник прямо говорит, что именно этот участник пользовался объектом. Владение группой объекта — не основание.
- Имена сущностей — короткие и канонические (как на официальной странице), без кавычек и организационно-правовых форм; варианты написания — в aliases.
- Люди — только в публичной роли (role_in); частных лиц не включай.
- У каждой связи и числа source_url — одна из ссылок текста. Если связь опирается на несколько фактов — возьми ссылку главного.
- Числа (metrics) — только с единицами; year — год или период, к которому относится число, если он указан.

{('УЖЕ В КАРТОТЕКЕ — если речь о том же, пиши имя и название показателя точно так же:' + chr(10) + known + chr(10)) if known else ''}
ТЕКСТ:
{text[:14000]}

ДОПУСТИМЫЕ ССЫЛКИ:
{chr(10).join(sorted(urls))[:4000] or '(нет)'}

JSON:
{{"say": "одна реплика Евы о том, что добавлено в картотеку",
 "entities": [{{"name": "", "type": "класс", "aliases": [""]}}],
 "triples": [{{"s": "имя", "s_type": "класс", "p": "связь", "o": "имя", "o_type": "класс", "source_url": "https://..."}}],
 "metrics": [{{"entity": "имя", "entity_type": "класс", "name": "что измерено", "value": число, "unit": "единицы", "year": "", "source_url": "https://..."}}]}}"""


def ingest(case_id, out, verified, base_prov=None, require_url=True, by_url=None):
    """Пишет извлечённое в граф. verified: {очищенная ссылка: исходная}; by_url: {очищенная ссылка: доп. происхождение,
    например номер улики}. Возвращает статистику."""
    from .ajournal import _clean_url
    st = {"nodes": 0, "edges": 0, "metrics": 0, "rejected": 0, "unverified": 0}
    base_prov = dict(base_prov or {})
    before = db.one("SELECT COUNT(*) n FROM aj_nodes")["n"]
    types = {}
    for e in out.get("entities") or []:
        if isinstance(e, dict) and e.get("name") and e.get("type") in ENT:
            nid = upsert(e["type"], e["name"], case_id, aliases=[str(a) for a in (e.get("aliases") or []) if a][:6])
            types[norm(e["name"])] = (nid, e["type"])

    def node(name, t):
        if not name:
            return None
        hit = types.get(norm(name))
        if hit:
            return hit[0]
        if t not in ENT:
            return None
        return upsert(t, name, case_id)

    def prov_for(url):
        u = _clean_url(url)
        if u and u in verified:
            return {**base_prov, **((by_url or {}).get(u) or {}), "l": "факт", "u": verified[u], "c": case_id}
        if require_url:
            return None
        return {**base_prov, "c": case_id}

    for t in out.get("triples") or []:
        if not isinstance(t, dict) or t.get("p") not in RELATIONS or RELATIONS[t["p"]].get("auto") or t["p"] == "has_metric":
            st["rejected"] += 1
            continue
        pv = prov_for(t.get("source_url"))
        if pv is None:
            st["unverified"] += 1
            continue
        s, o = node(t.get("s"), t.get("s_type")), node(t.get("o"), t.get("o_type"))
        eid, new = link(s, o, t["p"], pv)
        if not eid:
            st["rejected"] += 1
        elif new:
            st["edges"] += 1
    for m in out.get("metrics") or []:
        if not isinstance(m, dict):
            continue
        pv = prov_for(m.get("source_url"))
        if pv is None:
            st["unverified"] += 1
            continue
        ent = node(m.get("entity"), m.get("entity_type"))
        if ent and metric(ent, m.get("name"), m.get("value"), m.get("unit"), pv, case_id, m.get("year")):
            st["metrics"] += 1
    st["nodes"] = db.one("SELECT COUNT(*) n FROM aj_nodes")["n"] - before
    return st


def stat_line(st):
    s = f"Картотека: +{st['nodes']} узлов, +{st['edges']} связей, {st['metrics']} чисел"
    extra = []
    if st["rejected"]:
        extra.append(f"{st['rejected']} не прошли онтологию")
    if st["unverified"]:
        extra.append(f"{st['unverified']} без подтверждённой ссылки")
    return s + (" (" + ", ".join(extra) + ")" if extra else "") + "."


# ---------- рассуждения: строит код ----------

def _ref_node(ref):
    r = db.one("SELECT id FROM aj_nodes WHERE ref=?", (ref,))
    return r["id"] if r else None


def target_id(plan):
    t = plan.get("target_node")
    return t if t and db.one("SELECT 1 FROM aj_nodes WHERE id=?", (t,)) else None


def ids_from(xs, prefix):
    out = []
    for x in xs or []:
        m = re.fullmatch(prefix + r"\s*(\d+)", str(x).strip(), re.I)
        if m:
            out.append(int(m.group(1)))
    return out


def sync_case(case_id, plan):
    """Слой рассуждений дела: заметки, модели, улики, гипотезы, находки, прогнозы и их зависимости."""
    c = case_id
    tgt = target_id(plan)
    notes = []
    for cpt in plan.get("concepts", []):
        if not cpt.get("note_id"):
            continue
        n = db.one("SELECT id, topic, summary FROM aj_notes WHERE id=?", (cpt["note_id"],))
        if not n:
            continue
        nn = upsert("note", n["topic"], c, summary=n["summary"][:400], ref=f"note:{n['id']}", props={"note_id": n["id"]})
        notes.append(nn)
        hit = find(n["topic"])
        k = hit["id"] if hit else upsert("concept", n["topic"], c)
        _touch(k, c)
        link(nn, k, "about", {"l": "связь", "c": c, "note": n["id"]})
    models = {}
    for t in db.q("SELECT id,name,purpose,ok FROM aj_tools WHERE case_id=? ORDER BY id", (c,)):
        mid = upsert("model", t["name"], c, summary=t["purpose"], ref=f"tool:{t['id']}", props={"tool_id": t["id"], "ok": bool(t["ok"])})
        models[t["id"]] = mid
        if tgt:
            link(mid, tgt, "about", {"l": "связь", "c": c, "tool": t["id"]})
        for nn in notes[:12]:
            link(mid, nn, "derives_from", {"l": "связь", "c": c, "tool": t["id"]})
    evs = {}
    for e in db.q("SELECT id,claim,source_url,reliability,kind FROM aj_evidence WHERE case_id=? ORDER BY id", (c,)):
        eid = upsert("evidence", e["claim"][:110], c, summary=e["claim"], ref=f"ev:{e['id']}",
                     props={"evidence_id": e["id"], "url": e["source_url"], "reliability": e["reliability"], "kind": e["kind"]})
        evs[e["id"]] = eid
        if tgt:
            link(eid, tgt, "about", {"l": "факт", "c": c, "ev": e["id"], "u": e["source_url"]})
    hyps = {}
    for i, h in enumerate(plan.get("hypotheses") or [], 1):
        verdict = (plan.get("hyp_verdicts") or {}).get(f"H{i}", {})
        hid = upsert("hypothesis", h[:110], c, summary=h, ref=f"hyp:{c}:{i}", props={"verdict": verdict.get("verdict") or "не проверена", "code": f"H{i}"})
        hyps[f"H{i}"] = hid
        if tgt:
            link(hid, tgt, "about", {"l": "версия", "c": c})
        rel = "refutes" if "опроверг" in (verdict.get("verdict") or "") else "supports"
        for x in verdict.get("by") or []:
            src = _by(x, models, evs)
            if src:
                link(src, hid, rel, {"l": "связь", "c": c})
    for i, f in enumerate(plan.get("findings") or [], 1):
        if not isinstance(f, dict) or not f.get("text"):
            continue
        fid = upsert("finding", str(f["text"])[:110], c, summary=str(f["text"]), ref=f"find:{c}:{i}", props={"label": f.get("label") or "версия", "basis": f.get("basis") or ""})
        for x in f.get("by") or []:
            src = _by(x, models, evs)
            if src:
                link(fid, src, "derives_from", {"l": "связь", "c": c})
        for x in f.get("refutes") or []:
            src = _by(x, models, evs)
            if src:
                link(fid, src, "refutes", {"l": "связь", "c": c})
        for name in f.get("about") or []:
            k = find(name)
            if k:
                link(fid, k["id"], "about", {"l": f.get("label") or "версия", "c": c})
        if tgt and not f.get("about"):
            link(fid, tgt, "about", {"l": f.get("label") or "версия", "c": c})
    for ch in plan.get("checks") or []:
        if not isinstance(ch, dict):
            continue
        m, e = _by(ch.get("model"), models, evs), _by(ch.get("evidence"), models, evs)
        v = str(ch.get("verdict") or "")
        if m and e and v in ("сходится", "расходится"):
            link(m, e, "supports" if v == "сходится" else "refutes", {"l": "расчёт", "c": c})
    for f in db.q("SELECT id,question,answer,probability,status,links FROM aj_forecasts WHERE case_id=? ORDER BY id", (c,)):
        fc = upsert("forecast", f["answer"][:110], c, summary=f["question"] + " → " + f["answer"], ref=f"fc:{f['id']}",
                    props={"forecast_id": f["id"], "status": f["status"], "probability": f["probability"], "question": f["question"]})
        lk = json.loads(f["links"] or "{}") if f["links"] else {}
        for x in lk.get("by") or []:
            src = _by(x, models, evs)
            if src:
                link(fc, src, "derives_from", {"l": "связь", "c": c, "fc": f["id"]})
        about = find(lk.get("about") or "") if lk.get("about") else None
        if about or tgt:
            link(fc, (about or {}).get("id") or tgt, "predicts", {"l": "прогноз", "c": c, "fc": f["id"]})


def _by(x, models, evs):
    s = str(x).strip().upper()
    m = re.fullmatch(r"([ME])\s*(\d+)", s)
    if not m:
        return None
    k = int(m.group(2))
    if m.group(1) == "M":
        return models.get(k) or _ref_node(f"tool:{k}")
    return evs.get(k) or _ref_node(f"ev:{k}")


# ---------- выборки ----------

def neighborhood(seeds, hops=2, limit=300, layers=("k",)):
    """Узлы на расстоянии до hops от затравок (обход в ширину) — локальный поиск по графу."""
    dist = {s: 0 for s in seeds if s}
    frontier = list(dist)
    lay = set(layers)
    for h in range(1, hops + 1):
        if not frontier or len(dist) >= limit:
            break
        ph = ",".join("?" * len(frontier))
        rows = db.q(f"SELECT e.src, e.dst, e.n FROM aj_edges e WHERE e.src IN ({ph}) OR e.dst IN ({ph})", tuple(frontier) * 2)
        cand = {}
        for r in rows:
            for a, b in ((r["src"], r["dst"]), (r["dst"], r["src"])):
                if a in dist and b not in dist:
                    cand[b] = cand.get(b, 0) + r["n"]
        if cand:
            ph2 = ",".join("?" * len(cand))
            ok = {r["id"] for r in db.q(f"SELECT id FROM aj_nodes WHERE id IN ({ph2}) AND layer IN ({','.join('?' * len(lay))})", (*cand, *lay))}
            nxt = sorted((b for b in cand if b in ok), key=lambda b: -cand[b])[: max(0, limit - len(dist))]
        else:
            nxt = []
        for b in nxt:
            dist[b] = h
        frontier = nxt
    return dist


def pack(node_ids, all_edges=True):
    if not node_ids:
        return {"nodes": [], "edges": []}
    ids = list(node_ids)
    ph = ",".join("?" * len(ids))
    nodes = db.q(f"SELECT id,type,name,layer,props,summary FROM aj_nodes WHERE id IN ({ph})", tuple(ids))
    edges = db.q(f"SELECT id,src,dst,rel,prov,n FROM aj_edges WHERE src IN ({ph}) AND dst IN ({ph})", tuple(ids) * 2)
    deg = {}
    for e in edges:
        deg[e["src"]] = deg.get(e["src"], 0) + 1
        deg[e["dst"]] = deg.get(e["dst"], 0) + 1
        pr = json.loads(e.pop("prov") or "[]")
        e["l"] = min((x.get("l", "связь") for x in pr), key=lambda l: LABEL_RANK.get(l, 9), default="связь")
    cases = {}
    for r in db.q(f"SELECT node_id, COUNT(*) n FROM aj_node_cases WHERE node_id IN ({ph}) GROUP BY node_id", tuple(ids)):
        cases[r["node_id"]] = r["n"]
    out = []
    for n in nodes:
        p = _props(n)
        lite = {k: p[k] for k in ("status", "verdict", "label", "ok", "probability", "reliability") if k in p}
        if n["type"] == "metric":
            obs = p.get("obs", [])
            if obs:
                lite["last"] = f"{obs[-1]['v']:g} {obs[-1].get('u', '')}".strip()
            lite["nobs"] = len(obs)
        out.append({"id": n["id"], "type": n["type"], "name": n["name"], "layer": n["layer"], "deg": deg.get(n["id"], 0),
                    "cases": cases.get(n["id"], 0), "p": lite})
    return {"nodes": out, "edges": edges}


def case_graph(case_id, plan, limit=420):
    own = [r["node_id"] for r in db.q("SELECT node_id FROM aj_node_cases WHERE case_id=?", (case_id,))]
    tgt = target_id(plan)
    near = neighborhood([tgt] if tgt else [], hops=2, limit=160) if tgt else {}
    ids = list(dict.fromkeys(own + list(near)))[:limit]
    g = pack(ids)
    g["target"] = tgt
    g["cq"] = cq_report(tgt) if tgt else []
    mids = [n["id"] for n in g["nodes"] if n["type"] == "metric"]
    g["conflicts"] = conflicts(mids)[:20]
    return g


def global_graph(limit=600):
    rows = db.q("SELECT n.id, (SELECT COUNT(*) FROM aj_edges e WHERE e.src=n.id OR e.dst=n.id) d FROM aj_nodes n ORDER BY d DESC, n.id DESC LIMIT ?", (limit,))
    g = pack([r["id"] for r in rows if r["d"] > 0] or [r["id"] for r in rows][:80])
    g["conflicts"] = conflicts()[:30]
    return g


def cq_report(node_id):
    n = db.one("SELECT id,type,name FROM aj_nodes WHERE id=?", (node_id,)) if node_id else None
    if not n:
        return []
    near = neighborhood([node_id], hops=2, limit=200, layers=("k",))
    hop1 = {k for k, v in near.items() if v <= 1}
    ids = list(near)
    ph = ",".join("?" * len(ids))
    edges = db.q(f"SELECT e.src,e.dst,e.rel,a.type st,b.type dt FROM aj_edges e JOIN aj_nodes a ON a.id=e.src JOIN aj_nodes b ON b.id=e.dst "
                 f"WHERE e.src IN ({ph}) AND e.dst IN ({ph})", tuple(ids) * 2)
    out = []
    for q, rels, other, need, query in CQ.get(n["type"], CQ_DEFAULT):
        cnt = 0
        for e in edges:
            if rels is not None and e["rel"] not in rels:
                continue
            touches = e["src"] in hop1 or e["dst"] in hop1
            if not touches:
                continue
            if other and e["st"] not in other and e["dt"] not in other:
                continue
            if rels is None and node_id not in (e["src"], e["dst"]):
                continue
            cnt += 1
        out.append({"q": q, "n": cnt, "ok": cnt >= need, "need": need, "query": query})
    return out


def series(metric_id):
    """Ряд показателя по годам: одно число на год (последнее записанное фактом, иначе расчётом)."""
    p = json.loads((db.one("SELECT props FROM aj_nodes WHERE id=?", (metric_id,)) or {}).get("props") or "{}")
    by = {}
    for o in p.get("obs") or []:
        y = str(o.get("y") or "")
        if not re.fullmatch(r"(19|20)\d{2}", y):
            continue
        cur = by.get(y)
        if cur is None or (o.get("l") == "факт" and cur.get("l") != "факт") or o.get("l") == cur.get("l"):
            by[y] = o
    return [(y, by[y]) for y in sorted(by)]


def timeline(nid, limit=40):
    """Что менялось у сущности: записи «было → стало» и ряды её показателей по годам."""
    out = [{"what": r["what"], "old": r["old"], "new": r["new"], "at": r["at"] or "", "src": r["src"] or "", "case_id": r["case_id"],
            "seen": r["created_at"]} for r in db.q("SELECT * FROM aj_history WHERE node_id=? ORDER BY id DESC LIMIT ?", (nid, limit))]
    mids = [nid] if (db.one("SELECT type FROM aj_nodes WHERE id=?", (nid,)) or {}).get("type") == "metric" else \
        [r["dst"] for r in db.q("SELECT dst FROM aj_edges WHERE src=? AND rel='has_metric'", (nid,))]
    for m in mids[:30]:
        sr = series(m)
        if len(sr) < 2:
            continue
        name = db.one("SELECT name FROM aj_nodes WHERE id=?", (m,))["name"]
        pts = [{"y": y, "v": o["v"], "u": o.get("u") or "", "l": o.get("l") or "", "src": o.get("src") or ""} for y, o in sr]
        out.append({"what": name, "series": pts, "metric_id": m})
    return out


def timeline_text(ids, limit=25):
    """Для агентов: изменения во времени вокруг объекта."""
    if not ids:
        return ""
    lines = []
    ph = ",".join("?" * len(ids))
    for r in db.q(f"SELECT h.*, n.name FROM aj_history h JOIN aj_nodes n ON n.id=h.node_id WHERE h.node_id IN ({ph}) ORDER BY h.id DESC LIMIT ?", (*ids, limit)):
        lines.append(f"- {r['name']}, {r['what']}: {r['old'] or '—'} → {r['new']}" + (f" (с {r['at']})" if r["at"] else ""))
    for m in [r["id"] for r in db.q(f"SELECT id FROM aj_nodes WHERE id IN ({ph}) AND type='metric'", tuple(ids))][:40]:
        sr = series(m)
        if len(sr) >= 2:
            name = db.one("SELECT name FROM aj_nodes WHERE id=?", (m,))["name"]
            lines.append(f"- {name}: " + " → ".join(f"{y}: {o['v']:g}" for y, o in sr[-5:]) + f" {sr[-1][1].get('u') or ''}".rstrip())
    return ("ИЗМЕНЕНИЯ ВО ВРЕМЕНИ (было → стало; учитывай, что верно на какую дату):\n" + "\n".join(lines[:limit])) if lines else ""


def node_detail(nid):
    n = db.one("SELECT * FROM aj_nodes WHERE id=?", (nid,))
    if not n:
        return None
    n["props"] = _props(n)
    rows = db.q("SELECT e.*, a.name sname, a.type stype, b.name dname, b.type dtype FROM aj_edges e JOIN aj_nodes a ON a.id=e.src JOIN aj_nodes b ON b.id=e.dst "
                "WHERE e.src=? OR e.dst=? ORDER BY e.n DESC, e.id LIMIT 300", (nid, nid))
    notes, evs, tools, fcs = {}, {}, {}, {}
    edges = []
    for e in rows:
        pr = json.loads(e["prov"] or "[]")
        for p in pr:
            if p.get("note"):
                notes[p["note"]] = None
            if p.get("ev"):
                evs[p["ev"]] = None
            if p.get("tool"):
                tools[p["tool"]] = None
        out = e["src"] == nid
        edges.append({"id": e["id"], "rel": e["rel"], "label": RELATIONS.get(e["rel"], {}).get("label", e["rel"]), "out": out,
                      "other": {"id": e["dst"] if out else e["src"], "name": e["dname"] if out else e["sname"], "type": e["dtype"] if out else e["stype"]},
                      "prov": pr, "n": e["n"]})
    for k in notes:
        r = db.one("SELECT topic FROM aj_notes WHERE id=?", (k,))
        notes[k] = r["topic"] if r else None
    for k in evs:
        r = db.one("SELECT claim, source_name FROM aj_evidence WHERE id=?", (k,))
        evs[k] = (r["claim"][:200] + (f" — {r['source_name']}" if r["source_name"] else "")) if r else None
    for k in tools:
        r = db.one("SELECT name FROM aj_tools WHERE id=?", (k,))
        tools[k] = r["name"] if r else None
    cases = db.q("SELECT c.id, c.title FROM aj_node_cases nc JOIN aj_cases c ON c.id=nc.case_id WHERE nc.node_id=? ORDER BY c.id DESC LIMIT 20", (nid,))
    aliases = [r["norm"] for r in db.q("SELECT norm FROM aj_aliases WHERE node_id=? LIMIT 12", (nid,)) if r["norm"] != n["norm"]]
    return {"node": {k: n[k] for k in ("id", "type", "name", "layer", "summary", "props", "created_at", "updated_at")}, "edges": edges,
            "refs": {"notes": notes, "evidence": evs, "tools": tools}, "cases": cases, "aliases": aliases,
            "cq": cq_report(nid) if n["type"] in CQ else [], "timeline": timeline(nid),
            "conflicts": conflicts([r["dst"] for r in rows if r["dtype"] == "metric" and r["src"] == nid] + ([nid] if n["type"] == "metric" else []))}


def ontology():
    counts = {r["type"]: r["n"] for r in db.q("SELECT type, COUNT(*) n FROM aj_nodes GROUP BY type")}
    rcounts = {r["rel"]: r["n"] for r in db.q("SELECT rel, COUNT(*) n FROM aj_edges GROUP BY rel")}
    return {"classes": [{"key": k, **v, "count": counts.get(k, 0)} for k, v in CLASSES.items()],
            "relations": [{"key": k, "label": v["label"], "dom": sorted(v["dom"]), "rng": sorted(v["rng"]), "auto": bool(v.get("auto")),
                           "generic": k in GENERIC or len(v["dom"]) * len(v["rng"]) > 16, "count": rcounts.get(k, 0)} for k, v in RELATIONS.items()],
            "cq": {k: [x[0] for x in v] for k, v in CQ.items()},
            "totals": {"nodes": sum(counts.values()), "edges": sum(rcounts.values())}}


# ---------- контекст для агентов: локальный поиск по графу ----------

def _dom(u):
    return re.sub(r"^https?://(www\.)?([^/]+).*$", r"\2", u or "")


def context_text(case_id, plan, max_chars=7000):
    """Подграф вокруг объекта расследования, записанный тройками с происхождением, плюс пробелы и расхождения."""
    tgt = target_id(plan)
    seeds = [tgt] if tgt else []
    seeds += [r["node_id"] for r in db.q("SELECT nc.node_id FROM aj_node_cases nc JOIN aj_nodes n ON n.id=nc.node_id "
                                          "WHERE nc.case_id=? AND n.layer='k' AND n.type NOT IN ('metric','concept') LIMIT 40", (case_id,))]
    if not seeds:
        return ""
    dist = neighborhood(seeds, hops=2 if tgt else 1, limit=220)
    ids = list(dist)
    ph = ",".join("?" * len(ids))
    names = {r["id"]: (r["name"], r["type"], r["props"]) for r in db.q(f"SELECT id,name,type,props FROM aj_nodes WHERE id IN ({ph})", tuple(ids))}
    edges = db.q(f"SELECT src,dst,rel,prov,n FROM aj_edges WHERE src IN ({ph}) AND dst IN ({ph}) AND rel NOT IN ('about','computed_by')", tuple(ids) * 2)

    def score(e):
        pr = json.loads(e["prov"] or "[]")
        best = min((LABEL_RANK.get(x.get("l"), 9) for x in pr), default=9)
        return (min(dist.get(e["src"], 9), dist.get(e["dst"], 9)), best, -e["n"])

    lines, metrics = [], []
    for e in sorted(edges, key=score):
        s, d = names.get(e["src"]), names.get(e["dst"])
        if not s or not d:
            continue
        pr = json.loads(e["prov"] or "[]")
        tags = sorted({x.get("l", "связь") for x in pr}, key=lambda l: LABEL_RANK.get(l, 9))
        doms = sorted({_dom(x["u"]) for x in pr if x.get("u")})[:2]
        if e["rel"] == "has_metric":
            p = json.loads(d[2] or "{}")
            obs = "; ".join(f"{o['v']:g} {o.get('u', '')}".strip() + (f" ({o['y']})" if o.get("y") else "") + f" [{o.get('l', '')}"
                            + (f", {_dom(o['src'])}" if o.get("src") else "") + (f", M{o['tool']}" if o.get("tool") else "") + "]"
                            for o in p.get("obs", [])[-4:])
            metrics.append(f"- {d[0]}: {obs}")
            continue
        lines.append(f"- {s[0]} ({CLASSES[s[1]]['label'].lower()}) —{RELATIONS[e['rel']]['label']}→ {d[0]} ({CLASSES[d[1]]['label'].lower()})"
                     f" [{', '.join(tags)}{': ' + ', '.join(doms) if doms else ''}; подтверждений {e['n']}]")
    out = access_text(ids) + "СВЯЗИ:\n" + "\n".join(lines[:90])
    if metrics:
        out += "\nЧИСЛА:\n" + "\n".join(metrics[:40])
    if tgt:
        gaps = [x["q"] for x in cq_report(tgt) if not x["ok"]]
        if gaps:
            out += "\nЧЕГО КАРТОТЕКА ПРО ОБЪЕКТ НЕ ЗНАЕТ: " + "; ".join(gaps)
    tl = timeline_text(ids)
    if tl:
        out += "\n" + tl
    cf = conflicts([i for i in ids if names.get(i, ("", ""))[1] == "metric"])
    if cf:
        out += "\nРАСХОЖДЕНИЯ ЧИСЕЛ (больше 25%):\n" + "\n".join(
            f"- {x['name']}: {x['low']['v']:g} [{x['low'].get('l')}] против {x['high']['v']:g} [{x['high'].get('l')}] {x['unit']}" for x in cf[:12])
    return out[:max_chars]


def deep_get(obj, path):
    cur = obj
    for part in str(path or "").split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    if isinstance(cur, dict):
        for k in ("value", "median", "p50", "mean"):
            if k in cur:
                return cur[k]
        return None
    return cur


def last_json(stdout):
    for line in reversed((stdout or "").strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    try:
        return json.loads(stdout)
    except (ValueError, TypeError):
        return None


def retract(case_id, same_url):
    """Улика не подтвердилась источником: её вклад уходит из картотеки — записи происхождения этого дела с этой ссылкой,
    наблюдения показателей с неё и связи, у которых других оснований не осталось. Возвращает число снятых записей."""
    n = 0
    for e in db.q("SELECT id, prov FROM aj_edges WHERE prov LIKE '%http%'"):
        lst = json.loads(e["prov"] or "[]")
        keep = [x for x in lst if not (x.get("c") == case_id and x.get("u") and same_url(x["u"]))]
        if len(keep) != len(lst):
            n += len(lst) - len(keep)
            if keep:
                db.run("UPDATE aj_edges SET prov=?, n=? WHERE id=?", (json.dumps(keep, ensure_ascii=False), len(keep), e["id"]))
            else:
                db.run("DELETE FROM aj_edges WHERE id=?", (e["id"],))
    for m in db.q("SELECT id, props FROM aj_nodes WHERE type='metric' AND props LIKE '%http%'"):
        p = json.loads(m["props"] or "{}")
        obs = p.get("obs") or []
        keep = [o for o in obs if not (o.get("c") == case_id and o.get("src") and same_url(o["src"]))]
        if len(keep) != len(obs):
            n += len(obs) - len(keep)
            p["obs"] = keep
            db.run("UPDATE aj_nodes SET props=? WHERE id=?", (json.dumps(p, ensure_ascii=False), m["id"]))
    for m in db.q("SELECT id, props FROM aj_nodes WHERE props LIKE '%\"sanctions\"%'"):
        p = json.loads(m["props"] or "{}")
        lst = p.get("sanctions") or []
        keep = [x for x in lst if not (x.get("url") and same_url(x["url"]))]
        if len(keep) != len(lst):
            n += len(lst) - len(keep)
            p["sanctions"] = keep
            db.run("UPDATE aj_nodes SET props=? WHERE id=?", (json.dumps(p, ensure_ascii=False), m["id"]))
    for h in db.q("SELECT id, src FROM aj_history WHERE src LIKE 'http%'"):
        if same_url(h["src"]):
            db.run("DELETE FROM aj_history WHERE id=?", (h["id"],))
            n += 1
    return n


def forget_case(case_id):
    """Удаление дела: рассуждения дела уходят, знания о мире остаются (они общие для всех дел)."""
    ids = [r["id"] for r in db.q("SELECT n.id FROM aj_nodes n JOIN aj_node_cases nc ON nc.node_id=n.id WHERE nc.case_id=? AND n.layer='r'", (case_id,))]
    if ids:
        ph = ",".join("?" * len(ids))
        db.run(f"DELETE FROM aj_edges WHERE src IN ({ph}) OR dst IN ({ph})", tuple(ids) * 2)
        db.run(f"DELETE FROM aj_nodes WHERE id IN ({ph})", tuple(ids))
    db.run("DELETE FROM aj_node_cases WHERE case_id=?", (case_id,))


def totals():
    return {"nodes": db.one("SELECT COUNT(*) n FROM aj_nodes WHERE layer='k'")["n"], "edges": db.one("SELECT COUNT(*) n FROM aj_edges")["n"],
            "reasoning": db.one("SELECT COUNT(*) n FROM aj_nodes WHERE layer='r'")["n"], "conflicts": len(conflicts())}
