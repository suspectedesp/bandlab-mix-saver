import re

from .common import esc, fmt, fmt_pan, to_db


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
