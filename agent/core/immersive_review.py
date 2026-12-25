"""Opt-in local review queue for text still visible after translation."""

import csv
import re
import time
import unicodedata


_HEADER = ["text", "trans", "scene", "reason", "x", "y", "w", "h"]
_PRIVATE = re.compile(r"ID[:：0-9]|お問い合わせID|ユーザーID|プレイヤーID|プロデューサーID|"
                      r"パスワード|アカウント|メールアドレス|認証コード|ログインID|https?://|@|\d{9,}", re.I)
_NUMBER = re.compile(r"[0-9]+(?:[,.][0-9]+)*")
_JAPANESE = re.compile(r"[ぁ-んァ-ヺ一-龯々]")
_SKIP = {"announcements", "announcement_detail", "title_start", "network_error", "game_error"}
# Words written the same in Chinese need no label (283 Stage tags, the speed button).
_SAME_IN_CHINESE = re.compile(r"特殊|心得|成功|大成功|成功!|大成功!|\d倍速")


def _key(text):
    return _NUMBER.sub("#", "".join(text.split())).rstrip("。!?")


def _covered(box, bounds):
    x, y, w, h = box
    return any(a <= x + w / 2 < a + c and b <= y + h / 2 < b + d for a, b, c, d in bounds)


def candidate_rows(scene, readings, labels, painted):
    """(key, row) for each readable Japanese line left untranslated on a frame; row matches the review header.

    painted: boxes the translated layer covers; a line under a label that was not painted is "render".
    """
    if scene in _SKIP or any(t == "お知らせ" and box[1] < 75 for box, t in readings):
        return []
    assigned = [label.box for label in labels]
    found = []
    for box, source in readings:
        if _covered(box, painted):
            continue
        text = unicodedata.normalize("NFKC", source).strip()
        if (not 2 <= len(text) <= 180 or text.startswith(("=", "+", "-", "@"))
                or not _JAPANESE.search(text) or _PRIVATE.search(text)
                or not text.isprintable() or _SAME_IN_CHINESE.fullmatch(text)):
            continue
        reason = "render" if _covered(box, assigned) else "missing"
        found.append((_key(text), (text, "", scene or "unknown", reason, *box)))
    return found


class MissingTextLog:
    """Single-writer CSV. Keep one real example per normalized phrase across runs."""

    def __init__(self, path):
        self.path = path
        self.seen = set()
        self.pending = {}
        self.retry_after = 0
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size:
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = csv.DictReader(stream)
                if rows.fieldnames != _HEADER:
                    raise ValueError("unexpected review header")
                self.seen.update(_key(row["text"]) for row in rows if row.get("text"))
        else:
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                csv.writer(stream).writerow(_HEADER)

    def record(self, scene, readings, labels, patches):
        painted = [(p["x"], p["y"], p["width"], p["height"]) for p in patches]
        rows = self.pending
        for key, row in candidate_rows(scene, readings, labels, painted):
            if key not in self.seen and key not in rows:
                rows[key] = row
        if rows and time.monotonic() >= self.retry_after:
            try:
                with self.path.open("a", encoding="utf-8", newline="") as stream:
                    csv.writer(stream).writerows(rows.values())
            except OSError:
                # A spreadsheet viewer may temporarily deny writes.
                self.retry_after = time.monotonic() + 5
                return
            self.seen.update(rows)
            rows.clear()
