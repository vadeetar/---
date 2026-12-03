"""Локальный учебный сервис для ведения подбора персонала."""
import argparse
from contextlib import closing
from datetime import date
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import secrets
import sqlite3
import unicodedata
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser

ROOT = Path(__file__).resolve().parent
STAGES = {
    'new': 'Новый', 'screen': 'Скрининг', 'interview': 'Интервью',
    'offer': 'Оффер', 'hired': 'Нанят', 'rejected': 'Отказ',
}
TOKEN = secrets.token_urlsafe(24)


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


def application(db, vacancy, candidate):
    if db.execute('SELECT 1 FROM archived_vacancies WHERE vacancy = ?', (vacancy,)).fetchone():
        raise ValueError('Выберите открытую вакансию.')
    row = db.execute('INSERT INTO applications(vacancy, candidate) VALUES (?, ?)',
                     (vacancy, candidate))
    db.execute('INSERT INTO history(application, stage) VALUES (?, ?)',
               (row.lastrowid, 'new'))


def initialize(path, demo, showcase=False):
    with closing(connect(path)) as db, db:
        db.executescript((ROOT / 'schema.sql').read_text(encoding='utf-8'))
        if demo:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM settings WHERE key = ?', ('demo',)).fetchone():
                vacancy = db.execute('INSERT INTO vacancies(title, skills) VALUES (?, ?)',
                                     ('Python-разработчик', 'python, sql, git')).lastrowid
                for name, email, skills in [
                    ('Анна Орлова', 'anna@example.test', 'python, sql, git'),
                    ('Илья Волков', 'ilya@example.test', 'python, git'),
                ]:
                    candidate = db.execute(
                        'INSERT INTO candidates(name, email, skills) VALUES (?, ?, ?)',
                        (name, email, skills)).lastrowid
                    application(db, vacancy, candidate)
                db.execute('INSERT INTO settings VALUES (?)', ('demo',))
            if showcase and not db.execute('SELECT 1 FROM settings WHERE key = ?',
                                           ('showcase',)).fetchone():
                add_showcase(db)


def add_showcase(db):
    """Дополняет контрольный набор вымышленными записями для показа воронки."""
    vacancies = [
        ('UX/UI-дизайнер', 'figma, прототипирование, дизайн-системы'),
        ('Аналитик данных', 'sql, python, power bi'),
        ('QA-инженер', 'postman, sql, тест-дизайн'),
        ('Менеджер продукта', 'исследования, аналитика, roadmap'),
    ]
    people = [
        ('Софья Лебедева', 'sofia.showcase@example.test', 'figma, прототипирование', 'interview'),
        ('Максим Соколов', 'maxim.showcase@example.test', 'sql, python, power bi', 'offer'),
        ('Полина Кузнецова', 'polina.showcase@example.test', 'postman, тест-дизайн', 'screen'),
    ]
    vacancy_ids = [db.execute('INSERT INTO vacancies(title, skills) VALUES (?, ?)', item).lastrowid
                   for item in vacancies]
    for vacancy, (name, email, skills, stage) in zip(vacancy_ids, people):
        # Совпадение уникального адреса не должно менять карточку пользователя.
        suffix = 1
        while db.execute('SELECT 1 FROM candidates WHERE email = ?', (email,)).fetchone():
            suffix += 1
            email = f'{email.split("@")[0].split("+")[0]}+{suffix}@example.test'
        candidate = db.execute('INSERT INTO candidates(name, email, skills) VALUES (?, ?, ?)',
                               (name, email, skills)).lastrowid
        application(db, vacancy, candidate)
        key = db.execute('SELECT id FROM applications WHERE vacancy = ? AND candidate = ?',
                         (vacancy, candidate)).fetchone()[0]
        save(db, '/stage', {'id': str(key), 'stage': stage})
    db.execute('INSERT INTO settings VALUES (?)', ('showcase',))


def skills_of(value):
    normalized = unicodedata.normalize('NFKC', value).casefold()
    return list(dict.fromkeys(' '.join(part.split()) for part in normalized.split(',')
                              if part.strip()))


def match(required, candidate):
    required = skills_of(required)
    known = set(skills_of(candidate))
    found = [skill for skill in required if skill in known]
    missing = [skill for skill in required if skill not in known]
    return round(100 * len(found) / len(required)), found, missing


def options(items, current=''):
    return ''.join(f'<option value="{escape(str(key))}"'
                   f'{" selected" if str(key) == current else ""}>{escape(label)}</option>'
                   for key, label in items)


def form(action, content, button):
    return (f'<form method="post" action="/{action}">'
            f'<input type="hidden" name="token" value="{TOKEN}">{content}'
            f'<button>{button}</button></form>')


def field(name, label, limit, kind='text', value=''):
    return (f'<label>{label}<input name="{name}" type="{kind}" '
            f'value="{escape(value)}" maxlength="{limit}" required></label>')


def dashboard(db, vacancy='', stage='', error='', view='', search='', archive=False):
    vacancies = db.execute('SELECT v.*, av.vacancy IS NOT NULL AS archived FROM vacancies v '
                           'LEFT JOIN archived_vacancies av ON av.vacancy = v.id '
                           'ORDER BY v.title, v.id').fetchall()
    candidates = db.execute('SELECT * FROM candidates ORDER BY name, id').fetchall()
    open_vacancies = [(r['id'], r['title']) for r in vacancies if not r['archived']]
    vacancy_options = [(r['id'], r['title']) for r in vacancies if bool(r['archived']) == archive]
    candidate_options = [(r['id'], f"{r['name']} ({r['email']})") for r in candidates]
    query = """
        SELECT a.id, a.stage, a.candidate, v.title, v.skills AS required, c.name, c.email, c.skills
        FROM applications a JOIN vacancies v ON a.vacancy = v.id
        JOIN candidates c ON a.candidate = c.id
        LEFT JOIN archived_vacancies av ON av.vacancy = v.id
        WHERE (? = '' OR v.id = ?) AND (? = '' OR a.stage = ?)
        AND (av.vacancy IS NOT NULL) = ?
        ORDER BY a.id DESC
    """
    rows = db.execute(query, (vacancy, vacancy, stage, stage, archive)).fetchall()
    ranked = [(r, *match(r['required'], r['skills'])) for r in rows]
    ranked.sort(key=lambda entry: entry[1], reverse=True)
    active = db.execute("SELECT COUNT(*) FROM applications a "
                        "WHERE stage NOT IN ('hired', 'rejected') AND NOT EXISTS "
                        "(SELECT 1 FROM archived_vacancies av WHERE av.vacancy = a.vacancy)").fetchone()[0]
    return_query = urlencode({'vacancy': vacancy, 'stage': stage, 'view': view,
                              'q': search, 'archive': int(archive)})
    cards = {key: [] for key in STAGES}
    for row, score, found, missing in ranked:
        history = db.execute('SELECT stage, changed_at FROM history WHERE application = ? '
                             'ORDER BY id DESC', (row['id'],))
        events = ''.join(f"<li>{escape(h['changed_at'])} · {STAGES[h['stage']]}</li>"
                         for h in history)
        update = form('stage', f'<input type="hidden" name="id" value="{row["id"]}">'
                      f'<input type="hidden" name="back" value="{escape(return_query)}">'
                      f'<label>Этап<select name="stage">{options(STAGES.items(), row["stage"])}'
                      '</select></label>', 'Сохранить этап')
        cards[row['stage']].append((score, row['id'], f"""
        <article class="application">
          <div class="person"><div><span class="stage stage-{row['stage']}">{STAGES[row['stage']]}</span>
          <h3><a href="/profile?id={row['candidate']}">{escape(row['name'])}</a></h3><p>{escape(row['title'])}</p>
          </div>
          <div class="score"><strong>{score}%</strong>
          <meter min="0" max="100" value="{score}" aria-label="Совпадение навыков"></meter>
          </div></div>
          <details class="card-actions"><summary>Этап и детали</summary>
          <a class="contact" href="mailto:{escape(row['email'])}">{escape(row['email'])}</a>
          <p>Совпадают: {escape(', '.join(found) or '—')}<br>
          Нет в анкете: {escape(', '.join(missing) or '—')}</p>
          {update}
          <details><summary>История этапов (UTC)</summary><ol>{events}</ol></details></details>
        </article>"""))

    if view == 'board':
        shown = ''.join(
            f'<section class="lane lane-{key}"><h3><span>{label}</span> <span class="lane-count">({len(cards[key])})</span></h3>'
            + (''.join(card[2] for card in cards[key]) or '<p class="lane-empty">Нет откликов</p>') + '</section>'
            for key, label in STAGES.items() if not stage or stage == key
        )
        shown = f'<div class="board" tabindex="0" aria-label="Воронка найма">{shown}</div>'
    else:
        ordered = sorted((item for group in cards.values() for item in group), reverse=True)
        shown = ('<div class="application-list">' + ''.join(item[2] for item in ordered) + '</div>'
                 if ordered else '<p>По выбранным условиям откликов нет.</p>')

    vacancy_cards = ''.join(
        f"<li><a href='/vacancy-edit?id={r['id']}'>{escape(r['title'])}</a><br>"
        f"{escape(r['skills'])}</li>" for r in vacancies if bool(r['archived']) == archive)
    words = search.casefold().split()
    found_people = [r for r in candidates if all(
        word in f"{r['name']} {r['email']} {r['skills']}".casefold() for word in words)]
    candidate_cards = ''.join(f"<li><a href='/profile?id={r['id']}'>{escape(r['name'])}</a><br>"
                              f"{escape(r['email'])} · {escape(r['skills'])}</li>"
                              for r in found_people)
    add_vacancy = form('vacancy', field('title', 'Название', 120) +
                       field('skills', 'Требуемые навыки через запятую', 500), 'Добавить вакансию')
    add_candidate = form('candidate', field('name', 'Имя и фамилия', 120) +
                         field('email', 'Электронная почта', 254, 'email') +
                         field('skills', 'Навыки через запятую', 500), 'Добавить кандидата')
    add_application = '<p>Добавьте хотя бы одну вакансию и одного кандидата.</p>'
    if open_vacancies and candidates:
        add_application = form(
            'application',
            f'<label>Вакансия<select name="vacancy">{options(open_vacancies)}</select></label>'
            f'<label>Кандидат<select name="candidate">{options(candidate_options)}</select></label>',
            'Создать отклик')
    alert = f'<p role="alert" class="alert">{escape(error)}</p>' if error else ''
    tabs = ''.join(
        f'<a href="/?{escape(urlencode({"vacancy": vacancy, "stage": stage, "view": key, "q": search, "archive": int(archive)}))}#pipeline"'
        f'{" aria-current=true" if view == key else ""}>{label}</a>'
        for key, label in [('', 'Список'), ('board', 'Воронка')])
    return f"""<!doctype html>
    <html lang="ru"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Точка найма — Подбор персонала</title><link rel="stylesheet" href="/style.css"></head>
    <body><header><div class="shell top"><a class="brand" href="/"><span class="mark" aria-hidden="true"></span>Точка найма</a>
    <nav aria-label="Разделы"><a href="#pipeline">Отклики</a>
    <a href="#vacancies">Вакансии</a><a href="#candidates">Кандидаты</a></nav>
    <a class="quick-add" href="#new-application">+ Создать отклик</a></div></header>
    <main class="shell"><div class="overview"><h1>Подбор персонала</h1>
    <dl class="metrics"><div><dt>Вакансии</dt><dd>{len(vacancies)}</dd></div>
    <div><dt>Кандидаты</dt><dd>{len(candidates)}</dd></div>
    <div><dt>Отклики в работе</dt><dd>{active}</dd></div></dl></div>{alert}
    <div class="layout {'board-layout' if view == 'board' else 'list-layout'}"><section id="pipeline"><div class="pipeline-heading"><h2>Отклики ({len(rows)})</h2>
    <nav class="tabs" aria-label="Вид откликов">{tabs}</nav></div>
    <form method="get" action="/" class="filters">
    <input type="hidden" name="view" value="{view}">
    <input type="hidden" name="archive" value="{int(archive)}">
    <input type="hidden" name="q" value="{escape(search)}">
    <label>Вакансия<select name="vacancy">{options([('', 'Все вакансии'), *vacancy_options], vacancy)}</select></label>
    <label>Этап<select name="stage">{options([('', 'Все этапы'), *STAGES.items()], stage)}</select></label>
    <button>Применить</button><a href="/?view={view}&amp;archive={int(archive)}#pipeline">Сбросить</a></form>
    {shown}</section>
    <aside id="new-application"><h2>Новый отклик</h2>{add_application}</aside></div>
    <div class="layout directory" id="directory">
      <section id="vacancies"><h2>{'Архив вакансий' if archive else f'Вакансии ({len(open_vacancies)})'}</h2>
      <p><a href="/?archive={int(not archive)}#vacancies">{'Открытые вакансии' if archive else 'Архив вакансий'}</a></p>
      {add_vacancy if not archive else ''}<ul>{vacancy_cards or '<li>Вакансий нет.</li>'}</ul></section>
      <section id="candidates"><h2>Кандидаты ({len(candidates)})</h2>
      <form class="search" method="get" action="/#candidates">
      <input type="hidden" name="archive" value="{int(archive)}">
      <label>Поиск по имени, почте и навыкам<input name="q" type="search" maxlength="180" value="{escape(search)}"></label>
      <button>Найти</button></form><ul>{candidate_cards or '<li>Кандидаты не найдены.</li>'}</ul>{add_candidate}</section>
    </div></main></body></html>"""


def text_field(data, key, limit):
    value = data.get(key, '').strip()
    if not value or len(value) > limit or any(ord(char) < 32 for char in value):
        raise ValueError('Проверьте обязательные поля и допустимую длину.')
    return value


def record_id(value):
    if not re.fullmatch('[1-9][0-9]{0,17}', value):
        raise ValueError('Проверьте идентификатор записи.')
    return int(value)


def detail(db, path, key, error=''):
    hidden = f'<input type="hidden" name="id" value="{key}">'
    if path == '/profile':
        row = db.execute('SELECT * FROM candidates WHERE id = ?', (key,)).fetchone()
        if not row:
            return None
        title = row['name']
        edit = form('candidate-edit', hidden + field('name', 'Имя и фамилия', 120, value=title)
                    + field('email', 'Электронная почта', 254, 'email', row['email'])
                    + field('skills', 'Навыки через запятую', 500, value=row['skills']),
                    'Сохранить карточку')
        note = form('note', hidden + '<label>Заметка<textarea name="body" maxlength="2000" '
                    'rows="5" required></textarea></label><label>Дата следующего контакта'
                    '<input type="date" name="contact_on"></label>', 'Добавить заметку')
        notes = db.execute('SELECT * FROM candidate_notes WHERE candidate = ? ORDER BY id DESC', (key,))
        entries = ''.join(f'<li><time>{escape(n["created_at"])} UTC</time>'
                          f'<p class="note-body">{escape(n["body"])}</p>'
                          + (f'<p>Следующий контакт: {date.fromisoformat(n["contact_on"]):%d.%m.%Y}</p>'
                             if n['contact_on'] else '') + '</li>' for n in notes)
        applications = db.execute(
            'SELECT a.id, a.stage, v.title, av.vacancy IS NOT NULL AS archived FROM applications a '
            'JOIN vacancies v ON v.id = a.vacancy LEFT JOIN archived_vacancies av '
            'ON av.vacancy = v.id WHERE a.candidate = ? ORDER BY a.id DESC', (key,))
        timeline = []
        for item in applications:
            events = db.execute('SELECT stage, changed_at FROM history WHERE application = ? '
                                'ORDER BY id DESC', (item['id'],))
            history = ''.join(f'<li>{escape(e["changed_at"])} UTC · {STAGES[e["stage"]]}</li>'
                              for e in events)
            archive = ' · В архиве' if item['archived'] else ''
            timeline.append(f'<details><summary>{escape(item["title"])} · '
                            f'{STAGES[item["stage"]]}{archive}</summary><ol>{history}</ol></details>')
        content = (f'<div class="profile-grid"><section><h2>Контакты и навыки</h2>{edit}</section>'
                   f'<section><h2>Заметки</h2>{note}<ul class="notes">'
                   f'{entries or "<li>Заметок пока нет.</li>"}</ul></section>'
                   f'<section><h2>История по вакансиям</h2>'
                   f'{"".join(timeline) or "<p>Откликов пока нет.</p>"}</section></div>')
    else:
        row = db.execute('SELECT v.*, av.vacancy IS NOT NULL AS archived FROM vacancies v '
                         'LEFT JOIN archived_vacancies av ON av.vacancy = v.id WHERE v.id = ?',
                         (key,)).fetchone()
        if not row:
            return None
        title = row['title']
        edit = form('vacancy-edit', hidden + field('title', 'Название', 120, value=title)
                    + field('skills', 'Требуемые навыки через запятую', 500, value=row['skills']),
                    'Сохранить вакансию')
        archived = bool(row['archived'])
        change = form('archive', hidden + f'<input type="hidden" name="archived" value="{int(not archived)}">',
                      'Вернуть в работу' if archived else 'Перенести в архив')
        status = 'В архиве' if archived else 'Открыта'
        content = f'<section><h2>Требования вакансии</h2>{edit}<hr><p>{status}</p>{change}</section>'
    alert = f'<p role="alert" class="alert">{escape(error)}</p>' if error else ''
    back = '/?archive=1#vacancies' if path == '/vacancy-edit' and row['archived'] else '/'
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{escape(title)} — Точка найма</title><link rel="stylesheet" href="/style.css">
    </head><body><header><div class="shell top"><a class="brand" href="/">
    <span class="mark" aria-hidden="true"></span>Точка найма</a></div></header>
    <main class="shell detail"><a href="{back}">Вернуться к рабочей области</a>
    <h1>{escape(title)}</h1>{alert}{content}</main></body></html>"""


def save(db, action, data):
    if action in ('/vacancy', '/candidate', '/vacancy-edit', '/candidate-edit'):
        skills = skills_of(text_field(data, 'skills', 500))
        if not skills:
            raise ValueError('Укажите хотя бы один навык.')
        skills = ', '.join(skills)
        if action.startswith('/vacancy'):
            title = text_field(data, 'title', 120)
            if action.endswith('-edit'):
                key = record_id(data.get('id', ''))
                result = db.execute('UPDATE vacancies SET title = ?, skills = ? WHERE id = ?',
                                    (title, skills, key))
                if not result.rowcount:
                    raise ValueError('Проверьте идентификатор вакансии.')
                return f'/vacancy-edit?id={key}'
            db.execute('INSERT INTO vacancies(title, skills) VALUES (?, ?)',
                       (title, skills))
        else:
            email = text_field(data, 'email', 254).lower()
            if not re.fullmatch(r'[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+', email):
                raise ValueError('Проверьте адрес электронной почты.')
            name = text_field(data, 'name', 120)
            if action.endswith('-edit'):
                key = record_id(data.get('id', ''))
                result = db.execute('UPDATE candidates SET name = ?, email = ?, skills = ? WHERE id = ?',
                                    (name, email, skills, key))
                if not result.rowcount:
                    raise ValueError('Проверьте идентификатор кандидата.')
                return f'/profile?id={key}'
            db.execute('INSERT INTO candidates(name, email, skills) VALUES (?, ?, ?)',
                       (name, email, skills))
    elif action == '/application':
        application(db, int(data.get('vacancy', '0')), int(data.get('candidate', '0')))
    elif action == '/archive':
        key = record_id(data.get('id', ''))
        new = data.get('archived')
        if new == '1':
            db.execute('INSERT INTO archived_vacancies VALUES (?) ON CONFLICT DO NOTHING', (key,))
        elif new == '0':
            db.execute('DELETE FROM archived_vacancies WHERE vacancy = ?', (key,))
        else:
            raise ValueError('Выберите действие с вакансией.')
        return f'/vacancy-edit?id={key}'
    elif action == '/note':
        key = record_id(data.get('id', ''))
        body = data.get('body', '').strip()
        if not body or len(body) > 2000 or '\0' in body:
            raise ValueError('Укажите текст заметки длиной до 2000 символов.')
        contact = data.get('contact_on', '').strip()
        if contact and (not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', contact)
                        or date.fromisoformat(contact).isoformat() != contact):
            raise ValueError('Проверьте дату следующего контакта.')
        db.execute('INSERT INTO candidate_notes(candidate, body, contact_on) VALUES (?, ?, ?)',
                   (key, body, contact or None))
        return f'/profile?id={key}'
    else:
        stage = data.get('stage')
        if stage not in STAGES:
            raise ValueError('Выберите этап из списка.')
        key = int(data.get('id', '0'))
        # Условное обновление исключает дубли истории при повторной отправке.
        result = db.execute('UPDATE applications SET stage = ? WHERE id = ? AND stage <> ?',
                            (stage, key, stage))
        if result.rowcount:
            db.execute('INSERT INTO history(application, stage) VALUES (?, ?)', (key, stage))
        elif not db.execute('SELECT 1 FROM applications WHERE id = ?', (key,)).fetchone():
            raise ValueError('Отклик не найден.')
        back = params(data.get('back', ''))
        if back:
            return '/?' + urlencode(back) + '#pipeline'
    return '/'


def params(source):
    return {key: values[-1] for key, values in
            parse_qs(source, keep_blank_values=True, max_num_fields=10,
                     errors='strict').items()}


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, content='text/html; charset=utf-8'):
        payload = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy',
                         "default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def screen(self, status=200, error='', **filters):
        with closing(connect(self.server.db_path)) as db:
            self.reply(status, dashboard(db, error=error, **filters))

    def details(self, path, key, status=200, error=''):
        with closing(connect(self.server.db_path)) as db:
            body = detail(db, path, key, error)
        self.reply(status if body else 404, body or 'Запись не найдена.')

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == '/style.css':
            self.reply(200, (ROOT / 'style.css').read_text(encoding='utf-8'),
                       'text/css; charset=utf-8')
        elif url.path == '/':
            try:
                filters = params(url.query)
                vacancy = filters.get('vacancy', '')
                stage = filters.get('stage', '')
                view = filters.get('view', '')
                search = filters.get('q', '').strip()
                archive = filters.get('archive', '0')
                if (vacancy and not re.fullmatch('[0-9]{1,18}', vacancy)
                        or stage and stage not in STAGES or view not in ('', 'board')
                        or len(search) > 180 or archive not in ('0', '1')):
                    raise ValueError()
            except ValueError:
                self.screen(400, 'Проверьте параметры фильтра.')
                return
            self.screen(vacancy=vacancy, stage=stage, view=view, search=search, archive=archive == '1')
        elif url.path in ('/profile', '/vacancy-edit'):
            try:
                key = record_id(params(url.query).get('id', ''))
            except ValueError:
                self.reply(400, 'Проверьте идентификатор записи.')
                return
            self.details(url.path, key)
        else:
            self.reply(404, 'Страница не найдена.', 'text/plain; charset=utf-8')

    def do_POST(self):
        detail_paths = {'/candidate-edit': '/profile', '/note': '/profile',
                        '/vacancy-edit': '/vacancy-edit', '/archive': '/vacancy-edit'}
        if self.path not in ('/vacancy', '/candidate', '/application', '/stage', *detail_paths):
            self.reply(404, 'Страница не найдена.', 'text/plain; charset=utf-8')
            return
        key = None
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 30000:
                raise ValueError('Недопустимый размер формы.')
            if self.headers.get_content_type() != 'application/x-www-form-urlencoded':
                raise ValueError('Недопустимый формат формы.')
            data = params(self.rfile.read(length).decode('utf-8'))
            if not secrets.compare_digest(data.get('token', '').encode('utf-8'), TOKEN.encode()):
                self.screen(403, 'Обновите страницу и повторите действие.')
                return
            if self.path in detail_paths:
                key = record_id(data.get('id', ''))
            with closing(connect(self.server.db_path)) as db, db:
                db.execute('BEGIN IMMEDIATE')
                destination = save(db, self.path, data)
        except sqlite3.IntegrityError as error:
            messages = {
                'SQLITE_CONSTRAINT_UNIQUE': 'Такая запись уже существует.',
                'SQLITE_CONSTRAINT_FOREIGNKEY': 'Вакансия или кандидат не найдены.',
            }
            message = messages.get(getattr(error, 'sqlite_errorname', ''),
                                   'Запись уже существует или связанные данные недоступны.')
            if key is not None:
                self.details(detail_paths[self.path], key, 409, message)
            else:
                self.screen(409, message)
            return
        except (ValueError, OverflowError) as error:
            message = str(error) if str(error).startswith(('Проверьте', 'Укажите', 'Выберите',
                                                           'Отклик', 'Недопустимый')) else 'Проверьте данные формы.'
            if key is not None:
                self.details(detail_paths[self.path], key, 400, message)
            else:
                self.screen(400, message)
            return
        # Перенаправление предотвращает повторную отправку при обновлении страницы.
        self.send_response(303)
        self.send_header('Location', destination)
        self.send_header('Content-Length', '0')
        self.end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true', help='Добавить демонстрационный набор')
    parser.add_argument('--showcase', action='store_true',
                        help='Добавить расширенный набор: 5 вакансий, 5 кандидатов, 5 откликов')
    parser.add_argument('--port', type=int, default=8002, help='Локальный порт (по умолчанию 8002)')
    parser.add_argument('--open', action='store_true', help='Открыть воронку в браузере после запуска')
    parser.add_argument('--db', type=Path, default=ROOT / 'recruit.db', help='Путь к базе SQLite')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('Порт должен быть в диапазоне от 1 до 65535.')
    initialize(args.db, args.demo or args.showcase, args.showcase)
    with ThreadingHTTPServer(('127.0.0.1', args.port), Handler) as server:
        server.db_path = args.db
        url = f'http://127.0.0.1:{args.port}/'
        print(f'Подбор персонала: {url}', flush=True)
        if args.open:
            webbrowser.open(url + '?view=board')
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
