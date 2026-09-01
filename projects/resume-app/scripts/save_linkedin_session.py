"""
save_linkedin_session.py — One-time script to save your LinkedIn session.

Run this ONCE from your terminal:
  cd projects/resume-app
  venv/bin/python scripts/save_linkedin_session.py

Uses your real Chrome browser (with your Google account already signed in),
so "Continue with Google" works out of the box.

When you see your LinkedIn feed, press Enter in the terminal.
Your session is saved to data/linkedin_session.json and reused by the scraper.
"""

import asyncio
import json
import shutil
import tempfile
from pathlib import Path
from playwright.async_api import async_playwright

SESSION_FILE = Path(__file__).parent.parent / "data" / "linkedin_session.json"

# Mac path to your Chrome user profile (Default profile)
CHROME_PROFILE = Path.home() / "Library/Application Support/Google/Chrome"


async def main():
    # Copy Chrome profile to a temp dir so we don't conflict with a running Chrome
    tmp_profile = Path(tempfile.mkdtemp(prefix="linkedin_chrome_"))
    print(f"Copying Chrome profile to temp dir (for Google auth)...")

    # Copy only the Default profile — faster than the full profile dir
    src = CHROME_PROFILE / "Default"
    dst = tmp_profile / "Default"
    if src.exists():
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns(
            "Cache", "Code Cache", "GPUCache", "Service Worker", "CacheStorage",
            "blob_storage", "*.log", "Crashpad",
        ))
        print("  ✓ Profile copied (Google already signed in)")
    else:
        print("  ⚠ Chrome profile not found — you'll need to sign into Google manually")

    print()
    print("Opening Chrome — sign into LinkedIn (Continue with Google), then press Enter here.")
    print()

    async with async_playwright() as pw:
        browser = await pw.chromium.launch_persistent_context(
            user_data_dir=str(tmp_profile),
            channel="chrome",          # use your real installed Chrome
            headless=False,
            args=["--no-first-run", "--no-default-browser-check"],
        )

        page = browser.pages[0] if browser.pages else await browser.new_page()
        await page.goto("https://www.linkedin.com/feed/")

        input("  → Press Enter once you can see your LinkedIn feed: ")

        storage = await browser.storage_state()

        SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(SESSION_FILE, "w") as f:
            json.dump(storage, f, indent=2)

        print(f"\n✅ Session saved to {SESSION_FILE}")
        print("   The scraper will now use this session automatically.")
        await browser.close()

    # Clean up temp profile
    shutil.rmtree(tmp_profile, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
