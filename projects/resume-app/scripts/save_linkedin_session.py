"""
save_linkedin_session.py — Extract LinkedIn session from Chrome on macOS.

Reads Chrome's cookie SQLite file directly, decrypts with the macOS Keychain key.
No browser window needed — just have Chrome open with LinkedIn logged in.

Run:
  cd projects/resume-app
  venv/bin/python scripts/save_linkedin_session.py
"""

import glob
import hashlib
import json
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

SESSION_FILE = Path(__file__).parent.parent / "data" / "linkedin_session.json"

CHROME_BASE = Path.home() / "Library/Application Support/Google/Chrome"


def get_chrome_key() -> bytes:
    """Retrieve Chrome's encryption key from macOS Keychain and derive the AES key."""
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-w", "-s", "Chrome Safe Storage"],
            capture_output=True, text=True, check=True
        )
        password = result.stdout.strip().encode()
    except subprocess.CalledProcessError:
        raise RuntimeError(
            "Could not read 'Chrome Safe Storage' from Keychain.\n"
            "Make sure Chrome is installed and has been opened at least once."
        )

    # Chrome derives a 16-byte AES key via PBKDF2-SHA1 with fixed salt + iterations
    key = hashlib.pbkdf2_hmac("sha1", password, b"saltysalt", 1003, dklen=16)
    return key


def decrypt_cookie(encrypted: bytes, key: bytes) -> str:
    """AES-CBC decrypt a Chrome cookie value (v10 prefix)."""
    try:
        from Crypto.Cipher import AES
        # Chrome prepends b'v10' — strip it, IV is 16 spaces
        payload = encrypted[3:]
        iv = b" " * 16
        cipher = AES.new(key, AES.MODE_CBC, iv)
        decrypted = cipher.decrypt(payload)
        # PKCS7 unpad
        pad = decrypted[-1]
        return decrypted[:-pad].decode("utf-8", errors="replace")
    except Exception:
        return ""


def find_cookie_db() -> Path:
    """Scan all Chrome profiles and return the one with the most LinkedIn cookies."""
    candidates = list(CHROME_BASE.glob("*/Network/Cookies")) + list(CHROME_BASE.glob("*/Cookies"))
    if not candidates:
        raise FileNotFoundError("Chrome cookie database not found. Make sure Chrome is installed.")

    best_path, best_count = None, 0
    for p in candidates:
        tmp = Path(tempfile.mktemp(suffix=".db"))
        try:
            shutil.copy2(p, tmp)
            con = sqlite3.connect(str(tmp))
            cur = con.execute("SELECT COUNT(*) FROM cookies WHERE host_key LIKE '%linkedin%'")
            n = cur.fetchone()[0]
            con.close()
            if n > best_count:
                best_count, best_path = n, p
        except Exception:
            pass
        finally:
            tmp.unlink(missing_ok=True)

    if best_path and best_count > 0:
        return best_path
    if candidates:
        return candidates[0]  # fallback: first found even if no LinkedIn cookies yet
    raise FileNotFoundError("No Chrome cookie DB found.")


def main():
    print("Extracting LinkedIn cookies from Chrome...")

    # Get AES key from Keychain
    try:
        key = get_chrome_key()
        print("  ✓ Got Chrome encryption key from Keychain")
    except RuntimeError as e:
        print(f"  ❌ {e}")
        return

    # Locate cookie DB
    try:
        db_path = find_cookie_db()
        print(f"  ✓ Found cookie DB: {db_path}")
    except FileNotFoundError as e:
        print(f"  ❌ {e}")
        return

    # Copy DB to temp (Chrome locks the file while running)
    tmp = Path(tempfile.mktemp(suffix=".db"))
    shutil.copy2(db_path, tmp)

    cookies = []
    try:
        con = sqlite3.connect(str(tmp))
        cur = con.execute(
            "SELECT name, encrypted_value, host_key, path, expires_utc, is_secure, is_httponly "
            "FROM cookies WHERE host_key LIKE '%linkedin.com'"
        )
        for name, enc_val, host, path, expires, secure, httponly in cur.fetchall():
            if enc_val[:3] == b"v10":
                value = decrypt_cookie(enc_val, key)
            else:
                value = enc_val.decode("utf-8", errors="replace")

            if not value:
                continue

            is_secure = bool(secure)
            # sameSite must be "Strict", "Lax", or "None".
            # "None" is only valid when secure=True; fall back to "Lax" otherwise.
            same_site = "None" if is_secure else "Lax"

            # Chrome epoch (Jan 1 1601) → Unix epoch: subtract 11644473600 seconds
            unix_expires = (expires / 1_000_000 - 11_644_473_600) if expires else -1

            cookies.append({
                "name":     name,
                "value":    value,
                "domain":   host,
                "path":     path or "/",
                "expires":  unix_expires,
                "httpOnly": bool(httponly),
                "secure":   is_secure,
                "sameSite": same_site,
            })
        con.close()
    except Exception as e:
        print(f"  ❌ Failed to read cookie DB: {e}")
        return
    finally:
        tmp.unlink(missing_ok=True)

    if not cookies:
        print("  ❌ No LinkedIn cookies found.")
        print("     Make sure you are logged into linkedin.com in Chrome.")
        return

    # Check for the critical session cookie
    names = {c["name"] for c in cookies}
    has_session = "li_at" in names or "JSESSIONID" in names

    storage = {"cookies": cookies, "origins": []}
    SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(SESSION_FILE, "w") as f:
        json.dump(storage, f, indent=2)

    print(f"\n✅ Saved {len(cookies)} LinkedIn cookies to {SESSION_FILE}")
    if has_session:
        print("   li_at / JSESSIONID present — session is valid.")
    else:
        print("   ⚠ Session token not found — you may not be fully logged in to LinkedIn.")
    print("   The scraper will use this session automatically on every run.")


if __name__ == "__main__":
    # pycryptodome needed for AES decrypt
    try:
        from Crypto.Cipher import AES  # noqa: F401
    except ImportError:
        import subprocess, sys
        print("Installing pycryptodome...")
        subprocess.run([sys.executable, "-m", "pip", "install", "pycryptodome", "-q"], check=True)

    main()
