"""PyInstaller entry point.

Absolute imports only: PyInstaller executes this as a top-level script,
so package-relative imports (like __main__.py uses) would fail.
"""
from diskwise.app import main

if __name__ == "__main__":
    raise SystemExit(main())
