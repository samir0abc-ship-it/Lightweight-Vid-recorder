"""The recorder's window."""

import ctypes
import json
import logging
import os
import queue
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from ctypes import wintypes
from logging.handlers import RotatingFileHandler
from tkinter import filedialog, messagebox, ttk

from . import APP_NAME, VERSION
from . import winapi as api

log = logging.getLogger(__name__)

HOME = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "LiteReco")
CONFIG = os.path.join(HOME, "settings.json")
# Where version 1, which had another name, kept its settings. Only ever read.
OLD_CONFIG = os.path.join(os.path.dirname(HOME), "HalkaRecorder", "settings.json")

BG, PANEL, LINE = "#16181d", "#20242c", "#343a46"
TEXT, DIM = "#eceff4", "#9aa3b2"
RED, GREEN, AMBER, BLUE = "#e5484d", "#3fb67f", "#e2a336", "#5b9bf3"

SIZES = {"Auto (1080p tak)": 1080, "720p (chhoti file)": 720, "Screen jitna": 0}
RATES = {"30 fps": 30, "15 fps (sabse halka)": 15, "24 fps": 24, "60 fps": 60}
LOOKS = {"Normal": "normal", "Chhoti file": "small", "Sabse saaf": "best"}
MIC_OFF, MIC_DEFAULT = "Mic band", "Windows wala mic"
PICK_AREA = "Area chuno…"

DEFAULTS = {"size": "Auto (1080p tak)", "fps": "30 fps", "quality": "Normal",
            "system": True, "mic": MIC_OFF, "pointer": True, "folder": "",
            "force_cpu": False, "force_gdi": False}


def load_config():
    cfg = dict(DEFAULTS)
    old = not os.path.exists(CONFIG) and os.path.exists(OLD_CONFIG)
    try:
        with open(OLD_CONFIG if old else CONFIG, encoding="utf-8") as f:
            saved = json.load(f)
        cfg.update({k: v for k, v in saved.items()
                    if k in DEFAULTS and type(v) is type(DEFAULTS[k])})
    except (OSError, ValueError, AttributeError):
        pass
    if old and os.path.basename(os.path.normpath(cfg["folder"])) == "Halka Recorder":
        cfg["folder"] = ""          # the old default, so use the new one
    if cfg["size"].startswith("720p"):
        cfg["size"] = "720p (chhoti file)"      # its label has changed once
    for key, table in (("size", SIZES), ("fps", RATES), ("quality", LOOKS)):
        if cfg[key] not in table:
            cfg[key] = DEFAULTS[key]
    return cfg


def clock_text(seconds):
    s = int(seconds)
    h, m = s // 3600, s // 60 % 60
    return f"{h}:{m:02}:{s % 60:02}" if h else f"{m:02}:{s % 60:02}"


class Hotkeys(threading.Thread):
    """Ctrl+Alt+R starts and stops, Ctrl+Alt+P pauses, from any app."""

    KEYS = {1: ("record", ord("R")), 2: ("pause", ord("P"))}

    def __init__(self, post):
        super().__init__(name="hotkeys", daemon=True)
        self.post = post
        self.missing = []
        self.thread_id = 0

    def run(self):
        self.thread_id = api.kernel32.GetCurrentThreadId()
        window = api.message_window()
        for i, (_name, key) in self.KEYS.items():
            if not api.user32.RegisterHotKey(window, i, 0x4003, key):
                self.missing.append(f"Ctrl+Alt+{chr(key)}")
        if self.missing:
            self.post("hotkeys", self.missing)
        msg = wintypes.MSG()
        while api.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and msg.wParam in self.KEYS:
                self.post("key", self.KEYS[msg.wParam][0])
        for i in self.KEYS:
            api.user32.UnregisterHotKey(window, i)

    def close(self):
        if self.thread_id:
            api.user32.PostThreadMessageW(self.thread_id, 0x0012, 0, 0)


class AreaPicker(tk.Toplevel):
    """Dims one screen and lets the person drag a box on it."""

    def __init__(self, root, monitor, done):
        super().__init__(root)
        self.monitor, self.done, self.origin = monitor, done, None
        self.overrideredirect(True)
        self.geometry(f"{monitor.width}x{monitor.height}+{monitor.left}+{monitor.top}")
        self.attributes("-alpha", 0.45)
        self.attributes("-topmost", True)
        self.canvas = tk.Canvas(self, bg="black", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.create_text(
            monitor.width // 2, 60, fill="white", font=("Segoe UI", 16, "bold"),
            text="Mouse se kheench kar area chuno. Esc dabane par wapas.")
        self.box = self.canvas.create_rectangle(0, 0, 0, 0, outline=RED, width=3,
                                                fill="#ffffff")
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.bind("<Escape>", lambda _e: self._finish(None))
        self.focus_force()
        self.grab_set()

    def _press(self, e):
        self.origin = (e.x, e.y)

    def _corners(self, e):
        x0, y0 = self.origin
        x1 = min(max(e.x, 0), self.monitor.width)
        y1 = min(max(e.y, 0), self.monitor.height)
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    def _drag(self, e):
        if self.origin:
            self.canvas.coords(self.box, *self._corners(e))

    def _release(self, e):
        if not self.origin:
            return
        l, t, r, b = self._corners(e)
        if r - l < 128 or b - t < 128:
            self.origin = None
            self.canvas.coords(self.box, 0, 0, 0, 0)
            return
        m = self.monitor
        self._finish((m.left + l, m.top + t, m.left + r, m.top + b))

    def _finish(self, region):
        self.grab_release()
        self.destroy()
        self.done(region)


class App:
    def __init__(self):
        self.cfg = load_config()
        if not os.path.isdir(self.cfg["folder"]):
            self.cfg["folder"] = os.path.join(api.videos_dir(), APP_NAME)
        self.events = queue.Queue()
        self.state = "idle"         # idle, opening, recording, saving
        self.rec = None
        self.testing = False
        self.closing = False
        self.region = None
        self.saved_path = None
        self.cpu_mark = (0.0, 0.0)
        self.cpu_now = 0.0
        self.ticks = 0

        self.root = root = tk.Tk()
        root.withdraw()
        root.title(APP_NAME)
        root.configure(bg=BG)
        root.resizable(False, False)
        try:
            root.iconbitmap(default=os.path.join(os.path.dirname(__file__), "icon.ico"))
        except tk.TclError:
            pass
        self.scale = root.winfo_fpixels("1i") / 96
        self._style()
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.update_idletasks()
        x = (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2
        y = (root.winfo_screenheight() - root.winfo_reqheight()) // 3
        root.geometry(f"+{x}+{y}")
        root.deiconify()
        root.update()
        self.hidden = api.hide_from_capture(root.winfo_id())
        self.hotkeys = Hotkeys(self.post)
        self.hotkeys.start()
        threading.Thread(target=self._warm_up, name="warm-up", daemon=True).start()
        self._refresh_monitors()
        self._show_state()
        root.after(150, self._poll)

    # -- look ------------------------------------------------------------------------

    def px(self, n):
        return round(n * self.scale)

    def _style(self):
        st = ttk.Style(self.root)
        st.theme_use("clam")
        st.configure(".", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        st.configure("Card.TFrame", background=PANEL)
        st.configure("Card.TLabel", background=PANEL, foreground=DIM)
        st.configure("Dim.TLabel", background=BG, foreground=DIM, font=("Segoe UI", 9))
        st.configure("Name.TLabel", background=BG, foreground=DIM,
                     font=("Segoe UI", 10, "bold"))
        st.configure("Time.TLabel", background=BG, font=("Segoe UI", 30, "bold"))
        st.configure("TCombobox", fieldbackground=BG, background=LINE, foreground=TEXT,
                     arrowcolor=TEXT, bordercolor=LINE, lightcolor=BG, darkcolor=BG,
                     selectbackground=BG, selectforeground=TEXT, padding=self.px(4),
                     arrowsize=self.px(16))
        st.map("TCombobox", fieldbackground=[("disabled", PANEL), ("readonly", BG)],
               foreground=[("disabled", DIM)], selectbackground=[("readonly", BG)],
               selectforeground=[("disabled", DIM), ("readonly", TEXT)],
               background=[("disabled", PANEL)])
        for option, value in (("background", BG), ("foreground", TEXT),
                              ("selectBackground", BLUE), ("selectForeground", "white"),
                              ("font", ("Segoe UI", 10))):
            self.root.option_add(f"*TCombobox*Listbox.{option}", value)

    def _button(self, parent, text, command, color=LINE, size=10, bold=False):
        return tk.Button(parent, text=text, command=command, bg=color, fg="white",
                         activebackground=color, activeforeground="white",
                         disabledforeground="#747c8a", relief="flat", bd=0,
                         highlightthickness=0, cursor="hand2",
                         font=("Segoe UI", size, "bold" if bold else "normal"),
                         padx=self.px(12), pady=self.px(6))

    def _build(self):
        p = self.px
        main = ttk.Frame(self.root, padding=(p(18), p(12), p(18), p(12)))
        main.pack()
        ttk.Label(main, text=APP_NAME, style="Name.TLabel", anchor="center").pack(fill="x")
        self.time = ttk.Label(main, text="00:00", style="Time.TLabel", anchor="center")
        self.time.pack(fill="x")
        self.state_text = tk.Label(main, bg=BG, fg=DIM, font=("Segoe UI", 10),
                                   wraplength=p(370))
        self.state_text.pack(fill="x", pady=(0, p(10)))

        row = ttk.Frame(main)
        row.pack(fill="x", pady=(0, p(12)))
        row.columnconfigure((0, 1), weight=1, uniform="b")
        self.b_record = self._button(row, "●  Record", self.toggle, RED, 13, True)
        self.b_record.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.b_pause = self._button(row, "❚❚  Pause", self.toggle_pause, LINE, 12, True)
        self.b_stop = self._button(row, "■  Stop", self.toggle, RED, 12, True)

        card = ttk.Frame(main, style="Card.TFrame", padding=p(12))
        card.pack(fill="x")
        card.columnconfigure(1, weight=1)
        self.inputs = []

        def combo(r, label, values, value, changed, before=None):
            ttk.Label(card, text=label, style="Card.TLabel").grid(
                row=r, column=0, sticky="w", pady=p(4), padx=(0, p(12)))
            c = ttk.Combobox(card, values=values, state="readonly", width=28,
                             font=("Segoe UI", 10),
                             postcommand=before or "")
            c.set(value)
            c.grid(row=r, column=1, sticky="ew", pady=p(4))
            c.bind("<<ComboboxSelected>>", lambda _e: (c.selection_clear(), changed(c)))
            c.bind("<MouseWheel>", lambda _e: "break")
            self.inputs.append(c)
            return c

        def check(r, label, key):
            var = tk.BooleanVar(value=self.cfg[key])
            c = tk.Checkbutton(card, text=label, variable=var, bg=PANEL, fg=TEXT,
                               activebackground=PANEL, activeforeground=TEXT,
                               selectcolor=BG, disabledforeground=DIM, bd=0,
                               highlightthickness=0, font=("Segoe UI", 10),
                               command=lambda: self._set(key, var.get()))
            c.grid(row=r, column=1, sticky="w", pady=p(3))
            self.inputs.append(c)

        self.c_screen = combo(0, "Kya record karna hai", [], "", self._screen_chosen,
                              self._refresh_monitors)
        combo(1, "Size", list(SIZES), self.cfg["size"],
              lambda c: self._set("size", c.get()))
        combo(2, "FPS", list(RATES), self.cfg["fps"], lambda c: self._set("fps", c.get()))
        combo(3, "Quality", list(LOOKS), self.cfg["quality"],
              lambda c: self._set("quality", c.get()))
        self.c_mic = combo(4, "Mic", [MIC_OFF, MIC_DEFAULT], self.cfg["mic"],
                           lambda c: self._set("mic", c.get()), self._refresh_mics)
        check(5, "PC ki awaaz record karo", "system")
        check(6, "Mouse ka arrow dikhao", "pointer")

        place = ttk.Frame(main)
        place.pack(fill="x", pady=(p(10), 0))
        self.folder = ttk.Label(place, style="Dim.TLabel", width=34)
        self.folder.pack(side="left", fill="x", expand=True)
        self._button(place, "Kholo", self.open_folder, size=9).pack(side="right")
        self.b_folder = self._button(place, "Badlo", self.choose_folder, size=9)
        self.b_folder.pack(side="right", padx=p(6))

        foot = ttk.Frame(main)
        foot.pack(fill="x", pady=(p(8), 0))
        self.stats = tk.Label(foot, bg=BG, fg=DIM, font=("Segoe UI", 9), anchor="w",
                              justify="left")
        self.stats.pack(side="left", fill="x", expand=True)
        self.b_test = self._button(foot, "10 sec test", self.test, size=9)
        self.b_test.pack(side="right")
        self.meter = tk.Canvas(main, height=p(4), bg=PANEL, highlightthickness=0)
        self.meter.pack(fill="x", pady=(p(10), p(4)))
        self.level = self.meter.create_rectangle(0, 0, 0, p(4), fill=GREEN, width=0)
        self.level_width = -1
        ttk.Label(main, style="Dim.TLabel", anchor="center",
                  text="Ctrl+Alt+R: record / stop     Ctrl+Alt+P: pause").pack(fill="x")
        self._show_folder()

    def _show_folder(self):
        path = self.cfg["folder"]
        self.folder["text"] = path if len(path) <= 36 else "…" + path[-35:]

    def say(self, text, color=DIM):
        self.state_text.configure(text=text, fg=color)

    def _show_state(self):
        busy = self.state != "idle"
        for c in self.inputs + [self.b_test, self.b_folder]:
            ready = "readonly" if isinstance(c, ttk.Combobox) else "normal"
            c["state"] = "disabled" if busy else ready
        if self.state == "recording":
            self.b_record.grid_remove()
            self.b_pause.grid(row=0, column=0, sticky="ew", padx=(0, self.px(4)))
            self.b_stop.grid(row=0, column=1, sticky="ew", padx=(self.px(4), 0))
        else:
            self.b_pause.grid_remove()
            self.b_stop.grid_remove()
            self.b_record.grid()
            self.b_record["state"] = "disabled" if busy else "normal"

    # -- settings --------------------------------------------------------------------

    def _set(self, key, value):
        self.cfg[key] = value
        self._save_config()

    def _save_config(self):
        try:
            os.makedirs(HOME, exist_ok=True)
            with open(CONFIG, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=1)
        except OSError as exc:
            log.warning("settings not saved: %s", exc)

    def _refresh_monitors(self):
        self.monitors = api.list_monitors()
        names = [f"Poori screen {i + 1} ({m.width}x{m.height})"
                 for i, m in enumerate(self.monitors)]
        areas = [PICK_AREA] if len(names) == 1 else [
            f"{PICK_AREA} (screen {i + 1})" for i in range(len(names))]
        self.c_screen["values"] = names + areas
        if self.region is None and self.c_screen.get() not in names and names:
            self.c_screen.set(names[0])

    def _screen_chosen(self, combo):
        i, n = combo.current(), len(self.monitors)
        self.region = None
        if i < n:
            return
        monitor = self.monitors[i - n]
        self.root.withdraw()
        self.root.after(200, lambda: AreaPicker(
            self.root, monitor, lambda r: self._area_done(i - n, r)))

    def _area_done(self, index, region):
        self.root.deiconify()
        if region is None:
            self.c_screen.current(0)
            return
        self.region = (index, region)
        l, t, r, b = region
        self.c_screen.set(f"Chuna hua area ({r - l}x{b - t})")

    def _refresh_mics(self):
        from .audio import list_mics
        try:
            self.c_mic["values"] = [MIC_OFF, MIC_DEFAULT] + list_mics()
        except Exception:
            log.exception("listing microphones")

    def choose_folder(self):
        path = filedialog.askdirectory(parent=self.root, initialdir=self.cfg["folder"])
        if path:
            self._set("folder", os.path.normpath(path))
            self._show_folder()

    def open_folder(self):
        if self.saved_path and os.path.exists(self.saved_path):
            subprocess.Popen(f'explorer /select,"{self.saved_path}"')
            return
        try:
            os.makedirs(self.cfg["folder"], exist_ok=True)
            os.startfile(self.cfg["folder"])
        except OSError as exc:
            self.say(f"Folder nahi khula: {exc}", AMBER)

    # -- recording -------------------------------------------------------------------

    def post(self, kind, value=None):
        self.events.put((kind, value))

    def _warm_up(self):
        """Load the heavy parts now, so that Record starts at once."""
        try:
            from . import engine
            from .encoder import pick
            m = self.monitors[0] if getattr(self, "monitors", None) else api.list_monitors()[0]
            size = engine.fit(m.width, m.height, SIZES[self.cfg["size"]])
            choice, _ = pick(*size, RATES[self.cfg["fps"]], LOOKS[self.cfg["quality"]],
                             self.cfg["force_cpu"])
            try:
                import dxcam  # noqa: F401
            except Exception as exc:
                log.warning("dxcam did not load: %s", exc)
            self.post("warm", choice)
        except Exception as exc:
            log.exception("warm-up")
            self.post("failed", str(exc))

    def toggle(self):
        if self.state == "idle":
            self._begin()
        elif self.state == "recording":
            self._end()

    def test(self):
        if self.state == "idle":
            self._begin(testing=True)

    def _begin(self, testing=False):
        from .engine import Recorder, Settings
        self._refresh_monitors()
        if not self.monitors:
            self.say("Koi screen nahi mili", AMBER)
            return
        cfg = self.cfg
        if self.region is not None and self.region[0] < len(self.monitors):
            monitor, region = self.monitors[self.region[0]], self.region[1]
        else:
            monitor, region = self.monitors[max(self.c_screen.current(), 0)
                                            % len(self.monitors)], None
        mic = {MIC_OFF: None, MIC_DEFAULT: ""}.get(cfg["mic"], cfg["mic"])
        settings = Settings(
            monitor=monitor, region=region, max_height=SIZES[cfg["size"]],
            fps=RATES[cfg["fps"]], quality=LOOKS[cfg["quality"]], pointer=cfg["pointer"],
            system_audio=cfg["system"], mic=mic, force_cpu=cfg["force_cpu"],
            force_gdi=cfg["force_gdi"])
        try:
            if testing:
                path = os.path.join(tempfile.gettempdir(), f"litereco-test-{os.getpid()}.mp4")
            else:
                os.makedirs(cfg["folder"], exist_ok=True)
                stem = os.path.join(cfg["folder"],
                                    time.strftime("Recording %Y-%m-%d %H-%M-%S"))
                path, n = stem + ".mp4", 2
                while os.path.exists(path):
                    path, n = f"{stem} ({n}).mp4", n + 1
            rec = Recorder(settings, path)
        except (OSError, ValueError) as exc:
            self.say(str(exc), AMBER)
            return
        self.testing, self.rec, self.state = testing, rec, "opening"
        self.say("Shuru ho raha hai…")
        self._show_state()
        api.boost_process(True)

        def work():
            try:
                rec.start()
                self.post("started", rec)
            except Exception as exc:
                log.exception("could not start")
                self.post("failed", str(exc))

        threading.Thread(target=work, name="start", daemon=True).start()

    def _started(self, rec):
        self.state = "recording"
        api.boost_process(True, software_encoder=not rec.hardware)
        self.cpu_mark = (time.perf_counter(), api.cpu_seconds())
        self.cpu_now = 0.0
        self.time["text"] = "00:00"
        self._show_state()
        self.b_pause["text"] = "❚❚  Pause"
        if self.testing:
            self.say("Test chal raha hai. 10 second apna kaam normal karte raho.", BLUE)
        else:
            self.say("Recording chal rahi hai", RED)

    def toggle_pause(self):
        if self.state != "recording" or self.testing:
            return
        if self.rec.paused:
            self.rec.resume()
            self.b_pause["text"] = "❚❚  Pause"
            self.say("Recording chal rahi hai", RED)
        else:
            self.rec.pause()
            self.b_pause["text"] = "▶  Resume"
            self.say("Ruki hui hai (pause)", AMBER)

    def _end(self):
        self.state = "saving"
        self.say("Save ho rahi hai…")
        self._show_state()
        rec = self.rec
        threading.Thread(target=lambda: self.post("saved", rec.stop()),
                         name="stop", daemon=True).start()

    def _saved(self, report):
        rec, self.rec, self.state = self.rec, None, "idle"
        api.boost_process(False)
        log.info("report: %s", report)
        self._show_state()
        self._meter(0)
        size = os.path.getsize(rec.path) if os.path.exists(rec.path) else 0
        if self.testing:
            try:
                os.remove(rec.path)
            except OSError:
                pass
            self.time["text"] = "00:00"
            self._test_result(rec, report)
        elif not size or not report["written"]:
            self.say(rec.error or "Recording save nahi hui", AMBER)
        else:
            self.saved_path = rec.path
            mb = size / 1048576
            name = os.path.basename(rec.path)
            note = f"\n{rec.error}" if rec.error else ""
            self.say(f"Save ho gayi: {name} ({mb:.1f} MB){note}", AMBER if note else GREEN)
        self.stats["text"] = self._summary(report)
        if self.closing:
            self._quit()

    def _summary(self, r):
        return (f"CPU {r['cpu_percent']:.0f}%  ·  chhoote frame {r['dropped']}\n"
                f"{r['encoder']}  ·  {r['source']}")

    def _test_result(self, rec, r):
        if rec.error:
            self.say(rec.error, AMBER)
            return
        smooth, light = r["drop_percent"] < 2, r["cpu_percent"] < 25
        if smooth and light:
            verdict, color = "Test pass: recording smooth chalegi.", GREEN
        elif smooth:
            verdict, color = "Smooth hai, par CPU zyada lag raha hai. 15 fps chuno.", AMBER
        else:
            verdict, color = "Kuchh frame chhoot rahe hain. 15 fps ya chhota area chuno.", AMBER
        self.say(verdict, color)
        messagebox.showinfo("10 second ka test", parent=self.root, message=(
            f"{verdict}\n\n"
            f"CPU: {r['cpu_percent']:.1f}% (poore PC ka)\n"
            f"Chhoote frame: {r['dropped']}\n"
            f"Encoder: {r['encoder']}\n"
            f"Capture: {r['source']}\n"
            f"Video: {r['size'][0]}x{r['size'][1]}, {rec.settings.fps} fps\n"
            f"RAM: {r['memory_mb']:.0f} MB\n"
            f"Ek frame uthana: {r['grab_ms']:.1f} ms, likhna: {r['encode_ms']:.1f} ms"))

    # -- the regular look at what is going on ----------------------------------------

    def _poll(self):
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "key":
                (self.toggle if value == "record" else self.toggle_pause)()
            elif kind == "started":
                self._started(value)
            elif kind == "saved":
                self._saved(value)
            elif kind == "warm":
                self.stats["text"] = f"Encoder: {value.label}"
                if self.state == "idle":
                    self.say("Taiyar hai")
            elif kind == "failed":
                self.rec, self.state = None, "idle"
                api.boost_process(False)
                self.say(value, AMBER)
                self._show_state()
                if self.closing:
                    self._quit()
                    return
            elif kind == "hotkeys":
                self.stats["text"] = "Shortcut kisi aur app ke paas hai: " + ", ".join(value)
        self.ticks += 1
        if self.state == "recording":
            self._while_recording()
        if self.root.winfo_exists():
            self.root.after(150, self._poll)

    def _while_recording(self):
        rec, seconds = self.rec, self.rec.clock.now()
        text = clock_text(seconds)
        if self.time["text"] != text:
            self.time["text"] = text
        if rec.audio:
            peak = 0.0
            for t in rec.audio.tracks:
                peak, t.peak = max(peak, t.peak), 0.0
            self._meter(min(peak, 1.0) ** 0.5)
        if self.ticks % 14 == 0:
            now, used = time.perf_counter(), api.cpu_seconds()
            t0, c0 = self.cpu_mark
            self.cpu_now = 100 * (used - c0) / max(now - t0, 0.1) / (os.cpu_count() or 1)
            self.cpu_mark = (now, used)
            problem = rec.audio.problem if rec.audio else ""
            self.stats["text"] = (
                f"CPU {self.cpu_now:.0f}%  ·  chhoote frame {rec.dropped}\n"
                + (problem or f"{rec.encoder_name}  ·  {rec.source_name}"))
        if rec.finished or (self.testing and seconds >= 10):
            self._end()

    def _meter(self, level):
        width = round(level * self.meter.winfo_width())
        if width != self.level_width:
            self.level_width = width
            self.meter.coords(self.level, 0, 0, width, self.px(4))

    # -- leaving ---------------------------------------------------------------------

    def close(self):
        if self.state in ("opening", "saving"):
            self.closing = True
            return
        if self.state == "recording":
            if not messagebox.askokcancel(APP_NAME, parent=self.root, message=(
                    "Recording chal rahi hai. Save karke band karun?")):
                return
            if self.state == "recording":
                self.closing = True
                self._end()
            return
        self._quit()

    def _quit(self):
        self.hotkeys.close()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    os.makedirs(HOME, exist_ok=True)
    handler = RotatingFileHandler(os.path.join(HOME, "log.txt"), maxBytes=500_000,
                                  backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("comtypes").setLevel(logging.WARNING)
    log.info("%s %s", APP_NAME, VERSION)
    api.set_dpi_aware()
    lock = api.first_instance("LiteRecoOnce")
    if lock is None:
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo(APP_NAME, f"{APP_NAME} pehle se khula hai.")
        return
    App().run()
