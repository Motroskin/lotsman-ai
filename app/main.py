"""Лоцман — веб-платформа ИИ-помощника морского логиста."""
import io
import json
import os
import re
import secrets
import time
from pathlib import Path

from fastapi import FastAPI, Request, Response, HTTPException, UploadFile, File, Depends
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ai, ajournal, ajpub, background, boards, cabinets, db, riskgame, security, workspace

BASE = Path(__file__).parent
STATIC = BASE / "static"
BUILTIN = BASE / "builtin"
KB_DIR = Path(db.DATA_DIR) / "kb"
SETUP_TOKEN = os.environ.get("SETUP_TOKEN", "")
MAX_UPLOAD = 25 * 1024 * 1024
ALLOWED_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".xlsx", ".xls", ".csv", ".txt", ".md",
               ".docx", ".json", ".dxf", ".svg"}

app = FastAPI(title="Лоцман", docs_url=None, redoc_url=None, openapi_url=None)
db.init()
riskgame.init()
ajournal.init()

PW_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"


def gen_password():
    """Пароль для выдачи человеку: 4 группы по 4 знака без похожих символов (≈ 92 бита)."""
    return "-".join("".join(secrets.choice(PW_ALPHABET) for _ in range(4)) for _ in range(4))


def _add_pending(creds):
    old = json.loads(security.decrypt(db.get_setting("pending_credentials") or "") or "[]")
    db.set_setting("pending_credentials", security.encrypt(json.dumps(old + creds)))


def _migrate_invite_only():
    """Один раз: закрыть регистрацию и выдать три аккаунта. Пароли видит только администратор — один раз в админке."""
    cur = db.conn().execute("INSERT OR IGNORE INTO settings(key,value) VALUES('migr_invite_only_v1','true')")
    if cur.rowcount != 1 or not admin_exists():
        if cur.rowcount == 1 and not admin_exists():
            db.run("DELETE FROM settings WHERE key='migr_invite_only_v1'")   # платформа ещё не настроена — сделать позже
        return
    db.set_setting("registration_open", False)
    creds = []
    for login in ("lotsman1", "lotsman2", "lotsman3"):
        if db.one("SELECT id FROM users WHERE email=?", (login,)):
            continue
        pw = gen_password()
        db.run("INSERT INTO users(email,name,pw_hash,created_at,cabinets,primary_cab,last_cab) VALUES(?,?,?,?,?,?,?)",
               (login, login, security.hash_password(pw), db.now(), "sea,rail", "sea", "sea"))
        creds.append({"login": login, "password": pw})
    if creds:
        _add_pending(creds)


@app.on_event("startup")
def _start_background():
    background.start()

MAIN_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob: https://tile.openstreetmap.org https://gibs.earthdata.nasa.gov https://tiles.openrailwaymap.org; font-src 'self' data:; "
            "connect-src 'self'; frame-src 'self'; "
            "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")
SANDBOX_CSP = ("sandbox allow-scripts allow-downloads allow-modals; default-src 'none'; form-action 'none'; "
               "script-src 'unsafe-inline' 'unsafe-eval' https://cdn.jsdelivr.net https://cdnjs.cloudflare.com; "
               "style-src 'unsafe-inline' https://cdn.jsdelivr.net https://cdnjs.cloudflare.com; "
               "font-src data: https://cdn.jsdelivr.net https://cdnjs.cloudflare.com; img-src data: blob:; "
               "media-src data: blob:; worker-src blob:; connect-src 'none'; frame-ancestors 'self'")


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and request.method in ("POST", "PUT", "PATCH", "DELETE"):
        if request.headers.get("x-lotsman") != "1":
            return JSONResponse({"detail": "CSRF"}, status_code=403)
    resp = await call_next(request)
    if path.startswith("/run/"):
        resp.headers["Content-Security-Policy"] = SANDBOX_CSP
    else:
        resp.headers["Content-Security-Policy"] = MAIN_CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return resp


# ---------- авторизация ----------

def current_user(request: Request):
    u = security.session_user(request.cookies.get(security.COOKIE))
    if not u:
        raise HTTPException(401, "Нужно войти")
    return u


def admin_user(u=Depends(current_user)):
    if u["role"] != "admin":
        raise HTTPException(403, "Только для администратора")
    return u


cab_user, sea_user = cabinets.make_deps(current_user)


def public_user(u):
    cabs = cabinets.user_cabs(u)
    return {"id": u["id"], "login": u["email"], "name": u["name"], "role": u["role"], "cabinets": cabs,
            "primary_cab": u.get("primary_cab") or "sea",
            "last_cab": u.get("last_cab") if u.get("last_cab") in cabs else (u.get("primary_cab") or "sea")}


def set_cookie(resp: Response, token: str):
    resp.set_cookie(security.COOKIE, token, max_age=security.SESSION_DAYS * 86400, httponly=True,
                    secure=os.environ.get("INSECURE_COOKIES") != "1", samesite="lax", path="/")


def client_ip(request: Request):
    return request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0]


# Персональные данные не собираем: только логин (псевдоним) и пароль.
LOGIN_RE = re.compile(r"^[a-z0-9_.\-]{3,32}$")


class Creds(BaseModel):
    login: str = Field(max_length=64)
    password: str = Field(max_length=200)
    token: str = Field(default="", max_length=200)
    cabinet: str = Field(default="sea", max_length=10)


def _validate_new(c: Creds):
    login = c.login.strip().lower()
    if not LOGIN_RE.match(login):
        raise HTTPException(400, "Логин: 3–32 символа — латинские буквы, цифры, точка, дефис, подчёркивание")
    if len(c.password) < 10:
        raise HTTPException(400, "Пароль — не короче 10 символов")
    if db.one("SELECT id FROM users WHERE email=?", (login,)):
        raise HTTPException(400, "Такой логин уже занят")
    return login


def admin_exists():
    return db.one("SELECT id FROM users WHERE role='admin'") is not None


_migrate_invite_only()


# Разовый сброс доступа (декабрь 2026): администратор получает логин admin, все четыре аккаунта — новые пароли.
# В коде только хеши Argon2 от случайных паролей; сами пароли переданы владельцу отдельно.
ACCESS_RESET_V1 = {
    "admin": "$argon2id$v=19$m=65536,t=3,p=4$GcpcIrl7LfWf/XeLb7Witg$XEXYPrxl/YmHAET7qb75GhczXDCzCqEb7vXtmqFmfqg",
    "lotsman1": "$argon2id$v=19$m=65536,t=3,p=4$m2qitGIdMr/dZK59/Bu2Ug$3Zcts6SITKWeQc9pmRIecQTsPLEVSKEu8GZ9HFgUzaw",
    "lotsman2": "$argon2id$v=19$m=65536,t=3,p=4$2/bkRdMpXIpkmzPnDjnutQ$LiGNI10Hxs7QMo9JY1GGva0FXx84jYMLpvurwDt88cc",
    "lotsman3": "$argon2id$v=19$m=65536,t=3,p=4$WvsbpdcHbwCArBJUkXWDXQ$Ao3npAM7KLmHNiskXfTvryNEgh1rNjLmeQu5GJin3Us",
}


def _migrate_reset_access():
    cur = db.conn().execute("INSERT OR IGNORE INTO settings(key,value) VALUES('migr_reset_access_v1','true')")
    if cur.rowcount != 1:
        return
    adm = db.one("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1")
    if not adm or ajpub.MODE == "journal":
        return          # новая установка или отдельная редакция: сбрасывать нечего, администратор создаёт свой пароль сам
    taken = db.one("SELECT id FROM users WHERE email='admin' AND id<>?", (adm["id"],))
    if taken:
        db.run("UPDATE users SET email=? WHERE id=?", (f"admin-old-{taken['id']}", taken["id"]))
    db.run("UPDATE users SET email='admin', pw_hash=?, disabled=0 WHERE id=?", (ACCESS_RESET_V1["admin"], adm["id"]))
    db.run("DELETE FROM sessions WHERE user_id=?", (adm["id"],))
    for login in ("lotsman1", "lotsman2", "lotsman3"):
        x = db.one("SELECT id FROM users WHERE email=?", (login,))
        if x:
            db.run("UPDATE users SET pw_hash=?, disabled=0, cabinets='sea,rail' WHERE id=?", (ACCESS_RESET_V1[login], x["id"]))
            db.run("DELETE FROM sessions WHERE user_id=?", (x["id"],))
        else:
            db.run("INSERT INTO users(email,name,pw_hash,created_at,cabinets,primary_cab,last_cab) VALUES(?,?,?,?,?,?,?)",
                   (login, login, ACCESS_RESET_V1[login], db.now(), "sea,rail", "sea", "sea"))
    db.run("DELETE FROM settings WHERE key='pending_credentials'")
    db.set_setting("registration_open", False)


_migrate_reset_access()


def _migrate_redaction_accounts():
    """Редакция: учётки lotsman1–3 и сброс пароля администратора попали сюда по ошибке разовой миграции Лоцмана.
    Чужие учётки отключаются (не удаляются), администратор сохраняется — пароль он сменит сам."""
    if ajpub.MODE != "journal":
        return
    cur = db.conn().execute("INSERT OR IGNORE INTO settings(key,value) VALUES('migr_redaction_accounts_v1','true')")
    if cur.rowcount != 1:
        return
    for login in ("lotsman1", "lotsman2", "lotsman3"):
        x = db.one("SELECT id FROM users WHERE email=? AND role<>'admin'", (login,))
        if x:
            db.run("UPDATE users SET disabled=1 WHERE id=?", (x["id"],))
            db.run("DELETE FROM sessions WHERE user_id=?", (x["id"],))


_migrate_redaction_accounts()


@app.get("/api/state")
def state(request: Request):
    u = security.session_user(request.cookies.get(security.COOKIE))
    return {"setup_needed": not admin_exists(), "registration_open": bool(db.get_setting("registration_open", False)),
            "user": public_user(u) if u else None, "mode": ajpub.MODE}


@app.post("/api/setup")
def setup(c: Creds, request: Request, response: Response):
    if admin_exists():
        raise HTTPException(400, "Администратор уже создан")
    if not security.login_limiter.allow("setup:" + client_ip(request)):
        raise HTTPException(429, "Слишком много попыток")
    if not SETUP_TOKEN or not secrets.compare_digest(c.token.strip(), SETUP_TOKEN):
        raise HTTPException(403, "Неверный код установки")
    login = _validate_new(c)
    uid = db.run("INSERT INTO users(email,name,pw_hash,role,created_at) VALUES(?,?,?,?,?)",
                 (login, login, security.hash_password(c.password), "admin", db.now()))
    set_cookie(response, security.create_session(uid))
    return {"ok": True}


@app.post("/api/register")
def register(c: Creds, request: Request, response: Response):
    if not admin_exists():
        raise HTTPException(400, "Платформа ещё не настроена")
    if not db.get_setting("registration_open", False):
        raise HTTPException(403, "Регистрация закрыта")
    if not security.register_limiter.allow(client_ip(request)):
        raise HTTPException(429, "Слишком много регистраций с вашего адреса, попробуйте позже")
    login = _validate_new(c)
    cab = c.cabinet if c.cabinet in cabinets.CABS else "sea"
    uid = db.run("INSERT INTO users(email,name,pw_hash,created_at,cabinets,primary_cab,last_cab) VALUES(?,?,?,?,?,?,?)",
                 (login, login, security.hash_password(c.password), db.now(), cab, cab, cab))
    set_cookie(response, security.create_session(uid))
    return {"ok": True}


@app.post("/api/login")
def login(c: Creds, request: Request, response: Response):
    if not security.login_limiter.allow(client_ip(request)):
        raise HTTPException(429, "Слишком много попыток входа, подождите 10 минут")
    u = db.one("SELECT * FROM users WHERE email=?", (c.login.strip().lower(),))
    if not u or u["disabled"] or not security.verify_password(u["pw_hash"], c.password):
        raise HTTPException(401, "Неверный логин или пароль")
    set_cookie(response, security.create_session(u["id"]))
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    security.drop_session(request.cookies.get(security.COOKIE))
    response.delete_cookie(security.COOKIE, path="/")
    return {"ok": True}


class PwChange(BaseModel):
    old: str = Field(max_length=200)
    new: str = Field(max_length=200)


@app.post("/api/password")
def change_password(p: PwChange, u=Depends(current_user)):
    if not security.verify_password(u["pw_hash"], p.old):
        raise HTTPException(400, "Текущий пароль неверен")
    if len(p.new) < 10:
        raise HTTPException(400, "Пароль — не короче 10 символов")
    db.run("UPDATE users SET pw_hash=? WHERE id=?", (security.hash_password(p.new), u["id"]))
    return {"ok": True}


@app.get("/api/me")
def me(u=Depends(current_user)):
    return {"user": public_user(u), "budget": ai.budget_status(u),
            "models": {k: v["label"] for k, v in ai.models().items()},
            "kb_ready": {c: bool(db.get_setting(ai.vs_key(c))) for c in cabinets.user_cabs(u)},
            "ai_ready": bool(db.get_setting("openai_key_enc")), "fleet_quota": fleet_quota(u)}


class CabsIn(BaseModel):
    sea: bool | None = None
    rail: bool | None = None


@app.put("/api/me/cabinets")
def me_cabinets(b: CabsIn, u=Depends(current_user)):
    """Подключить или отключить второй кабинет. Основной (выбранный при регистрации) отключить нельзя."""
    cur = set(cabinets.user_cabs(u))
    for c in cabinets.CABS:
        v = getattr(b, c)
        if v is True:
            cur.add(c)
        elif v is False:
            if c == (u.get("primary_cab") or "sea"):
                raise HTTPException(400, "Основной кабинет отключить нельзя")
            cur.discard(c)
    val = ",".join(c for c in cabinets.CABS if c in cur)
    last = u.get("last_cab") if u.get("last_cab") in cur else (u.get("primary_cab") or "sea")
    db.run("UPDATE users SET cabinets=?, last_cab=? WHERE id=?", (val, last, u["id"]))
    return {"cabinets": val.split(","), "last_cab": last}


class LastCab(BaseModel):
    cab: str = Field(max_length=10)


@app.put("/api/me/last-cabinet")
def me_last_cab(b: LastCab, u=Depends(current_user)):
    if b.cab not in cabinets.user_cabs(u):
        raise HTTPException(403, "Этот кабинет у вас не подключён")
    db.run("UPDATE users SET last_cab=? WHERE id=?", (b.cab, u["id"]))
    return {"ok": True}


# ---------- диалоги ----------

@app.get("/api/conversations")
def conversations(mode: str = "main", u=Depends(cab_user)):
    return db.q("SELECT id,title,model,updated_at FROM conversations WHERE user_id=? AND domain=? AND mode=? "
                "ORDER BY updated_at DESC LIMIT 200", (u["id"], u["_cab"], mode if mode in ("legal", "scen") else "main"))


# ---------- регламенты ----------

REGS_DIRS = {"sea": Path(__file__).parent / "regs", "rail": Path(__file__).parent / "regs" / "rail"}
REG_CATS = {"sea": {"intl": "Международные конвенции", "ru": "Россия: законы и порты", "sanctions": "Санкции",
                    "cp": "Чартеры (TCP / VCP)", "ports": "Порты мира", "ops": "Эксплуатация судов"},
            "rail": {"ru": "Россия: законы и правила", "tariff": "Тарифы и плата", "intl": "Международные перевозки",
                     "danger": "Опасные грузы", "ops": "Эксплуатация и вагоны"}}
REGS_CHECKED = {"sea": "05.12.2026", "rail": "05.12.2026"}


def _catalog(dom):
    f = REGS_DIRS[dom] / "catalog.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def _templates(dom="sea"):
    out = []
    for f in sorted((REGS_DIRS[dom] / "templates").glob("*.md")):
        raw = f.read_text(encoding="utf-8")
        meta, body = {}, raw
        m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
        if m:
            body = m.group(2)
            for line in m.group(1).splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()
        out.append({"id": f.stem, "title": meta.get("title", f.stem), "audience": meta.get("audience", "legal"),
                    "lang": meta.get("lang", "ru"), "desc": meta.get("desc", ""), "body": body.strip()})
    return out


@app.get("/api/regs")
def regs(u=Depends(cab_user)):
    dom = u["_cab"]
    cat = _catalog(dom)
    for r in db.q("SELECT * FROM regs WHERE domain=? ORDER BY id", (dom,)):
        cat.append({"id": f"c{r['id']}", "cat": r["cat"], "title": r["title"], "issuer": r["issuer"], "ref": r["ref"],
                    "url": r["url"], "tags": [t.strip() for t in (r["tags"] or "").split(",") if t.strip()],
                    "summary": r["summary"], "custom": True})
    return {"cats": REG_CATS[dom], "items": cat, "checked": REGS_CHECKED[dom],
            "templates": [{k: t[k] for k in ("id", "title", "audience", "lang", "desc")} for t in _templates(dom)]}


@app.get("/api/regs/template/{tid}")
def reg_template(tid: str, u=Depends(cab_user)):
    t = next((t for t in _templates(u["_cab"]) if t["id"] == tid), None)
    if not t:
        raise HTTPException(404)
    return t


def md_to_docx(title, body):
    """Markdown → DOCX: заголовки, списки, чек-листы, таблицы, жирный, ссылки, цитаты."""
    from docx import Document
    from docx.shared import Pt
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name, st.font.size = "Calibri", Pt(11)

    def runs(par, text):
        text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", text)
        text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", text).replace("`", "")
        for i, part in enumerate(re.split(r"\*\*", text)):
            if part:
                par.add_run(part).bold = i % 2 == 1

    lines, i = (body or "").splitlines(), 0
    while i < len(lines):
        ln = lines[i].rstrip()
        if ln.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                if not re.match(r"^\|[\s:|-]+\|$", lines[i].strip()):
                    rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            tb = doc.add_table(rows=len(rows), cols=max(len(r) for r in rows))
            tb.style = "Table Grid"
            for ri, r in enumerate(rows):
                for ci, c in enumerate(r):
                    runs(tb.cell(ri, ci).paragraphs[0], c)
            continue
        m = re.match(r"^(#{1,4}) (.+)", ln)
        if m:
            doc.add_heading(re.sub(r"\*\*", "", m.group(2)), level=min(len(m.group(1)), 3))
        elif ln.startswith("> "):
            p = doc.add_paragraph()
            r = p.add_run(ln[2:])
            r.italic = True
        elif re.match(r"^\s*[-*] \[[ xX]\] ", ln):
            runs(doc.add_paragraph(style="List Bullet"), ("☑ " if re.search(r"\[[xX]\]", ln[:8]) else "☐ ") + re.sub(r"^\s*[-*] \[[ xX]\] ", "", ln))
        elif re.match(r"^\s*[-*] ", ln):
            runs(doc.add_paragraph(style="List Bullet"), re.sub(r"^\s*[-*] ", "", ln))
        elif re.match(r"^\d+[.)] ", ln):
            runs(doc.add_paragraph(style="List Number"), re.sub(r"^\d+[.)] ", "", ln))
        elif re.match(r"^-{3,}$", ln):
            pass
        elif ln:
            runs(doc.add_paragraph(), ln)
        i += 1
    import io
    buf = io.BytesIO()
    doc.save(buf)
    from urllib.parse import quote
    name = re.sub(r"[^\w .,()-]+", "", title or "document").strip()[:80] or "document"
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}.docx"})


@app.get("/api/regs/template/{tid}/docx")
def reg_template_docx(tid: str, u=Depends(cab_user)):
    t = next((t for t in _templates(u["_cab"]) if t["id"] == tid), None)
    if not t:
        raise HTTPException(404)
    return md_to_docx(t["title"], t["body"])


@app.get("/api/aj/issues/{iid}/docx")
def aj_issue_docx(iid: int, u=Depends(current_user)):
    from . import ajprint
    title, text = ajprint.to_markdown(iid)
    if title is None:
        raise HTTPException(404, "Выпуск не найден")
    return md_to_docx("А ты знал — " + title, text)


class DocxIn(BaseModel):
    title: str = Field(default="Записка", max_length=200)
    markdown: str = Field(max_length=300000)


@app.post("/api/docx")
def make_docx(body: DocxIn, u=Depends(current_user)):
    return md_to_docx(body.title, body.markdown)


# ---------- сценарное моделирование: доски расследования ----------

class BoardIn(BaseModel):
    title: str = Field(default="", max_length=200)
    question: str = Field(default="", max_length=2000)


class BoardPut(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    data: dict | None = None


def own_board(bid, u):
    b = boards.load(bid, u["id"], u["_cab"])
    if not b:
        raise HTTPException(404, "Доска не найдена")
    return b


@app.get("/api/boards")
def boards_list(u=Depends(cab_user)):
    rows = db.q("SELECT id,title,question,data,updated_at FROM boards WHERE user_id=? AND domain=? ORDER BY updated_at DESC LIMIT 200",
                (u["id"], u["_cab"]))
    for r in rows:
        try:
            d = json.loads(r.pop("data") or "{}")
        except Exception:
            d = {}
        cards = d.get("cards") or []
        r["counts"] = {k: sum(1 for c in cards if c.get("kind") == k) for k in boards.KINDS}
        r["links"] = len(d.get("links") or [])
    return rows


@app.post("/api/boards")
def board_create(body: BoardIn, u=Depends(cab_user)):
    q = body.question.strip()
    title = (body.title.strip() or ai.title_for(q) if q else body.title.strip()) or "Новое расследование"
    data = boards.empty()
    if q:
        boards.op_add(data, [{"kind": "question", "title": q[:300], "text": ""}])
    bid = db.run("INSERT INTO boards(user_id,title,question,data,created_at,updated_at,domain) VALUES(?,?,?,?,?,?,?)",
                 (u["id"], title[:200], q or None, json.dumps(data, ensure_ascii=False), db.now(), db.now(), u["_cab"]))
    return {"id": bid}


SCEN_SEED_DIR = Path(__file__).parent / "scen_seed"


def _scen_examples(dom="sea"):
    out = []
    for f in sorted(SCEN_SEED_DIR.glob("*.json")):
        try:
            e = json.loads(f.read_text(encoding="utf-8"))
            if e.get("domain", "sea") == dom:
                out.append(e)
        except Exception:
            continue
    return out


@app.get("/api/boards/examples")
def board_examples(u=Depends(cab_user)):
    res = []
    for e in _scen_examples(u["_cab"]):
        cards = e["data"]["cards"]
        res.append({"slug": e["slug"], "title": e["title"], "question": e.get("question"), "about": e.get("about"),
                    "counts": {k: sum(1 for c in cards if c.get("kind") == k) for k in boards.KINDS},
                    "links": len(e["data"]["links"])})
    return res


@app.post("/api/boards/examples/{slug}")
def board_from_example(slug: str, u=Depends(cab_user)):
    e = next((x for x in _scen_examples(u["_cab"]) if x["slug"] == slug), None)
    if not e:
        raise HTTPException(404, "Пример не найден")
    data = json.loads(json.dumps(e["data"]))
    for c in data["cards"]:   # «seed:Название» → номер опубликованной программы библиотеки
        ref = c.get("tool_ref") or ""
        if ref.startswith("seed:"):
            p = db.one("SELECT id FROM programs WHERE title=? AND shared=1 AND domain=? ORDER BY id LIMIT 1", (ref[5:], u["_cab"]))
            c["tool_ref"] = f"u{p['id']}" if p else None
    data = boards.clean_board(data)
    bid = db.run("INSERT INTO boards(user_id,title,question,data,created_at,updated_at,domain) VALUES(?,?,?,?,?,?,?)",
                 (u["id"], e["title"][:200], e.get("question"), json.dumps(data, ensure_ascii=False), db.now(), db.now(), u["_cab"]))
    return {"id": bid}


@app.get("/api/boards/{bid}")
def board_get(bid: int, u=Depends(cab_user)):
    b = own_board(bid, u)
    return {"id": b["id"], "title": b["title"], "question": b["question"], "data": b["data"], "conv_id": b["conv_id"],
            "kinds": boards.KINDS, "relations": boards.RELATIONS, "updated_at": b["updated_at"]}


@app.put("/api/boards/{bid}")
def board_put(bid: int, body: BoardPut, u=Depends(cab_user)):
    own_board(bid, u)
    if body.title is not None and body.title.strip():
        db.run("UPDATE boards SET title=?, updated_at=? WHERE id=?", (body.title.strip()[:200], db.now(), bid))
    if body.data is not None:
        boards.save(bid, boards.clean_board(body.data))
    return {"ok": True}


@app.delete("/api/boards/{bid}")
def board_delete(bid: int, u=Depends(cab_user)):
    b = own_board(bid, u)
    db.run("DELETE FROM boards WHERE id=?", (bid,))
    if b["conv_id"]:
        db.run("DELETE FROM messages WHERE conv_id=?", (b["conv_id"],))
        db.run("DELETE FROM conversations WHERE id=? AND user_id=?", (b["conv_id"], u["id"]))
    return {"ok": True}


@app.post("/api/boards/{bid}/reset-chat")
def board_reset_chat(bid: int, u=Depends(cab_user)):
    own_board(bid, u)
    db.run("UPDATE boards SET conv_id=NULL WHERE id=?", (bid,))
    return {"ok": True}


@app.get("/api/boards/{bid}/canvas")
def board_canvas(bid: int, u=Depends(cab_user)):
    b = own_board(bid, u)
    from urllib.parse import quote
    name = re.sub(r"[^\w .,()-]+", "", b["title"]).strip()[:80] or "board"
    return Response(json.dumps(boards.canvas_export(b["data"]), ensure_ascii=False, indent=1), media_type="application/json",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}.canvas"})


@app.post("/api/boards/import")
async def board_import(file: UploadFile = File(...), u=Depends(cab_user)):
    raw = await file.read(5_000_001)
    if len(raw) > 5_000_000:
        raise HTTPException(413, "Файл больше 5 МБ")
    try:
        data = boards.canvas_import(json.loads(raw.decode("utf-8")))
    except Exception:
        raise HTTPException(400, "Это не файл Obsidian Canvas (.canvas)")
    title = Path(file.filename or "Доска").stem[:200] or "Доска"
    q = next((c["title"] for c in data["cards"] if c["kind"] == "question"), None)
    bid = db.run("INSERT INTO boards(user_id,title,question,data,created_at,updated_at,domain) VALUES(?,?,?,?,?,?,?)",
                 (u["id"], title, q, json.dumps(data, ensure_ascii=False), db.now(), db.now(), u["_cab"]))
    return {"id": bid}


class RegIn(BaseModel):
    cat: str = Field(max_length=20)
    title: str = Field(min_length=3, max_length=300)
    issuer: str | None = Field(default=None, max_length=200)
    ref: str | None = Field(default=None, max_length=200)
    url: str | None = Field(default=None, max_length=600)
    tags: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=4000)
    domain: str = Field(default="sea", max_length=10)


@app.post("/api/admin/regs")
def reg_add(b: RegIn, u=Depends(admin_user)):
    if b.domain not in cabinets.CABS or b.cat not in REG_CATS[b.domain]:
        raise HTTPException(400, "Неизвестный раздел")
    if b.url and not b.url.startswith(("https://", "http://")):
        raise HTTPException(400, "Ссылка должна начинаться с https://")
    rid = db.run("INSERT INTO regs(cat,title,issuer,ref,url,tags,summary,created_at,domain) VALUES(?,?,?,?,?,?,?,?,?)",
                 (b.cat, b.title.strip(), b.issuer, b.ref, b.url, b.tags, b.summary, db.now(), b.domain))
    return {"ok": True, "id": rid}


@app.delete("/api/admin/regs/{rid}")
def reg_del(rid: int, u=Depends(admin_user)):
    db.run("DELETE FROM regs WHERE id=?", (rid,))
    return {"ok": True}


def own_conv(cid, u):
    c = db.one("SELECT * FROM conversations WHERE id=? AND user_id=? AND domain=?", (cid, u["id"], u["_cab"]))
    if not c:
        raise HTTPException(404, "Диалог не найден")
    return c


@app.get("/api/conversations/{cid}")
def conversation(cid: int, u=Depends(cab_user)):
    c = own_conv(cid, u)
    msgs = db.q("SELECT role,content,meta,created_at FROM messages WHERE conv_id=? ORDER BY id", (cid,))
    for m in msgs:
        m["meta"] = json.loads(m["meta"]) if m["meta"] else {}
    return {"id": c["id"], "title": c["title"], "messages": msgs}


class Rename(BaseModel):
    title: str = Field(max_length=200)


@app.put("/api/conversations/{cid}")
def rename(cid: int, r: Rename, u=Depends(cab_user)):
    own_conv(cid, u)
    db.run("UPDATE conversations SET title=? WHERE id=?", (r.title.strip() or "Диалог", cid))
    return {"ok": True}


@app.delete("/api/conversations/{cid}")
def delete_conv(cid: int, u=Depends(cab_user)):
    own_conv(cid, u)
    db.run("DELETE FROM conversations WHERE id=?", (cid,))
    return {"ok": True}


@app.post("/api/upload")
async def upload(file: UploadFile = File(...), u=Depends(cab_user)):
    name = Path(file.filename or "file").name[:150]
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, f"Тип файла {ext} не поддерживается")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(400, "Файл больше 25 МБ")
    mime = file.content_type or ""
    if ext == ".pdf":
        mime = "application/pdf"
    up_dir = Path(db.DATA_DIR) / "uploads"
    up_dir.mkdir(parents=True, exist_ok=True)
    local = up_dir / f"u{u['id']}{ai.cab_tag(u)}_{secrets.token_hex(6)}{ext}"
    local.write_bytes(data)
    fid = ""
    if mime.startswith("image/") or ext == ".pdf":  # картинки и PDF смотрит модель; таблицы считает сервер
        try:
            fid = ai.client().files.create(file=(name, io.BytesIO(data), mime or "application/octet-stream"),
                                           purpose="user_data").id
        except Exception as e:
            local.unlink(missing_ok=True)
            raise HTTPException(502, ai.friendly_error(e))
    uid = db.run("INSERT INTO uploads(user_id,openai_file_id,filename,mime,size,created_at,local_path,domain) VALUES(?,?,?,?,?,?,?,?)",
                 (u["id"], fid, name, mime, len(data), db.now(), str(local), u["_cab"]))
    return {"id": uid, "filename": name, "mime": mime}


@app.get("/api/file/{name}")
def local_file(name: str, u=Depends(cab_user)):
    m = re.fullmatch(r"u(\d+)(r?)_[0-9a-f]{12}_[\w.\- ()]+", name)
    if not m or (int(m.group(1)) != u["id"] and u["role"] != "admin") or (m.group(2) == "r") != (u["_cab"] == "rail"):
        raise HTTPException(404)
    path = Path(db.DATA_DIR) / "files" / name
    if not path.exists():
        raise HTTPException(404)
    from urllib.parse import quote
    pretty = name.split("_", 2)[2]
    inline = path.suffix.lower() in (".png", ".jpg", ".jpeg", ".svg")
    return FileResponse(path, headers={"Content-Disposition": f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quote(pretty)}",
                                       "Cache-Control": "private, max-age=86400"})


class ChatIn(BaseModel):
    conv_id: int | None = None
    text: str = Field(min_length=1, max_length=40000)
    model: str = "sol"
    effort: str = "medium"
    tools: dict = {}
    attachments: list[int] = []
    open_tool_id: int | None = None
    mode: str = "main"
    board_id: int | None = None


def sse(obj):
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


@app.post("/api/chat")
def chat(body: ChatIn, u=Depends(cab_user)):
    board = None
    if body.board_id:
        board = db.one("SELECT id,title,conv_id FROM boards WHERE id=? AND user_id=? AND domain=?", (body.board_id, u["id"], u["_cab"]))
        if not board:
            raise HTTPException(404, "Доска не найдена")
        if not body.conv_id and board["conv_id"]:
            body.conv_id = board["conv_id"]
    if body.conv_id:
        conv = own_conv(body.conv_id, u)
    else:
        mode = body.mode if body.mode in ("legal", "scen") else "main"
        title = ("Доска: " + board["title"])[:120] if board else ai.title_for(body.text)
        cid = db.run("INSERT INTO conversations(user_id,title,model,mode,created_at,updated_at,domain) VALUES(?,?,?,?,?,?,?)",
                     (u["id"], title, body.model, mode, db.now(), db.now(), u["_cab"]))
        conv = own_conv(cid, u)
        if board:
            db.run("UPDATE boards SET conv_id=? WHERE id=?", (cid, board["id"]))
    atts = []
    for aid in body.attachments[:10]:
        a = db.one("SELECT * FROM uploads WHERE id=? AND user_id=? AND domain=?", (aid, u["id"], u["_cab"]))
        if a:
            atts.append(a)
    db.run("INSERT INTO messages(conv_id,role,content,meta,created_at) VALUES(?,?,?,?,?)",
           (conv["id"], "user", body.text, json.dumps({"files": [a["filename"] for a in atts]}, ensure_ascii=False),
            db.now()))

    open_tool = None
    if body.open_tool_id:
        open_tool = db.one("SELECT id,title FROM programs WHERE id=? AND user_id=? AND domain=?", (body.open_tool_id, u["id"], u["_cab"]))

    def gen():
        yield sse({"t": "conv", "id": conv["id"], "title": conv["title"]})
        text, err = "", None
        try:
            for ev in ai.chat_stream(u, conv, body.text, body.model, body.effort, body.tools or {}, atts, open_tool,
                                     mode=conv.get("mode") or "main", board_id=board["id"] if board else None):
                if ev["t"] == "final":
                    meta = {k: ev[k] for k in ("sources", "files", "cost", "model", "tools", "images", "lfiles")}
                    db.run("INSERT INTO messages(conv_id,role,content,meta,created_at) VALUES(?,?,?,?,?)",
                           (conv["id"], "assistant", ev["text"], json.dumps(meta, ensure_ascii=False), db.now()))
                    db.run("UPDATE conversations SET last_response_id=?, model=?, updated_at=? WHERE id=?",
                           (ev["response_id"], body.model, db.now(), conv["id"]))
                    yield sse({"t": "done", **meta, "budget": ai.budget_status(u)})
                    return
                if ev["t"] == "delta":
                    text += ev["v"]
                yield sse(ev)
        except Exception as e:
            err = ai.friendly_error(e)
        if err:
            if text:
                db.run("INSERT INTO messages(conv_id,role,content,meta,created_at) VALUES(?,?,?,?,?)",
                       (conv["id"], "assistant", text, json.dumps({"error": err}, ensure_ascii=False), db.now()))
            yield sse({"t": "error", "v": err})

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/cfile/{container_id}/{file_id}")
def container_file(container_id: str, file_id: str, u=Depends(cab_user)):
    if not re.fullmatch(r"[\w-]{4,100}", container_id) or not re.fullmatch(r"[\w-]{4,100}", file_id):
        raise HTTPException(400)
    row = db.one("SELECT m.meta FROM messages m JOIN conversations c ON c.id=m.conv_id "
                 "WHERE c.user_id=? AND c.domain=? AND m.role='assistant' AND m.meta LIKE ? LIMIT 1", (u["id"], u["_cab"], f"%{file_id}%"))
    if not row:
        raise HTTPException(404)
    name = "file"
    for f in json.loads(row["meta"]).get("files", []):
        if f.get("file_id") == file_id and f.get("container_id") == container_id:
            name = f.get("filename") or name
            break
    else:
        raise HTTPException(404)
    try:
        data = ai.client().containers.files.content.retrieve(file_id, container_id=container_id).read()
    except Exception:
        raise HTTPException(410, "Файл больше недоступен (среда Python закрывается через ~20 минут простоя)")
    from urllib.parse import quote
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(Path(name).name)}"})


@app.get("/api/img/{name}")
def image(name: str, u=Depends(cab_user)):
    m = re.fullmatch(r"u(\d+)(r?)_[0-9a-f]{16}\.png", name)
    if not m or (int(m.group(1)) != u["id"] and u["role"] != "admin") or (m.group(2) == "r") != (u["_cab"] == "rail"):
        raise HTTPException(404)
    path = Path(db.DATA_DIR) / "images" / name
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


# ---------- программы (мастерская) ----------

def builtins(dom):
    return [{"slug": k, "title": v[0], "description": v[1]} for k, v in ai.builtin_meta(dom).items()]


@app.get("/api/programs")
def programs(u=Depends(cab_user)):
    mine = db.q("SELECT id,title,description,shared,updated_at FROM programs WHERE user_id=? AND domain=? ORDER BY updated_at DESC",
                (u["id"], u["_cab"]))
    shared = db.q("SELECT p.id,p.title,p.description,p.updated_at,us.email author FROM programs p JOIN users us "
                  "ON us.id=p.user_id WHERE p.shared=1 AND p.domain=? AND p.user_id<>? ORDER BY p.updated_at DESC LIMIT 200",
                  (u["_cab"], u["id"]))
    return {"builtin": builtins(u["_cab"]), "mine": mine, "shared": shared}


def readable_program(pid, u):
    p = db.one("SELECT * FROM programs WHERE id=? AND domain=?", (pid, u["_cab"]))
    if not p or (p["user_id"] != u["id"] and not p["shared"] and u["role"] != "admin"):
        raise HTTPException(404, "Программа не найдена")
    return p


@app.get("/api/programs/{pid}")
def program(pid: int, u=Depends(cab_user)):
    p = readable_program(pid, u)
    author = db.one("SELECT email FROM users WHERE id=?", (p["user_id"],))
    return {k: p[k] for k in ("id", "title", "description", "html", "shared", "updated_at")} | {
        "own": p["user_id"] == u["id"], "author": author["email"] if author else ""}


class ProgGen(BaseModel):
    prompt: str = Field(min_length=3, max_length=8000)
    program_id: int | None = None
    model: str = "sol"


@app.post("/api/programs/generate")
def program_generate(body: ProgGen, u=Depends(cab_user)):
    base = None
    if body.program_id:
        p = db.one("SELECT * FROM programs WHERE id=? AND user_id=? AND domain=?", (body.program_id, u["id"], u["_cab"]))
        if not p:
            raise HTTPException(404, "Программа не найдена")
        base = p["html"]

    def gen():
        try:
            for ev in ai.program_stream(u, body.prompt, base, body.model):
                if ev["t"] == "final":
                    if body.program_id:
                        workspace.snapshot(body.program_id, base, "до доработки ассистентом")
                        db.run("UPDATE programs SET html=?, updated_at=? WHERE id=?",
                               (ev["html"], db.now(), body.program_id))
                        pid = body.program_id
                    else:
                        pid = db.run("INSERT INTO programs(user_id,title,description,html,created_at,updated_at,domain)"
                                     " VALUES(?,?,?,?,?,?,?)",
                                     (u["id"], ev["title"], body.prompt[:500], ev["html"], db.now(), db.now(), u["_cab"]))
                    yield sse({"t": "done", "id": pid, "title": ev["title"]})
                    return
                yield sse(ev)
        except Exception as e:
            yield sse({"t": "error", "v": ai.friendly_error(e)})

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class ProgUpd(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    shared: bool | None = None
    html: str | None = Field(default=None, max_length=2_000_000)


@app.put("/api/programs/{pid}")
def program_update(pid: int, b: ProgUpd, u=Depends(cab_user)):
    p = db.one("SELECT * FROM programs WHERE id=? AND user_id=? AND domain=?", (pid, u["id"], u["_cab"]))
    if not p:
        raise HTTPException(404)
    if b.html and b.html != p["html"]:
        workspace.snapshot(pid, p["html"], "до правки кода", throttle=300)
    db.run("UPDATE programs SET title=?, description=?, shared=?, html=?, updated_at=? WHERE id=?",
           (b.title or p["title"], b.description if b.description is not None else p["description"],
            int(b.shared) if b.shared is not None else p["shared"], b.html or p["html"], db.now(), pid))
    return {"ok": True}


@app.post("/api/programs/{pid}/copy")
def program_copy(pid: int, u=Depends(cab_user)):
    p = readable_program(pid, u)
    nid = db.run("INSERT INTO programs(user_id,title,description,html,created_at,updated_at,domain) VALUES(?,?,?,?,?,?,?)",
                 (u["id"], p["title"] + " (копия)", p["description"], p["html"], db.now(), db.now(), u["_cab"]))
    return {"id": nid}


@app.delete("/api/programs/{pid}")
def program_delete(pid: int, u=Depends(cab_user)):
    p = db.one("SELECT * FROM programs WHERE id=? AND domain=?", (pid, u["_cab"]))
    if not p or (p["user_id"] != u["id"] and u["role"] != "admin"):
        raise HTTPException(404)
    db.run("DELETE FROM programs WHERE id=?", (pid,))
    db.run("DELETE FROM program_versions WHERE program_id=?", (pid,))
    return {"ok": True}


@app.get("/run/program/{pid}", response_class=HTMLResponse)
def run_program(pid: int, u=Depends(cab_user)):
    return HTMLResponse(workspace.with_sdk(readable_program(pid, u)["html"]))


@app.get("/run/builtin/{slug}", response_class=HTMLResponse)
def run_builtin(slug: str, u=Depends(cab_user)):
    if slug not in {b["slug"] for b in builtins(u["_cab"])}:
        raise HTTPException(404)
    return HTMLResponse(workspace.with_sdk((BUILTIN / f"{slug}.html").read_text(encoding="utf-8")))


workspace.mount(app, cab_user, admin_user, builtins, readable_program)
riskgame.mount(app, cab_user)
ajournal.mount(app, current_user, admin_user)
ajpub.mount(app, current_user, STATIC)        # открытые страницы — только в режиме редакции


# ---------- библиотека опыта ----------

class PostIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=10, max_length=50000)
    tags: str = Field(default="", max_length=300)


@app.get("/api/posts")
def posts(q: str = "", u=Depends(cab_user)):
    if q.strip():
        ids = [r["id"] for r in ai.search_community(q, limit=50, dom=u["_cab"])]
        if not ids:
            return []
        rows = db.q(f"SELECT p.id,p.title,substr(p.body,1,300) excerpt,p.tags,p.created_at,us.name author,p.user_id "
                    f"FROM posts p JOIN users us ON us.id=p.user_id WHERE p.id IN ({','.join('?' * len(ids))})", ids)
        order = {i: n for n, i in enumerate(ids)}
        return sorted(rows, key=lambda r: order[r["id"]])
    return db.q("SELECT p.id,p.title,substr(p.body,1,300) excerpt,p.tags,p.created_at,us.name author,p.user_id "
                "FROM posts p JOIN users us ON us.id=p.user_id WHERE p.domain=? ORDER BY p.created_at DESC LIMIT 100", (u["_cab"],))


@app.get("/api/posts/{pid}")
def post(pid: int, u=Depends(cab_user)):
    p = db.one("SELECT p.*, us.name author FROM posts p JOIN users us ON us.id=p.user_id WHERE p.id=? AND p.domain=?", (pid, u["_cab"]))
    if not p:
        raise HTTPException(404)
    return p


@app.post("/api/posts")
def post_create(b: PostIn, u=Depends(cab_user)):
    pid = db.run("INSERT INTO posts(user_id,title,body,tags,created_at,domain) VALUES(?,?,?,?,?,?)",
                 (u["id"], b.title.strip(), b.body.strip(), b.tags.strip(), db.now(), u["_cab"]))
    return {"id": pid}


@app.delete("/api/posts/{pid}")
def post_delete(pid: int, u=Depends(cab_user)):
    p = db.one("SELECT * FROM posts WHERE id=? AND domain=?", (pid, u["_cab"]))
    if not p or (p["user_id"] != u["id"] and u["role"] != "admin"):
        raise HTTPException(404)
    db.run("DELETE FROM posts WHERE id=?", (pid,))
    return {"ok": True}


# ---------- база методик ----------

@app.get("/api/kb")
def kb(u=Depends(cab_user)):
    return db.q("SELECT id,filename,size,created_at FROM kb_files WHERE domain=? ORDER BY filename", (u["_cab"],))


@app.get("/api/kb/{kid}")
def kb_doc(kid: int, u=Depends(cab_user)):
    k = db.one("SELECT * FROM kb_files WHERE id=? AND domain=?", (kid, u["_cab"]))
    if not k:
        raise HTTPException(404)
    path = Path(k["local_path"] or "")
    if path.suffix.lower() in (".md", ".txt") and path.exists():
        return {"filename": k["filename"], "text": path.read_text(encoding="utf-8", errors="replace")}
    if path.exists():
        return FileResponse(path, filename=k["filename"])
    raise HTTPException(404)


# ---------- администрирование ----------

class SettingsIn(BaseModel):
    openai_key: str | None = Field(default=None, max_length=400)
    user_monthly_limit_usd: float | None = Field(default=None, ge=0, le=10000)
    global_monthly_limit_usd: float | None = Field(default=None, ge=0, le=100000)
    registration_open: bool | None = None
    models: dict | None = None
    aisstream_key: str | None = Field(default=None, max_length=200)
    news_feeds: list | None = None
    news_feeds_rail: list | None = None
    bw_client_id: str | None = Field(default=None, max_length=200)
    bw_secret: str | None = Field(default=None, max_length=300)
    vf_key: str | None = Field(default=None, max_length=200)
    vf_month_limit: int | None = Field(default=None, ge=0, le=10_000_000)
    fleet_default_quota: int | None = Field(default=None, ge=0, le=1000)


@app.get("/api/admin/settings")
def admin_settings(u=Depends(admin_user)):
    enc = db.get_setting("openai_key_enc")
    key = security.decrypt(enc) if enc else None
    return {"openai_key_set": bool(key), "openai_key_tail": key[-4:] if key else None,
            "user_monthly_limit_usd": db.get_setting("user_monthly_limit_usd", 2.0),
            "global_monthly_limit_usd": db.get_setting("global_monthly_limit_usd", 30.0),
            "registration_open": db.get_setting("registration_open", False),
            "models": ai.models(), "tool_prices": ai.tool_prices(),
            "vector_store_id": db.get_setting("vector_store_id"),
            "vector_store_id_rail": db.get_setting("vector_store_id_rail"),
            "spent_month": round(ai.spent(), 4),
            "aisstream_key_set": bool(db.get_setting("aisstream_key_enc")),
            "ais_status": db.get_setting("ais_status"),
            "bw_client_id": db.get_setting("bw_client_id"), "bw_secret_set": bool(db.get_setting("bw_secret_enc")),
            "vf_key_set": bool(db.get_setting("vf_key_enc")), "vf_month_limit": db.get_setting("vf_month_limit", 3000),
            "vf_used": background.vf_used(), "vf_status": db.get_setting("vf_status"), "vf_balance": vf_balance(),
            "fleet_default_quota": db.get_setting("fleet_default_quota", 0),
            "fleet_total": db.one("SELECT COUNT(*) c FROM fleet")["c"],
            "news_feeds": background.feeds("sea"), "news_feeds_rail": background.feeds("rail")}


def vf_balance():
    key = background.vf_key()
    if not key:
        return None
    try:
        import urllib.parse
        r = background._http_json("https://api.vesselfinder.com/status?" + urllib.parse.urlencode({"userkey": key, "format": "json"}), timeout=15)
        r = r[0] if isinstance(r, list) and r else r
        return r if isinstance(r, dict) else None
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:120]}


@app.put("/api/admin/settings")
def admin_settings_put(s: SettingsIn, u=Depends(admin_user)):
    if s.openai_key is not None and s.openai_key.strip():
        db.set_setting("openai_key_enc", security.encrypt(s.openai_key.strip()))
    if s.aisstream_key is not None and s.aisstream_key.strip():
        db.set_setting("aisstream_key_enc", security.encrypt(s.aisstream_key.strip()))
    if s.bw_client_id is not None:
        db.set_setting("bw_client_id", s.bw_client_id.strip() or None)
        background.BW["tok"] = None
    if s.bw_secret is not None and s.bw_secret.strip():
        db.set_setting("bw_secret_enc", security.encrypt(s.bw_secret.strip()))
        background.BW["tok"] = None
    if s.vf_key is not None and s.vf_key.strip():
        db.set_setting("vf_key_enc", security.encrypt(s.vf_key.strip()))
    for k in ("vf_month_limit", "fleet_default_quota"):
        if getattr(s, k) is not None:
            db.set_setting(k, getattr(s, k))
    for key in ("news_feeds", "news_feeds_rail"):
        val = getattr(s, key)
        if val is not None:
            clean = [[str(n)[:80], str(x)[:400]] for n, x in val
                     if isinstance(x, str) and x.startswith(("http://", "https://"))]
            db.set_setting(key, clean)
    for k in ("user_monthly_limit_usd", "global_monthly_limit_usd", "registration_open"):
        v = getattr(s, k)
        if v is not None:
            db.set_setting(k, v)
    if s.models:
        clean = {}
        for key, m in s.models.items():
            if key in ("sol", "astra") and isinstance(m, dict):
                clean[key] = {"id": str(m.get("id", ""))[:80], "label": str(m.get("label", ""))[:120],
                              "in": float(m.get("in", 0)), "cached": float(m.get("cached", 0)),
                              "out": float(m.get("out", 0))}
        if len(clean) == 2:
            db.set_setting("models", clean)
    return {"ok": True}


@app.post("/api/admin/test")
def admin_test(u=Depends(admin_user)):
    try:
        r = ai.client().responses.create(model=ai.models()["sol"]["id"], input="Ответь одним словом: работает?",
                                         reasoning={"effort": "low"}, max_output_tokens=200, store=False)
        ai.record_usage(u["id"], "sol", "test", r.usage.model_dump() if r.usage else {}, [])
        return {"ok": True, "answer": r.output_text}
    except Exception as e:
        return {"ok": False, "error": ai.friendly_error(e)}


@app.get("/api/admin/users")
def admin_users(u=Depends(admin_user)):
    rows = db.q("SELECT id,email AS login,role,disabled,monthly_limit_usd,fleet_quota,cabinets,primary_cab,created_at FROM users ORDER BY id")
    ms = ai.month_start()
    for r in rows:
        r["spent_month"] = round(db.one("SELECT COALESCE(SUM(cost_usd),0) s FROM usage WHERE user_id=? AND ts>=?",
                                        (r["id"], ms))["s"], 4)
    return rows


class UserNew(BaseModel):
    login: str = Field(max_length=32)
    cabinets: list[str] = ["sea"]


@app.post("/api/admin/users")
def admin_user_new(b: UserNew, u=Depends(admin_user)):
    login = b.login.strip().lower()
    if not LOGIN_RE.match(login):
        raise HTTPException(400, "Логин: 3–32 символа — латинские буквы, цифры, точка, дефис, подчёркивание")
    if db.one("SELECT id FROM users WHERE email=?", (login,)):
        raise HTTPException(400, "Такой логин уже занят")
    cabs = [c for c in cabinets.CABS if c in b.cabinets] or ["sea"]
    pw = gen_password()
    db.run("INSERT INTO users(email,name,pw_hash,created_at,cabinets,primary_cab,last_cab) VALUES(?,?,?,?,?,?,?)",
           (login, login, security.hash_password(pw), db.now(), ",".join(cabs), cabs[0], cabs[0]))
    return {"login": login, "password": pw}


@app.get("/api/admin/pending-credentials")
def admin_pending(u=Depends(admin_user)):
    return json.loads(security.decrypt(db.get_setting("pending_credentials") or "") or "[]")


@app.delete("/api/admin/pending-credentials")
def admin_pending_clear(u=Depends(admin_user)):
    db.run("DELETE FROM settings WHERE key='pending_credentials'")
    return {"ok": True}


class UserUpd(BaseModel):
    new_password: str | None = Field(default=None, max_length=200)
    role: str | None = None
    disabled: bool | None = None
    monthly_limit_usd: float | None = Field(default=None, ge=-1, le=10000)
    fleet_quota: int | None = Field(default=None, ge=-1, le=1000)
    new_login: str | None = Field(default=None, max_length=32)
    cabinets: list[str] | None = None


@app.put("/api/admin/users/{uid}")
def admin_user_put(uid: int, b: UserUpd, u=Depends(admin_user)):
    t = db.one("SELECT * FROM users WHERE id=?", (uid,))
    if not t:
        raise HTTPException(404)
    if uid == u["id"] and (b.disabled or (b.role and b.role != "admin")):
        raise HTTPException(400, "Нельзя отключить или понизить себя")
    if b.new_password is not None:
        if len(b.new_password) < 10:
            raise HTTPException(400, "Пароль — не короче 10 символов")
        db.run("UPDATE users SET pw_hash=? WHERE id=?", (security.hash_password(b.new_password), uid))
        db.run("DELETE FROM sessions WHERE user_id=?", (uid,))
    if b.role in ("user", "admin"):
        db.run("UPDATE users SET role=? WHERE id=?", (b.role, uid))
    if b.disabled is not None:
        db.run("UPDATE users SET disabled=? WHERE id=?", (int(b.disabled), uid))
        if b.disabled:
            db.run("DELETE FROM sessions WHERE user_id=?", (uid,))
    if b.monthly_limit_usd is not None:
        db.run("UPDATE users SET monthly_limit_usd=? WHERE id=?",
               (None if b.monthly_limit_usd < 0 else b.monthly_limit_usd, uid))
    if b.fleet_quota is not None:
        db.run("UPDATE users SET fleet_quota=? WHERE id=?", (None if b.fleet_quota < 0 else b.fleet_quota, uid))
    if b.cabinets is not None:
        cabs = [c for c in cabinets.CABS if c in b.cabinets]
        if (t.get("primary_cab") or "sea") not in cabs:
            raise HTTPException(400, "Основной кабинет пользователя должен остаться включённым")
        db.run("UPDATE users SET cabinets=? WHERE id=?", (",".join(cabs), uid))
    if b.new_login is not None:
        nl = b.new_login.strip().lower()
        if not LOGIN_RE.match(nl):
            raise HTTPException(400, "Логин: 3–32 символа, латиница, цифры, точка, дефис, подчёркивание")
        if db.one("SELECT id FROM users WHERE email=? AND id<>?", (nl, uid)):
            raise HTTPException(400, "Такой логин уже занят")
        db.run("UPDATE users SET email=? WHERE id=?", (nl, uid))
    return {"ok": True}


@app.post("/api/admin/kb")
async def admin_kb_upload(file: UploadFile = File(...), domain: str = "sea", u=Depends(admin_user)):
    if domain not in cabinets.CABS:
        raise HTTPException(400, "Неизвестный кабинет")
    name = Path(file.filename or "doc").name[:150]
    if Path(name).suffix.lower() not in (".md", ".txt", ".pdf", ".docx", ".json", ".csv"):
        raise HTTPException(400, "Для базы методик подходят .md, .txt, .pdf, .docx, .json, .csv")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(400, "Файл больше 25 МБ")
    try:
        cl = ai.client()
        vs = ai.vector_store(domain, create=True)
        f = cl.files.create(file=(name, io.BytesIO(data)), purpose="assistants")
        cl.vector_stores.files.create(vector_store_id=vs, file_id=f.id)
    except Exception as e:
        raise HTTPException(502, ai.friendly_error(e))
    KB_DIR.mkdir(parents=True, exist_ok=True)
    path = KB_DIR / f"{secrets.token_hex(6)}_{re.sub(r'[^\w.\- ]', '_', name)}"
    path.write_bytes(data)
    kid = db.run("INSERT INTO kb_files(filename,openai_file_id,local_path,size,created_at,domain) VALUES(?,?,?,?,?,?)",
                 (name, f.id, str(path), len(data), db.now(), domain))
    return {"id": kid}


@app.delete("/api/admin/kb/{kid}")
def admin_kb_delete(kid: int, u=Depends(admin_user)):
    k = db.one("SELECT * FROM kb_files WHERE id=?", (kid,))
    if not k:
        raise HTTPException(404)
    try:
        cl = ai.client()
        vs = db.get_setting(ai.vs_key(k.get("domain") or "sea"))
        if vs and k["openai_file_id"]:
            cl.vector_stores.files.delete(file_id=k["openai_file_id"], vector_store_id=vs)
            cl.files.delete(k["openai_file_id"])
    except Exception:
        pass
    if k["local_path"]:
        Path(k["local_path"]).unlink(missing_ok=True)
    db.run("DELETE FROM kb_files WHERE id=?", (kid,))
    return {"ok": True}


@app.get("/api/admin/usage")
def admin_usage(u=Depends(admin_user)):
    return db.q("SELECT date(ts,'unixepoch') day, model, kind, COUNT(*) n, ROUND(SUM(cost_usd),4) cost "
                "FROM usage WHERE ts>=? GROUP BY day, model, kind ORDER BY day DESC", (ai.month_start(),))


# ---------- карта: морские маршруты и AIS ----------

AVOIDABLE = {"suez", "panama", "babalmandab", "malacca", "ormuz", "gibraltar", "bosporus", "dardanelles",
             "south_africa", "sunda", "chili", "bering"}


class RouteIn(BaseModel):
    origin: list[float] = Field(min_length=2, max_length=2)
    dest: list[float] = Field(min_length=2, max_length=2)
    avoid: list[str] = []
    speed: float = Field(default=15, gt=0, le=40)


@app.post("/api/route")
def sea_route(r: RouteIn, u=Depends(sea_user)):
    import searoute as sr
    for lon, lat in (r.origin, r.dest):
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise HTTPException(400, "Неверные координаты")
    restrictions = ["northwest"] + [a for a in r.avoid if a in AVOIDABLE]
    try:
        route = sr.searoute(r.origin, r.dest, units="naut", restrictions=restrictions)
    except Exception:
        raise HTTPException(422, "Не удалось построить маршрут между этими точками")
    nm = float(route["properties"]["length"])
    return {"coords": route["geometry"]["coordinates"], "nm": round(nm, 1),
            "days": round(nm / (r.speed * 24), 2), "speed": r.speed}


def fleet_quota(u):
    if u.get("fleet_quota") is not None:
        return u["fleet_quota"]
    return 1000 if u["role"] == "admin" else int(db.get_setting("fleet_default_quota", 0))


@app.get("/api/ais/{mmsi}")
def ais_vessel(mmsi: int, u=Depends(sea_user)):
    v = db.one("SELECT * FROM ais WHERE mmsi=?", (mmsi,))
    mine = db.one("SELECT id,interval_h FROM fleet WHERE user_id=? AND mmsi=?", (u["id"], mmsi))
    vp = db.one("SELECT * FROM vf_pos WHERE mmsi=?", (mmsi,)) if mine else None
    if vp and (not v or vp["ts"] > v["ts"]):
        v = {**(v or {}), **vp, "src": "vesselfinder"}
    if not v:
        raise HTTPException(404, "Судно не найдено или давно не выходило на связь")
    since = time.time() - 7 * 86400
    track = db.q("SELECT ts,lat,lon,sog FROM ais_track WHERE mmsi=? AND ts>?", (mmsi, since))
    if mine:
        track += db.q("SELECT ts,lat,lon,sog FROM vf_track WHERE mmsi=? AND ts>?", (mmsi, since))
    track.sort(key=lambda p: p["ts"])
    return {"vessel": v, "track": track, "tracked": mine}


# ---------- мой флот: отслеживание конкретных судов ----------

class FleetIn(BaseModel):
    mmsi: int | None = Field(default=None, ge=100000000, le=999999999)
    imo: int | None = Field(default=None, ge=1000000, le=9999999)
    name: str | None = Field(default=None, max_length=80)
    interval_h: int = Field(default=6, ge=1, le=48)


def imo_ok(n):
    d = [int(c) for c in str(n)]
    return len(d) == 7 and sum(d[i] * (7 - i) for i in range(6)) % 10 == d[6]


@app.get("/api/fleet")
def fleet_list(u=Depends(sea_user)):
    rows = db.q("SELECT id,mmsi,imo,name,interval_h,created_at FROM fleet WHERE user_id=? ORDER BY id", (u["id"],))
    for r in rows:
        a = db.one("SELECT name,shiptype,lat,lon,sog,cog,draught,dest,eta,ts,src FROM ais WHERE mmsi=?", (r["mmsi"],)) if r["mmsi"] else None
        vp = db.one("SELECT name,shiptype,lat,lon,sog,cog,draught,dest,eta,ts FROM vf_pos WHERE mmsi=?", (r["mmsi"],)) if r["mmsi"] else None
        if vp:
            vp["src"] = "vesselfinder"
        r["pos"] = max([x for x in (a, vp) if x], key=lambda x: x["ts"], default=None)
        if r["pos"] and not r["name"]:
            r["name"] = r["pos"]["name"]
    return {"items": rows, "quota": fleet_quota(u), "paid_source": bool(background.vf_key()),
            "free_sources": sorted(background.AIS_SRC.keys())}


@app.post("/api/fleet")
def fleet_add(b: FleetIn, u=Depends(sea_user)):
    if not b.mmsi and not b.imo:
        raise HTTPException(400, "Укажите MMSI (9 цифр) или IMO (7 цифр)")
    if b.imo and not imo_ok(b.imo):
        raise HTTPException(400, "Такого номера IMO не бывает: не сходится контрольная цифра")
    n = db.one("SELECT COUNT(*) c FROM fleet WHERE user_id=?", (u["id"],))["c"]
    if n >= fleet_quota(u):
        raise HTTPException(403, "Лимит судов для отслеживания исчерпан. Расширить его может администратор.")
    mmsi = b.mmsi
    if not mmsi and b.imo:
        hit = db.one("SELECT mmsi FROM ais WHERE imo=? UNION SELECT mmsi FROM vf_pos WHERE imo=? LIMIT 1", (b.imo, b.imo))
        mmsi = hit["mmsi"] if hit else None
    if db.one("SELECT id FROM fleet WHERE user_id=? AND (mmsi=? OR (imo IS NOT NULL AND imo=?))", (u["id"], mmsi or -1, b.imo or -1)):
        raise HTTPException(400, "Это судно уже в вашем флоте")
    name = (b.name or "").strip() or (db.one("SELECT name FROM ais WHERE mmsi=?", (mmsi,)) or {}).get("name") if mmsi else (b.name or "").strip()
    fid = db.run("INSERT INTO fleet(user_id,mmsi,imo,name,interval_h,created_at) VALUES(?,?,?,?,?,?)",
                 (u["id"], mmsi, b.imo, name or None, b.interval_h, db.now()))
    return {"ok": True, "id": fid}


class FleetUpd(BaseModel):
    interval_h: int | None = Field(default=None, ge=1, le=48)
    name: str | None = Field(default=None, max_length=80)


@app.put("/api/fleet/{fid}")
def fleet_upd(fid: int, b: FleetUpd, u=Depends(sea_user)):
    if not db.one("SELECT id FROM fleet WHERE id=? AND user_id=?", (fid, u["id"])):
        raise HTTPException(404)
    if b.interval_h:
        db.run("UPDATE fleet SET interval_h=? WHERE id=?", (b.interval_h, fid))
    if b.name is not None:
        db.run("UPDATE fleet SET name=? WHERE id=?", (b.name.strip() or None, fid))
    return {"ok": True}


@app.delete("/api/fleet/{fid}")
def fleet_del(fid: int, u=Depends(sea_user)):
    db.run("DELETE FROM fleet WHERE id=? AND user_id=?", (fid, u["id"]))
    return {"ok": True}


@app.get("/api/ais")
def ais(u=Depends(sea_user)):
    rows = db.q("SELECT mmsi,name,shiptype,dest,lat,lon,sog,cog,ts,draught,src FROM ais WHERE ts>? ORDER BY ts DESC LIMIT 8000",
                (time.time() - 3 * 3600,))
    return {"enabled": True, "status": db.get_setting("ais_status"),
            "vessels": rows}


# ---------- карта: узлы перевалки ж/д–море (только отображение, общий справочник) ----------

RS_NODES = BASE / "geo" / "rail_sea_nodes.json"


@app.get("/api/map/rail-sea-nodes")
def rail_sea_nodes(u=Depends(cab_user)):
    data = json.loads(RS_NODES.read_text(encoding="utf-8")) if RS_NODES.exists() else {"nodes": []}
    return {"checked": data.get("checked"), "nodes": [n for n in data.get("nodes", []) if n.get("source_url")]}


# ---------- новости ----------

TOPICS_RAIL = {
    "loading": r"погрузк|loading|freight volume|грузооборот|tonnage|volumes",
    "tariff": r"тариф|tariff|прейскурант|индексац|ставк",
    "containers": r"контейнер|container|teu|intermodal|интермодал",
    "east": r"восточн\w* полигон|бам|транссиб|забайкал|дальн\w+ восток|baikal|trans-siberian",
    "border": r"погранперех|пункт пропуска|border crossing|забайкальск|наушки|достык|алашанькоу|гродеково|брест|малашевиче",
    "corridors": r"коридор|corridor|север\w*.юг|north.south|inst?c|middle corridor|транскасп|belt and road",
    "rolling": r"вагон|wagon|railcar|локомотив|locomotive|подвижн|rolling stock",
    "ports": r"порт|port|терминал|terminal|перевалк",
}
TOPICS = {
    "lng": r"lng|спг|liquefied natural gas|regas|fsru|газовоз",
    "tankers": r"tanker|танкер|crude|vlcc|aframax|suezmax|product tanker",
    "containers": r"container|контейнер|teu|liner",
    "dry": r"bulk|capesize|panamax|supramax|сухогруз|зерн|уголь|coal|iron ore",
    "ports": r"port |ports|порт|terminal|терминал|berth",
    "arctic": r"arctic|арктик|northern sea route|смп|севморпут|icebreaker|ледокол|ice-class",
    "regulation": r"imo|sanction|санкци|regulation|eu ets|emission|cii|eexi|price cap",
}


@app.get("/api/news")
def news(q: str = "", topic: str = "", source: str = "", place: str = "", u=Depends(cab_user)):
    dom = u["_cab"]
    topics = TOPICS_RAIL if dom == "rail" else TOPICS
    rows = db.q("SELECT id,source,title,link,summary,published,image FROM news WHERE domain=? ORDER BY published DESC LIMIT 600", (dom,))
    rxs = {k: re.compile(v, re.I) for k, v in topics.items()}
    for r in rows:
        text = r["title"] + " " + (r["summary"] or "")
        r["topic"] = next((k for k, rx in rxs.items() if rx.search(text)), "")
        r["img"] = bool(r.pop("image"))
    if source:
        rows = [r for r in rows if r["source"] == source]
    if topic in topics:
        rx = re.compile(topics[topic], re.I)
        rows = [r for r in rows if rx.search(r["title"] + " " + (r["summary"] or ""))]
    prx = dict(PLACES[dom]).get(place)
    if prx:
        prx = re.compile(prx, re.I)
        rows = [r for r in rows if prx.search(r["title"] + " " + (r["summary"] or ""))]
    if q.strip():
        words = [w.lower() for w in q.split() if w]
        rows = [r for r in rows if all(w in (r["title"] + " " + (r["summary"] or "")).lower() for w in words)]
    sources = sorted({r["source"] for r in db.q("SELECT DISTINCT source FROM news WHERE domain=?", (dom,))})
    return {"items": rows[:150], "sources": sources, "last_fetch": db.get_setting("news_last_fetch")}


# Пульс ленты: что в новостях растёт относительно своей нормы. Считается по заголовкам и анонсам
# за 35 дней: последние 7 дней против среднего за 4 предыдущие недели.
PLACES = {
    "sea": [("Красное море и Суэц", r"суэц|suez|красн\w* мор|red sea|баб.эль.мандеб|bab.el.mandeb|хусит|houthi"),
            ("Ормузский пролив", r"ормуз|hormuz"),
            ("Северный морской путь", r"\bсмп\b|севморпут|северн\w* морск\w* пут|northern sea route|\bnsr\b"),
            ("Босфор и Дарданеллы", r"босфор|bosporus|bosphorus|дарданелл|dardanelles|турецк\w* пролив"),
            ("Панамский канал", r"панамск\w* канал|panama canal"),
            ("Малаккский пролив", r"малакк|malacca")],
    "rail": [("Забайкальск", r"забайкальск|zabaikalsk"), ("Наушки", r"наушки|naushki"),
             ("Достык и Алтынколь", r"достык|dostyk|алтынкол|altynkol"), ("Гродеково", r"гродеково|grodekovo"),
             ("Брест и Малашевичи", r"брест|brest|малашевич|malaszewicze"),
             ("Порты Дальнего Востока", r"ванин|находк|владивосток|vladivostok|nakhodka|vanino|восточн\w* порт")],
}
_pulse_cache = {}


@app.get("/api/news/pulse")
def news_pulse(u=Depends(cab_user)):
    dom = u["_cab"]
    hit = _pulse_cache.get(dom)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    now_ = time.time()
    day0 = now_ - now_ % 86400
    rows = db.q("SELECT title, summary, published FROM news WHERE domain=? AND published>?", (dom, day0 - 34 * 86400))
    texts = [((r["title"] or "") + " " + (r["summary"] or ""), int((day0 - r["published"]) // 86400) + 1) for r in rows]

    def series(rx):
        rx = re.compile(rx, re.I)
        d = [0] * 35
        for t, ago in texts:
            if 0 <= ago < 35 and rx.search(t):
                d[34 - ago] += 1
        week, norm = sum(d[-7:]), sum(d[:28]) / 4
        return {"days": d[-30:], "week": week, "norm": round(norm, 1)}
    topics = TOPICS_RAIL if dom == "rail" else TOPICS
    out = {"topics": [{"key": k, **series(v)} for k, v in topics.items()],
           "places": [{"name": n, **series(v)} for n, v in PLACES[dom]],
           "total": series(r"."), "days": len(rows)}
    _pulse_cache[dom] = (now_, out)
    return out


@app.get("/api/news/img/{nid}")
def news_img(nid: int, u=Depends(cab_user)):
    if not db.one("SELECT id FROM news WHERE id=? AND domain=?", (nid, u["_cab"])):
        raise HTTPException(404, "Картинки нет")
    path = background.news_image_file(nid)
    if not path:
        raise HTTPException(404, "Картинки нет")
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, max-age=604800"})


@app.post("/api/news/digest")
def news_digest(u=Depends(cab_user)):
    dom = u["_cab"]
    day = time.strftime("%Y-%m-%d", time.gmtime())
    key = "news_digest" if dom == "sea" else "news_digest_rail"
    cached = db.get_setting(key)
    if isinstance(cached, dict) and cached.get("day") == day:
        return cached
    items = db.q("SELECT source,title FROM news WHERE domain=? AND published>? ORDER BY published DESC LIMIT 120",
                 (dom, time.time() - 36 * 3600,))
    if not items:
        raise HTTPException(404, "Свежих новостей пока нет — сбор идёт каждые 30 минут")
    try:
        ai.check_budget(u)
        lines = "\n".join(f"- [{i['source']}] {i['title']}" for i in items)
        r = ai.client().responses.create(
            model=ai.models()["sol"]["id"], store=False, reasoning={"effort": "low"}, max_output_tokens=2500,
            input=[{"role": "developer", "content": ai.get_prompt(dom, "digest")},
                   {"role": "user", "content": lines}])
        ai.record_usage(u["id"], "sol", "digest", r.usage.model_dump() if r.usage else {}, [])
    except Exception as e:
        raise HTTPException(502, ai.friendly_error(e))
    out = {"day": day, "text": r.output_text, "count": len(items)}
    db.set_setting(key, out)
    return out


@app.post("/api/admin/news/refresh")
def news_refresh(u=Depends(admin_user)):
    return {"added": background.fetch_news_once()}


# ---------- статика ----------

app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
