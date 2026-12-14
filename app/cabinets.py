"""Кабинеты «Море» и «Ж/д»: строгая изоляция данных на уровне API.

Каждый запрос к данным кабинета проходит через cab_user: активный кабинет берётся из заголовка
X-Cabinet (или параметра ?cab= для iframe, скачиваний и картинок) и обязан быть включён у пользователя.
Дальше все запросы к БД фильтруются по domain = активный кабинет; чужие записи отвечают 404.
"""
from fastapi import Depends, HTTPException, Request

CABS = ("sea", "rail")
CAB_NAMES = {"sea": "Море", "rail": "Ж/д"}


def user_cabs(u):
    got = [c for c in (u.get("cabinets") or "sea").split(",") if c in CABS]
    return got or ["sea"]


def requested_cab(request: Request, u):
    want = request.headers.get("x-cabinet") or request.query_params.get("cab")
    if not want:
        want = u.get("last_cab") if u.get("last_cab") in user_cabs(u) else (u.get("primary_cab") or "sea")
    return want


def make_deps(current_user):
    def cab_user(request: Request, u=Depends(current_user)):
        want = requested_cab(request, u)
        if want not in CABS:
            raise HTTPException(400, "Неизвестный кабинет")
        if want not in user_cabs(u):
            raise HTTPException(403, "Этот кабинет у вас не подключён")
        return {**u, "_cab": want}

    def sea_user(u=Depends(cab_user)):
        if u["_cab"] != "sea":
            raise HTTPException(404, "Нет в этом кабинете")
        return u

    return cab_user, sea_user


# Каждый маршрут приложения обязан быть отнесён к одной из групп — это проверяет тест.
#   account — аккаунт целиком (вход, профиль, настройки кабинетов), данных кабинетов не отдаёт;
#   cabinet — данные активного кабинета, зависимость cab_user;
#   sea     — только морской кабинет, зависимость sea_user;
#   admin   — администрирование обоих кабинетов, зависимость admin_user;
#   public  — без входа.
ROUTE_POLICY = {
    # рабочее пространство: данные без ИИ, версии и шаблоны проектов, состояние, поиск
    "/api/data": "cabinet", "/api/data/table": "cabinet", "/api/data/{did}": "cabinet", "/api/data/{did}/stats": "cabinet",
    "/api/data/{did}/all": "cabinet", "/api/data/{did}/download": "cabinet", "/api/data/run": "cabinet",
    "/api/data/import-file": "cabinet", "/api/tool-state/{tool}": "cabinet", "/api/programs-templates": "cabinet",
    "/api/programs/{pid}/versions": "cabinet", "/api/programs/{pid}/versions/{vid}": "cabinet",
    "/api/programs/{pid}/versions/{vid}/restore": "cabinet", "/api/builtin/{slug}/source": "cabinet",
    "/api/programs-preview": "cabinet", "/run/preview/{tok}": "cabinet", "/api/builtin/{slug}/copy": "cabinet", "/api/search": "cabinet",
    "/api/games": "cabinet", "/api/games/templates": "cabinet", "/api/games/{gid}": "cabinet",
    "/api/games/{gid}/factors": "cabinet", "/api/games/{gid}/factors/{fid}": "cabinet", "/api/games/{gid}/events": "cabinet",
    "/api/games/{gid}/events/{eid}": "cabinet", "/api/games/{gid}/turn": "cabinet", "/api/games/{gid}/members": "cabinet",
    "/api/games/{gid}/members/{uid}": "cabinet", "/api/games/{gid}/replay": "cabinet", "/api/games/{gid}/report": "cabinet",
    "/api/news/pulse": "cabinet",
    # «А ты знал?» — отдельная редакция, общая для всех кабинетов; читают и заказывают все, бюджет и модель — у администратора
    "/api/aj": "account", "/api/aj/cases/{cid}": "account", "/api/aj/issues/{iid}": "account", "/api/aj/notes": "account",
    "/api/aj/notes/{nid}": "account", "/api/aj/tools/{tid}": "account", "/api/aj/file/{name}": "account", "/api/aj/forecasts/{fid}": "account",
    "/api/aj/cases": "account", "/api/aj/cases/{cid}/stop": "account", "/api/aj/cases/{cid}/resume": "account", "/api/aj/settings": "admin", "/api/aj/graph": "account", "/api/aj/graph/node/{nid}": "account", "/api/aj/ontology": "account", "/api/aj/issues/{iid}/read": "account", "/api/aj/issues/{iid}/docx": "account", "/journal/{iid}": "account", "/api/aj/lessons": "account", "/api/aj/ask": "account", "/api/aj/telegram": "admin", "/api/aj/telegram/check": "admin", "/api/aj/telegram/send": "admin", "/api/aj/issues/{iid}/telegram": "admin", "/api/aj/issues/{iid}/rewrite": "admin", "/": "public", "/redaction": "public", "/i/{iid}": "public", "/i/img/{mid}": "public", "/api/aj/cases/{cid}/continue": "account", "/api/aj/series/{sid}": "account", "/api/aj/series/{sid}/propose": "account", "/api/aj/topics/{tid}/start": "account", "/api/aj/topics/{tid}/reject": "account", "/api/aj/ideas": "account", "/api/aj/ideas/{iid}/take": "admin", "/api/aj/ideas/{iid}/drop": "admin", "/api/aj/scout": "admin", "/api/aj/scout/run": "admin", "/api/aj/market/check": "admin", "/api/aj/lessons/draft": "admin", "/api/aj/lessons/{lid}": "admin", "/api/aj/exams": "admin", "/api/aj/exams/{eid}": "account", "/api/admin/pending-credentials": "admin",
    "/api/admin/source": "admin", "/api/admin/source/file": "admin", "/api/admin/prompts": "admin",
    "/api/admin/prompts/{key}": "admin",
    "/api/state": "public", "/api/setup": "public", "/api/register": "public", "/api/login": "public",
    "/api/logout": "public", "/healthz": "public", "/{path:path}": "public",
    "/api/password": "account", "/api/me": "account", "/api/me/cabinets": "account", "/api/me/last-cabinet": "account",
    "/api/docx": "account",
    "/api/conversations": "cabinet", "/api/conversations/{cid}": "cabinet",
    "/api/regs": "cabinet", "/api/regs/template/{tid}": "cabinet", "/api/regs/template/{tid}/docx": "cabinet",
    "/api/boards": "cabinet", "/api/boards/examples": "cabinet", "/api/boards/examples/{slug}": "cabinet",
    "/api/boards/{bid}": "cabinet", "/api/boards/{bid}/reset-chat": "cabinet", "/api/boards/{bid}/canvas": "cabinet",
    "/api/boards/import": "cabinet",
    "/api/upload": "cabinet", "/api/file/{name}": "cabinet", "/api/chat": "cabinet",
    "/api/cfile/{container_id}/{file_id}": "cabinet", "/api/img/{name}": "cabinet",
    "/api/programs": "cabinet", "/api/programs/{pid}": "cabinet", "/api/programs/generate": "cabinet",
    "/api/programs/{pid}/copy": "cabinet", "/run/program/{pid}": "cabinet", "/run/builtin/{slug}": "cabinet",
    "/api/posts": "cabinet", "/api/posts/{pid}": "cabinet", "/api/kb": "cabinet", "/api/kb/{kid}": "cabinet",
    "/api/news": "cabinet", "/api/news/img/{nid}": "cabinet", "/api/news/digest": "cabinet",
    "/api/map/rail-sea-nodes": "cabinet",
    "/api/route": "sea", "/api/ais": "sea", "/api/ais/{mmsi}": "sea", "/api/fleet": "sea", "/api/fleet/{fid}": "sea",
    "/api/admin/regs": "admin", "/api/admin/regs/{rid}": "admin", "/api/admin/settings": "admin", "/api/admin/test": "admin",
    "/api/admin/users": "admin", "/api/admin/users/{uid}": "admin", "/api/admin/kb": "admin", "/api/admin/kb/{kid}": "admin",
    "/api/admin/usage": "admin", "/api/admin/news/refresh": "admin",
}
