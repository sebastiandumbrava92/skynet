"""Compact revision fingerprints for invalidating the Inspect action graph.

The implementations live in :mod:`skynet.ui.inspector.revision_cache` so
Activity, Trace, and Graph share one bounded cache.
"""

from __future__ import annotations

from skynet.ui.inspector.revision_cache import (
    conversation_digest as conversation_digest,
)
from skynet.ui.inspector.revision_cache import (
    event_revision as event_revision,
)
from skynet.ui.inspector.revision_cache import (
    message_revision as message_revision,
)
from skynet.ui.inspector.revision_cache import (
    steps_revision as steps_revision,
)
from skynet.ui.inspector.revision_cache import (
    subagents_revision as subagents_revision,
)

_event_revision = event_revision
_steps_revision = steps_revision
_message_revision = message_revision
_conversation_digest = conversation_digest
_subagents_revision = subagents_revision
