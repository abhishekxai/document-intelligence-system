"""Exercise the local API without contacting Claude or Tavily."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from starlette.testclient import TestClient

import app
from documents import Document, Section
from rag import PassageIndex
from web_search import SearchError, WebSource


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(app.sessions.clear)
        self.enterContext(patch.object(app, "API_KEY", "test"))
        self.enterContext(patch.object(app, "SEARCH_KEY", "test"))
        self.sdk = self.enterContext(patch.object(app, "Anthropic")).return_value.__enter__.return_value
        self.client = self.enterContext(TestClient(app.app, base_url="http://localhost"))
        self.complete = self.enterContext(patch.object(app.Analyst, "complete", return_value="Answer [S1]"))
        self.search = self.enterContext(patch.object(app, "search_web", return_value=()))
        self.client.headers["X-Workspace"] = ""
        self.client.headers["X-Workspace"] = self.post("session")["token"]

    def post(self, action, **payload):
        response = self.client.post("/api/" + action, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def upload(self, name="report.txt", text="Revenue was $400."):
        response = self.client.post("/api/upload", headers={"X-Filename": name}, content=text.encode())
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_static_assets(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/.env").status_code, 404)
        self.assertEqual(self.client.get("/hero.webm", headers={"range": "bytes=0-10"}).status_code, 206)

    def test_health_check_ignores_host(self):
        self.assertEqual(self.client.get("/healthz", headers={"Host": "10.0.0.1"}).status_code, 200)
        self.assertEqual(self.client.get("/", headers={"Host": "evil.example"}).status_code, 400)

    def test_hosted_usage_limits(self):
        key = self.upload()["documents"][0]["id"]

        def ask(visitor, action="chat"):
            return self.client.post("/api/" + action, json={"ids": [key], "question": "Revenue?"},
                                    headers={"CF-Connecting-IP": visitor})

        with patch.object(app, "HOSTED", True), patch.object(app, "limiter", app.UsageLimiter(2, 3)) as limiter:
            self.assertEqual([ask("a").status_code for _ in range(3)], [200, 200, 429])
            self.assertIn("hourly", ask("a", "summary").json()["error"])
            self.assertEqual(ask("a", "clear").status_code, 200)
            self.assertEqual(ask("b").status_code, 200)
            self.assertIn("daily", ask("c").json()["error"])
            limiter.day = None
            self.assertEqual(ask("c").status_code, 200)
            limiter.visitors["a"] = app.deque(t - 3601 for t in limiter.visitors["a"])
            self.assertEqual(ask("a").status_code, 200)

    def test_local_copy_has_no_usage_limits(self):
        key = self.upload()["documents"][0]["id"]
        with patch.object(app, "HOSTED", False), patch.object(app, "limiter", app.UsageLimiter(0, 0)):
            self.post("chat", ids=[key], question="Revenue?")

    def test_chat_and_library(self):
        key = self.upload()["documents"][0]["id"]
        self.assertFalse(self.upload()["changed"])
        response = self.post("chat", ids=[key], question="What was revenue?")
        self.assertIn("$400", response["sources"][0]["text"])
        self.post("chat", ids=[key], question="In what currency?")
        self.assertIn("What was revenue?", self.complete.call_args.args[0])
        self.search.assert_not_called()
        self.assertEqual(len(self.post("session")["turns"]), 2)
        self.post("clear")
        self.assertFalse(self.post("session")["turns"])
        self.post("chat", ids=[key], question="Revenue?")
        second = self.upload(text="A new report.")["documents"][1]
        self.assertEqual(second["name"], "report.txt (2)")
        self.assertFalse(self.post("session")["turns"])
        self.assertEqual(len(self.post("remove", id=key)["documents"]), 1)

    def test_session_isolation_and_expiry(self):
        key = self.upload()["documents"][0]["id"]
        old = self.client.headers["X-Workspace"]
        self.client.headers["X-Workspace"] = ""
        other = self.post("session")
        self.assertFalse(other["documents"])
        self.client.headers["X-Workspace"] = other["token"]
        response = self.client.post("/api/summary", json={"ids": [key]})
        self.assertEqual(response.status_code, 400)
        app.sessions[old].updated -= app.SESSION_TTL + 1
        self.client.headers["X-Workspace"] = old
        self.assertEqual(self.client.post("/api/clear", json={}).status_code, 410)

    def test_bad_upload_and_selection(self):
        for name, content in [("other.exe", b"text"), ("blank.txt", b""), ("bad.pdf", b"x")]:
            result = self.client.post("/api/upload", headers={"X-Filename": name}, content=content)
            self.assertEqual(result.status_code, 400)
        with patch.object(app, "MAX_UPLOAD", 3):
            result = self.client.post("/api/upload", headers={"X-Filename": "a.txt"}, content=b"1234")
            self.assertEqual(result.status_code, 413)
        key = self.upload()["documents"][0]["id"]
        for ids in [[key], [key, key], ["missing", key]]:
            self.assertEqual(self.client.post("/api/compare", json={"ids": ids}).status_code, 400)
        self.complete.assert_not_called()

    def test_summary_and_compare(self):
        self.upload()
        files = self.upload("numbers.csv", "year,total\n2026,900")["documents"]
        ids = [d["id"] for d in files]
        self.complete.return_value = "**Total** [S2] <script>alert(0)</script> ![bad](https://example.org)"
        summary = self.post("summary", ids=ids[1:])
        self.assertEqual(summary["sources"][0]["filename"], "numbers.csv")
        self.assertIn("<strong>Total</strong>", summary["html"])
        self.assertNotIn("<script", summary["html"])
        self.assertNotIn("<img", summary["html"])
        self.complete.return_value = "|A|B|\n|---|---|\n|400 [S1]|900 [S2]|"
        comparison = self.post("compare", ids=ids, focus="Financial performance")
        self.assertIn("Financial performance", self.complete.call_args.args[0])
        self.assertIn("<table>", comparison["html"])
        self.assertEqual(len(comparison["sources"]), 2)

    def test_optional_web_search(self):
        self.search.return_value = (WebSource("W1", "Example", "https://example.org", "Sample"),)
        self.complete.return_value = "Sample [W1]"
        answer = self.post("chat", question="Search", web=True)
        self.assertEqual(answer["web_sources"][0]["ref"], "W1")
        self.search.side_effect = SearchError("Search failed.")
        key = self.upload()["documents"][0]["id"]
        answer = self.post("chat", ids=[key], question="Revenue?", web=True)
        self.assertIn("Search failed", answer["notice"])
        self.assertTrue(answer["sources"])

    def test_lookup_prefers_full_name_over_separate_matches(self):
        index = PassageIndex([Document("a", "list.pdf", (
            Section("Page 1", "Roll No Name\n007 Sam Green\n008 Jamie Lee"),
            Section("Page 2", "009 SAM LEE\n010 Alex Reed"),
        ))])
        hits = index.retrieve("roll no of Sam Lee", {"a"})
        self.assertEqual(hits[0].location, "Page 2")
        self.assertFalse(hits[0].context)

    def test_pdf_heading_follows_same_page_only(self):
        rows = "Roll No   Name   Balance\n" + "00001 Sample Name 0\n" * 200 + "00002 Taylor Jones 0"
        index = PassageIndex([Document("a", "list.pdf", (Section("Page 1", rows),))])
        hit = index.retrieve("Taylor Jones", {"a"})[0]
        self.assertIn("00002 Taylor Jones", hit.text)
        self.assertIn("Roll No", hit.context)
        self.assertNotIn("Sample Name", hit.context)

    def test_lookup_answer_keeps_leading_zeros_and_citation(self):
        key = self.upload(text="Roll No | Name | Balance\n00002 | Taylor Jones | 0")["documents"][0]["id"]
        self.complete.return_value = "Taylor Jones’s roll number is **00002** [S1]."
        answer = self.post("chat", ids=[key], question="Roll no of Taylor Jones?")
        self.assertIn("<strong>00002</strong>", answer["html"])
        self.assertEqual(answer["sources"][0]["ref"], "S1")
        self.assertIn("single fact", self.complete.call_args.args[0])

    def test_list_only_with_footer_and_saved_sources(self):
        key = self.upload(text="1. Sam Lee\n2. Taylor Jones")["documents"][0]["id"]
        self.complete.return_value = (
            "1. Sam Lee\n2. Taylor Jones\n\n[S1]\n\n**Caveats:**\n"
            "- The excerpt may continue.\n- No web results were provided."
        )
        answer = self.post("chat", ids=[key], question="List student names")
        self.assertEqual(answer["text"], "1. Sam Lee\n2. Taylor Jones")
        self.assertEqual(answer["sources"][0]["ref"], "S1")
        self.assertNotIn("Caveats", self.post("session")["turns"][0][1]["html"])

    def test_list_includes_later_chunks_even_when_only_heading_matches(self):
        content = "Student names\n" + ("Alpha Example\n" * 1600) + "Last Person"
        key = self.upload(text=content)["documents"][0]["id"]
        self.post("chat", ids=[key], question="List student names")
        prompt = self.complete.call_args.args[0]
        self.assertIn("Last Person", prompt)
        self.assertLess(prompt.index("Alpha Example"), prompt.index("Last Person"))

    def test_explicitly_requested_caveats_are_preserved(self):
        key = self.upload()["documents"][0]["id"]
        self.complete.return_value = "**$400** [S1]\n\n## Caveats\nUnaudited."
        answer = self.post("chat", ids=[key], question="What is revenue and what are the caveats?")
        self.assertIn("Unaudited.", answer["text"])
        self.assertNotIn("[S1]", answer["html"])

    def test_summary_has_no_caveat_section(self):
        key = self.upload()["documents"][0]["id"]
        self.complete.return_value = "Revenue rose [S1].\n\n- **Total** $400.\n\n## Caveats\n- Missing dates"
        answer = self.post("summary", ids=[key])
        self.assertEqual(answer["text"], "Revenue rose.\n\n- **Total** $400.")
        self.assertEqual(answer["sources"][0]["ref"], "S1")
        self.assertNotIn("Missing dates", answer["html"])

    def test_stream_failure_does_not_save_partial_answer(self):
        key = self.upload()["documents"][0]["id"]
        self.complete.side_effect = app.CompletionError("Please retry.")
        response = self.client.post("/api/chat", json={"ids": [key], "question": "Revenue?"},
                                    headers={"Accept": "application/x-ndjson"})
        events = [json.loads(line) for line in response.iter_lines()]
        self.assertEqual(events[-1], {"error": "Please retry."})
        self.assertFalse(self.post("session")["turns"])

    def test_chat_reports_each_step(self):
        key = self.upload()["documents"][0]["id"]

        def steps(**data):
            response = self.client.post("/api/chat", json={"question": "Revenue?", **data},
                                        headers={"Accept": "application/x-ndjson"})
            return [event for event in map(json.loads, response.iter_lines()) if "answer" not in event]

        self.search.return_value = (WebSource("W1", "Title", "https://example.com", "Text"),)
        self.assertEqual(steps(ids=[key], web=True)[:4], [
            {"status": "Searching report.txt"}, {"update": "Found 1 passage to check"},
            {"status": "Searching the web"}, {"update": "Found 1 web result"},
        ])
        self.assertEqual(steps(ids=[], web=True)[0], {"status": "Searching the web"})
        self.search.side_effect = SearchError("Down")
        self.assertIn({"update": "Web search unavailable"}, steps(ids=[key], web=True))


class StreamingTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(app.sessions.clear)
        self.enterContext(patch.object(app, "API_KEY", "test"))
        self.sdk = self.enterContext(patch.object(app, "Anthropic")).return_value.__enter__.return_value
        self.client = self.enterContext(TestClient(app.app, base_url="http://localhost"))
        session = self.client.post("/api/session", headers={"X-Workspace": ""}).json()
        self.client.headers.update({"X-Workspace": session["token"], "Accept": "application/x-ndjson"})

    def upload(self, name, text):
        result = self.client.post("/api/upload", headers={"X-Filename": name}, content=text)
        return result.json()["documents"][-1]["id"]

    def generate(self, action, parts, **data):
        stream = self.sdk.messages.stream.return_value.__enter__.return_value
        stream.text_stream = iter(parts)
        stream.get_final_message.return_value = SimpleNamespace(
            stop_reason="end_turn", content=[SimpleNamespace(type="text", text="".join(parts))])
        response = self.client.post("/api/" + action, json=data)
        self.assertIn("application/x-ndjson", response.headers["content-type"])
        return [json.loads(line) for line in response.iter_lines()]

    def test_real_workflows_stream_then_finalize(self):
        first = self.upload("a.txt", "Revenue $400")
        second = self.upload("b.txt", "Revenue $500")
        for action, data in [
            ("chat", {"ids": [first], "question": "Revenue?"}),
            ("summary", {"ids": [first]}),
            ("compare", {"ids": [first, second]}),
        ]:
            with self.subTest(action=action):
                events = self.generate(action, ["Revenue", " **$400** [S1]."], **data)
                self.assertIn("status", events[0])
                text = [event["html"] for event in events if "html" in event]
                self.assertEqual(events[events.index({"html": text[0]}) - 1], {"status": "Thinking"})
                self.assertIn("Revenue", text[0])
                self.assertNotIn("$400", text[0])
                self.assertIn("<strong>$400</strong>", events[-1]["answer"]["html"])
                self.assertEqual(events[-1]["answer"]["sources"][0]["ref"], "S1")
        self.assertEqual(self.sdk.messages.stream.call_count, 3)
        self.sdk.messages.create.assert_not_called()

    def test_medium_summary_one_call_and_cached_repeat(self):
        key = self.upload("medium.txt", "Revenue rose. " * 1750)
        chunks = ["Totals rose.", "\n\n**Caveats:**\nDo not display."]
        first = self.generate("summary", chunks, ids=[key])
        second = self.generate("summary", chunks, ids=[key])
        self.assertEqual(first[-1], second[-1])
        self.assertEqual(first[-1]["answer"]["text"], "Totals rose.")
        self.sdk.messages.stream.assert_called_once()
        self.sdk.messages.create.assert_not_called()

    def test_intermediate_notes_never_stream(self):
        key = self.upload("long.txt", "Revenue rose. " * 5000)
        self.sdk.messages.create.return_value = SimpleNamespace(
            stop_reason="end_turn", content=[SimpleNamespace(type="text", text="Private intermediate notes [S1]")])
        events = self.generate("summary", ["Sales", " increased [S1]."], ids=[key])
        self.assertIn("part 1 of", events[0]["status"])
        self.assertIn("part 2 of", events[1]["update"])
        self.assertNotIn("Private intermediate notes", str(events))
        self.assertIn("Sales increased.", events[-1]["answer"]["text"])


if __name__ == "__main__":
    unittest.main()
