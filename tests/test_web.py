"""web.py 离线单元测试：京东决策复用与 watchlist 管理接口。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import web
from adapter import TbkAdapter
from jd_adapter import JdAdapter


class FakeTbk:
    def configured(self):
        return True

    def item_info(self, item_id):
        return [{
            "id": item_id,
            "name": f"测试商品-{item_id}",
            "platform": "淘宝",
            "price": 199,
            "coupon_price": 129,
            "price_source": "final_promotion_price",
            "promotions": ["满100减20"],
        }]


class WebApiTests(unittest.TestCase):
    def test_status_checks_jd_env_via_load(self):
        with patch.object(TbkAdapter, "load", return_value=FakeTbk()), \
                patch.object(JdAdapter, "load", return_value=JdAdapter("k", "s")):
            result = web.api_status()
        self.assertEqual(result, {"ok": True, "tbk": True, "jd": True})

    def test_watchlist_add_delete_and_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            watchlist_path = Path(folder) / "watchlist.json"
            with patch.object(web, "WATCHLIST_PATH", watchlist_path):
                self.assertEqual(web.api_watchlist()["data"]["items"], [])

                # 只填规格不填优惠条件应被拦截
                bad = web.api_watchlist_add({
                    "item_id": "12345",
                    "name": "耳机",
                    "specification": "黑色",
                    "eligibility": "",
                })
                self.assertFalse(bad["ok"])

                # 支持淘宝链接解析出 item_id
                added = web.api_watchlist_add({
                    "item_id": "https://item.taobao.com/item.htm?id=987654",
                    "name": "保温杯",
                    "specification": "500ml 白色",
                    "eligibility": "普通用户",
                })
                self.assertTrue(added["ok"])
                self.assertEqual(added["data"]["items"][0]["item_id"], "987654")

                # 重复添加应拦截
                dup = web.api_watchlist_add({"item_id": "987654", "name": "保温杯"})
                self.assertFalse(dup["ok"])

                # 持久化检查
                saved = json.loads(watchlist_path.read_text(encoding="utf-8"))
                self.assertEqual(len(saved), 1)

                # 删除
                deleted = web.api_watchlist_delete({"item_id": "987654"})
                self.assertTrue(deleted["ok"])
                self.assertEqual(deleted["data"]["items"], [])

                missing = web.api_watchlist_delete({"item_id": "987654"})
                self.assertFalse(missing["ok"])

    def test_watchlist_collect_writes_sqlite(self):
        with tempfile.TemporaryDirectory() as folder:
            watchlist_path = Path(folder) / "watchlist.json"
            db_path = Path(folder) / "prices.sqlite3"
            watchlist_path.write_text(
                json.dumps([{"item_id": "abc123", "name": "测试耳机", "specification": "标准版", "eligibility": "普通用户"}]),
                encoding="utf-8",
            )
            with patch.object(web, "WATCHLIST_PATH", watchlist_path), \
                    patch.object(web, "PRICE_DB_PATH", db_path), \
                    patch.object(TbkAdapter, "load", return_value=FakeTbk()):
                res = web.api_watchlist_collect({})
            self.assertTrue(res["ok"])
            self.assertEqual(res["data"]["succeeded"], 1)
            self.assertEqual(res["data"]["failed"], 0)
            self.assertTrue(db_path.is_file())

    def test_watchlist_review_and_failed_collection(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(web, "WATCHLIST_PATH", Path(folder, "watchlist.json")), \
                patch.object(web, "PRICE_DB_PATH", Path(folder, "prices.sqlite3")), \
                patch.object(TbkAdapter, "load", return_value=FakeTbk()):
            item = {"item_id": "12345", "name": "测试耳机"}
            web.api_watchlist_add(item)
            pending = web.api_watchlist_collect()["data"]["results"][0]
            self.assertEqual(pending["history"], 0)
            self.assertEqual(pending["observation"]["promotions"], ["满100减20"])
            item["specification"] = "黑色"
            self.assertFalse(web.api_watchlist_update(item)["ok"])
            item["eligibility"] = "普通会员"
            updated = web.api_watchlist_update(item)
            self.assertEqual(updated["data"]["items"], [item])
            self.assertEqual(web.api_watchlist_collect()["data"]["results"][0]["history"], 1)
            with patch.object(FakeTbk, "item_info", return_value=[]):
                failed = web.api_watchlist_collect()
            self.assertFalse(failed["ok"])
            self.assertEqual(failed["data"]["failed"], 1)
            self.assertEqual(failed["data"]["succeeded"], 0)

    def test_api_item_passes_product_id_and_response_id_to_reference_history(self):
        item_id = "A" * 20 + "-" + "B" * 12
        product = {
            "id": item_id,
            "response_id": "reencoded-response-id",
            "name": "测试商品",
            "platform": "淘宝",
            "price": 199,
            "coupon_price": 129,
            "price_source": "final_promotion_price",
            "promotions": [],
        }

        class FakeItem:
            def configured(self):
                return True

            def item_info(self, requested):
                return [dict(product)]

        with patch.object(TbkAdapter, "load", return_value=FakeItem()), \
                patch("web.reference_history", return_value=[{"date": "2026-12-20", "price": 129}]) as ref:
            result = web.api_item({"id": [item_id]})
        self.assertTrue(result["ok"])
        ref.assert_called_once_with(web.HISTORY_DIR, item_id, response_id="reencoded-response-id")

    def test_api_jd_uses_shared_decision(self):
        adapter = JdAdapter("k", "s")
        sample = [{
            "id": "1001",
            "name": "降噪耳机",
            "platform": "京东",
            "price": 200,
            "coupon_price": 100,
            "commission_rate": 10,
            "volume": 500,
            "comments": 2000,
            "good_rate": 98,
            "category_id": "999",
            "promotions": ["满200减100元"],
        }]
        with patch.object(JdAdapter, "load", return_value=adapter), \
                patch.object(adapter, "jingfen_select", return_value=sample):
            res = web.api_jd({"elite": ["1"]})
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"]["decision"]["action"], "买")
        self.assertTrue(any("满200减100元" in e for e in res["data"]["evidence"]))

    def test_vercel_api_handlers_are_loadable(self):
        import importlib
        import importlib.util
        import sys

        root_dir = Path(__file__).resolve().parents[1]
        api_dir = root_dir / "api"
        self.assertTrue((root_dir / "vercel.json").is_file())
        # 验证从项目根目录（Vercel 运行时方式）可直接导入
        for name in ("status", "tbk", "item", "jd", "deals", "go"):
            mod = importlib.import_module(f"api.{name}")
            self.assertTrue(callable(mod.handler))
        # 验证从 api/ 目录也可直接导入
        sys.path.insert(0, str(api_dir))
        try:
            for name in ("status", "tbk", "item", "jd", "deals", "go"):
                spec = importlib.util.spec_from_file_location(f"api_{name}", api_dir / f"{name}.py")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                self.assertTrue(callable(module.handler))
        finally:
            sys.path.remove(str(api_dir))

    def test_health_and_server_args_env(self):
        self.assertEqual(web.api_health(), {"ok": True})
        with patch.dict("os.environ", {"HOST": "0.0.0.0", "PORT": "10000"}, clear=False):
            host, port, open_browser = web.parse_server_args(["--no-browser"])
        self.assertEqual((host, port, open_browser), ("0.0.0.0", 10000, False))
        self.assertEqual(web.parse_server_args(["--port=9090", "--no-browser"]), ("127.0.0.1", 9090, False))
        self.assertTrue((Path(__file__).resolve().parents[1] / "render.yaml").is_file())

    def test_taobao_item_id_supports_mobile_urls_and_rejects_blank_id(self):
        self.assertEqual(
            web.taobao_item_id("https://h5.m.taobao.com/awp/core/detail.htm?id=123456"),
            "123456",
        )
        self.assertEqual(
            web.taobao_item_id("https://detail.m.tmall.com/item.htm?id=654321"),
            "654321",
        )
        with self.assertRaises(ValueError):
            web.taobao_item_id("https://item.taobao.com/item.htm?id=%20%20")

    def test_adapter_credentials_strip_whitespace_and_use_cst_timestamp(self):
        self.assertFalse(TbkAdapter("  ", "secret", "1").configured())
        self.assertFalse(JdAdapter("  ", "secret").configured())
        adapter = TbkAdapter(" k ", " s ", " 1 ")
        self.assertEqual((adapter.app_key, adapter.app_secret, adapter.adzone_id), ("k", "s", "1"))
        captured = {}

        def fake_fetch(req, *, service):
            captured["url"] = req.full_url
            return {}

        with patch("adapter.fetch_json", fake_fetch):
            adapter._call("taobao.test", {})
        from datetime import datetime
        from urllib.parse import parse_qs, urlsplit
        from adapter import CST
        ts = parse_qs(urlsplit(captured["url"]).query)["timestamp"][0]
        parsed_ts = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=CST)
        self.assertLess(abs((datetime.now(CST) - parsed_ts).total_seconds()), 10)

    def test_frontend_scripts_security_and_regressions(self):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("需要 Node.js 校验前端脚本")
        root = Path(__file__).resolve().parents[1]
        script = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");

// 1. 检查 index.html 关键函数与状态修复
const idxHtml = fs.readFileSync(process.argv[1], "utf8");
const idxStart = idxHtml.indexOf("<script>") + "<script>".length;
const idxEnd = idxHtml.lastIndexOf("</script>");
const idxCode = idxHtml.slice(idxStart, idxEnd);
// 语法检查 + 提取纯函数测试
const sandbox = {
  document: {
    getElementById: () => ({ innerHTML: "", textContent: "", classList: { add(){}, remove(){}, contains(){ return false; } }, addEventListener(){}, querySelector(){ return null; }, focus(){}, showModal(){}, close(){} }),
    querySelector: () => ({ addEventListener(){} }),
    addEventListener: () => {},
    title: "",
  },
  window: { scrollTo(){}, scrollY: 0 },
  location: { protocol: "file:" },
  fetch: async () => ({ ok: false, status: 500, text: async () => "" }),
  URL,
};
vm.runInNewContext(idxCode + "\nthis.__test = { isTaobaoItemInput, fixLiveImg, productArt, liveRowHTML, renderReferenceHistory, openItem, state, livePath };", sandbox);
const t = sandbox.__test;
assert.equal(t.isTaobaoItemInput("xWbeg99sktqad9x5yOiQbxsAt9-djGP3KNH0Pkr4wRvHW3"), true);
assert.equal(t.isTaobaoItemInput("123456"), true);
assert.equal(t.isTaobaoItemInput("降噪耳机"), false);
assert.equal(t.fixLiveImg("javascript:alert(1)"), "");
assert.equal(t.fixLiveImg("//img.alicdn.com/a.jpg"), "https://img.alicdn.com/a.jpg");
for(const url of ["https://", "https://bad:port/img", "https://x y/img", "https://a@b/img", "/relative.png", "data:image/png,x"]){
  assert.equal(t.fixLiveImg(url), "");
}
const goods = {img:"//img.test/a.jpg", image_url:"https://img.test/b.jpg",name:"耳机"};
assert.ok(t.productArt(goods).includes('src="https://img.test/a.jpg"'));
assert.ok(t.productArt(goods,true).includes('src="https://img.test/a.jpg"'));
assert.ok(t.productArt({...goods,img:" "}).includes('src="https://img.test/b.jpg"'));
assert.ok(t.productArt({img:"javascript:alert(1)"}).includes("assets/placeholder.svg"));
const rowHtml = t.liveRowHTML({ platform: "淘宝", name: "耳机", price: 100, coupon_price: 80, discount_pct: 20, product: { nick: '<img src=x onerror=alert(1)>' } }, 0);
assert.ok(!rowHtml.includes("<img src=x"));
assert.ok(rowHtml.includes("&lt;img src=x"));
const histHtml = t.renderReferenceHistory([{ date: "2026-12-20", price: 100 }, { date: "2026-12-21", price: 110 }, { date: "2026-12-22", price: 120 }]);
assert.ok(!histHtml.includes("¥¥"));
// JD state.evidence 不应被查看第 2 件商品清空
t.state.items = [
  { platform: "京东", id: "1", name: "A", price: 100, coupon_price: 60, discount_pct: 40, product: {} },
  { platform: "京东", id: "2", name: "B", price: 100, coupon_price: 90, discount_pct: 10, product: {} },
];
t.state.decision = { action: "买", reason: "ok" };
t.state.evidence = ["证据1"];
t.openItem(1);
assert.equal(JSON.stringify(t.state.evidence), JSON.stringify(["证据1"]));
assert.equal(sandbox.location.hash, "#/goods/2?source=jd&elite=1");
t.openItem(0);
assert.equal(sandbox.location.hash, "#/goods/1?source=jd&elite=1");

// 2. 检查 web.html 脚本语法与 fixImg 安全校验
const webHtml = fs.readFileSync(process.argv[2], "utf8");
const wStart = webHtml.indexOf("<script>") + "<script>".length;
const wEnd = webHtml.lastIndexOf("</script>");
const webCode = webHtml.slice(wStart, wEnd);
new vm.Script(webCode);
assert.ok(webCode.includes('if (!kw) return { ok: false, error: "请输入搜索关键词" };'));
"""
        subprocess.run(["node", "-e", script, str(root / "index.html"), str(root / "web.html")], check=True)


if __name__ == "__main__":
    unittest.main()
