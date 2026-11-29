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
TOKEN = os.environ.get("GITHUB_TOKEN", "")
STORE_NAME = os.environ.get("STORE_NAME", "STingerLab Store")
MAX_HASH_BYTES = 300 * 1024 * 1024
MAX_CHANGELOG = 8000
MAX_ASSETS = 24
RANGE_WINDOW = 256 * 1024
MAX_ICON_BYTES = 512 * 1024
ICON_DIR = "icons"
ICON_CHANGED = set()
ICON_EXTS = (".png", ".jpg", ".jpeg", ".webp")
ICON_NAMES = [base + "icon" + ext for base in ("", "webroot/") for ext in ICON_EXTS]
STORE_REPO = os.environ.get("GITHUB_REPOSITORY", "dnascorpionofficial/STingerLab-Store")
NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
STATS = {"fast_bytes": 0, "fast_ok": 0, "fast_failed": [], "full_bytes": 0, "full_ok": 0, "full_failed": [], "no_digest": [], "too_large": []}


def fmt_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.2f} {unit}"
        n /= 1024


def request(url, method="GET"):
    headers = {"User-Agent": "stingerlab-store"}
    if url.startswith(API):
        headers["Accept"] = "application/vnd.github+json"
        if TOKEN:
            headers["Authorization"] = "Bearer " + TOKEN
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers, method=method), timeout=60)


def get_json(url):
    with request(url) as r:
        return json.loads(r.read())


def exists(url):
    try:
        with request(url, "HEAD"):
            return True
    except Exception:
        return False


def parse_props(text):
    out = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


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


def inspect_zip_full(asset):
    digest = asset.get("digest") or ""
    known = digest[7:] if digest.startswith("sha256:") else ""
    if asset.get("size", 0) > MAX_HASH_BYTES:
        STATS["too_large"].append(f"{asset['name']} ({fmt_size(asset.get('size', 0))})")
        return known, {}, None, None, None
    try:
        h = hashlib.sha256()
        buf = io.BytesIO()
        with request(asset["browser_download_url"]) as r:
            while True:
                chunk = r.read(1024 * 1024)
                if not chunk:
                    break
                STATS["full_bytes"] += len(chunk)
                h.update(chunk)
                buf.write(chunk)
        props = {}
        icon = None
        with zipfile.ZipFile(buf) as z:
            names = z.namelist()
            valid = "module.prop" in names
            if valid:
                props = parse_props(z.read("module.prop").decode("utf-8", "replace"))
            icon = pick_icon(z, props)
            webui = any(n.lower().startswith("webroot/") for n in names)
        STATS["full_ok"] += 1
        return known or h.hexdigest(), props, icon, webui, valid
    except Exception as e:
        STATS["full_failed"].append(f"{asset['name']}: {one_line(e, 80)}")
        return known, {}, None, None, None


def fetch_range(url, start, end):
    headers = {"User-Agent": "stingerlab-store", "Range": f"bytes={start}-{end}"}
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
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


def read_remote(asset, sha):
    remote = RangeFile(asset["browser_download_url"], asset["size"])
    try:
        with zipfile.ZipFile(remote) as z:
            names = z.namelist()
            valid = "module.prop" in names
            props = {}
            if valid:
                props = parse_props(z.read("module.prop").decode("utf-8", "replace"))
            icon = pick_icon(z, props)
            webui = any(n.lower().startswith("webroot/") for n in names)
    finally:
        STATS["fast_bytes"] += remote.fetched
    STATS["fast_ok"] += 1
    print(f"  fast read {asset['name']}: {remote.fetched} of {asset['size']} bytes")
    return sha, props, icon, webui, valid


def inspect_zip(asset):
    digest = asset.get("digest") or ""
    known = digest[7:] if digest.startswith("sha256:") else ""
    if known and asset.get("size", 0) > 0:
        try:
            return read_remote(asset, known)
        except Exception as e:
            print("  fast read failed", asset["name"], one_line(e))
            STATS["fast_failed"].append(f"{asset['name']}: {one_line(e, 80)}")
    else:
        STATS["no_digest"].append(asset["name"])
    return inspect_zip_full(asset)


NOT_A_MODULE = re.compile(r"(^|[-_.\s])(source|sources|src|symbols?|mapping|samples?)([-_.\s]|$)", re.I)


def select_module_zips(zips, inspect=None):
    inspect = inspect or inspect_zip
    zips = zips[:MAX_ASSETS]
    if len(zips) == 1:
        sha, props, icon, webui, _ = inspect(zips[0])
        return [(zips[0], sha, props, icon, webui)]
    found = []
    for a in zips:
        if NOT_A_MODULE.search(a["name"]):
            print("  skip (name)", a["name"])
            continue
        sha, props, icon, webui, valid = inspect(a)
        if valid is False:
            print("  skip (no module.prop)", a["name"])
            continue
        found.append((a, sha, props, icon, webui))
    return found


def first_candidate(zips):
    zips = zips[:MAX_ASSETS]
    if len(zips) == 1:
        return zips[0]
    return next((a for a in zips if not NOT_A_MODULE.search(a["name"])), None)


def reusable(old, zips):
    if not old or "webui" not in old or not old.get("versions"):
        return None
    saved = old["versions"][0]
    cand = first_candidate(zips)
    if not cand:
        return None
    digest = (cand.get("digest") or "")[7:]
    if digest and saved.get("zipUrl") == cand["browser_download_url"] and saved.get("sha256") == digest:
        known = {(x.get("zipUrl"), x.get("size")) for x in saved.get("assets", [])}
        others = [a for a in zips[:MAX_ASSETS] if not NOT_A_MODULE.search(a["name"])]
        if all((a["browser_download_url"], a.get("size", 0)) in known for a in others):
            return cand, saved
    return None


def icon_key(repo):
    return repo.replace("/", "__")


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


def prune_icons(entries):
    if not os.path.isdir(ICON_DIR):
        return
    keep = {icon_key(repo) for repo, category in entries}
    prefixes = tuple(icon_key(repo) + "__" for repo, category in entries)
    for old in os.listdir(ICON_DIR):
        stem = os.path.splitext(old)[0]
        if stem not in keep and not stem.startswith(prefixes):
            os.remove(os.path.join(ICON_DIR, old))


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


def to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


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


NUMBER = re.compile(r"^\s*\d+[.)]\s+")


def ensure_files():
    os.makedirs(ICON_DIR, exist_ok=True)
    if not os.path.isfile("repos.txt"):
        open("repos.txt", "w", encoding="utf-8").close()
    if not os.path.isfile("modules.json"):
        with open("modules.json", "w", encoding="utf-8") as f:
            json.dump({"name": STORE_NAME, "modules": []}, f, indent=2, ensure_ascii=False)
            f.write("\n")


def read_entries():
    entries = []
    with open("repos.txt", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            repo, _, category = NUMBER.sub("", line).partition("|")
            repo = clean(repo)
            if repo:
                entries.append((repo, category.strip()))
    return entries


def sort_entries(entries):
    unique = {}
    for repo, category in entries:
        old = unique.get(repo.lower())
        unique[repo.lower()] = (old[0] if old else repo, category or (old[1] if old else ""))
    owner_name = lambda e: (e[0].split("/")[1].lower(), e[0].split("/")[0].lower())
    return sorted(unique.values(), key=owner_name)


def write_entries(entries):
    entries = sort_entries(entries)
    lines = [f"{i}. {repo}" + (f" | {category}" if category else "") for i, (repo, category) in enumerate(entries, 1)]
    with open("repos.txt", "w", encoding="utf-8") as f:
        f.write("\n\n".join(lines) + ("\n" if lines else ""))
    return entries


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


def build_module(repo, category, old=None, info=None, releases=None):
    owner, name = repo.split("/")
    info = info or get_json(f"{API}/repos/{repo}")
    releases = releases or get_json(f"{API}/repos/{repo}/releases?per_page=10")
    versions = []
    first_props = {}
    first_icon = None
    first_webui = None
    reused = False
    for rel in releases:
        if rel.get("draft"):
            continue
        zips = [a for a in rel.get("assets", []) if a["name"].lower().endswith(".zip")]
        if not zips:
            continue
        hit = reusable(old, zips)
        if hit:
            asset, saved = hit
            sha256 = saved["sha256"]
            props = {
                "id": old.get("id"),
                "name": old.get("name"),
                "author": old.get("author"),
                "description": old.get("description"),
                "version": saved.get("version"),
                "versionCode": saved.get("versionCode"),
            }
            zip_icon = None
            zip_webui = old["webui"]
            picked = [(asset, sha256, props, None, zip_webui)]
            reused = True
        else:
            picked = select_module_zips(zips)
            if not picked:
                continue
            asset, sha256, props, zip_icon, zip_webui = picked[0]
        tag = rel["tag_name"]
        if not versions:
            first_props = props
            first_icon = zip_icon
            first_webui = zip_webui
        assets = saved["assets"] if hit else [
            {
                "name": a["name"],
                "zipUrl": a["browser_download_url"],
                "size": a.get("size", 0),
                "sha256": a_sha,
            }
            for a, a_sha, _, _, _ in picked
        ]
        versions.append({
            "version": props.get("version") or tag,
            "prerelease": bool(rel.get("prerelease")),
            "versionCode": to_int(props.get("versionCode")),
            "zipUrl": asset["browser_download_url"],
            "changelog": changelog(rel),
            "changelogUrl": rel.get("html_url", ""),
            "size": asset.get("size", 0),
            "sha256": sha256,
            "timestamp": 0,
            "assets": assets,
        })
        published = rel.get("published_at") or ""
        if published:
            versions[-1]["timestamp"] = int(datetime.strptime(published, "%Y-%m-%dT%H:%M:%SZ").timestamp() * 1000)
        break
    if not versions:
        raise RuntimeError("no release with a module .zip asset")
    if first_webui is None and versions[0]["size"] <= MAX_HASH_BYTES:
        raise RuntimeError("could not read the release zip")
    icon_url = ""
    declared = first_props.get("icon", "").strip()
    if reused:
        icon_url = old.get("icon", "")
    elif first_icon:
        icon_url = save_icon(repo, first_icon)
    else:
        drop_icon(repo)
        if declared.lower().startswith("http"):
            icon_url = declared
        else:
            found = next((n for n in ICON_NAMES if exists(f"{RAW}/{repo}/HEAD/{n}")), None)
            if found:
                icon_url = f"{RAW}/{repo}/HEAD/{found}"
    licence = info.get("license") or {}
    spdx = licence.get("spdx_id") or ""
    module = {
        "id": first_props.get("id") or name,
        "name": first_props.get("name") or name,
        "author": first_props.get("author") or owner,
        "description": first_props.get("description") or info.get("description") or "",
        "icon": icon_url,
        "homepage": info.get("html_url", ""),
        "license": "" if spdx == "NOASSERTION" else spdx,
        "category": category,
        "stars": info.get("stargazers_count", 0),
        "repo": repo,
        "versions": versions,
    }
    if first_webui is not None:
        module["webui"] = first_webui
    return module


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
    text = "\n".join(lines)
    print(text)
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


def listed(label, items, limit=10):
    if not items:
        return []
    lines = [f"{label}: {len(items)}"]
    lines += ["    " + item for item in items[:limit]]
    if len(items) > limit:
        lines.append(f"    and {len(items) - limit} more")
    return lines


def report_usage(start):
    end = rate_limit()
    lines = []
    if start and end:
        lines += [f"API calls used this run: {start['remaining'] - end['remaining']}", f"API calls left: {end['remaining']} of {end['limit']}"]
    total = STATS["fast_bytes"] + STATS["full_bytes"]
    lines.append(f"Total downloaded: {fmt_size(total)}")
    lines.append(f"Fast read: {STATS['fast_ok']} zips, {fmt_size(STATS['fast_bytes'])}")
    lines.append(f"Full download: {STATS['full_ok']} zips, {fmt_size(STATS['full_bytes'])}")
    lines += listed("Fast read failed (fell back to full download)", STATS["fast_failed"])
    lines += listed("Full download failed", STATS["full_failed"])
    lines += listed("Full download, no digest from GitHub", STATS["no_digest"])
    lines += listed(f"Skipped, over {fmt_size(MAX_HASH_BYTES)}", STATS["too_large"])
    report(lines)


def latest(module):
    versions = module.get("versions") or [{}]
    return versions[0]


DETAIL_FIELDS = (
    ("id", "id"),
    ("name", "name"),
    ("author", "author"),
    ("description", "description"),
    ("homepage", "homepage"),
    ("license", "license"),
    ("category", "category"),
)
SUBJECT_LIMIT = 72
GROUP_LIMIT = 8
TINY = {"Added": "add", "Updated": "upd", "Removed": "rm", "Stars": "stars", "Icons": "icons", "Edited": "edit", "Store": "store", "Failed": "fail"}


def plural(n, word):
    return f"{n} {word}{'s' if n != 1 else ''}"


def capped(items):
    if len(items) <= GROUP_LIMIT:
        return items
    return items[:GROUP_LIMIT] + [f"and {len(items) - GROUP_LIMIT} more"]


def one_line(text, limit=60):
    line = (str(text).strip().splitlines() or [""])[0]
    return line if len(line) <= limit else line[: limit - 1] + "\u2026"


def build_message(previous, modules, old_store="", new_store="", failed=()):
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
        keys = ("version", "versionCode", "zipUrl")
        if any(old.get(k) != new.get(k) for k in keys):
            if old.get("version") != new.get("version"):
                updated.append(f"{m['name']}: {old.get('version', '')} \u2192 {new.get('version', '')}")
            else:
                updated.append(f"{m['name']}: {new.get('version', '')}")
        elif any(old.get(k) != new.get(k) for k in ("sha256", "size", "assets")):
            updated.append(f"{m['name']}: {new.get('version', '')} (files changed)")
        labels = []
        for key, label in DETAIL_FIELDS:
            if old_module.get(key) != m.get(key):
                if key == "name":
                    label = f"name ({old_module.get('name', '')} \u2192 {m.get('name', '')})"
                labels.append(label)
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
        (plural(len(added), "Module") + " Added", "Added", "Added", added),
        (plural(len(updated), "Module") + " Updated", "Updated", "Updated", updated),
        (plural(len(removed), "Module") + " Removed", "Removed", "Removed", removed),
        (plural(len(stars), "Star Count") + " Changed", "Stars", "Stars", stars),
        (plural(len(icons), "Icon") + " Changed", "Icons", "Icons", icons),
        (plural(len(edited), "Module") + " Edited", "Edited", "Edited", edited),
        ("Store Renamed", "Store", "Store", store),
        (plural(len(fails), "Build") + " Failed", "Failed", "Failed", fails),
    ]
    groups = [g for g in groups if g[3]]
    if not groups:
        return "Refresh store data"
    subject = ", ".join(g[0] for g in groups)
    if len(subject) > SUBJECT_LIMIT:
        subject = ", ".join(f"{len(g[3])} {g[1]}" for g in groups)
    if len(subject) > SUBJECT_LIMIT:
        subject = ", ".join(TINY[g[1]] if g[1] == "Store" else f"{len(g[3])} {TINY[g[1]]}" for g in groups)
    if len(groups) == 1:
        body = "\n".join(capped(groups[0][3]))
    else:
        body = "\n\n".join(g[2] + "\n" + "\n".join("- " + i for i in capped(g[3])) for g in groups)
    return subject + "\n\n" + body


ARM64 = re.compile(r"arm64|aarch64", re.I)


def module_key(module):
    repo = module.get("repo", "")
    if module.get("split"):
        return f"{repo}__{module.get('id', '')}"
    return repo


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


def split_module(repo, owner, name, info, category, rel, group):
    asset, sha256, props, icon, webui = lead_item(group)
    module_id = props.get("id") or name
    key = f"{repo}__{module_id}"
    if webui is None and asset.get("size", 0) <= MAX_HASH_BYTES:
        raise RuntimeError("could not read the release zip")
    version = {
        "version": props.get("version") or rel["tag_name"],
        "prerelease": bool(rel.get("prerelease")),
        "versionCode": to_int(props.get("versionCode")),
        "zipUrl": asset["browser_download_url"],
        "changelog": changelog(rel),
        "changelogUrl": rel.get("html_url", ""),
        "size": asset.get("size", 0),
        "sha256": sha256,
        "timestamp": 0,
        "assets": [
            {
                "name": a["name"],
                "zipUrl": a["browser_download_url"],
                "size": a.get("size", 0),
                "sha256": s,
            }
            for a, s, p, i, w in group
        ],
    }
    published = rel.get("published_at") or ""
    if published:
        version["timestamp"] = int(datetime.strptime(published, "%Y-%m-%dT%H:%M:%SZ").timestamp() * 1000)
    declared = props.get("icon", "").strip()
    icon_url = ""
    if icon:
        icon_url = save_icon(key, icon)
    else:
        drop_icon(key)
        if declared.lower().startswith("http"):
            icon_url = declared
        else:
            found = next((n for n in ICON_NAMES if exists(f"{RAW}/{repo}/HEAD/{n}")), None)
            if found:
                icon_url = f"{RAW}/{repo}/HEAD/{found}"
    licence = info.get("license") or {}
    spdx = licence.get("spdx_id") or ""
    module = {
        "id": module_id,
        "name": props.get("name") or name,
        "author": props.get("author") or owner,
        "description": props.get("description") or info.get("description") or "",
        "icon": icon_url,
        "homepage": info.get("html_url", ""),
        "license": "" if spdx == "NOASSERTION" else spdx,
        "category": category,
        "stars": info.get("stargazers_count", 0),
        "repo": repo,
        "split": True,
        "versions": [version],
    }
    if webui is not None:
        module["webui"] = webui
    return module


def reusable_split(olds, zips):
    if len(olds) < 2 or not all(o.get("split") and "webui" in o and o.get("versions") for o in olds):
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
        digest = (a.get("digest") or "")[7:]
        if not digest:
            return False
        current.add((a["browser_download_url"], a.get("size", 0), digest))
    return bool(current) and current == saved


def refresh_split(olds, rel, info, category):
    spdx = (info.get("license") or {}).get("spdx_id") or ""
    published = rel.get("published_at") or ""
    out = []
    for old in olds:
        module = dict(old)
        module["homepage"] = info.get("html_url", "")
        module["license"] = "" if spdx == "NOASSERTION" else spdx
        module["category"] = category
        module["stars"] = info.get("stargazers_count", 0)
        version = dict(module["versions"][0])
        version["prerelease"] = bool(rel.get("prerelease"))
        version["changelog"] = changelog(rel)
        version["changelogUrl"] = rel.get("html_url", "")
        if published:
            version["timestamp"] = int(datetime.strptime(published, "%Y-%m-%dT%H:%M:%SZ").timestamp() * 1000)
        module["versions"] = [version]
        out.append(module)
    return out


def build_split(repo, category, info, releases, olds=()):
    owner, name = repo.split("/")
    chosen = None
    picked = []
    for rel in releases:
        if rel.get("draft"):
            continue
        zips = [a for a in rel.get("assets", []) if a["name"].lower().endswith(".zip")]
        if not zips:
            continue
        if len(zips) < 2:
            return None
        if olds and len(olds) == 1 and not olds[0].get("split") and reusable(olds[0], zips):
            return None
        if reusable_split(olds, zips):
            return refresh_split(olds, rel, info, category)
        picked = select_module_zips(zips)
        if picked:
            chosen = rel
            break
    if chosen is None:
        return None
    groups = group_picked(picked)
    if len(groups) < 2:
        return None
    drop_icon(repo)
    return [split_module(repo, owner, name, info, category, chosen, group) for group in groups]


def build_repo(repo, category, olds):
    info = get_json(f"{API}/repos/{repo}")
    releases = get_json(f"{API}/repos/{repo}/releases?per_page=10")
    built = build_split(repo, category, info, releases, olds)
    if built:
        return built
    old = olds[0] if len(olds) == 1 and not olds[0].get("split") else None
    return [build_module(repo, category, old, info, releases)]


def main():
    ensure_files()
    args = sys.argv[1:]
    if not github_reachable():
        report(["GitHub is unreachable, skipped this run"])
        sys.exit(1 if args[:1] == ["--add"] and len(args) > 1 and args[1].strip() else 0)
    if args[:1] == ["--add"] and len(args) > 1 and args[1].strip():
        add_entries(args[1])

    previous = {}
    previous_by_repo = {}
    old_store = ""
    if os.path.isfile("modules.json"):
        with open("modules.json", encoding="utf-8") as f:
            data = json.load(f)
            old_store = data.get("name", "")
            for m in data.get("modules", []):
                previous[module_key(m)] = m
                previous_by_repo.setdefault(m.get("repo", ""), []).append(m)

    start = report_limits()
    entries = write_entries(read_entries())
    prune_icons(entries)
    modules = []
    failed = []
    for index, (repo, category) in enumerate(entries):
        if index:
            time.sleep(1 + random.uniform(0, 3))
        position = f"[{index + 1}/{len(entries)}]"
        try:
            built = build_repo(repo, category, previous_by_repo.get(repo, []))
            modules.extend(built)
            for module in built:
                key = module_key(module)
                old_module = previous.get(key)
                new_version = latest(module).get("version", "")
                if old_module is None:
                    status = "new"
                elif latest(old_module).get("version") != new_version:
                    status = f"updated from {latest(old_module).get('version', '')}"
                else:
                    changed = [k for k in sorted(set(module) | set(old_module)) if k != "versions" and module.get(k) != old_module.get(k)]
                    if module.get("versions") != old_module.get("versions"):
                        changed.append("release")
                    status = "changed: " + ", ".join(changed) if changed else "unchanged"
                print(f"{position} ok {key} {new_version} ({status})")
        except Exception as e:
            print(f"{position} failed {repo}: {e}")
            failed.append((repo, e))
            modules.extend(previous_by_repo.get(repo, []))

    modules.sort(key=lambda m: m["name"].lower())
    with open("modules.json", "w", encoding="utf-8") as f:
        json.dump({"name": STORE_NAME, "modules": modules}, f, indent=2, ensure_ascii=False)
        f.write("\n")

    report_usage(start)
    message_file = os.environ.get("COMMIT_MSG_FILE")
    if message_file:
        with open(message_file, "w", encoding="utf-8") as f:
            f.write(build_message(previous, modules, old_store, STORE_NAME, failed) + "\n")


main()
