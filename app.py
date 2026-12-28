"""SafeShare AI — professional desktop application.

This is Ibrahim's integration layer. It uses the team's agreed module interfaces:
Aya preprocessing -> Hoor OCR -> Fatma sensitive detection -> Ismail masking/PDF.
No OCR or masking logic is duplicated in this file.
"""
from __future__ import annotations

import queue
import threading
import argparse
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk, font as tkfont

import cv2
import numpy as np
from PIL import Image, ImageTk, ImageDraw

from src.pipeline import new_page, advance_page, active_boxes
from src.hologram import Bridge
from src.desktop_voice import DesktopVoice
from src.pdf_processor import (
    DEFAULT_DPI, native_text_entries, page_count, page_has_text,
    render_page,
)
from src.privacy_masking import mask_image
from src.export import save_copy
from src.demo import SAMPLE, demo_page

APP_NAME = "SafeShare AI"
MAX_FILE_MB = 35
MAX_IMAGE_PIXELS = 45_000_000
MAX_PDF_PAGES = 30

# Desktop appearance only — reference Navy UI palette.
BLUE = "#176F99"
BURGUNDY = "#B4232D"
OFF_WHITE = "#F0F3F5"
APP_BG = "#034F70"
FONT = "Helvetica Now"
COLORS = {
    "bg": APP_BG, "surface": "#FFFFFF", "panel": "#FFFFFF",
    "panel2": OFF_WHITE, "border": "#CDD8DF", "text": "#172B3A",
    "muted": "#435668", "green": BLUE, "green_dark": BLUE,
    "red": BURGUNDY, "red_dark": BURGUNDY, "amber": BLUE,
    "amber_dark": BLUE, "blue": BLUE, "white": "#FFFFFF",
}



def desktop_error(error):
    text = str(error)
    if any("\u0600" <= ch <= "\u06ff" for ch in text):
        print("[Desktop error]", text, flush=True)
        return "The operation failed. See the terminal for technical details."
    return text


def sniff_file(path: str) -> str | None:
    """Identify supported file types from file signatures, not only extensions."""
    with open(path, "rb") as stream:
        head = stream.read(16)
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\xff\xd8\xff"):
        return "image"
    if head.startswith((b"BM", b"II*\x00", b"MM\x00*")):
        return "image"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image"
    return None


def read_image(path: str) -> np.ndarray:
    """Read image paths safely, including Windows paths containing Arabic characters."""
    raw = np.fromfile(path, dtype=np.uint8)
    image = cv2.imdecode(raw, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("The image is corrupt or its format is unsupported.")
    if image.shape[0] * image.shape[1] > MAX_IMAGE_PIXELS:
        raise ValueError(f"The image exceeds the allowed limit ({MAX_IMAGE_PIXELS:,} pixels).")
    return image


class SafeShareApp(tk.Tk):
    def __init__(self, *, voice=False, demo_only=False):
        super().__init__()
        self.title(f"{APP_NAME} | Image & PDF redaction")
        self.demo_only = demo_only
        self.replay = False
        self.pdf_snapshot = None
        self.geometry("1380x880")
        self.minsize(1120, 720)
        self.configure(bg=COLORS["bg"])

        self.events: queue.Queue = queue.Queue()
        self.path: str | None = None
        self.kind: str | None = None
        self.pages: list[dict] = []
        self.page_index = 0
        self.busy = False
        self.full_scan_running = False
        self.preview_mode = False
        self.view_stage = 0
        self.stage_buttons = []
        self.stage_var = tk.StringVar(value="0 / 4 — Original")
        self.photo = None
        self.scale = 1.0
        self.offset = (0, 0)
        self.drag_start = None
        self.selected_item: int | None = None
        self.tree_map: dict[str, int] = {}

        self.email_var = tk.BooleanVar(value=False)
        self.show_ocr_var = tk.BooleanVar(value=False)
        self.keyword_var = tk.StringVar()
        self.file_label_var = tk.StringVar(value="No file selected")
        self.status_var = tk.StringVar(
            value="Open an image or PDF, then choose a stage or Run All. OCR loads on first use."
        )
        self.page_var = tk.StringVar(value="")

        self._configure_styles()
        self._build_layout()
        self._poll_id = self.after(100, self._poll_events)
        if voice:
            try:
                self.bridge = Bridge(self.events, projector_only=True)
            except OSError:
                messagebox.showwarning(APP_NAME, "Phone display unavailable. Check port 8765. "
                                       "You can still scan files.")
            else:
                self.desktop_voice = DesktopVoice(self)
                self._style_voice_toolbar()
        if demo_only:
            self.after(150, self.open_demo)
        self.bind("<Delete>", self._delete_selected)
        self.bind("<space>", self._toggle_selected)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ UI
    def _rounded_image(self, fill, radius=12, outline=None, outer=APP_BG):
        """Scalable rounded skin; uses Pillow already in the original project."""
        size = radius * 2 + 8
        scale = 3
        im = Image.new("RGBA", (size * scale, size * scale), outer)
        draw = ImageDraw.Draw(im)
        draw.rounded_rectangle((0, 0, size * scale - 1, size * scale - 1),
                               radius=radius * scale, fill=fill,
                               outline=outline, width=2 * scale if outline else 1)
        im = im.resize((size, size), Image.Resampling.LANCZOS)
        photo = ImageTk.PhotoImage(im, master=self)
        self._skin_images.append(photo)
        return photo

    def _configure_styles(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        fonts = {family.casefold(): family for family in tkfont.families(self)}
        preferred = (FONT, "Helvetica Now Text", "Helvetica Now Display", "Helvetica Now Variable",
                     "Helvetica Now Var")
        self.ui_font = next((fonts[name.casefold()] for name in preferred if name.casefold() in fonts), None)
        if self.ui_font is None:
            self.ui_font = next((family for key, family in fonts.items() if key.startswith("helvetica now")), None)
        if self.ui_font is None:
            self.ui_font = next((fonts[name.casefold()] for name in ("Helvetica", "Arial", "Segoe UI", "Liberation Sans", "DejaVu Sans") if name.casefold() in fonts), tkfont.nametofont("TkDefaultFont").actual("family"))
        # Use the selected family for standard Tk and themed widgets.
        for font_name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont", "TkSmallCaptionFont", "TkIconFont", "TkTooltipFont"):
            try:
                tkfont.nametofont(font_name).configure(family=self.ui_font)
            except tk.TclError:
                pass
        self.option_add("*Font", (self.ui_font, 11))
        self._skin_images = []
        f = self.ui_font
        style.configure(".", font=(f, 11))
        style.configure("TFrame", background=APP_BG)
        style.configure("TLabel", background=APP_BG, foreground=COLORS["white"])
        style.configure("Muted.TLabel", background=APP_BG, foreground=OFF_WHITE, font=(f, 11))
        style.configure("Panel.TLabel", background="white", foreground=COLORS["text"])
        style.configure("PanelTitle.TLabel", background="white", foreground=BLUE, font=(f, 16, "bold"))
        style.configure("PanelMuted.TLabel", background="white", foreground=COLORS["muted"], font=(f, 10))
        style.configure("Title.TLabel", background=APP_BG, foreground="white", font=(f, 23, "bold"))
        style.configure("SubTitle.TLabel", background=APP_BG, foreground=OFF_WHITE, font=(f, 11))
        style.configure("Badge.TLabel", background=BLUE, foreground="white", font=(f, 17, "bold"))
        style.configure("CardTitle.TLabel", background=OFF_WHITE, foreground=COLORS["muted"], font=(f, 10))
        style.configure("CardValue.TLabel", background=OFF_WHITE, foreground=COLORS["text"], font=(f, 21, "bold"))
        style.configure("TCheckbutton", background=APP_BG, foreground="white", padding=(5, 4))
        style.map("TCheckbutton", background=[("active", APP_BG)], foreground=[("disabled", "#B7D0DD"), ("!disabled", "white")])
        style.configure("TCombobox", fieldbackground=BLUE, background=BLUE, foreground="white", arrowcolor="white", padding=6)
        style.map("TCombobox", fieldbackground=[("readonly", BLUE), ("disabled", "#52768A")], foreground=[("readonly", "white"), ("disabled", OFF_WHITE)], selectbackground=[("readonly", BLUE)], selectforeground=[("readonly", "white")])
        self.option_add("*TCombobox*Listbox.font", (f, 11, "bold"))
        self.option_add("*TCombobox*Listbox.background", OFF_WHITE)
        self.option_add("*TCombobox*Listbox.foreground", COLORS["text"])
        self.option_add("*TCombobox*Listbox.selectBackground", BLUE)
        self.option_add("*TCombobox*Listbox.selectForeground", "white")
        style.configure("Treeview", background=OFF_WHITE, fieldbackground=OFF_WHITE,
                        foreground=COLORS["text"], rowheight=34, borderwidth=0, font=(f, 11))
        style.configure("Treeview.Heading", background=OFF_WHITE, foreground=BLUE,
                        font=(f, 10, "bold"), relief="flat")
        style.map("Treeview", background=[("selected", BLUE)], foreground=[("selected", "white")])
        style.configure("Vertical.TScrollbar", background="#CDD8DF", troughcolor=OFF_WHITE,
                        bordercolor=OFF_WHITE, arrowcolor=COLORS["muted"])
        style.configure("Horizontal.TProgressbar", troughcolor=OFF_WHITE, background=BLUE, borderwidth=0)

        # Keep real ttk widgets, commands, keyboard focus and state APIs intact.
        for name, normal, hover, pressed, disabled, fg, outer in (
            ("TButton", OFF_WHITE, "#E0E7EB", "#D2DEE5", OFF_WHITE, COLORS["text"], APP_BG),
            ("Panel.TButton", OFF_WHITE, "#E0E7EB", "#D2DEE5", OFF_WHITE, COLORS["text"], "white"),
            ("PanelAccent.TButton", BLUE, "#125C80", "#104D6A", "#52768A", "white", "white"),
            ("Accent.TButton", BLUE, "#125C80", "#104D6A", "#52768A", "white", APP_BG),
            ("Review.TButton", BLUE, "#125C80", "#104D6A", "#52768A", "white", "white"),
            ("Danger.TButton", BURGUNDY, "#941414", "#861313", "#B87979", "white", "white"),
        ):
            elem = "Navy." + name + ".skin"
            style.element_create(elem, "image", self._rounded_image(normal, outer=outer),
                                 ("disabled", self._rounded_image(disabled, outer=outer)),
                                 ("pressed", self._rounded_image(pressed, outer=outer)),
                                 ("active", self._rounded_image(hover, outer=outer)),
                                 ("focus", self._rounded_image(normal, outline="#77D1F2", outer=outer)),
                                 border=12, padding=0, sticky="nsew")
            style.layout(name, [(elem, {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
            style.configure(name, background=outer, padding=(12, 10), foreground=fg, font=(f, 11, "bold"), anchor="center")
            style.map(name, foreground=[("disabled", "#657585" if name in ("TButton", "Panel.TButton") else OFF_WHITE), ("!disabled", fg)])
        for name, color, radius, outer in (("Surface.TFrame", "white", 16, APP_BG), ("Panel.TFrame", "white", 16, APP_BG),
                                    ("Card.TFrame", OFF_WHITE, 14, "white"), ("Badge.TFrame", BLUE, 14, APP_BG)):
            elem = "Navy." + name + ".skin"
            style.element_create(elem, "image", self._rounded_image(color, radius, outer=outer), border=radius, padding=0, sticky="nsew")
            style.layout(name, [(elem, {"sticky": "nsew"})])
            style.configure(name, background=color)
        style.configure("White.TFrame", background="white")
        style.configure("Inset.TFrame", background=OFF_WHITE)

    def _build_layout(self):
        # Navy header, with the original file actions grouped in a drawer.
        header = ttk.Frame(self, padding=(20, 18, 20, 12))
        header.pack(fill="x")
        self._header = header
        badge = ttk.Frame(header, style="Badge.TFrame", padding=(15, 13))
        badge.pack(side="left", padx=(0, 16))
        ttk.Label(badge, text="SS", style="Badge.TLabel", font=(self.ui_font, 17, "bold")).pack()
        brand = ttk.Frame(header)
        brand.pack(side="left", fill="x", expand=True)
        ttk.Label(brand, text=APP_NAME, style="Title.TLabel", font=(self.ui_font, 23, "bold")).pack(anchor="w")
        ttk.Label(brand, text="Sensitive data protection for images and PDFs", style="SubTitle.TLabel", font=(self.ui_font, 11, "bold")).pack(anchor="w", pady=(4, 0))
        ttk.Label(brand, textvariable=self.file_label_var, style="Muted.TLabel", font=(self.ui_font, 11, "bold"), wraplength=680).pack(anchor="w", pady=(4, 0))
        self.menu_button = ttk.Button(header, text="File", style="Accent.TButton", width=7, command=self._toggle_file_menu)
        self.menu_button.pack(side="right")

        self.demo_button = ttk.Button(header, text="Sample demo", command=self.open_demo)
        self.demo_button.pack(side="right", padx=10)
        self._file_menu = ttk.Frame(self, style="Panel.TFrame", padding=16)
        self._menu_visible = False
        menu_head = ttk.Frame(self._file_menu, style="White.TFrame")
        menu_head.pack(fill="x", pady=(0, 12))
        ttk.Label(menu_head, text="Menu", style="PanelTitle.TLabel").pack(side="left")
        ttk.Button(menu_head, text="×", style="Panel.TButton", width=3, command=self._hide_file_menu).pack(side="right")
        self.open_button = ttk.Button(self._file_menu, text="Open File", style="PanelAccent.TButton", command=lambda: self._file_menu_action(self.open_file))
        self.open_button.pack(fill="x", pady=(0, 8))
        self.save_button = ttk.Button(self._file_menu, text="Save Output", style="PanelAccent.TButton", command=lambda: self._file_menu_action(self.save_output))
        self.save_button.pack(fill="x", pady=(0, 8))
        self.reset_button = ttk.Button(self._file_menu, text="Reset", style="Panel.TButton", command=lambda: self._file_menu_action(self.rescan))
        self.reset_button.pack(fill="x", pady=(0, 12))
        ttk.Label(self._file_menu, textvariable=self.page_var, style="PanelMuted.TLabel").pack(anchor="w", pady=(0, 8))
        page_actions = ttk.Frame(self._file_menu, style="White.TFrame")
        page_actions.pack(fill="x")
        self.prev_button = ttk.Button(page_actions, text="Previous", style="Panel.TButton", command=lambda: self.change_page(-1))
        self.prev_button.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.next_button = ttk.Button(page_actions, text="Next", style="Panel.TButton", command=lambda: self.change_page(1))
        self.next_button.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.bind("<Escape>", lambda _event: self._hide_file_menu(), add="+")

        stages = ttk.Frame(self, padding=(20, 0, 20, 10))
        self._stages = stages
        stages.pack(fill="x")
        labels = ["Original", "Preprocessing", "OCR", "Detection", "Masking"]
        for number, label in enumerate(labels):
            stages.columnconfigure(number, weight=1, uniform="stage")
            button = ttk.Button(stages, text=label, style="Accent.TButton" if number == 0 else "TButton", command=lambda n=number: self.request_stage(n))
            button.grid(row=0, column=number, sticky="ew", padx=(0, 8))
            self.stage_buttons.append(button)
        self.run_all_button = ttk.Button(stages, text="Run All", style="Accent.TButton", command=lambda: self.request_stage(4, all_steps=True))
        self.run_all_button.grid(row=0, column=5, sticky="ew")
        ttk.Label(stages, textvariable=self.stage_var, style="Muted.TLabel", font=(self.ui_font, 11, "bold")).grid(row=1, column=0, columnspan=6, sticky="w", pady=(8, 0))
        self.status_label = ttk.Label(stages, textvariable=self.status_var, style="Muted.TLabel", font=(self.ui_font, 11, "bold"), wraplength=920)
        self.status_label.grid(row=2, column=0, columnspan=5, sticky="ew", pady=(8, 0))
        self.progress = ttk.Progressbar(stages, mode="indeterminate", length=95)
        self.progress.grid(row=2, column=5, sticky="ew", pady=(8, 0))

        # The unchanged DesktopVoice class inserts its existing toolbar here.
        main = ttk.Frame(self, padding=(20, 0, 20, 20))
        self.main_frame = main
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.columnconfigure(1, weight=0, minsize=350)
        main.rowconfigure(0, weight=1)

        viewer = ttk.Frame(main, style="Surface.TFrame", padding=16)
        viewer.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        viewer.rowconfigure(0, weight=1)
        viewer.columnconfigure(0, weight=1)
        inset = ttk.Frame(viewer, style="Card.TFrame", padding=9)
        inset.grid(row=0, column=0, sticky="nsew")
        inset.rowconfigure(0, weight=1)
        inset.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(inset, bg=OFF_WHITE, highlightthickness=0, bd=0, cursor="crosshair")
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", lambda _event: self.redraw())
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Button-3>", self.on_right_click)
        ttk.Label(viewer, text="Blue: OCR | Red: Numbers | Black: Mask\nIn Detection, drag to cover anything the scan missed.", style="PanelMuted.TLabel", wraplength=540).grid(row=1, column=0, sticky="w", pady=(8, 0))

        panel = ttk.Frame(main, style="Panel.TFrame", padding=16)
        panel.grid(row=0, column=1, sticky="nsew")
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(3, weight=1)
        ttk.Label(panel, text="Detection Results", style="PanelTitle.TLabel", font=(self.ui_font, 16, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Label(panel, text="Check every page before sharing", style="PanelMuted.TLabel").grid(row=1, column=0, sticky="w", pady=(5, 14))
        cards = ttk.Frame(panel, style="White.TFrame")
        cards.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        cards.columnconfigure(0, weight=1, uniform="card")
        cards.columnconfigure(1, weight=1, uniform="card")
        self.auto_card_value = self._make_card(cards, 0, "Ready to mask", "0", BURGUNDY)
        self.review_card_value = self._make_card(cards, 1, "Needs review", "0", BLUE)
        table_wrap = ttk.Frame(panel, style="Card.TFrame", padding=7)
        table_wrap.grid(row=3, column=0, sticky="nsew")
        table_wrap.rowconfigure(0, weight=1)
        table_wrap.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(table_wrap, columns=("kind", "state", "confidence"), show="headings", selectmode="browse", height=6)
        self.tree.heading("kind", text="DATA TYPE")
        self.tree.heading("state", text="STATUS")
        self.tree.heading("confidence", text="CONF.")
        self.tree.column("kind", width=125, anchor="center")
        self.tree.column("state", width=110, anchor="center")
        self.tree.column("confidence", width=62, anchor="center")
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(table_wrap, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.bind("<<TreeviewSelect>>", self.on_tree_select)
        buttons = ttk.Frame(panel, style="White.TFrame")
        buttons.grid(row=4, column=0, sticky="ew", pady=(10, 8))
        buttons.columnconfigure(0, weight=1, uniform="review")
        buttons.columnconfigure(1, weight=1, uniform="review")
        ttk.Button(buttons, text="Approve & Mask", style="Review.TButton", command=self.approve_selected).grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=3)
        ttk.Button(buttons, text="Exclude", style="Panel.TButton", command=self.exclude_selected).grid(row=0, column=1, sticky="ew", padx=(4, 0), pady=3)
        ttk.Button(buttons, text="Delete Region", style="Danger.TButton", command=self.delete_selected).grid(row=1, column=0, columnspan=2, sticky="ew", pady=3)
        ttk.Label(panel, text="Policy: detected numbers only. Names and ordinary text are not targeted.", style="PanelMuted.TLabel", wraplength=305, justify="left").grid(row=5, column=0, sticky="ew", pady=(5, 0))
        ttk.Label(panel, text="Review includes both estimated masks and unchecked candidates.", style="PanelMuted.TLabel", wraplength=305, justify="left").grid(row=6, column=0, sticky="ew", pady=(8, 0))
        self.review_actions = [child for child in buttons.winfo_children() if isinstance(child, ttk.Button)]
        self._refresh_review_panel()
        self._set_busy(False)

    def _style_voice_toolbar(self):
        # Re-layout only; all original microphone callbacks and variables stay intact.
        voice = self.desktop_voice
        frame = voice.button.master
        frame.configure(padding=(20, 0, 20, 10))
        voice.langbox.configure(font=(self.ui_font, 11, "bold"))
        ttk.Label(frame, text="Voice Language", style="Muted.TLabel", font=(self.ui_font, 11, "bold")).pack(side="left", before=voice.langbox, padx=(4, 8))
        # Move only the existing status label to its own line if space is limited.
        for child in frame.winfo_children():
            if isinstance(child, ttk.Label) and str(child.cget("textvariable")) == str(voice.status):
                child.configure(wraplength=450, font=(self.ui_font, 11, "bold"))
                child.pack_configure(fill="x", expand=True, padx=(12, 0))

    def _toggle_file_menu(self):
        if self._menu_visible:
            self._hide_file_menu()
            return
        self._menu_visible = True
        self.update_idletasks()
        self._file_menu.place(relx=1.0, x=-20, y=self._stages.winfo_y(), anchor="ne", width=300, height=max(300, self.winfo_height() - self._stages.winfo_y() - 20))
        self._file_menu.lift()

    def _hide_file_menu(self):
        self._menu_visible = False
        self._file_menu.place_forget()

    def _file_menu_action(self, action):
        self._hide_file_menu()
        action()

    def _make_card(self, parent, column, title, value, accent):
        card = ttk.Frame(parent, style="Card.TFrame", padding=(12, 12))
        card.grid(row=0, column=column, sticky="nsew", padx=(0, 4) if column == 0 else (4, 0))
        ttk.Label(card, text=title, style="CardTitle.TLabel").pack(anchor="w")
        label = ttk.Label(card, text=value, style="CardValue.TLabel", foreground=accent)
        label.pack(anchor="w", pady=(5, 0))
        return label

    # ------------------------------------------------------------- processing
    def _update_actions(self):
        editable = self.view_stage == 3 and not self.busy
        for button in self.review_actions:
            button.state(["!disabled"] if editable else ["disabled"])

    def _set_busy(self, busy: bool):
        self.busy = busy
        self._update_actions()
        self.open_button.state(["disabled"] if busy or self.demo_only else ["!disabled"])
        self.demo_button.state(["disabled"] if busy else ["!disabled"])
        enabled = bool(self.pages) and not busy
        complete = min((p["completed"] for p in self.pages), default=-1)
        self.save_button.state(["!disabled"] if enabled and complete >= 4 else ["disabled"])
        for widget in (*self.stage_buttons, self.run_all_button, self.reset_button,
                       self.prev_button, self.next_button):
            widget.state(["!disabled"] if enabled else ["disabled"])
        if busy:
            self.progress.grid()
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.grid_remove()

    def request_stage(self, target, all_steps=False):
        if self.busy or not self.pages:
            return
        if all(p["completed"] >= target for p in self.pages):
            self.view_stage = target
            self.preview_mode = target == 4
            self._refresh_review_panel()
            self.redraw()
            self.status_var.set("Showing a completed stage. No need to repeat OCR.")
            return
        self._set_busy(True)
        self.full_scan_running = target == 4
        if hasattr(self, "bridge") and self.full_scan_running: self.bridge.notify_scan("started")
        self.status_var.set("Running the selected stage and its prerequisites...")
        threading.Thread(target=self._advance_worker, args=(list(self.pages), target), daemon=True).start()

    def _advance_worker(self, pages, target):
        try:
            results = []
            labels = {1: "Aya — Preprocessing", 2: "Hoor — OCR",
                      3: "Fatma — Detection", 4: "Ismail — Masking"}
            for index, page in enumerate(pages):
                def notify(stage):
                    self.events.put(("progress", f"{labels[stage]} | {index + 1}/{len(pages)}"))
                results.append(advance_page(page, target, notify))
            self.events.put(("done", (results, target)))
        except Exception as error:
            self.events.put(("error", str(error)))

    def open_demo(self):
        self._hide_file_menu()
        if self.busy:
            return
        try:
            page = demo_page()
        except Exception as error:
            messagebox.showerror(APP_NAME, desktop_error(error))
            return
        self.replay = True
        self.pdf_snapshot = None
        self.path, self.kind = str(SAMPLE), "image"
        self.file_label_var.set("Sample demo  /  synthetic_demo.png  /  recorded OCR")
        self.pages, self.page_index, self.selected_item = [page], 0, None
        self._set_busy(False)
        self.request_stage(3)
        self.status_var.set("Recorded OCR. Inspect regions, then choose Masking. "
                            + ("Run run.bat for live OCR." if self.demo_only else "Open File uses live OCR."))

    def open_file(self):
        if self.busy or self.demo_only:
            return
        path = filedialog.askopenfilename(
            title="Choose an image or PDF",
            filetypes=[
                ("Images and PDF files", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp *.pdf"),
                ("PDF", "*.pdf"),
                ("Images", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp"),
            ],
        )
        if not path:
            return
        try:
            if Path(path).stat().st_size > MAX_FILE_MB * 1024 * 1024:
                raise ValueError(f"File exceeds the {MAX_FILE_MB} MB limit.")
            kind = sniff_file(path)
            if kind is None:
                raise ValueError("Unsupported file format.")
            if kind == "image":
                # Validate before starting OCR.
                read_image(path)
            else:
                pages = page_count(path)
                if pages < 1:
                    raise ValueError("The PDF is empty.")
                if pages > MAX_PDF_PAGES:
                    raise ValueError(f"Maximum of {MAX_PDF_PAGES} pages per operation.")
            self.replay = False
            self.path, self.kind = path, kind
            self.file_label_var.set(Path(path).name)
            self.pages = []
            self.page_index = 0
            self.preview_mode = False
            self.view_stage = 0
            self.selected_item = None
            self.redraw()
            self.rescan()
        except Exception as error:
            messagebox.showerror(APP_NAME, desktop_error(error))

    def rescan(self):
        if not self.path or self.busy:
            return
        if self.replay:
            self.open_demo()
            return
        self.pdf_snapshot = None
        self._set_busy(True)
        self.status_var.set("Loading the original file...")
        self.pages = []
        self.selected_item = None
        self.page_index = 0
        self.view_stage = 0
        self.preview_mode = False
        self._refresh_review_panel()
        self.redraw()
        threading.Thread(target=self._load_worker, args=(self.path, self.kind), daemon=True).start()

    def _load_worker(self, path, kind):
        try:
            if kind == "image":
                results = [new_page(read_image(path))]
            else:
                results = []
                with Path(path).open("rb") as handle:
                    path = handle.read(MAX_FILE_MB * 1024 * 1024 + 1)
                if len(path) > MAX_FILE_MB * 1024 * 1024:
                    raise ValueError("The PDF exceeds the file size limit.")
                count = page_count(path)
                if not 1 <= count <= MAX_PDF_PAGES:
                    raise ValueError(f"Choose a PDF with 1 to {MAX_PDF_PAGES} pages.")
                self.pdf_snapshot = path
                for index in range(count):
                    self.events.put(("progress", f"Loading page {index + 1} of {count}..."))
                    image = render_page(path, index, dpi=DEFAULT_DPI)
                    native = native_text_entries(path, index, dpi=DEFAULT_DPI) if page_has_text(path, index) else None
                    results.append(new_page(image, native))
            self.events.put(("done", (results, 0)))
        except Exception as error:
            self.events.put(("error", str(error)))

    def _poll_events(self):
        try:
            while True:
                event, payload = self.events.get_nowait()
                if event == "desktop_voice":
                    self.desktop_voice.handle(payload)
                elif event == "holo_action":
                    intent, future = payload
                    if not future.set_running_or_notify_cancel():
                        continue
                    if intent == "start":
                        if not self.pages:
                            message = "افتح صورة أو PDF الأول، وبعدها أقدر أبدأ الفحص."
                        elif self.busy:
                            message = "الفحص شغال بالفعل."
                        else:
                            self.request_stage(4, all_steps=True)
                            message = "تمام، بدأت فحص الملف فعلياً." if self.busy else "المرحلة المطلوبة مكتملة بالفعل."
                    elif intent == "stop":
                        message = ("مش متاح إيقاف آمن للعملية الحالية من الواجهة الصوتية؛ سيبها تخلص عشان نحافظ على سلامة الملف." if self.busy else "مفيش عملية فحص شغالة حالياً.")
                    elif intent in ("home", "show_results"):
                        if intent == "show_results" and self.pages:
                            self.view_stage = min(4, max((p.get("completed", 0) for p in self.pages), default=0))
                            self.preview_mode = self.view_stage == 4
                            self._refresh_review_panel(); self.redraw()
                            message = "عرضت أحدث مرحلة مكتملة في نافذة SafeShare على اللابتوب."
                        else:
                            message = "الرجوع للشاشة الرئيسية متاح من نافذة SafeShare على اللابتوب."
                    else:
                        message = "الأمر غير مدعوم حالياً."
                    if not future.done(): future.set_result(message)
                elif event == "progress":
                    self.status_var.set(payload)
                elif event == "done":
                    self.pages, self.view_stage = payload
                    if self.full_scan_running and self.view_stage == 4 and hasattr(self, "bridge"): self.bridge.notify_scan("completed")
                    self.full_scan_running = False
                    self.page_index = min(self.page_index, len(self.pages) - 1)
                    self.preview_mode = self.view_stage == 4
                    self.selected_item = None
                    self._set_busy(False)
                    self._refresh_review_panel()
                    self.redraw()
                    if self.view_stage == 0:
                        self.status_var.set("Original loaded. Choose a stage or Run All.")
                    else:
                        total = sum(len(p["ocr"]) for p in self.pages)
                        count = sum(len(active_boxes(p)) for p in self.pages)
                        self.status_var.set(f"Stage {self.view_stage} complete | OCR: {total} | Enabled masks: {count}. "
                                            "Check every page for missed numbers.")
                elif event == "error":
                    if self.full_scan_running and hasattr(self, "bridge"): self.bridge.notify_scan("error")
                    self.full_scan_running = False
                    self._set_busy(False)
                    self.status_var.set("Unable to complete the scan.")
                    messagebox.showerror(APP_NAME, desktop_error(payload))
        except queue.Empty:
            pass
        if hasattr(self, "bridge"):
            total_regions = sum(len(active_boxes(p)) for p in self.pages)
            self.bridge.update({"pages": len(self.pages), "stage": self.view_stage,
                                "regions": total_regions, "busy": self.busy,
                                "ocr_items": sum(len(p.get("ocr", [])) for p in self.pages)})
        self._poll_id = self.after(100, self._poll_events)

    # ----------------------------------------------------------------- review
    def _current_page(self):
        if not self.pages:
            return None
        return self.pages[self.page_index]

    def _selected(self):
        if self.busy or self.view_stage != 3:
            return None
        page = self._current_page()
        if page is None or self.selected_item is None:
            return None
        if 0 <= self.selected_item < len(page["items"]):
            return page["items"][self.selected_item]
        return None

    def _refresh_review_panel(self):
        self._update_actions()
        existing_rows = self.tree.get_children()
        if existing_rows:
            self.tree.delete(*existing_rows)
        self.tree_map.clear()
        auto_count = review_count = 0
        for page_number, page in enumerate(self.pages):
            for item_index, item in enumerate(page["items"] if self.view_stage >= 3 else []):
                if item["on"]:
                    state = "Estimated" if item.get("review_required") else "Enabled"
                    auto_count += 1
                    review_count += int(bool(item.get("review_required")))
                elif item["review_required"]:
                    state = "Review"
                    review_count += 1
                else:
                    state = "Excluded"
                row_id = f"p{page_number}_i{item_index}"
                kind = self._kind_label(item["type"])
                self.tree.insert(
                    "", "end", iid=row_id,
                    values=(kind, state, f'{item["confidence"]:.0%}'),
                )
                self.tree_map[row_id] = (page_number, item_index)
        self.auto_card_value.configure(text=str(auto_count))
        self.review_card_value.configure(text=str(review_count))
        self.page_var.set(
            f"Page {self.page_index + 1} / {len(self.pages)}" if len(self.pages) > 1 else ""
        )

    @staticmethod
    def _kind_label(kind: str) -> str:
        labels = {
            "NUMBER": "Number",
            "PHONE": "Phone",
            "NATIONAL_ID": "National ID",
            "PAYMENT_CARD": "Payment card",
            "EMAIL": "Email",
            "KEYWORD": "Keyword",
            "MANUAL": "Manual",
        }
        return labels.get(kind, kind)

    def on_tree_select(self, _event=None):
        selected = self.tree.selection()
        if not selected:
            return
        location = self.tree_map.get(selected[0])
        if location is None:
            return
        page_number, item_index = location
        self.page_index = page_number
        self.selected_item = item_index
        self.page_var.set(
            f"Page {self.page_index + 1} / {len(self.pages)}" if len(self.pages) > 1 else ""
        )
        self.redraw()

    def approve_selected(self):
        item = self._selected()
        if item is None:
            return
        item["on"] = True
        item["review_required"] = False
        self._refresh_review_panel()
        self.redraw()

    def exclude_selected(self):
        item = self._selected()
        if item is None:
            return
        item["on"] = False
        item["review_required"] = False
        self._refresh_review_panel()
        self.redraw()

    def delete_selected(self):
        page = self._current_page()
        item = self._selected()
        if page is None or item is None:
            return
        page["items"].remove(item)
        self.selected_item = None
        self._refresh_review_panel()
        self.redraw()

    def _delete_selected(self, _event=None):
        if self.focus_get() == self.tree:
            self.delete_selected()

    def _toggle_selected(self, _event=None):
        if self.focus_get() == self.tree:
            item = self._selected()
            if item is not None:
                item["on"] = not item["on"]
                if item["on"]:
                    item["review_required"] = False
                self._refresh_review_panel()
                self.redraw()

    def toggle_preview(self):
        if not self.pages:
            return
        self.request_stage(0 if self.view_stage == 4 else 4)

    def change_page(self, direction: int):
        if not self.pages:
            return
        new_index = self.page_index + direction
        if 0 <= new_index < len(self.pages):
            self.page_index = new_index
            self.selected_item = None
            self.page_var.set(f"Page {self.page_index + 1} / {len(self.pages)}")
            self.redraw()

    # --------------------------------------------------------------- rendering
    def redraw(self):
        self.canvas.delete("all")
        page = self._current_page()
        if page is None:
            for i, button in enumerate(self.stage_buttons):
                button.configure(style="Accent.TButton" if i == 0 else "TButton")
            width = max(1, self.canvas.winfo_width())
            height = max(1, self.canvas.winfo_height())
            self.canvas.create_text(
                width // 2, height // 2, fill=COLORS["muted"],
                text="Open an image or PDF to begin",
                font=(self.ui_font, 15),
            )
            return

        stage = self.view_stage
        stage_names = ["Original", "Aya · Image Preprocessing", "Hoor · OCR", "Fatma · Numeric Detection", "Ismail · Black Mask"]
        completed = page["completed"]
        self.stage_var.set(f"{stage} / 4  —  {stage_names[stage]}     |     Completed: {completed}/4")
        for i, button in enumerate(self.stage_buttons):
            button.configure(style="Accent.TButton" if i == stage else "TButton")
        image = page["img"]
        if stage == 1:
            image = page["enhanced"]
        elif stage == 4:
            # Re-render with optional corrections, always from the original.
            image = mask_image(image, self._active_boxes(page), style="black", pad=3)

        height, width = image.shape[:2]
        canvas_w = max(100, self.canvas.winfo_width())
        canvas_h = max(100, self.canvas.winfo_height())
        self.scale = min(canvas_w / width, canvas_h / height)
        new_w = max(1, int(width * self.scale))
        new_h = max(1, int(height * self.scale))
        self.offset = ((canvas_w - new_w) // 2, (canvas_h - new_h) // 2)
        resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        self.photo = ImageTk.PhotoImage(Image.fromarray(rgb))
        ox, oy = self.offset
        self.canvas.create_image(ox, oy, anchor="nw", image=self.photo)

        if stage == 2:
            for entry in page["ocr"]:
                self._draw_box(entry["box"], COLORS["blue"], width=2)
        elif stage == 3:
            for index, item in enumerate(page["items"]):
                if not item["on"] and index != self.selected_item:
                    continue
                self._draw_box(item["box"], COLORS["red"] if item["on"] else COLORS["blue"],
                               width=3 if index == self.selected_item else 2,
                               selected=index == self.selected_item)

        self.page_var.set(
            f"Page {self.page_index + 1} / {len(self.pages)}" if len(self.pages) > 1 else ""
        )

    def _draw_box(self, box, color, width=2, dashed=False, selected=False):
        x1, y1, x2, y2 = [float(v) * self.scale for v in box]
        ox, oy = self.offset
        self.canvas.create_rectangle(
            x1 + ox, y1 + oy, x2 + ox, y2 + oy,
            outline=color, width=width, dash=(5, 3) if dashed else None,
        )
        if selected:
            self.canvas.create_rectangle(
                x1 + ox - 3, y1 + oy - 3, x2 + ox + 3, y2 + oy + 3,
                outline=COLORS["white"], width=1, dash=(2, 2),
            )

    @staticmethod
    def _active_boxes(page):
        return [item["box"] for item in page["items"] if item["on"]]

    def _canvas_to_image(self, x, y):
        return (x - self.offset[0]) / max(self.scale, 1e-9), (y - self.offset[1]) / max(self.scale, 1e-9)

    def _hit_test(self, x, y):
        page = self._current_page()
        if page is None:
            return None
        ix, iy = self._canvas_to_image(x, y)
        for index in range(len(page["items"]) - 1, -1, -1):
            x1, y1, x2, y2 = page["items"][index]["box"]
            if x1 <= ix <= x2 and y1 <= iy <= y2:
                return index
        return None

    def on_press(self, event):
        if self.busy or self.view_stage != 3 or not self.pages:
            return
        self.drag_start = (event.x, event.y)

    def on_drag(self, event):
        if self.drag_start is None:
            return
        self.canvas.delete("manual_rubber")
        sx, sy = self.drag_start
        self.canvas.create_rectangle(
            sx, sy, event.x, event.y, outline=COLORS["green"],
            width=2, dash=(4, 3), tags="manual_rubber",
        )

    def on_release(self, event):
        if self.drag_start is None:
            return
        sx, sy = self.drag_start
        self.drag_start = None
        self.canvas.delete("manual_rubber")
        page = self._current_page()
        if page is None:
            return

        if abs(event.x - sx) < 7 and abs(event.y - sy) < 7:
            index = self._hit_test(event.x, event.y)
            if index is not None:
                self.selected_item = index
                self._select_tree_row()
                self.redraw()
            return

        x1, y1 = self._canvas_to_image(min(sx, event.x), min(sy, event.y))
        x2, y2 = self._canvas_to_image(max(sx, event.x), max(sy, event.y))
        height, width = page["img"].shape[:2]
        box = [
            max(0, min(width, int(x1))),
            max(0, min(height, int(y1))),
            max(0, min(width, int(x2))),
            max(0, min(height, int(y2))),
        ]
        if box[2] - box[0] >= 4 and box[3] - box[1] >= 4:
            page["items"].append({
                "box": box, "type": "MANUAL", "text": "",
                "confidence": 1.0, "review_required": False,
                "reason": "manual selection", "source": "MANUAL", "on": True,
            })
            self.selected_item = len(page["items"]) - 1
            self._refresh_review_panel()
            self.redraw()

    def _select_tree_row(self):
        if self.selected_item is None:
            return
        row = f"p{self.page_index}_i{self.selected_item}"
        if self.tree.exists(row):
            self.tree.selection_set(row)
            self.tree.see(row)

    def on_right_click(self, event):
        if self.busy or self.view_stage != 3:
            return
        index = self._hit_test(event.x, event.y)
        if index is not None:
            self.selected_item = index
            self.delete_selected()

    # ------------------------------------------------------------------- save
    def save_output(self):
        if not self.pages or not self.path or self.busy or any(p["completed"] < 4 for p in self.pages):
            return

        if not any(active_boxes(p) for p in self.pages):
            messagebox.showwarning(APP_NAME, "Select or draw at least one mask in Detection.")
            return
        if any(i.get("review_required") for p in self.pages for i in p["items"]):
            if not messagebox.askyesno(APP_NAME, "Some regions still need review. Only enabled "
                                       "regions will be covered. Save the current selection?"):
                return
        if self.kind == "image":
            output = filedialog.asksaveasfilename(
                title="Save output",
                defaultextension=".png",
                initialfile=f"{Path(self.path).stem}_safe.png",
                filetypes=[("PNG image", "*.png")],
            )
        else:
            output = filedialog.asksaveasfilename(
                title="Save redacted PDF",
                defaultextension=".pdf",
                initialfile=f"{Path(self.path).stem}_safe.pdf",
                filetypes=[("PDF", "*.pdf")],
            )
        if not output:
            return
        try:
            save_copy(self.path, output, self.pages, pdf_snapshot=self.pdf_snapshot)
            messagebox.showinfo(
                APP_NAME,
                "The new copy was saved.\n"
                "Images are saved as new PNG files. PDF output removes selected text/pixels.\n\n"
                "Open the output and review it visually before sharing.",
            )
            self.status_var.set(f"Output saved: {Path(output).name}")
        except Exception as error:
            messagebox.showerror(APP_NAME, f"Save failed:\n{desktop_error(error)}")

    def _on_close(self):
        if self.busy:
            if not messagebox.askyesno(APP_NAME, "A scan is still running. Close the application?"):
                return
        if hasattr(self, "desktop_voice"):
            self.desktop_voice.close()
            self.bridge.server.shutdown()
            self.bridge.server.server_close()
        self.after_cancel(self._poll_id)
        self.destroy()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=APP_NAME)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--voice", action="store_true", help="Enable the phone projector and laptop microphone")
    mode.add_argument("--demo", action="store_true", help="Use the synthetic sample and recorded OCR only")
    args = parser.parse_args()
    SafeShareApp(voice=args.voice, demo_only=args.demo).mainloop()
