"""商品接口回归测试，使用临时归档和本机 HTTP 服务，不访问电商网站。"""
import gzip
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
                                  AUTO_WATCHLIST_PATH=None, CACHE=web.TTLCache(),
                                  LIMITER=web.RateLimiter(), _MEDIA_CACHE=web.TTLCache(), _MEDIA_LIMITER=web.RateLimiter(limit=60))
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

    def request(self, path, expected=200, headers=None):
        conn = HTTPConnection(*self.address, timeout=5)
        try:
            conn.request("GET", path, headers=headers or {})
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
            self.assertEqual(item["img"], item["image_url"])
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

    def test_archive_uses_newest_valid_image_without_changing_latest_price(self):
        path = web.HISTORY_DIR / "test.json"
        rows = json.loads(path.read_text(encoding="utf8"))
        # 最新报价无有效图片，前一日只有 img，两天前是旧版字段。
        rows[0].update(img="javascript:alert(1)", image_url="https://bad:port/img")
        rows[1].update(img="//img.alicdn.com/new.jpg")
        rows[3].update(img=" ", image_url="invalid", pict_url="//img.alicdn.com/two.jpg")
        for ordered in (rows, rows[::-1]):
            path.write_text(json.dumps(ordered), encoding="utf8")
            items = {item["id"]: item for item in web.api_goods()[0]}
            self.assertEqual(items["sku-1"]["img"], "https://img.alicdn.com/new.jpg")
            self.assertEqual(items["sku-1"]["current_price"], 90)
            self.assertEqual(items["sku-2"]["img"], "https://img.alicdn.com/two.jpg")
            for item_id, item in items.items():
                detail = web.api_goods_detail(item_id, {}, "local")[0]
                self.assertEqual(item["img"], detail["img"])
                self.assertEqual(item["img"], detail["image_url"])

    def test_cold_list_before_detail_refresh_and_page(self):
        self.serve()
        path = web.HISTORY_DIR / "test.json"
        sample = json.loads(path.read_text(encoding="utf8"))[3:]
        rows = [dict(row, item_id=str(n), response_id=str(n)) for n in range(100000, 100024)
                for row in sample]
        path.write_text(json.dumps(rows), encoding="utf8")
        with patch.object(web.TbkAdapter, "load") as load:
            adapter = load.return_value
            adapter.configured.return_value = True
            adapter.item_info.side_effect = lambda key: [
                {"id": key, "pict_url": "//img.alicdn.com/" + key + ".jpg", "coupon_price": 1}]
            first = self.request("/api/goods")
            self.assertEqual(len(first), 24)
            self.assertEqual(adapter.item_info.call_count, 20)
            self.assertEqual(self.request("/api/goods"), first)
            self.assertEqual(adapter.item_info.call_count, 20)
            more = self.request("/api/goods", headers={
                "X-Goods-Image-Ids": ",".join(it["id"] for it in first[20:])})
            self.assertEqual(adapter.item_info.call_count, 24)
            self.assertEqual([it["id"] for it in more], [it["id"] for it in first])
            for it in more:
                self.assertEqual(it["img"], "https://img.alicdn.com/" + it["id"] + ".jpg")
                self.assertEqual(it["image_url"], it["img"])
                self.assertEqual(it["current_price"], 199.99)
                self.assertNotIn("original_url", it)
            self.assertEqual(self.request("/api/goods/" + more[0]["id"])["img"], more[0]["img"])

    def test_bad_or_unavailable_media_never_breaks_the_list(self):
        path = web.HISTORY_DIR / "test.json"
        text = path.read_text(encoding="utf8").replace("sku-2", "100024")
        path.write_text(text, encoding="utf8")
        with patch.object(web.TbkAdapter, "load") as load:
            adapter = load.return_value
            adapter.configured.return_value = True
            adapter.item_info.side_effect = [TimeoutError(), [{"id": "other", "img": "//img.test/a.jpg"}]]
            for _ in range(2):
                items = {it["id"]: it for it in web.api_goods()[0]}
                self.assertIsNone(items["100024"]["img"])
                self.assertEqual(items["sku-1"]["img"], "https://img.alicdn.com/one.jpg")

    def test_all_includes_zero_one_and_two_quotes_without_fake_history(self):
        self.serve()
        path = web.HISTORY_DIR / "test.json"
        records = json.loads(path.read_text(encoding="utf8"))
        path.write_text(json.dumps(records[:1] + records[3:5]), encoding="utf8")
        watch = web.HISTORY_DIR / "list.txt"
        watch.write_text(json.dumps([
            {"item_id": "sku-1", "name": "已采集"},
            {"item_id": "sku-3", "name": "新手机", "specification": "private"},
        ]), encoding="utf8")
        with patch.object(web, "WATCHLIST_PATH", watch):
            rows = self.request("/api/goods")
            self.assertEqual(len(rows), 3)
            items = {item["id"]: item for item in rows}
            self.assertEqual(items["sku-1"]["current_price"], 90)
            self.assertIsNone(items["sku-3"]["current_price"])
            for key in ("sku-1", "sku-3"):
                detail = self.request("/api/goods/" + key)
                self.assertNotIn("private", str(detail))
                self.assertEqual(detail["history"], [])
                for field in ("min_price", "drop_from_high_pct", "max_price", "avg_price"):
                    self.assertIsNone(detail[field])
            self.assertEqual(len(items["sku-2"]["history"]), 2)
            self.assertEqual(items["sku-2"]["min_price"], 199.99)
            self.assertEqual(self.request("/api/goods?q=sku-3")[0]["id"], "sku-3")
            for tab in ("drop", "low", "high"):
                self.assertEqual(self.request("/api/goods?tab=" + tab), [])

    def test_live_page_keeps_new_and_unranked_and_uses_same_platform_history(self):
        self.serve(handler)
        with patch.object(web.TbkAdapter, "load") as load:
            tb = load.return_value
            tb.configured.return_value = True
            tb.search.return_value = [
                {"id": "sku-1", "name": "水杯", "coupon_price": 85},
                {"id": "567891", "name": "水杯新品", "coupon_price": 55, "img": "//img.test/1.jpg"},
                {"id": "new", "name": "水杯新品未报价"},
            ]
            rows = self.request("/api/goods?source=tb&q=cup&page=2")
            tb.search.assert_called_once_with("cup", page_size=20, page_no=2)
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0]["min_price"], 80)
            self.assertEqual(rows[0]["current_price"], 85)
            self.assertEqual(rows[1]["history"], [])
            self.assertEqual(rows[1]["img"], "https://img.test/1.jpg")
            self.assertIsNone(rows[1]["drop_from_high_pct"])
            self.assertIsNone(rows[2]["current_price"])
            tb.item_info.side_effect = TimeoutError()
            self.assertEqual(self.request("/api/goods/567891?source=tb")["current_price"], 55)
        with patch.object(web.JdAdapter, "load") as load:
            jd = load.return_value
            jd.configured.return_value = True
            jd.jingfen_select.return_value = [{"id": "sku-1", "name": "京东电视", "coupon_price": 123}]
            jd_row = self.request("/api/goods?source=jd&elite=3&page=4")[0]
            self.assertEqual(jd_row["history"], [])
            self.assertEqual(jd_row["elite"], 3)
            detail = self.request("/api/goods/sku-1?source=jd&elite=3&page=4")
            self.assertEqual(detail["name"], "京东电视")
            self.assertIsNone(detail["min_price"])
            jd.jingfen_select.assert_called_once_with(elite_id=3, page_size=20, page_index=4)

    def test_broken_live_page_cannot_hide_the_catalog(self):
        self.serve()
        with patch.object(web.TbkAdapter, "load") as load:
            tb = load.return_value
            tb.configured.return_value = True
            tb.search.side_effect = TimeoutError()
            self.request("/api/goods?source=tb&page=0", 400)
            self.request("/api/goods?source=tb&page=1", 502)
            self.assertEqual(len(self.request("/api/goods")), 2)
            tb.configured.return_value = False
            self.assertEqual(self.request("/api/goods?source=tb&q=abc"), [])

    def test_large_catalog_keeps_identical_json_with_and_without_gzip(self):
        self.serve(handler)
        rows = [{"id": str(i), "name": "测试商品" * 5} for i in range(10000)]
        with patch.object(web, "api_goods", return_value=(rows, {})):
            for accepted, compressed in (("br, gzip", True), ("gzip;q=0", False), ("identity", False)):
                conn = HTTPConnection(*self.address, timeout=5)
                try:
                    conn.request("GET", "/api/goods", headers={"Accept-Encoding": accepted})
                    response = conn.getresponse()
                    body = response.read()
                    self.assertEqual(response.getheader("Vary"), "Accept-Encoding")
                    self.assertEqual(response.getheader("Content-Encoding"), "gzip" if compressed else None)
                    self.assertEqual(len(body), int(response.getheader("Content-Length")))
                    self.assertEqual(json.loads(gzip.decompress(body) if compressed else body), rows)
                finally:
                    conn.close()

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
