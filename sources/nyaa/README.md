# Source: Nyaa (nyaa.si)

Anime/torrent search engine, also has general content. Plain `requests` + regex HTML parsing. Best for anime, Japanese content, and fansubs.

## Usage

```powershell
python -X utf8 <this-dir>\nyaa_search.py "<keyword>" [--pages N] --save-json <out.json>
```

- `--pages N`: fetch N pages (25 results/page), default 1.
- `--proxy URL`: explicit proxy. Default: trusts environment/system proxy (recommended in CN — nyaa is usually NOT directly reachable from mainland China).
- Output JSON printed to stdout; `--save-json` also writes to file.

## JSON fields

`title`, `size` (e.g. "1.4 GiB"), `date`, `seeders`, `leechers`, `detail_url`, `magnet`.

## How it works

- Search: `GET https://nyaa.si/?f=0&c=0_0&q=<keyword>` → server-rendered HTML, no challenge.
- Result rows: `<tr class="default|success">` with 10 `<td>` cells (category, name+detail-link, english-title, size, date, user, seeders, leechers, downloads, magnet-link). Some rows are followed by a comment row (skipped).
- Magnet is directly in the last cell: `<a href="magnet:?...">`.
- Categories: `c=0_0` = all; anime-specific: `c=1_0` anime, `c=2_0` audio, etc.

## Pitfalls

- **Proxy needed in CN**: direct connection usually fails/times out; the script uses `trust_env=True` so the Windows/Clash system proxy is picked up automatically. If it fails, pass `--proxy http://127.0.0.1:7890` (adjust port).
- Nyaa indexes mostly English/Japanese titles — search the English title for best coverage.
- Rate limits are lenient but the script sleeps 1 s between pages.