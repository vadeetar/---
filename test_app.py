"""Integration tests for the local recruitment service.

Run from this directory with: python -m unittest -v
"""

from contextlib import closing
import http.client
import os
import re
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import urlencode

APP = Path(__file__).resolve().with_name("app.py")


class RecruitmentHTTPTest(unittest.TestCase):
    def setUp(self):
        data = tempfile.TemporaryDirectory()
        self.addCleanup(data.cleanup)
        self.database = Path(data.name) / "test.sqlite3"
        self.start_server(demo=True)
        self.addCleanup(self.stop_server)

    def start_server(self, demo=False, showcase=False):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        command = [
            sys.executable, str(APP), "--port", str(self.port), "--db",
            str(self.database),
        ]
        if demo:
            command.append("--demo")
        if showcase:
            command.append("--showcase")
        self.server = subprocess.Popen(
            command, cwd=APP.parent, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        deadline = time.monotonic() + 8
        try:
            while time.monotonic() < deadline and self.server.poll() is None:
                try:
                    with socket.create_connection(("127.0.0.1", self.port), timeout=0.25):
                        return
                except OSError:
                    time.sleep(0.05)
            self.stop_server()
            self.fail(f"Server failed to start: {self.server_output}")
        except BaseException:
            self.stop_server()
            raise

    def stop_server(self):
        if self.server.stdout.closed:
            return
        if self.server.poll() is None:
            self.server.terminate()
        try:
            output, _ = self.server.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            self.server.kill()
            output, _ = self.server.communicate()
        self.server_output = output.decode("utf-8", errors="replace")

    def request(self, path="/", method="GET", fields=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        headers = {}
        content = None
        if fields is not None:
            content = urlencode(fields).encode("ascii")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        try:
            connection.request(method, path, content, headers)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read().decode("utf-8")
        finally:
            connection.close()

    def query(self, sql, parameters=()):
        with closing(sqlite3.connect(self.database)) as database:
            return database.execute(sql, parameters).fetchall()


    def test_showcase_adds_five_records_per_section_without_duplicates(self):
        self.stop_server()
        self.start_server(showcase=True)
        for _ in range(2):
            for table in ('vacancies', 'candidates', 'applications'):
                self.assertEqual(self.query(f'SELECT COUNT(*) FROM {table}'), [(5,)])
            html = self.request('/?view=board')[2]
            self.assertIn('UX/UI-дизайнер', html)
            self.assertIn('Софья Лебедева', html)
            self.assertIn('Отклики (5)', html)
            self.assertEqual(self.query('SELECT COUNT(*) FROM history'), [(8,)])
            self.stop_server()
            self.start_server(showcase=True)

    def test_board_and_candidate_directory_search(self):
        status, _, board = self.request('/?view=board&vacancy=1')
        self.assertEqual(status, 200)
        self.assertIn('class="board"', board)
        self.assertRegex(board, r'Новый</span> <span class="lane-count">\(2\)')
        self.assertEqual(self.submit('/stage', {'id': '2', 'stage': 'interview',
                                                'back': 'view=board&vacancy=1'})[1]['Location'],
                         '/?view=board&vacancy=1#pipeline')
        self.assertRegex(self.request('/?view=board&vacancy=1')[2],
                         r'Интервью</span> <span class="lane-count">\(1\)')
        for search in ('АННА', 'anna@example.test', 'sql'):
            html = self.request('/?' + urlencode({'q': search}))[2].split('id="candidates"', 1)[1]
            self.assertIn('Анна Орлова', html)
            self.assertNotIn('Илья Волков', html)

    def test_profile_edits_and_notes_survive_restart(self):
        self.assertEqual(self.submit('/candidate-edit', {
            'id': '1', 'name': 'Анна Орлова', 'email': 'anna.new@example.test',
            'skills': 'Python, SQL'})[0], 303)
        note = 'Обсудили опыт работы.\n<Уточнить детали>'
        self.assertEqual(self.submit('/note', {
            'id': '1', 'body': note, 'contact_on': '2026-12-01'})[0], 303)
        self.assertEqual(self.submit('/note', {
            'id': '1', 'body': 'Ошибка', 'contact_on': '2026-02-30'})[0], 400)
        self.stop_server()
        self.start_server()
        profile = self.request('/profile?id=1')[2]
        for expected in ('anna.new@example.test', '&lt;Уточнить детали&gt;',
                         '01.12.2026', 'Python-разработчик', 'Новый'):
            self.assertIn(expected, profile)
        self.assertEqual(self.query('SELECT body FROM candidate_notes'), [(note,)])

    def test_archive_hides_vacancy_and_preserves_history(self):
        self.assertEqual(self.submit('/vacancy-edit', {
            'id': '1', 'title': 'Backend-разработчик', 'skills': 'Python, SQL'})[0], 303)
        self.assertEqual(self.submit('/archive', {'id': '1', 'archived': '1'})[0], 303)
        self.assertIn('Отклики (0)', self.request()[2])
        self.assertIn('Отклики (2)', self.request('/?archive=1')[2])
        self.assertIn('Backend-разработчик', self.request('/profile?id=1')[2])
        self.assertEqual(self.submit('/application', {'vacancy': '1', 'candidate': '1'})[0], 400)
        self.assertEqual(self.submit('/archive', {'id': '1', 'archived': '0'})[0], 303)
        self.assertIn('Отклики (2)', self.request()[2])

    def test_demo_dashboard_shows_match_scores(self):
        status, headers, html = self.request()
        self.assertEqual(status, 200)
        self.assertIn("charset=utf-8", headers.get("Content-Type", "").lower())
        for expected in ("Python-разработчик", "Анна Орлова", "Илья Волков", "100%", "67%"):
            with self.subTest(expected=expected):
                self.assertIn(expected, html)

    def test_demo_records_survive_restart(self):
        self.stop_server()
        self.start_server()
        status, _, html = self.request()
        self.assertEqual(status, 200)
        self.assertIn("Анна Орлова", html)
        self.assertIn("Илья Волков", html)


    def submit(self, path, fields):
        status, _, html = self.request()
        self.assertEqual(status, 200)
        token = re.search(r'name="token" value="([^"]+)"', html)
        self.assertIsNotNone(token)
        return self.request(path, "POST", {**fields, "token": token.group(1)})

    def test_static_assets_and_unknown_route(self):
        status, headers, css = self.request("/style.css")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/css"))
        self.assertIn(".layout", css)
        self.assertEqual(self.request("/missing")[0], 404)

    def test_filters_limit_only_application_cards(self):
        status, _, html = self.request("/?vacancy=1&stage=new")
        self.assertEqual(status, 200)
        self.assertIn("Отклики (2)", html)
        self.assertIn('<option value="new" selected>', html)
        for path in ("/?vacancy=2", "/?stage=hired"):
            status, _, html = self.request(path)
            self.assertEqual(status, 200)
            self.assertIn("Отклики (0)", html)
            self.assertNotIn('<article class="application">', html)
            self.assertIn("Кандидаты (2)", html)
        self.assertEqual(self.request("/?stage=unknown")[0], 400)

    def test_creates_records_and_ignores_duplicate_skill_labels(self):
        status, headers, _ = self.submit(
            "/vacancy", {"title": "QA-инженер", "skills": " SQL , Git, sql "},
        )
        self.assertEqual((status, headers["Location"]), (303, "/"))
        status, _, _ = self.submit(
            "/candidate", {"name": "Елена Ли", "email": "Elena@example.test", "skills": "GIT"},
        )
        self.assertEqual(status, 303)
        [(vacancy, skills)] = self.query("SELECT id, skills FROM vacancies WHERE title = ?",
                                         ("QA-инженер",))
        self.assertEqual(skills, "sql, git")
        [(candidate,)] = self.query("SELECT id FROM candidates WHERE email = ?",
                                    ("elena@example.test",))
        status, _, _ = self.submit("/application", {"vacancy": vacancy, "candidate": candidate})
        self.assertEqual(status, 303)
        status, _, html = self.request(f"/?vacancy={vacancy}")
        self.assertEqual(status, 200)
        self.assertIn("Отклики (1)", html)
        self.assertIn(">Елена Ли</a></h3>", html)
        self.assertIn("50%", html)
        self.assertIn("Нет в анкете: sql", html)
        self.assertEqual(
            self.query("SELECT stage FROM history WHERE application = "
                       "(SELECT id FROM applications WHERE vacancy = ? AND candidate = ?)",
                       (vacancy, candidate)),
            [("new",)],
        )

    def test_invalid_forms_preserve_tables(self):
        cases = (
            ("/vacancy", dict(title=" ", skills="Git"), 400),
            ("/vacancy", dict(title="Тест", skills=" , , "), 400),
            ("/vacancy", dict(title="x" * 121, skills="Git"), 400),
            ("/candidate", dict(name="Тест", email="invalid", skills="Git"), 400),
            ("/application", dict(vacancy="text", candidate="1"), 400),
            ("/application", dict(vacancy="99", candidate="1"), 409),
            ("/stage", dict(id="1", stage="unknown"), 400),
            ("/stage", dict(id="99", stage="interview"), 400),
        )
        for path, fields, expected in cases:
            with self.subTest(path=path, fields=fields):
                status, _, html = self.submit(path, fields)
                self.assertEqual(status, expected)
                self.assertIn('role="alert"', html)
        self.assertEqual(self.request("/stage", "POST", {"id": 1, "stage": "interview"})[0], 403)
        self.assertEqual(self.query("SELECT COUNT(*) FROM vacancies"), [(1,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM candidates"), [(2,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM applications"), [(2,)])
        self.assertEqual(self.query("SELECT stage FROM history ORDER BY id"), [("new",), ("new",)])

    def test_duplicate_records_preserve_originals(self):
        status, _, _ = self.submit("/application", {"vacancy": 1, "candidate": 1})
        self.assertEqual(status, 409)
        status, _, _ = self.submit(
            "/candidate", {"name": "Другое имя", "email": "ANNA@example.test", "skills": "SQL"},
        )
        self.assertEqual(status, 409)
        self.assertEqual(self.query("SELECT name FROM candidates WHERE id = 1"), [("Анна Орлова",)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM applications"), [(2,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM history"), [(2,)])

    def test_stage_change_is_visible_idempotent_and_persistent(self):
        for _ in range(2):
            self.assertEqual(self.submit("/stage", {"id": 1, "stage": "interview"})[0], 303)
        status, _, html = self.request("/?vacancy=1&stage=interview")
        self.assertEqual(status, 200)
        self.assertIn("Отклики (1)", html)
        self.assertIn(">Анна Орлова</a></h3>", html)
        self.assertNotIn("<h3>Илья Волков</h3>", html)
        self.assertIn("· Интервью</li>", html)
        self.assertIn("· Новый</li>", html)
        self.stop_server()
        self.start_server(demo=True)
        self.assertEqual(self.query("SELECT COUNT(*) FROM applications"), [(2,)])
        self.assertEqual(self.query("SELECT stage FROM applications WHERE id = 1"), [("interview",)])
        self.assertEqual(self.query("SELECT stage FROM history WHERE application = 1 ORDER BY id"),
                         [("new",), ("interview",)])


    def test_initial_empty_database(self):
        self.stop_server()
        self.database = self.database.with_name("empty.sqlite3")
        self.start_server()
        status, _, html = self.request()
        self.assertEqual(status, 200)
        self.assertIn("Отклики (0)", html)
        self.assertIn("Вакансии (0)", html)
        self.assertIn("Кандидаты (0)", html)
        self.assertIn("Добавьте хотя бы одну вакансию и одного кандидата.", html)
        self.assertNotIn('action="/application"', html)

    def test_all_configured_stages_are_available(self):
        stages = ("screen", "interview", "offer", "hired", "rejected", "new")
        for stage in stages:
            with self.subTest(stage=stage):
                self.assertEqual(self.submit("/stage", {"id": 1, "stage": stage})[0], 303)
                self.assertEqual(self.query("SELECT stage FROM applications WHERE id = 1"),
                                 [(stage,)])
        self.assertEqual(self.query("SELECT stage FROM history WHERE application = 1 ORDER BY id"),
                         [(stage,) for stage in ("new", *stages)])


if __name__ == "__main__":
    unittest.main()




