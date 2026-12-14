"""Выпуск для читателя: живой текст без протокольных меток, формулы — MathML, рыночный график вместо графа картотеки."""
import json
import time

from app import ajprint, db


def make_issue(body, title="А ты знал, что… [расчёт] CoreWeave может выпустить больше 50 млн акций"):
    cid = db.run("INSERT INTO aj_cases(title,order_text,status,phase,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                 ("CoreWeave", "Сколько акций?", "done", "done", time.time(), time.time()))
    eid = db.run("INSERT INTO aj_evidence(case_id,kind,claim,source_url,created_at) VALUES(?,?,?,?,?)",
                 (cid, "fact", "Отчёт", "https://example.com/10-q", time.time()))
    ser = [[f"2026-{1 + d // 28:02d}-{1 + d % 28:02d}", 100 + d * 0.3 + (25 if d == 150 else 0), 1000] for d in range(300)]
    db.run("INSERT INTO aj_quotes(case_id,symbol,name,why,source,series,stats,fetched_at) VALUES(?,?,?,?,?,?,?,?)",
           (cid, "yahoo:CRWV", "CoreWeave", "", "yahoo", json.dumps(ser),
            json.dumps({"events": [{"date": ser[150][0], "kind": "рост", "move": 0.21, "z": 6.0, "vol_x": None}]}), time.time()))
    iid = db.run("INSERT INTO aj_issues(case_id,title,short,lead,body,sources,published_at) VALUES(?,?,?,?,?,?,?)",
                 (cid, title, "", "Лид [факт] с номером [M1].", body.replace("EID", str(eid)), "[]", time.time()))
    return iid


def test_reader_page_is_human(admin):
    body = ("## Порог в одну акцию\n\n[расчёт] Порог достижим: нужно добавить 43 млн акций [M1]. "
            "[факт] Об этом сказано в отчёте [E" + "EID" + "].\n\n"
            "При \\(P=0\\) требуется \\(B\\ge 4\\,750\\,000\\,000/6\\,999\\,999\\).\n\n"
            "[[график: рынок]]\n\n## Наш прогноз\n\nТекст [прогноз].")
    iid = make_issue(body)
    html = ajprint.render(iid, public=True)
    h1 = html.split("<h1>")[1].split("</h1>")[0]
    assert "расчёт" not in h1 and "[" not in h1                                   # заголовок — без пометок
    assert "[M1]" not in html and "[E" not in html                               # внутренние номера не видны читателю
    assert 'href="https://example.com/10-q">↗</a>' in html                        # улика стала ссылкой
    assert "<math" in html and "\\ge" not in html and "\\(" not in html          # формулы нарисованы, а не напечатаны кодом
    assert "Порог достижим: нужно добавить 43 млн акций <span class=\"lbl l-calc\">расчёт</span>." in html   # пометка — в конце утверждения
    assert "цена за год" in html and html.index("цена за год") < html.index("Наш прогноз")                   # график рынка там, где о нём речь
    assert "ближайшие связи из картотеки" not in html                            # граф картотеки читателю не показываем


def test_math_is_sanitized():
    out = ajprint.math_html(r"\text{<script>alert(1)</script>} a<b")
    assert "<script" not in out
    assert ajprint.math_html(r"\left( x").startswith('<span class="tex">')     # битая формула — текстом, без падения
