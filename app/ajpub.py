"""Открытая редакция «А ты знал?»: сайт для читателей и канал в Telegram.

Тот же код, что у Лоцмана, разворачивается на отдельном сервере в режиме редакции (APP_MODE=journal):
- «/» — открытая главная журнала для читателей: выпуски с заголовком, лидом, фото и надёжностью фактов;
- «/i/{id}» — выпуск в журнальном формате без входа;
- «/redaction» — рабочая часть для редакторов (вход, дела, серии, уроки, админка).
В режиме Лоцмана (по умолчанию) этих открытых страниц нет — журнал виден только после входа.

Telegram: бот публикует выпуск в канал — фото, заголовок, «Коротко», надёжность и ссылку на открытую страницу.
Токен бота вводит администратор в админке редакции; хранится зашифрованным, наружу не отдаётся.
"""
import html
import json
import os
import re
import time
import uuid
from urllib.request import Request, urlopen

from . import db, security

MODE = os.environ.get("APP_MODE", "platform")
PUBLIC = MODE == "journal" or os.environ.get("JOURNAL_PUBLIC") == "1"
TITLE = os.environ.get("JOURNAL_TITLE", "А ты знал?")
E = html.escape


def base_url():
    u = os.environ.get("PUBLIC_URL") or (f"https://{os.environ['DOMAIN']}" if os.environ.get("DOMAIN") else "")
    return u.rstrip("/")


def issue_url(iid):
    b = base_url()
    return f"{b}/i/{iid}" if PUBLIC else f"{b}/journal/{iid}"


def init():
    for col in ("tg_message_id INTEGER", "tg_at REAL"):
        try:
            db.conn().execute(f"ALTER TABLE aj_issues ADD COLUMN {col}")
        except Exception:  # noqa: BLE001
            pass


# ---------- Telegram ----------

def tg_token():
    enc = db.get_setting("aj_tg_token_enc")
    return security.decrypt(enc) if enc else None


def tg_call(method, fields=None, files=None, token=None, timeout=30):
    """Вызов Bot API. files: {"photo": (имя, байты, тип)} — тогда multipart."""
    token = token or tg_token()
    if not token:
        raise ValueError("Не задан токен бота Telegram")
    url = f"https://api.telegram.org/bot{token}/{method}"
    if files:
        b = uuid.uuid4().hex
        body = b""
        for k, v in (fields or {}).items():
            body += f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        for k, (name, data, ctype) in files.items():
            body += f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{name}\"\r\nContent-Type: {ctype}\r\n\r\n".encode() + data + b"\r\n"
        body += f"--{b}--\r\n".encode()
        req = Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    else:
        req = Request(url, data=json.dumps(fields or {}).encode(), headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=timeout) as r:  # noqa: S310 — адрес фиксированный: api.telegram.org
            out = json.loads(r.read().decode())
    except Exception as e:  # noqa: BLE001
        msg = getattr(e, "read", lambda: b"")()
        try:
            out = json.loads(msg.decode()) if msg else {"ok": False, "description": str(e)}
        except ValueError:
            out = {"ok": False, "description": str(e)}
    if not out.get("ok"):
        raise ValueError("Telegram: " + str(out.get("description") or "ошибка")[:200])
    return out.get("result")


def _plain(s):
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", s or "")
    s = re.sub(r"\[(факт|расчёт|расчет|прогноз|версия)\]", "", s, flags=re.I)
    s = re.sub(r"\[\s*[MAQLCEN]\d+(?:\.\d+)?(?:\s*[,;]\s*[MAQLCEN]\d+(?:\.\d+)?)*\s*\]", "", s)   # внутренние номера улик и моделей
    s = re.sub(r"\\[()\[\]]", "", s)
    s = re.sub(r"\s+([,.:;!?…])", r"\1", s)
    return re.sub(r"[*_`#>]", "", re.sub(r"\s+", " ", s)).strip()


def caption(i):
    """Подпись к посту: заголовок, короткая версия Евы (или «Коротко» и лид), надёжность, ссылка. Не длиннее 1024 знаков (предел Telegram для фото)."""
    head = f"<b>{E(_plain(i['title']))}</b>"
    body = _plain(i.get("tg_text") or "") or _plain(i.get("short") or "") or _plain(i.get("lead") or "")
    trust = f"\n\nНадёжность фактов: {i['trust']:.2f}".replace(".", ",") if i.get("trust") is not None else ""
    link = f'\n\n<a href="{E(issue_url(i["id"]))}">Читать выпуск</a>'
    room = 1000 - len(head) - len(trust) - len(link) - 4
    if len(body) > room:
        body = body[:max(0, room - 1)].rsplit(" ", 1)[0] + "…"
    return head + ("\n\n" + E(body) if body else "") + trust + link


def post_issue(iid, force=False):
    """Опубликовать выпуск в канал. Повторно — только с force. Возвращает id сообщения."""
    from . import ajmedia
    i = db.one("SELECT * FROM aj_issues WHERE id=?", (iid,))
    if not i:
        raise ValueError("Выпуск не найден")
    if i.get("tg_message_id") and not force:
        return i["tg_message_id"]
    chat = db.get_setting("aj_tg_chat")
    if not chat:
        raise ValueError("Не задан канал Telegram")
    cap = caption(i)
    photo = next((ajmedia.path(m) for m in ajmedia.issue_media(iid) if ajmedia.path(m)), None)
    if photo:
        res = tg_call("sendPhoto", {"chat_id": chat, "caption": cap, "parse_mode": "HTML"}, {"photo": (photo.name, photo.read_bytes(), "image/jpeg")})
    else:
        res = tg_call("sendMessage", {"chat_id": chat, "text": cap, "parse_mode": "HTML", "link_preview_options": {"is_disabled": False}})
    db.run("UPDATE aj_issues SET tg_message_id=?, tg_at=? WHERE id=?", (res.get("message_id"), time.time(), iid))
    return res.get("message_id")


def refresh_post(iid):
    """Выпуск переписали — обновить подпись уже опубликованного поста, не публикуя второй."""
    i = db.one("SELECT * FROM aj_issues WHERE id=?", (iid,))
    chat = db.get_setting("aj_tg_chat")
    if not (i and i.get("tg_message_id") and chat and tg_token()):
        return False
    cap = caption(i)
    try:
        tg_call("editMessageCaption", {"chat_id": chat, "message_id": i["tg_message_id"], "caption": cap, "parse_mode": "HTML"})
    except ValueError:
        tg_call("editMessageText", {"chat_id": chat, "message_id": i["tg_message_id"], "text": cap, "parse_mode": "HTML"})
    return True


def on_done(iid, log=None, case_id=None):
    """Выпуск полностью готов (с фото): если включена автопубликация — в канал."""
    if not (db.get_setting("aj_tg_auto", False) and db.get_setting("aj_tg_chat") and tg_token()):
        return
    try:
        mid = post_issue(iid)
        if log and case_id:
            log(case_id, "system", "issue", "Выпуск опубликован в Telegram-канале.", {"tg_message_id": mid})
    except ValueError as e:
        if log and case_id:
            log(case_id, "system", "error", f"Не удалось опубликовать в Telegram: {e}")


def tg_status():
    return {"token": bool(db.get_setting("aj_tg_token_enc")), "chat": db.get_setting("aj_tg_chat") or "", "auto": bool(db.get_setting("aj_tg_auto", False)),
            "public": PUBLIC, "base_url": base_url()}


# ---------- открытый сайт ----------

CSS = """
:root{--paper:#FFFFFF;--field:#F7F6F2;--ink:#1D1D1F;--ink2:#5B5B60;--ink3:#8A8A8F;--line:#E6E3DC;--amber:#A87C3F}
*{box-sizing:border-box}body{margin:0;background:var(--field);color:var(--ink);font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Onest,system-ui,sans-serif}
a{color:inherit}.wrap{max-width:1080px;margin:0 auto;padding:0 24px}
header.mast{padding:56px 0 28px;border-bottom:1px solid var(--line)}
.mast h1{margin:0;line-height:0}.mast h1 img{width:min(560px,100%);height:auto}
.mast p{max-width:640px;color:var(--ink2);margin:14px 0 0;font-size:17px}
.mast nav{display:flex;gap:18px;margin-top:18px;font-size:14px}.mast nav a{color:var(--ink2);text-decoration:none}.mast nav a:hover{color:var(--ink)}
.lead{display:grid;grid-template-columns:1.25fr 1fr;gap:32px;padding:40px 0;border-bottom:1px solid var(--line);text-decoration:none}
.lead img,.card img{width:100%;aspect-ratio:3/2;object-fit:cover;border-radius:14px;background:#ECEAE4;display:block}
.lead h2{font:700 clamp(26px,3.4vw,40px)/1.12 Georgia,serif;margin:6px 0 14px}.lead p{color:var(--ink2);margin:0 0 12px}
.meta{font-size:13px;color:var(--ink3);display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.trust{font-size:12px;font-weight:600;padding:1px 8px;border-radius:999px;background:#EEECE6;color:var(--ink2)}
.trust.hi{background:#EAF3EE;color:#2E7D5B}.trust.mid{background:#F7F0E1;color:#9A6A12}.trust.lo{background:#F8E9E5;color:#B4432F}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:28px;padding:36px 0 64px}
.card{text-decoration:none;display:grid;gap:10px}.card h3{font:700 21px/1.22 Georgia,serif;margin:0}.card p{margin:0;color:var(--ink2);font-size:15px}
.empty{padding:64px 0;color:var(--ink2)}
footer{border-top:1px solid var(--line);padding:24px 0 40px;color:var(--ink3);font-size:13px}
footer p{max-width:720px;margin:6px 0}
@media (max-width:760px){.lead{grid-template-columns:1fr}.wrap{padding:0 18px}header.mast{padding-top:36px}}
"""


def _tag(t):
    if t is None:
        return ""
    cls = "hi" if t >= 0.75 else "mid" if t >= 0.45 else "lo"
    return f'<span class="trust {cls}" title="Средняя надёжность фактов: каждый факт сверен с его источником">надёжность {t:.2f}</span>'.replace(".", ",", 1)


def _when(ts):
    import datetime as dt
    d = dt.datetime.fromtimestamp(ts)
    m = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"][d.month - 1]
    return f"{d.day} {m} {d.year}"


def _img(iid):
    from . import ajmedia
    m = next((m for m in ajmedia.issue_media(iid) if ajmedia.path(m)), None)
    return f'<img src="/i/img/{m["id"]}" alt="{E(m.get("caption") or "")}" loading="lazy">' if m else ""


ICONS = ('<link rel="icon" type="image/png" sizes="32x32" href="/static/brand/mark-32.png">'
         '<link rel="icon" type="image/png" sizes="64x64" href="/static/brand/mark-64.png">'
         '<link rel="apple-touch-icon" href="/static/brand/mark-180.png">')


def front():
    rows = db.q("SELECT id, title, short, lead, trust, published_at FROM aj_issues ORDER BY published_at DESC LIMIT 60")
    tg = db.get_setting("aj_tg_chat") or ""
    tg_link = f'<a href="https://t.me/{E(tg.lstrip("@"))}">Канал в Telegram</a>' if tg.startswith("@") else ""
    parts = []
    if rows:
        a = rows[0]
        parts.append(f'<a class="lead" href="/i/{a["id"]}"><div>{_img(a["id"])}</div><div><div class="meta">{_when(a["published_at"])} {_tag(a["trust"])}</div>'
                     f'<h2>{E(_plain(a["title"]))}</h2><p>{E(_plain(a["short"] or a["lead"] or "")[:420])}</p></div></a>')
        cards = "".join(f'<a class="card" href="/i/{r["id"]}">{_img(r["id"])}<div class="meta">{_when(r["published_at"])} {_tag(r["trust"])}</div>'
                        f'<h3>{E(_plain(r["title"]))}</h3><p>{E(_plain(r["short"] or r["lead"] or "")[:220])}</p></a>' for r in rows[1:])
        if cards:
            parts.append(f'<section class="grid">{cards}</section>')
    else:
        parts.append('<p class="empty">Первый выпуск готовится. Редакция расследует — скоро здесь будет текст.</p>')
    return f"""<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(TITLE)} — журнал расследований</title><meta name="description" content="Журнал расследований по открытым данным: каждый факт сверен с источником.">
<meta name="theme-color" content="#F7F6F2">{ICONS}<meta property="og:image" content="{E(base_url())}/static/brand/avatar-1024.png"><style>{CSS}</style></head><body>
<header class="mast"><div class="wrap"><h1><img src="/static/brand/logo.png" alt="{E(TITLE)}" width="560" height="187"></h1>
<p>Журнал расследований по открытым данным. Ева задаёт вопрос, Детектив и Экономист считают модели мира и рынка, Журналист проверяет их реальностью и правом, а каждый факт сверяется с первоисточником.</p>
<nav>{tg_link}<a href="/redaction">Для редакции</a></nav></div></header>
<main class="wrap">{''.join(parts)}</main>
<footer><div class="wrap"><p>Только открытые источники и методики. Компании — в любой глубине, люди — только в публичной роли. Каждое утверждение помечено: факт, расчёт, прогноз или версия, со ссылкой.</p>
<p>Надёжность — средняя оценка сверки фактов выпуска с их источниками: 0 — не подтверждаются, 1 — подтверждаются дословно.</p></div></footer>
</body></html>"""


def mount(app, current_user, static_dir):
    """Открытые страницы — только в режиме редакции."""
    if not PUBLIC:
        return
    from fastapi import HTTPException
    from fastapi.responses import FileResponse, HTMLResponse
    from . import ajmedia, ajprint

    @app.get("/", include_in_schema=False)
    def pub_front():
        return HTMLResponse(front(), headers={"Cache-Control": "public, max-age=60"})

    @app.get("/redaction", include_in_schema=False)
    def pub_redaction():
        page = (static_dir / "index.html").read_text(encoding="utf-8")
        page = re.sub(r"<title>.*?</title>", f"<title>{E(TITLE)} — редакция</title>", page, count=1)
        page = re.sub(r'<link rel="icon"[^>]*>', ICONS, page, count=1)
        return HTMLResponse(page, headers={"Cache-Control": "no-cache"})

    @app.get("/i/{iid}", include_in_schema=False)
    def pub_issue(iid: int):
        page = ajprint.render(iid, public=True)
        if page is None:
            raise HTTPException(404, "Выпуск не найден")
        return HTMLResponse(page, headers={"Cache-Control": "public, max-age=300"})

    @app.get("/i/img/{mid}", include_in_schema=False)
    def pub_img(mid: int):
        m = db.one("SELECT * FROM aj_media WHERE id=? AND issue_id IS NOT NULL", (mid,))
        p = ajmedia.path(m) if m else None
        if not p:
            raise HTTPException(404)
        return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})
