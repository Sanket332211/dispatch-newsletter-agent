import json
import tempfile
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

import agent
import app
from research import rank


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "mail"
        for module in (agent, app):
            override = patch.object(module, "OUT", self.folder)
            override.start()
            self.addCleanup(override.stop)
        self.rows = json.loads((agent.ROOT / "sample.json").read_text())
        for row in self.rows:
            row["date"] = agent.datetime.now(agent.timezone.utc).date().isoformat()
            row["excerpt"] = row.pop("note")

    def test_autonomous(self):
        s = agent.run_newsletter_agent(agent.GOAL, engine="demo")
        mail = BytesParser(policy=policy.default).parsebytes(next(self.folder.glob("*.eml")).read_bytes())
        self.assertEqual(mail["Subject"], s["draft"]["subject"])
        self.assertEqual(mail.get_body(("html",)).get_content().count("<article"), 6)
        self.assertEqual(mail["To"], "subscribers@example.invalid")

    def test_human_roundtrip(self):
        c = app.app.test_client()
        self.assertEqual(c.get("/").status_code, 200)
        page = c.post("/", data=dict(engine="demo", mode="human"))
        soup = BeautifulSoup(page.data, "html.parser")
        self.assertFalse(self.folder.exists())
        form = dict(token=soup.select_one("[name=token]")["value"], subject="Edited subject",
                    summary=[x.text for x in soup.select("[name=summary]")])
        form["summary"][0] = "<script>alert(1)</script> safely escaped editorial content"
        response = c.post("/", data=form)
        self.assertIn(b"SAVED LOCALLY", response.data)
        path = next(self.folder.glob("*.html"))
        self.assertIn("&lt;script&gt;", path.read_text(encoding="utf8"))
        with c.get("/outbox/" + path.name) as download:
            self.assertEqual(download.data, path.read_bytes())
        self.assertIn(b"already approved", c.post("/", data=form).data)
        self.assertEqual(len(list(self.folder.glob("*.eml"))), 1)

    def test_review_rewrites(self):
        draft = dict(subject="First issue", items=[dict(quote=r["excerpt"][:60], summary=r["excerpt"])
                                                 for i, r in enumerate(self.rows[:5])])
        revised = dict(draft, subject="Agent security and developer tools")
        with patch.object(agent, "collect", return_value=(self.rows, ["feed unavailable"])), patch.object(
                agent, "ask", side_effect=[{}, draft, {"issues": ["Improve subject"]}, revised, {"issues": []}]):
            s = agent.run_newsletter_agent(agent.GOAL, engine="gemini")
        self.assertEqual(s["attempts"], 2)
        self.assertEqual(s["draft"]["subject"], revised["subject"])

    def test_no_publication_after_repeated_errors(self):
        with patch.object(agent, "collect", return_value=(self.rows, [])), patch.object(
                agent, "ask", return_value={}) as model:
            with self.assertRaisesRegex(ValueError, "blocked"):
                agent.run_newsletter_agent(agent.GOAL, engine="gemini")
        self.assertEqual(model.call_count, 4)
        self.assertFalse(self.folder.exists())

    def test_sparse_feeds(self):
        with patch.object(agent, "collect", return_value=(self.rows[:3], [])):
            with self.assertRaisesRegex(ValueError, "Fewer"):
                agent.run_newsletter_agent(agent.GOAL, engine="live")
        self.assertFalse(self.folder.exists())

    def test_filter_dates_and_duplicates(self):
        row = self.rows[0]
        today = agent.date.fromisoformat(row["date"])
        rows = [row, dict(row, url="https://example.com"), dict(row, date="2000-01-01", title="AI agent news", url="https://old.example")]
        self.assertEqual(rank(rows, today, "", 7), [row])

    def test_gemini_roundtrip(self):
        draft = dict(subject="Weekly agent news", items=[dict(quote=r["excerpt"][:60], summary=r["excerpt"])
                                                         for i, r in enumerate(self.rows[:5])])
        def response(value):
            return {"candidates": [{"content": {"parts": [{"text": json.dumps(value)}]}}]}
        with patch.object(agent, "collect", return_value=(self.rows, [])), patch.object(
                agent.requests, "post") as post:
            post.return_value.status_code = 200
            post.return_value.json.side_effect = [response({"focus":"AI agents"}), response(draft),
                                                   response({"issues":[]})]
            page = app.app.test_client().post("/", data=dict(engine="gemini", gemini_key="fake-key-123"))
            self.assertIn(b"SAVED LOCALLY", page.data)
            self.assertNotIn(b"fake-key-123", page.data)
            self.assertEqual(post.call_count, 3)
            for call in post.call_args_list:
                self.assertEqual(call.args[0], "https://generativelanguage.googleapis.com/v1beta/models/"+agent.os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")+":generateContent")
                self.assertEqual(call.kwargs["headers"]["x-goog-api-key"], "fake-key-123")
                self.assertNotIn("fake-key-123", json.dumps(call.kwargs["json"]))
            self.assertEqual(agent._run_key.get(), "")

    def test_gemini_missing_key(self):
        with patch.dict(agent.os.environ, {"GEMINI_API_KEY":""}), patch.object(
                agent.requests, "post") as post:
            with self.assertRaisesRegex(ValueError, "Enter your Gemini"):
                agent.run_newsletter_agent(agent.GOAL, engine="gemini")
            post.assert_not_called()

    def test_key_format(self):
        for value in ("abc.def=123", ' GEMINI_API_KEY="abc.def=123" ', "x-goog-api-key: abc.def=123"):
            self.assertEqual(agent.normalize_key(value), "abc.def=123")
        for value in ("bad key", "bad\r\nheader", "bad\x00key"):
            with self.assertRaises(ValueError):
                agent.normalize_key(value)


    def test_reordered_sources_and_untrusted_indexes(self):
        rows = self.rows[::-1]
        items = [dict(id=i, quote=r["excerpt"][:60], summary=r["excerpt"])
                 for i, r in enumerate(self.rows[:6])]
        draft = agent.bind_sources(dict(subject="AI weekly", items=items), rows)
        for item in draft["items"]:
            self.assertEqual(rows[item["id"]]["excerpt"], item["summary"])
        items[0]["quote"] = "A quotation that no source contains."
        invalid = agent.bind_sources(dict(subject="AI weekly", items=items), rows)
        self.assertTrue(agent.check(invalid, len(rows)))

    def test_mismatched_summary(self):
        pair = dict(source=self.rows[3], summary="Physical Intelligence released a robotics model.")
        self.assertTrue(agent.source_issues([pair]))

    def test_public_demo_isolation(self):
        with patch.object(app, "PUBLIC", True), patch.dict(agent.os.environ, DISPATCH_PUBLIC="1", GEMINI_API_KEY=""):
            c = app.app.test_client()
            other = app.app.test_client()
            def form_token(client):
                soup = BeautifulSoup(client.get("/").data, "html.parser")
                return soup.select_one("[name=csrf]")["value"]
            csrf = form_token(c)
            self.assertEqual(c.post("/", data={"mode":"human"}).status_code, 403)
            page = c.post("/", data=dict(mode="human", csrf=csrf), headers={"Origin":"null"})
            soup = BeautifulSoup(page.data, "html.parser")
            form = dict(token=soup.select_one("[name=token]")["value"], subject="Reviewed digest",
                        summary=[x.text for x in soup.select("[name=summary]")])
            self.assertIn(b"expired", other.post("/", data=dict(form, csrf=form_token(other))).data)
            result = c.post("/", data=dict(form, csrf=csrf))
            self.assertIn(b"data:message/rfc822;base64,", result.data)
            self.assertIn(b"data:text/html;base64,", result.data)
            self.assertFalse(self.folder.exists())
            self.assertEqual(c.get("/outbox/weekly.html").status_code, 404)
            self.assertIn(b"Gemini is not configured", c.post("/", data=dict(engine="gemini", csrf=csrf)).data)

    def test_budget(self):
        from limits import Budget
        budget = Budget()
        with patch("limits.monotonic", return_value=0):
            budget.start("first")
            budget.start("first")
            with self.assertRaises(ValueError):
                budget.start("first")
            for i in range(4):
                budget.start(str(i))
            with self.assertRaises(ValueError):
                budget.start("other")
            for _ in range(30):
                budget.consume()
            with self.assertRaises(ValueError):
                budget.consume()
        with patch("limits.monotonic", return_value=86401):
            budget.consume()
            budget.start("first")

    def test_server_key_only(self):
        with patch.object(app, "PUBLIC", True), patch.dict(agent.os.environ, GEMINI_API_KEY="server-test"), patch.object(
                app, "run_newsletter_agent", side_effect=ValueError("Test stop")) as run, patch.object(
                app.shared_budget, "start") as start:
            client = app.app.test_client()
            page = client.get("/")
            self.assertNotIn(b"server-test", page.data)
            self.assertNotIn(b'name="gemini_key"', page.data)
            token = BeautifulSoup(page.data, "html.parser").select_one("[name=csrf]")["value"]
            client.post("/", data=dict(csrf=token, gemini_key="ignore-this"))
            start.assert_called_once()
            run.assert_called_once_with(agent.GOAL, False, "gemini", gemini_key="")

    def test_community_story(self):
        from research import hacker_news
        with patch("research.requests.get") as get:
            get.return_value.json.return_value = {"hits":[
                {"objectID":"123", "title":"AI agents", "story_text":"<p>Testing agents.</p>" * 8,
                 "url":"http://localhost", "created_at":"2026-12-18T00:00:00Z"},
                {"objectID":"124", "title":"No supporting text"}]}
            rows, warning = hacker_news()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["url"], "https://news.ycombinator.com/item?id=123")
            self.assertNotIn("<p>", rows[0]["excerpt"])
            self.assertFalse(warning)
