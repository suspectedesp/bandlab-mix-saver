import math
from collections import Counter

from .common import esc
from .effects import EFFECT_NAMES
from .loudness import SILENCE, loudness_text

TOP = 10


def used_effects(rev):
    """Names of the effects that are switched on anywhere in a project, each once."""
    names = set()
    for track in rev.get("tracks") or []:
        for fx in track.get("effects") or []:
            if not fx.get("bypass"):
                slug = fx.get("slug") or "?"
                names.add(EFFECT_NAMES.get(slug, slug))
        pitch = track.get("autoPitch")
        if pitch and not pitch.get("bypass"):
            names.add("AutoPitch")
    return names


def bars_html(title, counts):
    top = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:TOP]
    if not top:
        return f'<h3>{esc(title)}</h3><p class="muted">No data</p>'
    most = top[0][1]
    rows = "".join(
        f'<div class="bar"><span>{esc(label)}</span>'
        f'<div><i style="width:{count / most * 100:.1f}%"></i></div><b>{count}</b></div>'
        for label, count in top)
    return f"<h3>{esc(title)}</h3>{rows}"


def loudness_chart_html(revisions, measured, saved):
    points = sorted(
        ((when, result[0], rev["song"].get("name") or "Untitled")
         for rev, result, when in zip(revisions, measured, saved)
         if when and result and result[0] is not None and result[0] > SILENCE),
        key=lambda point: point[0])
    title = "<h3>Loudness over time</h3>"
    if not points:
        return title + '<p class="muted">No measured mixdowns yet</p>'

    low = math.floor(min(p[1] for p in points)) - 1
    high = math.ceil(max(p[1] for p in points)) + 1
    first, last = points[0][0], points[-1][0]
    span = (last - first).total_seconds()

    dots = rows = ""
    for when, lufs, name in points:
        x = (when - first).total_seconds() / span * 100 if span else 50
        y = (high - lufs) / (high - low) * 100
        label = f"{name} · {when:%Y-%m-%d} · {loudness_text(lufs)}"
        dots += f'<i style="left:{x:.2f}%;top:{y:.2f}%" title="{esc(label)}"></i>'
        rows += (f"<tr><td>{when:%Y-%m-%d}</td><td>{esc(name)}</td>"
                 f"<td>{esc(loudness_text(lufs))}</td></tr>")

    axis = "".join(f"<span>{value:g}</span>" for value in (high, (high + low) / 2, low))
    dates = f"<span>{first:%Y-%m-%d}</span>"
    if f"{first:%Y-%m-%d}" != f"{last:%Y-%m-%d}":
        dates += f"<span>{last:%Y-%m-%d}</span>"
    return (f'{title}<p class="muted">LUFS of {len(points)} mixdown(s) by the date the project '
            f'was last saved. Higher means louder.</p>'
            f'<div class="chart"><div class="axis">{axis}</div><div class="plot">{dots}</div></div>'
            f'<div class="dates">{dates}</div>'
            f'<details><summary class="muted">Show as table</summary><table>'
            f"<tr><th>Saved</th><th>Project</th><th>Loudness</th></tr>{rows}</table></details>")


def stats_html(revisions, measured, saved):
    """The statistics section. All three lists are in the same project order."""
    if not revisions:
        return ""
    keys = Counter(str(rev["key"]) for rev in revisions if rev.get("key"))
    bpms = Counter()
    for rev in revisions:
        bpm = (rev.get("metronome") or {}).get("bpm")
        if isinstance(bpm, (int, float)) and bpm > 0:
            bpms[f"{bpm:g} BPM"] += 1
    effects = Counter(name for rev in revisions for name in used_effects(rev))
    return (f'<details class="stats"><summary><strong>Statistics</strong></summary>'
            f'<p class="muted">Based on all {len(revisions)} project(s), not only the filtered ones. '
            f'Numbers next to the bars are projects; bypassed effects are not counted.</p>'
            f'{bars_html("Most used keys", keys)}{bars_html("Most used BPM", bpms)}'
            f'{bars_html("Most used effects", effects)}'
            f'{loudness_chart_html(revisions, measured, saved)}</details>')