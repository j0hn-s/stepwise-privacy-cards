"""Class-based view modules.

Each route module exposes a single router class with `attach(app)` —
the main entrypoint imports each module and calls `attach()`. This
keeps registration explicit and dependency-injectable in tests.
"""
