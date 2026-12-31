"""商品列表和详情共用的公开字段。金额单位为元，缺失的数据用 None 表示。"""

import re
from urllib.parse import urlsplit

from engine import analyze_price_history, read_price


def public_url(value, *, shop=False):
    """允许网页图片和可信的电商链接，拒绝伪协议、用户信息和畸形地址。"""
    url = str(value or "").strip()
    if url.startswith("//"):
        url = "https:" + url
    if not url or "\\" in url or any(ord(c) < 33 for c in url):
        return None
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or not host or parsed.username is not None:
            return None
        port = parsed.port  # 同时校验图片 URL 的端口格式和范围
        if shop and port not in (None, 80, 443):
            return None
    except ValueError:
        return None
    if shop:
        domains = ("taobao.com", "tmall.com", "tmall.hk", "jd.com", "3.cn")
        if not any(host == d or host.endswith("." + d) for d in domains):
            return None
    return url


def product_image(product):
    """新接口、旧归档和联盟原始数据都取首个有效原图地址。"""
    for field in ("img", "image_url", "pict_url"):
        url = public_url(product.get(field))
        if url:
            return url
    return None


def media_fields(product):
    image = product_image(product)
    original = public_url(product.get("original_url") or product.get("url"), shop=True)
    return {"image_url": image, "original_url": original}


def product_url(item):
    url = public_url(item.get("original_url"), shop=True)
    if url:
        return url
    item_id = str(item["item_id"])
    if item["platform"] == "京东" and re.fullmatch(r"[0-9]+", item_id):
        return f"https://item.jd.com/{item_id}.html"
    if item["platform"] == "淘宝" and re.fullmatch(r"[0-9]{6,}", item_id):
        return f"https://item.taobao.com/item.htm?id={item_id}"
    # 联盟动态 ID 无法还原为原始商品页，不用平台搜索结果代替。
    return None


def goods_record(item, *, detail=False):
    fields = ("name", "platform", "category", "current_price", "listed_price",
              "min_price", "drop_from_high_pct", "history", "position", "updated_at")
    result = {key: item.get(key) for key in fields}
    result["id"] = str(item["item_id"])
    result["img"] = result["image_url"] = product_image(item)
    if detail:
        for key in ("max_price", "avg_price", "decision", "promotions", "review_status",
                    "volume", "good_rate", "evidence"):
            if key in item:
                result[key] = item[key]
        result["original_url"] = product_url(item)
        result["days"] = len(item["history"])
    # 仅有当前这一次报价时，不把它当成历史最低价，也不制造 0% 降幅。
    if len(result["history"]) < 2 and item.get("days") == 1:
        result.update(history=[], min_price=None, drop_from_high_pct=None)
        if detail:
            result.update(days=0, max_price=None, avg_price=None)
    return result


def live_record(product, history, decision, evidence=None):
    """实时查询与归档使用相同详情结构，不为缺少历史的商品虚构价格。"""
    price = read_price(product.get("coupon_price"))
    stats = analyze_price_history(history, price or history[-1]["price"]) if history else {}
    high = stats.get("max")
    return {
        "item_id": product["id"], "platform": product["platform"], "name": product["name"],
        "category": product.get("category"), "current_price": price,
        "listed_price": product.get("price"), "min_price": stats.get("min"),
        "max_price": high, "avg_price": stats.get("avg"), "history": history,
        "drop_from_high_pct": round(max(0, (high - price) / high * 100), 1) if high and price else None,
        "position": stats.get("position") if price and len(history) >= 3 else "待判断",
        "decision": decision, "promotions": product.get("promotions") or [],
        "volume": product.get("volume"), "good_rate": product.get("good_rate"),
        "evidence": evidence or [], **media_fields(product),
    }
