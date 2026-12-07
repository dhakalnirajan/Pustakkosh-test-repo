#!/usr/bin/env python3
"""Repository-root launcher for the tenant-scoped Bernoulli RBM trainer."""
from pathlib import Path
import runpy

runpy.run_path(str(Path(__file__).resolve().parents[1] / "ml" / "scripts" / "train_rbm.py"), run_name="__main__")
