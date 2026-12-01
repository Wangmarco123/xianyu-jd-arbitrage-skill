---
name: xianyu-jd-arbitrage
description: |
  闲鱼·京东代发自动化：京东「只搜不点详情」取价（内置节流与熔断）、品牌官网取无水印产品图、
  闲鱼网页端批量上架（CDP 可信点击绕 isTrusted）、发布后体检（是否被无忧卖锁定 / 文案是否生效）。
  发布价规则：闲鱼价 = 京东价 − 200；文案固定「京东官方直发 / 优惠 200 / 公司礼品卡折价套现 /
  非质量问题不退不换 / 质量问题走京东官方售后」，且不承诺开具发票。
  闲鱼站内找货：说一句「大概意思」（品牌/品类/预算/容量），直接在闲鱼搜索里筛出候选并排序比价。
  何时调用：要在闲鱼里按描述找货/比价、问「闲鱼上有没有××、多少钱合适」、把京东/官网商品搬去闲鱼卖、问「京东价多少顺便上架」、要做代发/无货源上架、
  要批量发布闲鱼商品、要测京东风控节流、要判断闲鱼宝贝是否被无忧卖锁住时。
  trigger 信号：闲鱼、找货、比价、行情、上架、代发、无货源、京东取价、京东直发、无忧卖、isTrusted、发布没反应、
  苹果/华为/相机/镜头上架、闲鱼改不了文案、闲鱼下架不生效。
  不适用于：闲鱼标题 SEO（用 xianyu-title-seo）、图片精修/主图设计（用 xianyu-product-images）、
  违禁词检测（用 xianyu-prohibited-checker）、抖音/小红书内容发布。
---

# 闲鱼·京东代发自动化

把「京东取价 → 官网取图 → 闲鱼上架 → 发布体检」串成一条可重复执行的流水线。
所有浏览器操作都复用**用户自己已登录的 Chrome**（通过本仓库的 Xianyu Bridge 扩展），不新建浏览器、不碰 Cookie。

## 前置检查（每次任务开始先跑）

```bash
python scripts/bridge_ctl.py ensure     # 没起就拉起来（空闲 15 分钟自动退出，不常驻）
python scripts/doctor.py
```

必须全部 OK 才能继续：
- `websockets OK` / `Pillow OK`
- `bridge server: up`
- `extension: connected`
- `set_match: ok` ← 这条最关键，失败说明加载的是没打补丁的旧扩展

### 桥服务按需启停（不常驻、不开机自启）

```bash
python scripts/bridge_ctl.py ensure       # 任务开始：没起就起
python scripts/bridge_ctl.py status       # 看扩展连接 / 空闲倒计时
python scripts/bridge_ctl.py stop         # 任务结束：立刻关掉
```

- 拉起时默认带 `--idle-exit 900`：900 秒没有脚本活动就自己退出；下次被拉起时扩展 3 秒内自动重连。
- 任务结束主动 stop 更干净，忘了 stop 也会自动退。
- 开机自启默认关闭，需要时用 `bridge_ctl.py autostart-on` 临时打开。

### 登录态前提

京东搜索页需要**已登录**。被跳到 `passport.jd.com` 时脚本返回 LOGIN_REQUIRED（退出码 4），
这不是软封：让用户在 Chrome 里登录京东后重跑即可。

## 六条硬规则（违反必踩坑）

1. **发布类目固定 `其他闲置`**
   > 手机类目发布后会被自动纳入「无忧卖」，之后文案改不动、下架/删除点了不生效。
   > 实测对照：同账号同文案，手机类目被锁死，其他闲置可正常编辑。服务费两者相同（1.6%）。

2. **绝不打开京东商品详情页**（`item.jd.com` / `item.m.jd.com`）
   > 详情页是封禁主因：连续抓 11–13 个即封 60 分钟，解封后只够再抓 1 个。
   > 只用搜索页 `search.jd.com` 取「标题 + 价格 + 是否自营」。

3. **京东搜索返回 0 条 = 软封信号，立即终止本轮**
   > 不要重试。静置 ≥2 小时后单条测试，恢复正常（30 条）再继续。

4. **图片一律用品牌官网**，不用京东主图
   > 京东自营主图普遍带「双11促销条 + JD.COM 水印 + 促销价」，搬去闲鱼会价格打架、判搬运。

5. **发布按钮必须用 CDP 可信点击**
   > 闲鱼校验 `event.isTrusted`，`element.click()` 无效。用 `xyclient.py` 的 `click_trusted()`。

6. **发布后 60 秒内必须体检**
   > `python scripts/postcheck.py <item_id>`：确认「文案已生效 / 无无忧卖标记 / 下架按钮可用」。
   > 一旦发现被无忧卖锁定：**立即停止后续同类发布**，不要反复重试（只增加异常操作记录）。

## 定价规则

```
闲鱼标价 = 京东价 − 200
实际到手 = 京东价 − 200 − 京东价 × 1.6%（鱼小铺服务费，按到售价计）
```

**价格口径坑**：京东搜索页显示的多是「券后到手价」，比详情页 `jdPrice` 低几百
（实测 iPhone 18 Pro 512G：11699 vs 11999）。只用搜索价定价时：
- 要么在文案里注明「以京东页面实际显示为准」；
- 要么加 300 元安全垫再减 200，避免倒挂亏损。

## 文案规则（直接照抄，改动前看 references/listing-copy.md）

必备五段：价格对比、为什么便宜（礼品卡折价）、发货方式（京东官方直发）、
售后（非质量问题不退不换 / 质量问题走京东官方售后）、交易方式（只走平台）。

**绝对不要写**：
- 「可开发票 / 提供发票 / 原封带票」—— 代发场景兑现不了，且已被用户明确要求删除；
- 「全新正品保证赔偿」等无法自证的承诺；
- 微信/QQ/手机号等站外联系方式（直接违规）；
- 其他平台的商品链接。

## 标准流程

### Step 0-A 闲鱼站内找货（默认先跑这个）

用户说「帮我找个××」「大概几千块的××」「闲鱼上有没有××」时：

```bash
# 说人话：品牌/品类/型号/容量/颜色/预算/数量都能解析
python scripts/xy_search.py --brief "iPhone 15 256G 三千以内，个人自用最好"

# 只给条件（最可控，Agent 解析完直接传）
python scripts/xy_search.py --keywords "iPhone 15 256G" --min-price 2000 --max-price 3000

# 排序：match 匹配度 / price_asc / price_desc / want 想要人数
python scripts/xy_search.py --brief "MacBook Air M2 五千以内" --sort want --limit 10
```

- 只读：只搜索、只读结果页，不点进详情、不发消息、不下单。
- 过滤：价格区间 + 黑词（配件/保护壳/贴膜/出租/求购/回收/维修/定金…）。
- 打分：型号 > 品牌 > 品类 > 容量/颜色；说好 256G 却给 128G 的扣分，但不会直接删。
- 输出 `data/xy_find_<时间>.json`，带价格统计（最低/中位/最高），可直接看行情。
- 退出码：0 有结果 / 2 无结果 / 4 扩展未连接。

解析能力（京东链路共用同一份 `nlparse.py`）：品牌（苹果/华为/小米/三星/索尼/佳能/尼康/富士/大疆/
联想/戴尔/华硕/荣耀/OPPO/vivo/微软）、品类（手机/笔记本/平板/相机/镜头/耳机/手表/显示器/主机/游戏机）、
型号（iPhone 18 Pro Max / Mate 80 / Galaxy S25）、容量（512G/1T）、颜色、
预算（8000-12000、一万二左右、一万一以内、8000以上、预算1万）、数量（两台）。

### Step 0-B 京东取价（可选，只有把京东自营的货搬去闲鱼时才用）

前提：Chrome 里**已登录京东**；没登录会返回 LOGIN_REQUIRED（退出码 4），不是软封。

```bash
python scripts/find_products.py --brief "帮我一万二左右找台苹果笔记本，要全新的自营"
python scripts/find_products.py --keywords "MacBook Air" --min-price 8000 --max-price 12000
python scripts/find_products.py --brief "华为非凡大师 一万一以内" --products-out products.json
```

输出 `data/find_<时间>.json`：每条带京东价、闲鱼标价（京东价 − discount）、分数、sku。
退出码：0 有候选 / 2 无符合条件 / 3 触发熔断 / 4 京东未登录。

### Step 1 取价（京东搜索页，不点详情）

```bash
python scripts/jd_search.py --scope scope.jsonc --max-kw 3
# 输出 data/search_<关键词>.json，qualified 字段已过滤：自营 + 价格 ≥ 门槛 + 排除定金/分期
```

熔断逻辑：任一关键词返回 0 条 → 立刻结束整轮并写 `data/search_summary.json`。
节流：默认 45 秒/关键词，单轮 ≤6 个。**不要调小**。

### Step 2 取图（品牌官网）

```bash
# 苹果：先列出可用图片名
python scripts/images.py apple --list-page https://www.apple.com.cn/shop/buy-iphone/iphone-18-pro
# 下载（可多个 name）
python scripts/images.py apple --item-dir items/100317829557 \
  --names iphone-18-pro-max-finish-select-silver-202609
```

非苹果品牌：用 `--urls` 传入官网图片直链（脚本会转白底 JPG）。
华为/相机/镜头的图源补充方法见 `references/pitfalls.md` 规则 7。

### Step 3 生成文案与队列

```bash
python scripts/listings.py --products products.json
# 产出 items/<id>/desc.txt + queue.json（price = jd_price - 200）
```

### Step 4 上架

```bash
python scripts/publish.py --products products.json --id 100317829557 --dry-run   # 只填表
python scripts/publish.py --products products.json --id 100317829557            # 真发
```

必须走 `publish.py`，它会：填描述 → 填价格 → 上传图 → 选「其他闲置」→ 选「包邮」→ 可信点击发布。

### Step 5 体检（不可跳过）

```bash
python scripts/postcheck.py <item_id> [...]
```

判据：
- `copy_ok: true` ← 文案已生效（含「【售后】」且不含「发票」）
- `wuyoumai_marker: false`
- `action_buttons` 含「下架」「删除」

任一条不符 → 停止本轮，按硬规则 6 处理。

## 命令速查

| 脚本 | 用途 |
|---|---|
| `doctor.py` | 环境自检 |
| `bridge_ctl.py` | 桥按需启停（start/ensure/stop/status/autostart-*） |
| `bridge_server.py` | 桥本体，通常由 bridge_ctl 拉起，空闲自动退出 |
| `xy_search.py` | 闲鱼站内找货：自然语言 → 搜索 → 过滤 → 打分排序 |
| `find_products.py` | 京东取价找货（可选链路，需登录京东） |
| `nlparse.py` | 自然语言解析器（两条链路共用） |
| `jd_search.py` | 京东只搜取价 + 熔断 |
| `images.py` | 官网图下载 → 白底 JPG |
| `listings.py` | 文案/价格/队列生成 |
| `publish.py` | 闲鱼填表 + 可信点击发布 |
| `postcheck.py` | 发布后体检 |

## 失败处理

| 现象 | 原因 | 处理 |
|---|---|---|
| `set_match: UNSUPPORTED` | 加载了旧扩展 | 删旧扩展，重新加载 `extension/`，点一次「重新加载」 |
| `extension: disconnected` | 扩展没连上桥 | 确认 `bridge_server.py` 在跑；`chrome://extensions` 里点重新加载 |
| 京东搜索 0 条 | 软封 | 停 ≥2 小时，单条重测 |
| 京东详情页跳 `limit.html` | 详情页封禁 | 本流程不该打开详情页；若出现立即停止 |
| 发布点了没反应 | isTrusted 校验 | 必须用 `click_trusted`，不能用 JS click |
| 发布后改文案不生效 | 被无忧卖锁定 | 停止重试；走 APP/客服解锁 |
| 弹窗里按钮点不中 | `scrollIntoView` 导致 rect 变 (0,0) | 把目标按钮 `position:fixed` 钉住再点 |

## 参考文档

- `references/pitfalls.md` — 全部实测踩坑台账（含时间线与证据）
- `references/listing-copy.md` — 文案模板、合规红线、定价口径
- `references/risk-control.md` — 京东风控实测与恢复策略
