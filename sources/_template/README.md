# Source template

Copy this directory to `sources\<name>\` to add a new resource source.

Required contents:
1. `README.md` (this file, rewritten): document
   - what the site covers and its URL patterns,
   - exact script usage (command line, options, output format),
   - how the site works (flow, anti-bot challenges),
   - pitfalls discovered (proxies, decoy pages, rate limits, session requirements...).
2. A self-contained search script (stdlib + `requests` only preferred):
   - takes a keyword argument,
   - prints/optionally saves results as JSON with: title, size, resolution/codec/HDR hints when present, date, detail URL, magnet link,
   - handles its own retries/challenges so the AI does not need to reimplement the flow.
3. Keep dependencies minimal; anything beyond `requests` must be installed by the script or documented for SKILL.md's prerequisite step.

Then add one line for the new source in the "Currently available sources" list in the top-level SKILL.md.