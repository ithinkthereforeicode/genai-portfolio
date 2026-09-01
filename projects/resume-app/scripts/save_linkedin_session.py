"""
save_linkedin_session.py — Extract LinkedIn session from your real Chrome browser.

Requirements:
  1. Be logged into LinkedIn in Chrome right now (you already are).
  2. Run this script — it reads cookies directly from Chrome's database.
     No new browser window needed.

Run:
  cd projects/resume-app
  venv/bin/python scripts/save_linkedin_session.py
"""

import json
from pathlib import Path

SESSION_FILE = Path(__file__).parent.parent / "data" / "linkedin_session.json"


def main():
    try:
        import browser_cookie3
    except ImportError:
        print("❌ Missing dependency. Run: venv/bin/pip install browser-cookie3")
        return

    print("Reading LinkedIn cookies from Chrome...")
    print("  (Chrome must be open with LinkedIn logged in)")
    print()

    try:
        # Reads cookies from Chrome's on-disk database (decrypts via macOS Keychain)
        cj = browser_cookie3.chrome(domain_name=".linkedin.com")
    except Exception as e:
        print(f"❌ Could not read Chrome cookies: {e}")
        print()
        print("Make sure Chrome is running and you're logged into LinkedIn.")
        return

    cookies = []
    for c in cj:
        cookies.append({
            "name":     c.name,
            "value":    c.value,
            "domain":   c.domain,
            "path":     c.path,
            "expires":  c.expires if c.expires else -1,
            "httpOnly": bool(c.has_nonstandard_attr("HttpOnly")),
            "secure":   bool(c.secure),
            "sameSite": "None",
        })

    if not cookies:
        print("❌ No LinkedIn cookies found in Chrome.")
        print("   Make sure you're logged into linkedin.com in Chrome.")
        return

    # Playwright storage_state format
    storage = {
        "cookies": cookies,
        "origins": [],
    }

    SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(SESSION_FILE, "w") as f:
        json.dump(storage, f, indent=2)

    li_at = next((c["name"] for c in cookies if c["name"] == "li_at"), None)
    print(f"✅ Saved {len(cookies)} LinkedIn cookies to {SESSION_FILE}")
    if li_at:
        print("   Found li_at session token — authentication will work.")
    else:
        print("   ⚠ li_at token not found — you may not be fully logged in.")
    print()
    print("The scraper will now use this session automatically on every run.")


if __name__ == "__main__":
    main()
