"""Read-only 283 Stage recognition worker (protocol 1).

stdin: 4-byte little-endian length + one 1280x720 PNG per frame; length 0 asks for a clean exit.
stdout: one UTF-8 JSON line per frame. The first line is {"type":"ready","protocol":1}; a model or catalogue that
cannot load gives {"type":"fatal","reason":...} and exit. The worker sends no input, opens no network connection and
writes only dev_assets/private/stage283/session.json (it reads the host's overrides.json there, never writes it).
"""
from __future__ import annotations

import hashlib
import io
import json
import struct
import sys
import time
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT / "tools"), str(ROOT)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

PROTOCOL = 1
CANVAS = (1280, 720)
MAX_PNG_BYTES = 8_000_000
INHERIT_FRAMES = 30   # frames without evidence that keep the previous in_stage283 value
MODEL_FILES = ("det.onnx", "rec.onnx", "keys.txt")


def model_dir() -> Path:
    for directory in (
        ROOT / "assets/resource/base/model/ocr",
        ROOT / "dev_assets/private/models/ppocr_v6_small",
        ROOT / "dev_assets/private/models/ja_ppocrv3_v4",
    ):
        if all((directory / name).is_file() for name in MODEL_FILES):
            return directory
    raise RuntimeError("ocr_missing")


class CachedReader:
    """Maa OCR ``only_rec`` on one cropped line, memoised by the crop's pixels (steady screens repeat crops)."""

    def __init__(self, recognize, size: int = 1024):
        self.recognize = recognize
        self.cache: OrderedDict = OrderedDict()
        self.size = size

    def __call__(self, crop):
        import numpy as np

        crop = np.ascontiguousarray(crop)
        key = (crop.shape, hashlib.blake2b(crop.tobytes(), digest_size=16).digest())
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        result = self.recognize(crop)
        self.cache[key] = result
        while len(self.cache) > self.size:
            self.cache.popitem(last=False)
        return result


def maa_line_reader(model: Path):
    import numpy as np
    from replay_ocr import MaaOcrRecognizer
    from maa.pipeline import JOCR, JRecognitionType

    ocr = MaaOcrRecognizer(model)
    ocr.tasker.set_save_draw(False)

    def recognize(crop_rgb):
        bgr = np.ascontiguousarray(crop_rgb[:, :, ::-1])
        height, width = bgr.shape[:2]
        param = JOCR(expected=["^.*$"], roi=[0, 0, width, height], threshold=0.0, only_rec=True)
        detail = ocr.tasker.post_recognition(JRecognitionType.OCR, param, bgr).wait().get()
        if not detail or len(detail.nodes) != 1 or detail.nodes[0].recognition is None:
            return []
        return [(item.text, float(item.score)) for item in detail.nodes[0].recognition.all_results]

    return recognize


class SampleKeeper:
    """Keeps frames the worker could not read (hints stopped live, nothing to look at afterwards).

    Only frames the host already sent are written (no extra capture): a battle without advice, an error, or a popup /
    unknown page while 283 Stage is still assumed. At most one per ``gap_s`` and ``limit`` per folder; private only.
    """

    def __init__(self, folder: Path, gap_s: float = 2.0, limit: int = 400):
        self.folder, self.gap_s, self.limit = Path(folder), gap_s, limit
        self.last = 0.0
        self.count = None

    @staticmethod
    def wanted(state: dict) -> str | None:
        screen = state.get("screen")
        if state.get("error"):
            return "error"
        if screen in ("battle_lesson", "battle_stage") and state.get("advice") is None:
            return "no_advice"
        if state.get("in_stage283") and screen in ("popup", "unknown"):
            return screen
        session = state.get("session") or {}
        if state.get("in_stage283") and any(name is None for name in session.get("insights") or []):
            return "unread_insight"
        return None

    def keep(self, png: bytes, state: dict) -> None:
        reason = self.wanted(state)
        now = time.monotonic()
        if reason is None or now - self.last < self.gap_s:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if self.count is None:
                self.count = sum(1 for _ in self.folder.glob("*.png"))
            if self.count >= self.limit:
                return
            stamp = time.strftime("%H%M%S") + f"-{int(now * 1000) % 1000:03d}"
            (self.folder / f"{stamp}-{reason}.png").write_bytes(png)
            line = {"file": f"{stamp}-{reason}.png", "reason": reason, "screen": state.get("screen"),
                    "missing": state.get("missing"), "insights": (state.get("session") or {}).get("insights")}
            with (self.folder / "samples.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps(line, ensure_ascii=False) + "\n")
            self.count += 1
            self.last = now
        except OSError:
            pass


class Watcher:
    """One frame in, one protocol ``state`` out. Session state is re-read from disk every frame."""

    def __init__(self, read, store, catalog=None, samples=None):
        self.read = read
        self.store = store
        self.catalog = catalog
        self._choices = None
        from agent.core.stage283_policy import RoleHistory
        from agent.core.stage283_support_skills import SkillHistory
        self._roles = RoleHistory()
        self._skills = SkillHistory()
        self._forced = None
        self._advice_memo = None
        self._icons = None
        self._strategy_key = None
        self._strategy = None
        self.samples = samples
        self.in_stage283 = False
        self.undetermined = 0

    def _follow_insights(self, frame, battle, stored):
        """The 心得 order on the bar after the player dragged them, or None when the bar cannot be compared."""
        from agent.core import stage283_insight_icons as icons

        names, previous = stored["insights"], self._icons
        self._icons = None
        if not names or battle.get("turn") is None or battle.get("insight_count") != len(names):
            return None
        self._icons = icons.thumbnails(frame, len(names))
        if "シャッフル" in str(stored["stage_rules"].get("effect_text") or ""):
            previous = None     # turned over and shuffled: an unknown icon must not be learned under the old order
        order, table, matched = icons.follow(self._icons, names, stored.get("insight_icons"), previous)
        if matched:
            battle["insight_order_read"] = True
        return order, table

    def _resolve(self, value):
        if value is None:
            self.undetermined += 1
            if self.undetermined > INHERIT_FRAMES:
                self.in_stage283 = False
            return self.in_stage283
        self.undetermined = 0
        self.in_stage283 = bool(value)
        return self.in_stage283

    def state(self, frame) -> dict:
        from agent.core import stage283_read as reader
        from agent.core import stage283_screen as screens
        from agent.core.stage283_policy import FORCED_RANDOM, advise, forced_key, hand_key, missing_locked_role, selected_play
        from agent.core.stage283_session import load, overlay, public

        detection = screens.detect(frame, self.read, lambda image: reader.read_dialog_title(image, self.read))
        screen = detection.screen
        readings, battle, missing = {}, None, []
        if screen in ("battle_lesson", "battle_stage"):
            stored = load(self.store.path)
            battle, missing = reader.read_battle(frame, self.read, kind=detection.kind,
                                                 targets=stored["targets"].get(detection.kind),
                                                 average="平均" in str(stored["stage_rules"].get("effect_text") or ""))
            readings["battle"] = battle
            readings["insight_icons"] = self._follow_insights(frame, battle, stored)
        elif screen == "week_board":
            readings["board"] = reader.read_board(frame, self.read)
            # The board writes its season and 進行中 row last; the host reads again until both are there.
            missing = [name for name in ("season", "week") if readings["board"].get(name) is None]
        elif screen == "jishuren":
            from agent.core.stage283_auto_read import selected_owned
            readings["jishuren"] = reader.read_jishuren(frame, self.read, self.catalog)
            if (readings["jishuren"] or {}).get("described"):
                readings["jishuren"]["owned_selected"] = selected_owned(frame, self.read)
        elif screen == "formation":
            readings["formation_source"] = detection.kind
            unit = reader.read_formation(frame, self.read)
            if unit is not None:
                readings["formation_unit"] = unit
        elif screen == "entry":
            from agent.core.stage283_auto_read import BOX_HEADER, read_stage_select, text
            from agent.core.stage283_effects import match_name
            if text(self.read, frame, BOX_HEADER).startswith("ステージ選択"):
                stage = read_stage_select(frame, self.read)
                readings["stage_select"] = dict(stage, insight=match_name(stage["insight"] or "", self.catalog))
        elif screen == "popup" and detection.title == "心得詳細":
            readings["insight_detail"] = reader.read_insight_detail(frame, self.read, self.catalog)
        elif screen == "popup" and detection.title == "サポートアイドル詳細":
            readings["support_detail"] = reader.read_support_detail(frame, self.read)
        observed = self.store.update(screen, readings)
        overrides = self.store.overrides()
        session, battle = overlay(observed, battle, overrides)
        state = {
            "type": "state", "protocol": PROTOCOL, "screen": screen,
            "confidence": round(detection.confidence, 2),
            "in_stage283": self._resolve(detection.in_stage283),
            "battle": battle, "session": public(session), "advice": None, "selected": None,
            "override_rev": overrides["rev"] if overrides else 0, "missing": missing,
        }
        if (getattr(self, "context", None) or {}).get("auto"):
            # Internal executor only. Keep protocol 1 unchanged for the host; board decisions must use this frame's
            # observation, not a persisted effect from an earlier stage or the previous reroll.
            if screen == "formation" and readings.get("formation_source") == "unit_select":
                state["_auto_formation"] = readings.get("formation_unit")
            board = readings.get("board") or {}
            state["_auto_stage_rules"] = board.get("stage_rules")
            state["_auto_stage_id"] = [board.get("season"), board.get("week")]
            state["session"]["stage_rules"]["effect_text"] = session["stage_rules"].get("effect_text")
        # Panel hints (read-only): resolve strategy ONCE before learn_advice and battle advice (Design).
        strategy = self.strategy()
        try:
            from agent.core.stage283_learn import insight_choices, insight_details, learn_advice
            from agent.core.stage283_roles import resolve_build_role
            state["session"]["build_role"] = resolve_build_role(session, strategy["role_target"])
            state["session"]["insight_details"] = insight_details(session["insights"], self.catalog)
            if self._choices is None:
                self._choices = insight_choices(self.catalog)
            state["session"]["insight_choices"] = self._choices
            jishuren = readings.get("jishuren") or {}
            if jishuren.get("insight_max"):
                state["session"]["insight_max"] = jishuren["insight_max"]
            if screen == "jishuren":
                state["learn"] = learn_advice(jishuren.get("described"), session, self.catalog,
                                              slots=jishuren.get("insight_max"), strategy=strategy)
        except (TypeError, ValueError, KeyError, AttributeError):
            pass
        if screen in ("formation", "week_board", "jishuren", "result", "entry", "battle_lesson"):
            self._forced = None
        if battle is not None:
            battle.update(reader.read_effect_counters(frame, self.read, session["insights"]))
            if (screen == "battle_stage" and FORCED_RANDOM in str(session["stage_rules"].get("effect_text") or "")
                    and battle.get("turn") and battle.get("confirm_left") and battle.get("hand")):
                # Bind the preselection before ranking, including on the very first frame and in read-only mode.
                key = forced_key(battle, session)
                raised = [i for i, card in enumerate(battle["hand"]) if card.get("selected")]
                if self._forced is None or self._forced[0] != key or not self._forced[1]:
                    self._forced = key, raised
                battle["forced_cards"] = list(self._forced[1])
        self._roles.observe(screen, battle, session)
        self._skills.observe(screen, battle, session)
        if battle is not None:
            # A 20-card hand takes ~0.7 s to plan; the same reading on the next frame reuses the answer.
            context = getattr(self, "context", None) or {}
            for field in ("stage_roles", "stage_zero_roles"):
                if context.get(field):
                    session = dict(session, **{field: list(context[field])})
            if isinstance(context.get("forced_cards"), (list, tuple)):
                battle = dict(battle, forced_cards=list(context["forced_cards"]))
                state["battle"] = battle
            current_hand = hand_key(screen, battle, session)
            if context.get("linked_rank") and screen == "battle_stage" and context.get("selection_turn") == current_hand:
                battle = dict(battle, linked_rank=True)
                state["battle"] = battle
            blocked_cards = context.get("blocked_cards")
            if (isinstance(blocked_cards, (list, tuple)) and blocked_cards
                    and context.get("blocked_turn") == current_hand
                    and battle.get("hand")):
                patched_hand = [dict(c) for c in battle["hand"]]
                for idx in blocked_cards:
                    if type(idx) is int and 0 <= idx < len(patched_hand):
                        patched_hand[idx]["selectable"] = False
                battle = dict(battle, hand=patched_hand)
                state["battle"] = battle
            # Raising a card changes its geometry, not the best play. Rebind highlights on the current frame.
            hand = battle.get("hand") or []
            stable = dict(battle, hand=[{k: v for k, v in card.items() if k not in ("box", "selected")} for card in hand])
            key = json.dumps([screen, stable, session, strategy], sort_keys=True, ensure_ascii=False, default=str)
            if self._advice_memo and self._advice_memo[0] == key:
                cached = self._advice_memo[1]
                if cached:
                    state["advice"] = dict(cached, highlight=[hand[i]["box"] for i in cached["cards"]])
            else:
                try:
                    state["advice"] = advise(state, session, strategy)
                except (ValueError, ArithmeticError):
                    state["advice"] = None
                self._advice_memo = (key, state["advice"])
            try:
                state["selected"] = selected_play(state, session)
            except (ValueError, ArithmeticError):
                pass
            if missing_locked_role(state, session):
                missing.append("locked_role")
        return state

    def strategy(self) -> dict:
        """目标 / 风格 from strategy.json (written by the host, next to session.json); defaults when absent or invalid.
        Re-read only when the file changes."""
        from agent.core.stage283_policy import strategy_of

        path = Path(getattr(self.store, "path", ROOT / "dev_assets/private/stage283/session.json")).with_name("strategy.json")
        try:
            stat = path.stat()
            key = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            key = None
        if key != self._strategy_key or self._strategy is None:
            self._strategy_key = key
            try:
                self._strategy = strategy_of(json.loads(path.read_text(encoding="utf-8")) if key else None)
            except (OSError, ValueError):
                self._strategy = strategy_of(None)
        return self._strategy

    def process(self, png: bytes) -> dict:
        import numpy as np
        from PIL import Image

        started = time.perf_counter()
        try:
            with Image.open(io.BytesIO(png)) as raw:
                if raw.size != CANVAS:
                    raise ValueError("invalid_frame")
                frame = np.asarray(raw.convert("RGB"))
        except (OSError, ValueError):
            state = self._error("invalid_frame")
        else:
            try:
                state = self.state(frame)
            except Exception:  # noqa: BLE001 - a recognition bug must not kill the worker; the host sees the error
                state = self._error("worker_error")
        state["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        if self.samples is not None:
            self.samples.keep(png, state)
        return state

    def _error(self, reason: str) -> dict:
        return {"type": "state", "protocol": PROTOCOL, "screen": "unknown", "confidence": 0.0,
                "in_stage283": self._resolve(None), "battle": None, "session": None, "advice": None,
                "override_rev": 0, "missing": [], "error": reason}


def emit(stream, payload: dict) -> None:
    stream.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
    stream.flush()


def serve(stdin, stdout, watcher: Watcher) -> int:
    emit(stdout, {"type": "ready", "protocol": PROTOCOL})
    while True:
        header = stdin.read(4)
        if len(header) != 4:
            return 0
        size, = struct.unpack("<i", header)
        if size == 0:
            return 0
        if not 0 < size <= MAX_PNG_BYTES:
            emit(stdout, {"type": "fatal", "reason": "invalid_length"})
            return 2
        png = stdin.read(size)
        if len(png) != size:
            return 0
        emit(stdout, watcher.process(png))


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", newline="\n", write_through=True)
    if argv != ["--stdio"]:
        emit(stdout, {"type": "fatal", "reason": "usage: stage283_watch_worker.py --stdio"})
        return 2
    from agent.core import stage283_effects
    from agent.core.stage283_session import SessionStore

    try:
        catalog = stage283_effects.load_catalog()
    except ValueError:
        emit(stdout, {"type": "fatal", "reason": "catalog_invalid"})
        return 1
    try:
        read = CachedReader(maa_line_reader(model_dir()))
    except RuntimeError as error:
        emit(stdout, {"type": "fatal", "reason": str(error) if str(error) == "ocr_missing" else "ocr_load_failed"})
        return 1
    except Exception:  # noqa: BLE001 - MaaFramework import/initialisation errors
        emit(stdout, {"type": "fatal", "reason": "ocr_load_failed"})
        return 1
    samples = SampleKeeper(ROOT / "dev_assets" / "private" / "stage283" / "samples" / time.strftime("%Y%m%d"))
    return serve(sys.stdin.buffer, stdout, Watcher(read, SessionStore(), catalog, samples))


if __name__ == "__main__":
    raise SystemExit(main())
