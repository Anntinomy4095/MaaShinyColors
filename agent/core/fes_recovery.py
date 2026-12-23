"""One Fes entry ticket, shared by Match Skip and Grade mode selection.

Only propose a tap for the current frame. The caller owns runtime authorization,
the ticket budget, recording before 'use', and delivery through the Pipeline.
"""
from __future__ import annotations

from agent.core import match_scan as ms, task_common as tc

# Canonical 1280x720. Exclude the adjacent double-arrow controls.
TARGETS = {
    "plus1": [541, 425, 18, 18],
    "plus5": [913, 425, 18, 18],
    "review": [688, 608, 104, 43],
    "use": [690, 505, 100, 40],
    "close": [585, 488, 110, 40],
}
TITLES = {"match": ([83, 35, 142, 66], "スキップ"), "grade": ([47, 16, 105, 43], "フェス")}
LABELS = {1: "フェスエントリーチケット", 5: "フェスエントリーチケット5"}
# Name, quantity, current stock, projected stock.
COLUMNS = {
    1: ([310, 170, 280, 40], [450, 418, 58, 33], [374, 460, 109, 32], [516, 460, 99, 32]),
    5: ([680, 170, 300, 40], [820, 418, 60, 33], [746, 460, 104, 32], [889, 460, 100, 32]),
}
MAX_WAIT_FRAMES = 5


def _canvas(image):
    return getattr(image, "shape", None) == (720, 1280, 3)


def _pink(image, action):
    x, y, w, h = TARGETS[action]
    b, g, r = image[y:y+h, x:x+w].transpose(2, 0, 1)
    return int(((r >= 220) & (g <= 155) & (b >= 95)).sum())


def _origin(vision, image, mode):
    roi, label = TITLES[mode]
    return vision.text(image, roi) == label


def _rights(vision, image, box, value):
    return vision.number(image, box, "light", r"[0-9]{1,2}/20") == f"{value}/20"


def match_entry(vision, image, before: int) -> bool:
    """Undimmed Skip dialog, no active stage quantity and both counts in agreement."""
    return (_canvas(image) and type(before) is int and 0 <= before <= 20
            and image[140:165, 83:93].mean() > 205
            and _origin(vision, image, "match")
            and vision.text(image, [80, 134, 150, 37]) == "参加権回復"
            and vision.text(image, [1052, 588, 157, 29]) == "参加権消費数"
            # read_cost handles two-digit totals ("0 / 10" scores 0.81-0.87 here) but rejects "0 / 0".
            and (vision.number(image, [1047, 615, 164, 40], "dark", r"0/[0-9]{1,2}") == f"0/{before}"
                 or ms.read_cost(vision, image) == (0, before))
            and _rights(vision, image, [769, 630, 60, 15], before))


def grade_return(vision, image, after: int) -> bool:
    return (_canvas(image) and type(after) is int and 0 <= after <= 20
            and image[23:46, 10:40].mean() > 155
            and _origin(vision, image, "grade")
            and vision.text(image, [914, 370, 153, 166]) == "フェスリハーサル"
            and vision.text(image, [1095, 446, 145, 80]) == "グレードフェス"
            and _rights(vision, image, [1142, 664, 45, 17], after))


def _count(vision, image, roi):
    return tc.to_int(vision.number(image, roi, "dark", r"[0-9]{1,3}(?:,[0-9]{3})*|[0-9]+"))


class Recovery:
    """Guard proposal order: + → 回復する → 使う → 閉じる → fresh parent with exact rights."""
    def __init__(self, ticket: int, before: int, mode: str = "match"):
        if (type(ticket) is not int or ticket not in LABELS or mode not in TITLES
                or type(before) is not int or not 0 <= before <= 20 - ticket):
            raise ValueError("invalid Fes recovery request")
        self.mode, self.ticket, self.before = mode, ticket, before
        self.after = before + ticket
        self.stock = None
        self.uncertain = self.verified = False
        self.reason = None
        self.phase, self.waits = "select", 0

    def _stop(self, reason):
        self.phase, self.reason = "stop", reason
        return "stop"

    def _wait(self):
        self.waits += 1
        return "wait" if self.waits <= MAX_WAIT_FRAMES else self._stop("recovery_timeout_" + self.phase)

    def _advance(self, phase, action):
        self.phase, self.waits = phase, 0
        return action

    def step(self, vision, image) -> str:
        if self.phase in ("stop", "done"):
            return self.phase
        if not _canvas(image):
            return self._stop("recovery_geometry")
        if self.phase == "return":
            check = match_entry if self.mode == "match" else grade_return
            # One right may regenerate while the dialogs are open (live 2026-12-24: 8 + 1 ticket -> 10/20).
            for rights in range(self.after, min(self.after + 1, 20) + 1):
                if check(vision, image, rights):
                    self.after = rights
                    return self._advance("done", "done")
            return self._wait()
        if not _origin(vision, image, self.mode):
            return self._wait()
        if self.phase in ("select", "review"):
            return self._selection(vision, image)
        return self._dialog(vision, image)

    def _selection(self, vision, image):
        # Frame 218: opening animation is wider than the resting selector.
        if (image[107:112, 247].mean() > 160 or image[107:112, 254].mean() < 245
                or image[107:112, 1024].mean() < 245 or image[107:112, 1033].mean() > 160
                or vision.text(image, [299, 33, 260, 48]) != "フェス参加権回復"):
            return self._wait()
        selected = self.phase == "review"
        enabled = _pink(image, "review") >= 1500
        if selected and not enabled:
            return self._wait()  # previous frame, never send another +
        if enabled != selected or vision.text(image, [670, 603, 140, 53]) != "回復する":
            return self._stop("recovery_unexpected_selection")
        if not _rights(vision, image, [923, 51, 58, 16], self.after if selected else self.before):
            return self._stop("recovery_rights_mismatch")
        for ticket, (name, quantity, before, after) in COLUMNS.items():
            wanted = int(selected and self.ticket == ticket)
            if (vision.text(image, name) != LABELS[ticket]
                    or _count(vision, image, quantity) != wanted):
                return self._stop("recovery_ticket_mismatch")
            stock = _count(vision, image, before)
            if stock is None or _count(vision, image, after) != stock - wanted:
                return self._stop("recovery_stock_mismatch")
            if ticket == self.ticket:
                if stock < 1:
                    return self._stop("recovery_no_stock")
                if selected and stock != self.stock:
                    return self._stop("recovery_stock_changed")
                self.stock = stock
        if selected:
            return self._advance("confirm", "review")
        action = f"plus{self.ticket}"
        if _pink(image, action) < 75:
            return self._stop("recovery_plus_disabled")
        return self._advance("review", action)

    def _dialog(self, vision, image):
        result = self.phase == "result"
        if result:
            title, caption = [353, 151, 135, 50], "使用結果"
            question, expected = [366, 239, 555, 47], f"以下のアイテムを使用して参加権を{self.ticket}回復しました"
            label, button, text = [336, 330, 257, 34], [584, 479, 116, 54], "閉じる"
            old, new = [608, 318, 136, 40], [803, 318, 135, 40]
            before, after = [608, 366, 136, 33], [803, 366, 135, 33]
        else:
            title, caption = [402, 137, 137, 54], "使用確認"
            question, expected = [365, 202, 550, 43], "以下のアイテムを使用して参加権を回復しますか?"
            label, button, text = [477, 257, 295, 38], [688, 496, 105, 55], "使う"
            old, new = [578, 304, 127, 45], [755, 304, 130, 45]
            before, after = [509, 380, 134, 38], [710, 380, 150, 38]
        if vision.text(image, title) != caption:
            return self._wait()
        if (vision.text(image, question) != expected or vision.text(image, label) != LABELS[self.ticket]
                or _count(vision, image, old) != self.stock or _count(vision, image, new) != self.stock - 1
                or _count(vision, image, before) != self.before
                or vision.number(image, after, "dark", r"[0-9]{1,2}\(\+[15]\)") != f"{self.after}(+{self.ticket})"
                or vision.text(image, button) != text):
            return self._stop("recovery_dialog_mismatch")
        if result:
            if image[488:528, 585:695].mean() < 185:
                return self._stop("recovery_close_disabled")
            self.uncertain, self.verified = False, True
            return self._advance("return", "close")
        if _pink(image, "use") < 1800:
            return self._stop("recovery_use_disabled")
        self.uncertain = True
        return self._advance("result", "use")
