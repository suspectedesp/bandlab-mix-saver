# bandlab-mix-saver
A Python proof-of-concept project that saves your BandLab projects locally and generates an overview of your mixes. Check Bandlab's Terms of use before using it of course :)

The concept goal was to make it easy to save your project's mixdown and mix settings before bandlab becomes subscription-based in 2027.

## Features
- Download your latest bandlab project mixes, either an amount, all projects or only the ones you are actively opening in the session.
- Save available mixdowns aswell.
- Shows the integrated loudness (LUFS) and true peak (dBTP) of each downloaded mixdown. Peaks above -1 dBTP are marked "near clipping", 0 dBTP or higher "clipping risk".
- Backup check: lists projects that are not downloaded or outdated, missing or empty mixdowns, unreadable JSON files and leftover `.part`/`.tmp` files, so you know whether your local copy is complete.
- Statistics: your most used keys, BPM and effects, and the loudness of your mixdowns over time.
- View all the individual track mix settings - including effect parameters, automation and bypass states - inside an automatically generated html. Also includes track volume/panning/sends/instrument info.
- Saves your effect/master presets (if it doesn't you might have to click the effect button inside of the studio - sorry)

## Instalation
After downloading or cloning the repository, run `pip install playwright`, `playwright install firefox` and `pip install imageio-ffmpeg`. On Windows you can use the install_req.bat file for that.

`imageio-ffmpeg` includes FFmpeg, which measures the loudness and true peak. Without it everything else still works.

Make sure to already have python 3.9 or newer & firefox installed.

## Usage
Either double click main.py or run the following command inside the folder: `python main.py`

If you don't want to use the selection you can already include your selection inside of the command:

- `python main.py --count 100` | Saves the 100 latest projects.
- `python main.py --all` | Saves all available projects.
- `python main.py --passive` | Only saves projects you open in Firefox.
- `python main.py --offline` | Rebuilds the HTML overview using previously saved files.

## Output folder
Everything the tool creates is stored in `output/`:

- `output/overview.html` | The overview. Keep it next to `mixdowns/` so the audio players work.
- `output/projects/` | Saved project data.
- `output/mixdowns/` | Downloaded audio.
- `output/loudness.json` | Measured loudness and true peak, so only new or changed mixdowns are analyzed.
- `output/presets/` | Your presets, effect chains and mastering settings.
- `output/sync-state.json` | Remembers what was already downloaded.
- `output/song-list.json` | Your BandLab project list, used by the backup check.
- `output/browser-profile/` | Your private Firefox login session.

If you used an older version, these files are moved into `output/` automatically on the next start. Nothing is overwritten. Close the tool's Firefox window first.

`categories.json` stays in the main folder, because you edit it yourself.

## Download behavior (if you're too lazy to read the code)
- Existing projects are skipped when their revision has not changed.
- You can select an option to download unchanged projects again.
- Requests are deliberately spaced out to reduce server load.
- The script takes a 60-second break after every 50 requests.
- If BandLab returns a rate-limit response (HTTP 429), the script waits or stops rather than continuously retrying.
- You can stop an ongoing download using the Stop button and continue later.

## Privacy and security (Good to know, isn't it?)
This project accesses your existing BandLab login session through a local Firefox browser.

- Authentication headers are collected locally to make authenticated requests.
- No passwords are hardcoded into the source code.
- No external credential-storage service is used.
- Project data and mixdowns are stored locally.
- The Firefox profile contains session information and should never be shared publicly.

Never upload your `output/browser-profile/` directory, private project JSON files, or personal mixdowns to a public repository. It's generally fine to upload the generated output/overview.html though it could contain stuff like a mixdown download link or other private info, please check for yourself, just in case.

## Limitations
- The project depends on BandLab's current API implementation. Changes to BandLab's API may break functionality.
- Not every project revision necessarily has an available mixdown.
- Loudness is measured on the downloaded mixdown file, so it describes that file and not necessarily your latest mix.
- The backup check only looks at local files and the saved project list, so projects created or changed on BandLab since that list was saved are not noticed.
- The date used in the loudness statistics is when a project was last saved, not when it was created.
- The overview displays the information available in the saved project data. It does not recreate the original BandLab mixing environment.
- This project does not upload, edit, or modify your original BandLab projects.

## Disclaimer

This is an independent, unofficial proof-of-concept project.

BandLab is a trademark of its respective owner. This project is not affiliated with BandLab. Use responsibly and at your own risk.