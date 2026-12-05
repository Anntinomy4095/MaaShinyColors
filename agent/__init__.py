"""MaaShinyColors Python Agent package."""

import os as _os

# Small numpy matrix products (card art matching: 21 x 768 x 1,528 per frame) run ~70x slower on this machine with a
# multi-threaded BLAS (0.16 s vs 0.002 s; contention with the OCR threads). Single-threaded BLAS for every agent
# process; set before numpy is first imported (agent/main.py and the host's start info set it too). 2026-12-05.
_os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")   # numpy wheels use OpenBLAS; OMP is left alone (OCR runtimes)
