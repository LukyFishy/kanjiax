"""保存淘宝联盟单品接口返回的本地价格记录。"""

import json
import sqlite3
import threading
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from goods_data import media_fields, product_image
from engine import (
    analyze_price_history,
    apply_reference_history,
    discount_percentage,
    read_price,
    taobao_price_decision,
)


CHINA_TIME = timezone(timedelta(hours=8))
_ARCHIVE_CACHE_LOCK = threading.Lock()
_ARCHIVE_INDEX_CACHE = {}
_ARCHIVE_INDEX_MAX = 8

RECOMMEND_CATEGORIES = (
    "穿搭", "美食", "数码", "居家", "美妆", "户外", "运动", "新品", "母婴",
)

_KEYWORD_TO_CATEGORY = {
    # 穿搭
    "羽绒服": "穿搭", "卫衣": "穿搭", "牛仔裤": "穿搭", "T恤": "穿搭",
    "衬衫": "穿搭", "连衣裙": "穿搭", "袜子": "穿搭", "双肩包": "穿搭", "书包": "穿搭",
    # 美食
    "零食": "美食", "咖啡": "美食", "茶叶": "美食", "坚果": "美食",
    "牛奶": "美食", "方便面": "美食", "巧克力": "美食", "饮料": "美食",
    # 数码
    "手机": "数码", "华为手机": "数码", "苹果手机": "数码", "小米手机": "数码",
    "荣耀手机": "数码", "OPPO手机": "数码", "vivo手机": "数码", "平板电脑": "数码",
    "智能手表": "数码", "智能手环": "数码", "蓝牙耳机": "数码", "耳机": "数码",
    "蓝牙音箱": "数码", "充电宝": "数码", "数据线": "数码", "键盘": "数码",
    "鼠标": "数码", "显示器": "数码", "固态硬盘": "数码", "路由器": "数码",
    "游戏本": "数码", "轻薄本": "数码", "打印机": "数码", "投影仪": "数码",
    # 居家
    "智能电视": "居家", "空调": "居家", "冰箱": "居家", "洗衣机": "居家",
    "燃气灶": "居家", "油烟机": "居家", "净水器": "居家", "取暖器": "居家",
    "电风扇": "居家", "加湿器": "居家", "电饭煲": "居家", "空气炸锅": "居家",
    "微波炉": "居家", "破壁机": "居家", "吸尘器": "居家", "扫地机器人": "居家",
    "电热水壶": "居家", "电动牙刷": "居家", "剃须刀": "居家", "吹风机": "居家",
    "牙膏": "居家", "洗衣液": "居家", "洗洁精": "居家", "纸巾": "居家",
    "湿巾": "居家", "拖把": "居家", "垃圾袋": "居家", "收纳箱": "居家",
    "四件套": "居家", "台灯": "居家", "插座": "居家", "保温杯": "居家",
    "猫粮": "居家", "狗粮": "居家", "猫砂": "居家", "宠物零食": "居家",
    # 美妆
    "洗发水": "美妆", "沐浴露": "美妆", "洗面奶": "美妆", "面膜": "美妆",
    "面霜": "美妆", "精华液": "美妆", "口红": "美妆", "防晒霜": "美妆",
    "香水": "美妆", "护手霜": "美妆",
    # 户外
    "背包": "户外", "雨伞": "户外", "行李箱": "户外",
    # 运动
    "运动鞋": "运动", "跑鞋": "运动", "篮球": "运动", "瑜伽垫": "运动",
    # 母婴
    "纸尿裤": "母婴", "婴儿奶粉": "母婴", "奶瓶": "母婴", "婴儿推车": "母婴",
    "儿童安全座椅": "母婴", "绘本": "母婴", "积木玩具": "母婴",
}

_PRIMARY_TITLE_RULES = (
    ("母婴", ("儿童", "宝宝", "婴儿", "母婴", "幼儿园", "小学生", "幼童", "孕妇",
             "纸尿裤", "奶粉", "奶瓶", "舒客宝贝", "薇诺娜宝贝", "babycare")),
    ("数码", ("耳机", "手机", "平板", "电脑", "键盘", "鼠标", "手表", "手环",
             "音箱", "路由器", "充电宝", "数据线", "显示器", "投影仪", "打印机", "固态硬盘")),
    ("运动", ("跑步", "运动鞋", "跑鞋", "健身", "篮球", "瑜伽", "马拉松", "训练")),
    ("户外", ("户外", "露营", "野营", "登山", "徒步", "骑行", "雨伞", "冲锋衣", "帐篷", "背包", "行李箱")),
    ("穿搭", ("羽绒服", "卫衣", "牛仔裤", "外套", "连衣裙", "衬衫", "T恤", "裤子", "袜子")),
    ("美妆", ("面膜", "面霜", "口红", "防晒", "精华", "香水", "护手霜", "洗面奶", "洗发水", "沐浴露")),
    ("美食", ("零食", "咖啡", "茶叶", "坚果", "牛奶", "方便面", "巧克力", "饮料")),
)

_OVERLAY_TITLE_RULES = (
    ("新品", ("新款", "新品", "首发", "2026", "升级款", "新一代")),
    ("母婴", ("儿童", "宝宝", "婴儿", "母婴", "幼儿园", "小学生", "幼童", "孕妇",
             "纸尿裤", "奶粉", "奶瓶", "推车", "安全座椅", "舒客宝贝", "薇诺娜宝贝", "babycare")),
    ("户外", ("户外", "露营", "登山", "徒步", "骑行", "旅行", "雨伞",
             "冲锋衣", "帐篷", "登山包", "背包", "行李箱", "防晒伞", "防晒衣")),
    ("运动", ("运动", "跑步", "跑鞋", "健身", "马拉松", "训练", "骑行", "游泳", "瑜伽", "篮球", "减震")),
)


def classify_recommend_categories(title, source_keyword=""):
    """把商品归类到推荐页 9 大分类（穿搭/美食/数码/居家/美妆/户外/运动/新品/母婴）。

    返回 (主分类, 命中的全部标签列表)；所有分类均严格属于 RECOMMEND_CATEGORIES。
    """
    kw = str(source_keyword or "").strip()
    text = str(title or "")
    primary = _KEYWORD_TO_CATEGORY.get(kw, "")
    if not primary:
        for cat, words in _PRIMARY_TITLE_RULES:
            if any(w in text for w in words):
                primary = cat
                break
    if not primary:
        primary = "居家"

    matched = {primary}
    for cat, words in _OVERLAY_TITLE_RULES:
        if any(w in text for w in words):
            matched.add(cat)
    ordered = [cat for cat in RECOMMEND_CATEGORIES if cat in matched]
    return primary, ordered


def _to_china_time(dt):
    """将 datetime 统一转换到北京时间；无时区信息时按北京时间处理。"""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=CHINA_TIME)
    return dt.astimezone(CHINA_TIME)


def _ensure_schema(connection):
    columns = {row[1] for row in connection.execute("PRAGMA table_info(price_observations)")}
    legacy = bool(columns) and "price_context" not in columns
    if legacy:
        connection.execute("ALTER TABLE price_observations RENAME TO legacy_price_observations")
    connection.execute("""
        CREATE TABLE IF NOT EXISTS price_observations (
            platform TEXT NOT NULL,
            item_id TEXT NOT NULL,
            price_context TEXT NOT NULL,
            day TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            listed_price REAL,
            checkout_price REAL NOT NULL,
            promotions TEXT NOT NULL,
            PRIMARY KEY (platform, item_id, price_context, day)
        )
    """)
    if legacy:
        connection.execute("""
            INSERT INTO price_observations
            SELECT platform, item_id, '', day, observed_at,
                   listed_price, checkout_price, promotions
            FROM legacy_price_observations
        """)
        connection.execute("DROP TABLE legacy_price_observations")


def make_observation(product, *, specification="", eligibility="", observed_at=None):
    """只提取可归档的报价字段，保留核对规格和优惠时所需的接口原文。"""
    item_id = str(product.get("id") or "").strip()
    checkout = read_price(product.get("coupon_price"))
    if not item_id:
        raise ValueError("缺少商品 ID")
    if checkout is None:
        raise ValueError("缺少有效到手价")
    now = _to_china_time(observed_at) if observed_at is not None else datetime.now(CHINA_TIME)
    specification, eligibility = specification.strip(), eligibility.strip()
    if bool(specification) != bool(eligibility):
        raise ValueError("记录可比历史价时需同时核对规格和优惠条件")
    promotions = sorted({
        text.strip() for text in product.get("promotions") or []
        if isinstance(text, str) and text.strip()
    })
    return {
        "platform": product["platform"],
        "item_id": item_id,
        "response_id": product.get("response_id", item_id),
        "title": product.get("name", ""),
        **media_fields(product),
        "observed_at": now.isoformat(),
        "listed_price": read_price(product.get("price")),
        "checkout_price": checkout,
        "price_source": product.get("price_source") or "",
        "promotions": promotions,
        "specification": specification,
        "eligibility": eligibility,
        "review_status": "清单已核对" if specification else "待核对规格和优惠资格",
    }


def _upsert(connection, observation):
    observed = _to_china_time(datetime.fromisoformat(observation["observed_at"]))
    day = observed.date()
    observed_iso = observed.isoformat()
    specification = observation["specification"]
    eligibility = observation["eligibility"]
    promotions = observation["promotions"]
    if bool(specification) != bool(eligibility) or not read_price(observation["checkout_price"]):
        raise ValueError("价格记录缺少有效到手价或核对信息不完整")
    price_context = (
        json.dumps([specification, eligibility, observation["price_source"], promotions],
                   ensure_ascii=False)
        if specification else ""
    )
    key = (observation["platform"], observation["item_id"], price_context)
    cursor = connection.execute("""
        INSERT INTO price_observations VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (platform, item_id, price_context, day) DO UPDATE SET
            observed_at = excluded.observed_at,
            listed_price = excluded.listed_price,
            checkout_price = excluded.checkout_price,
            promotions = excluded.promotions
        WHERE excluded.observed_at >= price_observations.observed_at
    """, (*key, day.isoformat(), observed_iso, observation["listed_price"],
          observation["checkout_price"], json.dumps(promotions, ensure_ascii=False)))
    return key, day, cursor.rowcount


def save_observation_batch(observations, database):
    """主线程一次提交一批。返回各记录的可比天数，过时报价返回 None。"""
    counts = []
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        _ensure_schema(connection)
        for observation in observations:
            key, day, written = _upsert(connection, observation)
            if not written:
                counts.append(None)
            elif not observation["specification"]:
                counts.append(0)
            else:
                start = day - timedelta(days=29)
                count = connection.execute("""
                    SELECT COUNT(*) FROM price_observations
                    WHERE platform = ? AND item_id = ? AND price_context = ? AND day BETWEEN ? AND ?
                """, (*key, start.isoformat(), day.isoformat())).fetchone()[0]
                counts.append(count)
    return counts


def save_observation(observation, database, *, require_write=True):
    """返回同一条件近 30 天的记录。定时采集要求本次写入生效。"""

    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        _ensure_schema(connection)
        key, day, written = _upsert(connection, observation)
        if require_write and not written:
            raise ValueError("已有更新的报价，本次未写入")
        start = day - timedelta(days=29)
        rows = connection.execute("""
            SELECT day, checkout_price FROM price_observations
            WHERE platform = ? AND item_id = ? AND price_context = ? AND day BETWEEN ? AND ?
            ORDER BY day
        """, (*key, start.isoformat(), day.isoformat())).fetchall()
    return [{"date": day, "price": price} for day, price in rows]


def record_price(product, *, specification="", eligibility="",
                 database="price_history.sqlite3", observed_at=None):
    """单品报告允许价格缺失，也可查看已保存的较新记录。"""
    if not product.get("id") or read_price(product.get("coupon_price")) is None:
        return []
    observation = make_observation(product, specification=specification,
                                   eligibility=eligibility, observed_at=observed_at)
    return save_observation(observation, database, require_write=False)


def write_json_atomic(target, data, *, compact=False):
    """仅在文件完整写入后替换清单或发布报价。"""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(dir=target.parent, mode="w", encoding="utf-8", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            if compact:
                # 每行一件商品，减少大批次归档的缩进和 Git 差异开销。
                stream.write("[\n")
                for idx, row in enumerate(data):
                    if idx:
                        stream.write(",\n")
                    json.dump(row, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                stream.write("\n]")
            else:
                json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def archive_date_prefix(name):
    """从归档文件名解析北京时间日期前缀（如 2026-12-25T151037-224072.json → 2026-12-25）。

    无法解析时返回 None，由调用方决定如何处理（清理时保留、读取时照旧读取）。
    """
    try:
        return date.fromisoformat(Path(name).stem.split("T", 1)[0])
    except (ValueError, IndexError):
        return None


def archive_observations(directory, observations):
    """每批成功报价写入独立的 JSON，重跑时保留之前的批次。"""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(CHINA_TIME).strftime("%Y-%m-%dT%H%M%S-%f")
    target = directory / f"{stamp}.json"
    write_json_atomic(target, observations, compact=True)
    return target


def restore_recent(directory, database):
    """Actions 运行机每次从空库开始，按北京时间恢复最近 30 天的批次。"""
    today = datetime.now(CHINA_TIME).date()
    directory = Path(directory)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        _ensure_schema(connection)
        for offset in range(30):
            day = today - timedelta(days=offset)
            for path in directory.glob(f"{day.isoformat()}T*.json"):
                observations = json.loads(path.read_text(encoding="utf-8"))
                for observation in observations:
                    _upsert(connection, observation)


def _safe_stat(path):
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _build_archive_index(directory, today):
    """单次扫描近 30 天归档，建立按别名与规范 item_id 的每日报价索引。"""
    start = today - timedelta(days=29)
    alias_days = {}
    items_days = {}
    catalog_ids = {}
    items_meta = {}
    latest_images = {}
    latest_date = ""

    for path in Path(directory).glob("*.json"):
        prefix = archive_date_prefix(path.name)
        if prefix is not None and prefix < start:
            continue  # 文件名日期前缀早于 30 天窗口，整批跳过；解析不了的文件照旧读取
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # 单个损坏的归档不影响查询
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                observed = _to_china_time(datetime.fromisoformat(row["observed_at"]))
                price = read_price(row["checkout_price"])
                row_item_id = row["item_id"]
            except (ValueError, KeyError, TypeError):
                continue
            day = observed.date()
            if not price or not (start <= day <= today):
                continue
            day_str = day.isoformat()
            if day_str > latest_date:
                latest_date = day_str
            if row_item_id:
                item_bucket = items_days.setdefault(row_item_id, {})
                prev_item = item_bucket.get(day)
                if prev_item is None or observed > prev_item[0]:
                    item_bucket[day] = (observed, price)
                # 报价与图片单独取最新值，避免缺图的新报价覆盖同一商品的有效主图。
                image = product_image(row)
                if image:
                    key = (row.get("platform") or "淘宝", row_item_id)
                    if key not in latest_images or observed > latest_images[key][0]:
                        latest_images[key] = (observed, image)
                prev_meta = items_meta.get(row_item_id)
                if prev_meta is None or observed > prev_meta[0]:
                    items_meta[row_item_id] = (observed, row)
            row_response_id = row.get("response_id")
            for alias in (row_item_id, row_response_id):
                if not alias:
                    continue
                if row_item_id:
                    catalog_ids[(row.get("platform") or "淘宝", str(alias))] = row_item_id
                bucket = alias_days.setdefault(alias, {})
                prev = bucket.get(day)
                if prev is None or observed > prev[0]:
                    bucket[day] = (observed, price)

    for item_id, (_, meta) in items_meta.items():
        image = latest_images.get((meta.get("platform") or "淘宝", item_id))
        if image:
            meta["img"] = image[1]

    return {
        "alias_days": alias_days,
        "catalog_ids": catalog_ids,
        "items_days": items_days,
        "items_meta": items_meta,
        "latest_date": latest_date,
    }


def load_archive_index(directory, *, today=None):
    """带文件签名校验的线程安全归档内存索引；归档变化时自动重建。"""
    today = today or datetime.now(CHINA_TIME).date()
    root = Path(directory)
    if not root.is_dir():
        return {"alias_days": {}, "catalog_ids": {}, "items_days": {}, "items_meta": {}, "latest_date": ""}
    start = today - timedelta(days=29)
    sig_parts = []
    for path in root.glob("*.json"):
        prefix = archive_date_prefix(path.name)
        if prefix is not None and prefix < start:
            continue
        st = _safe_stat(path)
        if st is not None:
            sig_parts.append((path.name, st[0], st[1]))
    sig_parts.sort()
    cache_key = (str(root.resolve()), today.isoformat(), tuple(sig_parts))
    with _ARCHIVE_CACHE_LOCK:
        cached = _ARCHIVE_INDEX_CACHE.get(cache_key)
        if cached is not None:
            return cached
    built = _build_archive_index(root, today)
    with _ARCHIVE_CACHE_LOCK:
        if len(_ARCHIVE_INDEX_CACHE) >= _ARCHIVE_INDEX_MAX:
            _ARCHIVE_INDEX_CACHE.pop(next(iter(_ARCHIVE_INDEX_CACHE)))
        _ARCHIVE_INDEX_CACHE[cache_key] = built
    return built


def reference_history(directory, item_id, *, response_id=None, today=None):
    """从归档读取同一商品近 30 天的每日报价。未核对规格和优惠资格，只作参考。

    商品动态 ID 每次可能不同，归档同时保存清单 item_id 与接口返回的
    response_id。查询时任一 ID（清单 ID、搜索返回 ID 或历史 response_id）
    命中归档行的 item_id 或 response_id 即视为同一商品，命中率最大化。
    """
    aliases = {x for x in (item_id, response_id) if x}
    if not aliases:
        return []
    index = load_archive_index(directory, today=today)
    alias_days = index["alias_days"]
    latest = {}
    for alias in aliases:
        bucket = alias_days.get(alias)
        if not bucket:
            continue
        for day, (observed, price) in bucket.items():
            if day not in latest or observed > latest[day][0]:
                latest[day] = (observed, price)
    return [{"date": day.isoformat(), "price": latest[day][1]} for day in sorted(latest)]


def _catalog_entries(watchlist_path=None, auto_watchlist_path=None):
    """清单也是商品来源。未采集过的记录只使用公开商品字段。"""
    entries = {}
    for source in (auto_watchlist_path, watchlist_path):
        if not source:
            continue
        try:
            rows = json.loads(Path(source).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = str(row.get("item_id") or "").strip()
            if key and key not in entries:
                entries[key] = row
    return entries


def _unquoted_record(item_id, entry):
    name = str(entry.get("name") or entry.get("title") or item_id).strip()
    category, categories = classify_recommend_categories(name, entry.get("source_keyword"))
    return {
        "item_id": item_id, "platform": entry.get("platform") or "淘宝", "name": name,
        "category": category, "categories": categories, **media_fields(entry),
        "listed_price": read_price(entry.get("listed_price") or entry.get("price")),
        "current_price": read_price(entry.get("current_price") or entry.get("coupon_price")),
        "min_price": None, "max_price": None, "avg_price": None, "history": [],
        "days": 0, "position": "待判断", "drop_from_high_pct": None, "decision": None,
        "updated_at": "", "promotions": [], "review_status": "尚未采集到历史报价",
    }


def _build_archive_record(item_id, day_map, meta, source_keyword=""):
    """把归档索引里的单件商品整理为前端展示与排序使用的统一结构。"""
    history = [{"date": day.isoformat(), "price": day_map[day][1]} for day in sorted(day_map)]
    current_price = history[-1]["price"]
    days = len(history)
    listed = read_price(meta.get("listed_price"))
    discount_pct = discount_percentage(listed, current_price)
    promotions = [
        str(p).strip() for p in (meta.get("promotions") or [])
        if isinstance(p, str) and str(p).strip()
    ]
    title = str(meta.get("title") or "").strip() or item_id
    platform = str(meta.get("platform") or "淘宝").strip() or "淘宝"
    primary_category, categories = classify_recommend_categories(title, source_keyword)
    product_stub = {
        "id": item_id,
        "response_id": meta.get("response_id") or item_id,
        "name": title,
        "platform": platform,
        "price": listed,
        "coupon_price": current_price,
        "price_source": meta.get("price_source") or "",
        "promotions": promotions,
    }
    stats = analyze_price_history(history, current_price)
    high = stats["max"]
    drop_from_high_pct = (
        round(((high - current_price) / high) * 100, 1)
        if high and current_price < high else 0.0
    )
    decision = apply_reference_history(
        taobao_price_decision(product_stub), history, current_price
    )
    return {
        "item_id": item_id,
        "response_id": product_stub["response_id"],
        "name": title,
        **media_fields(meta),
        "platform": platform,
        "category": primary_category,
        "categories": categories,
        "listed_price": listed,
        "current_price": current_price,
        "discount_pct": discount_pct,
        "min_price": stats["min"],
        "max_price": stats["max"],
        "avg_price": stats["avg"],
        "days": days,
        "position": stats["position"] if days >= 3 else "待判断",
        "distance_to_low_pct": stats["distance_to_low_pct"],
        "drop_from_high_pct": drop_from_high_pct,
        "promotions": promotions,
        "updated_at": str(meta.get("observed_at") or ""),
        "review_status": str(meta.get("review_status") or "待核对规格和优惠资格"),
        "decision": decision,
        "history": history,
    }


def summarize_archive_deals(
    directory,
    *,
    tab="all",
    category="",
    query="",
    limit=30,
    full_catalog=False,
    watchlist_path=None,
    auto_watchlist_path=None,
    today=None,
):
    """汇总近 30 天归档中的真实价格动态（综合推荐 / 降价 / 近期低位 / 高位预警）。"""
    index = load_archive_index(directory, today=today)
    items_days = index["items_days"]
    items_meta = index["items_meta"]
    entries = _catalog_entries(watchlist_path, auto_watchlist_path)

    comparable = []
    recent = []
    cat_counts = {cat: 0 for cat in RECOMMEND_CATEGORIES}
    dropped_count = low_count = high_count = 0

    for item_id, day_map in items_days.items():
        if len(day_map) < 3 and not full_catalog:
            continue
        meta = items_meta[item_id][1]
        keyword = entries.get(item_id, {}).get("source_keyword", "")
        rec = _build_archive_record(item_id, day_map, meta, keyword)
        if len(day_map) < 3:
            recent.append(rec)
            continue
        comparable.append(rec)
        for cat in rec["categories"]:
            if cat in cat_counts:
                cat_counts[cat] += 1
        if rec["drop_from_high_pct"] > 0:
            dropped_count += 1
        if rec["position"] == "低位":
            low_count += 1
        elif rec["position"] == "高位":
            high_count += 1

    tab = (tab or "all").strip().lower()
    if tab not in {"drop", "low", "high", "all"}:
        tab = "all"

    if tab == "drop":
        filtered = [r for r in comparable if r["drop_from_high_pct"] > 0]
        filtered.sort(key=lambda r: (-r["drop_from_high_pct"], -r["days"], r["current_price"]))
    elif tab == "low":
        filtered = [r for r in comparable if r["position"] == "低位"]
        filtered.sort(key=lambda r: (-r["drop_from_high_pct"], -(r["discount_pct"] or 0), -r["days"]))
    elif tab == "high":
        filtered = [r for r in comparable if r["position"] == "高位"]
        filtered.sort(key=lambda r: (-r["distance_to_low_pct"], -r["days"]))
    else:
        filtered = list(comparable)
        filtered.sort(key=lambda r: (-r["drop_from_high_pct"], -(r["discount_pct"] or 0), -r["days"]))

    if full_catalog and tab == "all":
        # 排行榜仍只比较至少三天的报价。综合列表穿插新商品，不让它们沉到末页。
        recent.extend(_unquoted_record(key, entry) for key, entry in entries.items()
                      if key not in items_days)
        recent.sort(key=lambda item: item["updated_at"], reverse=True)
        ranked = iter(filtered)
        incoming = iter(recent)
        filtered = []
        for row in ranked:
            filtered.append(row)
            if len(filtered) % 5 == 4:
                new = next(incoming, None)
                if new:
                    filtered.append(new)
        filtered.extend(incoming)

    cat_filter = (category or "").strip()
    if cat_filter:
        filtered = [r for r in filtered if cat_filter in r["categories"]]

    terms = [t for t in (query or "").strip().lower().split() if t]
    if terms:
        filtered = [
            r for r in filtered
            if all(
                t in f"{r['name']} {r['item_id']} {' '.join(r['categories'])}".lower()
                for t in terms
            )
        ]

    safe_limit = None if limit is None else max(1, min(int(limit or 30), 100))
    return {
        "tab": tab,
        "category": cat_filter,
        "query": (query or "").strip(),
        "matched": len(filtered),
        "items": filtered[:safe_limit],
        "stats": {
            "total_tracked": len(items_days),
            "catalog_count": len(items_days.keys() | entries.keys()),
            "comparable_count": len(comparable),
            "dropped_count": dropped_count,
            "low_count": low_count,
            "high_count": high_count,
            "latest_date": index["latest_date"],
            "categories": [{"name": name, "count": cat_counts[name]} for name in RECOMMEND_CATEGORIES],
        },
    }


def get_archive_item(
    directory,
    item_id,
    *,
    watchlist_path=None,
    auto_watchlist_path=None,
    today=None,
    full_catalog=False,
):
    """按商品 ID 读取单件归档商品的完整 30 天走势与决策。"""
    target = str(item_id or "").strip()
    if not target:
        return None
    index = load_archive_index(directory, today=today)
    day_map = index["items_days"].get(target)
    entries = _catalog_entries(watchlist_path, auto_watchlist_path)
    if not day_map:
        return _unquoted_record(target, entries[target]) if full_catalog and target in entries else None
    meta = index["items_meta"][target][1]
    return _build_archive_record(target, day_map, meta, entries.get(target, {}).get("source_keyword", ""))


def history_summary_for_item(directory, item_id, current_price, *, response_id=None, today=None):
    """为实时搜索结果快速附加轻量历史价摘要（依赖内存索引，极低开销）。"""
    history = reference_history(directory, item_id, response_id=response_id, today=today)
    if not history:
        return None
    price = read_price(current_price)
    if len(history) >= 3 and price is not None:
        stats = analyze_price_history(history, price)
        return {
            "days": len(history),
            "min": stats["min"],
            "max": stats["max"],
            "position": stats["position"],
            "distance_to_low_pct": stats["distance_to_low_pct"],
        }
    return {
        "days": len(history),
        "min": min(h["price"] for h in history),
        "max": max(h["price"] for h in history),
        "position": "待判断",
        "distance_to_low_pct": None,
    }
