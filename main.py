"""
Setup:  look at install_req.bat
Commands:
        python bandlab_mix_viewer.py             ask how many projects to download
        python bandlab_mix_viewer.py --count 100 download the 100 latest without asking
        python bandlab_mix_viewer.py --all       download all projects without asking
        python bandlab_mix_viewer.py --passive   only save projects you open
        python bandlab_mix_viewer.py --offline   only rebuild the overview from saved files
Presets:
        presets/mine       your BandLab presets: open "My Presets" in the Studio to save them
        presets/chains     effect chains found in your saved projects
        presets/mastering  mastering settings found in your saved projects
Categories:
        categories.json    your own categories, edit it and run --offline
"""
import argparse
import hashlib
import html
import json
import math
import os
import re
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import ttk
from urllib.parse import quote, urlparse

FOLDER = Path(__file__).resolve().parent
SITE = "https://www.bandlab.com"
API = SITE + "/api/v1.3"
MIXDOWN_HOST = "static.bandlab.com"
DEFAULT_COUNT = 10
PAUSE_MS = 3000
BREAK_EVERY = 50
BREAK_MS = 60_000
# A category is a list of words to find in the project name, or a rule with any of
# "name" (words), "bpm" ([from, to]) and "key" (keys). All parts of a rule must match.
STARTER_CATEGORIES = {
    "Beats": ["beat", "instrumental"],
    "Ideas": ["idea", "demo", "test"],
}

EFFECT_NAMES = {
    "tremolo": "Tremolo",
    "bossVB2": "Boss VB-2 Vibrato",
    "tapeSimulator": "Tape Simulator",
    "overdrive": "Overdrive",
    "ddelayPlus2": "Delay",
    "filter": "Filter",
    "bossGE7": "Boss GE-7 Equalizer",
    "chorus": "Chorus",
    "univerb": "Reverb",
    "multiShifter": "Multi Shifter",
    "autoPan": "Auto Pan",
    "compressor": "Compressor",
    "expGate": "Noise Gate",
    "deEsser": "De-Esser",
    "threeBandEq": "3-Band EQ",
}
NOTE_VALUES = {
    "wholeNote": "1/1", "halfNote": "1/2", "quarterNote": "1/4",
    "eighthNote": "1/8", "sixteenthNote": "1/16",
}


AUTOPITCH_CATEGORIES = {
    "Essentials": ("Classic", "Duet", "Big Harmony", "Natural", "Third", "Chip"),
    "Hip Hop": ("Modern Rap", "Stone", "Yummy", "Play Card", "Ocean", "Telephone"),
    "Hyperpop": ("Simulacrum", "Ultrashift", "Hyper", "Bitz", "Amped", "AppleX"),
    "Sci-Fi": ("Robot", "Futurescape", "Krafty", "Gorgon", "Halo", "Drone"),
}


def simplify(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


AUTOPITCH_EFFECTS = {simplify(effect): (effect, category)
                     for category, effects in AUTOPITCH_CATEGORIES.items() for effect in effects}


MASTERING_NAMES = {
    "cdMaster": "Universal", "tapeMaster": "Tape", "naturalMastering": "Natural",
    "punchMastering": "Punch", "enhanceClarity": "Clarity", "bassBoostMastering": "Fire",
    "spatialMastering": "Spatial", "cinematicMastering": "Cinematic",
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


def iter_revisions(data):
    if isinstance(data, list):
        for entry in data:
            yield from iter_revisions(entry)
    elif isinstance(data, dict):
        if isinstance(data.get("tracks"), list) and isinstance(data.get("song"), dict):
            yield data
        elif isinstance(data.get("data"), list):
            yield from iter_revisions(data["data"])


def load_revisions():
    latest = {}
    for file in sorted(FOLDER.glob("*.json")) + sorted((FOLDER / "projects").glob("*.json")):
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


def active_automation(automation):
    if not isinstance(automation, dict):
        return []
    return [name for name, points in automation.items() if name != "id" and points]


def autopitch_html(pitch):
    if not pitch:
        return ""
    slug = pitch.get("slug") or "?"
    effect, category = AUTOPITCH_EFFECTS.get(simplify(slug), (slug, "unknown"))
    tonic = str(pitch.get("tonic") or "").removeprefix("tonic_").replace("Sharp", "#").replace("sharp", "#")
    scale = str(pitch.get("scale") or "").removeprefix("scale_").replace("_", " ")
    values = [("Effect", effect), ("Category", category), ("Key", f"{tonic} {scale}".strip() or "?")]
    response = pitch.get("responseTime")
    if isinstance(response, (int, float)) and 0 <= response <= 1:
        values.append(("Level", f"{round((1 - response) * 100)}%"))
    else:
        values.append(("Response time", fmt(response)))
    if isinstance(pitch.get("mix"), (int, float)):
        values.append(("Harmony mix", f"{round(pitch['mix'] * 100)}%"))
    badge = '<em class="warn">off</em>' if pitch.get("bypass") else "<em>on</em>"
    raw = "".join(f"<span>{esc(k)} <b>{esc(fmt(v))}</b></span>" for k, v in pitch.items())
    return (f'<div class="autopitch"><strong>AutoPitch</strong> {badge}<div class="values">'
            + "".join(f"<span><small>{esc(k)}</small><b>{esc(v)}</b></span>" for k, v in values)
            + f'</div><details><summary class="muted">Raw values</summary><div class="params">{raw}</div></details></div>')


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
    return url, tag, FOLDER / "mixdowns" / f"{name or 'Untitled'} {tag}{suffix}"


def local_mixdown(rev):
    found = mixdown_info(rev)
    if not found:
        return None
    _, tag, target = found
    if not target.parent.is_dir():
        return None
    return next((f for f in target.parent.iterdir() if f.stem.endswith(tag) and f.suffix != ".part"), None)


def effect_html(number, fx):
    slug = fx.get("slug", "?")
    params = dict(fx.get("params") or {})
    for selector, options in (("delayUnitSelection", ("delayTimeBeats", "delayTimeMsec")),
                              ("rateUnitSelection", ("rateBeats", "rateHz"))):
        selected = params.pop(selector, None)
        if selected in options:
            for option in options:
                if option != selected:
                    params.pop(option, None)

    body = ""
    if slug == "bossGE7":
        bands = [(100, "100"), (200, "200"), (400, "400"), (800, "800"),
                 (1600, "1.6k"), (3200, "3.2k"), (6400, "6.4k")]
        columns = ""
        for hz, label in bands:
            value = params.pop(f"gainAt{hz}Hz", 0)
            height = min(abs(value) / 15, 1) * 40
            top = 40 - height if value >= 0 else 40
            columns += (f'<div class="band"><div class="rail"><i style="top:{top:.1f}px;'
                        f'height:{max(height, 1):.1f}px"></i></div><b>{fmt(value)}</b>'
                        f'<small>{label}</small></div>')
        body = f'<div class="eq">{columns}</div>'
    body += '<div class="params">' + "".join(
        f"<span>{esc(k)} <b>{esc(fmt(v))}</b></span>" for k, v in params.items()) + "</div>"

    badges = ""
    if fx.get("bypass"):
        badges += '<em class="warn">bypassed</em>'
    automated = active_automation(fx.get("automation"))
    if automated:
        badges += f'<em>Automation: {esc(", ".join(automated))}</em>'
    return (f'<li class="{"bypass" if fx.get("bypass") else ""}"><div>'
            f'<strong>{number}. {esc(EFFECT_NAMES.get(slug, slug))}</strong> '
            f'<code>{esc(slug)}</code> {badges}</div>{body}</li>')


def pads_html(track):
    layers = (((track.get("samplerKit") or {}).get("kit") or {}).get("layers")) or []
    if not layers:
        return ""
    rows = "".join(
        f"<tr><td>{esc(l.get('pitch', '?'))}</td><td>{to_db(l.get('volume'))}</td>"
        f"<td>{fmt_pan(l.get('pan'))}</td><td>{esc(fmt(round(l.get('pitchShift', 0), 2)))}</td></tr>"
        for l in sorted(layers, key=lambda l: l.get("pitch", 0)))
    return (f"<details><summary>Drum pads ({len(layers)})</summary><table><tr><th>Note</th>"
            f"<th>Volume</th><th>Pan</th><th>Pitch (semitones)</th></tr>{rows}</table></details>")


def regions_html(track):
    regions = track.get("regions") or []
    changes = []
    for i, region in enumerate(regions, 1):
        parts = []
        for field, default, label in (("gain", 1, "Gain"), ("fadeIn", 0, "Fade in"),
                                      ("fadeOut", 0, "Fade out"), ("pitchShift", 0, "Pitch"),
                                      ("playbackRate", 1, "Speed")):
            value = region.get(field, default)
            if value is not None and abs(value - default) > 1e-6:
                parts.append(f"{label} {to_db(value) if field == 'gain' else fmt(value)}")
        if parts:
            changes.append(f"Clip {i}: {', '.join(parts)}")
    text = " · ".join([f"{len(regions)} clip(s)"] + changes)
    return f'<p class="muted">{esc(text)}</p>'


def track_html(track):
    badges = ""
    if track.get("isMuted"):
        badges += '<em class="warn">muted</em>'
    if track.get("isSolo"):
        badges += "<em>solo</em>"
    if track.get("isFrozen"):
        badges += "<em>frozen</em>"

    values = [("Volume", to_db(track.get("volume"))), ("Pan", fmt_pan(track.get("pan")))]
    for send in track.get("auxSends") or []:
        values.append((f"Send {send.get('id', '')}", fmt(send.get("sendLevel", 0))))
    if track.get("fxMix") not in (None, 1):
        values.append(("FX mix", fmt(track["fxMix"])))
    if track.get("soundbank"):
        values.append(("Instrument", track["soundbank"]))
    effects = track.get("effects") or []
    chain = ("<ol>" + "".join(effect_html(i, f) for i, f in enumerate(effects, 1)) + "</ol>"
             if effects else '<p class="muted">No effects</p>')
    automated = active_automation(track.get("automation"))
    automation = f'<p class="muted">Automation: {esc(", ".join(automated))}</p>' if automated else ""
    color = str(track.get("color") or "#888")
    if not (color.startswith("#") and color[1:].isalnum()):
        color = "#888"

    return (f'<section class="track" style="border-left-color:{color}">'
            f'<h3>{esc(track.get("name") or "Track")} {badges}</h3><div class="values">'
            + "".join(f"<span><small>{esc(k)}</small><b>{esc(v)}</b></span>" for k, v in values)
            + f"</div>{autopitch_html(track.get('autoPitch'))}{automation}{chain}{pads_html(track)}{regions_html(track)}</section>")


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


def project_html(rev, rules):
    name = rev["song"].get("name") or "Untitled"
    metronome = rev.get("metronome") or {}
    mastering = rev.get("mastering")
    if isinstance(mastering, dict):
        mastering = mastering.get("preset")
    info = [f"{metronome.get('bpm', '?')} BPM", rev.get("key") or "Key ?",
            f"Master {to_db(rev.get('volume'))}", f"Mastering: {mastering or 'none'}"]
    try:
        saved = datetime.fromisoformat(timestamp(rev).replace("Z", "+00:00")).astimezone()
        info.append(f"Saved {saved:%Y-%m-%d %H:%M}")
    except ValueError:
        pass
    line = " · ".join(esc(i) for i in info)
    audio = local_mixdown(rev)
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
            f'{len(rev["tracks"])} tracks</span>{tags}</summary><p>{line}</p>{player}{buses}{tracks}</details>')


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


def is_chain(effects):
    return (isinstance(effects, list) and bool(effects)
            and all(isinstance(fx, dict) and fx.get("slug") for fx in effects))


def remember(folder, name, key, entry, project):
    target = FOLDER / "presets" / folder / f"{safe_name(name)} [{short_hash(key)}].json"
    old = read_json(target)
    used_in = sorted(set(old.get("usedIn") or []) | {project})
    new = {"name": name, **entry, "usedIn": used_in}
    if new != old:
        write_json(target, new)


def collect_from_projects(revisions):
    for rev in revisions:
        project = rev["song"].get("name") or "Untitled"
        for track in rev["tracks"]:
            effects = track.get("effects")
            if not is_chain(effects):
                continue
            preset = (track.get("effectsData") or {}).get("displayName")
            if preset in (None, "", "None"):
                preset = f"Custom chain ({track.get('name') or 'Track'})"
            key = [[fx.get("slug"), bool(fx.get("bypass")), fx.get("params")] for fx in effects]
            remember("chains", preset, key, {"effects": effects}, project)

        mastering = rev.get("mastering")
        if isinstance(mastering, str):
            mastering = {"preset": mastering}
        if isinstance(mastering, dict) and mastering.get("preset"):
            settings = {k: v for k, v in mastering.items() if k != "id"}
            label = MASTERING_NAMES.get(settings["preset"], settings["preset"])
            remember("mastering", label, settings, {"settings": settings}, project)


def preset_card(entry):
    name = str(entry.get("name") or "Untitled")
    used_in = entry.get("usedIn") or []
    body = ""
    if used_in:
        body += f'<p class="muted">Used in: {esc(", ".join(used_in))}</p>'
    if is_chain(entry.get("effects")):
        body += "<ol>" + "".join(effect_html(i, f) for i, f in enumerate(entry["effects"], 1)) + "</ol>"
        summary = f"{len(entry['effects'])} effect(s)"
    else:
        settings = entry.get("settings") or {}
        body += '<div class="params">' + "".join(
            f"<span>{esc(k)} <b>{esc(fmt(v))}</b></span>" for k, v in settings.items()) + "</div>"
        intensity = settings.get("intensity")
        summary = f"intensity {fmt(intensity)}" if intensity is not None else "mastering"
        if settings.get("bypass"):
            summary += " · off"
    return (f'<details class="project" data-name="{esc(name.lower())}">'
            f'<summary><strong>{esc(name)}</strong><span class="muted">{esc(summary)}</span>'
            f'</summary>{body}</details>')


def presets_html():
    sections = ""
    for folder, title in (("mine", "My BandLab presets"),
                          ("chains", "Effect chains from projects"),
                          ("mastering", "Mastering settings from projects")):
        entries = [read_json(f) for f in sorted((FOLDER / "presets" / folder).glob("*.json"))]
        cards = "".join(preset_card(e) for e in entries if e)
        if cards:
            sections += f"<h2>{title}</h2>{cards}"
    return sections


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>My BandLab Mixes</title>
<style>
body{font:15px/1.45 system-ui,sans-serif;background:#141416;color:#eee;max-width:860px;margin:auto;padding:16px}
input,select{width:100%;box-sizing:border-box;padding:10px;border-radius:8px;border:1px solid #444;background:#1f1f23;color:#eee;font:inherit}
.filters{display:flex;flex-wrap:wrap;gap:8px}.filters>*{flex:1 1 140px;width:auto}
.project{margin:12px 0;background:#1c1c20;border-radius:10px;padding:10px 14px}
summary{cursor:pointer}.project>summary span{margin-left:10px}
.track{border-left:5px solid;background:#242429;border-radius:6px;padding:8px 14px;margin:12px 0}
h3{margin:4px 0 8px}.muted{color:#999;font-size:13px}a{color:#8ab4ff}
.values,.params{display:flex;flex-wrap:wrap;gap:6px 18px}
.values small{display:block;color:#999}
ol{list-style:none;padding:0}li{border-top:1px solid #38383f;padding:8px 0}
li.bypass{opacity:.5}
code{color:#777;font-size:12px}
em{font-style:normal;font-size:12px;background:#3a3a42;border-radius:4px;padding:1px 6px;margin-left:4px}
em.warn{background:#6b2b2b}
.params span{color:#aaa;font-size:13px}.params b{color:#eee}
.eq{display:flex;gap:6px;margin:6px 0}
.band{width:38px;text-align:center;font-size:12px}
.band small{display:block;color:#999}
.rail{position:relative;height:80px;background:linear-gradient(#0000 39px,#666 39px,#666 40px,#0000 40px),#1a1a1e;border-radius:4px}
.rail i{position:absolute;left:12px;width:14px;background:#e4bf39;display:block}
audio{width:100%}
.autopitch{border-top:1px solid #38383f;padding:8px 0;margin-top:8px}
table{border-collapse:collapse;font-size:13px}td,th{padding:3px 12px 3px 0;text-align:left}
</style></head><body>
<h1>My BandLab Mixes</h1>
<input id="search" type="search" placeholder="Search projects and presets by name …">
<p class="muted" id="count">@@COUNT@@ project(s)</p>
@@PRESETS@@
<h2>Projects</h2>
<div class="filters">
<input id="min" type="number" min="0" placeholder="BPM from" aria-label="Lowest BPM">
<input id="max" type="number" min="0" placeholder="BPM to" aria-label="Highest BPM">
<select id="key" aria-label="Key"><option value="">All keys</option></select>
<select id="category" aria-label="Category"><option value="">All categories</option></select>
</div>
@@PROJECTS@@
<script>
var search = document.getElementById('search');
var min = document.getElementById('min');
var max = document.getElementById('max');
var keys = document.getElementById('key');
var category = document.getElementById('category');
var songs = Array.from(document.querySelectorAll('.song'));
function fill(select, values) {
  Array.from(new Set(values.filter(Boolean))).sort().forEach(function (v) {
    select.add(new Option(v, v));
  });
  select.hidden = select.options.length === 1;
}
fill(keys, songs.map(function (p) { return p.dataset.key; }));
fill(category, songs.flatMap(function (p) { return JSON.parse(p.dataset.categories); }));
function update() {
  var q = search.value.toLowerCase();
  var shown = 0;
  document.querySelectorAll('.project').forEach(function (p) {
    var ok = p.dataset.name.indexOf(q) !== -1;
    if (p.classList.contains('song')) {
      var bpm = p.dataset.bpm;
      ok = ok && (min.value === '' || (bpm !== '' && Number(bpm) >= Number(min.value)))
        && (max.value === '' || (bpm !== '' && Number(bpm) <= Number(max.value)))
        && (!keys.value || p.dataset.key === keys.value)
        && (!category.value || JSON.parse(p.dataset.categories).indexOf(category.value) !== -1);
      if (ok) shown++;
    }
    p.hidden = !ok;
  });
  document.getElementById('count').textContent = shown === songs.length
    ? songs.length + ' project(s)' : shown + ' of ' + songs.length + ' project(s)';
}
[search, min, max, keys, category].forEach(function (f) { f.addEventListener('input', update); });
update();
var all = document.querySelectorAll('.project');
if (all.length === 1) all[0].open = true;
</script></body></html>
"""


def build_overview():
    revisions = load_revisions()
    collect_from_projects(revisions)
    rules = load_categories()
    page = PAGE.replace("@@COUNT@@", str(len(revisions)))
    page = page.replace("@@PRESETS@@", presets_html())
    page = page.replace("@@PROJECTS@@", "".join(project_html(r, rules) for r in revisions))
    target = FOLDER / "overview.html"
    target.write_text(page, encoding="utf-8")
    return target


def write_json(target, data):
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, target)


def mixdown_pending(file):
    try:
        info = json.loads(file.read_text(encoding="utf-8")).get("mixdown")
    except (OSError, ValueError):
        return True
    return bool(info) and info.get("status") != "Ready"


def valid_id(value):
    return bool(re.fullmatch(r"[A-Za-z0-9-]{1,64}", str(value or "")))


def iter_presets(data):
    if isinstance(data, list):
        for entry in data:
            yield from iter_presets(entry)
    elif isinstance(data, dict):
        if "tracks" in data:
            return
        if is_chain(data.get("effects")):
            yield data
        else:
            for value in data.values():
                yield from iter_presets(value)


def preset_owner(preset):
    for field in ("creator", "author", "user", "owner"):
        if isinstance(preset.get(field), dict) and preset[field].get("id"):
            return str(preset[field]["id"])
    return str(preset.get("userId") or preset.get("creatorId") or preset.get("ownerId") or "")


class Stopped(Exception):
    pass


class Popup:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("BandLab Mix Overview")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.frame = None
        self.text = tk.StringVar()
        self.stop_requested = False
        self.choice = None

    def new_frame(self):
        if self.frame:
            self.frame.destroy()
        self.frame = ttk.Frame(self.root, padding=20)
        self.frame.pack()
        self.root.deiconify()
        self.root.lift()
        return self.frame

    def close(self):
        self.stop_requested = True
        if self.choice is None:
            self.choice = (0, False)
        self.root.withdraw()

    def hide(self):
        self.root.withdraw()

    def pump(self):
        self.root.update()

    def login_prompt(self):
        frame = self.new_frame()
        ttk.Label(frame, text="Please log in to BandLab", font=("", 14, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Use the Firefox window that just opened.\n"
                              "This popup continues on its own once you are logged in.").pack(pady=10)
        ttk.Button(frame, text="OK", command=self.hide).pack(anchor="e")

    def ask_count(self):
        frame = self.new_frame()
        self.choice = None
        mode = tk.StringVar(value="latest")
        number = tk.StringVar(value=str(DEFAULT_COUNT))
        force = tk.BooleanVar(value=False)

        def start():
            if mode.get() == "latest":
                value = number.get().strip()
                limit = int(value) if value.isdigit() and int(value) > 0 else DEFAULT_COUNT
            else:
                limit = None if mode.get() == "all" else 0
            self.choice = (limit, force.get())

        ttk.Label(frame, text="What should I download?", font=("", 14, "bold")).pack(anchor="w", pady=(0, 10))
        row = ttk.Frame(frame)
        row.pack(anchor="w")
        ttk.Radiobutton(row, text="The latest", variable=mode, value="latest").pack(side="left")
        ttk.Spinbox(row, from_=1, to=10000, textvariable=number, width=6).pack(side="left", padx=6)
        ttk.Label(row, text="projects").pack(side="left")
        ttk.Radiobutton(frame, text="All projects", variable=mode, value="all").pack(anchor="w")
        ttk.Radiobutton(frame, text="Nothing, only save what I open", variable=mode, value="none").pack(anchor="w")
        ttk.Checkbutton(frame, text="Download unchanged projects again", variable=force).pack(anchor="w", pady=(10, 0))
        ttk.Label(frame, text=f"Slow on purpose: {PAUSE_MS // 1000} s between requests,\n"
                              f"{BREAK_MS // 1000} s break after every {BREAK_EVERY}.").pack(anchor="w", pady=10)
        ttk.Button(frame, text="Start", command=start).pack(anchor="e")

    def progress(self):
        frame = self.new_frame()
        self.stop_requested = False
        ttk.Label(frame, textvariable=self.text, width=55, wraplength=380).pack(pady=(0, 10))
        ttk.Button(frame, text="Stop", command=self.close).pack(anchor="e")

    def finished(self, message):
        frame = self.new_frame()
        ttk.Label(frame, text=message, wraplength=380).pack(pady=(0, 10))
        ttk.Button(frame, text="Close", command=self.hide).pack(anchor="e")


class Collector:
    def __init__(self):
        self.headers = None
        self.saved = {}
        self.dirty = False
        self.user_id = None

    def on_request(self, request):
        if request.url.startswith(API + "/") and "authorization" in request.headers:
            wanted = ("authorization", "x-client-id", "x-client-version")
            self.headers = {k: v for k, v in request.headers.items() if k in wanted}

    def on_response(self, response):
        url = urlparse(response.url)
        path = url.path
        if response.request.method != "GET" or response.status != 200:
            return
        if re.fullmatch(r"/api/v1\.3/revisions/[0-9a-fA-F-]{36}", path):
            save, what = self.save, "project"
        elif ((url.hostname or "").endswith("bandlab.com") and path.startswith("/api/")
                and re.search("preset|effect", path, re.IGNORECASE) and "trending" not in path):
            save, what = self.save_presets, "preset list"
        else:
            return
        try:
            data = response.json()
            found = save(data)
            if what == "preset list":
                print(f"Preset response {path}: {found} of your preset(s) in it")
        except Exception as error:
            print(f"Could not read a {what}:", error)

    def save_presets(self, data):
        found = 0
        for preset in iter_presets(data):
            owner = preset_owner(preset)
            if self.user_id and owner and owner != self.user_id:
                continue
            name = preset.get("displayName") or preset.get("name") or "Unnamed preset"
            key = str(preset.get("id") or short_hash(preset["effects"]))
            target = FOLDER / "presets" / "mine" / f"{safe_name(name)} [{short_hash(key)}].json"
            new = {**preset, "name": name}
            found += 1
            if read_json(target) != new:
                for old in target.parent.glob(f"*[[]{short_hash(key)}].json"):
                    old.unlink()
                write_json(target, new)
                self.dirty = True
        return found

    def save(self, data):
        for rev in iter_revisions(data):
            song_id = str(rev["song"].get("id") or "")
            version = (rev.get("id"), timestamp(rev))
            if rev.get("canEdit") is False or not valid_id(song_id) or self.saved.get(song_id) == version:
                continue
            write_json(FOLDER / "projects" / f"{song_id}.json", rev)
            self.saved[song_id] = version
            self.dirty = True
            print("Saved:", rev["song"].get("name") or song_id)


class Session:
    def __init__(self, context, collector, popup, error_type):
        self.context = context
        self.collector = collector
        self.popup = popup
        self.error_type = error_type
        self.requests = 0
        self.failed_audio = set()

    def fetch_file(self, url):
        response = self.context.request.get(url, timeout=120_000)
        return response.status, response.body() if response.ok else b""

    def save_mixdowns(self, stoppable=False):
        missing = [rev for rev in load_revisions()
                   if mixdown_info(rev) and not local_mixdown(rev)
                   and mixdown_info(rev)[0] not in self.failed_audio]
        saved = 0
        for number, rev in enumerate(missing, 1):
            url, _, target = mixdown_info(rev)
            self.popup.text.set(f"Saving audio {number} / {len(missing)}: {rev['song'].get('name', '')}")
            self.wait_turn(stoppable)
            try:
                status, body = self.fetch_file(url)
            except self.error_type as error:
                status, body = str(error).split("\n")[0], b""
            if status == 429:
                raise Stopped("BandLab asks to slow down. Stopped to be safe.")
            if status != 200 or not body:
                self.failed_audio.add(url)
                print(f"Could not save audio for {rev['song'].get('name')}: {status}")
                continue
            target.parent.mkdir(exist_ok=True)
            part = target.parent / (target.name + ".part")
            part.write_bytes(body)
            os.replace(part, target)
            saved += 1
            print("Saved audio:", target.name)
        if saved:
            build_overview()
        return saved

    def wait_turn(self, stoppable):
        self.requests += 1
        if self.requests % BREAK_EVERY == 0:
            self.popup.text.set(f"Taking a {BREAK_MS // 1000} s break …")
            self.sleep(BREAK_MS, stoppable)
        else:
            self.sleep(PAUSE_MS, stoppable)

    def page(self):
        return next((p for p in self.context.pages if p.url.startswith(SITE + "/")), None)

    def sleep(self, ms, stoppable=False):
        end = time.monotonic() + ms / 1000
        while True:
            if not self.context.pages:
                raise Stopped("Firefox was closed.")
            try:
                self.context.pages[0].wait_for_timeout(min(200, ms))
            except self.error_type:
                if not self.context.pages:
                    raise
            self.popup.pump()
            if stoppable and self.popup.stop_requested:
                raise Stopped("Stopped by you.")
            if time.monotonic() >= end:
                return

    def fetch(self, path):
        for attempt in range(3):
            try:
                page = self.page()
                if page:
                    return page.evaluate(
                        """async ([url, headers]) => {
                            const r = await fetch(url, {headers, credentials: "include"});
                            return {status: r.status, text: await r.text(), retry: r.headers.get("retry-after")};
                        }""", [API + path, {**self.collector.headers, "accept": "application/json"}])
            except self.error_type:
                if attempt == 2:
                    raise
            self.sleep(3000)
        raise Stopped("No BandLab tab is open in Firefox.")

    def wait_for_login(self):
        started = time.monotonic()
        checked, checked_at, asked = None, 0, False
        while True:
            headers = self.collector.headers
            now = time.monotonic()
            if headers and self.page() and (headers != checked or now - checked_at > 15):
                checked, checked_at = headers, now
                result = self.fetch("/me")
                if result["status"] == 200:
                    self.popup.hide()
                    return json.loads(result["text"])
            if not asked and now - started > 6:
                self.popup.login_prompt()
                asked = True
            self.sleep(500)

    def get(self, path):
        for attempt in (1, 2):
            self.wait_turn(stoppable=True)
            result = self.fetch(path)
            if result["status"] == 200:
                return json.loads(result["text"])
            if result["status"] != 429 or attempt == 2:
                break
            retry = str(result.get("retry") or "")
            seconds = int(retry) if retry.isdigit() else 120
            self.popup.text.set(f"BandLab asks to slow down. Waiting {seconds} s …")
            self.sleep(seconds * 1000, stoppable=True)
        raise Stopped(f"BandLab returned status {result['status']}. Stopped to be safe.")

    def list_songs(self, user_id):
        songs, after, seen = [], None, set()
        while True:
            query = "?limit=20" + (f"&after={quote(after)}" if after else "")
            chunk = self.get(f"/users/{quote(user_id)}/songs{query}")
            songs += chunk.get("data") or []
            self.popup.text.set(f"Reading your project list … {len(songs)}")
            after = ((chunk.get("paging") or {}).get("cursors") or {}).get("after")
            if not after or after in seen or not chunk.get("data"):
                return sorted(songs, key=timestamp, reverse=True)
            seen.add(after)

    def download(self, user_id, limit, force):
        state_file = FOLDER / "sync-state.json"
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        downloaded, unchanged = 0, 0
        self.popup.progress()
        self.popup.text.set("Reading your project list …")
        try:
            songs = self.list_songs(user_id)[:limit]
            for number, song in enumerate(songs, 1):
                song_id = str(song.get("id") or "")
                if not valid_id(song_id):
                    continue
                revision_id = (song.get("revision") or {}).get("id") or song.get("latestRevisionId")
                stamp = revision_id or timestamp(song)
                saved_file = FOLDER / "projects" / f"{song_id}.json"
                if (not force and stamp and state.get(song_id) == stamp and saved_file.exists()
                        and not mixdown_pending(saved_file)):
                    unchanged += 1
                    continue
                self.popup.text.set(f"Downloading {number} / {len(songs)}: {song.get('name', '')}")
                if not revision_id:
                    history = self.get(f"/songs/{quote(song_id)}/revisions?limit=20").get("data") or []
                    revision_id = max(history, key=timestamp)["id"] if history else None
                if not revision_id:
                    continue
                self.collector.save(self.get(f"/revisions/{quote(revision_id)}?edit=true"))
                state[song_id] = stamp
                write_json(state_file, state)
                downloaded += 1
            audio = self.save_mixdowns(stoppable=True)
            message = f"Done: {downloaded} downloaded, {unchanged} unchanged and skipped, {audio} mixdown(s) saved."
        except Stopped as reason:
            message = f"{reason}\n{downloaded} downloaded. Run again later to continue."
        print(message)
        self.popup.finished(message)


def watch(session, args):
    context, collector, popup = session.context, session.collector, session.popup
    context.on("request", collector.on_request)
    context.on("response", collector.on_response)
    first = context.pages[0] if context.pages else context.new_page()
    first.goto(SITE, wait_until="domcontentloaded")
    me = session.wait_for_login()
    collector.user_id = str(me["id"])

    if args.passive:
        limit, force = 0, False
    elif args.all:
        limit, force = None, False
    elif args.count:
        limit, force = args.count, False
    else:
        popup.ask_count()
        while popup.choice is None:
            session.sleep(200)
        limit, force = popup.choice
        popup.hide()

    if limit != 0:
        session.download(me["id"], limit, force)
        collector.dirty = False
        webbrowser.open(build_overview().as_uri())
    else:
        collector.dirty = True
    print("Every project you open in Firefox is saved now. Close Firefox to quit.")

    while context.pages:
        session.sleep(1000)
        if collector.dirty:
            collector.dirty = False
            build_overview()
            try:
                session.save_mixdowns()
            except Stopped as reason:
                if not context.pages:
                    raise
                print(reason)


def main():
    parser = argparse.ArgumentParser(description="BandLab Mix Overview")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--count", type=int, help="download the N latest projects")
    group.add_argument("--all", action="store_true", help="download all projects")
    group.add_argument("--passive", action="store_true", help="only save projects you open")
    group.add_argument("--offline", action="store_true", help="only rebuild the overview")
    args = parser.parse_args()
    if args.count is not None and args.count < 1:
        parser.error("--count must be at least 1")

    print("Overview:", build_overview())
    if args.offline:
        webbrowser.open(build_overview().as_uri())
        return
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        print("Playwright is missing. Run:\n  pip install playwright\n  playwright install firefox")
        return
    popup = Popup()
    try:
        with sync_playwright() as p:
            context = p.firefox.launch_persistent_context(
                str(FOLDER / "browser-profile"), headless=False,
                no_viewport=True, service_workers="block")
            watch(Session(context, Collector(), popup, Error), args)
            context.close()
    except (Stopped, KeyboardInterrupt, tk.TclError):
        pass
    except Error as error:
        if "has been closed" not in str(error):
            print("Browser error:", error)
    finally:
        build_overview()


if __name__ == "__main__":
    main()