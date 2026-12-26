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
               "-map", "0:a:0", "-af", "ebur128=framelog=verbose", "-f", "null", "-"]
    try:
        result = subprocess.run(command, capture_output=True, encoding="utf-8",
                                errors="replace", timeout=600)
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"Could not measure {file.name}: {error}")
        return None
    found = re.search(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", result.stderr.rpartition("Summary:")[2])
    if result.returncode != 0 or not found:
        print(f"Could not measure {file.name}: FFmpeg could not read the audio")
        return None
    return float(found.group(1))


def measure_all(files, progress=None):
    """Return {file name: integrated LUFS}, measuring only new or changed files."""
    cache = read_json(CACHE)
    values, missing = {}, []
    for file in files:
        stat = file.stat()
        stamp = [stat.st_size, stat.st_mtime_ns]
        entry = cache.get(file.name)
        if isinstance(entry, dict) and entry.get("stamp") == stamp and isinstance(entry.get("lufs"), float):
            values[file.name] = entry["lufs"]
        elif (file.name, *stamp) not in failed:
            missing.append((file, stamp))
    ffmpeg = find_ffmpeg() if missing else None
    if not ffmpeg:
        return values
    for number, (file, stamp) in enumerate(missing, 1):
        message = f"Measuring loudness {number} / {len(missing)}: {file.name}"
        print(message)
        if progress:
            progress(message)
        lufs = measure(ffmpeg, file)
        if lufs is None:
            failed.add((file.name, *stamp))
            continue
        values[file.name] = lufs
        cache[file.name] = {"stamp": stamp, "lufs": lufs}
        write_json(CACHE, cache)
    return values


def loudness_text(lufs):
    return "silent" if lufs <= SILENCE else f"{lufs:.1f} LUFS"