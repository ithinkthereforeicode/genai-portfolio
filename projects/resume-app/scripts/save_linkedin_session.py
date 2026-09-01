"""
save_linkedin_session.py — Save LinkedIn session from browser cookie.

Steps:
  1. Open Chrome, go to linkedin.com (make sure you're logged in)
  2. Open DevTools: Cmd+Option+I → Application tab → Cookies → https://www.linkedin.com
  3. Find the cookie named  li_at  and copy its Value column
  4. Run this script and paste the value when prompted:

     cd projects/resume-app
     venv/bin/python scripts/save_linkedin_session.py
"""

import json
from pathlib import Path

SESSION_FILE = Path(__file__).parent.parent / "data" / "linkedin_session.json"


def main():
    print("=" * 60)
    print("LinkedIn Session Setup")
    print("=" * 60)
    print()
    print("Steps to get your li_at cookie:")
    print("  1. Open Chrome and go to https://www.linkedin.com")
    print("  2. Press Cmd+Option+I  (opens DevTools)")
    print("  3. Click the  Application  tab")
    print("  4. In the left sidebar: Cookies → https://www.linkedin.com")
    print("  5. Find the row named  li_at")
    print("  6. Click on it and copy the entire Value column")
    print()

    li_at = input("Paste the li_at cookie value here: ").strip()

    if not li_at:
        print("❌ No value entered.")
        return

    if len(li_at) < 20:
        print("❌ Value looks too short — make sure you copied the full Value column.")
        return

    cookies = [
        {
            "name":     "li_at",
            "value":    li_at,
            "domain":   ".linkedin.com",
            "path":     "/",
            "expires":  -1,
            "httpOnly": True,
            "secure":   True,
            "sameSite": "None",
        }
    ]

    storage = {"cookies": cookies, "origins": []}
    SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(SESSION_FILE, "w") as f:
        json.dump(storage, f, indent=2)

    print()
    print(f"✅ Session saved to {SESSION_FILE}")
    print("   The scraper will use this automatically on every run.")
    print()
    print("Note: LinkedIn sessions typically last ~1 year.")
    print("If the scraper starts getting blocked, re-run this script.")


if __name__ == "__main__":
    main()
