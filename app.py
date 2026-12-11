from __future__ import annotations

import json
import os
import queue
import re
import sqlite3
import threading
import tkinter as tk
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

try:
    from winotify import Notification
except ImportError:
    Notification = None

APP_NAME = "PD2 Chat Sniffer"
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PD2ChatSniffer"
DB_PATH = DATA_DIR / "history.sqlite3"
CONFIG_PATH = DATA_DIR / "settings.json"

WHISPER_PATTERNS = [
    re.compile(r"^\s*(?:\[[^]]+\]\s*)?From\s+([\w -]{1,32})\s*:\s*(.*?)\s*$", re.I),
    re.compile(r"^\s*(?:\[[^]]+\]\s*)?([\w -]{1,32})\s+whispers\s*:\s*(.*?)\s*$", re.I),
    re.compile(r"^\s*(?:\[[^]]*whisper[^]]*\]\s*)+([\w -]{1,32})\s*:\s*(.*?)\s*$", re.I),
]
GAME_LABEL = re.compile(r"\bgame\s*[:=]\s*([\w .-]{1,48}?)(?=\s*(?:[,;]|\b(?:pass|password|pw)\s*[:=]|$))", re.I)
PASS_LABEL = re.compile(r"\b(?:pass(?:word)?|pw)\s*[:=]\s*([\w!@#$%^&*()_+.-]{1,48})", re.I)
GAME_PAIR = re.compile(r"\b([\w.-]{2,32})\s*/\s*([\w!@#$%^&*()_+.-]{1,32})\b")
BUY_WORDS = re.compile(r"\b(buy(?:ing)?|iso|looking\s+for|need|wtb)\b", re.I)
SELL_WORDS = re.compile(r"\b(sell(?:ing)?|wts|selling|offer(?:ing)?)\b", re.I)


@dataclass
class Parsed:
    sender: str
    body: str
    kind: str
    game: str = ""
    password: str = ""


def parse_line(line: str) -> Parsed | None:
    for pattern in WHISPER_PATTERNS:
        match = pattern.match(line)
        if not match:
            continue
        sender, body = match.group(1).strip(), match.group(2).strip()
        game = GAME_LABEL.search(body)
        password = PASS_LABEL.search(body)
        if game:
            game_name = game.group(1).strip().rstrip(".,;:")
            pass_name = password.group(1).strip().rstrip(".,;:") if password else ""
        else:
            pair = GAME_PAIR.search(body)
            game_name, pass_name = (pair.group(1), pair.group(2)) if pair else ("", "")
        buying, selling = bool(BUY_WORDS.search(body)), bool(SELL_WORDS.search(body))
        kind = "Buy" if buying and not selling else "Sell" if selling and not buying else "Mixed" if buying and selling else "Other"
        return Parsed(sender, body, kind, game_name, pass_name)
    return None


class Store:
    def __init__(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(DB_PATH, check_same_thread=False)
        self.lock = threading.Lock()
        with self.db:
            self.db.execute("""CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY, received_at TEXT NOT NULL, sender TEXT NOT NULL,
                body TEXT NOT NULL, kind TEXT NOT NULL, game TEXT NOT NULL,
                password TEXT NOT NULL, source_line TEXT NOT NULL)""")

    def add(self, item: Parsed, source_line: str) -> bool:
        with self.lock, self.db:
            cur = self.db.execute("INSERT INTO messages(received_at,sender,body,kind,game,password,source_line) VALUES(?,?,?,?,?,?,?)",
                (datetime.now().astimezone().isoformat(timespec="seconds"), item.sender, item.body, item.kind, item.game, item.password, source_line))
            return cur.rowcount > 0

    def search(self, query: str) -> list[tuple]:
        with self.lock:
            if query:
                q = f"%{query}%"
                return self.db.execute("SELECT id,received_at,sender,kind,body,game,password FROM messages WHERE sender LIKE ? OR body LIKE ? OR game LIKE ? ORDER BY id DESC LIMIT 1000", (q,q,q)).fetchall()
            return self.db.execute("SELECT id,received_at,sender,kind,body,game,password FROM messages ORDER BY id DESC LIMIT 1000").fetchall()


class Tailer(threading.Thread):
    def __init__(self, path: Path, events: queue.Queue, stop: threading.Event) -> None:
        super().__init__(daemon=True)
        self.path, self.events, self.stop = path, events, stop

    def run(self) -> None:
        try:
            initial_stat = self.path.stat()
            position, identity = initial_stat.st_size, getattr(initial_stat, "st_ino", 0)
        except OSError:
            position, identity = 0, None
        while not self.stop.wait(0.5):
            try:
                if not self.path.exists():
                    continue
                current_stat = self.path.stat()
                size, current_identity = current_stat.st_size, getattr(current_stat, "st_ino", 0)
                if size < position or (identity and current_identity and current_identity != identity):
                    position = 0
                identity = current_identity
                if size == position:
                    continue
                with self.path.open("r", encoding="utf-8-sig", errors="replace") as f:
                    f.seek(position)
                    chunk = f.read()
                    position = f.tell()
                for line in chunk.splitlines():
                    parsed = parse_line(line)
                    if parsed:
                        self.events.put((parsed, line))
            except (OSError, PermissionError) as exc:
                self.events.put(("error", str(exc)))


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_NAME)
        self.geometry("1050x620")
        self.minsize(760, 430)
        self.store = Store()
        self.events: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.tailer: Tailer | None = None
        self.settings = self.load_settings()
        self.path_var = tk.StringVar(value=self.settings.get("log_path", ""))
        self.search_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Choose the PD2 chat log text file to monitor.")
        self.build_ui()
        self.refresh()
        if self.path_var.get() and Path(self.path_var.get()).is_file():
            self.start_monitor()
        self.after(250, self.process_events)
        self.protocol("WM_DELETE_WINDOW", self.close)

    def load_settings(self) -> dict:
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def save_settings(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps({"log_path": self.path_var.get()}, indent=2), encoding="utf-8")

    def build_ui(self) -> None:
        bar = ttk.Frame(self, padding=8); bar.pack(fill="x")
        ttk.Label(bar, text="Chat log:").pack(side="left")
        ttk.Entry(bar, textvariable=self.path_var).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(bar, text="Browse…", command=self.choose_file).pack(side="left")
        ttk.Button(bar, text="Start / restart", command=self.start_monitor).pack(side="left", padx=(6,0))
        find = ttk.Frame(self, padding=(8,0,8,8)); find.pack(fill="x")
        ttk.Label(find, text="Search history:").pack(side="left")
        entry = ttk.Entry(find, textvariable=self.search_var); entry.pack(side="left", fill="x", expand=True, padx=6)
        entry.bind("<KeyRelease>", lambda _e: self.refresh())
        ttk.Button(find, text="Clear", command=lambda: (self.search_var.set(""), self.refresh())).pack(side="left")
        cols = ("time", "sender", "type", "message", "game", "password")
        self.table = ttk.Treeview(self, columns=cols, show="headings", selectmode="browse")
        for col, title, width in [("time","Received",150),("sender","Sender",110),("type","Type",70),("message","Message",380),("game","Game",130),("password","Password",100)]:
            self.table.heading(col, text=title); self.table.column(col, width=width, minwidth=55, stretch=col=="message")
        self.table.pack(fill="both", expand=True, padx=8)
        self.table.bind("<<TreeviewSelect>>", lambda _e: self.copy_buttons())
        actions = ttk.Frame(self, padding=8); actions.pack(fill="x")
        self.copy_game = ttk.Button(actions, text="Copy game", command=lambda: self.copy_value(4), state="disabled"); self.copy_game.pack(side="left")
        self.copy_password = ttk.Button(actions, text="Copy password", command=lambda: self.copy_value(5), state="disabled"); self.copy_password.pack(side="left", padx=6)
        ttk.Label(actions, textvariable=self.status_var).pack(side="right")

    def choose_file(self) -> None:
        path = filedialog.askopenfilename(title="Select the PD2 chat log", filetypes=[("Text logs", "*.txt *.log"), ("All files", "*.*")])
        if path:
            self.path_var.set(path); self.start_monitor()

    def start_monitor(self) -> None:
        path = Path(self.path_var.get().strip())
        if not path.is_file():
            messagebox.showerror(APP_NAME, "Choose an existing PD2 chat log file first.")
            return
        self.stop_event.set()
        self.stop_event = threading.Event()
        self.tailer = Tailer(path, self.events, self.stop_event)
        self.tailer.start()
        self.save_settings()
        self.status_var.set(f"Watching {path.name}; new lines only")

    def process_events(self) -> None:
        while True:
            try: item = self.events.get_nowait()
            except queue.Empty: break
            if isinstance(item[0], str) and item[0] == "error":
                self.status_var.set(f"Log read error: {item[1]}"); continue
            parsed, source_line = item
            if self.store.add(parsed, source_line):
                self.refresh()
                self.notify(parsed)
                self.status_var.set(f"New {parsed.kind.lower()} whisper from {parsed.sender}")
        self.after(250, self.process_events)

    def notify(self, item: Parsed) -> None:
        if Notification is None:
            return
        try:
            Notification(app_id=APP_NAME, title=f"{item.kind} whisper · {item.sender}", msg=item.body[:220]).show()
        except Exception:
            pass

    def refresh(self) -> None:
        for row in self.table.get_children(): self.table.delete(row)
        for _id, when, sender, kind, body, game, password in self.store.search(self.search_var.get().strip()):
            local_time = when.replace("T", " ")
            self.table.insert("", "end", values=(local_time, sender, kind, body, game, password))
        self.copy_buttons()

    def copy_buttons(self) -> None:
        values = self.table.item(self.table.focus(), "values") if self.table.focus() else ()
        self.copy_game.configure(state="normal" if values and values[4] else "disabled")
        self.copy_password.configure(state="normal" if values and values[5] else "disabled")

    def copy_value(self, index: int) -> None:
        selection = self.table.selection()
        if not selection: return
        value = self.table.item(selection[0], "values")[index]
        if value:
            self.clipboard_clear(); self.clipboard_append(value); self.update()
            self.status_var.set("Copied to clipboard")

    def close(self) -> None:
        self.stop_event.set()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
