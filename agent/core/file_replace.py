"""Atomic replace that survives a short file lock.

On some machines a virus scanner or indexer holds a file that was just written, and ``os.replace`` then fails with
``PermissionError`` (WinError 5 / 32). Only the rename is retried, for about one second; the last error is raised.
"""

from __future__ import annotations

import os
import time

ATTEMPTS = 8


def replace_file(source, target, *, attempts: int = ATTEMPTS, sleep=time.sleep) -> None:
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt + 1 >= attempts:
                raise
            sleep(0.03 * (attempt + 1))
