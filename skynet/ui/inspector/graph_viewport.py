"""Graph minimap positioning and viewport synchronization."""

from __future__ import annotations


def position_minimap(view):
    if view.minimap is None or view.canvas is None:
        return
    vp_geo = view.canvas.viewport().geometry()
    margin = 12
    x = max(vp_geo.left() + margin, vp_geo.right() - view.minimap.width() - margin + 1)
    y = max(vp_geo.top() + margin, vp_geo.bottom() - view.minimap.height() - margin + 1)
    view.minimap.move(x, y)
    view.minimap.raise_()


def minimap_fits_viewport(view):
    if view.canvas is None:
        return False
    vp = view.canvas.viewport()
    return vp.width() >= 460 and vp.height() >= 240

def current_scene_viewport(view):
    if view.canvas is None:
        return None
    vp = view.canvas.viewport()
    if vp.width() <= 0 or vp.height() <= 0:
        return None
    return view.canvas.mapToScene(vp.rect()).boundingRect()

def sync_minimap_viewport(view, *_args):
    if view.minimap is None or view.canvas is None or view._graph is None:
        return
    position_minimap(view)
    visible = view._visible_node_ids()
    should_show = len(visible) >= 2 and minimap_fits_viewport(view)
    view.minimap.setVisible(should_show)
    if should_show:
        view.minimap.set_viewport(current_scene_viewport(view))

def sync_minimap(view):
    if view.minimap is None or view.canvas is None:
        return
    visible = view._visible_node_ids() if view._graph is not None else set()
    position_minimap(view)
    view.minimap.set_state(
        view._graph,
        visible_ids=visible,
        selected_id=str(view._selected_id or ""),
        impact_ids=view._impact_ids or None,
        viewport_rect=current_scene_viewport(view),
    )
    view.minimap.setVisible(
        bool(view._graph is not None and len(visible) >= 2 and minimap_fits_viewport(view))
    )

def pan_to_scene_point(view, x, y):
    if view.canvas is None:
        return
    view.canvas.centerOn(x, y)
    sync_minimap_viewport(view)
