"""Maa glue shared by the B5 tasks (Training, GradeFes, MatchSkip): screen reading and runtime-bound
custom recognitions/actions. Rules live in the per-task ``*_task.py`` modules; no input happens here.

Each task has one runtime per launcher process (tools/run_tasks.py builds it with the controller's spend
authority; the AgentServer registrations under agent/custom/action use runtimes WITHOUT authority, so a PI shell
can navigate and read but never spend). A runtime exposes plain methods; ``RuntimeRecognition`` /
``RuntimeAction`` bind one Maa registration to one method.
"""
from __future__ import annotations

import json
import logging
import re

from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from agent.core import ocr_memo
from agent.core import task_common as tc

LOGGER = logging.getLogger(__name__)
THRESHOLD = 0.95
NUM_THRESHOLD = 0.85
DEFAULT_TEXT_THRESHOLD = 0.80


class Vision:
    """Screen reading through the Maa context: named template/colour nodes and fixed-box OCR."""

    def __init__(self, context):
        self.context = context

    def hit(self, node, image):
        detail = self.context.run_recognition(node, image)
        return bool(detail is not None and detail.hit)

    def _rec(self, pixels, pattern, threshold=NUM_THRESHOLD):
        from maa.pipeline import JOCR
        height, width = pixels.shape[:2]
        param = JOCR(expected=[pattern], roi=(0, 0, width, height), threshold=threshold, only_rec=True)
        results = ocr_memo.results(self.context, param, pixels)
        if len(results) != 1 or float(results[0].score) < threshold:
            return None, None
        text = re.sub(r"\s+", "", results[0].text or "")
        return (text, float(results[0].score)) if re.fullmatch(pattern, text) else (None, None)

    def number(self, image, crop, kind, pattern, cutoff=128, unanimous=False):
        """Fixed-crop numeric OCR with fallback cutoffs; unanimous accepts full unanimity >= 0.85 or strict majority >= 0.90."""
        if not unanimous:
            for c in (cutoff, cutoff - 24, cutoff + 24):
                pixels = tc.numeric_pixels(image, crop, kind, c)
                text = None if pixels is None else self._rec(pixels, pattern)[0]
                if text is not None:
                    return text
            return None
        counts, best = {}, {}
        total = len(tc.LEVEL_VARIANTS)
        for variant in tc.LEVEL_VARIANTS:
            pixels = tc.numeric_pixels(image, crop, kind, cutoff, variant)
            text, score = (None, None) if pixels is None else self._rec_loose(pixels, pattern)
            if text is None:
                continue
            counts[text] = counts.get(text, 0) + 1
            best[text] = max(best.get(text, 0.0), score or 0.0)
            # Count every variant in the denominator, even those not run yet. Once a strict
            # majority clears 0.90 no remaining vote can change it. Weaker reads still need all votes.
            if counts[text] >= 2 and counts[text] * 2 > total and best[text] >= 0.90:
                return text
            if counts[text] == total and best[text] >= NUM_THRESHOLD:
                return text
        return None

    def rec(self, pixels, pattern):
        """only_rec OCR of already processed pixels (score >= 0.85, full-pattern match); text or None."""
        return self._rec(pixels, pattern)[0]

    def _rec_loose(self, pixels, pattern):
        """only_rec without the score threshold (unanimity decides); still a full-pattern match."""
        from maa.pipeline import JOCR
        height, width = pixels.shape[:2]
        param = JOCR(expected=[pattern], roi=(0, 0, width, height), threshold=0.0, only_rec=True)
        results = ocr_memo.results(self.context, param, pixels)
        if len(results) != 1:
            return None, None
        text = re.sub(r"\s+", "", results[0].text or "")
        return (text, float(results[0].score)) if re.fullmatch(pattern, text) else (None, None)

    def fixed_line(self, image, roi, threshold=0.90):
        """One short line at a known place, read without the text detector (it skips small isolated labels): the box and
        a slightly smaller one must give the same text, both >= ``threshold``; else None."""
        from maa.pipeline import JOCR
        x, y, w, h = roi
        seen = set()
        for box in ((x, y, w, h), (x + 3, y + 2, w - 6, h - 4)):
            param = JOCR(expected=[".+"], roi=box, threshold=threshold, only_rec=True)
            found = ocr_memo.results(self.context, param, image)
            if len(found) != 1 or float(found[0].score) < threshold:
                return None
            seen.add(tc.normalize_text(found[0].text or ""))
        return (seen.pop() or None) if len(seen) == 1 else None

    def other_texts(self, image, roi, threshold=DEFAULT_TEXT_THRESHOLD):
        """Other readings of one fixed box, for ``task_common.text_as`` once the normal read does not fit: the box
        enlarged, then the box without the text detector. A wider box is not one of them: it took "20/20" for "0/20"
        (measured 2026-12-31)."""
        import numpy as np
        x, y, w, h = roi
        if int(np.ptp(image[y:y + h, x:x + w].mean(axis=2))) < 24:
            return    # an empty place: nothing to read again
        larger = tc.enlarged_box(image, roi)
        yield self.text(larger, (0, 0, larger.shape[1], larger.shape[0]), threshold)
        yield self.fixed_line(image, roi)

    def rows(self, image, roi, threshold=0.3):
        """Every OCR row inside ``roi`` as (text, [x, y, w, h])."""
        from maa.pipeline import JOCR
        param = JOCR(expected=[".+"], roi=tuple(roi), threshold=threshold)
        return [(r.text, [int(v) for v in r.box]) for r in ocr_memo.results(self.context, param, image)
                if isinstance(r.text, str) and r.text.strip()]

    def text(self, image, roi, threshold=DEFAULT_TEXT_THRESHOLD):
        """Japanese det+rec OCR inside one fixed box; keeps clean rows >= ``threshold`` inside box (+4 px margin)."""
        from maa.pipeline import JOCR
        param = JOCR(expected=[".+"], roi=tuple(roi), threshold=threshold)
        raw_rows = [{"text": r.text, "score": float(r.score), "box": list(r.box)}
                    for r in ocr_memo.results(self.context, param, image)]
        x, y, w, h = roi
        rows = [r for r in raw_rows
                if isinstance(r["text"], str) and r["text"].strip() and r["score"] >= threshold
                and r["box"][0] >= x - 4 and r["box"][1] >= y - 4
                and r["box"][0] + r["box"][2] <= x + w + 4 and r["box"][1] + r["box"][3] <= y + h + 4]
        if not rows:
            return None
        lines = []
        for row in sorted(rows, key=lambda r: r["box"][1] + r["box"][3] / 2):
            centre = row["box"][1] + row["box"][3] / 2
            if lines and abs(lines[-1][0] - centre) < 10:
                lines[-1][1].append(row)
            else:
                lines.append([centre, [row]])
        text = "".join(r["text"] for _, line in lines for r in sorted(line, key=lambda r: r["box"][0]))
        return tc.normalize_text(text) or None


class TaskRuntime:
    """Base runtime: config merge, report, abort and spend-error bookkeeping shared by the B5 tasks."""
    KIND = None            # report kind / log prefix
    RUN = tc.TaskRun
    CONFIG = None          # config class with from_params / to_dict
    SPEND_ACTION = None    # the one consuming table action of the task (None: never spends)

    def __init__(self, sink=None, authority=None, log_root=tc.LOG_ROOT, now=None, vision=Vision,
                 sample_root=tc.SAMPLE_ROOT, capture_seq=None):
        self.sink, self.authority, self.vision = sink, authority, vision
        self.now = now or tc.utc_now
        self.log = tc.JsonlLog(self.KIND, log_root, self.now)
        self.sample_root = sample_root
        self.capture_seq = capture_seq
        self.run = None

    # -- helpers
    def capture_number(self):
        if self.capture_seq is not None:
            try:
                seq = self.capture_seq()
            except (AttributeError, RuntimeError):
                seq = None
            if type(seq) is int and seq > 0:
                return seq
        return None

    def capture_key(self, image):
        """Group the Pipeline's candidate checks for one capture. Evidence and spend checks still hash the image."""
        seq = self.capture_number()
        return ("capture", seq) if seq is not None else tc.image_digest(image)

    def can_spend(self):
        return (self.SPEND_ACTION is not None and self.authority is not None
                and self.authority.can_spend(self.SPEND_ACTION))

    def _log(self, record):
        try:
            self.log.append(record)
            return True
        except Exception:  # never spend without the log line
            LOGGER.exception("%s log write failed", self.KIND)
            return False

    def report(self):
        run = self.run
        if run is None or run.reported:
            return
        run.reported = True
        payload = run.summary()
        if self.sink is not None:
            self.sink.add(self.KIND, payload)
        LOGGER.info("%s: %s", self.KIND, json.dumps(payload, ensure_ascii=False, default=str))

    # -- actions
    def begin(self, context, p):
        merged = {}
        try:
            for name in p.get("config_nodes", []):
                data = context.get_node_data(name) or {}
                merged.update(data.get("attach") or {})
            config = self.CONFIG.from_params(merged)
        except Exception as exc:
            self.run = self.RUN(self.CONFIG(), self.log)
            self.run.finish("config_invalid", str(exc)[:200])
            self.report()
            return False
        self.run = self.RUN(config, self.log)
        self.started(self.run)
        return True

    def started(self, run):
        """Hook: inspect the day's log right after Begin (e.g. nothing to do today)."""

    def finish_action(self, context, p):
        run = self.run
        self.report()
        return bool(run is not None and run.succeeded)

    def awaiting_spend(self):
        return self.run is not None and self.run.phase == "awaiting_result"

    def abort(self, context, p):
        run = self.run
        if run is not None:
            if self.awaiting_spend():
                self.spend_error(context, p)
            else:
                run.finish("timeout", "unknown_or_unhandled_screen")
        self.report()
        return False

    def spend_error(self, context, p):
        run = self.run
        if run is None:
            return False
        outcome = self.authority.last_outcome(self.SPEND_ACTION) if self.authority is not None else None
        intent = run.intent or {}
        if outcome == "denied":
            self._log({"event": "refused", **intent, "reason": "click_denied_before_send"})
            run.phase = "spend_error"
            run.finish("spend_refused", "click_denied_before_send")
        else:
            self._log({"event": "uncertain", **intent, "reason": "result_not_observed:" + str(outcome)})
            run.phase = "spend_error"
            run.finish("spend_uncertain", "result_not_observed")
        self.report()
        return False

    def state(self, context, image, p):
        """``{"is": "active" | "finished" | "halted" | <task extras>}``; no screen reading."""
        run, want = self.run, p.get("is")
        if run is None:
            return False
        if want == "active":
            return run.active
        if want == "finished":
            return run.finished and not run.halted
        if want == "halted":
            return run.halted
        return self.extra_state(want, context, image, p)

    def extra_state(self, want, context, image, p):
        return False

    def authorize(self, image, approver):
        """One-shot grant for the task's consuming action, bound to this exact frame; None on success."""
        if not self.can_spend():
            return "spend_not_enabled"
        return self.authority.authorize(self.SPEND_ACTION, image, approver)


def _hit(argv, detail, target=None):
    roi = target if target is not None else argv.roi
    box = (int(roi[0]), int(roi[1]), max(1, int(roi[2])), max(1, int(roi[3]))) if roi is not None else (0, 0, 1, 1)
    return CustomRecognition.AnalyzeResult(box=box, detail=detail)


class RuntimeRecognition(CustomRecognition):
    """Maa custom recognition bound to ``runtime.<method>(context, image, params) -> bool`` (or the box of a dynamic target)."""

    def __init__(self, runtime, method):
        super().__init__()
        self.runtime, self.method = runtime, method

    def analyze(self, context, argv):
        p = tc.params(argv.custom_recognition_param)
        try:
            ok = getattr(self.runtime, self.method)(context, argv.image, p)
        except Exception as exc:  # unreadable -> no hit; the runtime records why when it can
            LOGGER.exception("%s.%s failed", self.runtime.KIND, self.method)
            run = self.runtime.run
            if run is not None:
                run.note({"error": self.method, "detail": str(exc)[:160]})
            return None
        return _hit(argv, {"method": self.method, **p}, ok if isinstance(ok, tuple) else None) if ok else None


class RuntimeAction(CustomAction):
    """Maa custom action bound to ``runtime.<method>(context, params) -> bool``."""

    def __init__(self, runtime, method):
        super().__init__()
        self.runtime, self.method = runtime, method

    def run(self, context, argv):
        try:
            return bool(getattr(self.runtime, self.method)(context, tc.params(argv.custom_action_param)))
        except Exception:
            LOGGER.exception("%s.%s failed", self.runtime.KIND, self.method)
            return False


def registrations(runtime, prefix, recognitions, actions):
    """({name: recognition}, {name: action}) for one runtime; ``recognitions``/``actions`` map suffix -> method."""
    return ({f"{prefix}.{suffix}": RuntimeRecognition(runtime, method) for suffix, method in recognitions.items()},
            {f"{prefix}.{suffix}": RuntimeAction(runtime, method) for suffix, method in actions.items()})
