"""Run-scoped, one-ticket-at-a-time recovery for the two Fes pipelines."""
from agent.core import fes_allocation as fa, fes_recovery as fr


class TicketFlow:
    def __init__(self, *args, ticket_usage=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.ticket_usage = {} if ticket_usage is None else ticket_usage
        self.recovery = None

    def ticket_available(self):
        config = self.run.config
        if not config.use_recovery_tickets or not self.can_spend():
            return False
        policy = fa.load_policy()
        return (not fa.recovery_refusal(True, config.recovery_cap, policy)
                and self.ticket_usage.get(self.KIND, 0) < config.recovery_cap
                and sum(self.ticket_usage.values()) < min(3, policy.max_per_run)
                and self.authority.can_spend("fes-recovery-use"))

    def prepare_ticket(self, rights):
        config = self.run.config
        if not config.use_recovery_tickets or rights is None or rights[1] != 20:
            return False
        if self.KIND == "grade":
            # The game offers the recovery dialog on mode selection only with no rights.
            if rights[0] or config.rights_reserve:
                return False
            need = config.cost
        else:
            if rights[0] < config.rights_reserve:
                return False  # do not use tickets just to build the reserved balance
            need = min(20, (1 if config.count_mode == "all" else config.count) + config.rights_reserve)
        gap = need - rights[0]
        if gap <= 0 or need > 20 or not self.ticket_available():
            return False
        self.recovery = fr.Recovery(5 if gap >= 5 else 1, rights[0], self.KIND)
        return True

    def ticket_failure(self, reason):
        if self.recovery is not None and not self.run.finished:
            uncertain = self.recovery.uncertain
            self._log({"event": "ticket_uncertain" if uncertain else "ticket_stopped", "reason": reason})
            self.run.finish("spend_uncertain" if uncertain else "recovery_failed", reason)
        return False

    def ticket_step(self, context, image, want):
        flow = self.recovery
        run = self.run
        if want == "ready":
            return flow is None and run.phase == "skip_opened"
        if flow is None or run.finished:
            return False
        if want == "begin":
            run.phase = "recovering"
            return True
        if run.phase != "recovering":
            return False
        vision = self.vision(context)
        if want == "entry":
            return flow.phase == "select" and fr.match_entry(vision, image, flow.before)
        expected = {"select": f"plus{flow.ticket}", "review": "review", "confirm": "use",
                    "result": "close", "return": "done"}
        if want != expected.get(flow.phase):
            return False
        action = flow.step(vision, image)
        if action == "wait":
            return False
        if action != want:
            return self.ticket_failure(flow.reason or "recovery_mismatch")
        record = {"ticket": flow.ticket, "stock": flow.stock, "before": flow.before, "after": flow.after}
        if action == "use":
            flow.uncertain = False
            if not self.ticket_available() or not self._log({"event": "ticket_intent", **record}):
                return self.ticket_failure("ticket_not_authorized")
            refusal = self.authority.authorize("fes-recovery-use", image, f"SC.{self.KIND.title()}.Recovery.Use")
            if refusal:
                return self.ticket_failure(str(refusal))
            flow.uncertain = True
            self.ticket_usage[self.KIND] = self.ticket_usage.get(self.KIND, 0) + 1
        elif action == "close":
            run.note({"ticket_verified": record})
            if not self._log({"event": "ticket_verified", **record}):
                return self.ticket_failure("ticket_log_failed")
        elif action == "done":
            run.rights = (flow.after, 20)
            self.recovery = None
            if self.KIND == "match":
                if self.prepare_ticket(run.rights):
                    return True
                resolved = run.config.resolved(run.rights)
                if resolved is None:
                    run.finish("rights_reserved", "ticket_budget_reached")
                else:
                    run.config = run.planner.config = resolved
                    run.phase = "skip_opened"
            else:
                run.phase = "joined"
        return True
