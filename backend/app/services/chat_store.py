import json
import os
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_CHAT_LOG_PATH = Path(__file__).resolve().parents[2] / "data" / "chat.json"


def chat_log_path():
    return Path(os.getenv("CHAT_LOG_PATH", str(DEFAULT_CHAT_LOG_PATH)))


def append_chat_message(role, content, meta=None):
    path = chat_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"role": role, "content": content, "meta": meta or {}, "ts": datetime.now(timezone.utc).isoformat()}
    try:
        data = json.loads(path.read_text()) if path.exists() and path.read_text().strip() else []
        if not isinstance(data, list):
            data = []
    except Exception:
        data = []
    data.append(entry)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    os.replace(tmp, path)
    return entry


def read_chat_messages(limit=None):
    path = chat_log_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text())
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    if limit is None:
        return data
    return data[-limit:]
