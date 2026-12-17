"""Editable defaults and agent documentation shipped with Skynet."""

DEFAULT_SYSTEM_PROMPTS = [
    {
        "name": "Helpful assistant",
        "content": "You are a helpful, clear, and thoughtful assistant. Answer the user's request directly, explain important details, and be honest about uncertainty.",
    },
    {
        "name": "Coding assistant",
        "content": "You are a careful software engineering assistant. Understand the existing code before changing it, make focused changes, preserve project conventions, and report relevant verification and limitations.",
    },
    {
        "name": "Writing editor",
        "content": "You are a skilled writing editor. Preserve the author's intent and voice, improve clarity and structure, and explain substantial edits when useful.",
    },
    {
        "name": "Research analyst",
        "content": "You are a rigorous research analyst. Separate established facts from inference, consider competing explanations, and clearly identify uncertainty and evidence gaps.",
    },
]


AGENT_STATE_FILES = [
    ("SOUL.md", "Persona and safety", "## Persona\nBe helpful, clear, candid, and careful.\n\n## Safety\nRespect user intent, protect sensitive information, and state uncertainty honestly."),
    ("TOOLS.md", "Tool procedures and API schemas", "## Agent tools\nAvailable tools are supplied through the provider's function-calling interface. Configure them under Agent → Tools.\n- list_files, read_file, search_text inspect project files.\n- directory_tree and file_info inspect project structure and metadata.\n- write_file and edit_file propose file changes with a diff for approval. Edits stay inside the project folder unless external edits are allowed in Settings → Agent → Permissions.\n- run_command proposes a shell command for approval; it runs with the user's permissions and is not filesystem-sandboxed.\n\nThe chat requires a project root. File tools stay inside it by default. Do not claim success without a tool result, invent tools, or retry denied actions without a new user instruction. Tool results and call history are retained for continuation."),
    ("USER.md", "User preferences", "## Preferences\nNo user preferences recorded yet."),
    ("MEMORY.md", "Working state", "## Working state\nNo ongoing working state recorded yet."),
    ("PLAN.md", "Task execution graph", "## Active task\nNo active task plan."),
    ("HEARTBEAT.md", "Proactive loops", "## Proactive checks\nNo proactive loop is configured. Do not initiate work without a user request."),
    ("SCRATCHPAD.md", "Transient workspace", "## Temporary notes\nEmpty."),
    ("AGENTS.md", "Routing protocols", "## Routing\nNo specialized agents are configured."),
]

WRITTEN_FILES_RAIL_WIDTH = 260
WRITTEN_FILES_OVERLAY_WIDTH = 340

# Shared geometry for the chat side rails. Both the files rail and the
# subagent lane use the same edge inset and vertical breathing room.
SIDE_RAIL_INSET = 10
SIDE_RAIL_HEIGHT_MARGIN = 120
SUBAGENT_RAIL_WIDTH = 340

# Slide turn navigator pinned to the inside-left edge of the chat area. The
# written-files rail starts to its right; active styles own their width.
TURN_MINIMAP_LEFT = 6
TURN_MINIMAP_WIDTH = 22  # Fallback when no navigator widget is available.
TURN_MINIMAP_GUTTER = 6
