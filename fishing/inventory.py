"""Everything that was caught: counts, Don't-collect flags, name pictures and money."""
import json
import os
import threading

from fishing.vision.names import b64_to_crop, crop_to_b64, name_similarity, text_like



class Inventory:
    """Everything that was caught: counts, a 'don't collect' flag and the name pictures. Thread safe; saved as JSON."""
    MAX_TEMPLATES = 6

    def __init__(self, path=None, skip_new=False, prices=None):
        self.path = path
        self.prices = prices if prices is not None else {"catch": {}, "bait": {}}
        self.casts = 0                  # session stats (kept while the program is open, even across F6 stop/start)
        self.use_bait = False
        self.bait_left = None           # None = unlimited
        self.bait_used = 0
        self.misses = 0                 # minigame finished but no item came up (blind T hold)
        self.fails = 0                  # minigame failed (percentage ran out, the fish got away)
        self.nobite = 0                 # cast but the minigame never appeared
        self.unread = 0                 # catches whose name could not be read
        self.bait_spent = 0.0           # money spent on bait (cost is added at the time each bait is used)
        self.bait_name = None           # which bait from the price file is in use (None = the first one)
        self.lock = threading.RLock()
        self.items = {}                 # name -> {"caught","collected","skipped","skip","tmpl":[b64...]}  (insertion order)
        self.arrs = {}                  # name -> [np arrays]
        self.skip_new = skip_new
        if path and os.path.exists(path):
            try:
                data = json.load(open(path))
                for name, it in data.get("items", {}).items():
                    it = dict(it, caught=0, collected=0, skipped=0)       # counts are per program run, not saved
                    self._put(name, it)
            except Exception:
                self.items, self.arrs = {}, {}
        self.purge_junk()
        # (no built-in items: the list comes from item_names.json and from the catch prices in fishing_prices.json)
        for n in self.prices.get("catch", {}):          # every item in the price list is shown in the inventory
            if not self.find(n):
                self._put(n, {})

    def purge_junk(self):
        """Older versions could save pictures that are not text (a curved line, the bubble edge). Remove them, and
        remove 'Unknown N' entries that have no real picture left. Returns how many pictures were removed."""
        removed = 0
        with self.lock:
            for name in list(self.items):
                it, arrs = self.items[name], self.arrs.get(name, [])
                keep_t, keep_a = [], []
                for t, a in zip(it.get("tmpl", []), arrs):
                    if text_like(a):
                        keep_t.append(t)
                        keep_a.append(a)
                    else:
                        removed += 1
                it["tmpl"], self.arrs[name] = keep_t, keep_a
                if name.startswith("Unknown ") and not keep_a:
                    del self.items[name]
                    self.arrs.pop(name, None)
            if removed:
                self.save()
        return removed

    def _put(self, name, it):
        d = {"caught": int(it.get("caught", 0)), "collected": int(it.get("collected", 0)),
             "skipped": int(it.get("skipped", 0)), "skip": bool(it.get("skip", False)),
             "tmpl": [t for t in it.get("tmpl", [])][:self.MAX_TEMPLATES]}
        arrs = []
        for t in list(d["tmpl"]):
            try:
                arrs.append(b64_to_crop(t))
            except Exception:
                d["tmpl"].remove(t)
        self.items[name] = d
        self.arrs[name] = arrs

    def save(self):
        if not self.path:
            return
        with self.lock:
            tmp = self.path + ".tmp"
            try:
                with open(tmp, "w") as f:
                    json.dump({"items": self.items}, f, indent=1)
                os.replace(tmp, self.path)
            except Exception:
                pass

    # --- lookup
    def find(self, name):
        low = name.strip().lower()
        with self.lock:
            for n in self.items:
                if n.lower() == low:
                    return n
        return None

    def identify(self, crop, thresh):
        """Returns (name or None, best score)."""
        best, best_name = 0.0, None
        with self.lock:
            snap = [(n, list(a)) for n, a in self.arrs.items()]
        for n, arrs in snap:
            for t in arrs:
                sc = name_similarity(crop, t)
                if sc > best:
                    best, best_name = sc, n
        if best_name is not None and best >= thresh:
            return best_name, best
        return None, best

    def learn_variant(self, name, crop):
        with self.lock:
            if name in self.items and len(self.arrs[name]) < self.MAX_TEMPLATES:
                self.arrs[name].append(crop)
                self.items[name]["tmpl"].append(crop_to_b64(crop))

    def add_unknown(self, crop):
        with self.lock:
            k = 1
            while ("Unknown %d" % k) in self.items:
                k += 1
            name = "Unknown %d" % k
            self.items[name] = {"caught": 0, "collected": 0, "skipped": 0, "skip": bool(self.skip_new),
                                "tmpl": [crop_to_b64(crop)]}
            self.arrs[name] = [crop]
            return name

    def add_name(self, name):
        name = name.strip()
        with self.lock:
            if not name or self.find(name):
                return False
            self.items[name] = {"caught": 0, "collected": 0, "skipped": 0, "skip": False, "tmpl": []}
            self.arrs[name] = []
            return True

    def record(self, name, field):
        with self.lock:
            if name in self.items:
                self.items[name][field] += 1

    def is_skip(self, name):
        with self.lock:
            return bool(self.items.get(name, {}).get("skip", False))

    def set_skip(self, name, value):
        with self.lock:
            if name in self.items:
                self.items[name]["skip"] = bool(value)

    def rename(self, old, new):
        """Renames an item. If `new` already exists the two are merged (counts and name pictures are combined)."""
        new = new.strip()
        with self.lock:
            if old not in self.items or not new:
                return False
            tgt = self.find(new)
            if tgt == old:
                return True
            if tgt is None:
                self.items = {(new if n == old else n): v for n, v in self.items.items()}
                self.arrs = {(new if n == old else n): v for n, v in self.arrs.items()}
                return True
            a, b = self.items.pop(old), self.items[tgt]
            for k in ("caught", "collected", "skipped"):
                b[k] += a[k]
            for t, arr in zip(a["tmpl"], self.arrs.pop(old)):
                if len(b["tmpl"]) < self.MAX_TEMPLATES:
                    b["tmpl"].append(t)
                    self.arrs[tgt].append(arr)
            return True

    def delete(self, name):
        with self.lock:
            self.items.pop(name, None)
            self.arrs.pop(name, None)

    def reset_counts(self):
        with self.lock:
            for it in self.items.values():
                it["caught"] = it["collected"] = it["skipped"] = 0
            self.casts = 0
            self.bait_used = 0
            self.bait_spent = 0.0
            self.misses = self.fails = self.nobite = self.unread = 0

    def catches(self):
        """Items reeled up this session (collected or not) = the 'Catches' number everywhere."""
        with self.lock:
            return sum(v["caught"] for v in self.items.values()) + self.unread

    def set_price(self, section, name, value):
        with self.lock:
            sec = self.prices.setdefault(section, {})
            for k in list(sec):
                if k.lower() == name.lower():
                    name = k
            sec[name] = float(value)

    # --- money
    def price(self, name):
        with self.lock:
            low = name.lower()
            for k, v in self.prices.get("catch", {}).items():
                if k.lower() == low:
                    return v
        return 0.0

    def bait_cost(self):
        with self.lock:
            b = self.prices.get("bait", {})
            if self.bait_name in b:
                return float(b[self.bait_name])
            return float(next(iter(b.values()))) if b else 0.0

    def bait_refund(self):
        """Undo use_one_bait() (reel-only false start: there was no bite after all)."""
        with self.lock:
            self.casts = max(0, self.casts - 1)
            if not self.use_bait or self.bait_used <= 0:
                return
            self.bait_used -= 1
            self.bait_spent = max(0.0, self.bait_spent - self.bait_cost())
            if self.bait_left is not None:
                self.bait_left += 1

    def use_one_bait(self):
        """Called for every cast. Returns False if bait is ticked and has run out."""
        with self.lock:
            self.casts += 1
            if not self.use_bait:
                return True
            if self.bait_left is not None and self.bait_left <= 0:
                self.casts -= 1
                return False
            self.bait_used += 1
            self.bait_spent += self.bait_cost()
            if self.bait_left is not None:
                self.bait_left -= 1
            return True

    def money(self):
        """(revenue, bait cost, profit)"""
        with self.lock:
            rev = sum(v["collected"] * self.price(n) for n, v in self.items.items())
            cost = self.bait_spent
        return rev, cost, rev - cost

    def snapshot(self):
        with self.lock:
            return [(n, v["caught"], v["collected"], v["skipped"], v["skip"], bool(v["tmpl"]))
                    for n, v in self.items.items()]

    def prices_for_ui(self):
        with self.lock:
            return {n: self.price(n) for n in self.items}

    def preview(self, name):
        with self.lock:
            t = self.items.get(name, {}).get("tmpl")
            return t[0] if t else None
