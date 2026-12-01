#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
闲鱼站内找货：一句「大概意思」→ 闲鱼搜索 → 过滤 → 按匹配度排序。

只读：只搜、只看搜索结果页，不点进商品详情、不发消息、不下单。

用法
  # 说人话
  python xy_search.py --brief "iPhone 15 256G 三千以内，最好个人自用"

  # 给搜索词 + 价格区间
  python xy_search.py --keywords "iPhone 15 256G" --min-price 2000 --max-price 3000

  # 只看热门（想要人数排序）
  python xy_search.py --brief "MacBook Air M2" --sort want

输出
  data/xy_find_<时间>.json   候选 + 价格统计（供定价参考）
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import bridge_ctl                      # noqa: E402
from nlparse import build_keywords, parse_brief, score_text, short_name  # noqa: E402
from xyclient import BridgePage        # noqa: E402

DATA = os.path.join(ROOT, "data")
os.makedirs(DATA, exist_ok=True)

SEARCH_URL = "https://www.goofish.com/search?q=%s"

# 闲鱼上大量「配件/出租/求购」，和真正的整机不是一回事，打分时压掉
XY_BAD_WORDS = ("配件", "保护壳", "手机壳", "贴膜", "钢化膜", "数据线", "充电器", "支架",
                "出租", "租机", "求购", "回收", "维修", "换屏", "定金", "预售", "模型",
                "图纸", "代拍", "代购", "课程", "教程", "壁纸")

EXTRACT_JS = r"""
(() => {
  const out = [];
  document.querySelectorAll('a[href*="item?id="]').forEach(a => {
    const m = (a.getAttribute('href') || '').match(/item\?id=(\d+)/);
    if (!m) return;
    const txt = (a.innerText || '').replace(/\s+/g, ' ').trim();
    const pn = a.querySelector('[class*="price"]');
    let cur = '', orig = '';
    if (pn) {
      const t = (pn.innerText || '').replace(/\s+/g, ' ');
      const all = [...t.matchAll(/¥\s*([\d.,]+)/g)].map(x => x[1].replace(/,/g, ''));
      cur = all[0] || '';
      orig = all[1] || '';
    }
    if (!cur) {
      const f = txt.match(/¥\s*([\d.,]+)/);
      if (f) cur = f[1].replace(/,/g, '');
    }
    out.push({
      id: m[1],
      price: cur,
      orig_price: orig,
      want: (txt.match(/([\d.]+万?)\s*人想要/) || [])[1] || '',
      text: txt.slice(0, 220)
    });
  });
  return JSON.stringify(out);
})()
"""


def want_num(s: str) -> float:
    s = (s or "").strip()
    if not s:
        return 0.0
    try:
        return float(s.replace("万", "")) * (10000 if "万" in s else 1)
    except Exception:
        return 0.0


def collect(bp: BridgePage, kw: str, scroll: int = 0) -> list[dict]:
    bp.navigate(SEARCH_URL % urllib.parse.quote(kw))
    time.sleep(5)
    for _ in range(scroll):
        bp.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(2.5)
    raw = bp.evaluate(EXTRACT_JS)
    try:
        items = json.loads(raw or "[]")
    except Exception:
        items = []
    for it in items:
        try:
            it["price_num"] = float(it.get("price") or 0)
        except Exception:
            it["price_num"] = 0.0
        it["want_num"] = want_num(it.get("want", ""))
        it["keyword"] = kw
    return items


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--brief", default="", help="自然语言描述")
    ap.add_argument("--intent", default="", help="结构化意图 JSON")
    ap.add_argument("--keywords", nargs="*", help="直接给搜索词")
    ap.add_argument("--min-price", type=float)
    ap.add_argument("--max-price", type=float)
    ap.add_argument("--sort", default="match", choices=["match", "price_asc", "price_desc", "want"])
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--max-kw", type=int, default=3)
    ap.add_argument("--throttle", type=int, default=6, help="关键词之间的间隔秒数（闲鱼比京东宽松，6 秒够）")
    ap.add_argument("--scroll", type=int, default=0, help="向下滚动加载更多，每次约 20 条")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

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
        print("没解析出搜索词：用 --brief 说清楚，或直接 --keywords")
        return 1

    bridge_ctl.start()
    bp = BridgePage(autostart=False)
    if not bp.wait_extension(20):
        print("扩展未连接：确认 Chrome 开着 Xianyu Bridge 扩展")
        return 4
    bp.set_match("goofish.com")

    pmin = intent.get("min_price")
    pmax = intent.get("max_price")
    all_items, seen = [], set()
    try:
        for i, kw in enumerate(keywords):
            if i:
                time.sleep(args.throttle)
            try:
                items = collect(bp, kw, args.scroll)
            except Exception as exc:
                print("!! 关键词「%s」抓取失败：%s" % (kw, exc))
                continue
            if not items:
                print("!! 关键词「%s」没有结果（可能是敏感词或页面临时限制）" % kw)
                continue
            for it in items:
                if it["id"] in seen or it["price_num"] <= 0:
                    continue
                if pmin and it["price_num"] < pmin:
                    continue
                if pmax and it["price_num"] > pmax:
                    continue
                seen.add(it["id"])
                it["score"] = score_text(it["text"], intent, bad_words=XY_BAD_WORDS)
                all_items.append(it)
            print("   「%s」抓到 %d 条，过滤后累计 %d 条" % (kw, len(items), len(all_items)))
    finally:
        bp.set_match("goofish.com")

    if args.sort == "price_asc":
        all_items.sort(key=lambda x: x["price_num"])
    elif args.sort == "price_desc":
        all_items.sort(key=lambda x: -x["price_num"])
    elif args.sort == "want":
        all_items.sort(key=lambda x: -x["want_num"])
    else:
        all_items.sort(key=lambda x: (-x["score"], x["price_num"]))

    top = all_items[: args.limit]
    prices = [x["price_num"] for x in all_items]
    stats = {}
    if prices:
        stats = {"count": len(prices), "min": min(prices), "max": max(prices),
                 "median": round(statistics.median(prices), 2),
                 "p25": round(statistics.quantiles(prices, n=4)[0], 2) if len(prices) >= 4 else None}

    payload = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "brief": args.brief, "intent": intent,
               "keywords": keywords, "min_price": pmin, "max_price": pmax,
               "stats": stats, "total_matched": len(all_items), "results": top}
    out = args.out or os.path.join(DATA, "xy_find_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    for it in top:
        print("%7.0f 元 | %4.0f 分 | 想要 %-5s | %s | https://www.goofish.com/item?id=%s" % (
            it["price_num"], it["score"], it["want"] or "-", short_name(it["text"], 34), it["id"]))
    if stats:
        print("价格区间：%d 条，最低 %.0f / 中位 %.0f / 最高 %.0f" % (
            stats["count"], stats["min"], stats["median"], stats["max"]))
    print("结果 → %s" % out)
    return 0 if top else 2


if __name__ == "__main__":
    sys.exit(main())
