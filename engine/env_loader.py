"""
Zero-dependency .env loader for SutraFlow Trading Desk.
Loads key=value pairs from <project_root>/.env into os.environ without
overwriting values already set in the process environment (e.g., unlocked BYOK vault).
"""

import os

_LOADED = False
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(BASE_DIR, ".env")


def load_dotenv_file(path: str | None = None, override: bool = False) -> dict[str, str]:
    """Parse a .env file and populate os.environ; returns loaded key->value map."""
    global _LOADED
    target = path or ENV_PATH
    loaded: dict[str, str] = {}
    if not os.path.exists(target):
        _LOADED = True
        return loaded

    with open(target, "r", encoding="utf-8") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].strip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if not key:
                continue
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1]
            if override or not os.environ.get(key):
                os.environ[key] = val
                loaded[key] = val

    _LOADED = True
    return loaded


def ensure_env_loaded() -> None:
    """Lazy one-time loader safe to call from _get_env helpers."""
    if not _LOADED:
        load_dotenv_file()
