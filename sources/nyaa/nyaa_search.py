#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Nyaa.si magnet search (anime-focused, but has general content too).

Plain `requests` + HTML parsing. Nyaa is usually reachable directly in China;
this script trusts the environment proxy by default (many CN networks need one).

Usage:
    python -X utf8 nyaa_search.py "<keyword>" --magnets 0
    python -X utf8 nyaa_search.py "<keyword>" --save-json out.json
"""
import argparse
import json
import re
import sys
import time
from html import unescape

import requests

BASE = "https://nyaa.si"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def make_session(proxy=None):
    s = requests.Session()
    s.trust_env = True  # foreign site: system/env proxy usually helps in CN
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}
    s.headers.update({"User-Agent": UA,
                      "Accept-Language": "en-US,en;q=0.9"})
    return s


def retry_get(session, url, tries=3, **kw):
    last = None
    for i in range(tries):
        try:
            r = session.get(url, timeout=(10, 30), **kw)
            if r.status_code == 200:
                return r
            last = RuntimeError("HTTP %s" % r.status_code)
        except requests.RequestException as e:
            last = e
        time.sleep(1.5 * (i + 1))
    raise last


def search(session, keyword, page=1):
    url = BASE + "/?f=0&c=0_0&q=" + requests.utils.quote(keyword)
    if page > 1:
        url += "&p=%d" % page
    r = retry_get(session, url)
    return parse_results(r.text)


def parse_results(html):
    items = []
    # Result rows: <tr class="default|success"> with 8 <td> cells
    # (category, colspan2 comment+name, link, size, date, seeders, leechers, downloads).
    rows = re.findall(r'<tr class="(?:default|success)">(.*?)</tr>', html, re.S)
    for row in rows:
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)
        if len(cells) < 8:
            continue
        # Name link: href="/view/<id>" (no #comments) with title attribute.
        name_m = None
        for m in re.finditer(r'<a href="(/view/\d+)" title="([^"]*)"', cells[1]):
            name_m = m
        if not name_m:
            continue
        detail = name_m.group(1)
        title = unescape(name_m.group(2)).strip()
        size = unescape(re.sub(r'<[^>]+>', '', cells[3])).strip()
        date = unescape(re.sub(r'<[^>]+>', '', cells[4])).strip()
        seeders = unescape(re.sub(r'<[^>]+>', '', cells[5])).strip()
        leechers = unescape(re.sub(r'<[^>]+>', '', cells[6])).strip()
        mag_m = re.search(r'href="(magnet:\?[^"]+)"', cells[2])
        magnet = unescape(mag_m.group(1)) if mag_m else ""
        items.append({
            "title": title,
            "size": size,
            "date": date,
            "seeders": seeders,
            "leechers": leechers,
            "detail_url": BASE + detail,
            "magnet": magnet,
        })
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("keyword")
    ap.add_argument("--pages", type=int, default=1, help="result pages to fetch (25/page)")
    ap.add_argument("--save-json", default=None)
    ap.add_argument("--proxy", default=None)
    args = ap.parse_args()

    s = make_session(args.proxy)
    items = []
    for p in range(1, args.pages + 1):
        try:
            page_items = search(s, args.keyword, p)
        except Exception as e:
            print("[warn] page %d failed: %s" % (p, e), file=sys.stderr)
            break
        if not page_items:
            break
        items.extend(page_items)
        time.sleep(1.0)

    out = {"keyword": args.keyword, "count": len(items), "results": items}
    txt = json.dumps(out, ensure_ascii=False, indent=1)
    if args.save_json:
        with open(args.save_json, "w", encoding="utf-8") as f:
            f.write(txt)
        print("saved %d results -> %s" % (len(items), args.save_json))
    print(txt)


if __name__ == "__main__":
    main()