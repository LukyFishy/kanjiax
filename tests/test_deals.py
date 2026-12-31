"""每日好价榜、归档索引缓存与前端价格走势图的离线单元测试。"""

import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import web
from adapter import TbkAdapter
from price_history import (
    get_archive_item,
    history_summary_for_item,
    load_archive_index,
    reference_history,
    summarize_archive_deals,
)


def _write_archive(folder, name, rows):
    Path(folder, name).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")


class ArchiveDealsTests(unittest.TestCase):
    def _build_fixture(self, folder):
        # item-drop: 3 天内从 200 降到 100（低位 + 降幅 50%）
        # item-high: 3 天内从 100 涨到 130（高位 + 高于低点 30%）
        # item-short: 只有 2 天（不足 3 天，不进入可比榜单）
        day_rows = {
            "2026-12-20T100000-000001.json": [
                {"platform": "淘宝", "item_id": "item-drop", "response_id": "resp-drop-1",
                 "title": "降价蓝牙耳机", "listed_price": 250, "checkout_price": 200,
                 "promotions": ["满200减30"], "observed_at": "2026-12-20T10:00:00+08:00"},
                {"platform": "淘宝", "item_id": "item-high", "response_id": "resp-high-1",
                 "title": "涨价保温杯", "listed_price": 150, "checkout_price": 100,
                 "promotions": [], "observed_at": "2026-12-20T10:00:00+08:00"},
                {"platform": "淘宝", "item_id": "item-short", "response_id": "resp-short-1",
                 "title": "两天记录商品", "listed_price": 80, "checkout_price": 60,
                 "promotions": [], "observed_at": "2026-12-20T10:00:00+08:00"},
            ],
            "2026-12-21T100000-000001.json": [
                {"platform": "淘宝", "item_id": "item-drop", "response_id": "resp-drop-2",
                 "title": "降价蓝牙耳机", "listed_price": 250, "checkout_price": 150,
                 "promotions": ["满200减50"], "observed_at": "2026-12-21T10:00:00+08:00"},
                {"platform": "淘宝", "item_id": "item-high", "response_id": "resp-high-2",
                 "title": "涨价保温杯", "listed_price": 150, "checkout_price": 115,
                 "promotions": [], "observed_at": "2026-12-21T10:00:00+08:00"},
                {"platform": "淘宝", "item_id": "item-short", "response_id": "resp-short-2",
                 "title": "两天记录商品", "listed_price": 80, "checkout_price": 55,
                 "promotions": [], "observed_at": "2026-12-21T10:00:00+08:00"},
            ],
            "2026-12-22T100000-000001.json": [
                {"platform": "淘宝", "item_id": "item-drop", "response_id": "resp-drop-3",
                 "title": "降价蓝牙耳机", "listed_price": 250, "checkout_price": 100,
                 "promotions": ["立减100"], "observed_at": "2026-12-22T10:00:00+08:00"},
                {"platform": "淘宝", "item_id": "item-high", "response_id": "resp-high-3",
                 "title": "涨价保温杯", "listed_price": 150, "checkout_price": 130,
                 "promotions": [], "observed_at": "2026-12-22T10:00:00+08:00"},
            ],
        }
        hist_dir = Path(folder, "history")
        hist_dir.mkdir()
        for name, rows in day_rows.items():
            _write_archive(hist_dir, name, rows)

        wl = Path(folder, "watchlist.json")
        wl.write_text(json.dumps([{"item_id": "item-high", "name": "涨价保温杯"}]), encoding="utf-8")
        auto = Path(folder, "watchlist_auto.json")
        auto.write_text(
            json.dumps([{"item_id": "item-drop", "name": "降价蓝牙耳机", "source_keyword": "蓝牙耳机"}]),
            encoding="utf-8",
        )
        return hist_dir, wl, auto

    def test_index_caches_and_rebuilds_when_archive_changes(self):
        today = date(2026, 12, 23)
        with tempfile.TemporaryDirectory() as folder:
            hist_dir, _, _ = self._build_fixture(folder)
            idx1 = load_archive_index(hist_dir, today=today)
            idx2 = load_archive_index(hist_dir, today=today)
            self.assertIs(idx1, idx2)

            # 新增归档文件后应自动失效重建
            _write_archive(hist_dir, "2026-12-23T100000-000001.json", [
                {"platform": "淘宝", "item_id": "item-drop", "response_id": "resp-drop-4",
                 "title": "降价蓝牙耳机", "listed_price": 250, "checkout_price": 90,
                 "promotions": [], "observed_at": "2026-12-23T10:00:00+08:00"},
            ])
            hist = reference_history(hist_dir, "resp-drop-4", today=today)
            self.assertEqual([h["price"] for h in hist], [90])
            full = reference_history(hist_dir, "item-drop", today=today)
            self.assertEqual([h["price"] for h in full], [200, 150, 100, 90])

    def test_summarize_deals_tabs_filters_and_single_item(self):
        today = date(2026, 12, 23)
        with tempfile.TemporaryDirectory() as folder:
            hist_dir, wl, auto = self._build_fixture(folder)
            drop = summarize_archive_deals(
                hist_dir, tab="drop", watchlist_path=wl, auto_watchlist_path=auto, today=today
            )
            self.assertEqual(drop["stats"]["total_tracked"], 3)
            self.assertEqual(drop["stats"]["comparable_count"], 2)
            self.assertEqual(drop["stats"]["dropped_count"], 1)
            self.assertEqual(drop["stats"]["low_count"], 1)
            self.assertEqual(drop["stats"]["high_count"], 1)
            self.assertEqual(drop["stats"]["latest_date"], "2026-12-22")
            self.assertEqual([it["item_id"] for it in drop["items"]], ["item-drop"])
            self.assertEqual(drop["items"][0]["drop_from_high_pct"], 50.0)
            self.assertEqual(drop["items"][0]["category"], "数码")
            self.assertEqual(drop["items"][0]["decision"]["action"], "买")
            self.assertEqual(
                [c["name"] for c in drop["stats"]["categories"]],
                ["穿搭", "美食", "数码", "居家", "美妆", "户外", "运动", "新品", "母婴"],
            )

            high = summarize_archive_deals(
                hist_dir, tab="high", watchlist_path=wl, auto_watchlist_path=auto, today=today
            )
            self.assertEqual([it["item_id"] for it in high["items"]], ["item-high"])
            self.assertEqual(high["items"][0]["category"], "居家")
            self.assertEqual(high["items"][0]["decision"]["action"], "等")

            by_cat = summarize_archive_deals(
                hist_dir, tab="all", category="居家", watchlist_path=wl, auto_watchlist_path=auto, today=today
            )
            self.assertEqual([it["item_id"] for it in by_cat["items"]], ["item-high"])

            by_q = summarize_archive_deals(
                hist_dir, tab="all", query="耳机", watchlist_path=wl, auto_watchlist_path=auto, today=today
            )
            self.assertEqual([it["item_id"] for it in by_q["items"]], ["item-drop"])

            single = get_archive_item(
                hist_dir, "item-drop", watchlist_path=wl, auto_watchlist_path=auto, today=today
            )
            self.assertEqual(single["days"], 3)
            self.assertEqual([h["price"] for h in single["history"]], [200, 150, 100])
            self.assertIsNone(get_archive_item(hist_dir, "missing", today=today))

    def test_api_deals_and_tbk_search_history_summary(self):
        today = date(2026, 12, 23)
        with tempfile.TemporaryDirectory() as folder:
            hist_dir, wl, auto = self._build_fixture(folder)
            with patch.object(web, "HISTORY_DIR", hist_dir), \
                    patch.object(web, "WATCHLIST_PATH", wl), \
                    patch.object(web, "AUTO_WATCHLIST_PATH", auto), \
                    patch("price_history.datetime") as mock_dt:
                from datetime import datetime
                from price_history import CHINA_TIME
                mock_dt.now.return_value = datetime(2026, 12, 23, 12, 0, tzinfo=CHINA_TIME)
                mock_dt.fromisoformat.side_effect = datetime.fromisoformat

                res = web.api_deals({"tab": ["drop"], "limit": ["10"]})
                self.assertTrue(res["ok"])
                self.assertEqual(len(res["data"]["items"]), 1)

                one = web.api_deals({"item_id": ["item-drop"]})
                self.assertTrue(one["ok"])
                self.assertEqual(one["data"]["current_price"], 100)

                missing = web.api_deals({"item_id": ["non-existent"]})
                self.assertFalse(missing["ok"])

                # 校验淘宝搜索结果附加 history_summary
                adapter = TbkAdapter("k", "s", "1")
                fake_products = [{
                    "id": "item-drop",
                    "name": "降价蓝牙耳机",
                    "platform": "淘宝",
                    "category": "蓝牙耳机",
                    "price": 250,
                    "coupon_price": 100,
                    "volume": 30,
                    "commission_rate": 5,
                    "url": "",
                }]
                with patch.object(TbkAdapter, "load", return_value=adapter), \
                        patch.object(adapter, "search", return_value=fake_products):
                    tbk_res = web.api_tbk({"kw": ["蓝牙耳机"]})
                self.assertTrue(tbk_res["ok"])
                summary = tbk_res["data"]["ranked"][0]["history_summary"]
                self.assertEqual(summary["days"], 3)
                self.assertEqual(summary["position"], "低位")

            hs = history_summary_for_item(hist_dir, "item-short", 55, today=today)
            self.assertEqual(hs["days"], 2)
            self.assertEqual(hs["position"], "待判断")

    def test_resolve_shopping_url_and_security(self):
        # 纯数字淘宝 ID 与京东 SKU 直达商品页
        self.assertEqual(
            web.resolve_shopping_url({"item_id": ["123456789"], "platform": ["淘宝"]}, allow_api=False),
            "https://item.taobao.com/item.htm?id=123456789",
        )
        self.assertEqual(
            web.resolve_shopping_url({"item_id": ["100012345"], "platform": ["京东"]}, allow_api=False),
            "https://item.jd.com/100012345.html",
        )
        # 动态 ID 无凭证时回退官方搜索页
        fallback = web.resolve_shopping_url(
            {"item_id": ["abc-def"], "title": ["大运河洗衣皂"], "platform": ["淘宝"]},
            allow_api=False,
        )
        self.assertTrue(fallback.startswith("https://s.taobao.com/search?q="))

        # 动态 ID 有凭证且接口返回合法淘宝/天猫商品页时直达
        class FakeShopTbk:
            def configured(self):
                return True

            def item_info(self, item_id):
                return [{"id": item_id, "name": "洗衣皂", "url": "//detail.tmall.com/item.htm?id=998877"}]

        web.CACHE._data.clear()
        with patch.object(TbkAdapter, "load", return_value=FakeShopTbk()):
            direct = web.resolve_shopping_url({"item_id": ["dyn-item-1"], "platform": ["淘宝"]})
        self.assertEqual(direct, "https://detail.tmall.com/item.htm?id=998877")

        # 拒绝开放重定向到非电商域名
        self.assertFalse(web._is_allowed_shop_url("https://evil.example.com/phish"))
        self.assertFalse(web._is_allowed_shop_url("javascript:alert(1)"))
        self.assertTrue(web._is_allowed_shop_url("https://item.taobao.com/item.htm?id=1"))

    def test_frontend_deals_and_charts_render_safely(self):
        if not shutil.which("node"):
            self.skipTest("需要 Node.js 校验前端脚本")
        root = Path(__file__).resolve().parents[1]
        script = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");

const idxHtml = fs.readFileSync(process.argv[1], "utf8");
const idxCode = idxHtml.slice(idxHtml.indexOf("<script>") + 8, idxHtml.lastIndexOf("</script>"));
const sandbox = {
  document: {
    getElementById: () => ({ innerHTML: "", textContent: "", classList: { add(){}, remove(){}, contains(){ return false; } }, addEventListener(){}, querySelector(){ return null; }, focus(){}, showModal(){}, close(){} }),
    querySelector: () => ({ addEventListener(){} }),
    addEventListener: () => {},
    title: "",
  },
  window: { scrollTo(){}, scrollY: 0 },
  location: { protocol: "http:" },
  fetch: async () => ({ ok: false, status: 500, text: async () => "" }),
  URL,
  URLSearchParams,
};
vm.runInNewContext(idxCode + "\nthis.__t = { renderLivePriceChart, sparklineSVG, renderHome, renderDealDetail, liveRowHTML, shopLinkFor, apiStatus, state, viewLabels };", sandbox);
const t = sandbox.__t;

// 0. 首页即为「推荐页」，不含「每日好价」，且包含 9 大分类
assert.equal(t.viewLabels.home, "推荐页");
assert.ok(!idxHtml.includes("每日好价"));
const homeCheck = t.renderHome();
for (const c of ["穿搭", "美食", "数码", "居家", "美妆", "户外", "运动", "新品", "母婴"]) {
  assert.ok(idxHtml.includes(c), "missing category " + c);
}

// 1. SVG 走势图（含 3 天记录）
const svg = t.renderLivePriceChart([
  { date: "2026-12-20", price: 200 },
  { date: "2026-12-21", price: 150 },
  { date: "2026-12-22", price: 100 },
], 100);
assert.ok(svg.includes("<svg"));
assert.ok(svg.includes("低位 ¥100"));
const fractionalHistory = [
  {date:"2026-12-26",price:1.51}, {date:"2026-12-27",price:5.7}, {date:"2026-12-28",price:1.61}
];
assert.ok(t.renderLivePriceChart(fractionalHistory, null).includes("中段 ¥1.61"));

// 2. 推荐页与商品名片进入站内详情（含 XSS 转义）
t.apiStatus.checked = true;
t.apiStatus.available = true;
t.state.dealsStats = { total_tracked: 10, comparable_count: 8, dropped_count: 2, low_count: 5, high_count: 1, latest_date: "2026-12-28", categories: [{ name: "<b>耳机</b>", count: 2 }] };
t.state.dealsItems = [{
  id: "id-1", name: "<script>x</script>耳机", platform: "淘宝", category: "<b>耳机</b>",
  listed_price: 250, current_price: 100, min_price: 100, max_price: 200, avg_price: 150,
  days: 3, position: "低位", distance_to_low_pct: 0, drop_from_high_pct: 50,
  promotions: ["满200减100"], updated_at: "2026-12-28T10:00:00+08:00", review_status: "待核对",
  decision: { action: "买", label: "当前有折扣", reason: "可入手" },
  history: [{ date: "2026-12-20", price: 200 }, { date: "2026-12-21", price: 150 }, { date: "2026-12-22", price: 100 }],
}];
t.state.dealsMatched = 1;
const homeHtml = t.renderHome();
assert.ok(homeHtml.includes("点击商品查看详情"));
assert.ok(homeHtml.includes('data-save="0"'));
assert.ok(homeHtml.includes("assets/placeholder.svg"));
assert.ok(homeHtml.includes("assets/hero.webp"));
assert.ok(homeHtml.includes('href="#/goods/id-1"'));
assert.ok(!homeHtml.includes('target="_blank"'));
assert.ok(homeHtml.includes('data-deal-idx="0"'));
assert.ok(!homeHtml.includes("<script>x</script>"));
assert.ok(homeHtml.includes("&lt;script&gt;x&lt;/script&gt;"));

t.state.dealItem = {...t.state.dealsItems[0], original_url:"https://item.taobao.com/item.htm?id=123456"};
assert.equal(t.shopLinkFor({original_url:"javascript:alert(1)"}),"");
assert.equal(t.shopLinkFor({original_url:"https://taobao.com.example.org/x"}),"");
const detailHtml = t.renderDealDetail();
assert.ok(detailHtml.includes("前往原商品官网"));
assert.ok(detailHtml.includes('data-save="detail"'));
assert.equal(detailHtml.split('target="_blank"').length, 2);
assert.ok(detailHtml.includes('href="https://item.taobao.com/item.htm?id=123456"'));
assert.ok(detailHtml.includes("<svg"));

// 3. 搜索行也使用内部详情链接 + 历史徽标
const rowHtml = t.liveRowHTML({
  id:"123456", platform: "淘宝", name: "测试", price: 200, coupon_price: 100, discount_pct: 50,
  url: "https://item.taobao.com/item.htm?id=123456",
  product: {},
  history_summary: { days: 5, min: 100, max: 180, position: "低位", distance_to_low_pct: 0 },
}, 0);
assert.ok(rowHtml.includes("近30天低位 · 5天"));
assert.ok(rowHtml.includes('href="#/goods/123456?source=tb"'));
assert.ok(!rowHtml.includes('target="_blank"'));

// 4. web.html 走势图语法与商品外链
const webHtml = fs.readFileSync(process.argv[2], "utf8");
const webCode = webHtml.slice(webHtml.indexOf("<script>") + 8, webHtml.lastIndexOf("</script>"));
new vm.Script(webCode);
assert.ok(webCode.includes("function renderHistoryChart("));
"""
        subprocess.run(["node", "-e", script, str(root / "index.html"), str(root / "web.html")], check=True)


if __name__ == "__main__":
    unittest.main()
