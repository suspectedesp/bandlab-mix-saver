from .common import OUTPUT, esc, fmt, is_chain, read_json, safe_name, short_hash, write_json
from .effects import effect_html


MASTERING_NAMES = {
    "cdMaster": "Universal", "tapeMaster": "Tape", "naturalMastering": "Natural",
    "punchMastering": "Punch", "enhanceClarity": "Clarity", "bassBoostMastering": "Fire",
    "spatialMastering": "Spatial", "cinematicMastering": "Cinematic",
}


def remember(folder, name, key, entry, project):
    target = OUTPUT / "presets" / folder / f"{safe_name(name)} [{short_hash(key)}].json"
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
        entries = [read_json(f) for f in sorted((OUTPUT / "presets" / folder).glob("*.json"))]
        cards = "".join(preset_card(e) for e in entries if e)
        if cards:
            sections += f"<h2>{title}</h2>{cards}"
    return sections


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
