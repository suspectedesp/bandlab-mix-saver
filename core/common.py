import hashlib
import html
import json
import math
import os
import re
from pathlib import Path


FOLDER = Path(__file__).resolve().parent.parent
OUTPUT = FOLDER / "output"
GENERATED = ("browser-profile", "projects", "presets", "mixdowns", "sync-state.json", "overview.html")
SITE = "https://www.bandlab.com"
API = SITE + "/api/v1.3"
MIXDOWN_HOST = "static.bandlab.com"
DEFAULT_COUNT = 10
PAUSE_MS = 3000
BREAK_EVERY = 50
BREAK_MS = 60_000


NOTE_VALUES = {
    "wholeNote": "1/1", "halfNote": "1/2", "quarterNote": "1/4",
    "eighthNote": "1/8", "sixteenthNote": "1/16",
}


def esc(value):
    return html.escape(str(value), quote=True)


def fmt(x):
    if isinstance(x, bool):
        return "on" if x else "off"
    if isinstance(x, (int, float)):
        text = f"{x:.3f}".rstrip("0").rstrip(".")
        return "0" if text == "-0" else text
    if isinstance(x, list):
        return ", ".join(fmt(item) for item in x)
    return NOTE_VALUES.get(x, x) if isinstance(x, str) else str(x)


def to_db(v):
    if v is None:
        return "?"
    if v <= 0:
        return "silent"
    value = round(20 * math.log10(v), 1) + 0.0
    return f"{value:+.1f} dB" if value else "0.0 dB"


def fmt_pan(p):
    if p is None:
        return "?"
    percent = round(abs(p) * 100)
    if percent == 0:
        return "Center"
    return f"{percent}% {'left' if p < 0 else 'right'}"


def timestamp(item):
    return item.get("modifiedOn") or item.get("createdOn") or ""


def safe_name(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", str(name)).strip(" .")[:60] or "Untitled"


def short_hash(content):
    text = json.dumps(content, sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def read_json(file):
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(target, data):
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, target)


def valid_id(value):
    return bool(re.fullmatch(r"[A-Za-z0-9-]{1,64}", str(value or "")))


def iter_revisions(data):
    if isinstance(data, list):
        for entry in data:
            yield from iter_revisions(entry)
    elif isinstance(data, dict):
        if isinstance(data.get("tracks"), list) and isinstance(data.get("song"), dict):
            yield data
        elif isinstance(data.get("data"), list):
            yield from iter_revisions(data["data"])


def move(old, new):
    if not new.exists():
        new.parent.mkdir(parents=True, exist_ok=True)
        old.rename(new)
    elif old.is_dir() and new.is_dir() and old.name != "browser-profile":
        for child in list(old.iterdir()):
            move(child, new / child.name)
        if not any(old.iterdir()):
            old.rmdir()
    else:
        print(f"Not moved, already in output: {old.relative_to(FOLDER)}")


def move_to_output():
    for name in GENERATED:
        if (FOLDER / name).exists():
            move(FOLDER / name, OUTPUT / name)


def load_revisions():
    latest = {}
    for file in sorted(FOLDER.glob("*.json")) + sorted((OUTPUT / "projects").glob("*.json")):
        if file.name == "categories.json":
            continue
        try:
            found = list(iter_revisions(json.loads(file.read_text(encoding="utf-8-sig"))))
        except (OSError, ValueError) as error:
            print(f"Skipped {file.name}: {error}")
            continue
        for rev in found:
            key = rev["song"].get("id") or rev.get("id") or file.name
            if key not in latest or timestamp(rev) >= timestamp(latest[key]):
                latest[key] = rev
    return sorted(latest.values(), key=timestamp, reverse=True)


def is_chain(effects):
    return (isinstance(effects, list) and bool(effects)
            and all(isinstance(fx, dict) and fx.get("slug") for fx in effects))
