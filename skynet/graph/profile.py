"""Graph profile for the Skynet chat action graph."""

from __future__ import annotations

from graphcore.model.graph import (
    GraphProfile,
    KindRegistry,
    KindSpec,
    LinkKind,
    LinkKindRegistry,
)

CHAT_PROFILE = GraphProfile(
    name="skynet-chat",
    kinds=KindRegistry(
        (
            KindSpec("prompt", "Prompt", "Prompts", "prompt", size=(230.0, 98.0)),
            KindSpec("assistant", "Assistant", "Assistants", "reply", size=(230.0, 98.0)),
            KindSpec("agent", "Agent", "Agents", "agent", size=(250.0, 108.0)),
            KindSpec("action_group", "Actions", "Action groups", "act", size=(210.0, 90.0)),
            KindSpec("diff", "File diff", "File diffs", "diff", size=(210.0, 88.0)),
        ),
        default="action_group",
    ),
    link_kinds=LinkKindRegistry(
        (
            LinkKind("next", "sequence", description="The next turn in time."),
            LinkKind("replies", "sequence", description="An assistant replies to a prompt."),
            LinkKind("executes", "sequence", description="An assistant reply runs the agent."),
            LinkKind("performs", "sequence", description="An agent performs a group of actions."),
            LinkKind("current", "sequence", description="The first diff of a file stack."),
            LinkKind("evolves", "state", description="A file diff evolves from the previous one."),
            LinkKind("informed", "work", description="A read or search informed a subsequent edit."),
            LinkKind("retries", "state", description="A follow-up attempt after a failed or denied step."),
        ),
        default="next",
    ),
    categories=("sequence", "state", "work", "other"),
)
