"""
Setup:  look at install_req.bat
Commands:
        python main.py             ask how many projects to download
        python main.py --count 100 download the 100 latest without asking
        python main.py --all       download all projects without asking
        python main.py --passive   only save projects you open
        python main.py --offline   only rebuild the overview from saved files
Output:
        output/            everything the tool creates, including the private browser profile
Presets:
        output/presets/mine       your BandLab presets: open "My Presets" in the Studio to save them
        output/presets/chains     effect chains found in your saved projects
        output/presets/mastering  mastering settings found in your saved projects
Categories:
        categories.json    your own categories, edit it and run --offline
Code:
        core/common.py     settings, formatting, loading saved projects
        core/effects.py    effects, AutoPitch, tracks
        core/presets.py    presets, effect chains, mastering
        core/overview.py   project cards, categories, mixdown files, builds overview.html
        core/sync.py       popup, Firefox, downloads
        core/page.html     look, search and filters of the overview
"""
import argparse
import tkinter as tk
import webbrowser

from core.common import OUTPUT, SITE, move_to_output
from core.overview import build_overview
from core.sync import Collector, Popup, Session, Stopped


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

    try:
        move_to_output()
    except OSError as error:
        raise SystemExit(f"Could not move your old files into output/. Close Firefox and try again.\n{error}")

    overview = build_overview()
    print("Overview:", overview)
    if args.offline:
        webbrowser.open(overview.as_uri())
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
                str(OUTPUT / "browser-profile"), headless=False,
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
