"""
Shared pytest fixtures/config.

Ensures the repository root (which holds `tap_automation.py`, a plain module
rather than an installed package) is importable from anywhere under `tests/`.
"""

import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
