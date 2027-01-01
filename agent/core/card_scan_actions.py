"""Maa glue for the self-scrolling アイドル一覧 scan (SC.CardScan.*): readers bound to the Maa context, the
step-bound decision recognitions, and the begin / advance / finish / stop actions. Rules live in ``card_list_scan``.

**No action here sends input.** The input steps of ``card_scan.json`` (open アイドル, open アイドル一覧, tab taps,
wheel steps, back) are table-bound Click nodes guarded by ``SC.CardScan.Want`` below. Their Click nodes stay
``enabled: false`` in the JSON; only the one-shot ``tools/run_tasks.py --live --supervised-task`` CardScan entry enables
them, for exactly the action ids in ``run_tasks.SUPERVISED_TASK_ACTIONS["CardScan"]``.

Every observed list capture is saved as ``<run_dir>/card-scan-<UTC>/frame-NNN.png`` (NNN = the session frame number used
in the decision log and in each tab's ``shifts``), next to the run record ``<run_dir>/card-scan-<UTC>[-partial].json``,
so a supervised calibration run can be checked frame by frame.

The scan output goes only to the reviewed-import files (``ui/game-assets/owned-levels.js`` and
``inventory-scan.js``, both gitignored) and to a private run record; it never writes the user profile. A partial
scan (any tab not proven complete) is kept private and does not replace the import files.
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import threading
import uuid
from pathlib import Path

from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from agent.core import card_list_scan as cs
from agent.core import card_scan_filter as cf
from agent.core.file_replace import replace_file
from agent.core.task_actions import SINK, _params

LOGGER = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
RUN_DIR = ROOT / "dev_assets" / "private" / "card-scan"


class ContextReaders:
    """OCR through the Maa context (det+rec in a fixed box) and the tile reader of ``owned_levels``."""

    supports_hints = True

    def __init__(self, context, index):
        self.context, self.index = context, index

    def _ocr(self, image_bgr, roi):
        from maa.pipeline import JOCR, JRecognitionType

        param = JOCR(expected=[".*"], roi=tuple(int(v) for v in roi), threshold=0.0)
        detail = self.context.run_recognition_direct(JRecognitionType.OCR, param, image_bgr)
        return [{"text": r.text, "score": float(r.score), "box": list(r.box)}
                for r in (getattr(detail, "all_results", None) or [])] if detail is not None else []

    def text(self, image_rgb, roi):
        import numpy as np

        rows = [r for r in self._ocr(np.ascontiguousarray(image_rgb[:, :, ::-1]), roi) if r["text"]]
        if not rows:
            return None
        lines: list[list[dict]] = []
        for row in sorted(rows, key=lambda r: (r["box"][1], r["box"][0])):
            y, h = row["box"][1], max(1, row["box"][3])
            if lines:
                ref_y = sum(r["box"][1] for r in lines[-1]) / len(lines[-1])
                ref_h = max(1, max(r["box"][3] for r in lines[-1]))
                if abs(y - ref_y) <= max(6, min(h, ref_h) * 0.6):
                    lines[-1].append(row)
                    continue
            lines.append([row])
        text = "".join(r["text"] for line in lines for r in sorted(line, key=lambda r: r["box"][0]))
        return text or None

    def level_ocr(self, bgr, roi):
        return [(r["text"], r["score"]) for r in self._ocr(bgr, roi)]

    def popup_ocr(self, image_rgb, roi):
        import numpy as np

        return self._ocr(np.ascontiguousarray(image_rgb[:, :, ::-1]), roi)

    def tiles(self, frame, name, *, y_hint=None, skip_box=None):
        from agent.core import owned_levels as ol

        return ol.read_frame(frame, self.index, self.level_ocr, frame_name=name, y_hint=y_hint, skip_box=skip_box)


def _read_js_export(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
        marker = "export default "
        pos = text.find(marker)
        if pos < 0:
            return None
        return json.loads(text[pos + len(marker):].rstrip().rstrip(";"))
    except (OSError, ValueError):
        return None


def _merge_owned_payload(old: dict | None, new: dict) -> dict:
    if not isinstance(old, dict) or not isinstance(old.get("cards"), dict):
        return new
    cards = {**old["cards"], **new["cards"]}
    old_details = old.get("details") if isinstance(old.get("details"), dict) else {}
    details = dict(old_details)
    for cid, d in (new.get("details") or {}).items():
        cur = dict(details.get(cid) or {})
        for k, v in d.items():
            if v is not None or k not in cur:
                cur[k] = v
        details[cid] = cur
    return {**new, "cards": cards, "details": details}


def _merge_inventory_payload(old: dict | None, new: dict) -> dict:
    if not isinstance(old, dict) or not isinstance(old.get("cards"), list):
        return new
    by_id = {c["id"]: dict(c) for c in old["cards"] if isinstance(c, dict) and c.get("id")}
    for c in new.get("cards") or ():
        if isinstance(c, dict) and c.get("id"):
            by_id[c["id"]] = dict(c)
    return {**new, "cards": [by_id[k] for k in sorted(by_id)]}


def true_end_export(result: dict, generated_at: str) -> dict | None:
    """``true_end`` of inventory-scan.js from a finished 「True End ミッション：未達成」 read: the P cards still without their True
    End. None when the list was not read to its end (the earlier answer stays)."""
    tab = next((t for t in result.get("tabs") or () if t.get("tab") == "produce"), None)
    if result.get("complete") is not True or tab is None:
        return None
    ids = sorted(c for c in {*(result.get("cards") or {}), *(result.get("candidates") or {})} if c.startswith("1"))
    return {"generated_at": generated_at, "open": ids, "count": tab.get("expected_count") or len(ids)}


def drop_true_end(card_id: str | None) -> bool:
    """Take a P card whose True End Maa just reached off the list of the last read. False: no list, or not on it."""
    from tools import card_inventory_scan

    data = _read_js_export(card_inventory_scan.OUT_FILE)
    true_end = (data or {}).get("true_end")
    if not isinstance(true_end, dict) or card_id not in (true_end.get("open") or ()):
        return False
    data["true_end"] = {**true_end, "open": [c for c in true_end["open"] if c != card_id],
                        "count": max(0, int(true_end.get("count") or 0) - 1)}
    card_inventory_scan.write_module(data)
    return True


def _true_end_record(data) -> bool:
    """A 「True End：未達成」 read: about a minute, always read anew, so it neither resumes nor ends another scan's resume."""
    return cf.TE_OPEN in (((data.get("scope") or {}).get("categories") or ()) if isinstance(data, dict) else ())


def latest_partial(run_dir: Path | str, scope: dict | None = None) -> dict | None:
    """Newest non-empty resumable card-scan-*-partial.json newer than any complete scan."""
    root = Path(run_dir)
    if not root.is_dir():
        return None
    newest_complete = ""
    candidates = []
    for path in root.glob("card-scan-*.json"):
        name = path.name
        if not name.endswith("-partial.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and not _true_end_record(data):
                stamp = name.removesuffix(".json")
                if stamp > newest_complete:
                    newest_complete = stamp
            continue
        stamp = name.removesuffix("-partial.json")
        candidates.append((stamp, path))
    valid = []
    for stamp, path in sorted(candidates, reverse=True):
        if newest_complete and stamp <= newest_complete:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("complete") is not False or _true_end_record(data):
            continue
        if scope is not None and data.get("scope") != scope:
            continue
        if not isinstance(data.get("tab_checkpoints"), dict):
            continue
        count = len(data.get("cards") or {}) + len(data.get("candidates") or {})
        if count <= 0:
            continue
        valid.append((count, stamp, path, data))
    if not valid:
        return None
    target_id = valid[0][3].get("scan_id")
    same = [item for item in valid if target_id and item[3].get("scan_id") == target_id]
    chosen = max(same or [valid[0]], key=lambda item: (item[0], item[1]))
    out = dict(chosen[3])
    out["_path"] = str(chosen[2])
    return out


class CardScanRuntime:
    def __init__(self, sink=SINK, run_dir=RUN_DIR, clock=None, card_index=None, write_import=True, save_frames=False):
        self.sink = sink
        self.run_dir = Path(run_dir)
        self.save_frames = save_frames
        self.clock = clock or (lambda: _dt.datetime.now(_dt.timezone.utc))
        self._index = card_index
        self.write_import = write_import
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.options = None
        self.session = None
        self.readers = None
        self.cache = None            # (source selected tab, Decision) until the step's post-action guard / hold completes
        self.popup_cache = None      # cached FilterStep for the current popup frame
        self.filter_tick_box = None
        self.detail_image = None
        self.outcome = None
        self.result = None
        self.run_name = None
        self.frame_dir = None
        self.errors = []             # exceptions swallowed by the Maa glue (never silent: kept in the record)
        self.stop_reason = None
        self._last_ckpt_scrolls = 0
        self._last_ckpt_tabs = 0
        self.popup_frames = 0

    def note_error(self, where, exc):
        self.errors.append(f"{where}: {type(exc).__name__}: {str(exc)[:160]}")

    @property
    def index(self):
        if self._index is None:
            from agent.core import card_inventory as ci

            self._index = ci.CardIndex.from_assets()
        return self._index

    def report(self, outcome, **extra):
        self.outcome = outcome
        payload = {"outcome": outcome, "options": None if self.options is None else {
            "tabs": list(self.options.tabs), "categories": list(self.options.categories),
            "stop_below_ssr": self.options.stop_below_ssr, "resume_record": self.options.resume_record,
            "max_scrolls_per_tab": self.options.max_scrolls_per_tab,
            "max_frames": self.options.max_frames}, **extra}
        self.sink.add("card_scan", payload)
        LOGGER.info("CardScan: %s", json.dumps(payload, ensure_ascii=False, default=str)[:2000])

    # -- actions
    def begin(self, context, p):
        self.reset()
        merged = {}
        try:
            for name in p.get("config_nodes", []):
                merged.update((context.get_node_data(name) or {}).get("attach") or {})
            save_frames = merged.pop("save_frames", None)
            if save_frames is not None and type(save_frames) is not bool:
                raise ValueError("save_frames 须为布尔值")
            self._save_frames_run = self.save_frames if save_frames is None else save_frames
            if not merged.get("scan_id"):
                merged["scan_id"] = uuid.uuid4().hex
            self.options = cs.ScanOptions.from_params(merged)
        except Exception as exc:
            self.report("config_invalid", error=str(exc)[:200])
            return False
        try:
            index = self.index
        except FileNotFoundError as exc:
            # 2026-11-22 (new install): no local card icons (ui/game-assets/manifest.json) -> name it, not a bare abort
            self.note_error("begin", exc)
            self.stop_reason = "card_library_missing"
            self.report("stopped:card_library_missing", errors=list(self.errors))
            return False
        self.readers = ContextReaders(context, index)
        resume = latest_partial(self.run_dir, cs.scan_scope(self.options)) if self.options.resume_record == "latest" else None
        self.session = cs.ScanSession(self.options, self.readers.tiles, self.readers.text, resume=resume)
        self.run_name = f"card-scan-{self.clock().strftime('%Y%m%dT%H%M%SZ')}"
        if self._save_frames_run:
            self.frame_dir = self.run_dir / self.run_name
            self.frame_dir.mkdir(parents=True, exist_ok=True)
        return True

    def decision(self, context, image):
        """Observe once for a Pipeline step; candidate checks must not simulate an input or a wait."""
        from PIL import Image

        if self.session is None:
            return None
        if self.cache is not None:
            return self.cache[1]
        frame = Image.fromarray(image[:, :, ::-1].copy())
        seen = self.session.frames
        decision = self.session.observe(frame)
        self.cache = (cs.selected_tab(image[:, :, ::-1]), decision)
        if self.frame_dir is not None and self.session.frames > seen:
            try:
                frame.save(self.frame_dir / f"frame-{self.session.frames:03d}.png")
            except OSError:
                LOGGER.exception("CardScan frame save failed")
        return decision

    def _save_popup(self, rgb):
        """Every 絞り込み frame of a run that saves its frames (the list frames alone do not show a wrong tick)."""
        if self.frame_dir is None:
            return
        from PIL import Image

        self.popup_frames += 1
        try:
            Image.fromarray(rgb).save(self.frame_dir / f"popup-{self.popup_frames:03d}.png")
        except OSError:
            LOGGER.exception("CardScan popup frame save failed")

    def _write_checkpoint(self):
        if self.session is None or self.result is not None or not self.run_name:
            return
        if not (self.session.records or any(t.resumed for t in self.session.tabs)):
            return
        try:
            snap = self.session.result()
            self.run_dir.mkdir(parents=True, exist_ok=True)
            target = self.run_dir / f"{self.run_name}-partial.json"
            tmp = self.run_dir / f".{self.run_name}-partial.tmp"
            tmp.write_text(json.dumps(snap, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
            replace_file(tmp, target)
        except OSError:
            LOGGER.exception("CardScan periodic checkpoint failed")

    def _maybe_checkpoint(self):
        if self.session is None:
            return
        tabs = getattr(self.session, "tabs", None)
        if not isinstance(tabs, (list, tuple)):
            return
        scrolls = sum(int(getattr(t, "scrolls", 0) or 0) for t in tabs)
        done_tabs = sum(1 for t in tabs if getattr(t, "complete", False))
        if scrolls - self._last_ckpt_scrolls >= 5 or done_tabs > self._last_ckpt_tabs:
            self._write_checkpoint()
            self._last_ckpt_scrolls = scrolls
            self._last_ckpt_tabs = done_tabs

    def advance(self, context, p):
        """A guarded input result or a completed no-input hold permits the next observation, even for identical pixels."""
        del context, p
        if self.session is None:
            return False
        self.cache = None
        self.popup_cache = None
        self.filter_tick_box = None
        self.detail_image = None
        self._maybe_checkpoint()
        return True

    def refused(self, context, p):
        """on_error of a wheel/tab/tile click: the host refused it (or its result is unknown). Re-observe a fresh frame
        (the scan decides whether the list moved); a few per scan, then stop."""
        del context, p
        if self.session is None:
            return False
        self.cache = None
        self.popup_cache = None
        self.filter_tick_box = None
        self.detail_image = None
        return self.session.input_refused()

    def read_detail(self, context, p):
        """Read one open サポート / プロデュース アイドル詳細 frame for the pending uncertain tile."""
        del context, p
        if self.session is None or self.detail_image is None:
            return False
        rgb = self.detail_image
        self.detail_image = None
        self.session.observe_detail(rgb, self.index.meta)
        return True

    def want(self, context, image, p):
        """Match the fixed step decision; the Pipeline's Advance action, never a candidate match, clears it."""
        want = p.get("want")
        if want == "filter_popup":
            if self.session is None or self.readers is None:
                return False
            if self.popup_cache is None:
                rgb = image[:, :, ::-1].copy()
                items = self.readers.popup_ocr(rgb, cf.CONTENT)
                count_text = self.readers.text(rgb, cf.POPUP_COUNT_BOX)
                self.popup_cache = self.session.observe_popup(rgb, items, count_text)
                self._save_popup(rgb)
            step = self.popup_cache
            if step.kind == "tick":
                self.filter_tick_box = step.box
            if step.kind != p.get("kind"):
                return False
            if step.kind == "scroll":
                return step.direction == p.get("direction")
            return True
        if want in ("read_detail", "detail_back"):
            if self.session is None or self.session.pending_detail is None:
                return False
            if want == "read_detail":
                if self.session.detail_read_done:
                    return False
                self.detail_image = image[:, :, ::-1].copy()
                return True
            return self.session.detail_read_done
        if want == "tap_tile" and p.get("slot") is not None:
            if self.cache is None or self.cache[1].kind != "tap_tile" or self.cache[1].slot_id != p.get("slot"):
                return False
            return cs.selected_tab(image[:, :, ::-1]) == self.cache[0]
        state = p.get("is")
        if state is not None:
            if self.session is None:
                return state == "halted"
            final = self.session.final
            if state == "active":
                return final is None
            if state == "finished":
                return final is not None
            if state == "halted":
                return final is not None and final.kind == "stop"
            return False
        decision = self.decision(context, image)
        if decision is None:
            return False
        # Every input candidate also has List.Guard, and the controller binds its fresh frame through FrameGate.
        # A different selected tab must not inherit a cached wheel / tab / back decision during candidate evaluation.
        if decision.kind not in ("hold", "settle") and cs.selected_tab(image[:, :, ::-1]) != self.cache[0]:
            return False
        ok = False
        if want == "tap_tab":
            ok = decision.kind == "tap_tab" and decision.tab == p.get("tab")
        elif want == "tap_tile":
            ok = decision.kind == "tap_tile" and (p.get("slot") is None or decision.slot_id == p.get("slot"))
        elif want == "scroll":
            ok = decision.kind == "scroll" and decision.direction == p.get("direction")
        elif want == "filter_open":
            ok = decision.kind == "filter_open"
        elif want == "hold":
            ok = decision.kind == "hold"
        elif want == "settle":
            ok = decision.kind == "settle"
        elif want == "exit":
            ok = decision.kind in ("leave", "stop")
        return ok

    def finish(self, context, p):
        """At home after the list was left: store the run record and the import files. 2026-11-28 (user: an uncertain
        step must not throw the run away): a partial scan imports what it read too, flagged complete=false; the resource
        page only adds suggestions from it, nothing is removed."""
        del context, p
        if self.session is None:
            self.report("not_started")
            return False
        self.result = result = self.session.result()
        if self.frame_dir is not None:
            result["frames_dir"] = str(self.frame_dir)
        result["errors"] = list(self.errors)
        result["stop_reason"] = self.stop_reason
        name = self.run_name or f"card-scan-{self.clock().strftime('%Y%m%dT%H%M%SZ')}"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        record = self.run_dir / f"{name}{'' if result['complete'] else '-partial'}.json"
        record.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        if result["complete"]:
            try:
                (self.run_dir / f"{name}-partial.json").unlink(missing_ok=True)
            except OSError:
                pass
        written = []
        te_scan = self.options is not None and cf.TE_OPEN in self.options.categories
        # No card at all is an answer too when only the cards without a True End were asked for.
        if (result["cards"] or result.get("candidates") or te_scan and result["complete"]) and self.write_import:
            from tools import card_inventory_scan, owned_levels_scan

            payloads = cs.import_payloads(result, self.clock().isoformat(timespec="seconds"))
            before = _read_js_export(card_inventory_scan.OUT_FILE) or {}
            partial_scope = (self.options is not None
                             and (self.options.tabs != cs.SCAN_TABS or bool(self.options.categories)
                                  or self.options.stop_below_ssr))
            if partial_scope:
                payloads["owned_levels"] = _merge_owned_payload(
                    _read_js_export(owned_levels_scan.OUT_FILE), payloads["owned_levels"])
                payloads["inventory"] = _merge_inventory_payload(
                    _read_js_export(card_inventory_scan.OUT_FILE), payloads["inventory"])
            true_end = (true_end_export(result, payloads["inventory"]["generated_at"]) if te_scan else None) or before.get("true_end")
            if true_end:
                payloads["inventory"]["true_end"] = true_end
            owned_levels_scan.write_module(payloads["owned_levels"])
            card_inventory_scan.write_module(payloads["inventory"])
            written = ["ui/game-assets/owned-levels.js", "ui/game-assets/inventory-scan.js"]
        confirmed_count = len(result["cards"])
        unconfirmed_count = (
            len(set(result.get("candidates") or ()) - set(result["cards"]))
            + max(0, int(result.get("rejected_tiles") or 0))
        )
        self.report("scanned" if result["complete"] else f"partial:{result['outcome']}", record=str(record),
                    frames_dir=result.get("frames_dir"), written=written, cards=confirmed_count,
                    unconfirmed=unconfirmed_count,
                    tabs=result["tabs"])
        return True                     # left the list normally; complete or partial is in the report

    def flush_on_task_end(self, capture_fail_streak=0, control_reason=None):
        """Called by run_tasks when CardScan exits without Finish/Stop (stop button, interrupt, capture streak)."""
        if self.session is None or self.result is not None:
            return
        reason = control_reason or ("capture_fail_streak" if capture_fail_streak else "interrupted")
        if self.stop_reason is None:
            self.stop_reason = reason
        has_progress = bool(self.session.records or any(t.scrolls > 0 or t.resumed for t in self.session.tabs))
        if has_progress:
            self.finish(None, {})
        self.report(f"stopped:{self.stop_reason}", previous=self.outcome, errors=list(self.errors),
                    session_outcome=None if self.session.final is None else self.session.final.reason)

    def stop(self, context, p):
        """Terminal node of every failure path: keep what was read (private record only) and report once."""
        del context
        reason = p.get("reason", "stop")
        if self.stop_reason is None:
            self.stop_reason = reason
            if self.session is not None and self.session.records and self.result is None:
                self.finish(None, {})
            # Always report the stop (a finish() "partial:None" alone would hide why the scan ended).
            self.report(f"stopped:{reason}", previous=self.outcome, errors=list(self.errors),
                        session_outcome=None if self.session is None or self.session.final is None
                        else self.session.final.reason)
        return False


RUNTIME = CardScanRuntime()


class _Recognition(CustomRecognition):
    def __init__(self, runtime=RUNTIME):
        super().__init__()
        self.rt = runtime

    def analyze(self, context, argv):
        p = _params(argv.custom_recognition_param)
        try:
            ok = self.rt.want(context, argv.image, p)
        except Exception as exc:
            LOGGER.exception("CardScan want failed")
            self.rt.note_error("want", exc)
            return None
        if not ok:
            return None
        if p.get("want") == "filter_popup" and p.get("kind") == "tick" and self.rt.filter_tick_box is not None:
            box = tuple(int(v) for v in self.rt.filter_tick_box)
        else:
            roi = argv.roi
            box = (int(roi[0]), int(roi[1]), max(1, int(roi[2])), max(1, int(roi[3]))) if roi is not None else (0, 0, 1, 1)
        return CustomRecognition.AnalyzeResult(box=box, detail={"want": p})


class _Action(CustomAction):
    METHOD = ""

    def __init__(self, runtime=RUNTIME):
        super().__init__()
        self.rt = runtime

    def run(self, context, argv):
        try:
            return bool(getattr(self.rt, self.METHOD)(context, _params(argv.custom_action_param)))
        except Exception as exc:
            LOGGER.exception("CardScan %s failed", self.METHOD)
            self.rt.note_error(self.METHOD, exc)
            return False


class CardScanWant(_Recognition):
    """Step-bound decision of the scan session (tab tap / wheel step / hold / exit / state)."""


class CardScanBegin(_Action):
    METHOD = "begin"


class CardScanAdvance(_Action):
    METHOD = "advance"


class CardScanRefused(_Action):
    METHOD = "refused"


class CardScanFinish(_Action):
    METHOD = "finish"


class CardScanStop(_Action):
    METHOD = "stop"


class CardScanReadDetail(_Action):
    METHOD = "read_detail"


def card_scan_registrations(runtime=None):
    """({recognitions}, {actions}) for registering on a Resource outside the AgentServer (tests / launcher)."""
    runtime = runtime or CardScanRuntime()
    return ({"SC.CardScan.Want": CardScanWant(runtime)},
            {"SC.CardScan.Begin": CardScanBegin(runtime), "SC.CardScan.Advance": CardScanAdvance(runtime),
             "SC.CardScan.Refused": CardScanRefused(runtime), "SC.CardScan.Finish": CardScanFinish(runtime),
             "SC.CardScan.Stop": CardScanStop(runtime), "SC.CardScan.ReadDetail": CardScanReadDetail(runtime)})
