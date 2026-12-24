"""Browser tests (TC-33 ... TC-36, TC-41, TC-42): the real page in headless Chromium.

TC-33 and TC-34 are from phase 2; TC-35 and TC-36 (task priority) from phase 3;
TC-41 and TC-42 cover the tabs, the star, search and filter.

These need Playwright, which is NOT required to run Lotodo itself:

    pip install playwright
    python -m playwright install chromium

Without Playwright these tests are reported as "skipped" and everything
else still runs.
"""

import sqlite3
import unittest
from datetime import date, timedelta

from tests.test_api import ServerTestCase

try:
    from playwright.sync_api import expect, sync_playwright
    HAVE_PLAYWRIGHT = True
except ImportError:          # pragma: no cover - depends on the machine
    HAVE_PLAYWRIGHT = False

TIMEOUT_MS = 5000


@unittest.skipUnless(HAVE_PLAYWRIGHT, "Playwright is not installed")
class BrowserCase(ServerTestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        try:
            cls.browser = cls.pw.chromium.launch()
        except Exception as exc:      # browser binary missing
            cls.pw.stop()
            raise unittest.SkipTest(f"Chromium is not available: {exc}")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        super().setUp()
        self.context = self.browser.new_context()
        # The page waits for its web fonts; the tests must not depend on the internet.
        self.context.route("https://fonts.googleapis.com/**", lambda route: route.abort())
        self.page = self.context.new_page()
        self.page.set_default_timeout(TIMEOUT_MS)

    def tearDown(self):
        self.context.close()
        super().tearDown()

    def sign_up(self):
        page = self.page
        page.goto(self.base + "/#signup", wait_until="domcontentloaded")
        form = page.locator("#signup-form")
        expect(form).to_be_visible()
        form.locator("input[name=name]").fill("Sara Rahimi")
        form.locator("input[name=email]").fill("sara@example.com")
        form.locator("input[name=password]").fill("lotus2026")
        form.locator("button[type=submit]").click()
        expect(page.locator("#fab")).to_be_visible()

    def add_task(self, title):
        page = self.page
        page.locator("#fab").click()
        page.locator("#f-title").fill(title)
        page.locator("#save-btn").click()
        expect(page.locator(".task-title", has_text=title)).to_be_visible()


class TestBrowserFlow(BrowserCase):
    def test_tc33_full_flow_in_browser(self):
        """TC-33 [ST] sign up, add, mark done, edit, delete — all through the page."""
        page = self.page
        self.sign_up()

        # empty title is blocked in the browser
        page.locator("#fab").click()
        page.locator("#save-btn").click()
        expect(page.locator("#err-title")).to_have_text("Task title can't be empty.")
        page.locator("#cancel-btn").click()

        self.add_task("Buy lotus seeds")
        task = page.locator(".task", has_text="Buy lotus seeds")

        task.locator(".check").click()
        expect(task).to_have_class("task done")
        expect(page.locator(".nav-count[data-count=completed]")).to_have_text("1")

        task.locator(".task-more").click()
        task.locator(".task-edit").click()
        page.locator("#f-title").fill("Buy lotus seeds (x2)")
        page.locator("#save-btn").click()
        expect(page.locator(".task-title")).to_have_text("Buy lotus seeds (x2)")

        page.reload(wait_until="domcontentloaded")  # still there after reload (stored on the server)
        task = page.locator(".task", has_text="Buy lotus seeds (x2)")
        expect(task).to_have_class("task done")

        task.locator(".task-more").click()
        task.locator(".task-del").click()
        expect(task.locator(".task-del")).to_contain_text("Delete?")
        expect(page.locator("#drawer")).to_be_hidden()
        task.locator(".task-del").click()
        expect(page.locator(".task")).to_have_count(0)


class TestServerUnreachable(BrowserCase):
    def test_tc34_page_recovers_when_server_is_unreachable(self):
        """TC-34 [EG] network failure: error shown, buttons usable, no false 'done' (BUG-04)."""
        page = self.page
        self.sign_up()
        self.add_task("Already saved")
        page.route("**/api/tasks**", lambda route: route.abort())   # server unreachable

        # add: the Save button must come back and the user must be told
        page.locator("#fab").click()
        page.locator("#f-title").fill("Will not be saved")
        page.locator("#save-btn").click()
        expect(page.locator("#toast")).to_contain_text("Can't reach the server")
        expect(page.locator("#save-btn")).to_be_enabled()
        page.locator("#cancel-btn").click()

        # mark done: the optimistic tick must be rolled back
        task = page.locator(".task", has_text="Already saved")
        task.locator(".check").click()
        expect(task).to_have_class("task")
        expect(task.locator(".check")).to_have_attribute("aria-checked", "false")

        # once the server is back, the same action works again
        page.unroute("**/api/tasks**")
        task.locator(".check").click()
        expect(task).to_have_class("task done")


class TestPriorityInBrowser(BrowserCase):
    def stored_priorities(self):
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute("SELECT title, priority FROM tasks ORDER BY id").fetchall()
        finally:
            conn.close()

    def test_tc35_default_priority_in_browser(self):
        """TC-35 [ST] add a task without touching Priority: Medium is stored and listed."""
        self.sign_up()
        self.page.locator("#fab").click()
        expect(self.page.locator("#f-priority .chip[aria-checked=true]")).to_have_text("Medium")
        self.page.locator("#cancel-btn").click()
        self.add_task("Water the lotus")
        expect(self.page.locator(".task .pill")).to_have_text("Medium")
        self.assertEqual(self.stored_priorities(), [("Water the lotus", "Medium")])

    def test_tc36_edit_priority_in_browser(self):
        """TC-36 [ST] change only the priority, Medium -> High: stored, listed, kept after reload."""
        page = self.page
        self.sign_up()
        self.add_task("Repot the lotus")
        task = page.locator(".task", has_text="Repot the lotus")
        task.locator(".task-body").click()
        expect(page.locator("#f-priority .chip[aria-checked=true]")).to_have_text("Medium")
        page.locator("#f-priority .chip", has_text="High").click()
        page.locator("#save-btn").click()
        expect(page.locator(".task .pill")).to_have_text("High")
        self.assertEqual(self.stored_priorities(), [("Repot the lotus", "High")])
        page.reload(wait_until="domcontentloaded")
        expect(page.locator(".task .pill")).to_have_text("High")


class TestTabsAndSearch(BrowserCase):
    def setUp(self):
        super().setUp()
        self.sign_up()
        for title, days, category, priority in (
                ("Old report", -3, "Work", "High"), ("Call the bank", 0, "Personal", "Medium"),
                ("Exam", 5, "Study", "High"), ("Someday", None, None, "Low")):
            due = None if days is None else (date.today() + timedelta(days=days)).isoformat()
            res = self.page.request.post(self.base + "/api/tasks", data={
                "title": title, "due_date": due, "category": category, "priority": priority})
            self.assertEqual(res.status, 201)
        self.page.goto(self.base + "/#/home", wait_until="domcontentloaded")
        self.page.reload(wait_until="domcontentloaded")

    def open_tab(self, view, *titles):
        self.page.locator(f".nav-item[data-view={view}]").click()
        expect(self.page.locator(".task-title")).to_have_text(list(titles))

    def test_tc41_tabs_star_and_completed(self):
        """TC-41 [ST] every task is in the right tab; star and tick move it to theirs."""
        page = self.page
        self.open_tab("today", "Call the bank")
        self.open_tab("upcoming", "Exam")
        self.open_tab("overdue", "Old report")
        self.open_tab("important")
        self.open_tab("home", "Old report", "Call the bank", "Exam", "Someday")
        for stat in ("today", "upcoming", "overdue"):
            expect(page.locator(f"#stat-{stat}")).to_have_text("1")
        page.locator(".task", has_text="Exam").locator(".star").click()
        page.locator(".task", has_text="Old report").locator(".check").click()
        expect(page.locator(".nav-count[data-count=completed]")).to_have_text("1")
        self.open_tab("important", "Exam")
        self.open_tab("completed", "Old report")
        self.open_tab("overdue")

    def test_tc42_search_and_filter(self):
        """TC-42 [ST] search on Home; filter by priority and category on the other tabs."""
        page = self.page
        page.locator("#search-input").fill("EXAM")
        expect(page.locator(".task-title")).to_have_text(["Exam"])
        page.locator("#search-input").fill("nothing like this")
        expect(page.locator("#empty-state")).to_have_text("No tasks match.")
        page.locator("#search-input").fill("")
        expect(page.locator(".task")).to_have_count(4)
        self.open_tab("upcoming", "Exam")
        page.locator("#filter-btn").click()
        page.locator("#filter-pop .chip.work").click()
        expect(page.locator(".task")).to_have_count(0)
        page.locator("#filter-pop .chip.study").click()
        expect(page.locator(".task-title")).to_have_text(["Exam"])
        # a filter must not hide tasks on Home, where it cannot be seen
        self.open_tab("home", "Old report", "Call the bank", "Exam", "Someday")


if __name__ == "__main__":
    unittest.main()
