# Source: The Pirate Bay (via apibay.org JSON API)

General-purpose torrent search. Uses **apibay.org**, TPB's official JSON API — no HTML parsing, no Cloudflare challenge, very reliable.

## Usage

```powershell
python -X utf8 <this-dir>\tpb_search.py "<keyword>" [--cat N] --save-json <out.json>
```

- `--cat N`: TPB category filter. `0`=all (default), `200`=video, `201`=movies, `205`=TV shows, `207`=HD video.
- `--proxy URL`: explicit proxy. Default: trusts environment/system proxy (apibay is usually NOT directly reachable from mainland China).
- Output JSON printed to stdout; `--save-json` also writes to file.

## JSON fields

`title`, `size` + `size_bytes`, `date`, `seeders`, `leechers`, `num_files`, `detail_url`, `magnet` (built from `info_hash`).

Dead torrents (all-zero info_hash) are filtered out automatically.

## How it works

- `GET https://apibay.org/q.php?q=<keyword>&cat=<cat>` → JSON array.
- Fields per entry: `id`, `name`, `info_hash`, `seeders`, `leechers`, `num_files`, `size` (bytes), `username`, `add_time` (unix ts).
- Magnet = `magnet:?xt=urn:btih:<info_hash>`.
- `name` may contain leftover BBCode tags (e.g. `[b]...[/b]`) — harmless for ranking.

## Pitfalls

- **Use BROAD keywords, filter locally**: apibay matches multi-word queries strictly — "daredevil born again s01" returns 0 results while "daredevil born again" returns 100. Search the base title, then filter titles for season/episode/quality locally (the JSON has `title` + `size_bytes` for this).
- **Proxy needed in CN**: direct connection fails; script uses `trust_env=True` so system proxy is used. Fallback: `--proxy http://127.0.0.1:7890`.
- apibay caps at ~100 results per query and does not paginate; for broad keywords refine the query.
- Results skew English/global; Chinese-titled content is better covered by the skrbt source.
- If apibay.org is down, TPB itself (thepiratebay.org) is a JS shell and cannot be scraped with plain requests — apibay is the only requests-friendly path.