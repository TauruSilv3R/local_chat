import sys, os, threading, queue, time, re, json, tkinter as tk
from tkinter import ttk, filedialog, simpledialog, messagebox
from pathlib import Path
from tkinter import font as tkfont

# Path shim so imports work both as script or module
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Optional dotenv
try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(*a, **kw): return False

from core.config import Settings
from core.logging import setup_logging
from chat.memory import ChatMemory
from chat.pipeline import ChatPipeline
from models.loader import get_backend
from storage.chat_store import ChatStore

# ---- Optional voice deps ----
try:
    import vosk
    import pyaudio
    HAVE_VOSK = True
except Exception:
    HAVE_VOSK = False

try:
    import pyttsx3
    HAVE_TTS = True
except Exception:
    HAVE_TTS = False

load_dotenv()

# ---- Theme (light) ----
BG         = "#FFFFFF"
FG         = "#000000"
USER_BG    = "#000000"
USER_FG    = "#FFFFFF"
ASSIST_BG  = "#FFFFFF"
ASSIST_FG  = "#000000"
DIVIDER    = "#E5E7EB"
LIST_SEL   = "#E6E6E6"

SIDEBAR_WIDTH   = 240
RIGHTBAR_WIDTH  = 300
CENTER_PADDING  = 8
BUBBLE_SIDE_PAD = 10
BUBBLE_TXT_PADX = 10
BUBBLE_TXT_PADY = 6
BUBBLE_PADY     = 4

# Comfortable bounds (in pixels)
ASSIST_MAX_PX = 680
ASSIST_MIN_PX = 320
USER_MAX_PX   = 520
USER_MIN_PX   = 140

# Voice defaults
VOSK_SAMPLE_RATE   = 16000
VOSK_CHUNK_SAMPLES = 2048                # ~128ms @ 16kHz
VOSK_CHUNK_BYTES   = VOSK_CHUNK_SAMPLES * 2  # 16-bit mono
SILENCE_TIMEOUT_S  = 0.9                 # end of utterance after ~0.9s no growth
ENV_VOSK_MODEL     = os.getenv("VOSK_MODEL", "").strip() or str(ROOT / "data" / "vosk" / "en-us")

# ------------- TTS sentence splitter -------------
_SENT_END = re.compile(r'([\.!?]+["\')\]]*\s+)')

def split_into_spoken_chunks(buffer: str):
    """Yield sentences/chunks suitable for TTS as they complete."""
    out = []
    start = 0
    for m in _SENT_END.finditer(buffer):
        end = m.end()
        chunk = buffer[start:end].strip()
        if chunk:
            out.append(chunk)
        start = end
    rest = buffer[start:].strip()
    return out, rest


class TTSWorker:
    """Queue-based, non-blocking TTS; speak chunks as they arrive."""
    def __init__(self, enabled: bool = True):
        self.enabled = enabled and HAVE_TTS
        self.q = queue.Queue()
        self._thread = None
        self._stop = threading.Event()
        self._engine = None

    def start(self):
        if not self.enabled:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        try:
            self.q.put_nowait(None)
        except:
            pass

    def say(self, text: str):
        if not self.enabled:
            return
        try:
            self.q.put_nowait(text)
        except:
            pass

    def _run(self):
        try:
            self._engine = pyttsx3.init()
            # slightly faster feels better
            rate = self._engine.getProperty("rate")
            self._engine.setProperty("rate", int(rate * 1.05))
        except Exception:
            self._engine = None
            return
        while not self._stop.is_set():
            try:
                item = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:
                break
            try:
                self._engine.say(item)
                self._engine.runAndWait()
            except Exception:
                # swallow TTS errors to keep UI alive
                pass


class ChatGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("CodeX")
        self.geometry("1100x700")
        self.minsize(900, 600)

        # Core services
        self.settings = Settings()
        self.logger = setup_logging(self.settings.log_level)
        os.makedirs(self.settings.session_dir, exist_ok=True)

        # Chat store & memory
        self.store = ChatStore(self.settings.session_dir)
        first = self.store.list()[0] if self.store.list() else self.store.new_chat("New chat")
        self.current_chat_id = first.id
        self.memory = ChatMemory(first.path, max_messages=400)
        self.backend = get_backend(self.settings)
        self.pipeline = ChatPipeline(self.backend, self.settings, self.memory)

        # Streaming infra
        self.stream_queue = queue.Queue()
        self.streaming = False
        self._last_assistant_text: tk.Text | None = None
        self._bubble_texts: list[tuple[tk.Text, str]] = []  # (text_widget, role)

        # Voice state
        self.voice_active = False
        self.voice_thread: threading.Thread | None = None
        self.voice_device_index = tk.IntVar(value=-1)  # default device
        self.tts_enabled = tk.BooleanVar(value=True)
        self.markdown_enabled = tk.BooleanVar(value=True)

        # TTS worker (incremental speaking)
        self.tts = TTSWorker(enabled=self.tts_enabled.get())
        # buffer for incremental TTS during streaming
        self._tts_stream_buffer = ""

        # Fonts
        base = tkfont.nametofont("TkDefaultFont")
        self.font_base   = tkfont.Font(family=base.cget("family"), size=base.cget("size"))
        self.font_bold   = tkfont.Font(family=base.cget("family"), size=base.cget("size"), weight="bold")
        self.font_italic = tkfont.Font(family=base.cget("family"), size=base.cget("size"), slant="italic")
        self.font_code   = tkfont.Font(family="Courier New", size=base.cget("size"))
        self.font_h1     = tkfont.Font(family=base.cget("family"), size=int(base.cget("size"))+4, weight="bold")
        self.font_h2     = tkfont.Font(family=base.cget("family"), size=int(base.cget("size"))+2, weight="bold")
        self.font_h3     = tkfont.Font(family=base.cget("family"), size=int(base.cget("size"))+1, weight="bold")

        self._char_px = max(7, self.font_base.measure("n"))

        # Style & Layout
        self._style()
        self._layout()
        self._load_chat(self.current_chat_id)

        # Recalc sizes on resize
        self.center.bind("<Configure>", lambda e: self._resize_bubbles())

        self.after(30, self._poll)

    # ---------- Styling ----------
    def _style(self):
        self.configure(bg=BG)
        s = ttk.Style(self)
        try: s.theme_use("clam")
        except: pass
        s.configure("TFrame", background=BG)
        s.configure("TLabel", background=BG, foreground=FG)
        s.configure("Header.TLabel", background=BG, foreground=FG, font=("Segoe UI", 12, "bold"))
        s.configure("TButton", padding=4)
        s.configure("TSeparator", background=DIVIDER)

    # ---------- Layout ----------
    def _layout(self):
        # Top toggle bar
        topbar = ttk.Frame(self); topbar.pack(fill=tk.X)
        self.left_visible = tk.BooleanVar(value=True)
        self.right_visible = tk.BooleanVar(value=True)
        ttk.Button(topbar, text="☰", command=self._toggle_left).pack(side=tk.LEFT, padx=6, pady=6)
        ttk.Button(topbar, text="⚙", command=self._toggle_right).pack(side=tk.RIGHT, padx=6, pady=6)

        # Main area
        self.main = ttk.Frame(self); self.main.pack(fill=tk.BOTH, expand=True)
        self.main.grid_rowconfigure(0, weight=1)
        self.main.grid_columnconfigure(0, minsize=SIDEBAR_WIDTH, weight=0)
        self.main.grid_columnconfigure(1, weight=1)
        self.main.grid_columnconfigure(2, minsize=RIGHTBAR_WIDTH, weight=0)

        # Left, center, right
        self.leftbar = ttk.Frame(self.main);  self.leftbar.grid(row=0, column=0, sticky="nsw")
        self.center  = ttk.Frame(self.main);  self.center.grid(row=0, column=1, sticky="nsew")
        self.rightbar= ttk.Frame(self.main);  self.rightbar.grid(row=0, column=2, sticky="nse")

        self._build_left()
        self._build_center()
        self._build_right()

    # ---------- Left Sidebar ----------
    def _build_left(self):
        ttk.Label(self.leftbar, text="Chats", style="Header.TLabel").pack(anchor="w", padx=8, pady=(8,4))
        btns = ttk.Frame(self.leftbar); btns.pack(fill=tk.X, padx=8, pady=(0,6))
        ttk.Button(btns, text="+ New", command=self._new_chat).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Rename", command=self._rename_chat).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Delete", command=self._delete_chat).pack(side=tk.LEFT, padx=2)

        self._rowmap = []
        self.chat_list = tk.Listbox(
            self.leftbar, bg=BG, fg=FG, highlightthickness=0, activestyle="none",
            selectbackground=LIST_SEL, selectforeground=FG, borderwidth=1, relief="solid"
        )
        self.chat_list.pack(fill=tk.BOTH, expand=True, padx=8, pady=(6,8))
        self.chat_list.bind("<<ListboxSelect>>", self._on_select)
        self._refresh_list()

    # ---------- Center Chat Area ----------
    def _build_center(self):
        outer = ttk.Frame(self.center); outer.pack(fill=tk.BOTH, expand=True, padx=CENTER_PADDING, pady=CENTER_PADDING)
        self.chat_canvas = tk.Canvas(outer, bg=BG, highlightthickness=0, bd=0)
        self.scroll = ttk.Scrollbar(outer, command=self.chat_canvas.yview)
        self.chat_frame = ttk.Frame(self.chat_canvas)

        self.chat_frame.bind("<Configure>", lambda e: self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all")))
        self.chat_canvas.create_window((0, 0), window=self.chat_frame, anchor="nw")
        self.chat_canvas.configure(yscrollcommand=self.scroll.set)
        self.chat_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.scroll.pack(side=tk.RIGHT, fill=tk.Y)

        # Input bar
        bottom = ttk.Frame(self.center); bottom.pack(side=tk.BOTTOM, fill=tk.X, padx=CENTER_PADDING, pady=(0, CENTER_PADDING))
        self.input_var = tk.StringVar()
        self.input_entry = ttk.Entry(bottom, textvariable=self.input_var)
        self.input_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.input_entry.bind("<Return>", lambda e: self.on_send())

        ttk.Button(bottom, text="Send", command=self.on_send).pack(side=tk.LEFT, padx=6)
        self.stop_btn = ttk.Button(bottom, text="Stop", command=self.on_stop, state="disabled")
        self.stop_btn.pack(side=tk.LEFT, padx=6)

        # Voice toggle
        self.voice_btn = ttk.Button(bottom, text="🎙 Voice", command=self.toggle_voice)
        self.voice_btn.pack(side=tk.LEFT)
        self.voice_status = ttk.Label(bottom, text="")
        self.voice_status.pack(side=tk.LEFT, padx=8)

    # ---------- Right Sidebar ----------
    def _build_right(self):
        ttk.Label(self.rightbar, text="Settings", style="Header.TLabel").pack(anchor="w", padx=8, pady=(8,6))

        row = ttk.Frame(self.rightbar); row.pack(fill=tk.X, padx=8, pady=4)
        ttk.Label(row, text="Model Path").pack(anchor="w")
        self.model_var = tk.StringVar(value=self.settings.model_path)
        ttk.Entry(row, textvariable=self.model_var, width=38).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(row, text="Browse", command=self._browse_model).pack(side=tk.LEFT, padx=6)

        self.temp_var = tk.DoubleVar(value=self.settings.temperature)
        self.top_p_var = tk.DoubleVar(value=self.settings.top_p)
        self.max_tokens_var = tk.IntVar(value=self.settings.max_tokens)

        def param(label, var):
            r = ttk.Frame(self.rightbar); r.pack(fill=tk.X, padx=8, pady=4)
            ttk.Label(r, text=label).pack(side=tk.LEFT)
            ttk.Entry(r, textvariable=var, width=8).pack(side=tk.LEFT, padx=6)

        param("Temperature", self.temp_var)
        param("Top-p", self.top_p_var)
        param("Max tokens", self.max_tokens_var)

        # Voice input device (optional)
        if HAVE_VOSK:
            dev_row = ttk.Frame(self.rightbar); dev_row.pack(fill=tk.X, padx=8, pady=(8,2))
            ttk.Label(dev_row, text="Mic Device Index").pack(side=tk.LEFT)
            ttk.Entry(dev_row, textvariable=self.voice_device_index, width=6).pack(side=tk.LEFT, padx=6)

        # Toggles
        ttk.Checkbutton(self.rightbar, text="Enable Markdown", variable=self.markdown_enabled).pack(anchor="w", padx=8, pady=(6,2))
        ttk.Checkbutton(self.rightbar, text="Enable TTS", variable=self.tts_enabled, command=self._toggle_tts).pack(anchor="w", padx=8, pady=(0,6))

        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(self.rightbar, textvariable=self.status_var).pack(anchor="w", padx=8, pady=8)

    def _toggle_tts(self):
        self.tts.enabled = bool(self.tts_enabled.get())
        if self.tts.enabled:
            self.tts.start()
        else:
            self.tts.stop()

    # ---------- Sidebar Toggles ----------
    def _toggle_left(self):  self.left_visible.set(not self.left_visible.get()); self._refresh_layout()
    def _toggle_right(self): self.right_visible.set(not self.right_visible.get()); self._refresh_layout()

    def _refresh_layout(self):
        for i in (0, 1, 2): self.main.grid_columnconfigure(i, minsize=0, weight=0)
        for w in (self.leftbar, self.center, self.rightbar): w.grid_forget()
        col = 0
        if getattr(self, "left_visible", tk.BooleanVar(value=True)).get():
            self.leftbar.grid(row=0, column=col, sticky="nsw"); self.main.grid_columnconfigure(col, minsize=SIDEBAR_WIDTH); col += 1
        self.center.grid(row=0, column=col, sticky="nsew"); self.main.grid_columnconfigure(col, weight=1); col += 1
        if getattr(self, "right_visible", tk.BooleanVar(value=True)).get():
            self.rightbar.grid(row=0, column=col, sticky="nse"); self.main.grid_columnconfigure(col, minsize=RIGHTBAR_WIDTH)
        self.after(10, self._resize_bubbles)

    # ---------- Chat Management ----------
    def _load_chat(self, chat_id):
        meta = self.store.get(chat_id)
        self.current_chat_id = chat_id
        self.memory.set_path(meta.path)
        self.memory.load()
        self._render_all()
        self._refresh_list()

    def _new_chat(self):
        meta = self.store.new_chat("New chat")
        self._load_chat(meta.id)

    def _rename_chat(self):
        sel = self.chat_list.curselection()
        if not sel: return
        idx = sel[0]; chat_id = self._rowmap[idx]
        if chat_id is None: return
        meta = self.store.get(chat_id)
        new_name = simpledialog.askstring("Rename chat", "New name:", initialvalue=meta.name, parent=self)
        if new_name: self.store.rename(chat_id, new_name); self._refresh_list()

    def _delete_chat(self):
        sel = self.chat_list.curselection()
        if not sel: return
        idx = sel[0]; chat_id = self._rowmap[idx]
        if chat_id is None: return
        if messagebox.askyesno("Delete chat", "Delete this chat?"):
            self.store.delete(chat_id)
            items = self.store.list()
            self._load_chat(items[0].id if items else self.store.new_chat("New chat").id)

    def _on_select(self, e):
        sel = self.chat_list.curselection()
        if not sel: return
        idx = sel[0]; chat_id = self._rowmap[idx]
        if chat_id is None:
            self.chat_list.selection_clear(0, tk.END); return
        self._load_chat(chat_id)

    def _refresh_list(self):
        self.chat_list.delete(0, tk.END); self._rowmap = []
        items = self.store.list()
        for i, m in enumerate(items):
            self.chat_list.insert(tk.END, m.name); self._rowmap.append(m.id)
            if i < len(items) - 1:
                self.chat_list.insert(tk.END, "────────────"); self._rowmap.append(None)
        try:
            idx = self._rowmap.index(self.current_chat_id)
            self.chat_list.select_set(idx); self.chat_list.see(idx)
        except ValueError: pass

    # ---------- Markdown rendering ----------
    def _render_markdown_into(self, textw: tk.Text, md: str):
        if not self.markdown_enabled.get():
            textw.configure(state="normal"); textw.delete("1.0", tk.END)
            textw.insert("1.0", md); textw.configure(state="disabled")
            self._fit_height(textw)
            return

        textw.configure(state="normal"); textw.delete("1.0", tk.END)
        textw.tag_configure("base", font=self.font_base, foreground=ASSIST_FG)
        textw.tag_configure("bold", font=self.font_bold)
        textw.tag_configure("italic", font=self.font_italic)
        textw.tag_configure("code", font=self.font_code, background="#f5f5f5")
        textw.tag_configure("h1", font=self.font_h1)
        textw.tag_configure("h2", font=self.font_h2)
        textw.tag_configure("h3", font=self.font_h3)
        textw.tag_configure("bullet", lmargin1=18, lmargin2=36)
        textw.tag_configure("number", lmargin1=18, lmargin2=36)
        textw.tag_configure("para", spacing1=2, spacing3=6)

        lines = md.splitlines()
        bullet_regex = re.compile(r"^\s*([*-+])\s+")
        number_regex = re.compile(r"^\s*(\d+)[.)]\s+")

        def insert_inline(text, extra_tags=()):
            textw.insert(tk.END, text, ("base",)+tuple(extra_tags))
            start_idx = textw.index("insert - %dc" % len(text))
            for m in re.finditer(r"`([^`]+)`", text):
                a = f"{start_idx}+{m.start()}c"; b = f"{start_idx}+{m.end()}c"; textw.tag_add("code", a, b)
            for m in re.finditer(r"\*\*([^*]+)\*\*", text):
                a = f"{start_idx}+{m.start()}c"; b = f"{start_idx}+{m.end()}c"; textw.tag_add("bold", a, b)
            for m in re.finditer(r"(?<!\*)\*([^*]+)\*(?!\*)", text):
                a = f"{start_idx}+{m.start()}c"; b = f"{start_idx}+{m.end()}c"; textw.tag_add("italic", a, b)

        for raw in lines:
            if raw.startswith("### "): insert_inline(raw[4:], ("h3","para")); textw.insert(tk.END, "\n")
            elif raw.startswith("## "): insert_inline(raw[3:], ("h2","para")); textw.insert(tk.END, "\n")
            elif raw.startswith("# "):  insert_inline(raw[2:], ("h1","para")); textw.insert(tk.END, "\n")
            elif bullet_regex.match(raw):
                textw.insert(tk.END, "• ", ("bullet",)); insert_inline(bullet_regex.sub("", raw), ("bullet",)); textw.insert(tk.END, "\n")
            elif number_regex.match(raw):
                num = number_regex.match(raw).group(1)
                textw.insert(tk.END, f"{num}. ", ("number",)); insert_inline(number_regex.sub("", raw), ("number",)); textw.insert(tk.END, "\n")
            else:
                insert_inline(raw, ("para",)); textw.insert(tk.END, "\n")
        textw.configure(state="disabled"); self._fit_height(textw)

    # ---------- Sizing helpers ----------
    def _usable_center_pixels(self) -> int:
        w = max(self.center.winfo_width(), 400)
        return max(300, w - 2 * BUBBLE_SIDE_PAD - 40)

    def _chars_for_pixels(self, px: int) -> int:
        return max(20, int(px / self._char_px))

    def _target_width_px(self, role: str, content: str) -> int:
        usable = self._usable_center_pixels()
        if role == "assistant":
            return max(ASSIST_MIN_PX, min(ASSIST_MAX_PX, usable))
        content_px = self.font_base.measure(content) + 2 * BUBBLE_TXT_PADX + 24
        return max(USER_MIN_PX, min(USER_MAX_PX, min(usable, content_px)))

    def _fit_height(self, textw: tk.Text):
        try:
            textw.update_idletasks()
            lines = textw.count("1.0", "end-1c", "displaylines")[0]
        except Exception:
            lines = int(textw.index("end-1c").split(".")[0])
        lines = max(1, min(lines, 30))
        textw.configure(height=lines)

    def _resize_bubbles(self):
        for t, role in self._bubble_texts:
            try:
                t.configure(state="normal"); content = t.get("1.0", "end-1c"); t.configure(state="disabled")
                px = self._target_width_px(role, content)
                t.configure(width=self._chars_for_pixels(px))
                self._fit_height(t)
            except tk.TclError:
                pass

    # ---------- Chat Display ----------
    def _make_bubble(self, role: str, text: str):
        row = ttk.Frame(self.chat_frame)
        row.pack(fill=tk.X, pady=BUBBLE_PADY, padx=BUBBLE_SIDE_PAD, anchor="e" if role=="assistant" else "w")
        bg, fg = (ASSIST_BG, ASSIST_FG) if role=="assistant" else (USER_BG, USER_FG)
        holder = tk.Frame(row, bg=bg, bd=0, highlightthickness=0); holder.pack(anchor="w")

        px = self._target_width_px(role, text); width_chars = self._chars_for_pixels(px)
        t = tk.Text(holder, bg=bg, fg=fg, wrap="word", relief="flat",
                    highlightthickness=0, width=width_chars, height=1,
                    padx=BUBBLE_TXT_PADX, pady=BUBBLE_TXT_PADY)
        t.tag_configure("base", foreground=fg, font=self.font_base)
        t.insert("1.0", text, ("base",)); t.configure(state="disabled"); t.pack()
        self._fit_height(t)

        self._bubble_texts.append((t, role))
        self.chat_canvas.yview_moveto(1.0)
        return t

    def _render_all(self):
        for c in self.chat_frame.winfo_children(): c.destroy()
        self._bubble_texts.clear(); self._last_assistant_text = None
        for m in self.memory.messages:
            t = self._make_bubble(m["role"], m["content"])
            if m["role"] == "assistant":
                self._render_markdown_into(t, m["content"])
                self._last_assistant_text = t
        self.chat_canvas.yview_moveto(1.0); self._resize_bubbles()

    # ---------- Actions ----------
    def _browse_model(self):
        path = filedialog.askopenfilename(
            title="Select GGUF model", initialdir=os.path.abspath("data/models"),
            filetypes=[("GGUF files", "*.gguf"), ("All files", "*.*")]
        )
        if path:
            self.model_var.set(path)
            messagebox.showinfo("Model path set","Updated model path. Edit .env to persist; restart app to reload model.")

    def on_send(self):
        if self.streaming: return
        txt = self.input_var.get().strip()
        if not txt: return
        self._send_text(txt)
        self.input_var.set("")

    def _send_text(self, txt: str):
        # Refresh params
        self.settings.temperature = float(self.temp_var.get())
        self.settings.top_p = float(self.top_p_var.get())
        self.settings.max_tokens = int(self.max_tokens_var.get())

        # User bubble
        self._make_bubble("user", txt)

        # Assistant bubble to stream into
        self._last_assistant_text = self._make_bubble("assistant", "")

        # Auto-name chat
        meta = self.store.get(self.current_chat_id)
        if meta and (meta.name == "New chat" or meta.name.strip()==""):
            self.store.rename(meta.id, txt[:50]); self._refresh_list()

        self.status_var.set("Generating..."); self.stop_btn.config(state="normal")
        self.streaming = True
        self._tts_stream_buffer = ""  # reset TTS incremental buffer
        if self.tts_enabled.get():
            self.tts.start()
        threading.Thread(target=self._worker, args=(txt,), daemon=True).start()

    def on_stop(self):
        if self.streaming: self.streaming = False; self.status_var.set("Stopping...")

    # ---------- Model Streaming ----------
    def _worker(self, user_text):
        try:
            for tok in self.pipeline.stream_reply(
                user_text, temperature=self.settings.temperature,
                top_p=self.settings.top_p, max_tokens=self.settings.max_tokens
            ):
                if not self.streaming: break
                if self._last_assistant_text is not None:
                    self._last_assistant_text.configure(state="normal")
                    self._last_assistant_text.insert(tk.END, tok, ("base",))
                    self._last_assistant_text.configure(state="disabled")
                    self._fit_height(self._last_assistant_text)
                self.chat_canvas.yview_moveto(1.0)

                # ---------- Incremental TTS: speak by sentences ----------
                if self.tts_enabled.get():
                    self._tts_stream_buffer += tok
                    chunks, rest = split_into_spoken_chunks(self._tts_stream_buffer)
                    for ch in chunks:
                        self.tts.say(ch)
                    self._tts_stream_buffer = rest
        except Exception as e:
            if self._last_assistant_text is not None:
                self._last_assistant_text.configure(state="normal")
                self._last_assistant_text.insert(tk.END, f"\n[Error] {e}\n", ("base",))
                self._last_assistant_text.configure(state="disabled"); self._fit_height(self._last_assistant_text)
        finally:
            # Flush any remaining buffer to TTS
            if self.tts_enabled.get() and self._tts_stream_buffer.strip():
                self.tts.say(self._tts_stream_buffer.strip())
                self._tts_stream_buffer = ""

            # Final markdown (optional)
            if self._last_assistant_text is not None:
                final = self._last_assistant_text.get("1.0", "end-1c")
                self._render_markdown_into(self._last_assistant_text, final)

            self.store.touch(self.current_chat_id)
            self.streaming = False
            self.stream_queue.put("__END__")

    # ---------- Voice control ----------
    def toggle_voice(self):
        if self.voice_active:
            self.voice_active = False
            self.voice_status.config(text="Stopped")
            self.voice_btn.config(text="🎙 Voice")
            return

        if not HAVE_VOSK:
            messagebox.showerror(
                "Voice unavailable",
                "Install voice deps:\n\npip install vosk pyaudio pyttsx3\n\n"
                "And download a Vosk model to:\n  data/vosk/en-us"
            )
            return

        # Verify model directory
        model_dir = Path(ENV_VOSK_MODEL)
        if not model_dir.exists():
            messagebox.showerror("Vosk model missing",
                                 f"Vosk model not found at:\n{model_dir}\n\n"
                                 "Unzip a Vosk English model (e.g., vosk-model-small-en-us-0.15) into that path.")
            return

        self.voice_active = True
        self.voice_status.config(text="Listening…")
        self.voice_btn.config(text="⏹ Stop")
        self.voice_thread = threading.Thread(target=self._voice_loop, args=(model_dir,), daemon=True)
        self.voice_thread.start()

    def _voice_loop(self, model_dir: Path):
        """
        Continuous listening using Vosk with a simple silence-based endpointer:
        - Keep track of partial hypothesis growth; if no growth for SILENCE_TIMEOUT_S, finalize utterance.
        """
        try:
            model = vosk.Model(str(model_dir))
            rec = vosk.KaldiRecognizer(model, VOSK_SAMPLE_RATE)
            pa = pyaudio.PyAudio()

            device_index = None if self.voice_device_index.get() < 0 else int(self.voice_device_index.get())

            stream = pa.open(format=pyaudio.paInt16,
                             channels=1,
                             rate=VOSK_SAMPLE_RATE,
                             input=True,
                             input_device_index=device_index,
                             frames_per_buffer=VOSK_CHUNK_SAMPLES)
            stream.start_stream()

            last_partial = ""
            last_change_time = time.time()

            def finalize_current():
                nonlocal last_partial
                text = last_partial.strip()
                if text:
                    print("VOSK (final by timeout):", text)
                    self.after(0, lambda t=text: self._send_text(t))
                last_partial = ""

            while self.voice_active:
                data = stream.read(VOSK_CHUNK_SAMPLES, exception_on_overflow=False)
                if rec.AcceptWaveform(data):
                    try:
                        j = json.loads(rec.Result())
                        text = (j.get("text") or "").strip()
                        print("VOSK final:", text)
                    except Exception as e:
                        print("VOSK parse error:", e)
                        text = ""
                    if text:
                        self.after(0, lambda t=text: self._send_text(t))
                    last_partial = ""
                    last_change_time = time.time()
                else:
                    try:
                        part = json.loads(rec.PartialResult()).get("partial","").strip()
                    except Exception:
                        part = ""
                    if part and part != last_partial:
                        print("VOSK partial:", part)
                        last_partial = part
                        last_change_time = time.time()
                    # if we've had no new partial for a bit, treat as utterance end
                    if last_partial and (time.time() - last_change_time) > SILENCE_TIMEOUT_S:
                        finalize_current()
                        last_change_time = time.time()

            # Clean up
            stream.stop_stream(); stream.close(); pa.terminate()

            # If we stopped while having a pending partial, flush it
            if last_partial:
                self.after(0, lambda t=last_partial.strip(): self._send_text(t))

        except Exception as e:
            self.after(0, lambda: messagebox.showerror("Voice error", str(e)))
        finally:
            self.after(0, lambda: (self.voice_btn.config(text="🎙 Voice"), self.voice_status.config(text="")))

    # ---------- Poller ----------
    def _poll(self):
        try:
            while True:
                it = self.stream_queue.get_nowait()
                if it == "__END__":
                    self.stop_btn.config(state="disabled")
                    self.status_var.set("Ready")
        except queue.Empty:
            pass
        self.after(30, self._poll)

    # ---------- Sidebar Toggles ----------
    def _toggle_left(self):
        self.left_visible.set(not self.left_visible.get())
        self._refresh_layout()

    def _toggle_right(self):
        self.right_visible.set(not self.right_visible.get())
        self._refresh_layout()

    def _refresh_layout(self):
        for i in (0, 1, 2):
            self.main.grid_columnconfigure(i, minsize=0, weight=0)
        for w in (self.leftbar, self.center, self.rightbar):
            w.grid_forget()
        col = 0
        if self.left_visible.get():
            self.leftbar.grid(row=0, column=col, sticky="nsw")
            self.main.grid_columnconfigure(col, minsize=SIDEBAR_WIDTH, weight=0)
            col += 1
        self.center.grid(row=0, column=col, sticky="nsew")
        self.main.grid_columnconfigure(col, weight=1)
        col += 1
        if self.right_visible.get():
            self.rightbar.grid(row=0, column=col, sticky="nse")
            self.main.grid_columnconfigure(col, minsize=RIGHTBAR_WIDTH, weight=0)
        self.after(10, self._resize_bubbles)

    # ---------- TTS (legacy single-shot; kept for completeness) ----------
    def _speak(self, text: str):
        # Not used directly now; we use TTSWorker.say() incrementally.
        pass

if __name__ == "__main__":
    ChatGUI().mainloop()
