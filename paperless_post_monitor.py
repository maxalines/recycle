#!/usr/bin/env python3
"""
Paperless Post Guest List Monitor

Periodically checks a Paperless Post event page for new guest names
and alerts you when someone new appears.

Usage:
    # One-time check (prints new names since last run):
    python paperless_post_monitor.py

    # Run every 10 minutes via cron:
    # */10 * * * * cd /path/to/repo && python paperless_post_monitor.py

    # Use a custom URL:
    python paperless_post_monitor.py --url https://www.paperlesspost.com/go/YOUR_EVENT_ID

    # Also send a desktop notification (macOS/Linux):
    python paperless_post_monitor.py --notify
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

DEFAULT_URL = "https://www.paperlesspost.com/go/PgAQ83miGKykMVCd45Wzd"
STATE_FILE = Path(__file__).parent / ".guest_list_state.json"


def load_known_guests() -> set:
    """Load previously seen guest names from the state file."""
    if STATE_FILE.exists():
        data = json.loads(STATE_FILE.read_text())
        return set(data.get("guests", []))
    return set()


def save_known_guests(guests: set) -> None:
    """Persist the current guest list to disk."""
    STATE_FILE.write_text(json.dumps({"guests": sorted(guests)}, indent=2))


def fetch_guest_names(url: str) -> set:
    """
    Open the Paperless Post page in a headless browser and extract guest names.

    Paperless Post renders guest lists client-side, so we need a real browser.
    The script looks for common guest-list selectors. If the page structure
    changes, you may need to update the selectors below.
    """
    names = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(url, wait_until="networkidle", timeout=30000)

        # Wait a bit for any lazy-loaded content
        page.wait_for_timeout(3000)

        # Strategy 1: Look for guest list items by common Paperless Post
        # CSS patterns (data attributes, class names with "guest", "rsvp", "name")
        selectors_to_try = [
            '[data-testid*="guest"] [data-testid*="name"]',
            '[class*="guest"] [class*="name"]',
            '[class*="GuestList"] [class*="name"]',
            '[class*="rsvp"] [class*="name"]',
            '[class*="attendee"]',
            '[class*="Guest"]',
        ]

        for selector in selectors_to_try:
            try:
                elements = page.query_selector_all(selector)
                for el in elements:
                    text = el.inner_text().strip()
                    if text and len(text) < 100:
                        names.add(text)
            except Exception:
                continue

        # Strategy 2: If specific selectors didn't work, fall back to
        # grabbing all visible text and looking for a guest list section.
        if not names:
            content = page.content()
            # Save page source for debugging on first run
            debug_path = Path(__file__).parent / ".debug_page.html"
            debug_path.write_text(content)
            print(
                f"[DEBUG] No guests found via selectors. "
                f"Page HTML saved to {debug_path} for inspection.",
                file=sys.stderr,
            )

        browser.close()

    return names


def send_notification(title: str, message: str) -> None:
    """Send a desktop notification (best-effort, works on macOS and Linux)."""
    try:
        if sys.platform == "darwin":
            subprocess.run(
                [
                    "osascript",
                    "-e",
                    f'display notification "{message}" with title "{title}"',
                ],
                check=False,
            )
        else:
            # Linux with notify-send (install: sudo apt install libnotify-bin)
            subprocess.run(
                ["notify-send", title, message],
                check=False,
            )
    except FileNotFoundError:
        pass  # Notification tool not installed, skip silently


def main():
    parser = argparse.ArgumentParser(
        description="Monitor a Paperless Post event page for new guests."
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_URL,
        help="Paperless Post event URL to monitor",
    )
    parser.add_argument(
        "--notify",
        action="store_true",
        help="Send a desktop notification for new guests",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Clear saved guest list and start fresh",
    )
    args = parser.parse_args()

    if args.reset:
        if STATE_FILE.exists():
            STATE_FILE.unlink()
        print("Guest list state cleared.")
        return

    print(f"Checking {args.url} ...")
    current_guests = fetch_guest_names(args.url)

    if not current_guests:
        print("No guest names found. The page may require login, or the "
              "selectors may need updating. Check .debug_page.html if it exists.")
        return

    known_guests = load_known_guests()
    new_guests = current_guests - known_guests

    if new_guests:
        print(f"\n*** {len(new_guests)} NEW GUEST(S) ***")
        for name in sorted(new_guests):
            print(f"  + {name}")

        if args.notify:
            names_str = ", ".join(sorted(new_guests))
            send_notification(
                "Paperless Post - New Guests!",
                f"{len(new_guests)} new: {names_str}",
            )
    else:
        print(f"No new guests. ({len(current_guests)} total)")

    # Always save the union so we never lose track of previously seen guests
    all_guests = known_guests | current_guests
    save_known_guests(all_guests)
    print(f"Total tracked guests: {len(all_guests)}")


if __name__ == "__main__":
    main()
