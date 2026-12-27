"""Cross-layout browser checks with a fresh, local HTTP fixture."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from qa_engine.runner import launch
from qa_engine.site import origin, visit


PAGES = {
    "/": '<h1>Welcome</h1><a href="/help">Help</a>',
    "/help": '<h1>Support center</h1>',
    "/responsive": """<style>@media(max-width:600px){nav{display:none}}
        @media(min-width:601px){button{display:none}}</style>
        <button onclick="document.querySelector('nav').style.display='block'">Menu</button>
        <nav><a href="/help">Help</a></nav>""",
    "/spa": """<button role="tab" onclick="setTimeout(() => document.querySelector('main')
        .textContent='Recent orders',400)">Orders</button><main></main>""",
    "/search": """<label>Search<input type="search" oninput="document.querySelector('p')
        .textContent=this.value==='blue'?'Blue shoes':'No results'"></label><p></p>""",
    "/iframe": '<iframe src="/help"></iframe>',
    "/shadow": """<div id="widget"></div><script>document.querySelector('#widget')
        .attachShadow({mode:'open'}).innerHTML='<a href="/help">Help</a>'</script>""",
    "/login": '<label>Password<input type="password"></label>',
    "/ambiguous": '<a href="/help">Help</a><a href="/help">Help</a>',
    "/canvas": '<canvas></canvas>',
    "/write": '<form method="post"><button type="submit">Submit</button></form>',
    "/external": '<a href="https://example.invalid/">Help</a>',
    "/private": '<input aria-label="Search" value="Private input value"><h1>Home</h1>',
}


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in PAGES:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(PAGES[self.path].encode())

    def log_message(self, *args):
        pass


class WebsiteChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.playwright = sync_playwright().start()
        cls.browser = launch(cls.playwright, None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def check(self, path, expected="Support center", **options):
        args = SimpleNamespace(command="check", expect=expected, via=[], go_to=None, search=None,
                               width=1280, watch=False)
        vars(args).update(options)
        return visit(self.browser, self.url + path, args, "head")

    def test_link_and_responsive_menu(self):
        for page, width, path in (("/", 1280, ["Help"]), ("/responsive", 390, ["Menu", "Help"]),
                                  ("/responsive", 1280, ["Help"])):
            with self.subTest(page=page, width=width):
                result = self.check(page, go_to="Help", width=width)
                self.assertEqual(result.status, "PASS")
                self.assertEqual(result.path[1:], path)

    def test_dynamic_tab_and_search(self):
        self.assertEqual(self.check("/spa", "Recent orders", go_to="Orders").status, "PASS")
        self.assertEqual(self.check("/search", "Blue shoes", search=["searchbox:Search", "blue"]).status, "PASS")

    def test_embedded_content(self):
        self.assertEqual(self.check("/iframe").status, "PASS")
        self.assertEqual(self.check("/shadow", go_to="Help").status, "PASS")

    def test_no_guessing_or_automatic_submissions(self):
        for page, options in (("/ambiguous", {"go_to": "Help"}), ("/canvas", {}),
                              ("/external", {"go_to": "Help"}), ("/write", {"via": ["button:Submit"]})):
            with self.subTest(page=page):
                self.assertEqual(self.check(page, **options).status, "BLOCKED")

    def test_login_handoff_and_privacy(self):
        with patch("qa_engine.site.ask") as prompt:
            result = self.check("/login")
        self.assertEqual(result.status, "BLOCKED")
        self.assertIn("Password", result.reason)
        self.assertFalse(result.screenshot)
        prompt.assert_called_once()
        with patch("builtins.print") as output:
            self.check("/private", command="inspect")
        self.assertNotIn("Private input value", str(output.call_args_list))

    def test_focus_keeps_matching_controls_only(self):
        with patch("builtins.print") as output:
            self.check("/", command="inspect", focus="help")
        self.assertIn("link:Help", str(output.call_args_list))
        self.assertNotIn("heading:Welcome", str(output.call_args_list))

    def test_missing_page_has_proof(self):
        result = self.check("/missing")
        self.assertEqual(result.status, "FAIL")
        self.assertIn("404", result.reason)
        self.assertTrue(result.screenshot.startswith(b"\x89PNG"))

    def test_invalid_origins(self):
        for url in ("file:///a", "http://example.com", "https://user:password@example.com"):
            with self.assertRaises(ValueError):
                origin(url)
