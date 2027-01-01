# torrent-finder

Agent skill: search the web for magnet/torrent resources of a movie or TV show and return the best-matching results (default top 10), with full magnet links.

Works with any agent that loads `SKILL.md` (Copilot CLI, Strata, Claude Code). The agent does the ranking; helper scripts only query the sources.

## Install

Clone into your personal skills directory:

```powershell
# Copilot CLI
git clone https://github.com/SSSxCCC/torrent-finder.git "$HOME\.copilot\skills\torrent-finder"
# Strata
git clone https://github.com/SSSxCCC/torrent-finder.git "$HOME\.strata\data\skills\torrent-finder"
```

## Requirements

Python 3 plus the `requests` package:

```powershell
pip install -r requirements.txt
```

On Windows, run scripts with `python -X utf8` so non-ASCII output works.

## Usage

Just ask the agent, for example:

- "找一下《盗梦空间》的种子" — Chinese title, prefers Chinese sources
- "find Inception S01 1080p WEB-DL magnets" — English title, global sources

The agent parses the request, runs the matching source scripts, merges and dedupes results, and ranks them (best quality per GB, HDR preference, sensible size targets — see `SKILL.md` for the default rules).

## Sources

Each subdirectory of `sources\` is one search source; its `README.md` documents the site, the script, its options, and the pitfalls.

| Directory | Coverage | Notes |
| --- | --- | --- |
| `sources/skrbt/` | skrbtso.top and mirrors — Chinese magnet search | Best for Chinese-titled content (中字/国配). Direct connection preferred. |
| `sources/tpb/` | The Pirate Bay via the apibay.org JSON API | General/global content, English titles. Usually needs a proxy. |
| `sources/nyaa/` | nyaa.si | Anime/Japanese fansubs. Usually needs a proxy. |

## Adding a new source

Copy `sources\_template\` to a new directory, implement the search script there, and document the site's flow, pitfalls, and script usage in its `README.md`. Then add one line describing it in the "Currently available sources" list in `SKILL.md`.