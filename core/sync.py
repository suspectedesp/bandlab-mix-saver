import json
import os
import re
import time
import tkinter as tk
from tkinter import ttk
from urllib.parse import quote, urlparse

from .backup import latest_revision_id, save_song_list
from .common import (API, BREAK_EVERY, BREAK_MS, DEFAULT_COUNT, OUTPUT, PAUSE_MS, SITE, iter_revisions,
                     load_revisions, read_json, safe_name, short_hash, timestamp, valid_id, write_json)
from .overview import build_overview, local_mixdown, mixdown_info, mixdown_pending
from .presets import iter_presets, preset_owner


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
            target = OUTPUT / "presets" / "mine" / f"{safe_name(name)} [{short_hash(key)}].json"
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
            write_json(OUTPUT / "projects" / f"{song_id}.json", rev)
            self.saved[song_id] = version
            self.dirty = True
            print("Saved:", rev["song"].get("name") or song_id)


class Stopped(Exception):
    pass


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
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.parent / (target.name + ".part")
            part.write_bytes(body)
            os.replace(part, target)
            saved += 1
            print("Saved audio:", target.name)
        if saved:
            build_overview(self.show_progress)
        return saved

    def show_progress(self, message):
        self.popup.text.set(message)
        self.popup.pump()

    def wait_turn(self, stoppable):
        self.requests += 1
        pause = PAUSE_MS
        if self.requests % BREAK_EVERY == 0:
            self.popup.text.set(f"Taking a {BREAK_MS // 1000} s break …")
            pause = BREAK_MS
        self.sleep(pause, stoppable)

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
        state_file = OUTPUT / "sync-state.json"
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        downloaded, unchanged, audio = 0, 0, 0
        self.popup.progress()
        self.popup.text.set("Reading your project list …")
        try:
            songs = self.list_songs(user_id)
            save_song_list(songs)
            songs = songs[:limit]
            for number, song in enumerate(songs, 1):
                song_id = str(song.get("id") or "")
                if not valid_id(song_id):
                    continue
                revision_id = latest_revision_id(song)
                stamp = revision_id or timestamp(song)
                saved_file = OUTPUT / "projects" / f"{song_id}.json"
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
        if not audio:  # save_mixdowns rebuilds only after saving audio; keep the backup check current
            build_overview(self.show_progress)
        print(message)
        self.popup.finished(message)