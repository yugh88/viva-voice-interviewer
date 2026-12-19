"""WCAG AA contrast check for the design tokens (runs in CI). Exit 1 on any failure."""
import re
import sys
from pathlib import Path

css = Path(__file__).resolve().parents[1].joinpath("apps/web/src/app/globals.css").read_text()
tok = dict(re.findall(r"--(\w[\w-]*):\s*(#[0-9A-Fa-f]{6})", css))

def lum(h):
    r, g, b = (int(h[i:i+2], 16) / 255 for i in (1, 3, 5))
    f = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)

def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)

PAIRS = [  # (fg, bg, minimum)
    ("text", "bg", 4.5), ("text", "surface", 4.5), ("text", "surface-2", 4.5),
    ("text-muted", "bg", 4.5), ("text-muted", "surface", 4.5), ("text-muted", "surface-2", 4.5),
    ("on-accent", "accent", 4.5), ("accent-ink", "surface", 4.5), ("accent-ink", "accent-soft", 4.5),
    ("listen-ink", "listen-soft", 4.5), ("warn-ink", "warn-soft", 4.5), ("danger-ink", "danger-soft", 4.5),
    ("success-ink", "success-soft", 4.5), ("danger", "surface", 4.5), ("listen", "surface", 3.0),
    ("accent", "bg", 3.0), ("border-strong", "surface", 3.0),
]
bad = 0
for fg, bg, mn in PAIRS:
    if fg not in tok or bg not in tok:
        print(f"MISSING {fg}/{bg}"); bad += 1; continue
    r = ratio(tok[fg], tok[bg])
    ok = r >= mn
    bad += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {fg:13} on {bg:13} {r:5.2f} (>= {mn})")
sys.exit(1 if bad else 0)
