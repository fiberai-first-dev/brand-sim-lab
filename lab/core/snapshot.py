"""Text snapshot of a proposal demo app for one brand.

Runs the Streamlit app with ``BRAND_DIR`` set (via ``streamlit.testing.v1.AppTest``)
and renders a compact transcript: the screen layout once, then that brand's figures.
The rendered text is capped at about 600 tokens.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

# ~4 characters per token. Used only to keep the demo prompt small.
_CHARS_PER_TOKEN = 4
MAX_SNAPSHOT_TOKENS = 600

_CAPTURE_LOCK = threading.Lock()

_FILTER_KINDS = (
    "multiselect",
    "selectbox",
    "text_input",
    "checkbox",
    "radio",
    "slider",
    "select_slider",
)
_CARD_TYPES = {"markdown", "caption", "warning", "info", "text"}


def estimate_tokens(text: str) -> int:
    """Rough token count for the snapshot cap and the events log."""
    stripped = (text or "").strip()
    if not stripped:
        return 0
    return (len(stripped) + _CHARS_PER_TOKEN - 1) // _CHARS_PER_TOKEN


def _cell(value: object) -> str:
    if value is None:
        return ""
    try:
        if isinstance(value, float) and value != value:
            return ""
    except Exception:
        return ""
    if isinstance(value, float):
        if value.is_integer():
            text = str(int(value))
        else:
            text = f"{value:.4f}".rstrip("0").rstrip(".")
    else:
        text = str(value).replace("|", "/").replace("\n", " ").strip()
        if text in {"nan", "None", "<NA>", "NaT"}:
            return ""
    if len(text) > 32:
        text = text[:31] + "…"
    return text


def _unique(items: list[str]) -> list[str]:
    seen: list[str] = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen


def _filters(at: Any) -> list[str]:
    found: list[str] = []
    for kind in _FILTER_KINDS:
        widgets = getattr(at, kind, None)
        if not widgets:
            continue
        for widget in widgets:
            label = str(getattr(widget, "label", "") or "").strip()
            if label.lower() == "brand":
                continue
            found.append(f"{label or kind} ({kind})")
    return _unique(found)


# Streamlit AppTest has used both names across versions for st.dataframe.
_DATAFRAME_TYPES = frozenset({"dataframe", "arrow_data_frame", "arrow_table"})


def _is_dataframe_node(node: Any) -> bool:
    ntype = getattr(node, "type", "") or ""
    if ntype in _DATAFRAME_TYPES:
        return True
    # Class-name fallback when type strings differ by Streamlit version.
    return type(node).__name__ in {"Dataframe", "Table"}


def _tables(at: Any) -> list[tuple[str, Any]]:
    """(section title, dataframe) in page order.

    Walks ``at.main`` recursively through tabs/containers/columns. The enclosing
    tab label or subheader becomes the table title (overview tables use the
    nearest preceding subheader, defaulting to ``table``).
    """
    out: list[tuple[str, Any]] = []

    def walk(node: Any, title: str) -> None:
        ntype = getattr(node, "type", "") or ""
        local = title
        if ntype == "subheader":
            text = str(getattr(node, "value", "") or "").strip()
            if text:
                local = text
        elif ntype == "tab":
            text = str(getattr(node, "label", "") or "").strip()
            if text:
                local = text
        elif _is_dataframe_node(node):
            frame = getattr(node, "value", None)
            if frame is not None and not bool(getattr(frame, "empty", True)):
                out.append((local, frame))
        children = getattr(node, "children", None)
        if isinstance(children, dict) and children:
            for idx in sorted(children):
                walk(children[idx], local)

    root = getattr(at, "main", None)
    if root is not None:
        walk(root, "table")
    return out


def _table_lines(title: str, frame: Any) -> list[str]:
    columns = [str(col) for col in list(frame.columns)]
    lines = [f"table: {title}", " | ".join(columns)]
    head = frame.head(5)
    for _, row in head.iterrows():
        lines.append(" | ".join(_cell(row[col]) for col in frame.columns))
    return lines


def _card_lines(at: Any) -> list[str]:
    lines: list[str] = []
    for tab in at.tabs:
        if getattr(tab, "label", "") != "Recommendations":
            continue
        for node in tab:
            if node is tab:
                continue
            if getattr(node, "type", "") not in _CARD_TYPES:
                continue
            raw = str(getattr(node, "value", "") or "").strip()
            if not raw:
                continue
            flat = " ".join(raw.split())
            if len(flat) > 180:
                flat = flat[:179] + "…"
            lines.append(flat)
    return lines


def _fit(layout: str, figures: str, cap: int) -> str:
    def packed(fig: str, ellipsis: bool) -> str:
        body = layout.rstrip() + "\n\n" + fig.strip()
        if ellipsis:
            body += "\n…"
        return body.strip() + "\n"

    full = packed(figures, False)
    if estimate_tokens(full) <= cap:
        return full
    lines = figures.strip().splitlines()
    while lines and estimate_tokens(packed("\n".join(lines), True)) > cap:
        lines.pop()
    text = packed("\n".join(lines), True)
    if estimate_tokens(text) <= cap:
        return text
    budget = max(32, cap * _CHARS_PER_TOKEN)
    while budget > 32:
        cut = text[:budget].rsplit("\n", 1)[0].rstrip()
        shrunk = (cut + "\n…").strip() + "\n"
        if estimate_tokens(shrunk) <= cap:
            return shrunk
        budget = int(budget * 0.8)
    return "…\n"


def render_snapshot(at: Any, *, max_tokens: int = MAX_SNAPSHOT_TOKENS) -> str:
    """Layout (tabs + filters) once, then this run's metrics, rows, and cards."""
    tabs = [str(tab.label) for tab in at.tabs if getattr(tab, "label", "")]
    filters = _filters(at)
    layout_lines = [
        "LAYOUT",
        "tabs: " + (" | ".join(tabs) if tabs else "(none)"),
        "filters: " + ("; ".join(filters) if filters else "none"),
    ]
    title = ""
    if getattr(at, "header", None):
        title = str(at.header[0].value).strip()
    metrics = [
        f"{metric.label}: {metric.value}"
        for metric in at.metric
        if getattr(metric, "label", None)
    ]
    figure_lines: list[str] = ["FIGURES"]
    if title:
        figure_lines.append(title)
    figure_lines.append(
        "metrics: " + ("; ".join(metrics) if metrics else "none")
    )
    for section, frame in _tables(at):
        figure_lines.extend(_table_lines(section, frame))
    cards = _card_lines(at)
    figure_lines.append("cards:")
    if cards:
        figure_lines.extend(cards)
    else:
        figure_lines.append("none")
    errors = []
    for exc in getattr(at, "exception", []) or []:
        message = str(getattr(exc, "value", "") or exc).strip()
        if message:
            errors.append(message.splitlines()[0][:180])
    if errors:
        figure_lines.append("errors: " + " | ".join(errors))
    return _fit("\n".join(layout_lines), "\n".join(figure_lines), max_tokens)


def _run_brand_app(app_path: Path, brand_dir: Path) -> Any:
    from streamlit.runtime.runtime import Runtime
    from streamlit.testing.v1 import AppTest

    previous = os.environ.get("BRAND_DIR")
    os.environ["BRAND_DIR"] = str(brand_dir)
    try:
        app = AppTest.from_file(app_path, default_timeout=90)
        return app.run()
    finally:
        if previous is None:
            os.environ.pop("BRAND_DIR", None)
        else:
            os.environ["BRAND_DIR"] = previous
        Runtime._instance = None


def capture_brand_snapshot(
    app_path: Path,
    brand_dir: Path,
    *,
    max_tokens: int = MAX_SNAPSHOT_TOKENS,
) -> tuple[str, int]:
    """Run ``app_path`` with ``BRAND_DIR=brand_dir`` and return ``(text, tokens)``.

    AppTest uses process-global Streamlit runtime and the ``BRAND_DIR`` env var,
    so captures are serialized.
    """
    app_path = Path(app_path)
    brand_dir = Path(brand_dir)
    if not app_path.is_file():
        raise FileNotFoundError(f"Demo app not found: {app_path}")
    if not brand_dir.is_dir():
        raise FileNotFoundError(f"BRAND_DIR is not a folder: {brand_dir}")
    with _CAPTURE_LOCK:
        at = _run_brand_app(app_path, brand_dir)
    text = render_snapshot(at, max_tokens=max_tokens)
    return text, estimate_tokens(text)
