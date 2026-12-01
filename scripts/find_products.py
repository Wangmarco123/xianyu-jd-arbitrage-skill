#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
按「大概意思」找货：说一句话 → 解析品牌/品类/型号/预算 → 京东搜索页取价 → 打分排序。

不做的事：不打开京东详情页（封禁主因），不写文案，不上架。

用法
  # 1) 说人话，脚本自己解析
  python find_products.py --brief "帮我一万二左右找台苹果笔记本，要全新的自营"

  # 2) 直接给条件（推荐给 Agent 用，最可控）
  python find_products.py --keywords "MacBook Air" --min-price 8000 --max-price 12000 --state 512G 银色

  # 3) 结构化意图（JSON）
  python find_products.py --intent '{"brand":"苹果","category":"笔记本","min_price":10000,"max_price":14000,"keywords":["MacBook Pro"]}'

输出
  data/find_<时间>.json   解析结果 + 候选清单（含京东价/闲鱼标价/分数）
  --products-out 可直接喂给 listings.py / publish.py
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from xyclient import BridgePage  # noqa: E402
from jd_search import EXTRACT_JS, STATE_JS, load_scope, price_ok  # noqa: E402
import bridge_ctl  # noqa: E402

DATA = os.path.join(ROOT, "data")
os.makedirs(DATA, exist_ok=True)

BRANDS = {
    "苹果": ("苹果", "apple", "iphone", "ipad", "macbook", "mac mini", "imac", "airpods", "苹果电脑"),
    "华为": ("华为", "huawei", "mate", "pura", "matebook", "非凡大师"),
    "小米": ("小米", "xiaomi", "红米", "redmi"),
    "三星": ("三星", "samsung", "galaxy"),
    "索尼": ("索尼", "sony"),
    "佳能": ("佳能", "canon"),
    "尼康": ("尼康", "nikon"),
    "富士": ("富士", "fujifilm"),
    "大疆": ("大疆", "dji"),
    "联想": ("联想", "lenovo", "thinkpad", "拯救者"),
    "戴尔": ("戴尔", "dell", "xps"),
    "华硕": ("华硕", "asus", "rog"),
    "荣耀": ("荣耀", "honor"),
    "OPPO": ("oppo", "find x"),
    "vivo": ("vivo", "iqoo"),
    "微软": ("微软", "surface"),
}

CATEGORIES = {
    "手机": ("手机", "电话", "iphone", "mate", "pura", "galaxy", "redmi", "nova", "find x",
             "iqoo", "非凡大师", "折叠屏", "旗舰机"),
    "笔记本": ("笔记本", "笔电", "电脑", "macbook", "matebook", "thinkpad", "laptop", "xps", "游戏本"),
    "平板": ("平板", "ipad", "pad"),
    "相机": ("相机", "微单", "单反", "摄像机", "camera"),
    "镜头": ("镜头", "lens", "大师镜头", "rf卡口", "e卡口"),
    "耳机": ("耳机", "airpods", "headphone", "耳塞"),
    "手表": ("手表", "watch", "腕表"),
    "显示器": ("显示器", "monitor", "屏幕"),
    "主机": ("主机", "台式", "mac mini", "imac", "mac studio", "一体机"),
    "游戏机": ("游戏机", "switch", "ps5", "playstation", "xbox"),
}

DEFAULT_KEYWORDS = {
    ("苹果", "手机"): ["iPhone 18 Pro Max", "iPhone 18 Pro", "iPhone 18"],
    ("苹果", "笔记本"): ["MacBook Pro", "MacBook Air"],
    ("苹果", "平板"): ["iPad Pro", "iPad Air"],
    ("苹果", "主机"): ["Mac mini", "iMac"],
    ("苹果", "手表"): ["Apple Watch"],
    ("苹果", "耳机"): ["AirPods Pro"],
    ("华为", "手机"): ["华为 Mate 80", "华为 Pura 80"],
    ("华为", "笔记本"): ["MateBook X Pro", "MateBook Fold"],
    ("华为", "平板"): ["华为 MatePad"],
    ("小米", "手机"): ["小米 17", "红米 K90"],
    ("三星", "手机"): ["三星 Galaxy S25"],
    ("索尼", "相机"): ["索尼 A7M5", "索尼 A7C2"],
    ("佳能", "相机"): ["佳能 R6 Mark II", "佳能 R5"],
    ("尼康", "相机"): ["尼康 Z6III", "尼康 Z8"],
    ("富士", "相机"): ["富士 X-T5", "富士 X100VI"],
}

GENERIC_CATEGORY_WORDS = {"手机", "电话", "笔记本", "笔电", "电脑", "平板", "相机", "微单",
                        "单反", "摄像机", "镜头", "耳机", "耳塞", "手表", "腕表", "显示器",
                        "屏幕", "主机", "台式", "一体机", "游戏机", "折叠屏", "旗舰机"}

COLORS = ("银色", "黑色", "白色", "深空黑", "石墨色", "金色", "紫色", "蓝色", "绿色",
          "星光色", "午夜色", "钛金属", "原色", "红色", "灰色")
BAD_WORDS = ("二手", "翻新", "官换", "拆封", "租赁", "维修", "定金", "预售", "配件",
             "贴膜", "保护壳", "支架", "数据线", "充电器")

CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
             "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}


def cn2num(text: str) -> float | None:
    """一万二 / 八千五 / 一万二千 / 两万 → 数字。口语省略位按常用读法还原。"""
    if not text:
        return None
    if text in CN_DIGITS and len(text) == 1:
        return float(CN_DIGITS[text])
    total, section, number = 0, 0, 0
    for ch in text:
        if ch in CN_DIGITS:
            number = CN_DIGITS[ch]
        elif ch in ("十", "百", "千"):
            section += (number or 1) * CN_UNITS[ch]
            number = 0
        elif ch == "万":
            section = (section + number) * 10000
            total += section
            section, number = 0, 0
        else:
            return None
    total += section + number
    if total == 0:
        return None
    # 口语省略：一万二 → 12000，三千五 → 3500
    m = re.fullmatch(r"([一二三四五六七八九两])万([一二三四五六七八九])", text)
    if m:
        return CN_DIGITS[m.group(1)] * 10000 + CN_DIGITS[m.group(2)] * 1000
    m = re.fullmatch(r"([一二三四五六七八九两])千([一二三四五六七八九])", text)
    if m:
        return CN_DIGITS[m.group(1)] * 1000 + CN_DIGITS[m.group(2)] * 100
    return float(total)


MONEY_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(万|w|W|千|k|K)?|([一二三四五六七八九十两]+万?[一二三四五六七八九]?)")


def money_value(num: str, unit: str | None) -> float | None:
    try:
        v = float(num)
    except Exception:
        return None
    if unit in ("万", "w", "W"):
        v *= 10000
    elif unit in ("千", "k", "K"):
        v *= 1000
    return v


def parse_price(text: str) -> tuple[float | None, float | None, str]:
    """返回 (min, max, 说明)。支持 8000-12000 / 一万二左右 / 预算 1 万 / 一万以上。"""
    t = text.replace("，", ",")
    # 区间
    m = re.search(r"([0-9]+(?:\.[0-9]+)?\s*[万千wWkK]?|[一二三四五六七八九十两]+万?[一二三四五六七八九]?)"
                  r"\s*(?:-|~|～|到|至|—)\s*"
                  r"([0-9]+(?:\.[0-9]+)?\s*[万千wWkK]?|[一二三四五六七八九十两]+万?[一二三四五六七八九]?)", t)
    if m:
        a = single_money(m.group(1))
        b = single_money(m.group(2))
        if a and b:
            return (min(a, b), max(a, b), "区间")
    # 单个金额 + 限定词
    best = None
    for mm in MONEY_RE.finditer(t):
        v = single_money(mm.group(0))
        if v and v >= 100:      # 忽略型号里的数字
            best = (v, mm.end())
    if best:
        v, end = best
        tail = t[end:end + 8]
        head = t[max(0, 0):max(0, end - len(str(int(v))))]
        if any(w in tail for w in ("左右", "上下", "附近", "差不多")):
            return (round(v * 0.85), round(v * 1.15), "约等于")
        if any(w in tail for w in ("以内", "以下", "不超过", "最多", "封顶", "上限")):
            return (None, round(v), "上限")
        if any(w in tail for w in ("以上", "起", "往上")):
            return (round(v), None, "下限")
        if "预算" in head or "预算" in t:
            return (round(v * 0.9), round(v * 1.1), "预算浮动")
        return (round(v * 0.85), round(v * 1.15), "约等于")
    return (None, None, "")


def single_money(s: str) -> float | None:
    s = s.strip()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(万|w|W|千|k|K)?", s)
    if m:
        return money_value(m.group(1), m.group(2))
    return cn2num(s)


def parse_brief(brief: str) -> dict:
    low = brief.lower()
    brand = None
    for name, aliases in BRANDS.items():
        if any(a.lower() in low for a in aliases):
            brand = name
            break
    category = None
    for name, aliases in CATEGORIES.items():
        if any(a.lower() in low for a in aliases):
            category = name
            break
    storage = ""
    m = re.search(r"(\d+)\s*(gb|g|tb|t)\b", low)
    if m:
        n = m.group(1)
        storage = (n + "TB") if m.group(2).startswith("t") else (n + "GB")
    colors = [c for c in COLORS if c in brief]
    model = extract_model(low)
    if not model:
        suffix = cn_model_suffix(brief, brand)
        # 「苹果笔记本」里的「笔记本」是品类不是型号，交给 DEFAULT_KEYWORDS
        if suffix and suffix not in GENERIC_CATEGORY_WORDS:
            model = suffix
    pmin, pmax, how = parse_price(brief)
    count = 1
    m = re.search(r"(\d+|[一二两三四五六七八九十]+)\s*(台|个|件|款|部)", brief)
    if m:
        raw = m.group(1)
        val = int(raw) if raw.isdigit() else (cn2num(raw) or 1)
        count = max(1, min(10, int(val)))
    return {"brand": brand, "category": category, "model": model, "storage": storage,
            "colors": colors, "min_price": pmin, "max_price": pmax,
            "price_note": how, "want_count": count}


MODEL_HINT = ("iphone", "ipad", "macbook", "mac mini", "imac", "mate", "pura", "galaxy",
              "redmi", "thinkpad", "matebook", "xps", "surface", "a7", "r6", "r5", "z6", "z8",
              "x-t", "x100", "switch", "ps5", "airpods")


def extract_model(low: str) -> str:
    words = re.findall(r"[a-z0-9][a-z0-9\-\.]*", low)
    hits = [w for w in words if any(w.startswith(h) or h in w for h in MODEL_HINT)]
    if not hits:
        return ""
    start = words.index(hits[0])
    seq = []
    for w in words[start:start + 6]:
        if re.fullmatch(r"\d{3,6}", w) or re.fullmatch(r"\d+(gb|g|tb|t)", w):  # 价格/容量，不并入型号
            break
        seq.append(w)
    return " ".join(seq).strip()


CASING = {"iphone": "iPhone", "ipad": "iPad", "macbook": "MacBook", "imac": "iMac",
          "airpods": "AirPods", "mac": "Mac", "pro": "Pro", "max": "Max", "plus": "Plus",
          "air": "Air", "mini": "mini", "ultra": "Ultra", "rs": "RS", "gt": "GT",
          "se": "SE", "mark": "Mark", "ii": "II", "iii": "III"}


def fmt_keyword(text: str) -> str:
    out = []
    for w in text.split():
        lw = w.lower()
        if lw in CASING:
            out.append(CASING[lw])
        elif re.fullmatch(r"[a-z]{1,3}\d{1,4}", lw):   # s25 / a7m5 / x100
            out.append(w.upper())
        else:
            out.append(w[:1].upper() + w[1:] if w.isalpha() else w)
    return " ".join(out)


def cn_model_suffix(brief: str, brand: str | None) -> str:
    """品牌后面的中文型号，如「华为非凡大师」「苹果手表」里的后半截。"""
    if not brand:
        return ""
    low = brief.lower()
    idxs = [low.find(a.lower()) for a in BRANDS[brand] if low.find(a.lower()) >= 0]
    if not idxs:
        return ""
    start = min(idxs)
    alias_len = max(len(a) for a in BRANDS[brand] if low.find(a.lower()) == start)
    tail = brief[start + alias_len:start + alias_len + 12]
    tail = re.split(r"[，。,.!?！？、\s]|以内|以上|以下|左右|预算|要|的|找|买", tail)[0].strip()
    return tail if 1 < len(tail) <= 8 else ""


def build_keywords(intent: dict, brief: str, override: list[str] | None) -> list[str]:
    if override:
        return override[:6]
    if intent.get("keywords"):
        return list(intent["keywords"])[:6]
    brand, cat = intent.get("brand"), intent.get("category")
    if intent.get("model"):
        kw = intent["model"]
        if brand and brand.lower() not in kw.lower():
            kw = brand + " " + kw
        return [fmt_keyword(kw)]
    if (brand, cat) in DEFAULT_KEYWORDS:
        return DEFAULT_KEYWORDS[(brand, cat)]
    parts = [p for p in (brand, cat) if p]
    if parts:
        return [" ".join(parts)]
    chunk = re.sub(r"[，。,.!?！？、]", " ", brief).strip()
    if chunk:
        return [chunk[:24]]
    return []


def score_item(item: dict, intent: dict) -> float:
    title = item["title"].lower()
    s = 0.0
    if intent.get("model") and intent["model"]:
        for tok in [t for t in intent["model"].split() if len(t) > 1]:
            if tok in title:
                s += 3
    if intent.get("brand"):
        for a in BRANDS[intent["brand"]]:
            if a.lower() in title:
                s += 2
                break
    if intent.get("category"):
        for a in CATEGORIES[intent["category"]]:
            if a.lower() in title:
                s += 1
                break
    if intent.get("storage") and intent["storage"].lower().replace("gb", "g") in title.replace(" ", ""):
        s += 2
    for c in intent.get("colors") or []:
        if c in title:
            s += 1
    if item.get("self"):
        s += 2
    for bad in BAD_WORDS:
        if bad in title:
            s -= 6
    return s


def short_name(title: str) -> str:
    t = re.sub(r"[【】\[\]（）()]", " ", title)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:40]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--brief", default="", help="自然语言描述，如：一万二左右找个苹果笔记本")
    ap.add_argument("--intent", default="", help="结构化意图 JSON，可覆盖 brief 解析")
    ap.add_argument("--keywords", nargs="*", help="直接指定搜索词，优先级最高")
    ap.add_argument("--min-price", type=float)
    ap.add_argument("--max-price", type=float)
    ap.add_argument("--discount", type=float, help="闲鱼价 = 京东价 − discount，默认读 scope.jsonc")
    ap.add_argument("--scope", default=os.path.join(ROOT, "scope.jsonc"))
    ap.add_argument("--limit", type=int, default=8, help="每个关键词最多保留几个候选")
    ap.add_argument("--max-kw", type=int, default=6)
    ap.add_argument("--throttle", type=int, default=45, help="关键词间隔秒数，实测 45 安全，不要调小")
    ap.add_argument("--products-out", default="", help="导出 products.json（可喂给 listings.py）")
    ap.add_argument("--out", default="", help="结果 JSON 路径")
    args = ap.parse_args()

    scope_kws, scope_min = load_scope(args.scope) if os.path.exists(args.scope) else ([], 9000)
    discount = args.discount
    if discount is None:
        try:
            discount = float(re.search(r'"?discount"?\s*:\s*(\d+)',
                                       open(args.scope, encoding="utf-8-sig").read()).group(1))
        except Exception:
            discount = 200.0

    intent = parse_brief(args.brief) if args.brief else {
        "brand": None, "category": None, "model": "", "storage": "", "colors": [],
        "min_price": None, "max_price": None, "price_note": "", "want_count": 1}
    if args.intent:
        try:
            intent.update(json.loads(args.intent))
        except Exception as exc:
            print("--intent 不是合法 JSON：%s" % exc)
            return 1
    if args.min_price is not None:
        intent["min_price"] = args.min_price
    if args.max_price is not None:
        intent["max_price"] = args.max_price

    keywords = build_keywords(intent, args.brief, args.keywords)[: args.max_kw]
    if not keywords:
        print("没解析出搜索词：请用 --brief 说清楚，或直接 --keywords")
        return 1

    min_price = intent.get("min_price") or scope_min
    max_price = intent.get("max_price")

    bridge = bridge_ctl.start()
    bp = BridgePage(autostart=False)
    if not bp.wait_extension(20):
        print("扩展未连接：确认 Chrome 开着 Xianyu Bridge 扩展（chrome://extensions）")
        return 1
    bp.set_match("jd.com")

    results, stopped, per_kw, stop_reason = [], False, [], ""
    try:
        for i, kw in enumerate(keywords):
            if i:
                time.sleep(args.throttle)
            url = "https://search.jd.com/Search?keyword=%s&enc=utf-8" % urllib.parse.quote(kw)
            try:
                bp.navigate(url)
                time.sleep(4)
                state = str(bp.evaluate(STATE_JS) or "")
                if state == "login":
                    per_kw.append({"kw": kw, "login_required": True})
                    print("!! 京东未登录（被跳到登录页）：请先在 Chrome 登录京东，再重跑。这不是软封。")
                    stopped = True
                    stop_reason = "login_required"
                    break
                if state == "blocked":
                    per_kw.append({"kw": kw, "blocked": True})
                    print("!! 京东返回风控/验证页，停止本轮。")
                    stopped = True
                    stop_reason = "blocked"
                    break
                total = bp.count("[data-sku]")
                if not total:
                    per_kw.append({"kw": kw, "total": 0, "soft_block": True})
                    stopped = True
                    print("!! 关键词「%s」返回 0 条 = 京东软封，立即停止本轮（静置 2 小时再试）" % kw)
                    break
                items = json.loads(bp.evaluate(EXTRACT_JS))
            except Exception as exc:
                per_kw.append({"kw": kw, "error": str(exc)[:120]})
                continue

            keep = []
            for it in items:
                if not it.get("self") or it.get("presale"):
                    continue
                if not price_ok(it.get("price", ""), min_price):
                    continue
                p = float(it["price"])
                if max_price and p > max_price:
                    continue
                it["jd_price"] = p
                it["score"] = score_item(it, intent)
                it["url"] = "https://item.jd.com/%s.html" % it["sku"]
                keep.append(it)
            keep.sort(key=lambda x: (-x["score"], x["jd_price"]))
            per_kw.append({"kw": kw, "total": len(items), "matched": len(keep)})
            results.extend(keep[: args.limit])
    finally:
        bp.set_match("goofish.com")

    results.sort(key=lambda x: (-x["score"], x["jd_price"]))
    results = results[: args.limit * max(1, len(keywords))]
    for r in results:
        r["price_xianyu"] = round(r["jd_price"] - discount, 2)

    payload = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "brief": args.brief, "intent": intent,
               "keywords": keywords, "min_price": min_price, "max_price": max_price,
               "discount": discount, "per_keyword": per_kw, "soft_blocked": stopped,
               "stop_reason": stop_reason,
               "results": results}
    out = args.out or os.path.join(DATA, "find_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    for r in results:
        print("%5.0f 分 | 京东 %8.0f | 闲鱼 %8.0f | %s | %s" % (
            r["score"], r["jd_price"], r["price_xianyu"], r["sku"], r["title"][:38]))
    print("候选 %d 条 → %s" % (len(results), out))

    if args.products_out and results:
        items = []
        for r in results[: args.limit]:
            spec = " ".join(x for x in [intent.get("storage"), (intent.get("colors") or [""])[0]] if x)
            items.append({"id": r["sku"], "jd_price": r["jd_price"],
                          "short": short_name(r["title"]), "spec": spec or "标准配置",
                          "title_full": r["title"], "category": intent.get("category") or "",
                          "note": "京东自营，需当面签收激活" if intent.get("category") == "手机" else ""})
        with open(args.products_out, "w", encoding="utf-8") as f:
            json.dump({"items": items}, f, ensure_ascii=False, indent=2)
        print("products.json → %s（%d 条）" % (args.products_out, len(items)))

    if stop_reason == "login_required":
        return 4
    if stopped:
        return 3
    return 0 if results else 2


if __name__ == "__main__":
    sys.exit(main())
