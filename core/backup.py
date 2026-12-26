"""Checks whether the local copy is complete. Only reads local files, never changes or deletes them."""
import json
from datetime import datetime

from .common import FOLDER, OUTPUT, esc, read_json, timestamp, valid_id, write_json


SONG_LIST = "song-list.json"


def latest_revision_id(song):
    return (song.get("revision") or {}).get("id") or song.get("latestRevisionId")


def save_song_list(songs):
    """Remember what BandLab listed, so projects that were never downloaded can be found."""
    entries = [{"id": str(s.get("id") or ""), "name": s.get("name") or "Untitled",
                "revision": latest_revision_id(s), "stamp": latest_revision_id(s) or timestamp(s)}
               for s in songs]
    write_json(OUTPUT / SONG_LIST, {"checked": datetime.now().astimezone().isoformat(), "songs": entries})


def unreadable_files():
    files = [f for f in FOLDER.glob("*.json") if f.name != "categories.json"]
    files += (OUTPUT / "projects").glob("*.json")
    files += (OUTPUT / "presets").rglob("*.json")
    files += [f for f in (OUTPUT / "sync-state.json", OUTPUT / SONG_LIST) if f.exists()]
    broken = []
    for file in sorted(files):
        try:
            json.loads(file.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            broken.append(file)
    return broken


def leftover_files():
    """Temporary files that only stay behind when saving was interrupted."""
    found = list((OUTPUT / "mixdowns").glob("*.part")) + list(OUTPUT.glob("*.tmp"))
    for folder in ("projects", "presets"):
        found += (OUTPUT / folder).rglob("*.tmp")
    return sorted(found)


def relative(file):
    return file.relative_to(FOLDER).as_posix()


def project_problems(revisions, broken):
    """Projects that BandLab listed or that were fetched, but are missing or outdated here."""
    state = read_json(OUTPUT / "sync-state.json")
    song_list = read_json(OUTPUT / SONG_LIST)
    listed = song_list.get("songs")
    checked = song_list.get("checked")
    if not isinstance(listed, list):
        listed, checked = [{"id": song_id} for song_id in state], None
    local = {str(r["song"].get("id") or ""): r for r in revisions}
    damaged = {f.stem for f in broken if f.parent == OUTPUT / "projects"}
    problems = []
    for song in listed:
        song_id = str(song.get("id") or "")
        if not valid_id(song_id) or song_id in damaged:
            continue
        name = song.get("name") or f"Project {song_id}"
        rev = local.get(song_id)
        if rev is None:
            if song_id in state:
                problems.append((name, "Fetched before, but there is no project file "
                                       "(deleted, or a project you cannot edit)"))
            else:
                problems.append((name, "Not downloaded yet"))
        elif (song.get("revision") and rev.get("id") != song["revision"]
              and state.get(song_id) != song.get("stamp")):
            problems.append((name, "BandLab has a newer version than your copy"))
    return problems, checked


def mixdown_problems(revisions, audio, downloadable):
    problems, without = [], []
    for rev, file, can_download in zip(revisions, audio, downloadable):
        name = rev["song"].get("name") or "Untitled"
        info = rev.get("mixdown") or {}
        if file:
            if file.stat().st_size == 0:
                problems.append((name, f"Mixdown file is empty. Delete {relative(file)} "
                                       "and run a download again"))
        elif can_download:
            problems.append((name, "Mixdown not downloaded"))
        elif not info:
            without.append(name)
        elif info.get("status") not in (None, "Ready"):
            problems.append((name, f"BandLab had not finished the mixdown (status: {info['status']})"))
        else:
            problems.append((name, "Mixdown has no address this tool can download"))
    return problems, without


def rows(problems):
    return "".join(f"<li><b>{esc(name)}</b>: {esc(text)}</li>" for name, text in problems)


def section(title, problems):
    return f"<h3>{esc(title)} ({len(problems)})</h3><ul>{rows(problems)}</ul>" if problems else ""


def backup_html(revisions, audio, downloadable):
    """revisions, audio (local mixdown or None) and downloadable (bool) are lists in the same order."""
    broken = unreadable_files()
    projects, checked = project_problems(revisions, broken)
    mixdowns, without = mixdown_problems(revisions, audio, downloadable)
    unreadable = [(relative(f), "Cannot be read as JSON") for f in broken]
    leftovers = [(relative(f), "Left over from an interrupted save") for f in leftover_files()]
    count = len(projects) + len(mixdowns) + len(unreadable) + len(leftovers)

    try:
        date = f"{datetime.fromisoformat(checked):%Y-%m-%d %H:%M}"
    except (TypeError, ValueError):
        date = ""
    if count:
        headline = f'<em class="near">{count} problem(s)</em>'
    elif date:
        headline = "<em>complete</em>"
    else:
        headline = "<em>no problems found in local files</em>"
    if date:
        basis = f"Compared with your BandLab project list from {date}."
    else:
        basis = ("No BandLab project list saved yet, so projects that were never downloaded cannot "
                 "be found. Run a download once.")
    hint = ""
    if projects or mixdowns:
        hint = ('<p class="muted">To fix: run a download with &quot;All projects&quot;. If a mixdown '
                'stays missing, also tick &quot;Download unchanged projects again&quot;.</p>')
    none = ""
    if without:
        items = "".join(f"<li>{esc(name)}</li>" for name in without)
        none = (f'<details><summary class="muted">{len(without)} project(s) have no mixdown on BandLab '
                f'(not counted as a problem)</summary><ul>{items}</ul></details>')
    return (f'<details class="backup"><summary><strong>Backup check</strong> {headline}</summary>'
            f'<p class="muted">{basis}</p>'
            f'{section("Projects", projects)}{section("Mixdowns", mixdowns)}'
            f'{section("Unreadable files", unreadable)}{section("Incomplete downloads", leftovers)}'
            f'{hint}{none}</details>')