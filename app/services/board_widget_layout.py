"""Board chrome layout: side, attachment edge, and order for each widget."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

SIDES: Tuple[str, ...] = ("left", "right", "top", "bottom")
ALIGNS: Tuple[str, ...] = ("start", "center", "end")

WIDGET_IDS: Tuple[str, ...] = (
    "evaluation_bar",
    "material_widget",
    "game_tags_widget",
    "turn_indicator",
    "castling_rights_widget",
    "black_clock_widget",
    "white_clock_widget",
)

WIDGET_LABELS: Dict[str, str] = {
    "evaluation_bar": "Evaluation bar",
    "material_widget": "Material",
    "game_tags_widget": "Game tags",
    "turn_indicator": "Turn indicator",
    "castling_rights_widget": "Castling rights",
    "black_clock_widget": "Black clock",
    "white_clock_widget": "White clock",
}

STRETCH_WIDGETS = frozenset({"evaluation_bar"})

DEFAULT_LAYOUT: Dict[str, Dict[str, Any]] = {
    "evaluation_bar": {"side": "left", "align": "start", "order": 0},
    "material_widget": {"side": "right", "align": "start", "order": 0},
    "game_tags_widget": {"side": "right", "align": "start", "order": 1},
    "turn_indicator": {"side": "right", "align": "end", "order": 0},
    "castling_rights_widget": {"side": "right", "align": "end", "order": 1},
    "white_clock_widget": {"side": "bottom", "align": "end", "order": 0},
    "black_clock_widget": {"side": "bottom", "align": "end", "order": 1},
}

MIN_STRETCH_SIZE = 40


def default_layout() -> Dict[str, Dict[str, Any]]:
    """Return a copy of the built-in widget layout."""
    return deepcopy(DEFAULT_LAYOUT)


def normalize_layout(raw: Any) -> Dict[str, Dict[str, Any]]:
    """Return a complete, valid layout. Unknown or broken entries fall back to defaults."""
    layout = default_layout()
    if not isinstance(raw, Mapping):
        return layout

    for widget_id in WIDGET_IDS:
        entry = raw.get(widget_id)
        if not isinstance(entry, Mapping):
            continue
        side = str(entry.get("side", layout[widget_id]["side"])).strip().lower()
        if side not in SIDES:
            side = layout[widget_id]["side"]
        try:
            order = int(entry.get("order", layout[widget_id]["order"]))
        except (TypeError, ValueError):
            order = int(layout[widget_id]["order"])
        if "align" in entry:
            align = normalize_align(entry.get("align"), side, default="start")
        else:
            # Saved layouts from before attachment edges packed every widget from the start.
            align = "start"
        layout[widget_id] = {"side": side, "align": align, "order": max(0, order)}

    _reindex_orders(layout)
    return layout


def normalize_align(raw: Any, side: str, *, default: str = "start") -> str:
    """Return ``start``, ``center``, or ``end`` for an attachment on ``side``."""
    key = str(raw or "").strip().lower()
    side_key = str(side).strip().lower()
    if key in ("center", "middle"):
        return "center"
    if side_key in ("left", "right"):
        if key in ("end", "bottom"):
            return "end"
        if key in ("start", "top"):
            return "start"
        return default if default in ALIGNS else "start"
    if key in ("end", "right"):
        return "end"
    if key in ("start", "left"):
        return "start"
    return default if default in ALIGNS else "start"


def align_edge_label(side: str, align: str) -> str:
    """Human-readable attachment edge for a side."""
    side_key = str(side).strip().lower()
    align_key = normalize_align(align, side_key)
    if align_key == "center":
        return "center"
    if side_key in ("left", "right"):
        return "bottom" if align_key == "end" else "top"
    return "right" if align_key == "end" else "left"


def layouts_equal(left: Any, right: Any) -> bool:
    """True when two layouts describe the same sides and order."""
    return normalize_layout(left) == normalize_layout(right)


def is_default_layout(raw: Any) -> bool:
    """True when ``raw`` matches the built-in layout."""
    return layouts_equal(raw, DEFAULT_LAYOUT)


def widgets_on_side(
    layout: Mapping[str, Mapping[str, Any]],
    side: str,
    align: Optional[str] = None,
) -> List[str]:
    """Widget ids on ``side``, optionally limited to one attachment edge.

    Without ``align``, start-edge widgets come first, then centered widgets,
    then end-edge widgets.
    """
    normalized = normalize_layout(layout)
    aligns = (normalize_align(align, side),) if align is not None else ALIGNS
    ordered: List[str] = []
    for align_key in aligns:
        items = [
            (int(normalized[widget_id]["order"]), widget_id)
            for widget_id in WIDGET_IDS
            if normalized[widget_id]["side"] == side and normalized[widget_id]["align"] == align_key
        ]
        items.sort()
        ordered.extend(widget_id for _, widget_id in items)
    return ordered


def set_widget_side(
    layout: Any,
    widget_id: str,
    side: str,
) -> Dict[str, Dict[str, Any]]:
    """Move ``widget_id`` to ``side``, placing it last on that side."""
    normalized = normalize_layout(layout)
    if widget_id not in WIDGET_IDS:
        return normalized
    side_key = str(side).strip().lower()
    if side_key not in SIDES:
        return normalized
    if normalized[widget_id]["side"] == side_key:
        return normalized
    align_key = str(normalized[widget_id].get("align", "start"))
    normalized[widget_id]["side"] = side_key
    normalized[widget_id]["align"] = normalize_align(align_key, side_key)
    normalized[widget_id]["order"] = len(widgets_on_side(normalized, side_key, normalized[widget_id]["align"]))
    _reindex_orders(normalized)
    return normalized


def place_widget(
    layout: Any,
    widget_id: str,
    side: str,
    index: int,
    align: str = "start",
) -> Dict[str, Dict[str, Any]]:
    """Place ``widget_id`` on ``side`` at ``index`` among the other widgets on that edge.

    ``index`` is counted after the widget is removed from its current position,
    so 0 is the first slot on that attachment edge and ``len(others)`` appends.
    """
    normalized = normalize_layout(layout)
    if widget_id not in WIDGET_IDS:
        return normalized
    side_key = str(side).strip().lower()
    if side_key not in SIDES:
        return normalized
    align_key = normalize_align(align, side_key)

    remaining: Dict[Tuple[str, str], List[str]] = {
        (side_name, edge): [
            item_id
            for item_id in widgets_on_side(normalized, side_name, edge)
            if item_id != widget_id
        ]
        for side_name in SIDES
        for edge in ALIGNS
    }
    target = remaining[(side_key, align_key)]
    try:
        insert_at = int(index)
    except (TypeError, ValueError):
        insert_at = len(target)
    insert_at = max(0, min(insert_at, len(target)))
    target.insert(insert_at, widget_id)
    remaining[(side_key, align_key)] = target

    for side_name in SIDES:
        for edge in ALIGNS:
            for order, item_id in enumerate(remaining[(side_name, edge)]):
                normalized[item_id]["side"] = side_name
                normalized[item_id]["align"] = edge
                normalized[item_id]["order"] = order
    return normalized


def move_widget(
    layout: Any,
    widget_id: str,
    delta: int,
) -> Dict[str, Dict[str, Any]]:
    """Shift ``widget_id`` earlier (negative) or later (positive) on its current side."""
    normalized = normalize_layout(layout)
    if widget_id not in WIDGET_IDS or delta == 0:
        return normalized
    side = str(normalized[widget_id]["side"])
    ordered = widgets_on_side(normalized, side, str(normalized[widget_id]["align"]))
    try:
        index = ordered.index(widget_id)
    except ValueError:
        return normalized
    target = index + (1 if delta > 0 else -1)
    if target < 0 or target >= len(ordered):
        return normalized
    ordered[index], ordered[target] = ordered[target], ordered[index]
    for order, item_id in enumerate(ordered):
        normalized[item_id]["order"] = order
    return normalized


def pack_side(
    length: int,
    items: Sequence[Mapping[str, Any]],
    gap: int,
    *,
    min_stretch: int = MIN_STRETCH_SIZE,
) -> List[Dict[str, int]]:
    """Place ordered items along one side from the start edge."""
    return pack_aligned_side(length, items, (), gap, min_stretch=min_stretch)


def pack_aligned_side(
    length: int,
    start_items: Sequence[Mapping[str, Any]],
    end_items: Sequence[Mapping[str, Any]],
    gap: int,
    *,
    center_items: Sequence[Mapping[str, Any]] = (),
    min_stretch: int = MIN_STRETCH_SIZE,
) -> List[Dict[str, int]]:
    """Place start items from the beginning, end items from the end, and center items in the middle.

    Stretch items share leftover space so a bar shrinks when other widgets
    occupy the same side. Item entries need ``widget_id``, ``along_size``,
    and ``stretch``.
    """
    start_list = list(start_items)
    center_list = list(center_items)
    end_list = list(end_items)
    if not start_list and not center_list and not end_list:
        return []

    gap = max(0, int(gap))
    length = max(0, int(length))
    groups = [group for group in (start_list, center_list, end_list) if group]
    gap_count = sum(max(0, len(group) - 1) for group in groups) + max(0, len(groups) - 1)
    sizes = _allocate_along_sizes(
        length,
        start_list + center_list + end_list,
        gap_count,
        gap,
        min_stretch,
    )

    packed: List[Dict[str, int]] = []
    offset = 0
    for index, item in enumerate(start_list):
        widget_id = str(item["widget_id"])
        size = int(sizes.get(widget_id, 0))
        packed.append({"widget_id": widget_id, "offset": offset, "size": size})
        offset += size
        if index < len(start_list) - 1:
            offset += gap
    start_limit = offset + (gap if start_list and (center_list or end_list) else 0)

    end_span = 0
    for index, item in enumerate(end_list):
        end_span += int(sizes.get(str(item["widget_id"]), 0))
        if index < len(end_list) - 1:
            end_span += gap
    end_offset = max(0, length - end_span)
    if end_list and (start_list or center_list):
        end_offset = max(end_offset, start_limit if not center_list else start_limit)

    center_span = 0
    for index, item in enumerate(center_list):
        center_span += int(sizes.get(str(item["widget_id"]), 0))
        if index < len(center_list) - 1:
            center_span += gap
    if center_list:
        ideal = max(0, (length - center_span) // 2)
        min_offset = start_limit if start_list else 0
        max_offset = (end_offset - gap - center_span) if end_list else max(0, length - center_span)
        if min_offset > max_offset:
            center_offset = min_offset
        else:
            center_offset = max(min_offset, min(ideal, max_offset))
        for index, item in enumerate(center_list):
            widget_id = str(item["widget_id"])
            size = int(sizes.get(widget_id, 0))
            packed.append({"widget_id": widget_id, "offset": center_offset, "size": size})
            center_offset += size
            if index < len(center_list) - 1:
                center_offset += gap
        if end_list:
            end_offset = max(end_offset, center_offset + gap)

    if start_list and end_list and not center_list:
        start_end = packed[len(start_list) - 1]["offset"] + packed[len(start_list) - 1]["size"] + gap
        end_offset = max(end_offset, start_end)

    for index, item in enumerate(end_list):
        widget_id = str(item["widget_id"])
        size = int(sizes.get(widget_id, 0))
        packed.append({"widget_id": widget_id, "offset": end_offset, "size": size})
        end_offset += size
        if index < len(end_list) - 1:
            end_offset += gap
    return packed


def _allocate_along_sizes(
    length: int,
    items: Sequence[Mapping[str, Any]],
    gap_count: int,
    gap: int,
    min_stretch: int,
) -> Dict[str, int]:
    gaps_total = max(0, int(gap)) * max(0, int(gap_count))
    usable = max(0, int(length) - gaps_total)
    stretch_ids = [str(item["widget_id"]) for item in items if bool(item.get("stretch"))]
    sizes: Dict[str, int] = {}
    fixed_total = 0
    for item in items:
        widget_id = str(item["widget_id"])
        if bool(item.get("stretch")):
            continue
        size = max(0, int(item.get("along_size", 0)))
        sizes[widget_id] = size
        fixed_total += size

    remaining = usable - fixed_total
    if stretch_ids:
        if remaining <= 0:
            each = max(0, min(min_stretch, usable // max(1, len(stretch_ids))))
            for widget_id in stretch_ids:
                sizes[widget_id] = each
        else:
            base = remaining // len(stretch_ids)
            extra = remaining % len(stretch_ids)
            for index, widget_id in enumerate(stretch_ids):
                size = base + (1 if index < extra else 0)
                sizes[widget_id] = max(min_stretch if remaining >= min_stretch else size, size)
    return sizes


def layout_fingerprint(layout: Any) -> Tuple[Tuple[str, str, str, int], ...]:
    """Stable cache key for a layout."""
    normalized = normalize_layout(layout)
    return tuple(
        (
            widget_id,
            str(normalized[widget_id]["side"]),
            str(normalized[widget_id]["align"]),
            int(normalized[widget_id]["order"]),
        )
        for widget_id in WIDGET_IDS
    )


def _reindex_orders(layout: Dict[str, Dict[str, Any]]) -> None:
    for side in SIDES:
        for align in ALIGNS:
            ordered = [
                widget_id
                for widget_id in WIDGET_IDS
                if layout[widget_id]["side"] == side and layout[widget_id].get("align", "start") == align
            ]
            ordered.sort(key=lambda widget_id: (int(layout[widget_id]["order"]), WIDGET_IDS.index(widget_id)))
            for order, widget_id in enumerate(ordered):
                layout[widget_id]["order"] = order
                layout[widget_id]["align"] = align


def visible_widgets(
    layout: Any,
    visibility: Mapping[str, bool],
) -> Dict[str, List[str]]:
    """Visible widget ids grouped by side, in order."""
    grouped: Dict[str, List[str]] = {side: [] for side in SIDES}
    for side in SIDES:
        for widget_id in widgets_on_side(layout, side):
            if visibility.get(widget_id, False):
                grouped[side].append(widget_id)
    return grouped


def iter_widget_ids() -> Iterable[str]:
    return WIDGET_IDS
