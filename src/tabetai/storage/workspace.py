"""Read and atomically replace local workspace JSON, respecting legacy paths."""

import json
import os


def data_file(new_name, legacy_name):
    new = os.path.expanduser(f"~/workspace/{new_name}")
    legacy = os.path.expanduser(f"~/workspace/{legacy_name}")
    # Renamed from tabemasu: keep reading existing local data in place.
    return new if os.path.exists(new) or not os.path.exists(legacy) else legacy


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ValueError(f"corrupt data file {path}: fix or delete it; nothing was overwritten")
        if not isinstance(data, dict):
            raise ValueError(f"corrupt data file {path}: expected a JSON object")
        for k, v in default.items():
            data.setdefault(k, v)
        return data
    return dict(default)


def save_json(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)  # atomic: a crash never truncates the only copy
