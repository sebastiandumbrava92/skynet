"""Live view references owned outside request dictionaries.

Request state stays serializable; transient widgets are keyed by request ID in
this registry and cleared when the request finishes.
"""


class LiveViewRegistry:
    """Own transient widget references for in-flight requests."""

    def __init__(self):
        self._views = {}

    def set(self, request_id, key, value):
        self._views.setdefault(request_id, {})[key] = value
        return value

    def get(self, request_id, key, default=None):
        return self._views.get(request_id, {}).get(key, default)

    def pop(self, request_id):
        return self._views.pop(request_id, {})

    def cards(self):
        return [views['card'] for views in self._views.values()
                if views.get('card') is not None]

    def clear(self):
        self._views.clear()
