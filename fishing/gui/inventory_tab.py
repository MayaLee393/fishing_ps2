"""Inventory tab: catches, Don't-collect ticks, prices, bait, naming unknown items."""
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

from fishing.config import PRICES_PATH, write_price



class InventoryTab:
    """Mixin for App."""

    def build_inventory(self, tab):
        pad = {"padx": 6, "pady": 3}
        ttk.Label(tab, justify="left", wraplength=620, text=(
            "Everything you catch is counted here. Tick the Skip box (= Don't collect) and the macro won't press T "
            "for that item, and won't cast again while it is still on screen. New items appear as \"Unknown N\": "
            "pick what it really is from the dropdown next to it (or \"+ New item...\" if it isn't in the list)."
        )).pack(fill="x", **pad)
        self.inv_total = ttk.Label(tab, text="")
        self.inv_total.pack(anchor="w", **pad)
        self.unk_inv_lbl = ttk.Label(tab, text="", foreground="#c62828", justify="left", wraplength=620)
        self.unk_inv_lbl.pack(anchor="w", **pad)
        # bottom sections are packed first (side=bottom) so they are never pushed off-screen; the list takes the rest
        self.inv_bottom = ttk.Frame(tab)
        self.inv_bottom.pack(side="bottom", fill="x")
        box = self.inv_box = ttk.Frame(tab)
        box.pack(fill="both", expand=True, **pad)
        box.grid_rowconfigure(0, weight=1)
        box.grid_columnconfigure(0, weight=1)
        self.inv_canvas = tk.Canvas(box, width=520, height=150, highlightthickness=0)
        vsb = ttk.Scrollbar(box, orient="vertical", command=self.inv_canvas.yview)
        hsb = ttk.Scrollbar(box, orient="horizontal", command=self.inv_canvas.xview)
        self.inv_canvas.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.inv_canvas.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        self.inv_frame = ttk.Frame(self.inv_canvas)
        self.inv_canvas.create_window((0, 0), window=self.inv_frame, anchor="nw")
        self.inv_frame.bind("<Configure>",
                            lambda e: self.inv_canvas.configure(scrollregion=self.inv_canvas.bbox("all")))
        # mouse wheel works anywhere over the list (also over the checkboxes / labels inside it)
        self.root.bind_all("<MouseWheel>", self.on_wheel, add="+")
        self.root.bind_all("<Shift-MouseWheel>", lambda e: self.on_wheel(e, horizontal=True), add="+")
        pf = ttk.LabelFrame(self.inv_bottom, text="Running profit (wen)")
        pf.pack(fill="x", **pad)
        for c, h in enumerate(("", "How many", "Wen")):
            ttk.Label(pf, text=h, font=("Segoe UI", 9, "bold"), anchor="e").grid(row=0, column=c, sticky="e", padx=10)
        self.profit_cells = {}
        for r, (key, title) in enumerate((("fish", "Fish collected (sold value)"), ("bait", "Bait used (cost)"),
                                          ("net", "Difference = profit")), start=1):
            bold = ("Segoe UI", 10, "bold") if key == "net" else ("Segoe UI", 10)
            ttk.Label(pf, text=title, font=bold).grid(row=r, column=0, sticky="w", padx=10)
            cnt = ttk.Label(pf, text="0", font=bold, anchor="e", width=10)
            cnt.grid(row=r, column=1, sticky="e", padx=10)
            wen = ttk.Label(pf, text="0", font=bold, anchor="e", width=14)
            wen.grid(row=r, column=2, sticky="e", padx=10)
            self.profit_cells[key] = (cnt, wen)
        pf.grid_columnconfigure(0, weight=1)
        bt = ttk.Frame(self.inv_bottom)
        bt.pack(fill="x", **pad)
        ttk.Button(bt, text="Reset counts", command=self.reset_counts).grid(row=0, column=0, **pad)
        self.vars["skip_new"] = tk.BooleanVar(value=bool(self.cfg["skip_new"]))
        ttk.Checkbutton(bt, text="New items start as \"Don't collect\"", variable=self.vars["skip_new"],
                        command=self.apply_skip_new).grid(row=0, column=1, sticky="w", **pad)

        af = ttk.LabelFrame(self.inv_bottom, text="Add an item to the price list (saved in assets/fishing_prices.json)")
        af.pack(fill="x", **pad)
        ttk.Label(af, text="Name").grid(row=0, column=0, **pad)
        self.vars["new_item"] = tk.StringVar(value="")
        ttk.Entry(af, textvariable=self.vars["new_item"], width=18).grid(row=0, column=1, **pad)
        ttk.Label(af, text="Price").grid(row=0, column=2, **pad)
        self.vars["new_item_price"] = tk.StringVar(value="")
        ttk.Entry(af, textvariable=self.vars["new_item_price"], width=8).grid(row=0, column=3, **pad)
        ttk.Button(af, text="Add item", command=self.add_item).grid(row=0, column=4, **pad)

        bf = ttk.LabelFrame(self.inv_bottom, text="Bait (every cast uses one)")
        bf.pack(fill="x", **pad)
        self.vars["use_bait"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(bf, text="I'm using bait", variable=self.vars["use_bait"], command=self.apply_bait).grid(
            row=0, column=0, sticky="w", **pad)
        ttk.Label(bf, text="Bait left (empty = never runs out):").grid(row=0, column=1, **pad)
        self.vars["bait_amt"] = tk.StringVar(value="")
        ttk.Entry(bf, textvariable=self.vars["bait_amt"], width=7).grid(row=0, column=2, **pad)
        ttk.Button(bf, text="Set", width=5, command=self.apply_bait).grid(row=0, column=3, **pad)
        ttk.Label(bf, text="Bait used:").grid(row=1, column=0, sticky="e", **pad)
        self.vars["bait_name"] = tk.StringVar(value="")
        self.bait_combo = ttk.Combobox(bf, textvariable=self.vars["bait_name"], values=[], width=18, state="readonly")
        self.bait_combo.grid(row=1, column=1, **pad)
        self.bait_combo.bind("<<ComboboxSelected>>", lambda e: self.apply_bait())
        ttk.Label(bf, text="Add bait:  name").grid(row=2, column=0, sticky="e", **pad)
        self.vars["new_bait"] = tk.StringVar(value="")
        ttk.Entry(bf, textvariable=self.vars["new_bait"], width=18).grid(row=2, column=1, **pad)
        ttk.Label(bf, text="price each").grid(row=2, column=2, **pad)
        self.vars["new_bait_price"] = tk.StringVar(value="")
        ttk.Entry(bf, textvariable=self.vars["new_bait_price"], width=8).grid(row=2, column=3, **pad)
        ttk.Button(bf, text="Add bait", command=self.add_bait).grid(row=2, column=4, **pad)
        self.update_bait_choices()
        self.refresh_inventory()

    def apply_skip_new(self):
        self.inv.skip_new = bool(self.vars["skip_new"].get())

    def show_unidentified(self):
        """Unrecognised items are shown as a line of text on the Run and Inventory tabs (no pop-up)."""
        unk = any(x[0].startswith("Unknown ") for x in self.inv.snapshot())
        run_txt = inv_txt = "There are unidentified items in the inventory" if unk else ""
        if run_txt != getattr(self, "_unk_shown", None):
            self._unk_shown = run_txt
            for lbl, txt in ((getattr(self, "unk_run_lbl", None), run_txt), (getattr(self, "unk_inv_lbl", None), inv_txt)):
                if lbl is not None:
                    try:
                        lbl.config(text=txt)
                    except Exception:
                        pass

    def on_wheel(self, e, horizontal=False):
        """Scroll the inventory list when the mouse is over it (only if the Inventory tab is showing)."""
        try:
            w = self.root.winfo_containing(e.x_root, e.y_root)
            if w is None or not str(w).startswith(str(self.inv_box)):
                return
            step = -1 if e.delta > 0 else 1
            (self.inv_canvas.xview_scroll if horizontal else self.inv_canvas.yview_scroll)(step * 2, "units")
        except Exception:
            pass

    def update_bait_choices(self):
        names = list(self.inv.prices.get("bait", {}))
        try:
            self.bait_combo.config(values=names)
        except Exception:
            pass
        cur = self.vars["bait_name"].get()
        if cur not in names:
            self.vars["bait_name"].set(names[0] if names else "")

    def apply_bait(self):
        """Reads the bait checkbox + amount + chosen bait into the inventory (empty amount = unlimited bait)."""
        txt = str(self.vars["bait_amt"].get()).strip()
        amt = None
        if txt:
            try:
                amt = max(0, int(float(txt)))
            except ValueError:
                messagebox.showerror("Invalid value", "Bait left must be a whole number (or empty).")
                return False
        with self.inv.lock:
            self.inv.use_bait = bool(self.vars["use_bait"].get())
            self.inv.bait_left = amt
            self.inv.bait_name = self.vars["bait_name"].get() or None
        self.bait_shown = amt
        return True

    def _read_price(self, key, what):
        txt = str(self.vars[key].get()).strip().replace(",", ".")
        if not txt:
            return 0.0
        try:
            v = float(txt)
            if v < 0:
                raise ValueError
            return v
        except ValueError:
            messagebox.showerror("Invalid value", "%s must be a number (0 or more)." % what)
            return None

    def add_catch(self, name, price):
        """Adds an item (or updates its price) in the price file and in the inventory. Returns the final name."""
        try:
            name = write_price("catch", name, price)
        except Exception as ex:
            messagebox.showerror("Could not save", "Could not write %s:\n%s" % (PRICES_PATH, ex))
            return None
        self.inv.set_price("catch", name, price)
        self.inv.add_name(name)
        self.inv.save()
        return name

    def add_item(self):
        name = self.vars["new_item"].get().strip()
        if not name:
            messagebox.showinfo("Name needed", "Type the item's name first.")
            return
        price = self._read_price("new_item_price", "Price")
        if price is None:
            return
        existed = bool(self.inv.find(name))
        name = self.add_catch(name, price)
        if name is None:
            return
        self.vars["new_item"].set("")
        self.vars["new_item_price"].set("")
        if existed:
            messagebox.showinfo("Updated", "'%s' was already in the list - its price is now %g." % (name, price))
        self.refresh_inventory()

    def add_bait(self):
        name = self.vars["new_bait"].get().strip()
        if not name:
            messagebox.showinfo("Name needed", "Type the bait's name first.")
            return
        price = self._read_price("new_bait_price", "Price")
        if price is None:
            return
        try:
            name = write_price("bait", name, price)
        except Exception as ex:
            messagebox.showerror("Could not save", "Could not write %s:\n%s" % (PRICES_PATH, ex))
            return
        self.inv.set_price("bait", name, price)
        self.vars["new_bait"].set("")
        self.vars["new_bait_price"].set("")
        self.update_bait_choices()
        self.vars["bait_name"].set(name)
        self.apply_bait()

    def pick_item(self, unknown, choice):
        """Dropdown next to an 'Unknown N' item: choose what it really is, or add a brand new item."""
        if choice == self.NEW_ITEM:
            name = simpledialog.askstring("New item", "Name of the new item:", parent=self.root)
            if not name or not name.strip():
                self.refresh_inventory()
                return
            name = name.strip()
            if self.inv.find(name):
                choice = self.inv.find(name)                  # it exists after all: just merge
            else:
                price = simpledialog.askfloat("New item", "Price of '%s' (0 if unknown):" % name,
                                              initialvalue=0, minvalue=0, parent=self.root)
                name = self.add_catch(name, price or 0)
                if name is None:
                    return
                choice = name
        if choice and self.inv.rename(unknown, choice):
            self.inv.save()
        self.refresh_inventory()

    def reset_counts(self):
        if messagebox.askyesno("Reset counts", "Set every Caught / Collected / Skipped count back to 0?"):
            self.inv.reset_counts()
            self.inv.save()
            self.refresh_inventory()

    def toggle_skip(self, name):
        w = self.inv_widgets.get(name)
        if not w:
            return
        self.inv.set_skip(name, bool(w["var"].get()))
        self.inv.save()

    def rename_item(self, name):
        new = simpledialog.askstring("Rename item", "Name of this item (an existing name merges them):",
                                     initialvalue=name, parent=self.root)
        if new and new.strip() and self.inv.rename(name, new.strip()):
            self.inv.save()
            self.refresh_inventory()

    def delete_item(self, name):
        if messagebox.askyesno("Delete", "Remove '%s' from the list? Its counts are lost; if it is caught again "
                                         "it will come back as an Unknown item." % name):
            self.inv.delete(name)
            self.inv.save()
            self.refresh_inventory()

    def refresh_inventory(self):
        """Keeps the item list in sync with the Inventory (rebuilds the rows only when items changed)."""
        snap = self.inv.snapshot()
        prices = self.inv.prices_for_ui()
        sig = tuple((n, has, prices.get(n, 0)) for n, _, _, _, _, has in snap)
        if sig != self.inv_sig:
            self.inv_sig = sig
            for w in self.inv_frame.winfo_children():
                w.destroy()
            self.inv_widgets, self.inv_imgs = {}, []
            known = [x[0] for x in snap if not x[0].startswith("Unknown ")]
            for c, h in enumerate(("Skip", "Picture", "Item", "Price", "Caught", "Got", "Skipped", "", "")):
                ttk.Label(self.inv_frame, text=h, font=("Segoe UI", 9, "bold")).grid(row=0, column=c, padx=3, pady=2)
            for r, (name, caught, coll, skp, skip, has) in enumerate(snap, start=1):
                var = tk.BooleanVar(value=skip)
                ttk.Checkbutton(self.inv_frame, variable=var, command=lambda n=name: self.toggle_skip(n)).grid(
                    row=r, column=0, padx=3)
                b64 = self.inv.preview(name)
                if b64:
                    try:
                        img = tk.PhotoImage(data=b64)
                        if img.width() <= 56:
                            img = img.zoom(2)          # short names are enlarged, long ones stay small
                        self.inv_imgs.append(img)
                        ttk.Label(self.inv_frame, image=img).grid(row=r, column=1, padx=3, pady=1)
                    except Exception:
                        ttk.Label(self.inv_frame, text="(picture)").grid(row=r, column=1, padx=5)
                else:
                    ttk.Label(self.inv_frame, text="-").grid(row=r, column=1, padx=5)
                unk = name.startswith("Unknown ")
                ttk.Label(self.inv_frame, text=name,
                          foreground="#c62828" if unk else "").grid(row=r, column=2, sticky="w", padx=3)
                price = prices.get(name, 0)
                ttk.Label(self.inv_frame, text=("%g" % price), width=5, anchor="center").grid(row=r, column=3)
                labels = []
                for c in (4, 5, 6):
                    lb = ttk.Label(self.inv_frame, text="0", width=6, anchor="center")
                    lb.grid(row=r, column=c)
                    labels.append(lb)
                if unk:
                    cb = ttk.Combobox(self.inv_frame, values=known + [self.NEW_ITEM], width=15, state="readonly")
                    try:
                        cb.set("Pick item...")
                    except Exception:
                        pass
                    cb.grid(row=r, column=7, padx=2)
                    cb.bind("<<ComboboxSelected>>", lambda e, n=name, c=cb: self.pick_item(n, c.get()))
                else:
                    ttk.Button(self.inv_frame, text="Rename", width=7,
                               command=lambda n=name: self.rename_item(n)).grid(row=r, column=7, padx=2)
                ttk.Button(self.inv_frame, text="Delete", width=6,
                           command=lambda n=name: self.delete_item(n)).grid(row=r, column=8, padx=2)
                self.inv_widgets[name] = {"var": var, "labels": labels}
            try:
                self.inv_frame.update_idletasks()
                self.inv_canvas.configure(width=min(self.inv_frame.winfo_reqwidth(), self.root.winfo_screenwidth() - 120))
            except Exception:
                pass
        tc = tk_ = ts = 0
        for name, caught, coll, skp, skip, has in snap:
            w = self.inv_widgets.get(name)
            if w:
                for lb, v in zip(w["labels"], (caught, coll, skp)):
                    if lb.cget("text") != str(v):
                        lb.config(text=str(v))
                if bool(w["var"].get()) != skip:
                    w["var"].set(skip)
            tc += caught
            tk_ += coll
            ts += skp
        rev, cost, profit = self.inv.money()
        money = "%g wen from fish - %g wen bait = %g wen profit" % (rev, cost, profit)
        self.inv_total.config(text="Catches: %d (%d collected, %d skipped) | Misses: %d | Fails: %d | Casts: %d" % (
            self.inv.catches(), tk_, ts, self.inv.misses, self.inv.fails, self.inv.casts))
        self.profit_lbl.config(text="Profit: %g wen   (%s)" % (profit, money))
        try:
            fish_cnt, bait_cnt = tk_, self.inv.bait_used
            self.profit_cells["fish"][0].config(text="%d" % fish_cnt)
            self.profit_cells["fish"][1].config(text="+ %g" % rev)
            self.profit_cells["bait"][0].config(text="%d" % bait_cnt)
            self.profit_cells["bait"][1].config(text="- %g" % cost)
            self.profit_cells["net"][1].config(text="%s%g" % ("+ " if profit >= 0 else "- ", abs(profit)),
                                               foreground="#2e7d32" if profit >= 0 else "#c62828")
        except Exception:
            pass
        if self.inv.bait_left != self.bait_shown:         # keep the amount box in sync while the macro uses bait
            self.bait_shown = self.inv.bait_left
            self.vars["bait_amt"].set("" if self.inv.bait_left is None else str(self.inv.bait_left))
