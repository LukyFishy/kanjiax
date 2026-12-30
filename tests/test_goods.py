"""商品接口回归测试，使用临时归档和本机 HTTP 服务，不访问电商网站。"""
import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from http.client import HTTPConnection
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

import web
from api.goods import handler
from goods_data import public_url
from price_history import CHINA_TIME, make_observation


class GoodsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        override = patch.multiple(web, HISTORY_DIR=folder, WATCHLIST_PATH=None,
                                  AUTO_WATCHLIST_PATH=None, CACHE=web.TTLCache())
        override.start()
        self.addCleanup(override.stop)
        now = datetime.now(CHINA_TIME)
        rows = []
        for code, name, prices, url in [
            ("sku-1", "青色水杯", [100, 80, 90], "//item.taobao.com/item.htm?id=123456"),
            ("sku-2", "白色耳机", [299, 250, 199.99], "javascript:alert(1)"),
        ]:
            for offset, price in enumerate(reversed(prices)):
                rows.append(make_observation({
                    "platform": "淘宝", "id": code, "name": name, "price": prices[0],
                    "coupon_price": price, "url": url,
                    "pict_url": "//img.alicdn.com/one.jpg" if code == "sku-1" else "",
                }, observed_at=now-timedelta(days=offset)))
        (folder / "test.json").write_text(json.dumps(rows), encoding="utf8")

    def serve(self, server_class=web.Handler):
        server = HTTPServer(("127.0.0.1", 0), server_class)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.address = server.server_address

    def request(self, path, expected=200):
        conn = HTTPConnection(*self.address, timeout=5)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            data = json.loads(response.read())
            self.assertEqual(response.status, expected, data)
            return data
        finally:
            conn.close()

    def test_list_and_details_share_the_same_product(self):
        self.serve()
        items = self.request("/api/goods")
        self.assertIsInstance(items, list)
        self.assertEqual({item["id"] for item in items}, {"sku-1", "sku-2"})
        for item in items:
            self.assertNotIn("original_url", item)
            detail = self.request("/api/goods/" + item["id"])
            self.assertEqual(item, {k: detail[k] for k in item})
            self.assertEqual(detail["current_price"], item["history"][-1]["price"])
            if item["id"] == "sku-1":
                self.assertEqual(detail["min_price"], 80)
                self.assertEqual(detail["drop_from_high_pct"], 10)
                self.assertEqual(detail["image_url"], "https://img.alicdn.com/one.jpg")
                self.assertEqual(detail["original_url"], "https://item.taobao.com/item.htm?id=123456")
            else:
                self.assertIsNone(detail["image_url"])
                self.assertIsNone(detail["original_url"])
                self.assertEqual(detail["min_price"], 199.99)
        self.assertEqual(len(self.request("/api/goods?q=sku-1")), 1)
        self.assertEqual(self.request("/api/goods?q=nonexistent"), [])

    def test_invalid_and_missing_ids(self):
        self.serve()
        for path in ("", "a%2fb", "x%00", "one/two", "sku-1?source=invalid"):
            self.assertIn("error", self.request("/api/goods/" + path, 400))
        self.assertIn("error", self.request("/api/goods/missing", 404))

    def test_vercel_rewrite(self):
        self.serve(handler)
        self.assertEqual(self.request("/api/goods?goods_id=sku-1"), self.request("/api/goods/sku-1"))
        self.assertIsInstance(self.request("/api/goods"), list)

    def test_live_channel_keeps_evidence_scoped_to_the_first_product(self):
        self.serve()
        rows = [{"id": str(i), "product": {"name": str(i), "coupon_price": i}} for i in (1, 2)]
        with patch.object(web, "api_jd", return_value={"ok": True, "data": {
            "ranked": rows, "decision": {"action": "等"}, "evidence": ["证据"]}}):
            self.assertEqual(self.request("/api/goods/2?source=jd")["evidence"], [])
            self.assertEqual(self.request("/api/goods/1?source=jd")["evidence"], ["证据"])
            self.request("/api/goods/3?source=jd", 404)

    def test_untrusted_urls_are_not_product_links(self):
        for url in ("data:text/html,x", "https://taobao.com.evil.test", "https://bad.test\\@jd.com",
                    "https://user@item.taobao.com", "javascript:alert(1)"):
            self.assertIsNone(public_url(url, shop=True))


    def test_legacy_detail_only_fills_its_own_media(self):
        record = {
            "item_id": "x" * 25 + "-" + "y" * 16, "name": "旧归档", "platform": "淘宝",
            "history": [{"date": "2026-12-28", "price": 100}], "current_price": 100,
        }
        with patch.object(web, "get_archive_item", return_value=record), \
                patch.object(web.TbkAdapter, "load") as load:
            adapter = load.return_value
            adapter.configured.return_value = True
            adapter.item_info.return_value = [{"id": "other", "url": "https://item.jd.com/123.html"}]
            params = (record["item_id"], {}, "test")
            self.assertIsNone(web.api_goods_detail(*params)[0]["original_url"])
            adapter.item_info.return_value = [{
                "id": record["item_id"], "pict_url": "//img.alicdn.com/cup.jpg",
                "url": "https://detail.tmall.com/item.htm?id=123456", "coupon_price": 99,
            }]
            detail, status = web.api_goods_detail(*params)
            self.assertEqual(status, 200)
            self.assertEqual(detail["original_url"], "https://detail.tmall.com/item.htm?id=123456")
            self.assertEqual(detail["current_price"], 100)
            self.assertEqual(detail["image_url"], "https://img.alicdn.com/cup.jpg")
