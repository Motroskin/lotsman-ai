"""Рабочее пространство: данные без ИИ, версии и шаблоны проектов, состояние приборов,
поиск по кабинету и «код системы» для администратора.

Содержимое таблиц никогда не уходит во внешние сервисы: маршруты ниже читают
и пишут только локальные файлы и локальный вычислитель без сети.
"""
import json
import os
import re
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import ai, datasets, db

BASE = Path(__file__).parent
TEMPLATES = BASE / "templates"
SOURCE_EXT = {".py", ".js", ".css", ".html", ".md", ".txt", ".toml", ".yml", ".yaml", ".sh", ".json", ".svg"}
SOURCE_SKIP = {"__pycache__", "vendor", "fonts", "geo", "images"}
PROMPT_KEYS = {
    "sea:main": "Море — ассистент", "sea:legal": "Море — юрист", "sea:scen": "Море — аналитик сценариев",
    "sea:program": "Море — сборщик программ", "sea:digest": "Море — сводка новостей",
    "rail:main": "Ж/д — ассистент", "rail:legal": "Ж/д — юрист", "rail:scen": "Ж/д — аналитик сценариев",
    "rail:program": "Ж/д — сборщик программ", "rail:digest": "Ж/д — сводка новостей",
}
MAX_VERSIONS = 40

# Мост для программ: проекты работают в изолированной рамке без доступа к сети,
# а данные и сохранённое состояние получают только через окно Лоцмана, с разрешения пользователя.
SDK = r"""<script>/* Lotsman SDK */(function(){var q=0,w={};function c(o,a){return new Promise(function(s,j){var i=++q;w[i]={s:s,j:j};parent.postMessage({lotsman:1,id:i,op:o,args:a||{}},"*");setTimeout(function(){if(w[i]){delete w[i];j(new Error("Лоцман не ответил"))}},120000)})}
addEventListener("message",function(e){var d=e.data;if(!d||!d.lotsmanReply)return;var p=w[d.id];if(!p)return;delete w[d.id];d.error?p.j(new Error(d.error)):p.s(d.result)});
function obj(t){return t.rows.map(function(r){var o={};t.columns.forEach(function(k,i){o[k.name]=r[i]});return o})}
window.Lotsman={version:1,
data:{list:function(){return c("data.list")},get:function(n){return c("data.get",{name:n})},
objects:function(n){return c("data.get",{name:n}).then(obj)},
save:function(n,rows,columns){if(rows.length&&!Array.isArray(rows[0])){columns=columns||Object.keys(rows[0]);rows=rows.map(function(o){return columns.map(function(k){return o[k]})})}return c("data.save",{name:n,rows:rows,columns:columns})}},
state:{load:function(){return c("state.load")},save:function(v){return c("state.save",{data:v})}},
fmt:function(x,d){return(+x).toLocaleString("ru-RU",{maximumFractionDigits:d==null?1:d,minimumFractionDigits:d==null?0:d})},
download:function(n,text,mime){var a=document.createElement("a");a.href=URL.createObjectURL(new Blob([text],{type:mime||"text/plain"}));a.download=n;a.click()},
csv:function(rows,columns){var e=function(v){v=v==null?"":String(v);return/[";\n]/.test(v)?'"'+v.replace(/"/g,'""')+'"':v};if(rows.length&&!Array.isArray(rows[0])){columns=columns||Object.keys(rows[0]);rows=rows.map(function(o){return columns.map(function(k){return o[k]})})}return"﻿"+[columns].concat(rows).map(function(r){return r.map(e).join(";")}).join("\n")}};})();</script>"""


def with_sdk(html: str) -> str:
    m = re.search(r"<head[^>]*>", html, re.I)
    if m:
        return html[:m.end()] + SDK + html[m.end():]
    return SDK + html


def snapshot(pid, html, note="", throttle=0):
    """Сохраняет прошлую версию программы перед изменением.
    throttle — не чаще раза в столько секунд (частые сохранения кода не плодят версии)."""
    last = db.one("SELECT html, created_at FROM program_versions WHERE program_id=? ORDER BY id DESC LIMIT 1", (pid,))
    if last and (last["html"] == html or (throttle and db.now() - last["created_at"] < throttle)):
        return
    db.run("INSERT INTO program_versions(program_id,html,note,created_at) VALUES(?,?,?,?)", (pid, html, note[:200], db.now()))
    old = db.q("SELECT id FROM program_versions WHERE program_id=? ORDER BY id DESC LIMIT -1 OFFSET ?", (pid, MAX_VERSIONS))
    for r in old:
        db.run("DELETE FROM program_versions WHERE id=?", (r["id"],))


def prompt(dom, mode, default):
    o = db.get_setting(f"prompt:{dom}:{mode}")
    return o if isinstance(o, str) and o.strip() else default


def templates():
    out = []
    for p in sorted(TEMPLATES.glob("*.html")):
        head = p.read_text(encoding="utf-8")[:600]
        t = re.search(r'<meta name="lotsman-title" content="([^"]+)"', head)
        d = re.search(r'<meta name="lotsman-desc" content="([^"]+)"', head)
        out.append({"slug": p.stem, "title": t.group(1) if t else p.stem, "desc": d.group(1) if d else ""})
    return out


class DataUpd(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    note: str | None = Field(default=None, max_length=2000)


class TableIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    columns: list = Field(max_length=datasets.MAX_COLS)
    rows: list = Field(max_length=datasets.MAX_ROWS)


class RunIn(BaseModel):
    code: str = Field(min_length=1, max_length=200_000)
    datasets: list[int] = Field(default=[], max_length=20)


class ImportFile(BaseModel):
    file: str = Field(max_length=300)
    name: str = Field(default="", max_length=120)


class StateIn(BaseModel):
    data: object = None


class NewProg(BaseModel):
    title: str = Field(default="Новый проект", min_length=1, max_length=120)
    template: str = Field(default="blank", max_length=40)


class PreviewIn(BaseModel):
    html: str = Field(max_length=2_000_000)




class PromptIn(BaseModel):
    text: str | None = Field(default=None, max_length=60000)


def mount(app, cab_user, admin_user, builtins_fn, readable_program):

    def _ds(u, did):
        ds = datasets.get(u, did)
        if not ds:
            raise HTTPException(404, "Таблица не найдена")
        return ds

    # ---------- данные ----------
    @app.get("/api/data")
    def data_list(u=Depends(cab_user)):
        rows = db.q("SELECT * FROM datasets WHERE user_id=? AND domain=? ORDER BY updated_at DESC", (u["id"], u["_cab"]))
        return [datasets.public(r) for r in rows]

    @app.post("/api/data")
    async def data_upload(file: UploadFile = File(...), u=Depends(cab_user)):
        name = Path(file.filename or "data.csv").name[:150]
        raw = await file.read(datasets.MAX_FILE + 1)
        try:
            ids = datasets.save_upload(u, name, raw)
        except datasets.DataError as e:
            raise HTTPException(400, str(e))
        return {"ids": ids}

    @app.post("/api/data/table")
    def data_table(b: TableIn, u=Depends(cab_user)):
        if not b.columns:
            raise HTTPException(400, "Нет столбцов")
        did = datasets.save_table(u, b.name, b.columns, [list(r) if isinstance(r, list) else [r] for r in b.rows])
        return {"id": did}

    @app.get("/api/data/{did}")
    def data_rows(did: int, offset: int = 0, limit: int = 100, q: str = "", sort: int | None = None, desc: bool = False,
                  f: str = "", u=Depends(cab_user)):
        ds = _ds(u, did)
        try:
            filters = json.loads(f) if f else []
        except json.JSONDecodeError:
            filters = []
        res = datasets.query(ds, max(0, offset), min(max(1, limit), 1000), q[:200], sort, desc, filters)
        return res | {"dataset": datasets.public(ds)}

    @app.get("/api/data/{did}/stats")
    def data_stats(did: int, u=Depends(cab_user)):
        return datasets.stats(_ds(u, did))

    @app.get("/api/data/{did}/all")
    def data_all(did: int, u=Depends(cab_user)):
        ds = _ds(u, did)
        d = datasets.load(ds)
        return {"name": ds["name"], "columns": d["columns"], "rows": d["rows"]}

    @app.get("/api/data/{did}/download")
    def data_download(did: int, fmt: str = "csv", u=Depends(cab_user)):
        ds = _ds(u, did)
        if fmt == "xlsx":
            body, mime, ext = datasets.to_xlsx(ds), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"
        elif fmt == "json":
            d = datasets.load(ds)
            body = json.dumps({"columns": d["columns"], "rows": d["rows"]}, ensure_ascii=False).encode()
            mime, ext = "application/json", ".json"
        else:
            body, mime, ext = ("﻿" + datasets.to_csv(ds)).encode("utf-8"), "text/csv; charset=utf-8", ".csv"
        fn = datasets.safe_filename(ds["name"], ext)
        return Response(body, media_type=mime, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fn)}"})

    @app.put("/api/data/{did}")
    def data_update(did: int, b: DataUpd, u=Depends(cab_user)):
        ds = _ds(u, did)
        db.run("UPDATE datasets SET name=?, note=?, updated_at=? WHERE id=?",
               (b.name or ds["name"], b.note if b.note is not None else ds["note"], db.now(), did))
        return {"ok": True}

    @app.delete("/api/data/{did}")
    def data_delete(did: int, u=Depends(cab_user)):
        datasets.delete(_ds(u, did))
        return {"ok": True}

    @app.post("/api/data/run")
    def data_run(b: RunIn, u=Depends(cab_user)):
        """Python пользователя на сервере, без ИИ и без сети. Таблицы лежат в inputs/ как CSV."""
        tmp = Path(db.DATA_DIR) / "datasets" / "tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        att, names, made = [], {}, []
        for did in b.datasets:
            ds = _ds(u, did)
            fn = datasets.safe_filename(ds["name"], ".csv")
            k = 2
            while fn in names.values():
                fn = datasets.safe_filename(ds["name"], f" ({k}).csv")
                k += 1
            p = tmp / f"{os.getpid()}_{did}_{os.urandom(4).hex()}.csv"
            p.write_text(datasets.to_csv_plain(ds), encoding="utf-8")
            made.append(p)
            att.append({"local_path": str(p), "filename": fn})
            names[ds["name"]] = fn
        prelude = ("import pandas as pd\nimport numpy as np\n"
                   f"TABLES = {json.dumps(names, ensure_ascii=False)}\n"
                   "def table(name):\n"
                   "    \"\"\"Таблица из «Данных» как pandas.DataFrame.\"\"\"\n"
                   "    return pd.read_csv('inputs/' + TABLES[name])\n"
                   "def save_table(df, name):\n"
                   "    \"\"\"Сохранить DataFrame — появится кнопка «Добавить в Данные».\"\"\"\n"
                   "    df.to_csv(f'table_{name}.csv', index=False)\n"
                   "pd.set_option('display.width', 160)\npd.set_option('display.max_columns', 30)\n")
        res, files = {}, []
        try:
            for ev in ai.run_python(u, prelude + b.code, att, timeout=120):
                if ev["t"] == "result":
                    res, files = ev["res"], ev["files"]
        finally:
            for p in made:
                p.unlink(missing_ok=True)
        return {"ok": res.get("ok", False), "stdout": res.get("stdout", ""), "stderr": res.get("stderr", ""),
                "seconds": res.get("seconds"), "files": files}

    @app.post("/api/data/import-file")
    def data_import_file(b: ImportFile, u=Depends(cab_user)):
        m = re.fullmatch(r"u(\d+)(r?)_[0-9a-f]{12}_([\w.\- ()]+)", b.file)
        if not m or int(m.group(1)) != u["id"] or (m.group(2) == "r") != (u["_cab"] == "rail"):
            raise HTTPException(404)
        p = Path(ai.FILES_DIR) / b.file
        if not p.exists():
            raise HTTPException(404)
        fn = m.group(3)
        if b.name:
            fn = b.name + Path(fn).suffix
        elif fn.startswith("table_"):
            fn = fn[6:]
        try:
            ids = datasets.save_upload(u, fn, p.read_bytes())
        except datasets.DataError as e:
            raise HTTPException(400, str(e))
        return {"ids": ids}

    # ---------- состояние приборов ----------
    def _tool_key(tool):
        if not re.fullmatch(r"[ub][\w-]{1,40}", tool):
            raise HTTPException(400, "Неверный прибор")
        return tool

    @app.get("/api/tool-state/{tool}")
    def tool_state(tool: str, u=Depends(cab_user)):
        r = db.one("SELECT data FROM tool_state WHERE user_id=? AND domain=? AND tool=?", (u["id"], u["_cab"], _tool_key(tool)))
        return {"data": json.loads(r["data"]) if r else None}

    @app.put("/api/tool-state/{tool}")
    def tool_state_put(tool: str, b: StateIn, u=Depends(cab_user)):
        raw = json.dumps(b.data, ensure_ascii=False)
        if len(raw) > 1_000_000:
            raise HTTPException(400, "Состояние больше 1 МБ")
        db.run("INSERT INTO tool_state(user_id,domain,tool,data,updated_at) VALUES(?,?,?,?,?) "
               "ON CONFLICT(user_id,domain,tool) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
               (u["id"], u["_cab"], _tool_key(tool), raw, db.now()))
        return {"ok": True}

    # ---------- проекты: шаблоны, версии, исходный код ----------
    @app.get("/api/programs-templates")
    def prog_templates(u=Depends(cab_user)):
        return templates()

    @app.post("/api/programs")
    def prog_create(b: NewProg, u=Depends(cab_user)):
        if not re.fullmatch(r"[a-z0-9-]{1,40}", b.template) or not (TEMPLATES / f"{b.template}.html").exists():
            raise HTTPException(404, "Нет такого шаблона")
        html = (TEMPLATES / f"{b.template}.html").read_text(encoding="utf-8")
        html = re.sub(r"<title>.*?</title>", f"<title>{b.title.replace('<', '').replace('>', '')}</title>", html, count=1, flags=re.S)
        t = db.now()
        pid = db.run("INSERT INTO programs(user_id,title,description,html,created_at,updated_at,domain) VALUES(?,?,?,?,?,?,?)",
                     (u["id"], b.title, "", html, t, t, u["_cab"]))
        return {"id": pid}

    @app.get("/api/programs/{pid}/versions")
    def prog_versions(pid: int, u=Depends(cab_user)):
        p = readable_program(pid, u)
        if p["user_id"] != u["id"]:
            return []
        return db.q("SELECT id,note,created_at,length(html) size FROM program_versions WHERE program_id=? ORDER BY id DESC", (pid,))

    @app.get("/api/programs/{pid}/versions/{vid}")
    def prog_version(pid: int, vid: int, u=Depends(cab_user)):
        p = readable_program(pid, u)
        v = db.one("SELECT * FROM program_versions WHERE id=? AND program_id=?", (vid, pid))
        if p["user_id"] != u["id"] or not v:
            raise HTTPException(404)
        return v

    @app.post("/api/programs/{pid}/versions/{vid}/restore")
    def prog_restore(pid: int, vid: int, u=Depends(cab_user)):
        p = db.one("SELECT * FROM programs WHERE id=? AND user_id=? AND domain=?", (pid, u["id"], u["_cab"]))
        v = db.one("SELECT * FROM program_versions WHERE id=? AND program_id=?", (vid, pid))
        if not p or not v:
            raise HTTPException(404)
        snapshot(pid, p["html"], "до восстановления")
        db.run("UPDATE programs SET html=?, updated_at=? WHERE id=?", (v["html"], db.now(), pid))
        return {"ok": True}

    @app.post("/api/programs-preview")
    def prog_preview(b: PreviewIn, u=Depends(cab_user)):
        """Черновик кода для живого превью без сохранения. Лежит на диске 15 минут:
        сервер запущен в нескольких процессах, память у них не общая."""
        d = Path(db.DATA_DIR) / "previews"
        d.mkdir(parents=True, exist_ok=True)
        now = db.now()
        for f in d.glob("*.json"):
            try:
                if now - f.stat().st_mtime > 900:
                    f.unlink()
            except OSError:
                pass
        tok = os.urandom(12).hex()
        (d / f"{tok}.json").write_text(json.dumps({"uid": u["id"], "html": b.html}), encoding="utf-8")
        return {"url": f"/run/preview/{tok}"}

    @app.get("/run/preview/{tok}")
    def prog_preview_run(tok: str, u=Depends(cab_user)):
        from fastapi.responses import HTMLResponse
        if not re.fullmatch(r"[0-9a-f]{24}", tok):
            raise HTTPException(404)
        f = Path(db.DATA_DIR) / "previews" / f"{tok}.json"
        try:
            v = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise HTTPException(404)
        if v.get("uid") != u["id"] or db.now() - f.stat().st_mtime > 900:
            raise HTTPException(404)
        return HTMLResponse(with_sdk(v["html"]))

    @app.post("/api/builtin/{slug}/copy")
    def builtin_copy(slug: str, u=Depends(cab_user)):
        b = next((x for x in builtins_fn(u["_cab"]) if x["slug"] == slug), None)
        if not b:
            raise HTTPException(404)
        t = db.now()
        pid = db.run("INSERT INTO programs(user_id,title,description,html,created_at,updated_at,domain) VALUES(?,?,?,?,?,?,?)",
                     (u["id"], b["title"] + " (моя версия)", b.get("description", ""),
                      (BASE / "builtin" / f"{slug}.html").read_text(encoding="utf-8"), t, t, u["_cab"]))
        return {"id": pid}

    @app.get("/api/builtin/{slug}/source")
    def builtin_source(slug: str, u=Depends(cab_user)):
        if slug not in {b["slug"] for b in builtins_fn(u["_cab"])}:
            raise HTTPException(404)
        return {"html": (BASE / "builtin" / f"{slug}.html").read_text(encoding="utf-8")}

    # ---------- поиск по кабинету ----------
    @app.get("/api/search")
    def search(q: str = "", u=Depends(cab_user)):
        q = q.strip()[:100]
        if len(q) < 2:
            return {"items": []}
        like = f"%{q}%"
        uid, dom = u["id"], u["_cab"]
        items = []
        for r in db.q("SELECT id,title,description,user_id FROM programs WHERE domain=? AND (user_id=? OR shared=1) "
                      "AND (title LIKE ? OR description LIKE ?) ORDER BY updated_at DESC LIMIT 8", (dom, uid, like, like)):
            items.append({"kind": "project", "title": r["title"], "sub": "Мой проект" if r["user_id"] == uid else "Библиотека",
                          "href": f"#/tools/u{r['id']}"})
        ql = q.lower()
        for b in builtins_fn(dom):
            if ql in (b["title"] + " " + b.get("description", "")).lower():
                items.append({"kind": "project", "title": b["title"], "sub": "Базовый прибор", "href": f"#/tools/b{b['slug']}"})
        for r in db.q("SELECT id,name,rows FROM datasets WHERE user_id=? AND domain=? AND name LIKE ? LIMIT 8", (uid, dom, like)):
            items.append({"kind": "data", "title": r["name"], "sub": f"Таблица, {r['rows']} строк", "href": f"#/data/{r['id']}"})
        for r in db.q("SELECT id,title,mode FROM conversations WHERE user_id=? AND domain=? AND title LIKE ? "
                      "ORDER BY updated_at DESC LIMIT 6", (uid, dom, like)):
            if r["mode"] == "main":
                items.append({"kind": "chat", "title": r["title"], "sub": "Диалог", "href": f"#/chat/{r['id']}"})
        for r in db.q("SELECT id,title FROM boards WHERE user_id=? AND domain=? AND (title LIKE ? OR question LIKE ?) "
                      "ORDER BY updated_at DESC LIMIT 6", (uid, dom, like, like)):
            items.append({"kind": "board", "title": r["title"], "sub": "Расследование", "href": f"#/scen/{r['id']}"})
        for r in db.q("SELECT g.id,g.title FROM games g JOIN game_members m ON m.game_id=g.id AND m.user_id=? WHERE g.domain=? "
                      "AND (g.title LIKE ? OR g.question LIKE ?) ORDER BY g.updated_at DESC LIMIT 6", (uid, dom, like, like)):
            items.append({"kind": "board", "title": r["title"], "sub": "Штабная игра", "href": f"#/scen/g{r['id']}"})
        for r in db.q("SELECT id,title FROM posts WHERE domain=? AND (title LIKE ? OR body LIKE ?) ORDER BY created_at DESC LIMIT 5",
                      (dom, like, like)):
            items.append({"kind": "post", "title": r["title"], "sub": "Знания", "href": f"#/knowledge/community/{r['id']}"})
        for r in db.q("SELECT title,link,source FROM news WHERE domain=? AND title LIKE ? ORDER BY published DESC LIMIT 5",
                      (dom, like)):
            items.append({"kind": "news", "title": r["title"], "sub": r["source"], "url": r["link"]})
        return {"items": items}

    # ---------- код системы (администратор) ----------
    @app.get("/api/admin/source")
    def source_tree(u=Depends(admin_user)):
        out = []
        roots = [BASE, BASE.parent / "runner", BASE.parent / "deploy"]
        for root in roots:
            if not root.exists():
                continue
            for p in sorted(root.rglob("*")):
                rel = p.relative_to(BASE.parent)
                if not p.is_file() or any(part in SOURCE_SKIP for part in rel.parts) or p.suffix.lower() not in SOURCE_EXT:
                    continue
                if p.stat().st_size > 1_500_000:
                    continue
                out.append({"path": str(rel), "size": p.stat().st_size})
        for extra in ("Dockerfile", "docker-compose.yml", "Caddyfile", "README.md"):
            p = BASE.parent / extra
            if p.exists():
                out.append({"path": extra, "size": p.stat().st_size})
        return out

    @app.get("/api/admin/source/file")
    def source_file(path: str, u=Depends(admin_user)):
        allowed = {x["path"] for x in source_tree(u)}
        if path not in allowed:
            raise HTTPException(404)
        return {"path": path, "text": (BASE.parent / path).read_text(encoding="utf-8", errors="replace")}

    @app.get("/api/admin/prompts")
    def prompts_list(u=Depends(admin_user)):
        out = []
        for key, title in PROMPT_KEYS.items():
            dom, mode = key.split(":")
            out.append({"key": key, "title": title, "default": ai.default_prompt(dom, mode),
                        "override": db.get_setting(f"prompt:{key}") or None})
        return out

    @app.put("/api/admin/prompts/{key}")
    def prompts_put(key: str, b: PromptIn, u=Depends(admin_user)):
        if key not in PROMPT_KEYS:
            raise HTTPException(404)
        db.set_setting(f"prompt:{key}", (b.text or "").strip() or None)
        return {"ok": True}
