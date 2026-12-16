"""Frozen Windows desktop entry point; smoke test is local and offline."""
import sys
import tkinter as tk
from agent import DEFAULT_URL
from invite_gui import App
import psutil


def self_test():
    # Verify embedded Python, Tcl and resource library without contacting Cloudflare.
    assert tk.Tcl().eval("info patchlevel")
    assert 0 <= psutil.virtual_memory().percent <= 100
    assert DEFAULT_URL == "https://dexter-auto.finnhr.workers.dev"
    return 0


def main():
    if "--self-test" in sys.argv[1:]:
        return self_test()
    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
