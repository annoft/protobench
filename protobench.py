#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Thin root entry point for the protobench CLI.

All implementation lives in ``skills/protobench/scripts/protobench.py`` so the
skill folder stays self-contained. This wrapper only locates that module,
puts it on ``sys.path`` and delegates ``main()`` — preserving ``sys.argv`` and
the exit code.

Usage (from anywhere):

    python protobench.py --help
    python protobench.py init ./my-prototype --title "Checkout redesign"

Zero third-party dependencies: Python 3.9+ standard library only.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _locate_impl() -> Path:
    here = Path(__file__).resolve().parent
    candidates = [
        here / "skills" / "protobench" / "scripts" / "protobench.py",
    ]
    # Allow running the wrapper from a different working directory.
    candidates.append(
        Path.cwd() / "skills" / "protobench" / "scripts" / "protobench.py"
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SystemExit(
        "error: could not find skills/protobench/scripts/protobench.py relative to "
        f"{here}. Is this a complete protobench checkout?"
    )


def main() -> int:
    impl_path = _locate_impl()
    scripts_dir = str(impl_path.parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    # Import by module name (not by file path) so the impl's own `__name__`
    # handling and relative imports work as expected.
    import importlib.util

    spec = importlib.util.spec_from_file_location("protobench_cli", impl_path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"error: could not load protobench implementation at {impl_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("protobench_cli", module)
    spec.loader.exec_module(module)
    return int(module.main(sys.argv[1:]))


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    sys.exit(main())
