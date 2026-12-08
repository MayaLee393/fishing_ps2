"""Small Tk helpers."""
import time



class UndoHelper:
    """Ctrl+Z / Ctrl+Y (Ctrl+Shift+Z) for a text field. Typing within 0.7 s counts as one step."""

    def __init__(self, var, widget):
        self.var, self.w = var, widget
        self.undo = [var.get()]               # states, the last one is the current text
        self.redo = []
        self.last = 0.0
        self.busy = False
        var.trace_add("write", self.changed)
        for seq in ("<Control-z>", "<Control-Z>"):
            widget.bind(seq, self.do_undo)
        for seq in ("<Control-y>", "<Control-Y>", "<Control-Shift-z>", "<Control-Shift-Z>"):
            widget.bind(seq, self.do_redo)

    def changed(self, *a):
        if self.busy:
            return
        v, now = self.var.get(), time.time()
        if v == self.undo[-1]:
            return
        if now - self.last < 0.7 and len(self.undo) > 1:
            self.undo[-1] = v                 # still the same typing burst
        else:
            self.undo.append(v)
        self.last = now
        self.redo.clear()

    def _apply(self, v):
        self.busy = True
        try:
            self.var.set(v)
            try:
                self.w.icursor("end")
            except Exception:
                pass
        finally:
            self.busy = False
        self.last = 0.0

    def do_undo(self, e=None):
        if len(self.undo) > 1:
            self.redo.append(self.undo.pop())
            self._apply(self.undo[-1])
        return "break"

    def do_redo(self, e=None):
        if self.redo:
            v = self.redo.pop()
            self.undo.append(v)
            self._apply(v)
        return "break"
