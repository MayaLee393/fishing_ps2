"""Settings tab: timings, reeling controller, human error."""
import tkinter as tk
from tkinter import ttk




class SettingsTab:
    """Mixin for App."""

    def build_settings(self, tab):
        pad = {"padx": 6, "pady": 3}
        left = ttk.Frame(tab)
        left.grid(row=0, column=0, sticky="n")
        right = ttk.Frame(tab)
        right.grid(row=0, column=1, sticky="n")

        def group(parent, key):
            title, fields = self.GROUPS[key]
            fr = ttk.LabelFrame(parent, text=title)
            fr.pack(fill="x", **pad)
            return fr, fields

        def numeric(fr, fields, start=0):
            for i, (key, name) in enumerate(fields):
                ttk.Label(fr, text=name).grid(row=start + i, column=0, sticky="w", **pad)
                self.vars[key] = tk.StringVar(value=str(self.cfg[key]))
                ttk.Entry(fr, textvariable=self.vars[key], width=7).grid(row=start + i, column=1, **pad)

        fr, fields = group(left, "cast")
        numeric(fr, fields)
        fr, fields = group(left, "collect")
        numeric(fr, fields)

        fr, fields = group(right, "reel")
        numeric(fr, fields)

        b = ttk.LabelFrame(right, text="Human error")
        b.pack(fill="x", **pad)
        ttk.Label(b, text="Error level (0 = perfect, 10 = sloppy)").grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        self.vars["error_level"] = tk.DoubleVar(value=self.cfg["error_level"])
        ttk.Scale(b, from_=0, to=10, variable=self.vars["error_level"], length=180).grid(row=1, column=0, **pad)
        self.err_lbl = ttk.Label(b, text=f"{self.cfg['error_level']:.1f}")
        self.err_lbl.grid(row=1, column=1, **pad)
        self.vars["error_level"].trace_add(
            "write", lambda *a: self.err_lbl.config(text=f"{self.vars['error_level'].get():.1f}"))

    # ------------------------------------------------------------ inventory tab
