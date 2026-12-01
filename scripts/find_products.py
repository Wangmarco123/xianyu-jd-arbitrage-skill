#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
京东取价（可选链路）：只有要把京东自营的货搬到闲鱼时才用。日常找货请用 xy_search.py。

硬规则：只搜不点详情页。

用法
  python find_products.py --brief "一万二左右找个苹果笔记本"
  python find_products.py --keywords "MacBook Air" --min-price 8000 --max-price 12000
  python find_products.py --brief "华为非凡大师 一万一以内" --products-out products.json

输出
  data/find_<时间>.json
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

import bridge_ctl  # noqa: E402
from jd_search import EXTRACT_JS, STATE_JS, load_scope, price_ok  # noqa: E402
from nlparse import build_keywords, parse_brief, score_text, short_name  # noqa: E402
from xyclient import BridgePage  # noqa: E402

DATA = os.path.join(ROOT, "data")
os.makedirs(DATA, exist_ok=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--brief", default="", help="自然语言描述")
    ap.add_argument("--intent", default="", help="结构化意图 JSON")
    ap.add_argument("--keywords", nargs="*", help="直接指定搜索词，优先级最高")
    ap.add_argument("--min-price", type=float)
    ap.add_argument("--max-price", type=float)
    ap.add_argument("--discount", type=float, help="闲鱼价 = 京东价 − discount，默认读 scope.jsonc")
    ap.add_argument("--scope", default=os.path.join(ROOT, "scope.jsonc"))
    ap.add_argument("--limit", type=int, default=8)
    ap.add_argument("--max-kw", type=int, default=6)
    ap.add_argument("--throttle", type=int, default=45, help="关键词间隔秒数，实测 45 安全，不要调小")
    ap.add_argument("--products-out", default="")
    ap.add_argument("--out", default="")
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

    bridge_ctl.start()
    bp = BridgePage(autostart=False)
    if not bp.wait_extension(20):
        print("扩展未连接：确认 Chrome 开着 Xianyu Bridge 扩展")
        return 4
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
                    print("!! 京东未登录（被跳到登录页）：登录后重跑。这不是软封。")
                    stopped, stop_reason = True, "login_required"
                    break
                if state == "blocked":
                    per_kw.append({"kw": kw, "blocked": True})
                    print("!! 京东返回风控/验证页，停止本轮。")
                    stopped, stop_reason = True, "blocked"
                    break
                total = bp.count("[data-sku]")
                if not total:
                    per_kw.append({"kw": kw, "total": 0, "soft_block": True})
                    stopped, stop_reason = True, "soft_block"
                    print("!! 关键词「%s」返回 0 条 = 京东软封，立即停止本轮（静置 2 小时）" % kw)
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
                it["score"] = score_text(it["title"], intent, self_bonus=2.0)
                it["url"] = "https://item.jd.com/%s.html" % it["sku"]
                keep.append(it)
            keep.sort(key=lambda x: (-x["score"], x["jd_price"]))
            per_kw.append({"kw": kw, "total": len(items), "matched": len(keep)})
            results.extend(keep[: args.limit])
            print("   「%s」%d 条，符合条件 %d 条" % (kw, len(items), len(keep)))
    finally:
        bp.set_match("goofish.com")

    results.sort(key=lambda x: (-x["score"], x["jd_price"]))
    for r in results:
        r["price_xianyu"] = round(r["jd_price"] - discount, 2)

    payload = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "brief": args.brief, "intent": intent,
               "keywords": keywords, "min_price": min_price, "max_price": max_price,
               "discount": discount, "per_keyword": per_kw, "soft_blocked": stopped,
               "stop_reason": stop_reason, "results": results}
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
