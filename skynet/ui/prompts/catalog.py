"""Starter prompts seeded into the Prompts page library.

These are ordinary library entries once seeded: users can edit, rename, or
delete them exactly like prompts they add themselves. Keep each prompt to a
single short sentence so the library reads as a set of routes a developer can
pick up and continue from, not a specification.
"""

STARTER_CATEGORIES = (
    "Momentum",
    "Shape and repair",
    "Quality",
    "Understanding",
    "Wrap-up",
)

STARTER_PROMPTS = (
    # Momentum.
    {
        "id": "starter-continue",
        "name": "Continue",
        "category": "Momentum",
        "content": "Continue work.",
    },
    {
        "id": "starter-improve",
        "name": "Improve",
        "category": "Momentum",
        "content": (
            "Enumerate features and identify the highest potential for "
            "improvement."
        ),
    },
    {
        "id": "starter-locate",
        "name": "Locate",
        "category": "Momentum",
        "content": (
            "Locate the files, functions, and call paths for the requested "
            "behavior."
        ),
    },
    {
        "id": "starter-plan",
        "name": "Plan",
        "category": "Momentum",
        "content": (
            "Outline the implementation plan and target files before writing "
            "code."
        ),
    },
    {
        "id": "starter-compare",
        "name": "Compare",
        "category": "Momentum",
        "content": "Compare 2-3 approaches with tradeoffs and recommend one.",
    },
    {
        "id": "starter-implement",
        "name": "Implement",
        "category": "Momentum",
        "content": (
            "Implement the requested change cleanly within the existing "
            "architecture."
        ),
    },
    # Shape and repair.
    {
        "id": "starter-minimal-fix",
        "name": "Fix",
        "category": "Shape and repair",
        "content": (
            "Fix the issue with the smallest safe change and no unrelated "
            "refactors."
        ),
    },
    {
        "id": "starter-refactor",
        "name": "Refactor",
        "category": "Shape and repair",
        "content": (
            "Restructure the target code without changing behavior and keep "
            "the diff focused."
        ),
    },
    {
        "id": "starter-simplify",
        "name": "Simplify",
        "category": "Shape and repair",
        "content": (
            "Strip unnecessary abstractions, over-engineering, and "
            "boilerplate from the target code."
        ),
    },
    {
        "id": "starter-optimize",
        "name": "Optimize",
        "category": "Shape and repair",
        "content": (
            "Profile the target path and improve performance without changing "
            "behavior."
        ),
    },
    {
        "id": "starter-clean-up",
        "name": "Clean up",
        "category": "Shape and repair",
        "content": (
            "Remove dead code, unused imports, and stale comments in the "
            "target files."
        ),
    },
    # Quality.
    {
        "id": "starter-add-tests",
        "name": "Test",
        "category": "Quality",
        "content": (
            "Add focused tests for the target code, covering edge cases and "
            "failure modes."
        ),
    },
    {
        "id": "starter-verify",
        "name": "Verify",
        "category": "Quality",
        "content": "Run tests, linters, and the build, then fix any failures.",
    },
    {
        "id": "starter-review",
        "name": "Review",
        "category": "Quality",
        "content": (
            "Review the target code for bugs, edge cases, and regressions."
        ),
    },
    {
        "id": "starter-security-check",
        "name": "Secure",
        "category": "Quality",
        "content": (
            "Audit the target code for security vulnerabilities and unsafe "
            "input handling."
        ),
    },
    {
        "id": "starter-meme",
        "name": "Meme",
        "category": "Quality",
        "content": "Make no mistakes.",
    },
    # Understanding.
    {
        "id": "starter-analyze-error",
        "name": "Debug",
        "category": "Understanding",
        "content": (
            "Find the root cause of the error, explain it briefly, then fix "
            "it."
        ),
    },
    {
        "id": "starter-explain-flow",
        "name": "Explain",
        "category": "Understanding",
        "content": (
            "Explain the target code and its data flow in 2-3 concise "
            "sentences."
        ),
    },
    {
        "id": "starter-trace",
        "name": "Trace",
        "category": "Understanding",
        "content": (
            "Trace the execution flow and data transformations for the "
            "target feature."
        ),
    },
    {
        "id": "starter-reproduce",
        "name": "Reproduce",
        "category": "Understanding",
        "content": "Write a minimal reproduction case for the reported bug.",
    },
    # Wrap-up.
    {
        "id": "starter-summarize-state",
        "name": "Summarize",
        "category": "Wrap-up",
        "content": (
            "Summarize the current state, key decisions, and next steps in 3 "
            "bullet points."
        ),
    },
    {
        "id": "starter-document",
        "name": "Document",
        "category": "Wrap-up",
        "content": (
            "Add concise docstrings to the target public interfaces and "
            "functions."
        ),
    },
    {
        "id": "starter-ship",
        "name": "Ship",
        "category": "Wrap-up",
        "content": (
            "Write a concise commit message and PR summary for the current "
            "changes."
        ),
    },
    {
        "id": "starter-changelog",
        "name": "Changelog",
        "category": "Wrap-up",
        "content": "Draft concise release notes for the recent changes.",
    },
    {
        "id": "starter-diff-only",
        "name": "Diff only",
        "category": "Wrap-up",
        "content": "Output only the code diff, with no introduction or summary.",
    },
)
