"""Project picker membership independent from saved conversation history.

The picker combines recently used projects with projects that still own saved
conversations.  Hiding a project only removes it from that presentation list;
its conversations remain in History and stay available to the project filter.
"""

RECENT_PROJECT_LIMIT = 12
HIDDEN_PROJECT_LIMIT = 100


def _text_roots(values):
    if not isinstance(values, (list, tuple)):
        return []
    return [value for value in values if isinstance(value, str) and value]


def hidden_project_roots(settings):
    """Return the projects explicitly removed from the picker."""
    return set(_text_roots(settings.get("hidden_project_roots", ())))


def project_selector_roots(settings, roots, selected=""):
    """Return visible project roots in order, including the active selection.

    ``roots`` may contain duplicates and hidden entries.  A nonempty
    ``selected`` root is kept visible so the selector can always render the
    project that the active conversation actually uses.
    """
    hidden = hidden_project_roots(settings)
    visible = []
    for root in roots:
        if (not isinstance(root, str) or not root or root in hidden
                or root in visible):
            continue
        visible.append(root)
    if isinstance(selected, str) and selected and selected not in visible:
        visible.insert(0, selected)
    return visible


def remember_project_root(settings, root, limit=RECENT_PROJECT_LIMIT):
    """Move an explicitly chosen project to the front of the picker."""
    if not isinstance(root, str) or not root:
        return
    recent = [value for value in _text_roots(
        settings.get("recent_project_roots", ())) if value != root]
    settings["recent_project_roots"] = [root, *recent][:limit]
    hidden = [value for value in _text_roots(
        settings.get("hidden_project_roots", ())) if value != root]
    settings["hidden_project_roots"] = hidden


def hide_project_root(settings, root, limit=HIDDEN_PROJECT_LIMIT):
    """Remove a project from the picker without touching its conversations.

    Returns the snapshot needed to undo the list change, or ``None`` when the
    root is not usable.
    """
    if not isinstance(root, str) or not root:
        return None
    recent = _text_roots(settings.get("recent_project_roots", ()))
    hidden = _text_roots(settings.get("hidden_project_roots", ()))
    snapshot = {
        "recent_index": recent.index(root) if root in recent else None,
        "was_hidden": root in hidden,
    }
    settings["recent_project_roots"] = [value for value in recent if value != root]
    settings["hidden_project_roots"] = [
        root, *(value for value in hidden if value != root)][:limit]
    return snapshot


def restore_project_root(settings, root, snapshot):
    """Restore a picker entry after :func:`hide_project_root`."""
    if not isinstance(root, str) or not root:
        return
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    recent = _text_roots(settings.get("recent_project_roots", ()))
    index = snapshot.get("recent_index")
    if isinstance(index, int) and not isinstance(index, bool) and root not in recent:
        recent.insert(min(index, len(recent)), root)
    settings["recent_project_roots"] = recent
    if not snapshot.get("was_hidden"):
        settings["hidden_project_roots"] = [
            value for value in _text_roots(
                settings.get("hidden_project_roots", ())) if value != root]
