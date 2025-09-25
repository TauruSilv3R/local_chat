import json
import os
import time
import uuid
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional

# A tiny metadata record for each chat
@dataclass
class ChatMeta:
    id: str
    name: str
    created_at: float
    updated_at: float
    path: str  # absolute or project-relative path to the .json with messages

class ChatStore:
    """
    Manages the list of chats and their metadata.
    - Persists an index file at: <root_dir>/index.json
    - Each chat's messages live at: <root_dir>/<chat_id>.json (list[ {role, content} ])
    - API: list(), new_chat(), rename(), delete(), touch(), get()
    """
    def __init__(self, root_dir: str = "sessions"):
        self.root_dir = root_dir
        self.index_path = os.path.join(root_dir, "index.json")
        os.makedirs(self.root_dir, exist_ok=True)
        self._index: Dict[str, ChatMeta] = {}
        self._load_index()

    # ---------- index I/O ----------
    def _load_index(self):
        if os.path.exists(self.index_path):
            try:
                with open(self.index_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                # Convert dict[str, dict] -> dict[str, ChatMeta]
                self._index = {k: ChatMeta(**v) for k, v in data.items()}
            except Exception:
                # If index is corrupted, back it up and start fresh
                backup = self.index_path + f".bak-{int(time.time())}"
                try:
                    os.replace(self.index_path, backup)
                except Exception:
                    pass
                self._index = {}
                self._save_index()
        else:
            self._index = {}
            self._save_index()

    def _save_index(self):
        data = {k: asdict(v) for k, v in self._index.items()}
        os.makedirs(self.root_dir, exist_ok=True)
        with open(self.index_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    # ---------- public API ----------
    def list(self) -> List[ChatMeta]:
        """Return chats sorted by most-recently-updated first."""
        return sorted(self._index.values(), key=lambda m: m.updated_at, reverse=True)

    def new_chat(self, name: str = "New chat") -> ChatMeta:
        """Create a new chat with a blank message file and return its metadata."""
        cid = uuid.uuid4().hex[:8]
        path = os.path.join(self.root_dir, f"{cid}.json")
        now = time.time()
        meta = ChatMeta(id=cid, name=name, created_at=now, updated_at=now, path=path)
        self._index[cid] = meta
        self._save_index()
        # create an empty messages file
        with open(path, "w", encoding="utf-8") as f:
            json.dump([], f)
        return meta

    def rename(self, chat_id: str, new_name: str) -> None:
        """Update the display name of a chat (e.g., first user message)."""
        meta = self._index.get(chat_id)
        if not meta:
            return
        meta.name = new_name.strip() or meta.name
        meta.updated_at = time.time()
        self._save_index()

    def touch(self, chat_id: str) -> None:
        """Bump the 'updated_at' timestamp (call after new messages)."""
        meta = self._index.get(chat_id)
        if not meta:
            return
        meta.updated_at = time.time()
        self._save_index()

    def delete(self, chat_id: str) -> None:
        """Remove chat from index and delete its message file."""
        meta = self._index.pop(chat_id, None)
        if meta:
            try:
                if os.path.exists(meta.path):
                    os.remove(meta.path)
            except Exception:
                # non-fatal; keep going
                pass
        self._save_index()

    def get(self, chat_id: str) -> Optional[ChatMeta]:
        """Return ChatMeta or None for id."""
        return self._index.get(chat_id)
