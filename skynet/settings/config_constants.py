"""Constants and schema bounds for configuration normalization."""

from __future__ import annotations

import re

OLLAMA_OPTION_SPECS = [
    ("temperature", "Temperature", 0.0, 2.0, 0.05, 0.7, "Higher values add variety; unset uses General → Temperature.", False),
    ("num_predict", "Maximum output tokens", -1, 131072, 256, -1, "Token cap; −1 allows the model to finish.", False),
    ("top_k", "Top K", 0, 1000, 1, 40, "Sample from the top K tokens; 0 disables.", False),
    ("top_p", "Top P", 0.0, 1.0, 0.05, 0.9, "Sample from this cumulative probability.", False),
    ("min_p", "Min P", 0.0, 1.0, 0.01, 0.0, "Drop tokens unlikely next to the top token.", False),
    ("repeat_penalty", "Repetition penalty", 0.0, 2.0, 0.05, 1.0, "1 disables; higher discourages repetition.", False),
    ("repeat_last_n", "Repetition window", -1, 131072, 1, 64, "Tokens checked; 0 disables, −1 uses the context.", False),
    ("seed", "Random seed", 0, 2147483647, 1, 0, "Fixed seed for repeatable requests.", False),
    ("num_batch", "Prompt batch size", 1, 8192, 32, 512, "Larger batches are faster but use more memory.", True),
    ("num_thread", "CPU threads", 1, 256, 1, 4, "Inference threads; unchecked is automatic.", True),
]


CONFIG_VERSION = 1
MAX_EXECUTION_STEPS = 240
MAX_EXECUTION_STEP_EVENTS = 100
MAX_EXECUTION_THINKING_CHARS = 100000
MAX_CONTEXT_FILES = 20
MAX_PROMPT_LIBRARY = 100
MAX_RECOVERY_TEXT_CHARS = 50000
MAX_RECOVERY_REQUESTS = 20
DEFAULT_TEMPERATURE = 0.7
DEFAULT_SIDEBAR_WIDTH = 236
MIN_SIDEBAR_WIDTH = 180
MAX_SIDEBAR_WIDTH = 400
DEFAULT_CONTEXT_LENGTH = 32768
HOSTED_PROVIDERS = {"DeepSeek", "Google Gemini", "OpenCode API"}
LEGACY_PROVIDER_ALIASES = {
    "OpenCode": "OpenCode API",
    "OpenCode Agent": "OpenCode Local",
}
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
SEND_KEYS = ("enter", "ctrl+enter")
SPEECH_PROVIDERS = ("google", "openai", "local")
SPEECH_LOCAL_MODELS = ("tiny", "base", "small", "medium", "large-v3")
SPEECH_DEFAULT_MODELS = {
    "google": "gemini-transcribe-live-1",
    "openai": "gpt-live-transcribe",
    "local": "base",
}
LOCALE_PATTERN = re.compile(r"^[a-z]{2,3}(?:_[A-Z]{2})?$")
