from llama_cpp import Llama
from typing import Iterable, List, Dict
import threading

class LlamaCppBackend:
    def __init__(self, settings):
        kv = dict(
            model_path=settings.model_path,
            n_ctx=settings.n_ctx,
            n_threads=settings.n_threads,
            n_gpu_layers=settings.n_gpu_layers,
        )
        # If your build supports extra flags, add them here (flash_attn, mlock, etc.)
        self._llm = Llama(**kv)
        self._settings = settings
        self._lock = threading.Lock()  # single-model, single stream safety

    def tokenize(self, text: str) -> List[int]:
        return self._llm.tokenize(text.encode())

    def generate(self, messages: List[Dict], stream: bool = True, **params) -> Iterable[str]:
        prompt = params.pop("_prompt")
        gen_kwargs = dict(
            max_tokens=params.get("max_tokens", self._settings.max_tokens),
            temperature=params.get("temperature", self._settings.temperature),
            top_p=params.get("top_p", self._settings.top_p),
            repeat_penalty=params.get("repeat_penalty", self._settings.repeat_penalty),
            stop=params.get("stop", self._settings.stop),
            stream=stream,
        )
        with self._lock:
            stream_iter = self._llm(prompt=prompt, **gen_kwargs)
        if stream:
            for ev in stream_iter:
                yield ev["choices"][0]["text"]
        else:
            return stream_iter["choices"][0]["text"]
