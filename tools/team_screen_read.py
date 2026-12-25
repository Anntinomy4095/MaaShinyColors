"""Read the team on one 1280x720 game frame (PNG on stdin) for the ノウハウ page's 带书 「读取画面」.

Read-only: the host passes one frame, nothing is sent to the game and nothing is written. Card identity is
``agent.core.wing_unit_check`` (local card art). Prints ``{"status": "ok" | "no_team" | "no_library", "cards": {slot: id}}``;
an unsure slot is left out, never guessed.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# (card_inventory layout, seats): ユニット編成 / ユニット確認, and 283 Stage's ユニット編成 (no guest).
LAYOUTS = ("unit_formation", "stage283_formation")
MIN_CARDS = 3                    # another page may hold one tile that looks like a card, not three in these boxes
MAX_BYTES = 24 * 1024 * 1024


def read_team(image, index=None, *, read=None) -> dict:
    """The best formation layout of this frame. ``read``: test double of ``wing_unit_check.read_unit_cards``."""
    from agent.core import wing_unit_check as uc

    if read is None:
        index = index if index is not None else uc.card_index()
        if index is None:
            return {"status": "no_library", "cards": {}}
        read = uc.read_unit_cards
    best = {}
    for layout in LAYOUTS:
        rows = read(image, index, layout) or {}
        cards = {slot: row["card_id"] for slot, row in rows.items() if row.get("status") == "accepted" and row.get("card_id")}
        if len(cards) > len(best):
            best = cards
    if len(best) < MIN_CARDS:
        return {"status": "no_team", "cards": {}}
    return {"status": "ok", "cards": best}


def main() -> int:
    from PIL import Image

    data = sys.stdin.buffer.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES:
        print(json.dumps({"status": "error", "cards": {}}))
        return 2
    with Image.open(io.BytesIO(data)) as source:
        image = source.convert("RGB")
    if image.size != (1280, 720):
        image = image.resize((1280, 720))
    print(json.dumps(read_team(image), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
