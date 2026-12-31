"""离线验证扩池、限速和同日补采，不消耗联盟额度。"""
import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import collect_prices as daily
import net
from price_history import archive_observations, make_observation


def product(key):
    return dict(id=key, name=f"商品{key}", platform="淘宝", price=30, coupon_price=20,
                pict_url=f"https://img.example.org/{key}.jpg", promotions=[])


class OfflineAdapter:
    def __init__(self):
        self.search_pages = []
        self.queries = []
        self.request_budget = None

    def configured(self):
        return True

    def request(self):
        # 频率另用虚拟时钟验证，规模测试只检查请求计数。
        if self.request_budget:
            self.request_budget.interval = 0
            self.request_budget.acquire()

    def search(self, keyword, page_size=20, page_no=1):
        self.request()
        self.search_pages.append((keyword, page_no))
        return [product(f"{keyword}-{page_no}-{i}") for i in range(page_size)]

    def item_info(self, key):
        self.request()
        self.queries.append(key)
        return [product(key)]


class ScaleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.history = self.folder / "history"
        self.db = self.folder / "prices.db"
        self.manual = self.folder / "manual.json"
        self.auto = self.folder / "auto.json"
        self.keywords = self.folder / "keywords.json"
        self.adapter = OfflineAdapter()
        self.output = io.StringIO()
        self.keys = [{"keyword": f"品类{i}", "limit": 10} for i in range(101)]
        self.keywords.write_text(json.dumps(self.keys), encoding="utf-8")

    def run_daily(self, target, max_requests=13000):
        args = ["--watchlist", str(self.manual), "--auto-watchlist", str(self.auto),
                "--archive-dir", str(self.history), "--db", str(self.db),
                "--keywords", str(self.keywords), "--strict", "--resume-today",
                "--workers", "4", "--target-total", str(target), "--discovery-pages", "15",
                "--max-requests", str(max_requests)]
        with redirect_stdout(self.output), patch.object(daily, "load_adapter", return_value=self.adapter), \
                patch.dict(os.environ, {"GITHUB_OUTPUT": "", "GITHUB_STEP_SUMMARY": ""}):
            return daily.main(args)

    def test_full_ten_thousand_and_no_duplicate_calls_on_rerun(self):
        self.manual.write_text(json.dumps([{"item_id": f"m{i}"} for i in range(28)]))
        self.auto.write_text(json.dumps([{"item_id": f"a{i}"} for i in range(1000)]))
        self.assertEqual(self.run_daily(10000), 0)
        self.assertEqual(len(self.adapter.search_pages), 898)
        self.assertEqual(self.adapter.search_pages[101], ("品类0", 2))
        self.assertEqual(self.adapter.request_budget.calls, 10898)
        self.assertEqual(len(self.adapter.queries), 10000)
        self.assertEqual(len(set(self.adapter.queries)), 10000)
        auto = json.loads(self.auto.read_text(encoding="utf-8"))
        self.assertEqual(len(auto), 9972)
        path, = self.history.glob("*.json")
        quotes = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual([r["item_id"] for r in quotes],
                         [f"m{i}" for i in range(28)] + [r["item_id"] for r in auto])
        with closing(sqlite3.connect(self.db)) as db:
            count, = db.execute("SELECT COUNT(*) FROM price_observations").fetchone()
        self.assertEqual(count, 10000)
        self.assertEqual(self.run_daily(10000), 0)
        self.assertEqual(self.adapter.request_budget.calls, 0)
        self.assertEqual(list(self.history.glob("*.json")), [path])

    def test_partial_budget_preserves_successes_and_resumes_only_missing(self):
        self.manual.write_text(json.dumps([{"item_id": f"a{i}"} for i in range(8)]))
        self.assertEqual(self.run_daily(8, max_requests=3), 1)
        self.assertEqual(self.adapter.request_budget.calls, 3)
        self.assertEqual(len(self.adapter.queries), 3)
        self.assertEqual(self.run_daily(8), 0)
        self.assertEqual(self.adapter.request_budget.calls, 5)
        self.assertEqual(len(set(self.adapter.queries)), 8)
        quotes = [row for f in self.history.glob("*.json")
                  for row in json.loads(f.read_text(encoding="utf-8"))]
        self.assertEqual(len(quotes), 8)

    def test_dedup_and_changed_specification(self):
        self.manual.write_text(json.dumps([{"item_id": "same", "specification": "A", "eligibility": "B"}]))
        self.auto.write_text(json.dumps([{"item_id": "same"}]))
        archive_observations(self.history, [make_observation(product("same"))])
        self.assertEqual(self.run_daily(2), 0)
        self.assertIn("same", self.adapter.queries)
        self.assertEqual(len(self.adapter.queries), 2)
        self.assertEqual(self.run_daily(2), 0)
        self.assertEqual(self.adapter.request_budget.calls, 0)

    def test_rotating_ids_and_empty_pages(self):
        old = product("old")
        archive_observations(self.history, [make_observation(old)])

        def search(kw, page_size, page_no=1):
            self.adapter.search_pages.append(page_no)
            if page_no > 1:
                return []
            return [dict(old, id="new-id"), product("unique"), product("unique")]
        self.adapter.search = search
        with redirect_stdout(self.output):
            added, _ = daily.discover_products(self.adapter, [{"keyword": "商品", "limit": 10}], {"old"},
                                               pages=15, history_dir=self.history)
        self.assertEqual([row["item_id"] for row in added], ["unique"])
        self.assertEqual(self.adapter.search_pages, [1, 2])

    def test_shared_rate_and_time_limit(self):
        clock = [0.0]

        def advance(delay):
            clock[0] += delay

        with patch.object(daily.time, "monotonic", lambda: clock[0]), patch.object(daily.time, "sleep", advance):
            budget = daily.RequestBudget(2, 1000, 1)
            for _ in range(5):
                budget.acquire()
            self.assertEqual(clock[0], 2.0)
            clock[0] = 60
            with self.assertRaises(daily.BudgetStopped):
                budget.acquire()

    def test_network_retries_share_budget_and_stop_on_429(self):
        budget = daily.RequestBudget(2, 10, 1)
        budget.interval = 0
        rejected = urllib.error.HTTPError("https://test.invalid", 429, "retry later", {}, None)
        with patch("net.urllib.request.urlopen", side_effect=[TimeoutError(), rejected]) as send:
            with self.assertRaises(RuntimeError):
                net.fetch_json("unused", service="test", sleep=lambda _: None, budget=budget)
            with self.assertRaises(daily.BudgetStopped):
                net.fetch_json("unused", service="test", budget=budget)
        self.assertEqual(send.call_count, 2)
        self.assertEqual(budget.calls, 2)

    def test_parallel_requests_with_one_database_writer(self):
        barrier = threading.Barrier(4, timeout=5)

        def query(key):
            barrier.wait()
            return [product(key)]

        self.adapter.item_info = query
        entries = [dict(item_id=str(i), name="", specification="", eligibility="") for i in range(4)]
        with redirect_stdout(self.output):
            saved = daily.collect(entries, self.adapter, self.db, workers=4)
        self.assertTrue(all(item["ok"] for item in saved))
        self.assertEqual([item["item_id"] for item in saved], ["0", "1", "2", "3"])
