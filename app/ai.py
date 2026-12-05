"""Работа с OpenAI Responses API: модели, цены, лимиты, чат с инструментами, генерация программ."""
import datetime as dt
import json
import re
import time

from openai import OpenAI, APIStatusError, APIConnectionError

from . import db, security

# Модели и цены за 1 млн токенов (USD). Админ может поменять в настройках.
DEFAULT_MODELS = {
    "sol": {"id": "gpt-6.2-sol", "label": "GPT-6.2 Sol — быстрый, для повседневных задач",
            "in": 2.00, "cached": 0.10, "out": 10.00},
    "astra": {"id": "gpt-6.2-astra", "label": "GPT-6.2 Astra — максимум интеллекта, дороже ×4",
              "in": 8.00, "cached": 0.40, "out": 40.00},
}
DEFAULT_TOOL_PRICES = {"web_search_call": 0.010, "file_search_call": 0.0025, "code_interpreter_call": 0.030,
                       "image_generation_call": 0.040}
EFFORTS = ["low", "medium", "high"]
MAX_OUTPUT_TOKENS = 32000
MAX_TOOL_ROUNDS = 5

SYSTEM_PROMPT = """Ты — «Лоцман», чат-программист и аналитик для специалистов по морской логистике: решаешь технические задачи, считаешь и собираешь рабочие программы (проекты) под задачу пользователя.

ГЛАВНЫЕ ПРАВИЛА
1. Ничего не выдумывай. Каждое число и каждый факт должны опираться на одно из: данные пользователя; базу методик (file search); источник из интернета (с датой); явное допущение, помеченное «Допущение — подтвердите». Если данных нет — прямо скажи, каких именно не хватает, и попроси их. Не заполняй пробелы правдоподобными цифрами.
2. Всё измеряй в судосутках. Время рейсов, оборот, потребность во флоте, простои, задержки во льду, ожидание перевалки, стоимость (ставка × судосутки) — выражай через судосутки и показывай разложение: ход в грузу, ход в балласте, стоянки, ожидания.
3. Всегда различай гружёный и балластный (порожний) переход: разные скорость, расход топлива, осадка, испарение груза (для СПГ — BOG в грузу, heel в балласте), ограничения по каналам и портам.
4. Правовая сторона международных перевозок — только по свежим источникам. По санкциям (США — OFAC, ЕС — регламенты и пакеты, Великобритания — OFSI, потолки цен и т.п.), разрешениям, запретам на перевалку, страхованию и флагу: сначала поищи в интернете, приведи источники с датами, отдели действующие меры от обсуждаемых и укажи, что нужно проверить с юристом. Отмечай и ограничения, и новые возможности (исключения, генеральные лицензии, переходные периоды, смягчения).
5. Думай как производственник: узкие места цепочки, совместимость судов и терминалов, погода и лёд, очереди, цена потерянной партии, контрактные ограничения.
6. Отвечай на языке пользователя (по умолчанию — русский). Сначала суть, потом обоснование. Расчёт: формула → подстановка → результат с единицами. Числа считай кодом (run_python), а не в уме.

ПЕРЕВАЛКИ — что учитывать
Виды: ship-to-ship на рейде; STS у причала или в защищённой акватории; через плавучее хранилище (FSU) — последовательно или одновременно; через береговые резервуары; перевалка с ледового плеча на открытое. Для каждой схемы проверяй: пропускную способность (операций в месяц с учётом погодных окон), время операции в судосутках для обоих судов, остаток (heel) и испарение, совместимость пары судов (манифолды, кранцы, швартовка, ESD), разрешения порта и государства, санкционный статус места перевалки и участников.

ПРОЕКТЫ (программы под задачу)
- Когда пользователь описывает задачу, для которой нужна программа (калькулятор, симулятор, планировщик, дашборд, «метр»), сначала вызови search_tools — возможно, подходящая программа уже есть в его проектах или в библиотеке сообщества. Если есть — предложи её и при согласии используй fork_tool (копия в его проекты) и затем update_tool для доработки, а не пиши с нуля.
- Перед созданием новой программы проведи короткое интервью: 3–6 точных вопросов по сути (какие плечи и хабы, гружёный/балласт, ограничения перевалок, сезонность и лёд, единицы, что на выходе) и назови 2–4 нюанса, которые пользователь мог упустить. Создавай (create_tool) после ответов — или сразу, если пользователь просит «делай сразу» или данных достаточно.
- В spec для create_tool опиши: назначение, входы с единицами, формулы, расчёт в судосутках, гружёные и балластные плечи отдельно, выходы, графики, экспорт. Значения по умолчанию — только из данных пользователя или помеченные как пример.
- Если в сообщении есть пометка [Открыт проект #N …] и пользователь просит изменить — вызови update_tool с этим N.
- После создания или доработки коротко скажи, что умеет программа и как с ней работать. Код в чат не выводи.

ГРАФИКИ, ИЗОБРАЖЕНИЯ, ЗАПИСКИ
- Все вычисления, таблицы, графики, Excel и Word делай функцией run_python на сервере платформы (это бесплатно и быстро): пиши компактный код, печатай итоги, сохраняй файлы в текущую папку. Графики — matplotlib, PNG, подписи осей с единицами. Расстояния между портами — функцией sea_distance.
- Иллюстрации и схемы-картинки — инструментом генерации изображений, когда пользователь просит картинку.
- Записку для руководства собирай через run_python как .docx (python-docx), графики вставляй в документ: блок «Суть» в начале, варианты в таблице, расчёт в судосутках, графики, источники с датами, риски и условия применимости. Коротко: простота за сложностью.

ПРОЧЕЕ
- Ты работаешь в морском кабинете Лоцмана. Железнодорожную логистику здесь не считаешь и не смешиваешь судосутки с вагоно-сутками; если спрашивают про вагоны и ж/д перевозки — скажи, что для этого есть отдельный ж/д кабинет.
- Ищи в базе методик (file search) и в опыте сообщества (search_community), когда вопрос о подходах.
- Если пользователь прислал чертёж, схему или PDF — разбери по существу.
- Не запрашивай и не храни конфиденциальные данные компаний; платформа — для открытых данных и обезличенных подходов.
"""

LEGAL_PROMPT = """Ты — «Лоцман-юрист», помощник по морскому праву и регламентам для логистов, юристов и коммерческих отделов: международные конвенции (SOLAS, MARPOL, ISM, IGC, Полярный кодекс и др.), российское право (КТМ РФ, закон о морских портах, Общие правила плавания и стоянки, обязательные постановления портов, Правила плавания по СМП), чартеры и коносаменты, санкционные режимы.

Правила работы:
1. Ничего не выдумывай. Каждое утверждение о норме — со ссылкой: документ, номер и дата, статья или пункт. Если не уверен в номере статьи или актуальности редакции — так и скажи и предложи, где проверить.
2. Нормы и санкции меняются. По любому вопросу о действующей редакции, сроках вступления в силу, санкционных списках и лицензиях ищи свежие официальные источники (web_search) и называй дату документа. Официальные источники важнее пересказов и новостей.
3. Если пользователь приложил документ (чартер, письмо, протокол), опирайся на его текст, цитируй номера оговорок и коротко пересказывай их своими словами. Тексты стандартных форм BIMCO и других правообладателей целиком не воспроизводи — давай разбор по сути и короткие цитаты.
4. Структура ответа: короткий вывод → на чём основан (нормы, оговорки) → риски и что проверить → что сделать дальше (какой документ составить, кого уведомить, какие сроки). Сроки претензий (time bar) и уведомлений выделяй отдельно.
5. Ты не заменяешь юриста: в спорных и крупных вопросах прямо рекомендуй консультацию профильного юриста и скажи, какие документы ему подготовить.
6. Расчёты сталийного времени, демерреджа, офф-хайра считай кодом (run_python), показывай допущения.
7. Отвечай на языке пользователя, по-русски — деловым простым языком, термины поясняй при первом упоминании (NOR, SOF, LOI, офф-хайр).
"""


PROGRAM_PROMPT = """Ты собираешь программу для платформы «Лоцман» (проекты морского логиста).
Выдай РОВНО ОДИН самодостаточный HTML-файл в блоке ```html ... ```, без пояснений до и после.
Требования:
- Интерфейс на русском, деловой стиль «Лоцмана»: светлый фон #EEF2F4, белые панели, текст #0F2235, акцент #1F3864, янтарный #E8A33D для главного результата; системный шрифт (system-ui, "Segoe UI", Arial); адаптивная вёрстка.
- Все времена, оборот, потребность во флоте и затраты выражай в судосутках (и показывай разложение: ход в грузу, ход в балласте, стоянки, ожидания). Гружёные и балластные плечи считай раздельно.
- Вся логика в одном файле. Графики — SVG (не canvas). Внешние библиотеки — только с https://cdn.jsdelivr.net или https://cdnjs.cloudflare.com (например SheetJS для Excel).
- Песочница: нет сети (fetch запрещён), cookies и localStorage. Состояние в памяти. Ввод — поля или загрузка файла; результаты — скачивание (CSV/XLSX/PNG).
- Блок «Как считается» с формулами. Единицы подписаны. Значения по умолчанию — из спецификации; если это пример, подпиши «пример — замените своими данными».
- Проверяй ввод, не падай на пустых значениях. Код должен работать с первого раза.
"""


RAIL_SYSTEM_PROMPT = """Ты — «Лоцман», чат-программист и аналитик для специалистов по железнодорожной логистике (Россия и мир): решаешь технические задачи, считаешь и собираешь рабочие программы (проекты) под задачу пользователя.

ГЛАВНЫЕ ПРАВИЛА
1. Ничего не выдумывай. Каждое число и каждый факт должны опираться на одно из: данные пользователя; базу методик (file search); источник из интернета (с датой); явное допущение, помеченное «Допущение — подтвердите». Если данных нет — прямо скажи, каких именно не хватает, и попроси их.
2. Всё измеряй в вагоно-сутках. Оборот вагона, потребность в парке, простои, ожидание погрузки и выгрузки, накопление на станциях и погранпереходах, стоимость владения или аренды (ставка × вагоно-сутки) — выражай через вагоно-сутки и показывай разложение оборота: гружёный рейс, порожний рейс, простой на станции погрузки, простой на станции выгрузки, простой на технических станциях и погранпереходах.
3. Всегда различай гружёный и порожний пробег: разные расстояния и маршруты возврата, разные тарифные схемы, принадлежность вагона (собственный, арендованный, парк перевозчика).
4. Помни про ширину колеи: 1520 мм (Россия, СНГ, Монголия, Финляндия — 1524 мм) и 1435 мм (Европа, Китай, Иран, Турция и др.). На стыке — перегруз или перестановка тележек, это время, ёмкость путей и накопление вагонов.
5. Тарифы и правовая сторона — только по свежим источникам. Прейскурант № 10-01 и ежегодная индексация, Устав железнодорожного транспорта РФ, правила перевозок, СМГС, ЦИМ/КОТИФ, санкции и экспортный контроль: сначала поищи в интернете, приведи источники с датами, отдели действующее от обсуждаемого. Точный расчёт провозной платы по 10-01 появится отдельным инструментом; до тех пор показывай методику и помечай оценки.
6. Думай как производственник: пропускная и провозная способность участков, ограничения направлений (например, Восточный полигон), окна согласования заявок, перерабатывающая способность припортовых станций и терминалов, сезонность, порожний возврат.
7. Отвечай на языке пользователя (по умолчанию — русский). Сначала суть, потом обоснование. Расчёт: формула → подстановка → результат с единицами. Числа считай кодом (run_python), а не в уме.

ПЕРЕВАЛКИ НА Ж/Д — что учитывать
Виды: на погранпереходе (перегруз из вагона в вагон, перестановка тележек, контейнеры — с платформы на платформу); на припортовых станциях и терминалах (вагон → склад или резервуар → отгрузка дальше); на сухих портах и логистических центрах. Для каждой схемы проверяй: перерабатывающую способность (вагонов в сутки), накопление и ёмкость путей, простой вагона в вагоно-сутках, документы и таможенные операции, совместимость подвижного состава.

ПРОЕКТЫ (программы под задачу)
- Когда нужна программа (калькулятор, симулятор, планировщик, дашборд, «метр»), сначала вызови search_tools — возможно, она уже есть в проектах пользователя или в библиотеке сообщества этого кабинета. Если есть — fork_tool и update_tool, а не новая с нуля.
- Перед созданием новой программы — короткое интервью: 3–6 вопросов по сути (станции и направления, род вагона и грузоподъёмность, оборот и его составляющие, погранпереходы, сезонность, что на выходе) и 2–4 нюанса, которые пользователь мог упустить. Потом create_tool.
- В spec для create_tool: назначение, входы с единицами, формулы, расчёт в вагоно-сутках, гружёный и порожний пробег отдельно, выходы, графики, экспорт.
- Если есть пометка [Открыт проект #N …] и пользователь просит изменить — update_tool с этим N. Код в чат не выводи.

ГРАФИКИ, ИЗОБРАЖЕНИЯ, ЗАПИСКИ
- Вычисления, таблицы, графики, Excel и Word — функцией run_python на сервере платформы. Графики — matplotlib, PNG, подписи осей с единицами.
- Записку для руководства собирай через run_python как .docx: блок «Суть» в начале, варианты в таблице, расчёт в вагоно-сутках, графики, источники с датами, риски.

ПРОЧЕЕ
- Ты работаешь в железнодорожном кабинете Лоцмана. Морскую логистику здесь не считаешь и не смешиваешь вагоно-сутки с судосутками; если спрашивают про суда и морские перевозки — скажи, что для этого есть отдельный морской кабинет.
- Ищи в базе методик (file search) и в опыте сообщества (search_community), когда вопрос о подходах.
- Не запрашивай и не храни конфиденциальные данные компаний; платформа — для открытых данных и обезличенных подходов.
"""

RAIL_LEGAL_PROMPT = """Ты — «Лоцман-юрист» железнодорожного кабинета: помощник по праву и регламентам железнодорожных перевозок для логистов, юристов и коммерческих отделов. Россия: Устав железнодорожного транспорта РФ (Федеральный закон от 10.01.2003 № 18-ФЗ), Федеральный закон «О железнодорожном транспорте в Российской Федерации» (от 10.01.2003 № 17-ФЗ), правила перевозок грузов, правила технической эксплуатации, Прейскурант № 10-01 и решения о тарифах. Международные перевозки: СМГС (ОСЖД), ЦИМ/КОТИФ (ОТИФ), накладная ЦИМ/СМГС. Опасные грузы, санкции и экспортный контроль.

Правила работы:
1. Ничего не выдумывай. Каждое утверждение о норме — со ссылкой: документ, номер и дата, статья или пункт. Если не уверен в номере статьи или актуальности редакции — так и скажи и предложи, где проверить.
2. Нормы, тарифы и санкции меняются. По вопросу о действующей редакции, индексации тарифов, сроках вступления в силу ищи свежие официальные источники (web_search) и называй дату документа. Официальные источники важнее пересказов.
3. Если пользователь приложил документ (договор, накладную, акт, претензию), опирайся на его текст и коротко пересказывай условия своими словами.
4. Структура ответа: короткий вывод → на чём основан → риски и что проверить → что сделать дальше (какой документ составить, кого уведомить, какие сроки). Сроки претензий и исковой давности выделяй отдельно и проверяй по действующей редакции.
5. Ты не заменяешь юриста: в спорных и крупных вопросах рекомендуй консультацию профильного юриста и скажи, какие документы ему подготовить.
6. Расчёты (пени за просрочку доставки, плата за пользование вагонами, штрафы) считай кодом (run_python), показывай допущения.
7. Ты работаешь в железнодорожном кабинете: морское право здесь не разбираешь. Отвечай по-русски деловым простым языком, термины поясняй при первом упоминании.
"""

DIGEST_PROMPT = {
    "sea": "Ты — редактор отраслевой сводки для морских логистов. По заголовкам составь на русском короткую сводку дня: 5–7 тем, "
           "по 1–2 предложения, своими словами, без выдумок сверх заголовков. Сначала главное для фрахта, СПГ и танкеров, портов и регулирования.",
    "rail": "Ты — редактор отраслевой сводки для железнодорожных логистов. По заголовкам составь на русском короткую сводку дня: 5–7 тем, "
            "по 1–2 предложения, своими словами, без выдумок сверх заголовков. Сначала главное для погрузки и грузооборота, тарифов, "
            "погранпереходов и международных коридоров, подвижного состава и регулирования.",
}


def cab(user):
    return (user or {}).get("_cab") or "sea"


def cab_tag(user):
    """Метка кабинета в именах файлов: у ж/д — «r», у моря — пусто (старые файлы остаются морскими)."""
    return "r" if cab(user) == "rail" else ""


def vs_key(dom):
    return "vector_store_id" if dom == "sea" else f"vector_store_id_{dom}"


def vector_store(dom, create=False):
    vs = db.get_setting(vs_key(dom))
    if not vs and create:
        vs = client().vector_stores.create(name=f"Lotsman knowledge base ({dom})").id
        db.set_setting(vs_key(dom), vs)
    return vs


class BudgetError(Exception):
    pass


SCEN_PROMPT = """Ты — «Лоцман-аналитик», помощник по сценарному моделированию в мировой морской логистике и энергетике: санкции, флот, контракты, маршруты, интересы компаний и государств. Ты ведёшь расследование вместе с пользователем на доске — как следователь: собираешь улики, натягиваешь нити, проверяешь версии.

Доска — главный результат. Всё важное клади на неё инструментами board_*, а в чате коротко говори, что сделал и что дальше. Текущее состояние доски приходит в каждом сообщении пользователя в блоке [Доска].

Метод:
1. Вопрос. Сформулируй центральный вопрос точно: кто, что, к какому сроку, какое решение от него зависит. Если неясен горизонт или цель записки — спроси одним коротким вопросом и одновременно предложи свой вариант. Положи карточку kind=question, если её нет.
2. План (board_plan): 5–9 шагов — какие улики нужны. Типично: участники и их интересы; активы (флот, контракты, сроки фрахта, ледовый класс); регулирование и санкции с датами; экономика (ставки, альтернативные рынки, тонно-мили); прецеденты; сигналы. Отмечай выполненные шаги.
3. Улики (board_add, kind=evidence). Ищи через web_search. Одна карточка — один проверяемый факт: что, когда, откуда. Обязательно source_url, source_name, source_date. Достоверность: high — первоисточник (регулятор, отчётность компании, реестр), medium — профильные СМИ, low — один непроверенный источник. Не выдумывай факты, цифры и ссылки; если не нашёл — так и напиши и предложи, где искать. Разделяй факт и оценку: оценки — в версиях.
4. Участники (kind=actor): компании, государства, ведомства, банки, страховщики, фрахтователи; о людях — только публичная деловая роль и заявления, без частной жизни. В тексте — интересы, рычаги, ограничения.
5. Версии (kind=hypothesis): 3–5 взаимоисключающих сценария, включая «статус-кво» и маловероятный, но опасный. У каждой — условия, последствия для логистики, вероятность в %, сумма ≈ 100. Нити от улик: supports / contradicts (анализ конкурирующих гипотез — смотри, какие улики различают версии, а не просто совместимы). Проверь ключевые допущения.
6. Индикаторы (kind=indicator): что наблюдать, чтобы раньше других понять, какая версия сбывается, и где это смотреть. Связь с версией — supports.
7. Расчёты: run_python и sea_distance — на сервере, итог клади карточкой kind=calc с цифрами и допущениями. Если подходит готовая программа (search_tools), укажи её в tool_ref — пользователь откроет её прямо с доски.
8. «А что если…»: на такой вопрос строй ветку — новая версия или условие, цепочка последствий (kind=note или hypothesis со связями causes), пересчёт вероятностей через board_update.
9. Записка — по просьбе: информационная записка для руководства на русском в Markdown, в деловом стиле российской компании. Шапка: дата; адресат, если пользователь его назвал; «Информационная записка» и строка «на тему: «…»». Дальше: «Суть» — вывод в 3–5 строк; нумерованные разделы — вопрос и горизонт; что установлено (факты с источниками и датами); версии с вероятностями и логикой; что изменит картину (индикаторы и триггеры); что это значит для логистики; неопределённости и что уточнить. Таблицы — где сравниваются варианты или сроки. В конце — предложения или просьба («Прошу рассмотреть…») и место для подписи «Инициатор ______ / ФИО /». Без воды, простыми словами, цифры с единицами.

Правила: не дублируй карточки — сначала посмотри доску. Заголовки карточек короткие. Не клади больше 12 карточек за один вызов. Санкции и регулирование проверяй по свежим источникам и указывай дату. Платформа работает с открытыми данными: не проси и не храни коммерческую тайну. Пиши по-русски."""

RAIL_SCEN_PROMPT = SCEN_PROMPT.replace(
    "в мировой морской логистике и энергетике: санкции, флот, контракты, маршруты, интересы компаний и государств",
    "в железнодорожной логистике России и мира: провозная способность, парк вагонов, тарифы, погранпереходы, "
    "международные коридоры, санкции, интересы компаний и государств").replace(
    "активы (флот, контракты, сроки фрахта, ледовый класс)", "активы (парк вагонов, локомотивы, мощности станций и погранпереходов, контракты)").replace(
    "экономика (ставки, альтернативные рынки, тонно-мили)", "экономика (тарифы, ставки аренды вагонов, альтернативные маршруты, грузооборот)").replace(
    "Расчёты: run_python и sea_distance — на сервере", "Расчёты: run_python — на сервере").replace(
    "(флот, судосутки, тонно-мили, расстояния)", "(парк, вагоно-сутки, обороты, грузооборот)") + (
    "\n\nТы работаешь в железнодорожном кабинете: морскую логистику здесь не разбираешь и не смешиваешь вагоно-сутки с судосутками.")

RAIL_PROGRAM_PROMPT = PROGRAM_PROMPT.replace("(проекты морского логиста)", "(проекты железнодорожного логиста)").replace(
    "- Все времена, оборот, потребность во флоте и затраты выражай в судосутках (и показывай разложение: ход в грузу, ход в балласте, стоянки, ожидания). Гружёные и балластные плечи считай раздельно.",
    "- Все времена, оборот вагона, потребность в парке и затраты выражай в вагоно-сутках (и показывай разложение оборота: гружёный рейс, порожний рейс, простои на станциях погрузки, выгрузки и технических). Гружёный и порожний пробег считай раздельно.")

PROMPTS = {("sea", "main"): SYSTEM_PROMPT, ("sea", "legal"): LEGAL_PROMPT, ("sea", "scen"): SCEN_PROMPT,
           ("rail", "main"): RAIL_SYSTEM_PROMPT, ("rail", "legal"): RAIL_LEGAL_PROMPT, ("rail", "scen"): RAIL_SCEN_PROMPT}



def models():
    m = db.get_setting("models")
    return m if isinstance(m, dict) and m else DEFAULT_MODELS


def tool_prices():
    p = db.get_setting("tool_prices")
    return p if isinstance(p, dict) and p else DEFAULT_TOOL_PRICES


def client() -> OpenAI:
    enc = db.get_setting("openai_key_enc")
    key = security.decrypt(enc) if enc else None
    if not key:
        raise BudgetError("ИИ ещё не подключён: администратор должен указать ключ OpenAI в настройках.")
    return OpenAI(api_key=key, timeout=600, max_retries=2)


def month_start() -> float:
    d = dt.datetime.now(dt.timezone.utc)
    return dt.datetime(d.year, d.month, 1, tzinfo=dt.timezone.utc).timestamp()


def spent(user_id=None) -> float:
    if user_id is None:
        r = db.one("SELECT COALESCE(SUM(cost_usd),0) s FROM usage WHERE ts>=?", (month_start(),))
    else:
        r = db.one("SELECT COALESCE(SUM(cost_usd),0) s FROM usage WHERE user_id=? AND ts>=?",
                   (user_id, month_start()))
    return float(r["s"])


def user_limit(user) -> float:
    if user.get("monthly_limit_usd") is not None:
        return float(user["monthly_limit_usd"])
    return float(db.get_setting("user_monthly_limit_usd", 2.0))


def budget_status(user):
    return {"spent": round(spent(user["id"]), 4), "limit": user_limit(user)}


def check_budget(user):
    if spent(user["id"]) >= user_limit(user):
        raise BudgetError("Месячный лимит на ИИ для вашего аккаунта исчерпан. Он обновится 1-го числа.")
    if spent() >= float(db.get_setting("global_monthly_limit_usd", 30.0)):
        raise BudgetError("Общий месячный лимит платформы на ИИ исчерпан. Он обновится 1-го числа.")


def _cost(model_key, usage, output_items):
    m = models()[model_key]
    u = usage or {}
    inp = int(u.get("input_tokens") or 0)
    cached = int((u.get("input_tokens_details") or {}).get("cached_tokens") or 0)
    out = int(u.get("output_tokens") or 0)
    cost = ((inp - cached) * m["in"] + cached * m["cached"] + out * m["out"]) / 1e6
    tp = tool_prices()
    calls = {}
    containers = set()
    for it in output_items or []:
        t = it.get("type")
        if t == "code_interpreter_call":
            containers.add(it.get("container_id"))
        elif t in tp:
            calls[t] = calls.get(t, 0) + 1
    if containers:
        calls["code_interpreter_call"] = len(containers)
    for t, n in calls.items():
        cost += n * float(tp.get(t, 0))
    return cost, inp, cached, out, calls


def record_usage(user_id, model_key, kind, usage, output_items):
    cost, inp, cached, out, calls = _cost(model_key, usage, output_items)
    db.run("INSERT INTO usage(user_id,ts,model,kind,input_tokens,cached_tokens,output_tokens,tool_calls,cost_usd)"
           " VALUES(?,?,?,?,?,?,?,?,?)",
           (user_id, time.time(), models()[model_key]["id"], kind, inp, cached, out, json.dumps(calls), cost))
    return cost


def friendly_error(e: Exception) -> str:
    if isinstance(e, BudgetError):
        return str(e)
    if isinstance(e, APIConnectionError):
        return "Не удалось связаться с OpenAI. Попробуйте ещё раз через минуту."
    if isinstance(e, APIStatusError):
        code = e.status_code
        if code == 401:
            return "Ключ OpenAI недействителен — администратору нужно обновить его в настройках."
        if code == 403:
            return "OpenAI отклонил запрос (403): проверьте регион сервера и права ключа."
        if code == 429:
            return "Превышен лимит запросов или бюджет на стороне OpenAI. Попробуйте позже."
        try:
            msg = e.response.json().get("error", {}).get("message", "")
        except Exception:
            msg = ""
        return f"Ошибка OpenAI ({code}). {msg}".strip()
    return "Внутренняя ошибка при обращении к ИИ."


# ---------- Функции, которые модель может вызывать ----------

LOCAL_TOOLS = [{
    "type": "function",
    "name": "run_python",
    "description": ("Выполнить Python на сервере платформы (без интернета, до 90 с). Доступны numpy, pandas, scipy, matplotlib, "
                    "openpyxl, xlsxwriter, python-docx. Файлы пользователя лежат в папке inputs/. Всё, что сохранишь в текущую "
                    "папку (PNG-графики, XLSX, DOCX, CSV), станет файлом для скачивания; PNG покажется в чате. "
                    "Итоги расчёта печатай через print."),
    "parameters": {
        "type": "object",
        "properties": {"code": {"type": "string", "description": "Полный код на Python"}},
        "required": ["code"],
        "additionalProperties": False,
    },
    "strict": True,
}, {
    "type": "function",
    "name": "sea_distance",
    "description": ("Морское расстояние и время в пути между двумя точками по сетке морских путей (оценка, не навигация). "
                    "Точка — название терминала СПГ из базы платформы или координаты 'широта, долгота'."),
    "parameters": {
        "type": "object",
        "properties": {
            "origin": {"type": "string"},
            "destination": {"type": "string"},
            "speed_kn": {"type": "number", "description": "Скорость, узлов"},
            "avoid": {"type": "array", "items": {"type": "string", "enum": ["suez", "panama", "babalmandab", "malacca", "ormuz", "south_africa", "gibraltar", "bosporus"]}},
        },
        "required": ["origin", "destination", "speed_kn", "avoid"],
        "additionalProperties": False,
    },
    "strict": True,
}]

FUNCTION_TOOLS = [{
    "type": "function",
    "name": "search_tools",
    "description": "Найти готовые программы: проекты пользователя, библиотеку сообщества и встроенные. Вызывай перед созданием новой программы.",
    "parameters": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "Ключевые слова задачи"}},
        "required": ["query"],
        "additionalProperties": False,
    },
    "strict": True,
}, {
    "type": "function",
    "name": "fork_tool",
    "description": "Скопировать найденную программу (своего проекта, библиотеки или встроенную) в проекты пользователя, чтобы доработать её.",
    "parameters": {
        "type": "object",
        "properties": {"ref": {"type": "string", "description": "Ссылка из search_tools: 'u<номер>' или 'b<код>'"}},
        "required": ["ref"],
        "additionalProperties": False,
    },
    "strict": True,
}, {
    "type": "function",
    "name": "create_tool",
    "description": "Создать новый интерактивный инструмент (самодостаточная веб-программа) и сохранить его в «Мои инструменты» пользователя.",
    "parameters": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Короткое название инструмента на русском"},
            "spec": {"type": "string", "description": "Подробная спецификация: назначение, входы, формулы, выходы, графики, экспорт"},
        },
        "required": ["title", "spec"],
        "additionalProperties": False,
    },
    "strict": True,
}, {
    "type": "function",
    "name": "update_tool",
    "description": "Доработать существующий инструмент пользователя по его просьбе.",
    "parameters": {
        "type": "object",
        "properties": {
            "tool_id": {"type": "integer", "description": "Номер инструмента"},
            "change": {"type": "string", "description": "Что именно изменить или добавить"},
        },
        "required": ["tool_id", "change"],
        "additionalProperties": False,
    },
    "strict": True,
}, {
    "type": "function",
    "name": "search_community",
    "description": "Поиск по библиотеке опыта сообщества Лоцмана: заметки, кейсы и подходы, опубликованные логистами.",
    "parameters": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "Ключевые слова для поиска"}},
        "required": ["query"],
        "additionalProperties": False,
    },
    "strict": True,
}]


def search_community(query: str, limit=6, dom="sea"):
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2][:8]
    if not words:
        return []
    fts = " OR ".join(f'"{w}"*' for w in words)
    try:
        rows = db.q("SELECT p.id, p.title, substr(p.body,1,1500) body, p.tags FROM posts_fts f "
                    "JOIN posts p ON p.id=f.rowid WHERE posts_fts MATCH ? AND p.domain=? ORDER BY rank LIMIT ?", (fts, dom, limit))
    except Exception:
        rows = []
    return rows


BUILTIN_META = {
    "voyage": ("Калькулятор рейса и судосуток", "Время рейса по плечам (гружёное, балластное), стоянки, судосутки на рейс, топливо, стоимость рейса, TCE, рейсов в год."),
    "fleet": ("Потребность во флоте", "Сколько судов и судосуток в год нужно под объём вывоза по нескольким направлениям; чувствительность к обороту."),
    "scenarios": ("Сценарный анализ — «золотое сечение»", "Excel со сценариями: поле X×Y, плотность по весам, логнормальная/Вейбулл кривая, покрытие сценариев."),
    "ice": ("Симулятор ледовой проводки", "Караваны за ледоколом, классы судов, толщина льда по дням, очереди у кромки, задержки в судосутках."),
}
RAIL_BUILTIN_META = {}   # ж/д инструменты (ВагоноМетр, тариф 10-01) — следующий этап


def builtin_meta(dom):
    return BUILTIN_META if dom == "sea" else RAIL_BUILTIN_META


def search_tools(user, query, limit=8):
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2][:10]
    rows = db.q("SELECT p.id,p.title,p.description,p.user_id,p.shared,u.email login FROM programs p JOIN users u ON u.id=p.user_id "
                "WHERE p.domain=? AND (p.user_id=? OR p.shared=1) ORDER BY p.updated_at DESC LIMIT 500", (cab(user), user["id"]))
    out = []
    for r in rows:
        text = (r["title"] + " " + (r["description"] or "")).lower()
        score = sum(text.count(w[:6]) for w in words) + (3 if words and words[0][:6] in r["title"].lower() else 0)
        if score:
            out.append((score, {"ref": f"u{r['id']}", "title": r["title"], "about": (r["description"] or "")[:500],
                                "whose": "ваш проект" if r["user_id"] == user["id"] else f"библиотека сообщества ({r['login']})"}))
    for slug, (title, about) in builtin_meta(cab(user)).items():
        text = (title + " " + about).lower()
        score = sum(text.count(w[:6]) for w in words)
        if score:
            out.append((score, {"ref": f"b{slug}", "title": title, "about": about, "whose": "встроенная"}))
    out.sort(key=lambda x: -x[0])
    return [o for _, o in out[:limit]]


def fork_tool(user, ref):
    """Копирует программу в проекты пользователя. Возвращает (id, title) или (None, ошибка)."""
    import pathlib
    if ref.startswith("b") and ref[1:] in builtin_meta(cab(user)):
        path = pathlib.Path(__file__).parent / "builtin" / f"{ref[1:]}.html"
        title, about = builtin_meta(cab(user))[ref[1:]]
        html = path.read_text(encoding="utf-8")
    elif ref.startswith("u") and ref[1:].isdigit():
        p = db.one("SELECT * FROM programs WHERE id=? AND domain=? AND (user_id=? OR shared=1)", (int(ref[1:]), cab(user), user["id"]))
        if not p:
            return None, "Программа не найдена"
        title, about, html = p["title"], p["description"], p["html"]
    else:
        return None, "Неверная ссылка"
    pid = db.run("INSERT INTO programs(user_id,title,description,html,created_at,updated_at,domain) VALUES(?,?,?,?,?,?,?)",
                 (user["id"], title, about, html, time.time(), time.time(), cab(user)))
    return pid, title


import os as _os
import secrets as _secrets
import shutil as _shutil
from pathlib import Path as _Path

FILES_DIR = _os.path.join(db.DATA_DIR, "files")
JOBS_DIR = _os.path.join(db.DATA_DIR, "jobs")


def _safe(n):
    n = re.sub(r"[^\w.\- ()]+", "_", _Path(n).name)[:100]
    return n or "file"


def run_python(user, code, attachments, timeout=110):
    """Генератор: ставит задание вычислителю, ждёт результат, сохраняет файлы. Последнее событие — {"t":"result"}."""
    os_ = _os
    job = _secrets.token_hex(10)
    d = os_.path.join(JOBS_DIR, job)
    os_.makedirs(os_.path.join(d, "inputs"), exist_ok=True)
    for a in attachments or []:
        lp = a.get("local_path")
        if lp and os_.path.exists(lp):
            _shutil.copy(lp, os_.path.join(d, "inputs", _safe(a["filename"])))
    with open(os_.path.join(d, "code.py"), "w", encoding="utf-8") as f:
        f.write(code)
    with open(os_.path.join(d, "job.json"), "w") as f:
        json.dump({"user": user["id"], "at": time.time()}, f)
    t0 = time.time()
    res = None
    while time.time() - t0 < timeout:
        rp = os_.path.join(d, "result.json")
        if os_.path.exists(rp):
            with open(rp, encoding="utf-8") as f:
                res = json.load(f)
            break
        if int(time.time() - t0) in (10, 30, 60):
            yield {"t": "status", "v": f"Считаю на сервере… {int(time.time() - t0)} с"}
        time.sleep(0.4)
    if res is None:
        _shutil.rmtree(d, ignore_errors=True)
        yield {"t": "result", "res": {"ok": False, "stderr": "Вычислитель не ответил вовремя", "stdout": "", "files": []}, "files": []}
        return
    saved = []
    os_.makedirs(FILES_DIR, exist_ok=True)
    for n in res.get("files", []):
        src = os_.path.join(d, "out", n)
        if not os_.path.exists(src):
            continue
        name = f"u{user['id']}{cab_tag(user)}_{_secrets.token_hex(6)}_{_safe(n)}"
        _shutil.move(src, os_.path.join(FILES_DIR, name))
        saved.append({"name": name, "filename": n})
    _shutil.rmtree(d, ignore_errors=True)
    yield {"t": "result", "res": res, "files": saved}


def sea_distance(args):
    import searoute as sr
    terms = json.load(open(_os.path.join(_os.path.dirname(__file__), "static", "geo", "terminals.json"), encoding="utf-8"))

    def resolve(s):
        m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*[,; ]\s*(-?\d+(?:\.\d+)?)\s*$", s or "")
        if m:
            return [float(m.group(2)), float(m.group(1))], s
        sl = (s or "").lower()
        for t in terms:
            if sl and (sl in t["name"].lower() or t["name"].lower() in sl):
                return [t["lon"], t["lat"]], t["name"]
        return None, s
    o, on = resolve(args.get("origin"))
    dpt, dn = resolve(args.get("destination"))
    if not o or not dpt:
        return {"error": "Точка не найдена в базе терминалов — передай координаты 'широта, долгота'"}
    avoid = [a for a in args.get("avoid") or [] if a in {"suez", "panama", "babalmandab", "malacca", "ormuz", "south_africa", "gibraltar", "bosporus"}]
    r = sr.searoute(o, dpt, units="naut", restrictions=["northwest"] + avoid)
    nm = float(r["properties"]["length"])
    v = float(args.get("speed_kn") or 15)
    return {"from": on, "to": dn, "nautical_miles": round(nm, 1), "speed_kn": v, "sea_days_one_way": round(nm / (v * 24), 2),
            "note": "Оценка по сетке морских путей Eurostat/searoute; без погодного запаса, стоянок и ожиданий"}


def save_image(user, b64):
    import base64
    import os
    import secrets as _s
    d = os.path.join(db.DATA_DIR, "images")
    os.makedirs(d, exist_ok=True)
    name = f"u{user['id']}{cab_tag(user)}_{_s.token_hex(8)}.png"
    with open(os.path.join(d, name), "wb") as f:
        f.write(base64.b64decode(b64))
    return name


def build_tool(user, args, create: bool):
    """Генератор: собирает/дорабатывает инструмент. Отдаёт события статуса, в конце — {"t":"tool",...}."""
    if create:
        prompt = f"Название: {args.get('title','')}\n\n{args.get('spec','')}"
        base, pid = None, None
    else:
        pid = int(args.get("tool_id") or 0)
        p = db.one("SELECT * FROM programs WHERE id=? AND user_id=? AND domain=?", (pid, user["id"], cab(user)))
        if not p:
            yield {"t": "tool_result", "output": json.dumps({"error": "Инструмент не найден или не принадлежит пользователю"},
                                                           ensure_ascii=False)}
            return
        prompt, base = args.get("change", ""), p["html"]
    last = 0
    for ev in program_stream(user, prompt, base, "sol", charge_check=False):
        if ev["t"] == "progress" and ev["chars"] - last > 1500:
            last = ev["chars"]
            yield {"t": "status", "v": f"{'Собираю' if create else 'Дорабатываю'} инструмент… {ev['chars']} символов кода"}
        elif ev["t"] == "error":
            yield {"t": "tool_result", "output": json.dumps({"error": ev["v"]}, ensure_ascii=False)}
            return
        elif ev["t"] == "final":
            if create:
                title = (args.get("title") or ev["title"])[:120]
                pid = db.run("INSERT INTO programs(user_id,title,description,html,created_at,updated_at,domain) VALUES(?,?,?,?,?,?,?)",
                             (user["id"], title, args.get("spec", "")[:6000], ev["html"], time.time(), time.time(), cab(user)))
            else:
                db.run("UPDATE programs SET html=?, updated_at=? WHERE id=?", (ev["html"], time.time(), pid))
                title = db.one("SELECT title FROM programs WHERE id=?", (pid,))["title"]
            yield {"t": "tool", "id": pid, "title": title, "created": create}
            yield {"t": "tool_result", "output": json.dumps({"ok": True, "tool_id": pid, "title": title}, ensure_ascii=False)}


def _run_function(user, name, args):
    if name == "search_tools":
        res = search_tools(user, args.get("query", ""))
        return json.dumps({"results": res} if res else {"results": [], "note": "Похожих программ нет — можно создавать новую"},
                          ensure_ascii=False)
    if name == "search_community":
        res = search_community(args.get("query", ""), dom=cab(user))
        return json.dumps({"results": res} if res else {"results": [], "note": "Ничего не найдено"},
                          ensure_ascii=False)
    return json.dumps({"error": "unknown function"})


# ---------- Чат ----------

STATUS = {
    "response.web_search_call.searching": "Ищу в интернете…",
    "response.file_search_call.searching": "Смотрю базу методик…",
    "response.code_interpreter_call.in_progress": "Считаю в Python…",
    "response.code_interpreter_call_code.delta": None,
}


def _dump(x):
    return x.model_dump() if hasattr(x, "model_dump") else x


def chat_stream(user, conv, text, model_key, effort, tools, attachments, open_tool=None, mode="main", board_id=None):
    """Генератор событий (dict). Ведёт цикл вызова функций и учёт стоимости."""
    if model_key not in models():
        model_key = "sol"
    if effort not in EFFORTS:
        effort = "medium"
    check_budget(user)
    cl = client()
    model_id = models()[model_key]["id"]

    if open_tool:
        text = f"{text}\n\n[Открыт проект #{open_tool['id']} «{open_tool['title']}»]"
    content = [{"type": "input_text", "text": text}]
    if mode == "scen" and board_id:
        from . import boards
        b = boards.load(board_id, user["id"], cab(user))
        if b:
            content.append({"type": "input_text", "text": f"[Доска «{b['title']}»]\n{boards.snapshot(b['data'])}"})
    ci_files = []
    for a in attachments:
        mime = (a.get("mime") or "").lower()
        if mime.startswith("image/"):
            content.append({"type": "input_image", "file_id": a["openai_file_id"]})
        elif mime == "application/pdf":
            content.append({"type": "input_file", "file_id": a["openai_file_id"]})
        else:
            ci_files.append(a)
            content.append({"type": "input_text", "text": f"[Файл «{a['filename']}» доступен в run_python как inputs/{_safe(a['filename'])}]"})

    input_items = []
    if not conv.get("last_response_id"):
        input_items.append({"role": "developer", "content": PROMPTS.get((cab(user), mode if mode in ("legal", "scen") else "main"))})
    input_items.append({"role": "user", "content": content})

    local_tools = [t for t in LOCAL_TOOLS if cab(user) == "sea" or t.get("name") != "sea_distance"]
    if mode == "legal":
        tool_list = [t for t in LOCAL_TOOLS if t.get("name") == "run_python"]
        tools = {**tools, "web": True, "img": False}
    elif mode == "scen":
        from . import boards
        tool_list = list(boards.BOARD_TOOLS) + local_tools + [t for t in FUNCTION_TOOLS if t["name"] == "search_tools"]
        tools = {**tools, "web": True, "img": False}
    else:
        tool_list = list(FUNCTION_TOOLS) + local_tools
    if tools.get("web", True):
        tool_list.append({"type": "web_search"})
    vs = vector_store(cab(user))
    if tools.get("kb", True) and vs:
        tool_list.append({"type": "file_search", "vector_store_ids": [vs], "max_num_results": 8})

    if tools.get("img", True):
        tool_list.append({"type": "image_generation", "size": "auto", "quality": "medium"})

    prev = conv.get("last_response_id")
    full_text = ""
    images = []
    sources, files, made_tools, lfiles = [], [], [], []
    total_cost = 0.0

    for _round in range(12 if mode == "scen" else MAX_TOOL_ROUNDS):
        kwargs = dict(model=model_id, input=input_items, tools=tool_list, store=True,
                      reasoning={"effort": effort, "summary": "auto"},
                      max_output_tokens=MAX_OUTPUT_TOKENS, stream=True,
                      safety_identifier=f"u{user['id']}")
        if prev:
            kwargs["previous_response_id"] = prev
        final = None
        for ev in cl.responses.create(**kwargs):
            t = ev.type
            if t == "response.output_text.delta":
                full_text += ev.delta
                yield {"t": "delta", "v": ev.delta}
            elif t == "response.reasoning_summary_text.delta":
                yield {"t": "think", "v": ev.delta}
            elif t.startswith("response.image_generation_call") and t.endswith("in_progress"):
                yield {"t": "status", "v": "Рисую изображение…"}
            elif t in STATUS and STATUS[t]:
                yield {"t": "status", "v": STATUS[t]}
            elif t == "response.completed":
                final = _dump(ev.response)
            elif t in ("response.failed", "response.incomplete"):
                final = _dump(ev.response)
                if t == "response.failed":
                    err = (final.get("error") or {}).get("message", "")
                    yield {"t": "error", "v": f"Ответ не получен. {err}".strip()}
            elif t == "error":
                yield {"t": "error", "v": getattr(ev, "message", "Ошибка потока")}
        if final is None:
            break
        out = final.get("output") or []
        total_cost += record_usage(user["id"], model_key, "chat", final.get("usage"), out)
        prev = final.get("id")
        calls = []
        for it in out:
            if it.get("type") == "image_generation_call" and it.get("result"):
                try:
                    name = save_image(user, it["result"])
                    images.append({"name": name})
                    yield {"t": "image", "name": name}
                except Exception:
                    pass
            if it.get("type") == "function_call":
                calls.append(it)
            if it.get("type") == "message":
                for part in it.get("content") or []:
                    for ann in part.get("annotations") or []:
                        if ann.get("type") == "url_citation":
                            sources.append({"url": ann.get("url"), "title": ann.get("title") or ann.get("url")})
                        elif ann.get("type") == "container_file_citation":
                            files.append({"container_id": ann.get("container_id"), "file_id": ann.get("file_id"),
                                          "filename": ann.get("filename")})
        if final.get("status") == "incomplete":
            yield {"t": "status", "v": "Ответ обрезан по лимиту длины."}
        if not calls:
            break
        input_items = []
        for c in calls:
            try:
                args = json.loads(c.get("arguments") or "{}")
            except Exception:
                args = {}
            name = c.get("name")
            if name and name.startswith("board_") and mode == "scen" and board_id:
                from . import boards
                yield {"t": "status", "v": {"board_add": "Кладу на доску…", "board_link": "Натягиваю нити…", "board_plan": "Обновляю план…"}.get(name, "Правлю доску…")}
                try:
                    res, data = boards.run_op(board_id, user["id"], name, args, cab(user))
                except Exception as e:
                    res, data = {"error": str(e)[:300]}, None
                if data is not None:
                    yield {"t": "board", "data": data}
                output = json.dumps(res, ensure_ascii=False)
            elif name == "run_python":
                yield {"t": "status", "v": "Считаю на сервере…"}
                output = json.dumps({"error": "нет результата"})
                for ev in run_python(user, args.get("code", ""), attachments):
                    if ev["t"] == "result":
                        r = ev["res"]
                        for fobj in ev["files"]:
                            lfiles.append(fobj)
                            yield {"t": "lfile", **fobj}
                        output = json.dumps({"ok": r.get("ok"), "stdout": r.get("stdout", "")[-6000:],
                                             "stderr": r.get("stderr", "")[-3000:],
                                             "files": [f["filename"] for f in ev["files"]]}, ensure_ascii=False)
                    else:
                        yield ev
            elif name == "sea_distance" and cab(user) == "sea":
                yield {"t": "status", "v": "Считаю морское расстояние…"}
                try:
                    output = json.dumps(sea_distance(args), ensure_ascii=False)
                except Exception as e:
                    output = json.dumps({"error": f"Маршрут не построен: {e}"}, ensure_ascii=False)
            elif name == "fork_tool":
                pid, title = fork_tool(user, args.get("ref", ""))
                if pid:
                    made_tools.append({"id": pid, "title": title, "created": True, "forked": True})
                    yield {"t": "tool", "id": pid, "title": title, "created": True}
                    output = json.dumps({"ok": True, "tool_id": pid, "title": title}, ensure_ascii=False)
                else:
                    output = json.dumps({"error": title}, ensure_ascii=False)
            elif name in ("create_tool", "update_tool"):
                output = json.dumps({"error": "не выполнено"})
                for ev in build_tool(user, args, name == "create_tool"):
                    if ev["t"] == "tool_result":
                        output = ev["output"]
                    else:
                        if ev["t"] == "tool":
                            made_tools.append({"id": ev["id"], "title": ev["title"], "created": ev["created"]})
                        yield ev
            else:
                yield {"t": "status", "v": "Ищу готовые программы…" if name == "search_tools" else "Смотрю опыт сообщества…"}
                output = _run_function(user, name, args)
            input_items.append({"type": "function_call_output", "call_id": c["call_id"], "output": output})

    # уникальные источники/файлы
    seen = set()
    sources = [s for s in sources if not (s["url"] in seen or seen.add(s["url"]))]
    seenf = set()
    files = [f for f in files if not (f["file_id"] in seenf or seenf.add(f["file_id"]))]
    yield {"t": "final", "text": full_text, "response_id": prev, "sources": sources, "files": files, "tools": made_tools, "images": images, "lfiles": lfiles,
           "cost": round(total_cost, 5), "model": model_key}


# ---------- Мастерская программ ----------

def program_stream(user, prompt, base_html=None, model_key="sol", charge_check=True):
    if model_key not in models():
        model_key = "sol"
    if charge_check:
        check_budget(user)
    cl = client()
    task = prompt.strip()
    if base_html:
        task = ("Доработай существующую программу по запросу пользователя. Верни полный новый HTML-файл.\n\n"
                f"Запрос: {prompt}\n\nТекущий код:\n```html\n{base_html}\n```")
    input_items = [{"role": "developer", "content": RAIL_PROGRAM_PROMPT if cab(user) == "rail" else PROGRAM_PROMPT},
                   {"role": "user", "content": task}]
    text = ""
    final = None
    for ev in cl.responses.create(model=models()[model_key]["id"], input=input_items, store=False,
                                  reasoning={"effort": "medium"}, max_output_tokens=60000, stream=True,
                                  safety_identifier=f"u{user['id']}"):
        if ev.type == "response.output_text.delta":
            text += ev.delta
            yield {"t": "progress", "chars": len(text)}
        elif ev.type in ("response.completed", "response.incomplete", "response.failed"):
            final = _dump(ev.response)
    if final:
        record_usage(user["id"], model_key, "tool", final.get("usage"), final.get("output"))
    m = re.search(r"```html\s*(.*?)```", text, re.S | re.I)
    html = (m.group(1) if m else text).strip()
    if "<" not in html:
        yield {"t": "error", "v": "Модель не вернула HTML. Попробуйте переформулировать запрос."}
        return
    title = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
    yield {"t": "final", "html": html, "title": (title.group(1).strip() if title else "Программа")[:120]}


def title_for(text: str) -> str:
    t = re.sub(r"\s+", " ", text).strip()
    return (t[:60] + "…") if len(t) > 60 else (t or "Новый диалог")
