# Source: skrbt (skrbtso.top)

Chinese magnet/torrent search engine. Pure `requests`, no browser needed. Script: `skrbt_search.py`.

## Usage

```powershell
python -X utf8 <this-dir>\skrbt_search.py "<keyword>" --magnets 10 --save-json <out.json>
```

- `--magnets N`: fetch magnet links for the top N real results (use 10).
- `--save-json PATH`: write results as JSON (title, size, date, detail URL, magnet, hash).
- `--proxy URL`: force a specific proxy (default: **direct connection**, system proxy ignored — see pitfalls).
- `--entry URL`: override entry site (default https://skrbtso.top).
- `--sleep S`: wait S seconds before switching to the next mirror.

Results JSON is printed to stdout as well; parse it for ranking.

## How the site works (for debugging only — the script handles all of this)

1. Entry `skrbtso.top/search?keyword=...` → 302 → "网址安全中心" feo interstitial (`tech.imwuchong.net/feo/<id>`) whose `<meta name="rdata">` contains reversed-base64 JSON with mirror URLs. The interstitial may be skipped or hit a Cloudflare 403; the script falls back to known mirrors: skrbtix.cc, skrbtiv.cc, skrbttv.top, skrbtdo.cc, skrbtso.cc.
2. On a mirror: GET `/` (gets JSESSIONID; real homepage ≈ 6278 bytes), then GET `/search?keyword=...` **with same-origin Referer** → 302 → `/challenge?r=...` (LETSCHA, an AltCha clone). The challenge page has `data-auto="true"` and no question, so the script just waits ~1.2 s and POSTs `response=complete` → 303 → results page. The clearance cookie makes subsequent searches instant.
3. Results page: `ul.list-unstyled` blocks — `a.rrt` title, `.rrmi` spans (size / file count / date), `li.rrf` file list. Ads have no `/detail/` link.
4. Magnet: detail page `/<prefix>/<id>` contains `<a id="magnet" href="magnet:?...">`. **The detail URL prefix is session-bound** — the script fetches detail pages in the same session as the search.

## Pitfalls (read before debugging failures)

- **Windows system proxy trap**: `requests` defaults to `trust_env=True` and will silently use the Windows/Clash system proxy (e.g. 127.0.0.1:7890). A proxied egress IP that the site has flagged gets a **decoy homepage** — a fake blog titled "张旭鑫的个人主页", ~20950 bytes — and `/search` then always 302s back to home no matter what. The script sets `trust_env=False` (direct by default) and detects the decoy page; if you see "首页是伪装页" errors, the current egress IP is flagged — use `--proxy` with a clean proxy node or wait.
- Do NOT check egress IP via api.ipify.org (returns the proxy's IP and misleads you). Use `curl https://www.cloudflare.com/cdn-cgi/trace` and check `ip=`.
- Cloudflare may 403 ("Just a moment...") on skrbtso.top/skrbtso.cc intermittently by time window — that's environmental; the script falls back to the nginx mirrors automatically.
- Timeouts/flakiness are real; the script retries with backoff and rotates mirrors. Just rerun if it fails.