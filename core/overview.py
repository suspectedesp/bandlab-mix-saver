import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlparse

from .backup import backup_html
from .common import FOLDER, MIXDOWN_HOST, OUTPUT, esc, fmt, load_revisions, timestamp, to_db
from .effects import track_html
from .loudness import SILENCE, loudness_text, measure_all
from .presets import collect_from_projects, presets_html
from .stats import stats_html


# A category is a list of words to find in the project name, or a rule with any of
# "name" (words), "bpm" ([from, to]) and "key" (keys). All parts of a rule must match.
STARTER_CATEGORIES = {
    "Beats": ["beat", "instrumental"],
    "Ideas": ["idea", "demo", "test"],
}


def load_categories():
    target = FOLDER / "categories.json"
    if not target.exists():
        target.write_text(json.dumps(STARTER_CATEGORIES, indent=2), encoding="utf-8")
    try:
        rules = json.loads(target.read_text(encoding="utf-8-sig"))
        if not isinstance(rules, dict):
            raise ValueError("it must be a list of names with rules, inside { }")
    except (OSError, ValueError) as error:
        print(f"categories.json ignored: {error}")
        return {}
    return rules


def as_list(value):
    return value if isinstance(value, list) else [value]


def matches_rule(rule, name, bpm, key):
    if not isinstance(rule, dict):
        rule = {"name": rule}
    checks = []
    if "name" in rule:
        checks.append(any(str(w).lower() in name.lower() for w in as_list(rule["name"]) if w))
    if "bpm" in rule:
        limits = rule["bpm"]
        checks.append(isinstance(bpm, (int, float)) and isinstance(limits, list) and len(limits) == 2
                      and all(isinstance(v, (int, float)) for v in limits)
                      and limits[0] <= bpm <= limits[1])
    if "key" in rule:
        checks.append(str(key).lower() in [str(k).lower() for k in as_list(rule["key"])])
    return bool(checks) and all(checks)


def mixdown_info(rev):
    info = rev.get("mixdown") or {}
    url = info.get("file") or ""
    parsed = urlparse(url)
    if (info.get("status") not in (None, "Ready") or parsed.scheme != "https"
            or parsed.hostname != MIXDOWN_HOST):
        return None
    suffix = Path(parsed.path).suffix.lower()
    if suffix not in (".m4a", ".mp3", ".wav"):
        suffix = ".m4a"
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", rev["song"].get("name") or "Untitled").strip(" .")[:80]
    tag = "[" + re.sub(r"[^A-Za-z0-9]", "", str(info.get("id") or ""))[:8] + "]"
    return url, tag, OUTPUT / "mixdowns" / f"{name or 'Untitled'} {tag}{suffix}"


def local_mixdown(rev):
    found = mixdown_info(rev)
    if not found:
        return None
    _, tag, target = found
    if not target.parent.is_dir():
        return None
    return next((f for f in target.parent.iterdir() if f.stem.endswith(tag) and f.suffix != ".part"), None)


def mixdown_pending(file):
    try:
        info = json.loads(file.read_text(encoding="utf-8")).get("mixdown")
    except (OSError, ValueError):
        return True
    return bool(info) and info.get("status") != "Ready"


def saved_time(rev):
    try:
        return datetime.fromisoformat(timestamp(rev).replace("Z", "+00:00")).astimezone()
    except ValueError:
        return None


def project_info(rev):
    metronome = rev.get("metronome") or {}
    mastering = rev.get("mastering")
    if isinstance(mastering, dict):
        mastering = mastering.get("preset")
    info = [f"{metronome.get('bpm', '?')} BPM", rev.get("key") or "Key ?",
            f"Master {to_db(rev.get('volume'))}", f"Mastering: {mastering or 'none'}"]
    saved = saved_time(rev)
    if saved:
        info.append(f"Saved {saved:%Y-%m-%d %H:%M}")
    return info


def peak_html(peak):
    """True peak of a mixdown, highlighted when it is close to or above 0 dBTP."""
    if peak is None or peak <= SILENCE:
        return ""
    text = f"{peak:.1f} dBTP"
    if peak >= 0:
        return f'<em class="clip">{text} · clipping risk</em>'
    if peak > -1:
        return f'<em class="near">{text} · near clipping</em>'
    return text


def project_html(rev, rules, audio, measured):
    name = rev["song"].get("name") or "Untitled"
    metronome = rev.get("metronome") or {}
    lufs, peak = measured or (None, None)
    loudness = "not available" if lufs is None else loudness_text(lufs)
    true_peak = peak_html(peak)
    line = " · ".join(esc(i) for i in project_info(rev) + [f"Loudness: {loudness}"])
    short_loudness = "" if lufs is None else f" · {loudness}"
    if true_peak:
        line += f" · True peak: {true_peak}"
        short_loudness += f" · {true_peak}"
    player = ""
    if audio:
        player = f'<audio controls preload="none" src="mixdowns/{quote(audio.name)}"></audio>'
    elif (rev.get("mixdown") or {}).get("file", "").startswith("https://"):
        line += (f' · <a href="{esc(rev["mixdown"]["file"])}" target="_blank" '
                 f'rel="noreferrer">Play mixdown online</a>')
    buses = "".join(
        f"<p class='muted'>Bus {esc(a.get('id'))}: {esc(a.get('preset'))}, "
        f"return {esc(fmt(a.get('returnLevel')))}</p>" for a in rev.get("auxChannels") or [])
    tracks = "".join(track_html(t) for t in sorted(rev["tracks"], key=lambda t: t.get("order", 0)))
    bpm, key = metronome.get("bpm"), rev.get("key") or ""
    categories = [c for c, rule in rules.items() if matches_rule(rule, name, bpm, key)]
    tags = "".join(f"<em>{esc(c)}</em>" for c in categories)
    return (f'<details class="project song" data-name="{esc(name.lower())}" '
            f'data-bpm="{esc(bpm if isinstance(bpm, (int, float)) else "")}" data-key="{esc(key)}" '
            f'data-categories="{esc(json.dumps(categories))}">'
            f'<summary><strong>{esc(name)}</strong><span class="muted">'
            f'{esc(metronome.get("bpm", "?"))} BPM · {esc(rev.get("key") or "?")} · '
            f'{len(rev["tracks"])} tracks{short_loudness}</span>{tags}</summary>'
            f'<p>{line}</p>{player}{buses}{tracks}</details>')


def render_page(**parts):
    page = Path(__file__).with_name("page.html").read_text(encoding="utf-8")
    for key, value in parts.items():
        page = page.replace(f"@@{key}@@", value)
    return page


def build_overview(progress=None):
    revisions = load_revisions()
    collect_from_projects(revisions)
    rules = load_categories()
    audio = [local_mixdown(r) for r in revisions]
    loudness = measure_all([a for a in audio if a], progress)
    measured = [loudness.get(a.name) if a else None for a in audio]
    projects = "".join(project_html(r, rules, a, m)
                       for r, a, m in zip(revisions, audio, measured))
    stats = stats_html(revisions, measured, [saved_time(r) for r in revisions])
    backup = backup_html(revisions, audio, [bool(mixdown_info(r)) for r in revisions])
    page = render_page(COUNT=str(len(revisions)), PRESETS=presets_html(), PROJECTS=projects, BACKUP=backup,
                       STATS=stats)
    OUTPUT.mkdir(exist_ok=True)
    target = OUTPUT / "overview.html"
    target.write_text(page, encoding="utf-8")
    return target