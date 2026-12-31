# 商品列表与商品详情

在项目根目录双击「启动砍价侠.bat」，或在该目录运行 `python web.py`。默认地址是 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)。首页需要通过服务器打开。直接打开 HTML 文件时页面会提示如何启动服务。

## GET /api/goods

[打开商品列表](http://127.0.0.1:8765/api/goods)  ·  [搜索耳机](http://127.0.0.1:8765/api/goods?q=耳机)

成功时 HTTP 200，响应体直接是 JSON 数组。没有匹配项时返回 `[]`。综合推荐展示近 30 天所有报价商品和手动、自动清单中的商品。当天以最后一条有效报价为准。首页每次展示 20 件，并按配置加载实时商品。降幅、低位和高位榜单仍需至少 3 天报价。

未采集到报价的清单商品也会显示。没有可用现价时 current_price 为 null，页面显示「暂无报价」。只有一条归档时，该条是当前报价，历史数组为空，历史最低、最高、均价和降幅为 null，页面显示「无」。有两天记录即可查看真实趋势。

| 可选参数 | 含义 |
| --- | --- |
| `q` | 标题、分类或商品 ID 中的关键词 |
| `category` | 分类名，如「数码」 |
| `tab` | `all` 综合推荐、`drop` 降幅、`low` 低位、`high` 高位 |

响应头 `X-Goods-Meta` 是 JSON 格式的全库统计，包含 `catalog_count`（本地商品总数）、`comparable_count`、`low_count`、`latest_date`，供首页横幅和更新时间使用。

### 实时商品分页

- `GET /api/goods?source=tb&q=耳机&page=2` 向淘宝联盟请求第二页，未输入搜索词时按 `collect_keywords.json` 轮换关键词。分类选择会缩小浏览范围。
- `GET /api/goods?source=jd&elite=1&page=2` 请求京粉精选频道 1 的第二页，支持频道 1、2、3。关键词只对精选页标题做筛选。
- 两种请求均返回商品数组，`X-Goods-Meta` 中的 `has_more` 表示能否继续尝试翻页。每页请求 20 件，未配置对应联盟时返回空数组。限流为 HTTP 429，联盟异常为 502。本地商品不依赖实时请求。
- 首页按平台和商品 ID 去重。淘宝允许使用归档中已知的动态 ID 别名匹配，商品标题不作为识别依据。点击实时商品时在详情路径保留 `source`，京东还带上 `elite` 和 `page`，以定位原频道和页码。
- 实时来源能浏览的商品取决于授权和查询条件。历史来自本地记录，新商品无需先加入采集清单即可展示。

### 列表返回示例

以下截取的是加入主图采集之前的一件商品。示例价格和图片字段反映当时的归档。

```json
[
  {
    "name": "垃圾袋卫生间客厅日用好物宿舍特厚抽绳垃圾袋野营耐磨清洁袋居家",
    "platform": "淘宝",
    "category": "居家",
    "img": null,
    "image_url": null,
    "current_price": 1.61,
    "listed_price": 6.0,
    "min_price": 1.51,
    "drop_from_high_pct": 71.8,
    "history": [
      {
        "date": "2026-12-26",
        "price": 1.51
      },
      {
        "date": "2026-12-27",
        "price": 5.7
      },
      {
        "date": "2026-12-28",
        "price": 1.61
      },
      {
        "date": "2026-12-29",
        "price": 1.61
      }
    ],
    "position": "均值",
    "updated_at": "2026-12-29T21:38:19.347938+08:00",
    "id": "aD8qznjSotMJd74KAmuzOqIjty-4VXaMa3ZC9ax9mOgdupr"
  }
]
```

## GET /api/goods/:id

把 `:id` 换成列表某一项的字符串 `id`。成功时 HTTP 200，响应体为一件完整商品。点卡片、降价榜或「看走势」会在本站进入 `#/goods/<id>` 并单独请求该接口，刷新仍可打开。详情页和卡片共享本机收藏。

[查看示例详情接口](http://127.0.0.1:8765/api/goods/aD8qznjSotMJd74KAmuzOqIjty-4VXaMa3ZC9ax9mOgdupr) · [打开站内详情页](http://127.0.0.1:8765/#/goods/aD8qznjSotMJd74KAmuzOqIjty-4VXaMa3ZC9ax9mOgdupr)

### 详情返回示例

```json
{
  "name": "垃圾袋卫生间客厅日用好物宿舍特厚抽绳垃圾袋野营耐磨清洁袋居家",
  "platform": "淘宝",
  "category": "居家",
  "img": null,
  "image_url": null,
  "current_price": 1.61,
  "listed_price": 6.0,
  "min_price": 1.51,
  "drop_from_high_pct": 71.8,
  "history": [
    {
      "date": "2026-12-26",
      "price": 1.51
    },
    {
      "date": "2026-12-27",
      "price": 5.7
    },
    {
      "date": "2026-12-28",
      "price": 1.61
    },
    {
      "date": "2026-12-29",
      "price": 1.61
    }
  ],
  "position": "均值",
  "updated_at": "2026-12-29T21:38:19.347938+08:00",
  "id": "aD8qznjSotMJd74KAmuzOqIjty-4VXaMa3ZC9ax9mOgdupr",
  "max_price": 5.7,
  "avg_price": 2.6,
  "decision": {
    "action": "买",
    "label": "当前有折扣",
    "reason": "当前到手价比接口标价低 73.2%，可考虑入手。参考记录 4 天：最低 ¥1.51，最高 ¥5.7（同一商品链接，未核对规格和优惠资格）。"
  },
  "promotions": [
    "直降0.3元",
    "补贴4.09元"
  ],
  "review_status": "待核对规格和优惠资格",
  "original_url": null,
  "days": 4
}
```

## 字段和异常

- `current_price` 为最新到手价，`listed_price` 为标价，`min_price` 为近 30 天已记录的最低到手价，金额单位为人民币元。`history` 按日期升序排列，缺少报价的日期不会用虚构数据填补。
- `drop_from_high_pct` 按（记录最高价 − 当前价）÷ 记录最高价 × 100 计算，最低为 0，保留一位小数。它与比较当前价和标价得出的折扣不同。
- `image_url` 与 `img` 都返回同一件商品的原图地址。列表和详情优先读 `img`，保留旧字段兼容历史收藏。按平台和商品 ID 选取近 30 天最新有效主图，缺失或加载失败时使用 `assets/placeholder.svg`。`original_url` 只出现在详情中。有效时，只有「前往原商品官网」按钮在新标签页打开它。
- 新旧归档都由列表直接返回图片，无须先访问详情。仅在配置了淘宝联盟且归档缺图时，列表才按当前展示的商品 ID 尝试补图，每次最多 20 件。翻页时前端可在同一列表请求中用 `X-Goods-Image-Ids` 标明本页缺图的 ID，以逗号分隔。此提示不改变商品总数、排序或筛选结果。
- 上述旧记录没有主图和原始链接，所以这些字段为 `null`。新归档从联盟单品数据的 `pict_url` 和 `url` 保存对应字段。旧记录可使用明确的数字商品 ID 生成平台链接，或在配置了淘宝联盟时按 ID 尝试补齐。查不到原链接时禁用按钮，不跳转搜索页。
- 来自实时查询的详情可选用 `?source=tb` 或 `?source=jd&elite=1`（京东频道 1 至 3）。需要对应平台凭证。实时结果没有可比记录时，最低价和降幅为 `null`。
- 无效 ID 返回 HTTP 400，商品不存在返回 404，实时请求过于频繁返回 429，服务异常返回 500。错误响应示例如下。

```json
{
  "error": "未找到这件商品的归档记录"
}
```
