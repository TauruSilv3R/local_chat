import os
from .backends.llama_cpp_backend import LlamaCppBackend

_backend = None

def get_backend(settings):
    global _backend
    if _backend is None:
        _backend = LlamaCppBackend(settings)
    return _backend

def generate(settings, messages, stream=True, **kw):
    return get_backend(settings).generate(messages, stream=stream, **kw)
