"""
J.A.R.V.I.S — MARK XXXV  |  ui.py  (compatibility shim)

main.py does:  from ui import JarvisUI
This shim re-exports JarvisUI from the new modular ui/ package so that
main.py requires zero changes.
"""
from ui.dashboard import JarvisUI  # noqa: F401 – re-export

__all__ = ["JarvisUI"]
