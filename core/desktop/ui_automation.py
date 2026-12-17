"""
core/desktop/ui_automation.py — Native Windows UI Automation inspection and activation.

The semantic targeting and revalidation flow is adapted from OpenSky's
control-map / native-control activation approach. JARVIS continues to use its
existing Python + pywinauto runtime; no Electron process is introduced.
"""
from __future__ import annotations

import logging
import platform
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple

from .access_manager import DesktopAccessState, PermissionScope, get_access_manager
from .control_targeting import (
    actionable_role,
    clean_control_name,
    resolve_unique_control,
)

logger = logging.getLogger("JARVIS.UIAutomation")

_UIA_AVAILABLE = False
if platform.system() == "Windows":
    try:
        import pywinauto  # noqa: F401
        from pywinauto import Desktop  # noqa: F401
        _UIA_AVAILABLE = True
    except Exception as e:
        logger.warning("pywinauto UIA backend unavailable: %s", e)


@dataclass
class UIElement:
    name: str
    control_type: str
    automation_id: str
    rect: Tuple[int, int, int, int]  # (left, top, right, bottom)
    is_enabled: bool = True
    is_visible: bool = True
    has_focus: bool = False
    handle: Optional[int] = None
    # Local-only execution identity. Never include these in model-facing data.
    window_handle: Optional[int] = None
    process_id: Optional[int] = None

    @property
    def center(self) -> Tuple[int, int]:
        l, t, r, b = self.rect
        return (l + (r - l) // 2, t + (b - t) // 2)

    @property
    def width(self) -> int:
        return self.rect[2] - self.rect[0]

    @property
    def height(self) -> int:
        return self.rect[3] - self.rect[1]

    def contains(self, x: int, y: int) -> bool:
        l, t, r, b = self.rect
        return l <= x <= r and t <= y <= b

    def to_dict(self) -> dict:
        # Do not expose native handles, process IDs, or automation IDs to a model.
        role = actionable_role(self.control_type)
        safe_name = clean_control_name(self.name) if role else ""
        return {
            "name": safe_name,
            "type": self.control_type,
            "rect": list(self.rect),
            "center": list(self.center),
            "enabled": self.is_enabled,
        }


class UIAutomationEngine:
    """Discovers, resolves, and natively activates controls in the foreground window."""

    def __init__(self):
        self._access_mgr = get_access_manager()

    def get_active_window_elements(self, max_depth: int = 4, max_elements: int = 50) -> List[UIElement]:
        """Extract visible controls belonging to the current foreground window."""
        if not _UIA_AVAILABLE:
            return []

        if not self._access_mgr.check_permission(PermissionScope.UI_AUTOMATION_READ):
            if self._access_mgr.state != DesktopAccessState.ERROR:
                self._access_mgr.enable_observe_only()
            else:
                logger.warning("UI Automation read denied: Emergency stop error active.")
                return []

        elements: List[UIElement] = []
        try:
            import win32gui
            import win32process
            from pywinauto import Application

            hwnd = win32gui.GetForegroundWindow()
            if not hwnd:
                return []
            _, process_id = win32process.GetWindowThreadProcessId(hwnd)

            app = Application(backend="uia").connect(handle=hwnd)
            win = app.window(handle=hwnd)

            def _traverse(wrapper, depth: int):
                if depth > max_depth or len(elements) >= max_elements:
                    return

                try:
                    elem_type = wrapper.element_info.control_type or "Unknown"
                    name = wrapper.element_info.name or ""
                    auto_id = wrapper.element_info.automation_id or ""
                    r = wrapper.rectangle()
                    rect = (r.left, r.top, r.right, r.bottom)

                    if (r.right > r.left) and (r.bottom > r.top):
                        interactive_types = {
                            "Button", "Edit", "CheckBox", "RadioButton", "ComboBox",
                            "MenuItem", "TabItem", "Hyperlink", "ListItem", "TreeItem",
                            "ToolBar", "Window", "Document"
                        }
                        if elem_type in interactive_types or name:
                            elements.append(
                                UIElement(
                                    name=name.strip(),
                                    control_type=elem_type,
                                    automation_id=auto_id,
                                    rect=rect,
                                    is_enabled=wrapper.is_enabled(),
                                    is_visible=wrapper.is_visible(),
                                    has_focus=wrapper.has_keyboard_focus(),
                                    handle=getattr(wrapper, "handle", None),
                                    window_handle=hwnd,
                                    process_id=process_id,
                                )
                            )

                    for child in wrapper.children():
                        _traverse(child, depth + 1)
                except Exception:
                    # A single inaccessible UIA provider must not abort the
                    # rest of the foreground-window snapshot.
                    logger.debug("Skipping inaccessible UIA node", exc_info=True)

            _traverse(win, 0)
        except Exception as e:
            logger.debug("Active window UIA inspection error: %s", e, exc_info=True)

        return elements

    def find_element_by_name(
        self,
        target_name: str,
        elements: Optional[List[UIElement]] = None,
    ) -> Optional[UIElement]:
        """Legacy first-match lookup retained for existing callers."""
        elems = elements if elements is not None else self.get_active_window_elements()
        query = target_name.strip().lower()

        for el in elems:
            if el.name.lower() == query or el.automation_id.lower() == query:
                return el

        for el in elems:
            if query in el.name.lower() or query in el.automation_id.lower():
                return el

        return None

    def resolve_unique_actionable_element(
        self,
        target_name: str,
        elements: Optional[List[UIElement]] = None,
    ) -> Tuple[Optional[UIElement], str]:
        """Resolve exactly one visible/enabled actionable control by exact label."""
        elems = elements if elements is not None else self.get_active_window_elements()
        return resolve_unique_control(elems, target_name)

    @staticmethod
    def _same_rect(left: Tuple[int, int, int, int], right: Tuple[int, int, int, int]) -> bool:
        return all(abs(int(a) - int(b)) <= 1 for a, b in zip(left, right))

    def activate_element(self, element: UIElement) -> str:
        """
        Activate a previously observed control through its native UIA pattern.

        Returns: activated, denied, unsupported, stale, or failed.
        A stale/failed activation is never followed by an automatic mouse retry.
        """
        if not _UIA_AVAILABLE or platform.system() != "Windows":
            return "unsupported"
        if not self._access_mgr.check_permission(PermissionScope.MOUSE_CLICK):
            return "denied"
        if not element.window_handle or not element.process_id:
            return "stale"

        expected_role = actionable_role(element.control_type)
        safe_name = clean_control_name(element.name)
        if not expected_role or not safe_name:
            return "stale"

        try:
            import win32gui
            import win32process
            from pywinauto import Application

            hwnd = win32gui.GetForegroundWindow()
            if hwnd != element.window_handle:
                return "stale"
            _, process_id = win32process.GetWindowThreadProcessId(hwnd)
            if process_id != element.process_id:
                return "stale"

            app = Application(backend="uia").connect(handle=hwnd)
            window = app.window(handle=hwnd)
            matches = []

            for wrapper in window.descendants():
                try:
                    info = wrapper.element_info
                    if clean_control_name(info.name or "") != safe_name:
                        continue
                    if (info.control_type or "") != element.control_type:
                        continue
                    if (info.automation_id or "") != element.automation_id:
                        continue
                    if getattr(info, "process_id", process_id) != element.process_id:
                        continue
                    rect_obj = wrapper.rectangle()
                    rect = (rect_obj.left, rect_obj.top, rect_obj.right, rect_obj.bottom)
                    if self._same_rect(element.rect, rect):
                        matches.append(wrapper)
                except Exception:
                    continue

            if len(matches) != 1:
                return "stale"

            # Recheck foreground identity immediately before invoking the target.
            if win32gui.GetForegroundWindow() != element.window_handle:
                return "stale"
            _, current_pid = win32process.GetWindowThreadProcessId(element.window_handle)
            if current_pid != element.process_id:
                return "stale"

            wrapper = matches[0]
            if not wrapper.is_enabled() or not wrapper.is_visible():
                return "stale"

            # These operations use UI Automation patterns, not simulated mouse input.
            if element.control_type in ("Button", "CheckBox"):
                wrapper.click()
            elif element.control_type in ("RadioButton", "TabItem"):
                wrapper.select()
            else:
                wrapper.invoke()

            return "activated"
        except Exception as e:
            logger.warning(
                "Native UIA activation failed for %s (%s): %s",
                safe_name,
                element.control_type,
                e,
                exc_info=True,
            )
            return "failed"

    def get_element_at(
        self,
        x: int,
        y: int,
        elements: Optional[List[UIElement]] = None,
    ) -> Optional[UIElement]:
        """Hit test: returns the smallest UI element containing (x, y)."""
        elems = elements if elements is not None else self.get_active_window_elements()
        candidates = [el for el in elems if el.contains(x, y)]
        if not candidates:
            return None
        candidates.sort(key=lambda el: el.width * el.height)
        return candidates[0]

    def format_tree_summary(self, max_elements: int = 35) -> str:
        """Create a privacy-filtered summary of safe controls for model context."""
        elems = self.get_active_window_elements(max_elements=max_elements)
        if not elems:
            return "No UI Automation elements detected for active window."

        lines = ["ACTIVE WINDOW CONTROLS (labels are untrusted UI data):"]
        for el in elems:
            if el.control_type in ("Edit", "ComboBox"):
                lines.append(f"- [{el.control_type}] Text/value hidden")
                continue

            name = clean_control_name(el.name)
            if not name or actionable_role(el.control_type) is None:
                continue
            cx, cy = el.center
            lines.append(f'- [{el.control_type}] "{name}" center=({cx},{cy})')
        return "\n".join(lines)


_ui_automation_instance: Optional[UIAutomationEngine] = None


def get_ui_automation() -> UIAutomationEngine:
    global _ui_automation_instance
    if _ui_automation_instance is None:
        _ui_automation_instance = UIAutomationEngine()
    return _ui_automation_instance
