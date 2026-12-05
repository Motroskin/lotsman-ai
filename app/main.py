"""Лоцман — веб-платформа ИИ-помощника морского логиста."""
import io
import json
import os
import re
import secrets
from pathlib import Path

from fastapi import FastAPI, Request, Response, HTTPException, UploadFile, File, Depends
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ai, db, security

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

MAIN_CSP = ("default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; frame-src 'self'; "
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


def public_user(u):
    return {"id": u["id"], "email": u["email"], "name": u["name"], "role": u["role"]}


def set_cookie(resp: Response, token: str):
    resp.set_cookie(security.COOKIE, token, max_age=security.SESSION_DAYS * 86400, httponly=True,
                    secure=os.environ.get("INSECURE_COOKIES") != "1", samesite="lax", path="/")


def client_ip(request: Request):
    return request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0]


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Creds(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)
    name: str = Field(default="", max_length=100)
    token: str = Field(default="", max_length=200)


def _validate_new(c: Creds):
    email = c.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "Неверный e-mail")
    if len(c.password) < 10:
        raise HTTPException(400, "Пароль — не короче 10 символов")
    if not c.name.strip():
        raise HTTPException(400, "Укажите имя")
    if db.one("SELECT id FROM users WHERE email=?", (email,)):
        raise HTTPException(400, "Такой e-mail уже зарегистрирован")
    return email


def admin_exists():
    return db.one("SELECT id FROM users WHERE role='admin'") is not None


@app.get("/api/state")
def state(request: Request):
    u = security.session_user(request.cookies.get(security.COOKIE))
    return {"setup_needed": not admin_exists(), "registration_open": bool(db.get_setting("registration_open", True)),
            "user": public_user(u) if u else None}


@app.post("/api/setup")
def setup(c: Creds, request: Request, response: Response):
    if admin_exists():
        raise HTTPException(400, "Администратор уже создан")
    if not security.login_limiter.allow("setup:" + client_ip(request)):
        raise HTTPException(429, "Слишком много попыток")
    if not SETUP_TOKEN or not secrets.compare_digest(c.token.strip(), SETUP_TOKEN):
        raise HTTPException(403, "Неверный код установки")
    email = _validate_new(c)
    uid = db.run("INSERT INTO users(email,name,pw_hash,role,created_at) VALUES(?,?,?,?,?)",
                 (email, c.name.strip(), security.hash_password(c.password), "admin", db.now()))
    set_cookie(response, security.create_session(uid))
    return {"ok": True}


@app.post("/api/register")
def register(c: Creds, request: Request, response: Response):
    if not admin_exists():
        raise HTTPException(400, "Платформа ещё не настроена")
    if not db.get_setting("registration_open", True):
        raise HTTPException(403, "Регистрация закрыта")
    if not security.register_limiter.allow(client_ip(request)):
        raise HTTPException(429, "Слишком много регистраций с вашего адреса, попробуйте позже")
    email = _validate_new(c)
    uid = db.run("INSERT INTO users(email,name,pw_hash,created_at) VALUES(?,?,?,?)",
                 (email, c.name.strip(), security.hash_password(c.password), db.now()))
    set_cookie(response, security.create_session(uid))
    return {"ok": True}


@app.post("/api/login")
def login(c: Creds, request: Request, response: Response):
    if not security.login_limiter.allow(client_ip(request)):
        raise HTTPException(429, "Слишком много попыток входа, подождите 10 минут")
    u = db.one("SELECT * FROM users WHERE email=?", (c.email.strip().lower(),))
    if not u or u["disabled"] or not security.verify_password(u["pw_hash"], c.password):
        raise HTTPException(401, "Неверный e-mail или пароль")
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
            "kb_ready": bool(db.get_setting("vector_store_id")),
            "ai_ready": bool(db.get_setting("openai_key_enc"))}


# ---------- диалоги ----------

@app.get("/api/conversations")
def conversations(u=Depends(current_user)):
    return db.q("SELECT id,title,model,updated_at FROM conversations WHERE user_id=? ORDER BY updated_at DESC LIMIT 200",
                (u["id"],))


def own_conv(cid, u):
    c = db.one("SELECT * FROM conversations WHERE id=? AND user_id=?", (cid, u["id"]))
    if not c:
        raise HTTPException(404, "Диалог не найден")
    return c


@app.get("/api/conversations/{cid}")
def conversation(cid: int, u=Depends(current_user)):
    c = own_conv(cid, u)
    msgs = db.q("SELECT role,content,meta,created_at FROM messages WHERE conv_id=? ORDER BY id", (cid,))
    for m in msgs:
        m["meta"] = json.loads(m["meta"]) if m["meta"] else {}
    return {"id": c["id"], "title": c["title"], "messages": msgs}


class Rename(BaseModel):
    title: str = Field(max_length=200)


@app.put("/api/conversations/{cid}")
def rename(cid: int, r: Rename, u=Depends(current_user)):
    own_conv(cid, u)
    db.run("UPDATE conversations SET title=? WHERE id=?", (r.title.strip() or "Диалог", cid))
    return {"ok": True}


@app.delete("/api/conversations/{cid}")
def delete_conv(cid: int, u=Depends(current_user)):
    own_conv(cid, u)
    db.run("DELETE FROM conversations WHERE id=?", (cid,))
    return {"ok": True}


@app.post("/api/upload")
async def upload(file: UploadFile = File(...), u=Depends(current_user)):
    name = Path(file.filename or "file").name[:150]
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, f"Тип файла {ext} не поддерживается")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(400, "Файл больше 25 МБ")
    try:
        f = ai.client().files.create(file=(name, io.BytesIO(data), file.content_type or "application/octet-stream"),
                                     purpose="user_data")
    except Exception as e:
        raise HTTPException(502, ai.friendly_error(e))
    mime = file.content_type or ""
    if ext == ".pdf":
        mime = "application/pdf"
    uid = db.run("INSERT INTO uploads(user_id,openai_file_id,filename,mime,size,created_at) VALUES(?,?,?,?,?,?)",
                 (u["id"], f.id, name, mime, len(data), db.now()))
    return {"id": uid, "filename": name, "mime": mime}


class ChatIn(BaseModel):
    conv_id: int | None = None
    text: str = Field(min_length=1, max_length=40000)
    model: str = "sol"
    effort: str = "medium"
    tools: dict = {}
    attachments: list[int] = []


def sse(obj):
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


@app.post("/api/chat")
def chat(body: ChatIn, u=Depends(current_user)):
    if body.conv_id:
        conv = own_conv(body.conv_id, u)
    else:
        cid = db.run("INSERT INTO conversations(user_id,title,model,created_at,updated_at) VALUES(?,?,?,?,?)",
                     (u["id"], ai.title_for(body.text), body.model, db.now(), db.now()))
        conv = own_conv(cid, u)
    atts = []
    for aid in body.attachments[:10]:
        a = db.one("SELECT * FROM uploads WHERE id=? AND user_id=?", (aid, u["id"]))
        if a:
            atts.append(a)
    db.run("INSERT INTO messages(conv_id,role,content,meta,created_at) VALUES(?,?,?,?,?)",
           (conv["id"], "user", body.text, json.dumps({"files": [a["filename"] for a in atts]}, ensure_ascii=False),
            db.now()))

    def gen():
        yield sse({"t": "conv", "id": conv["id"], "title": conv["title"]})
        text, err = "", None
        try:
            for ev in ai.chat_stream(u, conv, body.text, body.model, body.effort, body.tools or {}, atts):
                if ev["t"] == "final":
                    meta = {k: ev[k] for k in ("sources", "files", "cost", "model")}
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
def container_file(container_id: str, file_id: str, u=Depends(current_user)):
    if not re.fullmatch(r"[\w-]{4,100}", container_id) or not re.fullmatch(r"[\w-]{4,100}", file_id):
        raise HTTPException(400)
    row = db.one("SELECT m.meta FROM messages m JOIN conversations c ON c.id=m.conv_id "
                 "WHERE c.user_id=? AND m.role='assistant' AND m.meta LIKE ? LIMIT 1", (u["id"], f"%{file_id}%"))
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


# ---------- программы (мастерская) ----------

BUILTINS = [
    {"slug": "voyage", "title": "Калькулятор рейса и судосуток",
     "description": "Время рейса, оборот судна, судосутки, стоимость рейса и TCE."},
    {"slug": "fleet", "title": "Потребность во флоте",
     "description": "Сколько судов нужно под объём вывоза при заданном обороте и вместимости."},
    {"slug": "scenarios", "title": "Сценарный анализ — «золотое сечение»",
     "description": "Загрузите Excel со сценариями: поле точек, плотность по весам и логнормальная кривая."},
    {"slug": "ice", "title": "Симулятор ледовой проводки",
     "description": "Караваны за ледоколом: ледовые условия, классы судов, очереди и задержки."},
]


@app.get("/api/programs")
def programs(u=Depends(current_user)):
    mine = db.q("SELECT id,title,description,shared,updated_at FROM programs WHERE user_id=? ORDER BY updated_at DESC",
                (u["id"],))
    shared = db.q("SELECT p.id,p.title,p.description,p.updated_at,us.name author FROM programs p JOIN users us "
                  "ON us.id=p.user_id WHERE p.shared=1 AND p.user_id<>? ORDER BY p.updated_at DESC LIMIT 200",
                  (u["id"],))
    return {"builtin": BUILTINS, "mine": mine, "shared": shared}


def readable_program(pid, u):
    p = db.one("SELECT * FROM programs WHERE id=?", (pid,))
    if not p or (p["user_id"] != u["id"] and not p["shared"] and u["role"] != "admin"):
        raise HTTPException(404, "Программа не найдена")
    return p


@app.get("/api/programs/{pid}")
def program(pid: int, u=Depends(current_user)):
    p = readable_program(pid, u)
    return {k: p[k] for k in ("id", "title", "description", "html", "shared")} | {"own": p["user_id"] == u["id"]}


class ProgGen(BaseModel):
    prompt: str = Field(min_length=3, max_length=8000)
    program_id: int | None = None
    model: str = "sol"


@app.post("/api/programs/generate")
def program_generate(body: ProgGen, u=Depends(current_user)):
    base = None
    if body.program_id:
        p = db.one("SELECT * FROM programs WHERE id=? AND user_id=?", (body.program_id, u["id"]))
        if not p:
            raise HTTPException(404, "Программа не найдена")
        base = p["html"]

    def gen():
        try:
            for ev in ai.program_stream(u, body.prompt, base, body.model):
                if ev["t"] == "final":
                    if body.program_id:
                        db.run("UPDATE programs SET html=?, updated_at=? WHERE id=?",
                               (ev["html"], db.now(), body.program_id))
                        pid = body.program_id
                    else:
                        pid = db.run("INSERT INTO programs(user_id,title,description,html,created_at,updated_at)"
                                     " VALUES(?,?,?,?,?,?)",
                                     (u["id"], ev["title"], body.prompt[:500], ev["html"], db.now(), db.now()))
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
def program_update(pid: int, b: ProgUpd, u=Depends(current_user)):
    p = db.one("SELECT * FROM programs WHERE id=? AND user_id=?", (pid, u["id"]))
    if not p:
        raise HTTPException(404)
    db.run("UPDATE programs SET title=?, description=?, shared=?, html=?, updated_at=? WHERE id=?",
           (b.title or p["title"], b.description if b.description is not None else p["description"],
            int(b.shared) if b.shared is not None else p["shared"], b.html or p["html"], db.now(), pid))
    return {"ok": True}


@app.post("/api/programs/{pid}/copy")
def program_copy(pid: int, u=Depends(current_user)):
    p = readable_program(pid, u)
    nid = db.run("INSERT INTO programs(user_id,title,description,html,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                 (u["id"], p["title"] + " (копия)", p["description"], p["html"], db.now(), db.now()))
    return {"id": nid}


@app.delete("/api/programs/{pid}")
def program_delete(pid: int, u=Depends(current_user)):
    p = db.one("SELECT * FROM programs WHERE id=?", (pid,))
    if not p or (p["user_id"] != u["id"] and u["role"] != "admin"):
        raise HTTPException(404)
    db.run("DELETE FROM programs WHERE id=?", (pid,))
    return {"ok": True}


@app.get("/run/program/{pid}", response_class=HTMLResponse)
def run_program(pid: int, request: Request):
    u = current_user(request)
    return HTMLResponse(readable_program(pid, u)["html"])


@app.get("/run/builtin/{slug}", response_class=HTMLResponse)
def run_builtin(slug: str, request: Request):
    current_user(request)
    if slug not in {b["slug"] for b in BUILTINS}:
        raise HTTPException(404)
    return HTMLResponse((BUILTIN / f"{slug}.html").read_text(encoding="utf-8"))


# ---------- библиотека опыта ----------

class PostIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=10, max_length=50000)
    tags: str = Field(default="", max_length=300)


@app.get("/api/posts")
def posts(q: str = "", u=Depends(current_user)):
    if q.strip():
        ids = [r["id"] for r in ai.search_community(q, limit=50)]
        if not ids:
            return []
        rows = db.q(f"SELECT p.id,p.title,substr(p.body,1,300) excerpt,p.tags,p.created_at,us.name author,p.user_id "
                    f"FROM posts p JOIN users us ON us.id=p.user_id WHERE p.id IN ({','.join('?' * len(ids))})", ids)
        order = {i: n for n, i in enumerate(ids)}
        return sorted(rows, key=lambda r: order[r["id"]])
    return db.q("SELECT p.id,p.title,substr(p.body,1,300) excerpt,p.tags,p.created_at,us.name author,p.user_id "
                "FROM posts p JOIN users us ON us.id=p.user_id ORDER BY p.created_at DESC LIMIT 100")


@app.get("/api/posts/{pid}")
def post(pid: int, u=Depends(current_user)):
    p = db.one("SELECT p.*, us.name author FROM posts p JOIN users us ON us.id=p.user_id WHERE p.id=?", (pid,))
    if not p:
        raise HTTPException(404)
    return p


@app.post("/api/posts")
def post_create(b: PostIn, u=Depends(current_user)):
    pid = db.run("INSERT INTO posts(user_id,title,body,tags,created_at) VALUES(?,?,?,?,?)",
                 (u["id"], b.title.strip(), b.body.strip(), b.tags.strip(), db.now()))
    return {"id": pid}


@app.delete("/api/posts/{pid}")
def post_delete(pid: int, u=Depends(current_user)):
    p = db.one("SELECT * FROM posts WHERE id=?", (pid,))
    if not p or (p["user_id"] != u["id"] and u["role"] != "admin"):
        raise HTTPException(404)
    db.run("DELETE FROM posts WHERE id=?", (pid,))
    return {"ok": True}


# ---------- база методик ----------

@app.get("/api/kb")
def kb(u=Depends(current_user)):
    return db.q("SELECT id,filename,size,created_at FROM kb_files ORDER BY filename")


@app.get("/api/kb/{kid}")
def kb_doc(kid: int, u=Depends(current_user)):
    k = db.one("SELECT * FROM kb_files WHERE id=?", (kid,))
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


@app.get("/api/admin/settings")
def admin_settings(u=Depends(admin_user)):
    enc = db.get_setting("openai_key_enc")
    key = security.decrypt(enc) if enc else None
    return {"openai_key_set": bool(key), "openai_key_tail": key[-4:] if key else None,
            "user_monthly_limit_usd": db.get_setting("user_monthly_limit_usd", 2.0),
            "global_monthly_limit_usd": db.get_setting("global_monthly_limit_usd", 30.0),
            "registration_open": db.get_setting("registration_open", True),
            "models": ai.models(), "tool_prices": ai.tool_prices(),
            "vector_store_id": db.get_setting("vector_store_id"),
            "spent_month": round(ai.spent(), 4)}


@app.put("/api/admin/settings")
def admin_settings_put(s: SettingsIn, u=Depends(admin_user)):
    if s.openai_key is not None and s.openai_key.strip():
        db.set_setting("openai_key_enc", security.encrypt(s.openai_key.strip()))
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
    rows = db.q("SELECT id,email,name,role,disabled,monthly_limit_usd,created_at FROM users ORDER BY id")
    ms = ai.month_start()
    for r in rows:
        r["spent_month"] = round(db.one("SELECT COALESCE(SUM(cost_usd),0) s FROM usage WHERE user_id=? AND ts>=?",
                                        (r["id"], ms))["s"], 4)
    return rows


class UserUpd(BaseModel):
    role: str | None = None
    disabled: bool | None = None
    monthly_limit_usd: float | None = Field(default=None, ge=-1, le=10000)


@app.put("/api/admin/users/{uid}")
def admin_user_put(uid: int, b: UserUpd, u=Depends(admin_user)):
    t = db.one("SELECT * FROM users WHERE id=?", (uid,))
    if not t:
        raise HTTPException(404)
    if uid == u["id"] and (b.disabled or (b.role and b.role != "admin")):
        raise HTTPException(400, "Нельзя отключить или понизить себя")
    if b.role in ("user", "admin"):
        db.run("UPDATE users SET role=? WHERE id=?", (b.role, uid))
    if b.disabled is not None:
        db.run("UPDATE users SET disabled=? WHERE id=?", (int(b.disabled), uid))
        if b.disabled:
            db.run("DELETE FROM sessions WHERE user_id=?", (uid,))
    if b.monthly_limit_usd is not None:
        db.run("UPDATE users SET monthly_limit_usd=? WHERE id=?",
               (None if b.monthly_limit_usd < 0 else b.monthly_limit_usd, uid))
    return {"ok": True}


@app.post("/api/admin/kb")
async def admin_kb_upload(file: UploadFile = File(...), u=Depends(admin_user)):
    name = Path(file.filename or "doc").name[:150]
    if Path(name).suffix.lower() not in (".md", ".txt", ".pdf", ".docx", ".json", ".csv"):
        raise HTTPException(400, "Для базы методик подходят .md, .txt, .pdf, .docx, .json, .csv")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(400, "Файл больше 25 МБ")
    try:
        cl = ai.client()
        vs = db.get_setting("vector_store_id")
        if not vs:
            vs = cl.vector_stores.create(name="Lotsman knowledge base").id
            db.set_setting("vector_store_id", vs)
        f = cl.files.create(file=(name, io.BytesIO(data)), purpose="assistants")
        cl.vector_stores.files.create(vector_store_id=vs, file_id=f.id)
    except Exception as e:
        raise HTTPException(502, ai.friendly_error(e))
    KB_DIR.mkdir(parents=True, exist_ok=True)
    path = KB_DIR / f"{secrets.token_hex(6)}_{re.sub(r'[^\w.\- ]', '_', name)}"
    path.write_bytes(data)
    kid = db.run("INSERT INTO kb_files(filename,openai_file_id,local_path,size,created_at) VALUES(?,?,?,?,?)",
                 (name, f.id, str(path), len(data), db.now()))
    return {"id": kid}


@app.delete("/api/admin/kb/{kid}")
def admin_kb_delete(kid: int, u=Depends(admin_user)):
    k = db.one("SELECT * FROM kb_files WHERE id=?", (kid,))
    if not k:
        raise HTTPException(404)
    try:
        cl = ai.client()
        vs = db.get_setting("vector_store_id")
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


# ---------- статика ----------

app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
