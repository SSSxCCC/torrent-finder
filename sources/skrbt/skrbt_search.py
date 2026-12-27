#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
skrbtso.top 自动搜索脚本（无需人工介入、无需浏览器）

2026-12-27 实测流程与健壮性设计：
  1. 先尝试入口 https://skrbtso.top/search?keyword=<kw>
       - 正常：302 到 tech.imwuchong.net/feo/... 的“网址安全中心”过渡页，
         其 <meta name="rdata" content="<倒序 base64 的 JSON>"> 列出当前镜像。
       - 入口被 Cloudflare 托管挑战拦截（403 / "Just a moment..."）时：
         不硬闯，直接改用已知镜像列表 KNOWN_MIRRORS。
  2. 镜像候选 = 过渡页 rdata 中的 urls + KNOWN_MIRRORS（去重）。
     不再用 favicon 探测判定“可达”，而是对每个候选镜像真正跑一遍搜索流程，
     任意一步失败（403 / 超时 / 302 回首页 / 验证后仍非结果页）就换下一个镜像。
  3. 单个镜像内的流程：
       a. GET https://<镜像>/ 取 JSESSIONID；
          ⚠ 若返回 20950 字节的“张旭鑫的个人主页”（假博客 + ALTCHA 混淆载荷），
            说明出口 IP 已被站点标记：/search 只会 302 回首页。脚本用纯 Python
            PBKDF2 + AES-256-GCM 解开 data-payload 得 {"expires","id"}，再访问
            /feo/<id>?_=001&p=1&alt=1&ref=cf 读隐藏镜像列表，抛 DecoyPageError，
            crawl() 会把隐藏镜像加入候选；最终失败时给出“出口 IP 已被标记”诊断。
       b. GET /search?keyword=<kw>，必须带同源 Referer（https://<镜像>/）。
           干净 IP 上缺 Referer 或 JSESSIONID 时 `/search` 会 302 回首页而不是 `/challenge`；
          实测：缺 Referer 或 JSESSIONID 时 /search 会 302 回首页而不是 /challenge；
          正常应 302 到 /challenge?r=...（LETSCHA“请验证您是真人”页）。
       c. GET /challenge?r=...，解析隐藏字段 r / challenge / csrf：
            - 无 data-question：页面 JS（data-auto="true"）等约 1 秒自动提交
              response=complete，脚本等 1.2s 后原样 POST；
            - 有 data-question：ALTCHA PBKDF2 工作量证明，脚本用 hashlib 纯 Python 求解，
              提交 "<counter>:<derivedKeyHex>"。
       d. POST /challenge → 303 回 /search?keyword=<kw> → 200 结果页（带 LETSCHA_CLEARANCE）。
       e. 解析结果；可选在同一会话里打开详情页提取 magnet。
  4. 所有请求带超时与重试；ReadTimeout/连接错误会重试或切换镜像。
  5. 默认强制直连（trust_env=False）：Windows 上 requests 默认会读取注册表系统代理
     （如 Clash 127.0.0.1:7890），可能把请求带到被站点标记的出口 IP；只有显式
     --proxy 时才走代理。
"""
import sys, re, json, time, base64, argparse, html, hashlib
from urllib.parse import urljoin, quote, urlparse
import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

DEFAULT_ENTRY = "https://skrbtso.top"

# 历史 rdata 实测出现过的镜像（含可能被 CF 挡住的 .cc/.top 入口型域名，试到会自然失败并跳过）
KNOWN_MIRRORS = [
    "https://skrbtix.cc",
    "https://skrbtiv.cc",
    "https://skrbttv.top",
    "https://skrbtdo.cc",
    "https://skrbtso.cc",
]

TIMEOUT = (10, 30)  # (connect, read)

# 默认 None = 强制直连（trust_env=False）；命令行 --proxy http://127.0.0.1:7890 可指定代理
PROXIES = None


class MirrorError(RuntimeError):
    pass


class DecoyPageError(MirrorError):
    """镜像首页返回的是“伪装页”（假博客 + ALTCHA 混淆载荷），说明出口 IP 已被站点标记。"""

    def __init__(self, base, info, urls, msg):
        super().__init__(msg)
        self.base = base
        self.info = info
        self.urls = urls


# ---------------------------------------------------------------------------
# 纯 Python AES-GCM 解密（仅用于解“伪装页”的 ALTCHA 混淆载荷；无第三方依赖）
# ---------------------------------------------------------------------------
def _gf_mul8(a, b):
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1B
        b >>= 1
    return p


def _gf_pow8(a, n):
    r = 1
    while n:
        if n & 1:
            r = _gf_mul8(r, a)
        a = _gf_mul8(a, a)
        n >>= 1
    return r


def _build_aes_sbox():
    inv = [0] * 256
    for x in range(1, 256):
        inv[x] = _gf_pow8(x, 254)
    sbox = []
    for x in range(256):
        y = inv[x]
        z = y
        for _ in range(4):
            y = ((y << 1) | (y >> 7)) & 0xFF
            z ^= y
        sbox.append(z ^ 0x63)
    return sbox


_AES_SBOX = _build_aes_sbox()


def _aes_expand_key(key):
    nk = len(key) // 4
    nr = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (nr + 1)):
        t = w[i - 1][:]
        if i % nk == 0:
            t = t[1:] + t[:1]
            t = [_AES_SBOX[b] for b in t]
            t[0] ^= rcon
            rcon = _gf_mul8(rcon, 2)
        elif nk > 6 and i % nk == 4:
            t = [_AES_SBOX[b] for b in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])
    rk = [bytes(b for word in w[4 * r:4 * r + 4] for b in word) for r in range(nr + 1)]
    return rk, nr


def _aes_encrypt_block(block, rk, nr):
    xt = lambda a: ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else (a << 1) & 0xFF
    s = [block[i] ^ rk[0][i] for i in range(16)]
    for r in range(1, nr + 1):
        s = [_AES_SBOX[b] for b in s]
        # ShiftRows: flat index i = 4*col + row
        s = [s[(i % 4) + 4 * (((i // 4) + (i % 4)) % 4)] for i in range(16)]
        if r != nr:  # MixColumns
            for c in range(4):
                b = 4 * c
                a0, a1, a2, a3 = s[b], s[b + 1], s[b + 2], s[b + 3]
                s[b] = xt(a0) ^ xt(a1) ^ a1 ^ a2 ^ a3
                s[b + 1] = a0 ^ xt(a1) ^ xt(a2) ^ a2 ^ a3
                s[b + 2] = a0 ^ a1 ^ xt(a2) ^ xt(a3) ^ a3
                s[b + 3] = xt(a0) ^ a0 ^ a1 ^ a2 ^ xt(a3)
        s = [s[i] ^ rk[r][i] for i in range(16)]
    return bytes(s)


def aes_gcm_decrypt(key, iv, data_with_tag):
    """AES-GCM decrypt for 96-bit IV and 128-bit tag (tag appended to ciphertext)."""
    if len(iv) != 12 or len(data_with_tag) < 16:
        raise ValueError("unsupported AES-GCM parameters")
    ct, tag = data_with_tag[:-16], data_with_tag[-16:]
    rk, nr = _aes_expand_key(key)

    def enc(block):
        return _aes_encrypt_block(block, rk, nr)

    h = int.from_bytes(enc(b"\x00" * 16), "big")

    def gmul(x, y):
        z, v = 0, y
        for i in range(128):
            if (x >> (127 - i)) & 1:
                z ^= v
            v = ((v >> 1) ^ (0xE1 << 120)) if (v & 1) else (v >> 1)
        return z

    y = 0
    for i in range(0, len(ct), 16):
        blk = ct[i:i + 16].ljust(16, b"\x00")
        y = gmul(y ^ int.from_bytes(blk, "big"), h)
    lens = (0).to_bytes(8, "big") + (len(ct) * 8).to_bytes(8, "big")
    y = gmul(y ^ int.from_bytes(lens, "big"), h)
    j0 = iv + b"\x00\x00\x00\x01"
    expected = (int.from_bytes(enc(j0), "big") ^ y).to_bytes(16, "big")
    if expected != tag:
        raise ValueError("GCM authentication failed")
    out = bytearray()
    ctr = 2
    for i in range(0, len(ct), 16):
        ks = enc(iv + ctr.to_bytes(4, "big"))
        out += bytes(a ^ b for a, b in zip(ct[i:i + 16], ks))
        ctr += 1
    return bytes(out)


def solve_decoy_page(page):
    """处理“出口 IP 被标记”时镜像返回的伪装页（假博客 + ALTCHA blank-mask + AES-GCM 载荷）。

    混淆格式（/altcha/3.2.1/obfuscation.plugin.min.js）：data-payload 为 base64 JSON
    {"version":1,"parameters":{salt,nonce,keyPrefix,cost:5000,keyLength:32,algorithm:"PBKDF2/SHA-256"},
     "cipher":{data,iv}}。寻找 counter 使 PBKDF2(nonce||uint32_be(counter), salt, 5000) 的前缀
     == keyPrefix；得到的 32 字节派生密钥即 AES-GCM 密钥，解密 cipher 得到 {"expires":..., "id":...}。
    返回 dict（含 id/expires）或 None。
    """
    m = re.search(r'data-payload="([^"]+)"', page)
    if not m:
        return None
    p = json.loads(base64.b64decode(html.unescape(m.group(1))))
    par, c = p["parameters"], p["cipher"]
    if par.get("algorithm") != "PBKDF2/SHA-256" or par.get("cost") != 5000 or par.get("keyLength") != 32:
        return None
    nonce = bytes.fromhex(par["nonce"])
    salt = bytes.fromhex(par["salt"])
    pref = bytes.fromhex(par["keyPrefix"])
    dk = None
    for counter in range(0, 5000):
        key = hashlib.pbkdf2_hmac("sha256", nonce + counter.to_bytes(4, "big"), salt, par["cost"], dklen=32)
        if key[:len(pref)] == pref:
            dk = key
            break
    if dk is None:
        return None
    pt = aes_gcm_decrypt(dk, bytes.fromhex(c["iv"]), bytes.fromhex(c["data"]))
    return json.loads(pt.decode("utf-8"))


def is_decoy_page(page_html):
    """识别被标记 IP 收到的伪装页（假博客“张旭鑫的个人主页” + blank-mask + data-payload）。"""
    t = page_html or ""
    return ("blank-mask" in t and "data-payload" in t)


def make_session(proxies=None):
    s = requests.Session()
    if proxies is None:
        proxies = PROXIES
    if proxies:
        s.proxies.update(proxies)
    else:
        # 默认强制直连：忽略 HTTP(S)_PROXY 环境变量/系统代理，避免被带到被站点标记的出口 IP
        s.trust_env = False
    s.headers.update({
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Sec-Ch-Ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": '"Windows"',
        "Upgrade-Insecure-Requests": "1",
    })
    return s


def is_cf_challenge(r):
    """Cloudflare 托管挑战 / 拦截页判断。"""
    txt = r.text or ""
    return (("Just a moment" in txt and "challenges.cloudflare.com" in txt)
            or "cf-mitigated" in {k.lower() for k in r.headers.keys()}
            or (r.status_code in (403, 503) and ("cloudflare" in r.headers.get("server", "").lower()
                                                  or "_cf_chl_opt" in txt)))


def retry_get(s, url, headers=None, timeout=TIMEOUT, tries=2, log=None, tag=""):
    last = None
    for i in range(tries):
        try:
            return s.get(url, headers=headers or {}, timeout=timeout, allow_redirects=False)
        except requests.RequestException as e:
            last = e
            if log:
                log(f"  [{tag}] GET {url[:70]} 异常({type(e).__name__})，第{i + 1}/{tries}次")
            time.sleep(0.8 * (i + 1))
    raise last


def retry_post(s, url, data=None, headers=None, timeout=TIMEOUT, tries=2, log=None, tag=""):
    last = None
    for i in range(tries):
        try:
            return s.post(url, data=data, headers=headers or {}, timeout=timeout, allow_redirects=False)
        except requests.RequestException as e:
            last = e
            if log:
                log(f"  [{tag}] POST {url[:70]} 异常({type(e).__name__})，第{i + 1}/{tries}次")
            time.sleep(0.8 * (i + 1))
    raise last


def decode_rdata(page_html):
    m = re.search(r'<meta name="rdata" content="([^"]*)"', page_html)
    if not m:
        return None
    raw = base64.b64decode(m.group(1)[::-1]).decode("utf-8", "replace")
    return json.loads(raw.strip())


def get_candidates(entry, keyword, log):
    """尝试入口站过渡页拿镜像列表；失败则回退到 KNOWN_MIRRORS。返回去重后的候选列表。"""
    candidates = []
    s = make_session()
    search_url = f"{entry.rstrip('/')}/search?keyword={quote(keyword)}"
    try:
        r = retry_get(s, search_url, timeout=TIMEOUT, tries=2, log=log, tag="entry",
                      headers={"Referer": entry.rstrip("/") + "/", "Sec-Fetch-Site": "same-origin",
                               "Sec-Fetch-Mode": "navigate", "Sec-Fetch-User": "?1", "Sec-Fetch-Dest": "document"})
        hops = 0
        while hops < 6:
            if is_cf_challenge(r):
                log(f"[1] 入口站触发 Cloudflare 托管挑战 (HTTP {r.status_code}, Just a moment...) → 放弃入口，改用已知镜像")
                break
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                loc = urljoin(r.url, r.headers["Location"])
                hops += 1
                r = retry_get(s, loc, timeout=TIMEOUT, tries=2, log=log, tag="entry",
                              headers={"Referer": search_url, "Sec-Fetch-Site": "same-origin"})
                continue
            break
        if r.status_code == 200:
            rdata = decode_rdata(r.text)
            if rdata and rdata.get("urls"):
                log(f"[1] 入口过渡页 {r.url[:72]}  rdata={json.dumps(rdata, ensure_ascii=False)}")
                for u in rdata["urls"]:
                    if u.startswith("http") and u.rstrip("/") not in candidates:
                        candidates.append(u.rstrip("/"))
            else:
                log(f"[1] 入口最终页不是过渡页（{r.status_code} {r.url[:70]} len={len(r.content)}）→ 改用已知镜像")
        elif not is_cf_challenge(r):
            log(f"[1] 入口返回 HTTP {r.status_code} → 改用已知镜像")
    except Exception as e:
        log(f"[1] 入口请求失败（{type(e).__name__}: {e}）→ 改用已知镜像")

    for m in KNOWN_MIRRORS:
        if m.rstrip("/") not in candidates:
            candidates.append(m.rstrip("/"))
    return candidates


def solve_altcha(question, timeout_s=8.0):
    """Pure-Python solver for the ALTCHA PBKDF2 proof-of-work variant (data-question attr).

    Mirrors /altcha/3.2.1/pbkdf2.min.js: password = nonce_bytes || uint32_be(counter),
    salt = hex-decoded salt, iterations = cost; derivedKey hex must start with keyPrefix.
    Returns the value for the form's `response` field: "<counter>:<derivedKeyHex>".
    """
    q = json.loads(html.unescape(question)) if isinstance(question, str) else question
    params = q.get("parameters", q)
    algo = params.get("algorithm", "PBKDF2/SHA-256")
    hashname = {"PBKDF2/SHA-256": "sha256", "PBKDF2/SHA-384": "sha384",
                "PBKDF2/SHA-512": "sha512"}.get(algo, "sha256")
    cost = int(params.get("cost", 1000))
    keylen = int(params.get("keyLength", 32))
    nonce = bytes.fromhex(params["nonce"])
    salt = bytes.fromhex(params["salt"])
    prefix = (params.get("keyPrefix") or "").lower()
    t0 = time.time()
    counter = 0
    while time.time() - t0 < timeout_s:
        dk = hashlib.pbkdf2_hmac(hashname, nonce + counter.to_bytes(4, "big"), salt, cost,
                                 dklen=keylen).hex()
        if dk.startswith(prefix):
            return f"{counter}:{dk}"
        counter += 1
    raise TimeoutError("ALTCHA proof-of-work timed out")


def solve_letscha(s, base, challenge_url, referer, log=None, tag=""):
    """Load the LETSCHA challenge page, solve whatever proof it asks for, and submit it.
    Returns the POST response (normally 303 back to /search...)."""
    r = retry_get(s, challenge_url, timeout=TIMEOUT, tries=2, log=log, tag=tag,
                  headers={"Referer": referer, "Sec-Fetch-Site": "same-origin",
                           "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"})
    body = r.text
    if r.status_code != 200 or 'name="challenge"' not in body:
        return r
    fields = dict(re.findall(r'name="(r|challenge|csrf)" value="([^"]*)"', body))
    action = re.search(r'<form[^>]*action="([^"]*)"', body)
    post_url = urljoin(r.url, action.group(1) if action else "/challenge")
    qm = re.search(r'<form[^>]*\bdata-question="([^"]*)"', body, re.S)
    if qm:
        if log:
            log(f"  [{tag}] 验证页为 ALTCHA 工作量证明变体，纯 Python 求解中...")
        response = solve_altcha(qm.group(1))
    else:
        # Page JS: data-auto="true", no data-question -> auto-submit "complete" after 1s.
        time.sleep(1.2)
        response = "complete"
    data = dict(fields)
    data["response"] = response
    return retry_post(s, post_url, data=data, timeout=TIMEOUT, tries=2, log=log, tag=tag, headers={
        "Content-Type": "application/x-www-form-urlencoded",
        "Origin": base,
        "Referer": challenge_url,
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-User": "?1",
        "Sec-Fetch-Dest": "document",
    })


def strip_tags(x):
    x = re.sub(r"<[^>]+>", "", x)
    return html.unescape(re.sub(r"\s+", " ", x)).strip()


def is_results_page(r):
    if r.status_code != 200 or is_cf_challenge(r):
        return False
    txt = r.text or ""
    if "/search" not in urlparse(r.url).path:
        return False
    if "SkrBT" not in txt or 'id="search-form"' not in txt:
        return False
    if "网址安全中心" in txt:
        return False
    return True


def parse_results(page, base):
    items = []
    for block in re.findall(r'<ul class="list-unstyled"[^>]*>(.*?)</ul>', page, re.S):
        a = re.search(r'<a class="rrt[^"]*" href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not a:
            continue
        detail = urljoin(base + "/", a.group(1))
        rest = block[a.end():]
        size = re.search(r'文件大小:\s*(?:&nbsp;)?\s*<span[^>]*>(.*?)</span>', rest, re.S)
        files = re.search(r'文件数量:\s*(?:&nbsp;)?\s*<span[^>]*>(.*?)</span>', rest, re.S)
        date = re.search(r'收录时间:\s*(?:&nbsp;)?\s*<span[^>]*>(.*?)</span>', rest, re.S)
        flist = [strip_tags(x) for x in re.findall(r'<li class="rrf">(.*?)</li>', block, re.S)]
        items.append({
            "title": strip_tags(a.group(2)),
            "size": strip_tags(size.group(1)) if size else None,
            "files": int(strip_tags(files.group(1))) if files and strip_tags(files.group(1)).isdigit() else None,
            "date": strip_tags(date.group(1)) if date else None,
            "detail_url": detail,
            "is_ad": "/detail/" not in detail,
            "file_list": flist,
        })
    return items


def get_magnet(s, detail_url, referer, log=None, tag=""):
    """Open a detail page in the same session and extract the magnet link + hash.

    The detail page can intermittently return an intermediate/challenge page
    instead of the real content; retry on content-level failure too.
    """
    for attempt in range(3):
        try:
            d = retry_get(s, detail_url, timeout=TIMEOUT, tries=2, log=log, tag=tag,
                          headers={"Referer": referer, "Sec-Fetch-Site": "same-origin",
                                   "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"})
        except Exception:
            d = None
        if d is not None and d.status_code == 200 and "种子哈希" in d.text:
            m = re.search(r'<a id="magnet" href="(magnet:\?[^"]+)"', d.text)
            h = re.search(r'种子哈希：\s*([0-9A-Fa-f]{40})', d.text)
            return (html.unescape(m.group(1)) if m else None,
                    h.group(1) if h else None)
        if attempt < 2:
            if log:
                log(f"    [magnet] 详情页内容未就绪，重试 {attempt + 1}/2 ...")
            time.sleep(1.5)
    return None, None


def attempt_mirror(base, keyword, log):
    """在单个镜像上完整执行 首页→搜索→LETSCHA→结果页。成功返回 dict，失败抛 MirrorError。"""
    base = base.rstrip("/")
    tag = urlparse(base).hostname or base
    s = make_session()
    nav = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate",
           "Sec-Fetch-User": "?1", "Sec-Fetch-Dest": "document"}
    search_url = f"{base}/search?keyword={quote(keyword)}"

    # a. 首页拿 JSESSIONID（失败不致命：带 Referer 的 /search 仍可能触发 challenge 并下发 cookie）
    try:
        rh = retry_get(s, base + "/", timeout=TIMEOUT, tries=2, log=log, tag=tag, headers=nav)
        if is_cf_challenge(rh):
            raise MirrorError(f"首页被 Cloudflare 挑战 (HTTP {rh.status_code})")
        if is_decoy_page(rh.text):
            # 被标记的出口 IP 会收到伪装页（假博客 + ALTCHA 混淆载荷），/search 恒 302 回首页。
            info, urls, detail = None, [], None
            try:
                info = solve_decoy_page(rh.text)
            except Exception as e:
                log(f"  [{tag}] 伪装页载荷求解失败: {type(e).__name__}: {e}")
            if info and info.get("id"):
                feo = f"{base}/feo/{info['id']}?_=001&p=1&alt=1&ref=cf"
                try:
                    rf = retry_get(s, feo, timeout=TIMEOUT, tries=2, log=log, tag=tag,
                                   headers={"Referer": base + "/", **nav})
                    if rf.status_code == 200:
                        detail = decode_rdata(rf.text)
                        if detail and detail.get("urls"):
                            urls = [u.rstrip("/") for u in detail["urls"] if u.startswith("http")]
                except Exception as e:
                    log(f"  [{tag}] 伪装页过渡页请求失败: {type(e).__name__}: {e}")
            msg = (f"首页是伪装页（假博客 + ALTCHA 混淆载荷，{len(rh.content)} 字节，"
                   f"title 含“张旭鑫”）→ 当前出口 IP 已被站点标记")
            if info:
                msg += f"；已解出 id={info.get('id')}，过渡页 rdata={detail}"
            raise DecoyPageError(base, info, urls, msg)
        log(f"  [{tag}] GET / -> {rh.status_code} len={len(rh.content)} cookies={list(s.cookies.keys())}")
    except MirrorError:
        raise
    except Exception as e:
        log(f"  [{tag}] GET / 失败: {type(e).__name__}: {e}（继续尝试 /search）")

    last_err = "unknown"
    for attempt in range(1, 4):
        try:
            r = retry_get(s, search_url, timeout=TIMEOUT, tries=2, log=log, tag=tag,
                          headers={"Referer": base + "/", **nav})
        except Exception as e:
            last_err = f"/search 请求异常 {type(e).__name__}: {e}"
            log(f"  [{tag}] {last_err}（第{attempt}/3次）")
            time.sleep(1.0 * attempt)
            continue

        if is_cf_challenge(r):
            raise MirrorError(f"/search 被 Cloudflare 托管挑战拦截 (HTTP {r.status_code})")
        if r.status_code == 403:
            raise MirrorError("/search 返回 403")

        # 跟随重定向链（最多 5 跳），中途遇到 /challenge 就走 LETSCHA
        hops = 0
        try:
            while r.status_code in (301, 302, 303, 307, 308) and hops < 5:
                hops += 1
                loc = r.headers.get("Location", "")
                loc_abs = urljoin(r.url, loc)
                if not loc:
                    break
                if "/challenge" in loc_abs:
                    log(f"  [{tag}] LETSCHA 安全验证: {loc_abs[:68]}...")
                    r = solve_letscha(s, base, loc_abs, referer=search_url, log=log, tag=tag)
                    log(f"  [{tag}] POST /challenge -> {r.status_code} {r.headers.get('location', '')[:60]}")
                    continue
                if loc_abs.rstrip("/") == base and urlparse(loc_abs).path in ("", "/"):
                    # 302 回首页：会话/Referer 未被接受，或被限流。重新取首页后再试。
                    last_err = "/search 被 302 回首页（会话/Referer 未被接受或被限流）"
                    log(f"  [{tag}] {last_err}（第{attempt}/3次）→ 重新取首页后重试")
                    try:
                        retry_get(s, base + "/", timeout=TIMEOUT, tries=1, log=log, tag=tag, headers=nav)
                    except Exception:
                        pass
                    time.sleep(0.8 * attempt)
                    break
                # 其他跳转：跟随
                r = retry_get(s, loc_abs, timeout=TIMEOUT, tries=2, log=log, tag=tag,
                              headers={"Referer": search_url if hops == 1 else r.url, **nav})
                if is_cf_challenge(r):
                    raise MirrorError(f"跳转后被 Cloudflare 挑战 (HTTP {r.status_code})")
            else:
                # while 正常结束（非 break）：检查结果页
                pass
        except MirrorError:
            raise
        except Exception as e:
            last_err = f"重定向/验证过程异常 {type(e).__name__}: {e}"
            log(f"  [{tag}] {last_err}（第{attempt}/3次）")
            time.sleep(1.0 * attempt)
            continue

        if is_results_page(r):
            items = parse_results(r.text, base)
            log(f"  [{tag}] 结果页 200 len={len(r.content)} items={len(items)} cookies={list(s.cookies.keys())}")
            return {"items": items, "page": r.text, "base": base, "session": s,
                    "referer": r.url, "final_url": r.url}
        if "/challenge" in urlparse(r.url).path and "name=\"challenge\"" in r.text:
            # 直接落在验证页（200），再走一遍验证
            log(f"  [{tag}] 直接落在 LETSCHA 验证页，提交验证...")
            try:
                pr = solve_letscha(s, base, r.url, referer=search_url, log=log, tag=tag)
                r = pr
                continue
            except Exception as e:
                last_err = f"LETSCHA 提交异常 {type(e).__name__}: {e}"
                continue
        if r.status_code == 302 or (r.status_code in (301, 303, 307, 308)):
            continue
        last_err = f"验证后未到结果页: HTTP {r.status_code} {r.url[:80]}"
        log(f"  [{tag}] {last_err}（第{attempt}/3次）")
        time.sleep(0.8 * attempt)

    raise MirrorError(last_err)


def crawl(keyword, entry=DEFAULT_ENTRY, magnets=0, verbose=True, sleep_between=0.0):
    log = (lambda *a: print(*a, file=sys.stderr, flush=True)) if verbose else (lambda *a: None)
    candidates = get_candidates(entry, keyword, log)
    log(f"[2] 镜像候选顺序: {candidates}")

    errors = []
    decoy_seen = None
    tried = set()
    i = 0
    while i < len(candidates):
        base = candidates[i]
        i += 1
        if base in tried:
            continue
        tried.add(base)
        log(f"[3] 尝试镜像 {i}/{len(candidates)}: {base}")
        try:
            res = attempt_mirror(base, keyword, log)
        except DecoyPageError as e:
            errors.append(f"{base}: {e}")
            log(f"[3] {base} 失败: {e}")
            if e.urls:
                added = []
                for u in reversed(e.urls):
                    if u.rstrip("/") not in candidates:
                        candidates.insert(i, u.rstrip("/"))
                        added.insert(0, u.rstrip("/"))
                if added:
                    log(f"[3] 出口 IP 被标记（伪装页）；从伪装页过渡页获得的镜像 {added} 已加入候选")
                if decoy_seen is None:
                    decoy_seen = (e.info, e.urls)
            elif decoy_seen is None:
                decoy_seen = (e.info, [])
            log("[3] 继续尝试下一个候选镜像")
        except MirrorError as e:
            errors.append(f"{base}: {e}")
            log(f"[3] {base} 失败: {e} → 换下一个镜像")
        else:
            items, page, used_base = res["items"], res["page"], res["base"]
            # 可选：同会话抓 magnet
            if magnets:
                n = 0
                for it in items:
                    if it["is_ad"]:
                        continue
                    if n >= magnets:
                        break
                    n += 1
                    mag, h = get_magnet(res["session"], it["detail_url"], res["referer"], log=log,
                                        tag=urlparse(used_base).hostname or used_base)
                    it["magnet"] = mag
                    it["hash"] = h
                    time.sleep(0.4)
            log(f"[4] 成功镜像: {used_base}")
            return items, page, used_base
        if sleep_between and i < len(candidates):
            time.sleep(sleep_between)

    msg = "所有镜像均失败:\n  " + "\n  ".join(errors)
    if decoy_seen is not None:
        msg += ("\n\n诊断：镜像首页返回的是伪装页（假博客“张旭鑫的个人主页” + ALTCHA 混淆载荷），"
                "说明当前出口 IP 已被站点按 IP 信誉标记，`/search` 会被 302 回首页（不是 Referer/脚本流程问题）。\n"
                "处理：① 直连并确认出口 IP 未被标记（脚本默认 trust_env=False，不读取系统/环境代理；"
                "如用 Clash/VPN 请换未被标记的节点或退出代理）；② 降低请求频率、复用长会话；"
                "③ 换网络出口复跑。")
    raise RuntimeError(msg)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("keyword", nargs="?", default="test")
    ap.add_argument("--entry", default=DEFAULT_ENTRY)
    ap.add_argument("--magnets", type=int, default=3, help="为前 N 条真实结果抓取 magnet 链接")
    ap.add_argument("--save-html", default=None)
    ap.add_argument("--save-json", default=None)
    ap.add_argument("--proxy", default=None,
                    help="可选：显式指定代理（如 http://127.0.0.1:7890）。默认直连且忽略系统/环境代理")
    ap.add_argument("--sleep", type=float, default=0.0, help="镜像失败后切换前等待秒数（降低频率）")
    args = ap.parse_args()
    if args.proxy:
        PROXIES = {"http": args.proxy, "https": args.proxy}

    try:
        items, page, base = crawl(args.keyword, entry=args.entry, magnets=args.magnets,
                                  sleep_between=args.sleep)
    except RuntimeError as e:
        print(f"\n[失败] {e}", file=sys.stderr)
        sys.exit(2)
    if args.save_html:
        open(args.save_html, "w", encoding="utf-8").write(page)
    if args.save_json:
        json.dump(items, open(args.save_json, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    real = [it for it in items if not it["is_ad"]]
    print(f"\n搜索关键词: {args.keyword}  |  入口: {args.entry}  |  成功镜像: {base}")
    print(f"结果总数: {len(real)} (另有广告位 {len(items) - len(real)} 条)")
    print("=" * 105)
    for i, it in enumerate(real, 1):
        print(f"{i:2d}. {it['title']}")
        print(f"    大小: {it['size']} | 文件数: {it['files']} | 收录时间: {it['date']}")
        print(f"    详情: {it['detail_url']}")
        if it.get("magnet"):
            print(f"    磁力: {it['magnet']}")
        elif "magnet" in it:
            print("    磁力: (详情页本次会话未能取到)")
        if it["file_list"]:
            print(f"    文件: {' ; '.join(it['file_list'][:3])}{' ...' if len(it['file_list']) > 3 else ''}")
    print("=" * 105)
