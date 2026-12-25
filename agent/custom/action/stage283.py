"""AgentServer registrations of the 283 Stage executor (assets/resource/base/pipeline/stage283.json).

The session here has NO input authority (``Stage283Executor(input_enabled=False)``): a decided tap stops the run with
``input_disabled`` instead of approving its Click node. Live input exists only in the supervised launcher entry
(``tools/run_tasks.py --live --supervised-task`` with ``Stage283Auto``), which builds its own executor; every
``SC.Stage283.Click.*`` node stays ``enabled: false`` in the shipped Pipeline.
"""
from __future__ import annotations

from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from agent.core import stage283_exec as ex

SESSION = ex.Stage283Executor()
_RECOGNITIONS, _ACTIONS = ex.registrations(SESSION)


@AgentServer.custom_recognition("SC.Stage283.State")
class Stage283State(CustomRecognition):
    def analyze(self, context, argv):
        return _RECOGNITIONS["SC.Stage283.State"].analyze(context, argv)


@AgentServer.custom_recognition("SC.Stage283.Decide")
class Stage283Decide(CustomRecognition):
    def analyze(self, context, argv):
        return _RECOGNITIONS["SC.Stage283.Decide"].analyze(context, argv)


@AgentServer.custom_action("SC.Stage283.Begin")
class Stage283Begin(CustomAction):
    def run(self, context, argv):
        return _ACTIONS["SC.Stage283.Begin"].run(context, argv)


@AgentServer.custom_action("SC.Stage283.Stop")
class Stage283Stop(CustomAction):
    def run(self, context, argv):
        return _ACTIONS["SC.Stage283.Stop"].run(context, argv)
