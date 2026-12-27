"""Telling Chrome and Edge where the native messaging host is (current user only)."""

import argparse
import json
import sys
from pathlib import Path

from .paths import data_dir

HOST_NAME = "com.smartdrop.host"
# Derived from the public key in extension/wxt.config.ts.
EXTENSION_ID = "ikcamoifjeihennbcoceajoolagbahnk"

BROWSER_KEYS = {
    "chrome": r"Software\Google\Chrome\NativeMessagingHosts",
    "edge": r"Software\Microsoft\Edge\NativeMessagingHosts",
    "chromium": r"Software\Chromium\NativeMessagingHosts",
}


def register(browsers: list[str]) -> Path:
    import winreg

    host = Path(sys.executable).with_name("smartdrop-host.exe")
    if not host.exists():
        raise SystemExit(f"{host} is missing. Install the smartdrop package first.")
    manifest = data_dir() / f"{HOST_NAME}.json"
    content = {
        "name": HOST_NAME,
        "description": "SmartDrop AI desktop bridge",
        "path": str(host),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{EXTENSION_ID}/"],
    }
    manifest.write_text(json.dumps(content, indent=2), "utf-8")
    for browser in browsers:
        key = f"{BROWSER_KEYS[browser]}\\{HOST_NAME}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as handle:
            winreg.SetValueEx(handle, "", 0, winreg.REG_SZ, str(manifest))
    return manifest


def unregister(browsers: list[str]) -> None:
    import winreg

    for browser in browsers:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, f"{BROWSER_KEYS[browser]}\\{HOST_NAME}")
        except FileNotFoundError:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remove", action="store_true", help="undo the registration")
    parser.add_argument(
        "--browser", action="append", choices=list(BROWSER_KEYS), help="default: chrome and edge"
    )
    arguments = parser.parse_args()
    if sys.platform != "win32":
        raise SystemExit("Browser registration is only implemented for Windows.")
    browsers = arguments.browser or ["chrome", "edge"]
    if arguments.remove:
        unregister(browsers)
        print("Removed the SmartDrop browser connection.")
    else:
        print(f"Connected {', '.join(browsers)} through {register(browsers)}")


if __name__ == "__main__":
    main()
