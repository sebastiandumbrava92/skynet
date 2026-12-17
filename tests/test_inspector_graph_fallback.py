"""The Graph tab must stay import-safe when graphcore is unavailable."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel


def test_graph_view_without_graphcore_renders_hint(qtbot, monkeypatch):
    import skynet.ui.inspector.graph as graph_module

    monkeypatch.setattr(graph_module, "GRAPH_AVAILABLE", False)
    view = graph_module.GraphView(object())
    qtbot.addWidget(view)

    labels = view.findChildren(QLabel)
    assert view.canvas is None
    assert any("graphcore" in label.text() for label in labels)
    assert view.search_documents() == []
    assert view.focus_key("missing") is False
    assert view.export_image("unused.svg") is False
