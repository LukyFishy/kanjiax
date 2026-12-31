# 砍价侠 KanjiaX

**买之前问一句，帮你省钱避坑。**

![砍价侠好价首页，含搜索、降价榜、九类商品与价格走势](docs/images/kanjiax-home.png)

**在电脑上打开** · 在当前分支的仓库页面选择 **Code → Download ZIP** 并解压。安装 Python 3.10 或更高版本后，在 Windows 上双击 `启动砍价侠.bat`。在其他系统可进入项目目录运行 `python web.py`。浏览器将打开好价首页。

- 选择「全部」浏览和搜索清单、近 30 天报价及已接入的联盟商品。没有历史价格也能查看商品，缺失的历史指标显示「无」。点商品卡片或「看走势」进入站内详情页，点「前往原商品官网」才会在新标签页打开原商品链接。降幅按近 30 天内已记录的最高价计算。
- 配置淘宝联盟后，首页按采集关键词和搜索词分页查询。配置京东联盟后，首页轮流读取三个京粉精选频道，按标题和分类筛选。可浏览范围取决于联盟接口返回的商品。未配置时仍可浏览本地商品。
- 商品图片取自各自的采集记录或实时接口。缺图时显示占位图，无法确定原链接时官网按钮不可用。规格和优惠以结算页为准。
- 爱心将当前报价和走势保存在此浏览器的「我的收藏」中。清除网站数据会移除收藏。需要持续跟踪商品时，请使用「采集清单」。
- 在「实时查询」里可以搜索淘宝、查询单品或浏览京东频道。真实联盟查询需要对应平台的凭证。
- 首页需要通过本地服务或已部署的后端读取商品。见[商品接口、返回示例和异常说明](docs/goods-api.md)。

一个面向消费者的 AI 购物决策引擎。输入商品关键词或链接，输出一句话决策——**买 / 等 / 换**，且每条结论附带可验证的证据链。

真实数据走**淘宝联盟 / 京东联盟官方 API**，不采用爬虫。仅依赖 Python 标准库，无第三方包。

```bash
git clone https://github.com/jiaojiaosr4/kanjiax.git
cd kanjiax
python main.py
```

## 四种运行模式

| 命令 | 数据源 | 是否需要凭证 |
|---|---|---|
| `python main.py` | 内置示例数据（离线演示） | 不需要 |
| `python main.py --tbk "耳机"` | 淘宝联盟物料搜索（升级版接口） | 需要淘宝凭证 |
| `python main.py --item "商品ID或链接"` | 淘宝商品详情（升级版接口） | 需要淘宝凭证 |
| `python main.py --jd [频道号]` | 京东京粉精选真实商品 | 需要京东凭证 |

`--jd` 频道号可省略，默认 1，试 `--jd 2` 可换频道。各模式在当前目录生成 `report.html`，页首显示查询对象、来源和生成时间。查询失败会写入失败报告并以非零状态退出。

> **关于示例数据**：仅用于离线演示决策引擎的逻辑，不代表真实商品结果。要看真实数据请用 `--tbk` / `--item` / `--jd`，页面顶部会标明本次数据来源。

## 课堂演示页

根目录 `classroom.html` 是一份**单文件静态快照**：logo、商品图全部内联，断网也能打开，双击即用。

- 数据来自淘宝联盟官方 API 的真实商品快照（蓝牙耳机 / 保温杯 / 电动牙刷等 24 个商品）
- 价格、到手价、佣金、销量和主图来自该次接口查询
- **放映时不调用任何 API**：这是刻意的安全边界，避免现场网络 / 限流 / 密钥风险；答辩时另跑上面的 Python 模式证明真实接口可调通
- 课堂页使用商品快照的价格证据，淘宝单品查询可另外使用已核对的历史价。课堂页可查看同批候选价格，跨平台同款比价与评论去水仍待接入。
- 修改决策规则或商品快照后运行 `python build_snapshot_decisions.py` 重新生成课堂页中的价格建议。

想直接分享给朋友看界面：在仓库 **Settings → Pages → Build and deployment** 选 `main` 分支 / `root` 目录并保存，稍等片刻即可用 `https://jiaojiaosr4.github.io/kanjiax/` 访问（不带任何第三方域名）。

## 网页应用（双击即用）

不想敲命令？双击根目录的 `启动砍价侠.bat`，会自动打开好价首页。点击「实时查询」或「采集清单」进入对应功能，支持：

- **淘宝搜索**：输入关键词，实时调淘宝联盟 API，出划算度排序 + 最划算推荐
- **淘宝单品**：输入商品 ID 或链接，实时查详情，出 买 / 等 / 换
- **京东精选**：切换频道，实时拉京东京粉精选真实商品，出 买 / 等 / 换 + 证据链

凭证仍从 `config.json` 读取，密钥只在本地后端、不暴露到页面。实现为 `web.py`（后端，仅 Python 标准库）+ `web.html`（前端界面）。也可以手动启动：`python web.py`（`--port 9000` 指定端口，`--no-browser` 不自动开浏览器）。

## 公网部署（Render 免费版，推荐）

项目根目录已包含 `render.yaml`，纯 Python 标准库零依赖，免绑卡即可部署为真实公网网站：

1. 打开 [Render](https://dashboard.render.com) 并用 GitHub 登录
2. 点击 **New + → Blueprint**，选择仓库 `jiaojiaosr4/kanjiax`
3. 在环境变量提示页面填入你的联盟凭证（按需填写，密钥仅保存在 Render 服务端）：
   - 淘宝联盟：`TBK_APP_KEY`、`TBK_APP_SECRET`、`TBK_ADZONE_ID`
   - 京东联盟：`JD_APP_KEY`、`JD_APP_SECRET`（可选：`JD_UNION_ID`、`JD_SITE_ID`、`JD_POSITION_ID`）
4. 点击 **Apply**，等待约 1 分钟即可拿到公开 HTTPS 网址（手机、电脑通用）

> 免费版在 15 分钟无访问后会休眠，下次打开需等待约 30–50 秒唤醒；重启后本地 `price_history.sqlite3` 与 `watchlist.json` 改动会重置。如也使用 Vercel，仓库仍保留 `vercel.json` 与 `api/` 配置。

## 公网部署（Vercel，真实 API 线上版）

项目根目录已包含 `vercel.json` 与 `api/` 下的无依赖 Python Serverless 接口（`/api/status`、`/api/tbk`、`/api/item`、`/api/jd`）。部署后，好价首页 `index.html` 会自动探测并接入真实淘宝 / 京东联盟数据，密钥全部保存在 Vercel 环境变量中，不会暴露到浏览器。

1. 打开 [Vercel](https://vercel.com) → **Add New → Project** → 导入 `jiaojiaosr4/kanjiax`
2. 在 **Settings → Environment Variables** 中添加凭证（按需填写）：
   - 淘宝联盟：`TBK_APP_KEY`、`TBK_APP_SECRET`、`TBK_ADZONE_ID`
   - 京东联盟：`JD_APP_KEY`、`JD_APP_SECRET`（可选：`JD_UNION_ID`、`JD_SITE_ID`、`JD_POSITION_ID`）
3. 点击 **Deploy**，部署完成后即可通过分配的 HTTPS 域名直接访问真实网页（手机、电脑通用）

> Vercel 提供实时查询。GitHub Actions 负责每日采集，本地运行 `python web.py` 可管理本机清单和手动采集。

## 配置联盟 API

复制 `config.example.json` 为 `config.json`，按下面两段填写。**每人用自己的凭证**。

### 淘宝联盟（tbk）

1. 注册阿里妈妈（pub.alimama.com）并实名认证
2. 媒体备案，类型选「导购媒体」（公众号 / 小红书均可）
3. 创建应用，获取 `AppKey` 与 `AppSecret`
4. 获取推广位 PID（格式 `mm_账号_媒体_推广位`），取末段数字作为 `adzone_id`
5. 物料搜索需申请权限包 **27939**「淘宝客【推广者】商品物料获取」，审核通过后可用

### 京东联盟（jd）

1. 注册京东联盟开放平台（union.jd.com/openplatform）
2. 创建「导购媒体（社交媒体推广）」资质，等待审核通过
3. 取得 `appkey` / `secretkey`
4. 创建推广位，取得 `unionId` / `siteId` / `positionId`（三者拼接即 PID）

**京东权限边界（实测，非推测）**：

| 接口 | 状态 |
|---|---|
| `jd.union.open.goods.jingfen.query` 京粉精选 | ✅ 可用，本适配器主通道（基础权限包内） |
| `jd.union.open.goods.promotiongoodsinfo.query` 按 SKU 查详情 | 403，需网站 / APP 或更高等级 |
| `jd.union.open.goods.query` 关键词搜索 | 403，需 V2 等级（月 3 万单 / 3 万 UV，个人拿不到） |
| `jd.union.open.promotion.common.get` 通用转链 | 2001701，导购媒体 siteId 不支持 |

因此京东模式是「**按频道拉取真实商品 → 划算分排序 → 买 / 等 / 换 + 证据链**」，不是关键词搜索。用到的真实字段：标价 / 券后价 / 佣金率 / 30 天订单 / 评论数 / 好评率 / 券面额 / 店铺评分 / 破价标签 / 主图。

### 也可以走环境变量

环境变量中的必填凭证齐全时优先使用环境变量，否则读取 `config.json`。淘宝的搜索和单品查询使用同一套配置。

```bash
export TBK_APP_KEY="..." TBK_APP_SECRET="..." TBK_ADZONE_ID="..."
export JD_APP_KEY="..." JD_APP_SECRET="..." JD_UNION_ID="..." JD_SITE_ID="..." JD_POSITION_ID="..."
```

## 决策引擎

联盟商品缺少可用的标价或到手价时，报告标注价格未知，暂停折扣判断和排序。接口返回的无效商品记录会被跳过并计数，整批不可用时生成失败报告。

淘宝单品和课堂快照使用同一套价格建议。接口标价至少 500 元、显示降幅至少 80% 时，提示「等」并核对同规格成交价。其余商品在当前价未触发历史高位信号时，折扣达到 15% 给出「买」，表示可考虑入手。京东的「换」要求同末级类目存在到手价更低的候选，具体型号和规格仍需核对。

### 评论去水（可解释规则）

检测两类刷单信号，规则全部可解释：

1. **模板话术检测**：好评同时包含「物流」+「质量 / 不错 / 好 / 满意」类高频词
2. **时间集中检测**：至少三条模板好评出现在同一组三个连续自然日内

同时提取 1–2 星评论中提及的质量关键词。示例模式同时满足集中评论占比至少 25% 和低星评论命中关键词时，会给出「换」建议。

### 历史价格判断

以「距近 30 天最低点的距离」判断当前位置：

- 当前价 ≥ 最低价 × 1.10 → 高位（建议等）
- 当前价 ≤ 最低价 × 1.05 → 低位（可入手）
- 否则 → 均值区间

### 决策优先级

1. 疑似模板评论比例和低星评论关键词同时触发规则 → **换**
2. 当前价处于高位 → **等**
3. 当前价处于低位且评论正常 → **买**
4. 默认 → **买**

### 划算度评分

课堂页和 Python 淘宝搜索使用相同的规则。划算分为折扣百分比 × 60% 加销量归一化得分 × 40%。淘宝按日销 50 件、京东按近 30 天 1,500 单封顶。佣金率仅展示。

### 记录真实历史价

```bash
python main.py --item "商品ID或链接" --track-price
```

指定 `--track-price` 后，将到手价、标价和促销信息存入本地 `price_history.sqlite3`。报告显示最近 30 个自然日中实际记录的点。默认记录和旧版数据库中的记录均按条件未知处理，可以查看。

要把观察价格用于决策，先在平台核对型号、规格、套餐和优惠资格，再为每次观测填写相同的条件：

```bash
python main.py --item "商品ID或链接" --track-price --price-spec "型号A 黑色 单机" --price-eligibility "普通用户 满299减50"
```

仅在规格、优惠条件、接口价格来源和促销明细一致时比较，至少记录 3 天后启用历史价信号。当前到手价达到该条件下已记录最低价的 110% 时会提示观望。

## 项目结构

```
kanjiax/
├── engine.py              # 决策引擎：比价 + 历史价 + 评论去水 + 决策 + 排序
├── adapter.py             # 淘宝联盟适配器（升级版物料搜索 / 商品详情）
├── jd_adapter.py          # 京东联盟适配器（京粉精选 + 签名 + 字段规整）
├── data.py                # 内置示例商品数据
├── main.py                # 入口：四种运行模式 + 报告渲染
├── config.example.json    # 联盟 API 配置模板（淘宝 + 京东）
├── demo_products.md       # 课堂演示用真实商品链接清单
├── index.html             # 好价首页、搜索、收藏与走势详情
├── assets/                # 页面样式、品牌和品类示意图
├── classroom.html         # 课堂演示页（单文件静态快照，双击即开）
├── build_snapshot_decisions.py # 从 Python 规则生成课堂快照的价格建议
├── price_history.py       # 淘宝单品到手价的 SQLite 记录
├── collect_prices.py      # 每日价格采集脚本（手动清单 + 关键词自动发现）
├── watchlist.json         # 每日采集清单（规格/条件需人工核对）
├── watchlist_auto.json    # 关键词自动发现的采集池（由采集脚本生成）
├── collect_keywords.json  # 品类关键词配置（自动发现用）
├── goods_data.py          # 商品列表、详情字段及链接校验
├── web.py                 # 本地网页应用后端（实时查询，双击启动）
├── web.html               # 网页应用前端界面
├── 启动砍价侠.bat        # 双击一键启动网页应用
├── tests/                 # 离线回归测试
├── README.md
└── LICENSE
```

## 能力边界与路线图

| 能力 | 示例模式 | 淘宝联盟 | 京东联盟 |
|---|---|---|---|
| 真实价格 / 券后价 / 佣金 | 演示数据 | ✅ 真实 | ✅ 真实 |
| 真实销量 / 订单 / 好评率 | 演示数据 | ✅ 真实 | ✅ 真实 |
| 划算度排序推荐 | 演示数据 | ✅ | ✅ |
| 跨平台比价 | 演示数据 | 仅淘宝系 | 仅京东系 |
| 历史价格走势 | 演示数据 | 单品查询可逐日积累 | 待接入 |
| 评论去水 | 演示数据 | 待接入（联盟不提供评论） | 待接入 |

路线图：

- [x] 决策引擎核心（比价 + 历史价 + 评论去水 + 决策）
- [x] 淘宝联盟 API 真实数据源（升级版物料搜索 + 商品详情）
- [x] 京东联盟 API 真实数据源（京粉精选通道）
- [x] 划算度排序推荐
- [x] 本地 SQLite 记录淘宝单品历史价（需使用联盟凭证逐日查询）
- [ ] 评论数据源接入（让评论去水跑在真实评论上）
- [ ] 拼多多（多多进宝）适配器，补齐跨平台比价
- [ ] 对话式交互入口

## 运行测试

```bash
python -m unittest discover -s tests
```

测试使用模拟 API 响应和临时数据库，无需联盟凭证。安装 Node.js 后可额外运行课堂页与 Python 的评分一致性检查。可运行 `python build_snapshot_decisions.py --check` 检查快照决策是否需要更新。

## 每日采集

GitHub Actions 的「定时采集价格」以每天 **10,000 个去重商品 ID** 为目标，优先查询手动清单，再从自动池补足。例如手动清单有 28 件且无重叠时，自动池需要 9,972 件。下架、无推广资格、可用搜索结果不足及联盟限流都可能导致当天成功数低于目标。实际结果请查看运行摘要中的「新成功」「已跳过」和「目标缺口」。

### 上线前检查

定时任务计划在北京时间每天 10:00 运行，也支持手动触发。向主分支推送清单、采集脚本、存储或淘宝适配器等相关修改也会触发。需要在仓库的 Actions Secrets 中配置 `TBK_APP_KEY`、`TBK_APP_SECRET`、`TBK_ADZONE_ID`，并允许工作流写入仓库。密钥不得写进清单和代码。

请按淘宝联盟账号的可用配额设置仓库 **Settings → Secrets and variables → Actions → Variables**。这些变量只控制后台采集，网站实时查询也可能使用同一账号的配额。

| 变量 | 默认值 | 作用 |
| --- | ---: | --- |
| `COLLECT_TARGET` | 10000 | 手动和自动清单去重后的目标总数。可先设为 2000 试跑，再逐步提高。下调目标不删除已有商品。 |
| `COLLECT_QPS` | 2 | 所有采集线程合计每秒允许发起的请求数 |
| `COLLECT_MAX_REQUESTS` | 13000 | 每轮请求上限，包含搜索、查询、网络重试和替换建议。当天多次运行会分别计数。 |

每秒 2 次、单品逐个查询时，仅 10,000 次单品请求的理论下限约为 83 分钟。首次扩池还要执行搜索，每轮最多 101 × 15 = 1,515 次基础搜索。以上默认值是运行参数，账号实际限额以联盟后台为准。脚本到 260 分钟停止发新请求，工作流总时限 300 分钟，留出时间保存已完成的数据。收到 HTTP 429 时停止发起新请求。

### 本地预演

在项目根目录运行下列命令。预演只读配置，不联网、不写库，末尾会显示自动池缺口、并发数和请求上限。

```bash
python collect_prices.py --dry-run --discover --target-total 10000 --discovery-pages 15 --workers 4 --qps 2 --max-requests 13000
```

本地不指定总目标时保留原有 `--max-auto` 用法，默认自动池上限 1,000 件，每词搜索 1 页，串行查询。`--target-total` 与 `--max-auto` 不能同时使用。手动清单始终优先。自动发现随 `--archive-dir` 启用，也可以用 `--discover` 或 `--no-discover` 单独控制。

### 自动发现与报价归档

1. 按 `collect_keywords.json` 中的关键词轮流翻页，每页搜索 20 件，过滤配件并排序后每词每页最多新增 `limit` 件。已有商品 ID、近期已知的响应 ID，以及标题和主图同时相同的新增候选会被跳过。不会因为名称相似合并历史。空页或搜索失败会停止该词本轮翻页，自动池满后不再搜索。
2. 合并手动清单 `watchlist.json` 和自动池 `watchlist_auto.json`。工作流使用 `--resume-today`，同一天重跑跳过当天已成功归档且规格和优惠条件相同的商品。单次采集在写出归档前被强制取消时，未发布的结果无法从仓库恢复。
3. 4 个线程共享限速，按 ID 单独查询。淘宝可能重新编码动态 ID，因此只在一对一响应中沿用清单 ID，另存 `response_id` 供核对。无结果会在 1 秒后复查一次，瞬时错误按 2 秒、5 秒等待后重试。仅为前 20 个无结果的商品搜索替换建议，需人工核对。
4. 从 `history/` 恢复最近 30 天报价。主线程每 100 件分批写入 SQLite，同商品同条件每天保留最新报价。成功报价写入北京时间命名的 JSON 数组，每行一条。保留最近 30 天的归档文件，清理旧文件不会清除 Git 历史。清单和归档会随仓库公开，避免填写个人信息。
5. `--strict` 下部分失败或目标不足会标红。已有成功报价仍会提交，失败时备份本轮报价文件。整批没有新成功报价时不会覆盖旧档。大商品列表在客户端支持时启用 gzip 压缩，解压后的 JSON 结构保持一致。

运行 `python -m unittest discover -s tests -p test_collect_scale.py` 可离线验证 10,000 件模拟采集、分页去重、限速、部分失败和同日补采。模拟测试不消耗联盟配额，也不代表实际联网耗时。

### 填写 watchlist.json

清单里每个商品的 `specification`（型号/规格/套餐）和 `eligibility`（优惠资格/适用条件）**必须人工核对后填写，不能凭空编**。两个字段都留空时，当日记录仍会保存，但不会进入可比序列：

```json
[
  {"item_id": "商品ID", "name": "商品名", "specification": "", "eligibility": ""}
]
```

核对好一个商品后，填上相同条件（例如）：

```json
{"item_id": "商品ID", "name": "商品名", "specification": "型号A 黑色 单机", "eligibility": "普通用户 满299减50"}
```

`specification` 与 `eligibility` 必须**同时填写或同时留空**。在本地「采集清单」点「核对」，对照商品页和结算页填写两项后保存。将清单提交到主分支后，后续定时采集才会使用这些条件。过去待核对的记录只供查看。相同规格、优惠资格、价格来源和促销明细在近 30 天内至少记录 3 天后，`main.py --item ... --track-price --price-spec ... --price-eligibility ...` 才会启用历史价信号。

### 用法

```bash
python collect_prices.py --dry-run         # 只打印清单与核对状态，不联网、不写库
python collect_prices.py                   # 采集清单内全部商品并记录价格
python collect_prices.py --archive-dir history --strict  # 恢复归档、采集并保存成功报价（自动发现默认开启）
python collect_prices.py --db 路径         # 指定数据库文件（测试用）
python collect_prices.py --watchlist 路径  # 指定清单文件
python collect_prices.py --discover        # 无条件启用关键词自动发现
python collect_prices.py --no-discover     # 关闭自动发现（即使带 --archive-dir）
python collect_prices.py --keywords 路径   # 指定品类关键词配置（默认 collect_keywords.json）
python collect_prices.py --auto-watchlist 路径  # 指定自动采集池文件（默认 watchlist_auto.json）
python collect_prices.py --max-auto 1000   # 自动采集池总量上限
```

自动发现在带 `--archive-dir` 时默认开启，可用 `--no-discover` 关闭；不带 `--archive-dir` 时默认关闭，可用 `--discover` 开启。`--dry-run --discover` 只校验关键词配置结构，不联网、不写库。

单个商品查询失败会打印原因并继续采集其余商品，结束时汇总成功和失败数。清单为空或整批失败时返回非零退出码。默认模式允许部分成功，`--strict` 要求全部成功。

### 用 Windows 任务计划程序每天 10:00 自动运行

1. 按 `Win + R` 输入 `taskschd.msc`，打开「任务计划程序」
2. 右侧「创建任务」，名称填「砍价侠每日采集」，勾选「不管用户是否登录都要运行」
3. 「触发器」新建，设为「每天」，开始时间 `10:00`
4. 「操作」新建，操作选「启动程序」：
   - 程序/脚本：`python`
   - 添加参数：`collect_prices.py`
   - 起始于：仓库目录的绝对路径（按本机实际路径修改，如 `D:\WorkBuddy产物\kanjiax`）
5. 确定后，每天 10:00 会用当前目录的 `config.json` 凭证自动采集并写库

## 团队协作流程

推荐工具：**GitHub Desktop + VS Code**，仓库 `main` 分支为主干。

| 步骤 | 做法 |
|---|---|
| ① 同步最新版 | GitHub Desktop 切到 `main` → `Fetch origin` → 若出现 `Pull origin` 再点一下 |
| ② 为任务建分支 | 从最新 `main` 点 `Current Branch → New Branch`，如 `feature/jd-report`、`docs/readme` |
| ③ 修改并上传 | VS Code 改文件 → GitHub Desktop 填写提交说明 → `Commit` → 首次 `Publish branch`，之后 `Push origin` |
| ④ 请人检查并合并 | GitHub 发起 Pull Request（目标选 `main`）→ 请一位队友试跑 / 审阅 → 通过后 `Merge pull request` |

规则：

- 不要在 `main` 上直接改；按任务建分支，谁改了什么在提交记录里一目了然
- 两个人改同一文件的不同位置，Git 通常能自动合并；改到同一行需一起确认最终写法
- 第一次协作可让每人新建一个自己的 `.md` 文件，完整走一遍「提交 → 审核 → 合并」
- 几个人实时共同写同一份 Word / PPT 时，用腾讯文档、飞书或 Microsoft 365 更顺手；源码和 Markdown 说明继续放 GitHub

## 安全提醒

- **`config.json` 含联盟密钥，已被 `.gitignore` 忽略，绝不提交、绝不发群里、绝不打包发人**
- 每位协作者复制 `config.example.json` 自行申请凭证
- `classroom.html` 是静态快照，内联内容只有商品图与 logo，不含任何凭证
- 报告里「待接入」的能力不要临时编数据顶替，答辩时如实说明边界

## 关于爬虫

本项目不采用爬虫作为数据源。原因：国内电商对 headless 浏览器有强反爬（实测京东对 headless 返回首页而非商品页），爬虫脆弱且存在合规风险。走联盟官方 API 是合规、稳定的路径，顺便打通返佣商业闭环。

## License

MIT License — 见 [LICENSE](LICENSE)

## 作者

岑维上 · [jiaojiaosr4](https://github.com/jiaojiaosr4)

协作者及各自贡献以 GitHub 提交记录与 PR 为准。
