#!/usr/bin/env python3
import hashlib
import io
import json
import os
import random
import re
import sys
import time
import urllib.request
import zipfile
from datetime import datetime

sys.stdout.reconfigure(line_buffering=True)

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
TOKEN = os.environ.get("API_TOKEN", "")
STORE_NAME = os.environ.get("STORE_NAME", "STingerLab-SN Store")
STORE_REPO = os.environ.get("GITHUB_REPOSITORY", "dnascorpionofficial/STingerLab-SN-Store")

MAX_HASH_BYTES = 300 * 1024 * 1024
MAX_CHANGELOG = 8000
MAX_ASSETS = 24
RANGE_WINDOW = 256 * 1024
MAX_ICON_BYTES = 1536 * 1024

MODULES_DIR = "modules"
MODULES_FILE = MODULES_DIR + "/modules.json"
SKIPPED_FILE = MODULES_DIR + "/skipped.json"
TRACKED_FILE = "docs/Tracked_Release.md"
TAG_ICONS = {"archived": "🗄️", "frozen": "❄️"}
SKIPPED = set()
SKIPPED_SEEN = {}
READ_MEMO = {}

ICON_DIR = MODULES_DIR + "/icons"
ICON_EXTS = (".png", ".jpg", ".jpeg", ".webp")
ICON_NAMES = [base + "icon" + ext for base in ("", "webroot/") for ext in ICON_EXTS]
ICON_CHANGED = set()

CONTRIB_REPO = os.environ.get("CONTRIB_REPO", STORE_REPO.split("/")[0] + "/STingerLab-SN")
CONTRIB_DIR = "contributors"
CONTRIB_ICONS = CONTRIB_DIR + "/icons"
AVATAR_EXTS = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}

NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
NUMBER = re.compile(r"^\s*\d+[.)]\s+")
STATE_TAG = re.compile(r"^(frozen|archived)\s+-\s+", re.I)
TAGS = {}
MISSING = {}
GONE_CODES = (404, 451)
GONE_AFTER = 48 * 60 * 60
NOT_A_MODULE = re.compile(r"(^|[-_.\s])(source|sources|src|symbols?|mapping|samples?)([-_.\s]|$)", re.I)
ARM64 = re.compile(r"arm64|aarch64", re.I)
DEBUG = re.compile(r"debug", re.I)

MODULE_KEYS = (
    "id", "name", "author", "description", "icon", "homepage", "license",
    "category", "stars", "archived", "repo", "webui", "split", "versions",
)
DETAIL_FIELDS = ("id", "name", "author", "description", "homepage", "license", "category", "archived")
SUBJECT_LIMIT = 72
GROUP_LIMIT = 8
TINY = {
    "Added": "add", "Updated": "upd", "Removed": "rm", "Stars": "stars",
    "Icons": "icons", "Edited": "edit", "Skipped": "skip", "Store": "store", "Contributors": "contrib", "Failed": "fail",
}

STATS = {
    "fast_bytes": 0, "fast_ok": 0, "fast_failed": [],
    "full_bytes": 0, "full_ok": 0, "full_failed": [],
    "no_digest": [], "too_large": [], "skip_cached": 0,
}


def fmt_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.2f} {unit}"
        n /= 1024


def plural(n, word):
    return f"{n} {word}{'s' if n != 1 else ''}"


def capped(items):
    if len(items) <= GROUP_LIMIT:
        return items
    return items[:GROUP_LIMIT] + [f"and {len(items) - GROUP_LIMIT} more"]


def one_line(text, limit=60):
    line = (str(text).strip().splitlines() or [""])[0]
    return line if len(line) <= limit else line[: limit - 1] + "\u2026"


def listed(label, items, limit=10):
    if not items:
        return []
    lines = [f"{label}: {len(items)}"]
    lines += ["    " + item for item in items[:limit]]
    if len(items) > limit:
        lines.append(f"    and {len(items) - limit} more")
    return lines


def to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def timestamp_ms(published):
    if not published:
        return 0
    return int(datetime.strptime(published, "%Y-%m-%dT%H:%M:%SZ").timestamp() * 1000)


def license_id(info):
    spdx = (info.get("license") or {}).get("spdx_id") or ""
    return "" if spdx == "NOASSERTION" else spdx


def request(url, method="GET", extra=None):
    headers = {"User-Agent": "stingerlab-sn-store", **(extra or {})}
    if url.startswith(API):
        headers["Accept"] = "application/vnd.github+json"
        if TOKEN:
            headers["Authorization"] = "Bearer " + TOKEN
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers, method=method), timeout=60)


def get_json(url):
    with request(url) as r:
        body = r.read()
        return json.loads(body) if body else None


def exists(url):
    try:
        with request(url, "HEAD"):
            return True
    except Exception:
        return False


def fetch_range(url, start, end):
    with request(url, extra={"Range": f"bytes={start}-{end}"}) as r:
        if r.status != 206:
            raise RuntimeError("server ignored the range request")
        return r.read()


class RangeFile:
    def __init__(self, url, size):
        self.url = url
        self.size = size
        self.pos = 0
        self.fetched = 0
        self.start = 0
        self.block = b""

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        if whence == 1:
            offset += self.pos
        elif whence == 2:
            offset += self.size
        self.pos = max(0, offset)
        return self.pos

    def read(self, count=-1):
        if count is None or count < 0:
            count = self.size - self.pos
        count = min(count, self.size - self.pos)
        if count <= 0:
            return b""
        end = self.pos + count
        if not (self.start <= self.pos and end <= self.start + len(self.block)):
            last = min(self.size, self.pos + max(count, RANGE_WINDOW))
            self.block = fetch_range(self.url, self.pos, last - 1)
            self.start = self.pos
            self.fetched += len(self.block)
        offset = self.pos - self.start
        data = self.block[offset:offset + count]
        self.pos += len(data)
        return data

    def close(self):
        pass


def icon_key(repo):
    return repo.replace("/", "__")


def pick_icon(z, props):
    names = {n.lower(): n for n in z.namelist()}
    wanted = []
    declared = props.get("icon", "").strip().lstrip("/").removeprefix("./").lower()
    if declared and not declared.startswith("http"):
        wanted.append(declared)
    wanted += ICON_NAMES
    for want in wanted:
        name = names.get(want)
        if name is None or os.path.splitext(name)[1].lower() not in ICON_EXTS:
            continue
        if z.getinfo(name).file_size > MAX_ICON_BYTES:
            continue
        return os.path.splitext(name)[1].lower(), z.read(name)
    return None


def drop_icon(repo, keep=""):
    if not os.path.isdir(ICON_DIR):
        return
    for old in os.listdir(ICON_DIR):
        if os.path.splitext(old)[0] == icon_key(repo) and old != keep:
            os.remove(os.path.join(ICON_DIR, old))
            ICON_CHANGED.add(repo)


def save_icon(repo, icon):
    ext, data = icon
    os.makedirs(ICON_DIR, exist_ok=True)
    name = icon_key(repo) + ext
    drop_icon(repo, name)
    path = os.path.join(ICON_DIR, name)
    same = False
    if os.path.isfile(path):
        with open(path, "rb") as f:
            same = f.read() == data
    if not same:
        with open(path, "wb") as f:
            f.write(data)
        ICON_CHANGED.add(repo)
    return f"{RAW}/{STORE_REPO}/HEAD/{ICON_DIR}/{name}"


def prune_icons(modules):
    if not os.path.isdir(ICON_DIR):
        return
    keep = {icon_key(m["repo"]) for m in modules}
    prefixes = tuple(key + "__" for key in keep)
    for old in os.listdir(ICON_DIR):
        stem = os.path.splitext(old)[0]
        if stem not in keep and not stem.startswith(prefixes):
            os.remove(os.path.join(ICON_DIR, old))


def remote_icon(repo, declared):
    if declared.lower().startswith("http"):
        return declared
    found = next((n for n in ICON_NAMES if exists(f"{RAW}/{repo}/HEAD/{n}")), None)
    return f"{RAW}/{repo}/HEAD/{found}" if found else ""


def resolve_icon(key, repo, icon, declared):
    if icon:
        return save_icon(key, icon)
    drop_icon(key)
    return remote_icon(repo, declared)


def parse_props(text):
    out = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def known_sha(asset):
    digest = asset.get("digest") or ""
    return digest[7:] if digest.startswith("sha256:") else ""


def load_skipped():
    try:
        with open(SKIPPED_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict) and all(e.get(k) for k in ("repo", "name", "sha256"))]


def note_skip(repo, asset):
    digest = known_sha(asset)
    if digest:
        SKIPPED_SEEN.setdefault(repo, {})[digest] = asset["name"]


def cached_skip(repo, asset):
    hit = (repo, known_sha(asset)) in SKIPPED
    if hit:
        note_skip(repo, asset)
    return hit


def save_skipped(old_rows, entries, ok_repos):
    wanted = {repo for repo, _ in entries}
    rows = [r for r in old_rows if r["repo"] in wanted and r["repo"] not in ok_repos]
    for repo in ok_repos:
        for digest, name in SKIPPED_SEEN.get(repo, {}).items():
            rows.append({"repo": repo, "name": name, "sha256": digest})
    rows.sort(key=lambda r: (r["repo"].lower(), r["sha256"]))
    with open(SKIPPED_FILE, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2, ensure_ascii=False)
        f.write("\n")
    was = {(r["repo"], r["sha256"]): r for r in old_rows}
    now = {(r["repo"], r["sha256"]): r for r in rows}
    return [f"{r['repo']}: {r['name']}" for k, r in now.items() if k not in was] + [
        f"{r['repo']}: {r['name']} (unskipped)" for k, r in was.items() if k not in now and r["repo"] in ok_repos
    ]


def read_zip(archive):
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        valid = "module.prop" in names
        props = parse_props(z.read("module.prop").decode("utf-8", "replace")) if valid else {}
        icon = pick_icon(z, props)
        webui = any(n.lower().startswith("webroot/") for n in names)
    return props, icon, webui, valid


def unread(sha):
    return sha, {}, None, None, None


def read_remote(asset, sha):
    remote = RangeFile(asset["browser_download_url"], asset["size"])
    try:
        props, icon, webui, valid = read_zip(remote)
    finally:
        STATS["fast_bytes"] += remote.fetched
    STATS["fast_ok"] += 1
    print(f"  fast read {asset['name']}: {remote.fetched} of {asset['size']} bytes")
    return sha, props, icon, webui, valid


def inspect_zip_full(asset):
    known = known_sha(asset)
    if asset.get("size", 0) > MAX_HASH_BYTES:
        STATS["too_large"].append(f"{asset['name']} ({fmt_size(asset.get('size', 0))})")
        return unread(known)
    try:
        digest = hashlib.sha256()
        buffer = io.BytesIO()
        with request(asset["browser_download_url"]) as r:
            while True:
                chunk = r.read(1024 * 1024)
                if not chunk:
                    break
                STATS["full_bytes"] += len(chunk)
                digest.update(chunk)
                buffer.write(chunk)
        props, icon, webui, valid = read_zip(buffer)
        STATS["full_ok"] += 1
        return known or digest.hexdigest(), props, icon, webui, valid
    except Exception as e:
        STATS["full_failed"].append(f"{asset['name']}: {one_line(e, 80)}")
        return unread(known)


def inspect_zip_uncached(asset):
    known = known_sha(asset)
    if known and asset.get("size", 0) > 0:
        try:
            return read_remote(asset, known)
        except Exception as e:
            print("  fast read failed", asset["name"], one_line(e))
            STATS["fast_failed"].append(f"{asset['name']}: {one_line(e, 80)}")
    else:
        STATS["no_digest"].append(asset["name"])
    return inspect_zip_full(asset)


def inspect_zip(asset):
    key = asset["browser_download_url"]
    if key in READ_MEMO:
        return READ_MEMO[key]
    result = inspect_zip_uncached(asset)
    if result[4] is not None:
        READ_MEMO[key] = result
    return result


def is_debug(name):
    return bool(DEBUG.search(name))


def debug_last(assets):
    flags = [is_debug(a.get("name", "")) for a in assets]
    return flags == sorted(flags)


def select_module_zips(zips, repo, inspect=inspect_zip):
    zips = zips[:MAX_ASSETS]
    if len(zips) == 1:
        sha, props, icon, webui, _ = inspect(zips[0])
        return [(zips[0], sha, props, icon, webui)]
    found = []
    for a in zips:
        if NOT_A_MODULE.search(a["name"]):
            print("  skip (name)", a["name"])
            continue
        if cached_skip(repo, a):
            print("  skip (cached, no module.prop)", a["name"])
            STATS["skip_cached"] += 1
            continue
        sha, props, icon, webui, valid = inspect(a)
        if valid is False:
            print("  skip (no module.prop)", a["name"])
            note_skip(repo, a)
            continue
        found.append((a, sha, props, icon, webui))
    return sorted(found, key=lambda item: is_debug(item[0]["name"]))


def release_zips(rel):
    if rel.get("draft"):
        return []
    return [a for a in rel.get("assets", []) if a["name"].lower().endswith(".zip")]


def release_stamp(rel, assets):
    urls = {a["zipUrl"] for a in assets}
    times = [rel.get("published_at") or ""]
    times += [a.get("created_at") or "" for a in release_zips(rel) if a["browser_download_url"] in urls]
    return timestamp_ms(max(times))


def changelog(rel):
    text = (rel.get("body") or "").replace("\r\n", "\n").strip()
    if len(text) <= MAX_CHANGELOG:
        return text
    text = text[:MAX_CHANGELOG].rsplit("\n", 1)[0]
    if text.count("```") % 2:
        text += "\n```"
    unclosed = len(re.findall(r"<details\b", text, re.I)) - len(re.findall(r"</details\s*>", text, re.I))
    if unclosed > 0:
        text += "\n\n" + "\n".join(["</details>"] * unclosed)
    return text + "\n\n[Full release notes](" + rel.get("html_url", "") + ")"


def asset_entry(asset, sha256):
    return {
        "name": asset["name"],
        "zipUrl": asset["browser_download_url"],
        "size": asset.get("size", 0),
        "sha256": sha256,
    }


def make_version(rel, asset, sha256, props, assets):
    return {
        "version": props.get("version") or rel["tag_name"],
        "prerelease": bool(rel.get("prerelease")),
        "versionCode": to_int(props.get("versionCode")),
        "zipUrl": asset["browser_download_url"],
        "changelog": changelog(rel),
        "changelogUrl": rel.get("html_url", ""),
        "size": asset.get("size", 0),
        "sha256": sha256,
        "timestamp": release_stamp(rel, assets),
        "assets": assets,
    }


def make_module(repo, info, category, props, icon_url, versions, webui, split=False):
    owner, name = repo.split("/")
    module = {
        "id": props.get("id") or name,
        "name": props.get("name") or name,
        "author": props.get("author") or owner,
        "description": props.get("description") or info.get("description") or "",
        "icon": icon_url,
        "homepage": info.get("html_url", ""),
        "license": license_id(info),
        "category": category,
        "stars": info.get("stargazers_count", 0),
        "repo": repo,
    }
    if webui is not None:
        module["webui"] = webui
    if split:
        module["split"] = True
    module["versions"] = versions
    return module


def ordered(module):
    head = {key: module[key] for key in MODULE_KEYS if key in module}
    return {**head, **{k: v for k, v in module.items() if k not in head}}


def require_read(webui, asset):
    if webui is None and asset.get("size", 0) <= MAX_HASH_BYTES:
        raise RuntimeError("could not read the release zip")


def module_key(module):
    repo = module.get("repo", "")
    if module.get("split"):
        return f"{repo}__{module.get('id', '')}"
    return repo


def latest(module):
    versions = module.get("versions") or [{}]
    return versions[0]


def reusable(old, zips, repo):
    if not old or "webui" not in old or not old.get("versions"):
        return None
    saved = old["versions"][0]
    if not debug_last(saved.get("assets", [])):
        return None
    cand = next((a for a in zips[:MAX_ASSETS] if a["browser_download_url"] == saved.get("zipUrl")), None)
    if not cand:
        return None
    digest = known_sha(cand)
    if not digest or saved.get("sha256") != digest:
        return None
    known = {(x.get("zipUrl"), x.get("size")) for x in saved.get("assets", [])}
    for a in zips[:MAX_ASSETS]:
        if NOT_A_MODULE.search(a["name"]) or (a["browser_download_url"], a.get("size", 0)) in known:
            continue
        if not cached_skip(repo, a):
            return None
    return cand, saved


def build_module(repo, category, old, info, releases):
    for rel in releases:
        zips = release_zips(rel)
        if not zips:
            continue
        hit = reusable(old, zips, repo)
        if hit:
            asset, saved = hit
            sha256, assets, icon, webui = saved["sha256"], saved["assets"], None, old["webui"]
            props = {key: old.get(key) for key in ("id", "name", "author", "description")}
            props["version"] = saved.get("version")
            props["versionCode"] = saved.get("versionCode")
            break
        picked = select_module_zips(zips, repo)
        if picked:
            asset, sha256, props, icon, webui = picked[0]
            assets = [asset_entry(a, sha) for a, sha, _, _, _ in picked]
            break
    else:
        raise RuntimeError("no release with a module .zip asset")
    require_read(webui, asset)
    if hit:
        icon_url = old.get("icon", "")
    else:
        icon_url = resolve_icon(repo, repo, icon, props.get("icon", "").strip())
    version = make_version(rel, asset, sha256, props, assets)
    return make_module(repo, info, category, props, icon_url, [version], webui)


def same_module(first, second):
    first_props, second_props = first[2], second[2]
    first_id, second_id = first_props.get("id", ""), second_props.get("id", "")
    if first_id and first_id == second_id:
        return True
    first_name = first_props.get("name", "")
    return bool(first_name) and first_name == second_props.get("name", "")


def group_picked(picked):
    groups = []
    loose = []
    for item in picked:
        props = item[2]
        if not props.get("id") and not props.get("name"):
            loose.append(item)
            continue
        for group in groups:
            if any(same_module(item, member) for member in group):
                group.append(item)
                break
        else:
            groups.append([item])
    if loose:
        if groups:
            groups[0].extend(loose)
        else:
            groups.append(loose)
    return groups


def lead_item(group):
    for item in group:
        if ARM64.search(item[0]["name"]) or ARM64.search(item[2].get("id", "")):
            return item
    return group[0]


def split_module(repo, info, category, rel, group):
    asset, sha256, props, icon, webui = lead_item(group)
    require_read(webui, asset)
    key = f"{repo}__{props.get('id') or repo.split('/')[1]}"
    assets = [asset_entry(a, sha) for a, sha, _, _, _ in group]
    version = make_version(rel, asset, sha256, props, assets)
    icon_url = resolve_icon(key, repo, icon, props.get("icon", "").strip())
    return make_module(repo, info, category, props, icon_url, [version], webui, split=True)


def reusable_split(olds, zips, repo):
    if len(olds) < 2 or not all(
        o.get("split") and "webui" in o and o.get("versions") and debug_last(o["versions"][0].get("assets", []))
        for o in olds
    ):
        return False
    saved = {
        (a.get("zipUrl"), a.get("size", 0), a.get("sha256"))
        for o in olds
        for a in o["versions"][0].get("assets", [])
    }
    current = set()
    for a in zips[:MAX_ASSETS]:
        if NOT_A_MODULE.search(a["name"]):
            continue
        digest = known_sha(a)
        if not digest:
            return False
        if cached_skip(repo, a):
            continue
        current.add((a["browser_download_url"], a.get("size", 0), digest))
    return bool(current) and current == saved


def refresh_split(olds, rel, info, category):
    refreshed = []
    for old in olds:
        version = {
            **old["versions"][0],
            "prerelease": bool(rel.get("prerelease")),
            "changelog": changelog(rel),
            "changelogUrl": rel.get("html_url", ""),
        }
        stamp = release_stamp(rel, version.get("assets", []))
        if stamp:
            version["timestamp"] = stamp
        refreshed.append({
            **old,
            "homepage": info.get("html_url", ""),
            "license": license_id(info),
            "category": category,
            "stars": info.get("stargazers_count", 0),
            "versions": [version],
        })
    return refreshed


def build_split(repo, category, info, releases, olds):
    for rel in releases:
        zips = release_zips(rel)
        if not zips:
            continue
        if len(zips) < 2:
            return None
        if len(olds) == 1 and not olds[0].get("split") and reusable(olds[0], zips, repo):
            return None
        if reusable_split(olds, zips, repo):
            return refresh_split(olds, rel, info, category)
        picked = select_module_zips(zips, repo)
        if picked:
            break
    else:
        return None
    groups = group_picked(picked)
    if len(groups) < 2:
        return None
    drop_icon(repo)
    return [split_module(repo, info, category, rel, group) for group in groups]


def build_repo(repo, category, olds, seen):
    info = get_json(f"{API}/repos/{repo}")
    MISSING.pop(repo.lower(), None)
    current = info.get("full_name") or repo
    if current != repo:
        print(f"  renamed {repo} -> {current}")
        repo, olds = current, []
    if repo.lower() in seen:
        print(f"  duplicate {repo}, skipped")
        return repo, []
    if info.get("archived"):
        TAGS.setdefault(repo.lower(), "archived")
    elif TAGS.get(repo.lower()) == "archived":
        del TAGS[repo.lower()]
    if info.get("archived") and olds:
        olds[:] = [{**m, "stars": info.get("stargazers_count", 0)} for m in olds]
        return repo, None
    releases = get_json(f"{API}/repos/{repo}/releases?per_page=10")
    built = build_split(repo, category, info, releases, olds)
    if built:
        return repo, built
    old = olds[0] if len(olds) == 1 and not olds[0].get("split") else None
    return repo, [build_module(repo, category, old, info, releases)]


def expired(repo):
    now = int(time.time())
    return now - MISSING.setdefault(repo.lower(), now) >= GONE_AFTER


def clean(name):
    name = name.strip()
    if "github.com/" in name:
        name = name.split("github.com/", 1)[1]
    name = name.split("?", 1)[0].split("#", 1)[0]
    parts = [p for p in name.split("/") if p]
    if len(parts) < 2:
        return ""
    repo = parts[0] + "/" + parts[1].removesuffix(".git")
    return repo if NAME_RE.match(repo) else ""


def ensure_files():
    os.makedirs(ICON_DIR, exist_ok=True)
    if not os.path.isfile("repos.txt"):
        open("repos.txt", "w", encoding="utf-8").close()
    if not os.path.isfile(MODULES_FILE):
        write_modules([])


LIST_FILE = "modules/tracked.json"
LIST_NOTE = "ONLY EDIT CATEGORY. Use repos.txt to add or remove repos."
HEADER = """STingerLab-SN Store by dnascorpionofficial

# Add your repos to track
# examples
# owner/name | Category
# https://github.com/owner/name
# https://github.com/owner/name | Category
# https://github.com/owner/name.git

ADD_REPOS BELOW 👇
1.
2.

REMOVE_REPOS BELOW 👇
1.
2.
"""


def read_entries():
    entries = []
    removed = set()
    if os.path.isfile(LIST_FILE):
        with open(LIST_FILE, encoding="utf-8") as f:
            for row in json.load(f)["repos"]:
                if "missing" in row:
                    MISSING[row["repo"].lower()] = row["missing"]
                if row["state"]:
                    TAGS[row["repo"].lower()] = row["state"]
                entries.append((row["repo"], row["category"]))
    removing = False
    with open("repos.txt", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith(("ADD_REPOS", "REMOVE_REPOS", "TRACKED_REPOS")):
                removing = line.startswith("REMOVE_REPOS")
                continue
            line = NUMBER.sub("", line)
            tag = STATE_TAG.match(line)
            if tag:
                line = line[tag.end():]
            repo, _, category = line.partition("|")
            repo = clean(repo)
            if not repo:
                continue
            if removing:
                removed.add(repo.lower())
                continue
            if tag:
                TAGS[repo.lower()] = tag.group(1).lower()
            elif TAGS.get(repo.lower()) == "frozen":
                del TAGS[repo.lower()]
            entries.append((repo, category.strip()))
    return [e for e in entries if e[0].lower() not in removed]


def sort_entries(entries):
    unique = {}
    for repo, category in entries:
        old = unique.get(repo.lower())
        unique[repo.lower()] = (old[0] if old else repo, category or (old[1] if old else ""))
    return sorted(unique.values(), key=lambda e: tuple(e[0].lower().split("/")))


def write_entries(entries):
    entries = sort_entries(entries)
    rows = [{"repo": repo, "category": category, "state": TAGS.get(repo.lower(), "")} for repo, category in entries]
    for row in rows:
        if row["repo"].lower() in MISSING:
            row["missing"] = MISSING[row["repo"].lower()]
    with open(LIST_FILE, "w", encoding="utf-8") as f:
        json.dump({"note": LIST_NOTE, "repos": rows}, f, indent=2, ensure_ascii=False)
        f.write("\n")
    with open("repos.txt", "w", encoding="utf-8") as f:
        f.write(HEADER)


def add_entries(text):
    entries = read_entries()
    for part in re.split(r"[\n,]", text):
        part = part.strip()
        if not part:
            continue
        raw, _, category = part.partition("|")
        repo = clean(raw)
        if not repo:
            sys.exit("Invalid repo name: " + raw.strip())
        entries.append((repo, category.strip()))
    write_entries(entries)


def load_modules():
    with open(MODULES_FILE, encoding="utf-8") as f:
        data = json.load(f)
    modules = data.get("modules", [])
    by_key = {module_key(m): m for m in modules}
    by_repo = {}
    for m in modules:
        by_repo.setdefault(m.get("repo", ""), []).append(m)
    return data.get("name", ""), by_key, by_repo


def write_modules(modules):
    data = {"name": STORE_NAME, "modules": [ordered(m) for m in modules]}
    with open(MODULES_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def write_tracked(entries, modules, failed):
    broken = {repo for repo, _ in failed}
    names = {}
    for m in modules:
        names.setdefault(m["repo"].lower(), []).append(m["name"].replace("|", "\\|"))
    rows = []
    for repo, category in entries:
        found = names.get(repo.lower(), [])
        state = "⚠️" if repo in broken or not found else TAG_ICONS.get(TAGS.get(repo.lower()), "✅")
        for name in found or [repo.split("/")[1]]:
            row = f"| {name} | [{repo}](https://github.com/{repo}) | {category or '—'} | {state} |"
            rows.append((re.sub(r"^\W+", "", name).lower(), row))
    lines = [
        "# STingerLab-SN Store by [dnascorpionofficial](https://github.com/dnascorpionofficial)",
        "",
        f"**{plural(len(entries), 'repo')}** · **{plural(len(modules), 'module')}**",
        "",
        "Auto-generated, don't edit. Add or remove in `repos.txt`.",
        "",
        "<sub>✅ Active · 🗄️ Archived · ❄️ Frozen · ⚠️ Failed or no release</sub>",
        "",
        "| Module | Repo | Category | Status |",
        "|---|---|---|---|",
        *(row for _, row in sorted(rows)),
    ]
    os.makedirs(os.path.dirname(TRACKED_FILE), exist_ok=True)
    with open(TRACKED_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def write_contributors():
    path = f"{CONTRIB_DIR}/contribution.json"
    try:
        for _ in range(6):
            stats = get_json(f"{API}/repos/{CONTRIB_REPO}/stats/contributors")
            if stats:
                break
            time.sleep(5)
        else:
            raise RuntimeError("contributor stats not ready")
        people = sorted(({**s["author"], "contributions": s["total"]} for s in stats if s["author"] and s["author"].get("type") == "User"), key=lambda c: -c["contributions"])
    except Exception as e:
        report([f"Contributors skipped: {one_line(e)}"])
        return []
    old = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            old = {c["login"]: c["contributions"] for c in json.load(f)}
    os.makedirs(CONTRIB_ICONS, exist_ok=True)
    have = {os.path.splitext(f)[0]: f for f in os.listdir(CONTRIB_ICONS)}
    entries, keep, changes, missed = [], set(), [], []
    for c in people:
        login, count = c["login"], c["contributions"]
        key = "profile__" + login
        name = have.get(key, "")
        try:
            with request(c["avatar_url"] + "&s=128") as r:
                ext = AVATAR_EXTS.get(r.headers.get_content_type())
                data = r.read()
        except Exception:
            ext = None
        if ext:
            name = key + ext
            with open(os.path.join(CONTRIB_ICONS, name), "wb") as f:
                f.write(data)
        else:
            missed.append(login)
        keep.add(name)
        url = f"{RAW}/{STORE_REPO}/HEAD/{CONTRIB_ICONS}/{name}" if name else ""
        entries.append({"login": login, "contributions": count, "icon": url})
        if old.get(login) != count:
            changes.append(f"{login}: {old[login]} \u2192 {count}" if login in old else f"{login}: {count}")
    current = {c["login"] for c in people}
    changes += [f"{login}: removed" for login in old if login not in current]
    for stale in set(have.values()) - keep:
        os.remove(os.path.join(CONTRIB_ICONS, stale))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=2, ensure_ascii=False)
        f.write("\n")
    report([f"Contributors: {len(entries)} from {CONTRIB_REPO}"] + listed("Avatar download failed", missed))
    return changes


def describe_change(old_module, module):
    if old_module is None:
        return "new"
    old_version = latest(old_module).get("version", "")
    if old_version != latest(module).get("version", ""):
        return f"updated from {old_version}"
    changed = [
        k for k in sorted(set(module) | set(old_module))
        if k != "versions" and module.get(k) != old_module.get(k)
    ]
    if module.get("versions") != old_module.get("versions"):
        changed.append("release")
    return "changed: " + ", ".join(changed) if changed else "unchanged"


def build_message(previous, modules, old_store="", new_store="", failed=(), people=(), skips=()):
    current = {module_key(m): m for m in modules}
    added, updated, removed, stars, icons, edited = [], [], [], [], [], []
    for repo, m in current.items():
        new = latest(m)
        old_module = previous.get(repo)
        if old_module is None:
            added.append(f"{m['name']}: {new.get('version', '')}".rstrip(": "))
            continue
        old = latest(old_module)
        old_icon, new_icon = old_module.get("icon", ""), m.get("icon", "")
        if repo in ICON_CHANGED or old_icon != new_icon:
            state = "removed" if old_icon and not new_icon else "added" if new_icon and not old_icon else "updated"
            icons.append(f"{m['name']}: {state}")
        if old_module.get("stars") != m.get("stars"):
            stars.append(f"{m['name']}: {old_module.get('stars', 0)} \u2192 {m.get('stars', 0)}")
        if any(old.get(k) != new.get(k) for k in ("version", "versionCode", "zipUrl")):
            if old.get("version") != new.get("version"):
                updated.append(f"{m['name']}: {old.get('version', '')} \u2192 {new.get('version', '')}")
            else:
                updated.append(f"{m['name']}: {new.get('version', '')}")
        elif any(old.get(k) != new.get(k) for k in ("sha256", "size", "assets")):
            updated.append(f"{m['name']}: {new.get('version', '')} (files changed)")
        labels = []
        for key in DETAIL_FIELDS:
            if old_module.get(key) != m.get(key):
                labels.append(f"name ({old_module.get('name', '')} \u2192 {m.get('name', '')})" if key == "name" else key)
        if old_module.get("webui") != m.get("webui"):
            labels.append("WebUI " + ("enabled" if m.get("webui") else "disabled"))
        if old.get("changelog") != new.get("changelog") or old.get("changelogUrl") != new.get("changelogUrl"):
            labels.append("release notes")
        if old.get("timestamp") != new.get("timestamp"):
            labels.append("release date")
        if labels:
            edited.append(f"{m['name']}: {', '.join(labels)}")
    for repo, m in previous.items():
        if repo not in current:
            removed.append(m.get("name", repo))
    store = [f"{old_store} \u2192 {new_store}"] if old_store and new_store and old_store != new_store else []
    fails = [f"{repo}: {one_line(reason)}" for repo, reason in failed]

    groups = [
        (plural(len(added), "Module") + " Added", "Added", added),
        (plural(len(updated), "Module") + " Updated", "Updated", updated),
        (plural(len(removed), "Module") + " Removed", "Removed", removed),
        (plural(len(stars), "Star Count") + " Changed", "Stars", stars),
        (plural(len(icons), "Icon") + " Changed", "Icons", icons),
        (plural(len(edited), "Module") + " Edited", "Edited", edited),
        (plural(len(skips), "Zip") + " Skipped", "Skipped", list(skips)),
        ("Store Renamed", "Store", store),
        (plural(len(people), "Contributor") + " Updated", "Contributors", list(people)),
        (plural(len(fails), "Build") + " Failed", "Failed", fails),
    ]
    groups = [g for g in groups if g[2]]
    if not groups:
        return "Refresh store data"
    subject = ", ".join(g[0] for g in groups)
    if len(subject) > SUBJECT_LIMIT:
        subject = ", ".join(f"{len(g[2])} {g[1]}" for g in groups)
    if len(subject) > SUBJECT_LIMIT:
        subject = ", ".join(TINY[g[1]] if g[1] == "Store" else f"{len(g[2])} {TINY[g[1]]}" for g in groups)
    if len(groups) == 1:
        body = "\n".join(capped(groups[0][2]))
    else:
        body = "\n\n".join(g[1] + "\n" + "\n".join("- " + i for i in capped(g[2])) for g in groups)
    return subject + "\n\n" + body


def rate_limit():
    try:
        return get_json(f"{API}/rate_limit")["resources"]["core"]
    except Exception:
        return None


def github_reachable(attempts=3, wait=15):
    for attempt in range(attempts):
        if rate_limit() is not None and exists(f"{RAW}/{STORE_REPO}/HEAD/repos.txt"):
            return True
        if attempt < attempts - 1:
            time.sleep(wait)
    return False


def report(lines):
    print("\n".join(lines))
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join("- " + line for line in lines) + "\n")


def report_limits():
    core = rate_limit()
    lines = ["Token: " + os.environ.get("TOKEN_SOURCE", "none")]
    if core:
        lines.append(f"API calls available: {core['remaining']} of {core['limit']}")
    report(lines)
    return core


def report_usage(start):
    end = rate_limit()
    lines = []
    if start and end:
        if start["reset"] == end["reset"]:
            lines.append(f"API calls used this run: {start['remaining'] - end['remaining']}")
        lines.append(f"API calls left: {end['remaining']} of {end['limit']}")
    lines.append(f"Total downloaded: {fmt_size(STATS['fast_bytes'] + STATS['full_bytes'])}")
    lines.append(f"Fast read: {STATS['fast_ok']} zips, {fmt_size(STATS['fast_bytes'])}")
    lines.append(f"Full download: {STATS['full_ok']} zips, {fmt_size(STATS['full_bytes'])}")
    lines.append(f"Skipped by cache (no module.prop): {plural(STATS['skip_cached'], 'zip')}")
    lines += listed("Fast read failed (fell back to full download)", STATS["fast_failed"])
    lines += listed("Full download failed", STATS["full_failed"])
    lines += listed("Full download, no digest from GitHub", STATS["no_digest"])
    lines += listed(f"Skipped, over {fmt_size(MAX_HASH_BYTES)}", STATS["too_large"])
    report(lines)


def main():
    ensure_files()
    args = sys.argv[1:]
    to_add = args[1].strip() if args[:1] == ["--add"] and len(args) > 1 else ""
    if not github_reachable():
        report(["GitHub is unreachable, skipped this run"])
        sys.exit(1 if to_add else 0)
    if to_add:
        add_entries(to_add)

    old_store, previous, previous_by_repo = load_modules()
    skipped_rows = load_skipped()
    SKIPPED.update((r["repo"], r["sha256"]) for r in skipped_rows)
    start = report_limits()
    entries = sort_entries(read_entries())
    modules = []
    failed = []
    ok_repos = set()
    renamed = {}
    seen = set()
    for index, (repo, category) in enumerate(entries):
        if TAGS.get(repo.lower()) == "frozen" and previous_by_repo.get(repo):
            print(f"[{index + 1}/{len(entries)}] frozen {repo}")
            seen.add(repo.lower())
            modules.extend(previous_by_repo[repo])
            continue
        if index:
            time.sleep(1 + random.uniform(0.1, 0.6))
        position = f"[{index + 1}/{len(entries)}]"
        try:
            current, built = build_repo(repo, category, previous_by_repo.get(repo, []), seen)
            seen.add(current.lower())
            if built is None:
                print(f"{position} archived {repo}, kept")
                modules.extend(previous_by_repo[repo])
                continue
            ok_repos.add(current)
            if current != repo:
                renamed[repo] = current
        except Exception as e:
            drop = getattr(e, "code", None) in GONE_CODES and expired(repo)
            print(f"{position} {'removed' if drop else 'failed'} {repo}: {e}")
            failed.append((repo, e))
            if not drop:
                modules.extend(previous_by_repo.get(repo, []))
            continue
        modules.extend(built)
        for module in built:
            key = module_key(module)
            status = describe_change(previous.get(key), module)
            print(f"{position} ok {key} {latest(module).get('version', '')} ({status})")

    entries = [(renamed.get(repo, repo), category) for repo, category in entries]
    write_entries(entries)
    prune_icons(modules)
    modules.sort(key=lambda m: m["name"].lower())
    modules = [
        {**{k: v for k, v in m.items() if k != "archived"},
         **({"archived": True} if TAGS.get(m["repo"].lower()) == "archived" else {})}
        for m in modules
    ]
    write_modules(modules)
    write_tracked(entries, modules, failed)
    skips = save_skipped(skipped_rows, entries, ok_repos)
    people = write_contributors()
    report_usage(start)
    message_file = os.environ.get("COMMIT_MSG_FILE")
    if message_file:
        with open(message_file, "w", encoding="utf-8") as f:
            f.write(build_message(previous, modules, old_store, STORE_NAME, failed, people, skips) + "\n")


if __name__ == "__main__":
    main()
