"""Shared setup for the tools: puts the project root and tools/.pylib (opencv, pyflakes) on sys.path.

One-time install of the extra tool libraries (kept out of git):
    py -m pip install --target tools\\.pylib -r tools\\requirements.txt
"""
import os
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TOOLS_DIR)
PYLIB = os.path.join(TOOLS_DIR, ".pylib")
WORK = os.path.join(TOOLS_DIR, "work")          # default output folder for frames / sheets (gitignored)

for p in (ROOT, PYLIB):
    if p not in sys.path:
        sys.path.insert(0, p)
os.environ.setdefault("FISHING_MACRO_TEST", "1")


def need_cv2():
    try:
        import cv2
        return cv2
    except ImportError:
        raise SystemExit("opencv is missing. Install it once with:\n"
                         "  py -m pip install --target tools\\.pylib -r tools\\requirements.txt")
