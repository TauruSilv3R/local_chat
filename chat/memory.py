import json, os
from typing import List, Dict

class ChatMemory:
    def __init__(self, session_path: str | None = None, max_messages: int = 200):
        self.messages: List[Dict] = []
        self.session_path = session_path
        self.max_messages = max_messages
        if session_path and os.path.exists(session_path):
            try:
                with open(session_path, "r", encoding="utf-8") as f:
                    self.messages = json.load(f)
            except Exception:
                self.messages = []

    def set_path(self, session_path: str | None):
        """Point memory to a new session file."""
        self.session_path = session_path

    def load(self):
        """Load messages from the current session file, if it exists."""
        if self.session_path and os.path.exists(self.session_path):
            with open(self.session_path, "r", encoding="utf-8") as f:
                self.messages = json.load(f)
        else:
            self.messages = []

    def reset(self):
        """Clear all messages and save an empty history."""
        self.messages = []
        self.save()

    def add(self, role: str, content: str):
        """Add a message and keep history within max_messages."""
        self.messages.append({"role": role, "content": content})
        if len(self.messages) > self.max_messages:
            self.messages = self.messages[-self.max_messages:]

    def save(self):
        """Persist messages to the current session file."""
        if not self.session_path: 
            return
        os.makedirs(os.path.dirname(self.session_path), exist_ok=True)
        with open(self.session_path, "w", encoding="utf-8") as f:
            json.dump(self.messages, f, ensure_ascii=False, indent=2)
