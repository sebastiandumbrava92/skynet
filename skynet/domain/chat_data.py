"""Pure conversation/message presentation and capability rules.

This module is the public facade; implementation lives in focused sibling
modules.
"""

from __future__ import annotations

from skynet.domain.chat_compaction import (
    apply_chat_limits as apply_chat_limits,
)
from skynet.domain.chat_compaction import (
    apply_message_limits as apply_message_limits,
)
from skynet.domain.chat_compaction import (
    chat_message_count as chat_message_count,
)
from skynet.domain.chat_compaction import (
    compact_chat_for_storage as compact_chat_for_storage,
)
from skynet.domain.chat_compaction import (
    compact_message_for_storage as compact_message_for_storage,
)
from skynet.domain.chat_compaction import (
    message_character_count as message_character_count,
)
from skynet.domain.chat_compaction import (
    thinking_for_message as thinking_for_message,
)
from skynet.domain.chat_compaction import (
    tool_events_for_message as tool_events_for_message,
)
from skynet.domain.chat_metrics import (
    conversation_group as conversation_group,
)
from skynet.domain.chat_metrics import (
    metrics_text as metrics_text,
)
from skynet.domain.chat_metrics import (
    turn_completion_text as turn_completion_text,
)
from skynet.domain.chat_metrics import (
    turn_summary_metrics_text as turn_summary_metrics_text,
)
from skynet.domain.chat_search import (
    SEARCH_FIELD_KEYS as SEARCH_FIELD_KEYS,
)
from skynet.domain.chat_search import (
    SEARCH_SCOPE_FIELDS as SEARCH_SCOPE_FIELDS,
)
from skynet.domain.chat_search import (
    chat_search_fields as chat_search_fields,
)
from skynet.domain.chat_search import (
    chat_search_text as chat_search_text,
)
from skynet.domain.chat_search import (
    message_search_text as message_search_text,
)
from skynet.domain.chat_search import (
    search_fields_match as search_fields_match,
)
from skynet.domain.chat_search import (
    search_scopes as search_scopes,
)
from skynet.domain.chat_search import (
    search_terms as search_terms,
)
from skynet.domain.chat_transcript import (
    PROMPT_PREVIEW_CHARS as PROMPT_PREVIEW_CHARS,
)
from skynet.domain.chat_transcript import (
    PROMPT_PREVIEW_LINES as PROMPT_PREVIEW_LINES,
)
from skynet.domain.chat_transcript import (
    _duration_text as _duration_text,
)
from skynet.domain.chat_transcript import (
    _execution_label as _execution_label,
)
from skynet.domain.chat_transcript import (
    final_message_text as final_message_text,
)
from skynet.domain.chat_transcript import (
    hidden_transcript_output as hidden_transcript_output,
)
from skynet.domain.chat_transcript import (
    model_capabilities as model_capabilities,
)
from skynet.domain.chat_transcript import (
    model_context_limit as model_context_limit,
)
from skynet.domain.chat_transcript import (
    prompt_preview as prompt_preview,
)
from skynet.domain.chat_transcript import (
    transcript_display_policy as transcript_display_policy,
)
from skynet.domain.chat_transcript import (
    transcript_display_steps as transcript_display_steps,
)
from skynet.domain.chat_transcript import (
    transcript_execution_steps as transcript_execution_steps,
)
from skynet.domain.chat_transcript import (
    user_message_content as user_message_content,
)
