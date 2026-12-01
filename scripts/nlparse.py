#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自然语言 → 结构化查询。京东/闲鱼两条链路共用的一份解析器，无外部依赖。

能解析：品牌、品类、型号、容量（512G/1T）、颜色、预算（8000-12000 / 一万二左右 /
一万一以内 / 8000以上 / 预算1万）、数量（两台）。

    from nlparse import parse_brief, build_keywords, score_text
    intent = parse_brief("帮我一万二左右找台苹果笔记本")
"""
from __future__ import annotations

import re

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
    r"(\d+(?:\.\d+)?)\s*(万|w|W|千|k|K)?"
    r"|([一二三四五六七八九十百千两]+(?:万[一二三四五六七八九十百千两]*)?[一二三四五六七八九]?)")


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
    t = re.sub(r"\d+\s*(?:gb|g|tb|t)\b", " ", t, flags=re.I)   # 先剔除容量，256G 不是价格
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


def score_text(text: str, intent: dict, self_bonus: float = 0.0,
               bad_words: tuple = BAD_WORDS) -> float:
    """按意图给一条标题/描述打分：型号 > 品牌 > 品类 > 容量/颜色 > 自营；命中黑词扣分。"""
    title = (text or "").lower()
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
    st = (intent.get("storage") or "").lower().replace("gb", "g")
    if st:
        compact = title.replace(" ", "")
        if st in compact:
            s += 2
        else:
            others = set(re.findall(r"\d{3,4}g|\d+tb", compact))
            if others:            # 说好要 256G，结果 128G，扣分但仍保留
                s -= 3
    for c in intent.get("colors") or []:
        if c in title:
            s += 1
    s += self_bonus
    for bad in bad_words:
        if bad in title:
            s -= 6
    return s


def short_name(title: str, limit: int = 40) -> str:
    t = re.sub(r"[【】\[\]（）()]", " ", title or "")
    t = re.sub(r"\s+", " ", t).strip()
    return t[:limit]


if __name__ == "__main__":
    import json
    import sys
    for brief in sys.argv[1:] or ["帮我一万二左右找台苹果笔记本，要全新的"]:
        intent = parse_brief(brief)
        print(json.dumps({"brief": brief, "intent": intent,
                          "keywords": build_keywords(intent, brief, None)},
                         ensure_ascii=False))
