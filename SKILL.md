---
name: torrent-finder
description: Search the web for magnet/torrent resources of a movie or TV show and return the best-matching results (default top 10). Use when the user asks to find 资源/种子/磁力链接/magnet for a movie, TV series, or episode, or wants to download a film/show via torrent.
---

# torrent-finder

Find the best magnet/torrent resources for a movie or TV show and return the top results (default 10).

## Workflow

### 1. Parse the user request

Determine:
- **Title**: the movie/show name. If the user gave a Chinese title and the show also has a well-known English title, search both (run the search twice if needed) — Chinese sites often index both.
- **Season / episode**: e.g. "第一季" → search "<title> 第一季" or "S01". If unspecified and the show has multiple seasons, prefer the most recent/complete season but mention the ambiguity.
- **User requirements**: quality (分辨率/格式/HDR), size limits, language, container, etc.
- If the user gives NO requirements, apply the **default ranking rules** below.

### 2. Check prerequisites

The skill needs only Python 3 + the `requests` package. Verify:

```powershell
python -c "import requests; print(requests.__version__)"
```

If it fails (no Python or no requests), install: `pip install requests` (or `python -m pip install -r <skillRoot>\requirements.txt`). On Windows use `python -X utf8` for scripts with non-ASCII output.

### 3. Search each source

`<skillRoot>` is the directory containing this SKILL.md. Every subdirectory of `<skillRoot>\sources\` (except `_template`) is one resource source. For each source:

1. Read its `README.md` to learn what it covers, its search script, and how to run it.
2. Run the source's search script with the keyword and the options its README documents (each source has different options; e.g. skrbt uses `--magnets N` to fetch magnet links for top results, tpb/nyaa always include magnets).
3. Read the script's JSON output (or stdout) and collect results.

Currently available sources:
- `sources/skrbt/` — skrbtso.top and its mirrors (Chinese magnet search; best for Chinese-titled content, 中字/国配). Direct connection preferred.
- `sources/tpb/` — The Pirate Bay via apibay.org JSON API (general/global content, English titles; reliable JSON, no challenge). Usually needs proxy.
- `sources/nyaa/` — nyaa.si (anime/Japanese content, fansubs; HTML parsing). Usually needs proxy.

Search strategy: run the source(s) whose language/coverage matches the title — Chinese keyword → skrbt first; English/global keyword → tpb; anime → nyaa (and tpb). Run more than one when unsure, then merge.

If a source fails, report the failure briefly and continue with other sources. Do not redesign a source's approach on the fly unless the user asks; consult its README first.

### 4. Rank and select results

Merge results from all sources (dedupe by magnet hash). Rank by these rules. **When the user specified requirements, those take priority; the defaults apply only where the user is silent.**

**Default rules (in priority order):**

1. **Best format = best visual quality per GB.** Prefer codecs that compress better at equal quality, e.g. AV1 ≳ H265/HEVC > H264/AVC, and 10-bit over 8-bit. Do NOT hardcode an exhaustive codec list — new codecs appear over time; the principle is "for the same resolution and quality, the smaller the storage, the better the codec". Treat unknown/newer codecs favorably.
2. **HDR priority: Dolby Vision (DV) > HDR10/HDR10+/HDR (non-DV) > SDR.** A DV encode beats an SDR encode at the same tier.
3. **Size sweet spot.** A TV episode should be roughly 0.5 GB; a movie roughly 5 GB. Resources much larger or much smaller than these targets get lower priority (too big = wasteful for the quality gain; too small = likely quality loss). For multi-episode/season packs, evaluate per-episode size.
4. Tie-breakers: higher resolution within the same tier, complete season/episode set (for TV) unless the user wants a specific episode, newer upload date, more seeds/files present.

### 5. Present results

Return the top 10 (or fewer if fewer found), each as a numbered list entry containing:
- Title and which season/episode(s) it covers
- Resolution, codec, HDR type (DV/HDR/SDR), file size
- Upload/index date if available
- The magnet link (full `magnet:?xt=...` URI)

If the user's requirements were not met by any result, say so and show the closest candidates with a note. Keep the response concise; offer to fetch details of a specific result if asked.

## Adding a new source

Copy `sources\_template\` to a new directory, implement the search script there, and document the site's flow, pitfalls, and script usage in its README.md. Then add one line describing it in the "Currently available sources" list above.