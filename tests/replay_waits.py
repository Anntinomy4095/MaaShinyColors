"""Shorter Pipeline waits for replays whose frame is never recognised: the node gives up after seconds, not after the
60-90 s a loading game may need."""
from __future__ import annotations

from unittest import mock

from agent.core import popup_fallback


def short_waits(limit_ms: int = 8000):
    from tests.test_task_launcher import pipeline_nodes

    install = popup_fallback.install

    def shortened(resource, *args, **kwargs):
        result = install(resource, *args, **kwargs)
        waits = {name: {"timeout": limit_ms} for name, node in pipeline_nodes().items()
                 if node.get("next") and node.get("timeout", 20000) > limit_ms}
        assert resource.override_pipeline(waits)
        return result

    return mock.patch.object(popup_fallback, "install", shortened)
