# Local Chat GUI (GGUF + llama.cpp via Python)

A simple offline chat app with a **Tkinter GUI** that runs a local **GGUF** model using **llama-cpp-python**.
It shares the same internal structure and behavior as the previously discussed CLI version (chat pipeline, memory, backend).

## Model location (exact path)

Place your model file here:
```
data/models/your-model.gguf
```
You may name it anything you like (e.g., `llama-3.q4_k_m.gguf`), then set that path in `.env` (see below).

---

## Quick start

See full instructions at the bottom of this file or in the chat response.
python run_gui.py
to run the application