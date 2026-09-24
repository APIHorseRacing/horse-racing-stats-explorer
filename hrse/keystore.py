"""Where the API key lives.

Order: an environment variable (AHR_KEY or HORSE_RACING_API_KEY), then the
key saved on first run. The saved key sits in your user config folder, not
in the repo, so it can never be uploaded with the code by accident.
"""

import getpass
import os

ENV_VARS = ("AHR_KEY", "HORSE_RACING_API_KEY")


def config_dir():
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "horse-racing-stats-explorer")


def key_file():
    return os.path.join(config_dir(), "key")


def from_env():
    for name in ENV_VARS:
        value = os.environ.get(name, "").strip()
        if value:
            return value, name
    return None, None


def from_file():
    try:
        with open(key_file(), encoding="utf-8") as fh:
            value = fh.read().strip()
            return value or None
    except OSError:
        return None


def save(key):
    os.makedirs(config_dir(), exist_ok=True)
    path = key_file()
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(key.strip() + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def forget():
    try:
        os.remove(key_file())
        return True
    except OSError:
        return False


def prompt():
    try:
        return getpass.getpass("  Paste your API key (input hidden): ").strip()
    except (EOFError, KeyboardInterrupt):
        return ""


def mask(key):
    if not key:
        return ""
    if len(key) <= 10:
        return key[:3] + "..."
    return key[:6] + "..." + key[-4:]
