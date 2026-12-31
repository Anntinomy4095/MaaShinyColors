"""Recovery tickets of Match / Grade: 「フェスエントリーチケット」 (1 フェス参加権 each) used before the task's main flow.

2026-12-24 live samples (dev_assets/private/wing_samples/2026-12-23): the only sampled entry is Match main -> スキップ ->
「参加権回復」. The dialog 「フェス参加権回復」 shows two free tickets (left: 1 right, right: 5 rights) and no ジュエル
button. After one 「+」 it shows 使用数 1, 所持数 1,213 -> 1,212 and 参加権 9/20 (was 8/20). 「回復する」 spends nothing: it
opens 「使用確認」 (item, 所持数 1,213 -> 1,212, 参加権 8 -> 9 (+1)); 「使う」 there uses the tickets and 「使用結果」
states item, 所持数 and 参加権 again; 「閉じる」 returns to the スキップ list. Only the left 1-right ticket is ever selected.

``SC.Match.Entry`` / ``SC.Grade.Entry`` go through ``SC.FesTicket.Start`` when the task's switch 「参加权不足时使用回复券」
is on. One run of this step presses 「使う」 at most once, for ``min(cap, shortfall)`` tickets (both tasks together stay
within the policy's ``max_per_run``), after two frames in a row
prove ticket name, count, owned change and the previewed rights. The rights read on Match main afterwards decide the result;
an increase that cannot be proven ends the task as ``recovery_uncertain`` and is never retried. Any problem before
「使う」 is no failure: the dialogs are cancelled and the task goes on with the rights it has.
"""
from __future__ import annotations

import dataclasses
import logging
import re
import time

from agent.core import fes_allocation as fa
from agent.core import match_task as mt
from agent.core import task_common as tc
from agent.core import task_custom

LOGGER = logging.getLogger(__name__)
PREFIX = "SC.FesTicket"
SPEND_ACTION = "fes-ticket-use"
APPROVER = PREFIX + ".Check"
KIND = "festicket"
TICKET_NAME = "フェスエントリーチケット"
BOXES = {"name": (300, 172, 320, 38), "count": (452, 416, 62, 38), "owned": (378, 462, 92, 34),
         "after": (524, 462, 92, 34), "rights": (916, 49, 78, 22)}
LIVE_PAGES = ("SC.Common.Stop.GradeLive", "SC.Grade.Live.Report.AnyGuard", "SC.Grade.Live.Ranking.Guard",
              "SC.Popup.FesResume.Guard")
CONFIRM_BOXES = {"name": (476, 260, 330, 34), "owned": (590, 308, 104, 36), "after": (760, 308, 104, 36),
                 "before": (546, 386, 70, 38), "then": (738, 386, 100, 38)}
RESULT_BOXES = {"name": (344, 334, 242, 30), "owned": (626, 328, 104, 36), "after": (812, 328, 104, 36),
                "before": (640, 370, 70, 36), "then": (816, 370, 100, 36)}
MAX_UNREAD = 6            # dialog / rights frames in a row that cannot be read before the step gives up
MAX_VERIFY_FRAMES = 20    # Match main frames that may still show the old rights after 「使う」
SAMPLE_FRAMES = 12        # frames kept after 「使う」


def _digits(text):
    text = re.sub(r"[,，.．\s]", "", text or "")
    return int(text) if re.fullmatch(r"[0-9]{1,6}", text) else None


def _name(text):
    return re.sub(r"[一－\-―]", "ー", re.sub(r"\s+", "", text or ""))


def _field(vision, image, key, box):
    """One field of a ticket dialog; a reading of another format (a number read as nothing) is read again."""
    known = {"name": lambda text: _name(text) == TICKET_NAME,
             "rights": lambda text: re.match(r"[0-9]{1,2}/[0-9]{1,2}", text or ""),
             "then": lambda text: re.match(r"[0-9]{1,3}[(（]?", text or "")}
    return tc.text_as(vision, image, box, known.get(key, _digits), 0.6)


def tickets_needed(task, config, rights, cap, runs_left=None):
    """How many 1-right tickets this task needs now (0: enough rights, or the cap cannot buy one more run)."""
    current = rights[0]
    if task == "grade":
        cost, reserve = config.cost, config.rights_reserve
        want = max(0, runs_left if runs_left is not None else config.runs_per_day) * cost
    else:
        cost, reserve = 1, config.rights_reserve
        if config.count_mode == "all":     # 「全部用完」 has no target: tickets only when nothing is left to use
            want = 0 if current > reserve else cap
        else:
            want = config.count
        if current < reserve:              # never use tickets just to build up the reserved rights
            return 0
    return fa.tickets_short(want, reserve, current, cost, cap)


@dataclasses.dataclass
class Job:
    task: str
    owner: object            # the Match / Grade TaskRun this step belongs to
    phase: str = "read"      # read -> open -> select -> review -> using -> verify -> done; leaving: cancel what is open
    need: int = 0
    rights: tuple | None = None
    owned: int | None = None
    ready: int = 0
    unread: int = 0
    verify: int = 0
    proven: bool = False     # 「使用結果」 stated exactly this use
    intent: dict | None = None
    saver: object = None


class FesTicketRuntime(task_custom.TaskRuntime):
    KIND = KIND
    SPEND_ACTION = SPEND_ACTION

    def __init__(self, sink=None, authority=None, *, match=None, grade=None, clock=time.monotonic, **kwargs):
        super().__init__(sink, authority, **kwargs)
        self.owners = {"match": match, "grade": grade}
        self.clock = clock
        self.job = None
        self.used_total = 0      # tickets of this run, Match and Grade together
        self._cache = (None, None)

    # -- state
    def _runs_left(self, task):
        runtime = self.owners[task]
        if task != "grade":
            return None
        state, config = runtime.state_now(), runtime.run.config
        return max(0, config.runs_per_day - state.played)

    def state(self, context, image, p):
        want, task, job = p.get("is"), p.get("task"), self.job
        if want == "start":
            runtime = self.owners.get(task)
            run = getattr(runtime, "run", None)
            if run is None or run.finished or (job is not None and job.owner is run):
                return False
            if not getattr(run.config, "use_recovery_tickets", False) or getattr(run.config, "sample_only", False) \
                    or getattr(run, "resume", None) is not None:
                return False
            if not self.can_spend():
                run.notes.append("recovery_ticket_not_enabled")
                return False
            if task == "grade" and self._live_waiting(runtime, context, image):
                return False
            self.job, self._cache = Job(task, run), (None, None)
            return True
        if job is None:
            return False
        if want == "done":
            return job.phase == "done" and job.task == task
        if want == "navigating":
            return job.phase in ("read", "open")
        if want == "failed":
            return job.phase == "failed"
        if want == "hold":     # on this step's own pages the shared BackOne must not leave while a value settles
            vision = self.vision(context)
            return any(vision.hit(node, image) for node in
                       ("SC.Nav.MatchMain.Guard", "SC.Nav.MatchSkip.Guard", PREFIX + ".Dialog.Guard",
                        PREFIX + ".Confirm.Guard", PREFIX + ".Result.Guard"))
        return False

    def _live_waiting(self, runtime, context, image):
        """An unfinished Grade live comes first: its right was already spent, SC.Grade.Main takes it over."""
        if runtime.state_now().open:
            return True
        vision = self.vision(context)
        return any(vision.hit(node, image) for node in LIVE_PAGES)

    def _finish(self, reason=None):
        job = self.job
        job.phase = "done"
        if reason:
            job.owner.notes.append(reason)
        self._log({"event": "done", "task": job.task, "reason": reason, "need": job.need, "rights": job.rights})

    def _give_up(self, reason):
        """Nothing was spent: close what is open and let the task go on with the rights it has."""
        job = self.job
        if job.phase not in ("done", "leaving"):
            job.phase = "leaving"
            job.owner.notes.append("recovery_ticket_skipped:" + reason)
            self._log({"event": "gave_up", "task": job.task, "reason": reason})

    def _decide(self, rights, source):
        job = self.job
        job.rights = rights
        left = max(0, min(max(fa.RECOVERY_CAPS), fa.load_policy().max_per_run) - self.used_total)
        job.need = tickets_needed(job.task, job.owner.config, rights, min(job.owner.config.recovery_cap, left),
                                  self._runs_left(job.task))
        self._log({"event": "rights", "task": job.task, "rights": list(rights), "source": source, "need": job.need})
        return job.need

    # -- reading
    def main_rights(self, vision, image):
        return tc.ratio(tc.rights_text(vision, image, mt.RIGHTS_FIELD, mt.RIGHTS_PATTERN))

    def home_rights(self, context, image):
        from agent.core import item_inventory as ii
        from agent.core import resource_observer as ro

        vision, texts = ro.MaaVision(context), []
        for roi in ro.home_rois():
            texts.extend(vision.ocr(image, roi))
        result = ii.recognise(ro._pil(image), None, "home_counters", texts)
        if not result.get("screen_ok"):
            return None
        items, _ = ro.readings_from_result(result, ro.DEFAULTS["min_ocr"])
        fes = items.get("fes") or {}
        return (fes["count"], fes["max"]) if fes.get("max") else None

    def read_dialog(self, context, image):
        key = self.capture_key(image)
        if self._cache[0] == key:
            return self._cache[1]
        vision = self.vision(context)
        text = {k: _field(vision, image, k, box) for k, box in BOXES.items()}
        ratio = re.match(r"([0-9]{1,2})/([0-9]{1,2})", text["rights"] or "")
        view = {"name": _name(text["name"]), "count": _digits(text["count"]), "owned": _digits(text["owned"]),
                "after": _digits(text["after"]), "rights": (int(ratio[1]), int(ratio[2])) if ratio else None}
        self._cache = (key, view)
        return view

    def _readable(self, view):
        """The dialog values fit each other: owned - count = after."""
        ok = (view["name"] == TICKET_NAME and view["rights"] is not None and None not in
              (view["count"], view["owned"], view["after"]) and view["owned"] - view["count"] == view["after"])
        job = self.job
        job.unread = 0 if ok else job.unread + 1
        if job.unread > MAX_UNREAD:
            self._give_up("dialog_unreadable" if view["name"] == TICKET_NAME else "ticket_not_first")
        return ok

    # -- pipeline steps
    def observe(self, context, image, p):
        """Reads the page of this frame when the phase needs it; never hits (the click nodes follow it)."""
        job = self.job
        if job is None or job.phase not in ("read", "leaving", "verify"):
            return False
        vision = self.vision(context)
        if job.phase == "read":
            if vision.hit("SC.Common.Home.Guard", image):
                rights = self.home_rights(context, image)
                if rights is not None and self._decide(rights, "home") == 0:
                    self._finish()
                elif rights is not None:
                    job.phase = "open"
            return False
        if not vision.hit("SC.Nav.MatchMain.Guard", image):
            return False
        if job.phase == "leaving":
            self._finish()
            return False
        rights = self.main_rights(vision, image)
        before, used = job.intent["rights_before"][0], job.intent["tickets"]
        if rights is not None and before + used <= rights[0] <= before + used + 1:   # +1: the 30-minute recovery
            self._log({"event": "verified", **job.intent, "rights_after": list(rights)})
            job.rights = rights
            self._finish(f"recovery_tickets_{used}_rights_{before}->{rights[0]}")
            return False
        job.verify += 1
        if job.verify > MAX_VERIFY_FRAMES and job.proven:     # 「使用結果」 stated the use; only this counter is unread
            self._finish("rights_after_unread")
        elif job.verify > MAX_VERIFY_FRAMES:
            self._uncertain("rights_after_not_observed")
        return False

    def plan(self, context, image, p):
        """``step``: does this frame's click belong to the current phase? Each page guard is a sibling of the node."""
        job, step = self.job, p.get("step")
        if job is None:
            return False
        if step == "open_skip":
            if job.phase not in ("read", "open"):
                return False
            rights = self.main_rights(self.vision(context), image)
            if rights is None or rights[1] != mt.RIGHTS_MAXIMUM:
                job.unread += 1
                if job.unread > MAX_UNREAD:
                    self._give_up("rights_unreadable")
                return False
            job.unread = 0
            if self._decide(rights, "match_main") == 0:
                self._finish()
                return False
            job.phase = "open"
            return True
        if step == "open_dialog":
            if job.phase != "open":
                return False
            job.phase = "select"
            return True
        if step == "skip_cancel":
            return job.phase in ("leaving", "verify")
        if step == "empty_close":
            self._give_up("skip_list_empty")
            return True
        if step == "dialog_cancel":
            return job.phase in ("leaving", "verify")
        if step == "result_close":
            return job.phase == "verify"
        if step == "confirm_cancel":
            return job.phase == "leaving"
        if step in ("plus", "review"):
            if job.phase != "select":
                return False
            view = self.read_dialog(context, image)
            if not self._readable(view):
                return False
            if view["count"] > job.need or view["owned"] < job.need:
                self._give_up("count_above_need" if view["count"] > job.need else "not_enough_tickets")
                return False
            if step == "plus":
                return view["count"] < job.need
            if view["count"] != job.need:
                return False
            job.phase = "review"
            return True
        return False

    def read_confirm(self, context, image, boxes=CONFIRM_BOXES):
        """「使用確認」 or 「使用結果」: item, owned -> after, rights before -> then."""
        vision = self.vision(context)
        text = {k: _field(vision, image, k, box) for k, box in boxes.items()}
        then = re.match(r"([0-9]{1,3})[(（]?", text["then"] or "")
        return {"name": _name(text["name"]), "owned": _digits(text["owned"]), "after": _digits(text["after"]),
                "before": _digits(text["before"]), "then": int(then[1]) if then else None}

    def check(self, context, image, p):
        """「使う」 of 「使用確認」: the last positive check and the one-shot grant bound to this frame."""
        job = self.job
        if job is None or job.phase != "review":
            return False
        view = self.read_confirm(context, image)
        if None in view.values() or view["name"] != TICKET_NAME or view["owned"] - job.need != view["after"] \
                or view["then"] - job.need != view["before"] or not job.rights[0] <= view["before"] <= job.rights[0] + 1:
            job.ready, job.unread = 0, job.unread + 1
            if job.unread > MAX_UNREAD:
                self._log({"event": "confirm_mismatch", "task": job.task, "need": job.need, "read": view})
                self._give_up("confirm_mismatch")
            return False
        job.ready += 1
        if job.ready < 2:       # two frames in a row
            return False
        job.intent = {"task": job.task, "item": TICKET_NAME, "tickets": job.need, "owned_before": view["owned"],
                      "rights_before": [view["before"], job.rights[1]], "time": self.now().isoformat()}
        if not self._log({"event": "intent", **job.intent}):
            self._give_up("log_write_failed")
            return False
        refusal = self.authorize(image, APPROVER)
        if refusal is not None:
            self._log({"event": "refused", **job.intent, "reason": str(refusal)})
            self._give_up("spend_refused")
            return False
        job.phase = "using"
        self.used_total += job.need
        job.saver = tc.FrameSaver("fes-ticket-after", self.sample_root, self.now, SAMPLE_FRAMES)
        return True

    def used(self, context, image, p):
        """After 「使う」: 「使用結果」 states exactly this use (or one of the pages behind it is back)."""
        job = self.job
        if job is None or job.phase != "using":
            return False
        try:
            job.saver.save(image)
        except Exception:
            LOGGER.debug("sample frame not saved", exc_info=True)
        vision, intent = self.vision(context), job.intent
        if vision.hit(PREFIX + ".Result.Guard", image):
            view = self.read_confirm(context, image, RESULT_BOXES)
            if view != {"name": TICKET_NAME, "owned": intent["owned_before"],
                        "after": intent["owned_before"] - intent["tickets"], "before": intent["rights_before"][0],
                        "then": intent["rights_before"][0] + intent["tickets"]}:
                return False
            job.proven = True
            self._log({"event": "result", **intent, "read": view})
        elif vision.hit(PREFIX + ".Dialog.Guard", image):
            view = self.read_dialog(context, image)
            if view["count"] != 0 or view["owned"] != job.intent["owned_before"] - job.intent["tickets"]:
                return False
        elif not (vision.hit("SC.Nav.MatchSkip.Guard", image) or vision.hit("SC.Nav.MatchMain.Guard", image)):
            return False
        job.phase = "verify"
        return True

    # -- actions
    def _uncertain(self, reason):
        job = self.job
        outcome = self.authority.last_outcome(SPEND_ACTION) if self.authority is not None else None
        if outcome == "denied":          # the click never left: nothing was spent
            self._log({"event": "refused", **(job.intent or {}), "reason": "click_denied_before_send"})
            job.phase = "review"
            self.used_total -= job.need
            self._give_up("click_denied")
            return
        self._log({"event": "uncertain", **(job.intent or {}), "reason": reason})
        job.phase = "failed"
        job.owner.finish("recovery_uncertain", reason)
        self.owners[job.task].report()

    def give_up(self, context, p):
        """Timeout or a refused click. True: the task goes on; False: the ticket use is uncertain, the task ends."""
        job = self.job
        if job is None:
            return False
        if job.phase == "verify" and job.proven:
            self._finish("rights_after_unread")
        elif job.phase in ("using", "verify"):
            self._uncertain("result_not_observed")
        elif job.phase not in ("done", "failed"):
            self._give_up("screen_not_reached")
        if job.phase == "failed":
            return False
        self._finish()
        return True


RECOGNITIONS = {"State": "state", "Observe": "observe", "Plan": "plan", "Check": "check", "Used": "used"}
ACTIONS = {"GiveUp": "give_up"}


def fes_ticket_registrations(runtime):
    return task_custom.registrations(runtime, PREFIX, RECOGNITIONS, ACTIONS)


def for_tasks(sink, match, grade):
    """The ticket step of a launcher / AgentServer process, sharing the authority and log folder of its tasks."""
    return FesTicketRuntime(sink, match.authority, match=match, grade=grade, now=match.now, log_root=match.log.root,
                            sample_root=match.sample_root, capture_seq=match.capture_seq)
