import re
import subprocess

from .common import OUTPUT, read_json, write_json


CACHE = OUTPUT / "loudness.json"
SILENCE = -70.0  # FFmpeg reports this when nothing is loud enough to measure
failed = set()


def find_ffmpeg():
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
        return get_ffmpeg_exe()
    except (ImportError, RuntimeError) as error:
        print(f"Loudness not measured ({error}). Run: pip install imageio-ffmpeg")
        return None


def measure(ffmpeg, file):
    command = [ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-i", str(file),
               "-map", "0:a:0", "-af", "ebur128=peak=true:framelog=verbose", "-f", "null", "-"]
    try:
        result = subprocess.run(command, capture_output=True, encoding="utf-8",
                                errors="replace", timeout=600)
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"Could not measure {file.name}: {error}")
        return None
    summary = result.stderr.rpartition("Summary:")[2]
    found = re.search(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", summary)
    peak = re.search(r"Peak:\s+(-inf|-?\d+(?:\.\d+)?) dBFS", summary)
    if result.returncode != 0 or not found or not peak:
        print(f"Could not measure {file.name}: FFmpeg could not read the audio")
        return None
    # Digital silence has a peak of -inf, which is not valid JSON; + 0.0 turns -0.0 into 0.0
    return float(found.group(1)), max(float(peak.group(1)), SILENCE) + 0.0


def measure_all(files, progress=None):
    """Return {file name: (integrated LUFS, true peak)}, measuring only new or changed files."""
    cache = read_json(CACHE)
    values, missing = {}, []
    for file in files:
        stat = file.stat()
        stamp = [stat.st_size, stat.st_mtime_ns]
        entry = cache.get(file.name)
        if isinstance(entry, dict) and entry.get("stamp") == stamp and isinstance(entry.get("lufs"), float):
            values[file.name] = entry["lufs"], entry.get("peak")
            if isinstance(entry.get("peak"), float):
                continue
        if (file.name, *stamp) not in failed:
            missing.append((file, stamp))
    ffmpeg = find_ffmpeg() if missing else None
    if not ffmpeg:
        return values
    for number, (file, stamp) in enumerate(missing, 1):
        message = f"Measuring loudness {number} / {len(missing)}: {file.name}"
        print(message)
        if progress:
            progress(message)
        measured = measure(ffmpeg, file)
        if measured is None:
            failed.add((file.name, *stamp))
            continue
        lufs, peak = measured
        values[file.name] = measured
        cache[file.name] = {"stamp": stamp, "lufs": lufs, "peak": peak}
        write_json(CACHE, cache)
    return values


def loudness_text(lufs):
    return "silent" if lufs <= SILENCE else f"{lufs:.1f} LUFS"