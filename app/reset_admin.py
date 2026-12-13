"""Сброс пароля администратора из консоли сервера: пароль вводится скрыто и никуда не передаётся.

    docker exec -it lotsman-app-1 python -m app.reset_admin

Логин администратора остаётся прежним (его покажет команда), все его входы на других устройствах закрываются.
"""
import getpass
import sys

from . import db, security


def main():
    adm = db.one("SELECT id, email FROM users WHERE role='admin' ORDER BY id LIMIT 1")
    if not adm:
        print("Администратора нет — откройте /redaction и пройдите первичную настройку.")
        return 1
    print(f"Логин администратора: {adm['email']}")
    pw = getpass.getpass("Новый пароль (не короче 10 символов): ")
    if len(pw) < 10:
        print("Слишком короткий пароль — ничего не изменено.")
        return 1
    if getpass.getpass("Ещё раз: ") != pw:
        print("Пароли не совпали — ничего не изменено.")
        return 1
    db.run("UPDATE users SET pw_hash=?, disabled=0 WHERE id=?", (security.hash_password(pw), adm["id"]))
    db.run("DELETE FROM sessions WHERE user_id=?", (adm["id"],))
    print("Пароль изменён. Войдите на /redaction с этим логином и новым паролем.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
