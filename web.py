# web.py
# 砍价侠 KanjiaX - 本地网页应用（实时购物决策）
#
# 双击「启动砍价侠.bat」即可启动：自动起本地服务并打开浏览器，
# 在页面里实时查询淘宝 / 京东联盟真实数据，输出 买 / 等 / 换 决策，
# 并支持管理 watchlist.json 每日采集清单与一键采集。
#
# 用法：
#   python web.py               # 启动并自动打开浏览器（默认端口 8765）
#   python web.py --port 9000   # 指定端口
#   python web.py --no-browser  # 不自动打开浏览器
#
# 只依赖 Python 标准库，复用 adapter.py / jd_adapter.py / engine.py / collect_prices.py，
# 凭证从 config.json 读取（密钥只在后端，绝不暴露到页面）。

import argparse
import gzip
import json
import os
import re
import sys
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor, wait
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, unquote, urlsplit, urlparse

from adapter import TbkAdapter, TbkNoResults
from collect_prices import collect as collect_watchlist_prices, load_keywords, load_watchlist
from engine import (analyze_search_results, apply_reference_history, jd_elite_decision, read_price,
                    taobao_price_decision)
from jd_adapter import JdAdapter
from goods_data import goods_record, live_record, media_fields
from price_history import (
    RECOMMEND_CATEGORIES,
    classify_recommend_categories,
    get_archive_item,
    load_archive_index,
    history_summary_for_item,
    reference_history,
    summarize_archive_deals,
    write_json_atomic,
)

DEFAULT_PORT = 8765
MAX_BODY_BYTES = 1024 * 1024
BASE_DIR = Path(__file__).resolve().parent
ASSET_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}
WATCHLIST_PATH = BASE_DIR / "watchlist.json"
AUTO_WATCHLIST_PATH = BASE_DIR / "watchlist_auto.json"
PRICE_DB_PATH = BASE_DIR / "price_history.sqlite3"
HISTORY_DIR = BASE_DIR / "history"
WATCHLIST_LOCK = threading.Lock()


def taobao_item_id(text):
    """从商品 ID 或淘宝/天猫链接里解析出 item_id（与 main.py 逻辑一致）。"""
    raw = text.strip()
    parsed = urlsplit(raw)
    if not parsed.scheme and not parsed.netloc and raw:
        return raw
    if parsed.scheme in {"http", "https"} and parsed.hostname in {
        "uland.taobao.com", "item.taobao.com", "h5.m.taobao.com",
        "detail.tmall.com", "detail.tmall.hk", "detail.m.tmall.com", "detail.m.tmall.hk",
    }:
        item_id = parse_qs(parsed.query).get("id", [""])[0].strip()
        if item_id:
            return item_id
    raise ValueError("请输入淘宝商品 ID 或带 id 参数的淘宝、天猫商品链接")


def _looks_like_item_id(text):
    """判断输入是否像商品 ID（纯数字或联盟动态长 ID），关键词或其它文本返回 False。"""
    raw = str(text or "").strip()
    if not raw:
        return False
    if re.fullmatch(r"\d{6,}", raw):
        return True
    if re.fullmatch(r"[A-Za-z0-9_]{20,}-[A-Za-z0-9_-]{12,}", raw):
        return True
    return False


def _save_watchlist(entries, path=None):
    write_json_atomic(Path(path or WATCHLIST_PATH), entries)


def _read_watchlist(path=None):
    target = Path(path or WATCHLIST_PATH)
    if not target.is_file():
        return []
    return load_watchlist(target)


def api_status(query=None):
    """返回淘宝/京东凭证是否已配置（供前端提示可用能力）。"""
    return {
        "ok": True,
        "tbk": TbkAdapter.load().configured(),
        "jd": JdAdapter.load().configured(),
    }


def api_tbk(query):
    """淘宝关键词搜索 → 划算度排序推荐。"""
    keyword = (query.get("kw", [""])[0]).strip()
    if not keyword:
        return {"ok": False, "error": "请输入搜索关键词"}
    adapter = TbkAdapter.load()
    if not adapter.configured():
        return {"ok": False, "error": "淘宝联盟凭证未配置，请填写 config.json 的 tbk 段"}
    try:
        products = adapter.search(keyword, page_size=20)
    except TbkNoResults:
        return {"ok": False, "error": "没有找到相关商品，换个关键词试试"}
    if not products:
        return {"ok": False, "error": "淘宝联盟未返回匹配商品"}
    result = analyze_search_results(keyword, products, filter_relevance=True)
    result["skipped"] = getattr(products, "skipped", 0)
    for row in result["ranked"]:
        prod = row.get("product") or {}
        summary = history_summary_for_item(
            HISTORY_DIR,
            row.get("id") or prod.get("id"),
            row.get("coupon_price"),
            response_id=prod.get("response_id"),
        )
        if summary:
            row["history_summary"] = summary
    return {"ok": True, "data": result}


def api_item(query):
    """淘宝单品详情 → 买 / 等 / 换 决策。"""
    raw_id = (query.get("id", [""])[0]).strip()
    if not raw_id:
        return {"ok": False, "error": "请输入淘宝商品 ID 或淘宝/天猫商品链接"}
    try:
        item_id = taobao_item_id(raw_id)
    except ValueError:
        return {"ok": False, "error": "请输入淘宝商品 ID 或带 id 参数的淘宝/天猫商品链接"}
    if not raw_id.lower().startswith(("http://", "https://")) and not _looks_like_item_id(item_id):
        return {"ok": False, "error": f"「{raw_id}」看起来是关键词，不是商品 ID 或链接。单品查询请输入淘宝商品 ID 或淘宝/天猫链接，搜索关键词请用「淘宝搜索」"}
    adapter = TbkAdapter.load()
    if not adapter.configured():
        return {"ok": False, "error": "淘宝联盟凭证未配置，请填写 config.json 的 tbk 段"}
    try:
        products = adapter.item_info(item_id)
    except TbkNoResults:
        return {"ok": False, "error": "没有找到这个商品，请确认商品 ID 或链接正确，且该商品参与了淘宝客推广"}
    if not products:
        return {"ok": False, "error": "淘宝联盟未返回此商品的推广数据"}
    product = products[0]
    history = reference_history(HISTORY_DIR, product.get("id") or item_id,
                                response_id=product.get("response_id"))
    decision = apply_reference_history(
        taobao_price_decision(product), history, product.get("coupon_price"))
    return {"ok": True, "data": {"product": product, "decision": decision,
                                 "reference_history": history}}


def api_jd(query):
    """京东京粉精选 → 买 / 等 / 换 决策 + 证据链。"""
    try:
        elite = int((query.get("elite", ["1"])[0]) or "1")
    except ValueError:
        elite = 1
    if elite < 1:
        elite = 1
    adapter = JdAdapter.load()
    if not adapter.configured():
        return {"ok": False, "error": "京东联盟凭证未配置，请填写 config.json 的 jd 段"}
    products = adapter.jingfen_select(elite_id=elite, page_size=20)
    if not products:
        return {"ok": False, "error": "该频道暂无商品，可换一个频道试试"}
    label = f"京东京粉精选 · 频道 {elite}"
    result = analyze_search_results(label, products)
    result["skipped"] = getattr(products, "skipped", 0)
    jd_decision = jd_elite_decision(result["ranked"])
    if not jd_decision:
        result["top"] = None
        result["decision"] = None
        result["evidence"] = []
        return {"ok": True, "data": result}

    result["top"] = jd_decision["top"]
    result["decision"] = jd_decision["decision"]
    result["evidence"] = jd_decision["evidence"]
    return {"ok": True, "data": result}


def api_deals(query=None):
    """基于每日归档的真实历史价：返回降价榜/低位榜/高位预警，或按 item_id 返回单品走势。"""
    query = query or {}
    item_id = (query.get("item_id", [""])[0]).strip()
    if item_id:
        record = get_archive_item(
            HISTORY_DIR,
            item_id,
            watchlist_path=WATCHLIST_PATH,
            auto_watchlist_path=AUTO_WATCHLIST_PATH,
        )
        if record is None:
            return {"ok": False, "error": "归档中未找到该商品的历史报价记录"}
        return {"ok": True, "data": record}

    tab = (query.get("tab", ["all"])[0]).strip() or "all"
    category = (query.get("category", [""])[0]).strip()
    q = (query.get("q", [""])[0]).strip()
    try:
        limit = int((query.get("limit", ["30"])[0]) or "30")
    except ValueError:
        limit = 30
    data = summarize_archive_deals(
        HISTORY_DIR,
        tab=tab,
        category=category,
        query=q,
        limit=limit,
        watchlist_path=WATCHLIST_PATH,
        auto_watchlist_path=AUTO_WATCHLIST_PATH,
    )
    return {"ok": True, "data": data}


ALLOWED_SHOP_DOMAINS = ("taobao.com", "tmall.com", "tmall.hk", "jd.com", "3.cn")


def _is_allowed_shop_url(url):
    """只允许跳转到可信电商域名，防止开放重定向漏洞。"""
    if not url:
        return False
    raw = "https:" + url if str(url).startswith("//") else str(url).strip()
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not host:
        return False
    return any(host == d or host.endswith("." + d) for d in ALLOWED_SHOP_DOMAINS)


def resolve_shopping_url(query, *, allow_api=True):
    """把商品 ID / 标题 / 平台解析为真实购物网站链接（优先直达商品页，无凭证时回退官方搜索页）。"""
    query = query or {}
    item_id = (query.get("item_id", [""])[0]).strip()
    title = (query.get("title", [""])[0]).strip()
    platform = (query.get("platform", ["淘宝"])[0]).strip() or "淘宝"
    is_jd = platform == "京东"

    if item_id:
        if is_jd and re.fullmatch(r"\d+", item_id):
            return f"https://item.jd.com/{item_id}.html"
        if not is_jd and re.fullmatch(r"\d{6,}", item_id):
            return f"https://item.taobao.com/item.htm?id={item_id}"
        if not is_jd and allow_api:
            cache_key = ("go_url", item_id)
            cached = CACHE.get(cache_key)
            if cached and _is_allowed_shop_url(cached):
                return cached
            adapter = TbkAdapter.load()
            if adapter.configured():
                try:
                    products = adapter.item_info(item_id)
                except Exception:
                    products = []
                if products:
                    target = products[0].get("url") or ""
                    if _is_allowed_shop_url(target):
                        full = "https:" + target if target.startswith("//") else target
                        CACHE.set(cache_key, full)
                        return full
                    if not title:
                        title = str(products[0].get("name") or "").strip()
        if not title:
            record = get_archive_item(
                HISTORY_DIR,
                item_id,
                watchlist_path=WATCHLIST_PATH,
                auto_watchlist_path=AUTO_WATCHLIST_PATH,
            )
            if record:
                title = record.get("name") or ""

    if title:
        q = quote_plus(title[:60])
        if is_jd:
            return f"https://search.jd.com/Search?keyword={q}"
        return f"https://s.taobao.com/search?q={q}"
    return "https://www.jd.com/" if is_jd else "https://www.taobao.com/"


def api_watchlist(query=None):
    """查看 watchlist.json 每日采集清单。"""
    entries = _read_watchlist()
    return {"ok": True, "data": {"items": entries, "read_only": read_only()}}


def _write_watchlist_entry(payload, *, update):
    if not isinstance(payload, dict):
        return {"ok": False, "error": "请求格式错误"}
    raw_id = str(payload.get("item_id") or "").strip()
    if not raw_id:
        return {"ok": False, "error": "请输入淘宝商品 ID 或链接"}
    item_id = taobao_item_id(raw_id)
    name = str(payload.get("name") or "").strip()
    specification = str(payload.get("specification") or "").strip()
    eligibility = str(payload.get("eligibility") or "").strip()
    if bool(specification) != bool(eligibility):
        return {"ok": False, "error": "规格与优惠条件必须同时填写或同时留空"}

    entry = {
        "item_id": item_id,
        "name": name,
        "specification": specification,
        "eligibility": eligibility,
    }
    with WATCHLIST_LOCK:
        entries = _read_watchlist()
        index = next((i for i, row in enumerate(entries) if row["item_id"] == item_id), None)
        if update:
            if index is None:
                return {"ok": False, "error": "商品已被移除，请刷新清单"}
            entries[index] = entry
        else:
            if index is not None:
                return {"ok": False, "error": f"商品 {item_id} 已在采集清单中"}
            entries.append(entry)
        _save_watchlist(entries)
    return {"ok": True, "data": {"items": entries}}


def api_watchlist_add(payload):
    return _write_watchlist_entry(payload, update=False)


def api_watchlist_update(payload):
    return _write_watchlist_entry(payload, update=True)


def api_watchlist_delete(payload):
    """从 watchlist.json 移除指定商品。"""
    if not isinstance(payload, dict):
        return {"ok": False, "error": "请求格式错误"}
    item_id = str(payload.get("item_id") or "").strip()
    if not item_id:
        return {"ok": False, "error": "缺少要删除的商品 ID"}
    with WATCHLIST_LOCK:
        entries = _read_watchlist()
        remaining = [entry for entry in entries if entry["item_id"] != item_id]
        if len(remaining) == len(entries):
            return {"ok": False, "error": f"清单中未找到商品 {item_id}"}
        _save_watchlist(remaining)
    return {"ok": True, "data": {"items": remaining}}


def api_watchlist_collect(payload=None):
    """一键触发 watchlist.json 内全部商品的价格采集。"""
    entries = _read_watchlist()
    if not entries:
        return {"ok": False, "error": "采集清单为空，请先添加商品"}
    adapter = TbkAdapter.load()
    if not adapter.configured():
        return {"ok": False, "error": "淘宝联盟凭证未配置，请填写 config.json 的 tbk 段"}
    results = collect_watchlist_prices(entries, adapter, str(PRICE_DB_PATH))
    succeeded = sum(1 for item in results if item["ok"])
    failed = len(results) - succeeded
    return {
        "ok": succeeded > 0,
        "error": "" if succeeded else "全部商品采集失败，请查看各商品的失败原因",
        "data": {
            "total": len(results),
            "succeeded": succeeded,
            "failed": failed,
            "results": results,
        },
    }


def api_health(query=None):
    """健康检查端点（供 Render 等托管平台探活）。"""
    return {"ok": True}


class TTLCache:
    """线程安全的简易内存缓存：同一查询短时间内不重复消耗联盟接口额度。"""

    def __init__(self, ttl=600, max_items=200):
        self.ttl, self.max_items, self._data = ttl, max_items, {}
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            hit = self._data.get(key)
            if hit and hit[0] > time.time():
                return hit[1]
            self._data.pop(key, None)
        return None

    def set(self, key, value):
        now = time.time()
        with self._lock:
            if key not in self._data and len(self._data) >= self.max_items:
                expired = [k for k, (exp, _) in self._data.items() if exp <= now]
                for k in expired:
                    del self._data[k]
                if len(self._data) >= self.max_items:
                    self._data.pop(next(iter(self._data)))
            self._data[key] = (now + self.ttl, value)


class RateLimiter:
    """按 IP 的滑动窗口限流，保护公网站点的联盟接口额度。"""

    def __init__(self, limit=20, window=60):
        self.limit, self.window, self._hits = limit, window, {}
        self._lock = threading.Lock()

    def allow(self, ip):
        now = time.time()
        with self._lock:
            if len(self._hits) > 1024:
                stale = [
                    addr for addr, times in self._hits.items()
                    if not times or now - times[-1] >= self.window
                ]
                for addr in stale:
                    del self._hits[addr]
            hits = [t for t in self._hits.get(ip, []) if now - t < self.window]
            if len(hits) >= self.limit:
                self._hits[ip] = hits
                return False
            hits.append(now)
            self._hits[ip] = hits
            return True


CACHE = TTLCache()
LIMITER = RateLimiter()
LIVE_PATHS = {"/api/tbk", "/api/item", "/api/jd"}


def read_only():
    """公网部署时设 KANJIAX_READONLY=1，禁止匿名访客改清单、触发采集。"""
    return os.environ.get("KANJIAX_READONLY") == "1"


GET_ROUTES = {
    "/healthz": api_health,
    "/api/status": api_status,
    "/api/tbk": api_tbk,
    "/api/item": api_item,
    "/api/jd": api_jd,
    "/api/deals": api_deals,
    "/api/watchlist": api_watchlist,
}

POST_ROUTES = {
    "/api/watchlist/add": api_watchlist_add,
    "/api/watchlist/update": api_watchlist_update,
    "/api/watchlist/delete": api_watchlist_delete,
    "/api/watchlist/collect": api_watchlist_collect,
}


# 只为旧归档缺图的可见商品补查。动态 ID 可能逐次变化，不能按批量响应顺序配图。
_MEDIA_PAGE = 20
_MEDIA_POOL = ThreadPoolExecutor(max_workers=5, thread_name_prefix="goods-media")
_MEDIA_LOCK = threading.Lock()
_MEDIA_PENDING = {}
_MEDIA_CACHE = TTLCache(ttl=1800, max_items=2048)
_MEDIA_LIMITER = RateLimiter(limit=60, window=60)


def _lookup_media(adapter, item_id):
    try:
        product = next((p for p in adapter.item_info(item_id)
                        if str(p.get("id")) == item_id), None)
        if product:
            media = media_fields(product)
            media["current_price"] = read_price(product.get("coupon_price"))
            media["listed_price"] = read_price(product.get("price"))
            if any(media.values()):
                _MEDIA_CACHE.set(item_id, media)
                return media
    except Exception:
        pass  # 联盟不可用时仍可展示归档价格
    return {}


def _media_job(adapter, item_id, limiter, ip):
    # 合并刷新、并发列表与详情对同一 ID 的请求，限制慢上游造成的排队。
    with _MEDIA_LOCK:
        job = _MEDIA_PENDING.get(item_id)
        if job is not None:
            return job
        if len(_MEDIA_PENDING) >= 2 * _MEDIA_PAGE or not limiter.allow(ip):
            return None
        job = _MEDIA_POOL.submit(_lookup_media, adapter, item_id)
        _MEDIA_PENDING[item_id] = job

    def finished(_):
        with _MEDIA_LOCK:
            _MEDIA_PENDING.pop(item_id, None)

    job.add_done_callback(finished)
    return job


def _first_page_ids(items, data):
    # 与首页 featured() 一致，综合推荐会先穿插五个不同分类。
    chosen = set()
    if data["tab"] == "all" and not data["category"] and not data["query"]:
        categories = set()
        for item in items:
            if item["category"] not in categories:
                categories.add(item["category"])
                chosen.add(item["id"])
                if len(chosen) == 5:
                    break
    for item in items:
        chosen.add(item["id"])
        if len(chosen) >= _MEDIA_PAGE:
            break
    return chosen


def _apply_media(item, media):
    if item.get("current_price") is None and media.get("current_price") is not None:
        item["current_price"] = media["current_price"]
        item["listed_price"] = media.get("listed_price") or item.get("listed_price")
    if not item["img"]:
        item["img"] = item["image_url"] = media.get("image_url")
    if "original_url" in item and not item["original_url"]:
        item["original_url"] = media.get("original_url")


def _fill_media(items, ip, *, visible=None):
    """归档图片优先。列表与详情各自能够从空缓存加载，补图不改价格或排序。"""
    detail = visible is None
    pending = {}
    missing = []
    for item in items:
        if item["img"] and item["current_price"] is not None and (not detail or item["original_url"]):
            continue
        key = item["id"]
        if item["platform"] != "淘宝" or not _looks_like_item_id(key):
            continue
        _apply_media(item, _MEDIA_CACHE.get(key) or {})
        needs_link = detail and not item["original_url"]
        needs_data = (not item["img"] or item["current_price"] is None) and (detail or key in visible)
        if needs_link or needs_data:
            missing.append(item)
    if not missing:
        return
    adapter = TbkAdapter.load()
    if not adapter.configured():
        return
    for item in missing:
        job = _media_job(adapter, item["id"], LIMITER if detail else _MEDIA_LIMITER, ip)
        if job is not None:
            pending[job] = item
    done, _ = wait(pending, timeout=None if detail else 3)
    for job in done:
        _apply_media(pending[job], job.result())


def _catalog_record(product, index, keyword=""):
    """先保留联盟商品本身，只有同平台、同 ID 的归档才能补充历史。"""
    platform = product["platform"]
    item_id = str(product["id"])
    archived = index["catalog_ids"].get((platform, item_id))
    days = index["items_days"].get(archived, {})
    history = [{"date": day.isoformat(), "price": days[day][1]} for day in sorted(days)]
    record = live_record(product, history, None)
    record["category"], record["categories"] = classify_recommend_categories(product["name"], keyword)
    if archived:
        meta = index["items_meta"][archived][1]
        for field, value in media_fields(meta).items():
            record[field] = record.get(field) or value
        record["archive_id"] = str(archived)
    return record


def _tb_catalog_query(q, category, page):
    if q:
        return q, page
    # 无关键词浏览时逐页轮换已有采集词，避免一次请求整个关键词库。
    try:
        words = [entry["keyword"] for entry in load_keywords(BASE_DIR / "collect_keywords.json")]
    except (OSError, ValueError):
        words = []
    if category:
        words = [word for word in words if category in classify_recommend_categories(word, word)[1]]
    if not words:
        return category or "日用百货", page
    page_index, offset = divmod(page - 1, len(words))
    return words[offset], page_index + 1


def _catalog_products(source, keyword, elite, page, ip):
    key = ("catalog", source, keyword, elite, page)
    products = CACHE.get(key)
    if products is not None:
        return products
    adapter = TbkAdapter.load() if source == "tb" else JdAdapter.load()
    if not adapter.configured():
        return []
    if not LIMITER.allow(ip):
        raise PermissionError
    if source == "tb":
        try:
            products = adapter.search(keyword, page_size=20, page_no=page)
        except TbkNoResults:
            products = []
    else:
        products = adapter.jingfen_select(elite_id=elite, page_size=20, page_index=page)
    CACHE.set(key, products)
    return products


def api_catalog_page(query, ip):
    """实时页与价格库返回同一商品数组，不要求商品有历史或折扣。"""
    source = query["source"][0]
    raw_page = query.get("page", ["1"])[0]
    raw_elite = query.get("elite", ["1"])[0]
    q = query.get("q", [""])[0].strip()
    category = query.get("category", [""])[0].strip()
    if (not re.fullmatch(r"[1-9][0-9]{0,3}", raw_page) or raw_elite not in {"1", "2", "3"}
            or len(q) > 160 or (category and category not in RECOMMEND_CATEGORIES)):
        return {"error": "页码、频道或搜索条件无效"}, {}, 400
    page, elite = int(raw_page), int(raw_elite)
    keyword, number = _tb_catalog_query(q, category, page) if source == "tb" else ("", page)
    try:
        products = _catalog_products(source, keyword, elite, number, ip)
    except PermissionError:
        return {"error": "查询太频繁，请稍后再试"}, {}, 429
    except Exception:
        return {"error": "联盟商品暂时不可用"}, {}, 502
    items = []
    index = load_archive_index(HISTORY_DIR)
    platform = "淘宝" if source == "tb" else "京东"
    for product in products:
        item_id = str(product.get("id") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", item_id) or not product.get("name"):
            continue
        record = _catalog_record({**product, "platform": platform}, index, keyword)
        if source == "jd" and not all(t in record["name"].lower() for t in q.lower().split()):
            continue
        if category and category not in record["categories"] and (source == "jd" or q):
            continue
        item = goods_record(record)
        item.update(source=source, page=page)
        if "archive_id" in record:
            item["archive_id"] = record["archive_id"]
        if source == "jd":
            item["elite"] = elite
        else:
            CACHE.set(("catalog-item", item_id), goods_record(record, detail=True))
        items.append(item)
    return items, {"has_more": bool(products) and page < 9999}, 200


def api_goods(query=None, ip="local", image_ids=""):
    """列表直接返回数组，首页所需的匹配量与全库统计另放在响应头。"""
    query = query or {}
    data = summarize_archive_deals(
        HISTORY_DIR, tab=query.get("tab", ["all"])[0],
        category=query.get("category", [""])[0], query=query.get("q", [""])[0],
        limit=None, full_catalog=True, watchlist_path=WATCHLIST_PATH, auto_watchlist_path=AUTO_WATCHLIST_PATH,
    )
    stats = data["stats"]
    meta = {key: stats[key] for key in ("catalog_count", "comparable_count", "low_count", "latest_date")}
    items = [goods_record(row) for row in data["items"]]
    # 分页提示只影响旧数据补图的优先级，不改变过滤、顺序或返回的商品数组。
    visible = set(image_ids.split(",")[:_MEDIA_PAGE]) if image_ids else _first_page_ids(items, data)
    _fill_media(items, ip, visible=visible)
    return items, meta


def api_goods_detail(item_id, query, ip):
    """默认读取本地归档。实时搜索入口可指定平台，始终按商品 ID 校验匹配。"""
    source = query.get("source", ["archive"])[0]
    if source not in {"archive", "tb", "jd"}:
        return {"error": "不支持的商品来源"}, 400
    if source == "archive":
        record = get_archive_item(HISTORY_DIR, item_id, full_catalog=True, watchlist_path=WATCHLIST_PATH,
                                  auto_watchlist_path=AUTO_WATCHLIST_PATH)
        if not record:
            return {"error": "未找到这件商品的归档记录"}, 404
        result = goods_record(record, detail=True)
        _fill_media([result], ip)
        return result, 200

    elite = query.get("elite", ["1"])[0]
    if source == "jd" and elite not in {"1", "2", "3"}:
        return {"error": "无效的京东频道"}, 400
    if source == "jd" and "page" in query:
        page = query["page"][0]
        if not re.fullmatch(r"[1-9][0-9]{0,3}", page):
            return {"error": "无效的页码"}, 400
        try:
            products = _catalog_products("jd", "", int(elite), int(page), ip)
        except PermissionError:
            return {"error": "查询太频繁，请稍后再试"}, 429
        product = next((p for p in products if str(p.get("id")) == item_id), None)
        if not product:
            return {"error": "该商品已不在当前频道"}, 404
        record = _catalog_record({**product, "platform": "京东"}, load_archive_index(HISTORY_DIR))
        return goods_record(record, detail=True), 200
    key = ("/api/jd", (("elite", (elite,)),)) if source == "jd" else ("/api/item", (("id", (item_id,)),))
    response = CACHE.get(key)
    if response is None:
        if not LIMITER.allow(ip):
            return {"error": "查询太频繁，请稍后再试"}, 429
        try:
            response = api_jd({"elite": [elite]}) if source == "jd" else api_item({"id": [item_id]})
        except Exception:
            response = {"ok": False, "error": "联盟暂时无法查询商品"}
        if response["ok"]:
            CACHE.set(key, response)
    if not response["ok"]:
        fallback = CACHE.get(("catalog-item", item_id)) if source == "tb" else None
        if fallback:
            return fallback, 200
        return {"error": response["error"]}, 404
    data = response["data"]
    if source == "jd":
        rows = data["ranked"]
        row = next((r for r in rows if str(r.get("id")) == item_id), None)
        if not row:
            return {"error": "该商品已不在当前频道"}, 404
        product = {**row["product"], "id": item_id, "platform": "京东"}
        first = row is rows[0]
        record = live_record(product, [], data["decision"] if first else None,
                             data["evidence"] if first else [])
    else:
        product = data["product"]
        if str(product["id"]) != item_id:
            return {"error": "联盟返回的商品与查询不符"}, 404
        record = _catalog_record(product, load_archive_index(HISTORY_DIR))
        record["decision"] = data["decision"]
        if not record["history"] and data["reference_history"]:
            record = live_record(product, data["reference_history"], data["decision"])
    return goods_record(record, detail=True), 200


class GoodsHandler(BaseHTTPRequestHandler):
    """本地服务器与 Vercel 共享商品路由。"""

    def log_message(self, *args):
        pass

    def do_GET(self):
        parsed = urlsplit(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/api/goods":
            item_id = query.get("goods_id", [None])[0]  # Vercel 路径重写
        elif parsed.path.startswith("/api/goods/"):
            item_id = unquote(parsed.path[len("/api/goods/"):])
        else:
            self._json({"error": "未知接口"}, 404)
            return
        ip = (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()
        try:
            if item_id is None and query.get("source", [""])[0] in {"tb", "jd"}:
                items, stats, status = api_catalog_page(query, ip)
                self._json(items, status, headers={"X-Goods-Meta": json.dumps(stats)})
            elif item_id is None:
                items, stats = api_goods(query, ip, self.headers.get("X-Goods-Image-Ids", ""))
                self._json(items, headers={"X-Goods-Meta": json.dumps(stats, separators=(",", ":"))})
            elif not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", item_id):
                self._json({"error": "无效的商品 ID"}, 400)
            else:
                data, status = api_goods_detail(item_id, query, ip)
                self._json(data, status)
        except Exception:
            self._json({"error": "商品数据暂时不可用，请稍后重试"}, 500)

    def _json(self, payload, status=200, headers=None):
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        # 万件商品叠加 30 天走势时响应可达十几 MB，只为支持 gzip 的客户端压缩。
        large_list = isinstance(payload, list) and len(body) >= 512 * 1024
        encoding = self.headers.get("Accept-Encoding", "").lower()
        compress = large_list and "gzip" in (part.strip() for part in encoding.split(","))
        if compress:
            body = gzip.compress(body, compresslevel=5)
        self.send_response(status)
        if large_list:
            self.send_header("Vary", "Accept-Encoding")
        if compress:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


class Handler(GoodsHandler):
    """本地 HTTP 服务：返回前端页面 + 提供数据查询与清单管理接口。"""

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        if path == "/api/goods" or path.startswith("/api/goods/"):
            return super().do_GET()
        if path in ("/", "/index.html"):
            self._serve_html("index.html")
            return
        if path in ("/live", "/web.html"):
            self._serve_html("web.html")
            return
        if path.startswith("/assets/"):
            self._serve_asset(path.removeprefix("/assets/"))
            return
        if path == "/go":
            ip = (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()
            target = resolve_shopping_url(query, allow_api=LIMITER.allow(ip))
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        handler = GET_ROUTES.get(path)
        if handler is None:
            self._json({"ok": False, "error": "未知接口"}, status=404)
            return
        if path in LIVE_PATHS:
            ip = (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()
            if not LIMITER.allow(ip):
                self._json({"ok": False, "error": "查询太频繁，请一分钟后再试"}, status=429)
                return
            cache_key = (path, tuple(sorted((k, tuple(v)) for k, v in query.items())))
            cached = CACHE.get(cache_key)
            if cached is not None:
                self._json(cached)
                return
        try:
            result = handler(query)
        except Exception as error:  # 网络 / 接口异常，转成友好 JSON 返回给前端
            self._json({"ok": False, "error": str(error)}, status=500)
            return
        if path in LIVE_PATHS and isinstance(result, dict) and result.get("ok"):
            CACHE.set(cache_key, result)
        self._json(result)

    def do_POST(self):
        parsed = urlparse(self.path)
        handler = POST_ROUTES.get(parsed.path)
        if handler is None:
            self._json({"ok": False, "error": "未知接口"}, status=404)
            return
        if read_only():
            self._json({"ok": False, "error": "线上演示站为只读模式，清单管理请在本地运行"}, status=403)
            return
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            self._json({"ok": False, "error": "无效的请求长度"}, status=400)
            return
        if length < 0:
            self._json({"ok": False, "error": "无效的请求长度"}, status=400)
            return
        if length > MAX_BODY_BYTES:
            self._json({"ok": False, "error": "请求内容过大"}, status=413)
            return
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            self._json({"ok": False, "error": "请求体必须是合法 JSON"}, status=400)
            return
        try:
            self._json(handler(payload))
        except ValueError as error:
            self._json({"ok": False, "error": str(error)}, status=400)
        except Exception as error:
            self._json({"ok": False, "error": str(error)}, status=500)

    def _serve_asset(self, filename):
        # 只允许 assets 的直接子文件，目录和文件本身均不可通过链接跳转。
        body = None
        if re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]*", filename):
            asset = BASE_DIR / "assets" / filename
            content_type = ASSET_TYPES.get(asset.suffix)
            try:
                if content_type and asset.resolve(strict=True) == asset and asset.is_file():
                    body = asset.read_bytes()
            except (OSError, RuntimeError):
                pass
        if body is None:
            self._json({"ok": False, "error": "素材不存在"}, status=404)
            return
        self._send_content(body, content_type)

    def _serve_html(self, filename):
        page = Path(__file__).with_name(filename).read_text(encoding="utf-8")
        if filename == "index.html":
            page = page.replace("<body>", "<body data-local-api>", 1)
        self._send_content(page.encode("utf-8"), "text/html; charset=utf-8")

    def _send_content(self, body, content_type):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        """静默访问日志，避免刷屏。"""
        pass


def parse_server_args(argv=None):
    parser = argparse.ArgumentParser(description="砍价侠 KanjiaX 本地网页服务")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"),
                        help="监听地址（默认读取 HOST 环境变量或 127.0.0.1）")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", str(DEFAULT_PORT))),
                        help=f"监听端口（默认读取 PORT 环境变量或 {DEFAULT_PORT}）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    ns = parser.parse_args(argv)
    if not (1 <= ns.port <= 65535):
        parser.error("--port 必须在 1 到 65535 之间")
    return ns.host, ns.port, not ns.no_browser


def main(argv=None):
    host, port, open_browser = parse_server_args(argv)

    server = ThreadingHTTPServer((host, port), Handler)
    display_host = "127.0.0.1" if host == "0.0.0.0" else host
    url = f"http://{display_host}:{port}"
    print("=" * 52)
    print(f"砍价侠已启动：{url}（监听 {host}:{port}）")
    print("关闭本窗口或按 Ctrl+C 停止。")
    print("=" * 52)
    if open_browser:
        webbrowser.open(url + "/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
