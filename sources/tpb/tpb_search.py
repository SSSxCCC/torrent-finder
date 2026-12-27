#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The Pirate Bay magnet search via the apibay.org JSON API.

apibay.org is TPB's official JSON backend — no HTML parsing, no Cloudflare.
Usually needs a proxy from mainland China; this script trusts the environment
proxy by default and accepts --proxy for an explicit one.

Usage:
    python -X utf8 tpb_search.py "<keyword>"
    python -X utf8 tpb_search.py "<keyword>" --save-json out.json
"""
import argparse
import json
import sys
import time

import requests

API = "https://apibay.org/q.php"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
DEAD_HASH = "0" * 40


def make_session(proxy=None):
    s = requests.Session()
    s.trust_env = True
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}
    s.headers.update({"User-Agent": UA})
    return s


def human_size(n):
    n = int(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%.2f %s" % (n, unit)) if unit != "B" else ("%d B" % n)
        n /= 1024.0
    return "%d TB" % n


def search(session, keyword, cat="0", retries=3):
    last = None
    for i in range(retries):
        try:
            r = session.get(API, params={"q": keyword, "cat": cat},
                            timeout=(10, 30))
            if r.status_code == 200:
                return r.json()
            last = RuntimeError("HTTP %s" % r.status_code)
        except (requests.RequestException, ValueError) as e:
            last = e
        time.sleep(1.5 * (i + 1))
    raise last


def normalize(rows):
    items = []
    for row in rows:
        ih = (row.get("info_hash") or "").strip().lower()
        if not ih or ih == DEAD_HASH:
            continue  # dead/removed torrent
        try:
            ts = int(row.get("add_time") or 0)
            added = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts > 0 else ""
        except (ValueError, OSError):
            added = ""
        items.append({
            "title": row.get("name", ""),
            "size_bytes": int(row.get("size") or 0),
            "size": human_size(row.get("size") or 0),
            "date": added,
            "seeders": int(row.get("seeders") or 0),
            "leechers": int(row.get("leechers") or 0),
            "num_files": int(row.get("num_files") or 0),
            "detail_url": "https://thepiratebay.org/description.php?id=" + str(row.get("id")),
            "magnet": "magnet:?xt=urn:btih:" + ih,
        })
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("keyword")
    ap.add_argument("--cat", default="0",
                    help="TPB category: 0=all, 200=video, 207=HD video, 205=TV, 201=movie")
    ap.add_argument("--save-json", default=None)
    ap.add_argument("--proxy", default=None)
    args = ap.parse_args()

    s = make_session(args.proxy)
    try:
        rows = search(s, args.keyword, cat=args.cat)
    except Exception as e:
        print("[error] search failed: %s" % e, file=sys.stderr)
        sys.exit(1)

    items = normalize(rows)
    out = {"keyword": args.keyword, "count": len(items), "results": items}
    txt = json.dumps(out, ensure_ascii=False, indent=1)
    if args.save_json:
        with open(args.save_json, "w", encoding="utf-8") as f:
            f.write(txt)
        print("saved %d results -> %s" % (len(items), args.save_json))
    print(txt)


if __name__ == "__main__":
    main()