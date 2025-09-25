from typing import Iterable, Dict, List
from .memory import ChatMemory

TEMPLATES = {
    "llama3": lambda sys, pairs, last_user: (
        f"<|begin_of_text|><|start_header_id|>system<|end_header_id|>\n{sys}\n<|eot_id|>" +
        "".join(
            f"<|start_header_id|>user<|end_header_id|>\n{u}\n<|eot_id|>"
            f"<|start_header_id|>assistant<|end_header_id|>\n{a}\n<|eot_id|>"
            for u,a in pairs
        ) +
        f"<|start_header_id|>user<|end_header_id|>\n{last_user}\n<|eot_id|>"
        f"<|start_header_id|>assistant<|end_header_id|>\n"
    ),
    "mistral": lambda sys, pairs, last_user: (
        f"[INST] {sys} [/INST]" +
        "".join(f"[INST] {u} [/INST]{a}" for u,a in pairs) +
        f"[INST] {last_user} [/INST]"
    ),
    "plain": lambda sys, pairs, last_user: (
        f"System: {sys}\n" + "".join(f"User: {u}\nAssistant: {a}\n" for u,a in pairs) +
        f"User: {last_user}\nAssistant:"
    )
}

class ChatPipeline:
    def __init__(self, backend, settings, memory: ChatMemory):
        self.backend = backend
        self.settings = settings
        self.memory = memory
        self.system = "You are a concise, helpful assistant."

    def _pack(self, user_text: str) -> str:
        msgs = [m for m in self.memory.messages if m["role"] in ("user","assistant")]
        pairs, last_user = [], user_text
        i = 0
        while i + 1 < len(msgs):
            if msgs[i]["role"] == "user" and msgs[i+1]["role"] == "assistant":
                pairs.append((msgs[i]["content"], msgs[i+1]["content"]))
                i += 2
            else:
                i += 1
        tmpl = TEMPLATES.get(self.settings.template, TEMPLATES["llama3"])
        prompt = tmpl(self.system, pairs, last_user)
        return prompt

    def stream_reply(self, user_text: str, **params) -> Iterable[str]:
        prompt = self._pack(user_text)
        chunks = self.backend.generate(
            messages=[], stream=True, _prompt=prompt, **params
        )
        buf = []
        for ch in chunks:
            buf.append(ch)
            yield ch
        full = "".join(buf)
        self.memory.add("user", user_text)
        self.memory.add("assistant", full)
        self.memory.save()
