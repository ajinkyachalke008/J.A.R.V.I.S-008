"""
core/desktop/ui_automation.py — Native Windows UI Automation inspection and activation.

The semantic targeting and revalidation flow is adapted from OpenSky's
control-map / native-control activation approach. JARVIS continues to use its
existing Python + pywinauto runtime; no Electron process is introduced.
"""
from __future__ import annotations

import logging
import os
import platform
import threading
import time
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple

from .access_manager import DesktopAccessState, PermissionScope, get_access_manager
from .control_targeting import (
    actionable_role,
    clean_control_name,
    ordered_control_targets,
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
        self._numbered_lock = threading.Lock()
        self._numbered_targets: dict[int, UIElement] = {}
        self._numbered_expires_at = 0.0
        self._numbered_window_handle: Optional[int] = None
        self._numbered_process_id: Optional[int] = None
        self._foreground_lock = threading.Lock()
        self._foreground_stop = threading.Event()
        self._foreground_thread: Optional[threading.Thread] = None
        self._last_external_window: Optional[Tuple[int, int, float]] = None

    def start_foreground_tracker(self, interval_seconds: float = 0.12) -> bool:
        """
        Remember the most recently foregrounded non-JARVIS window.

        JARVIS's own text-entry window can become foreground while a typed
        command is submitted. Tracking the previous external window lets the
        command still refer to the app the user was working in, while activation
        can safely restore that exact app only when JARVIS itself has focus.
        """
        if not _UIA_AVAILABLE or platform.system() != "Windows":
            return False
        if self._foreground_thread and self._foreground_thread.is_alive():
            return True

        self._foreground_stop.clear()
        interval = max(0.05, min(float(interval_seconds), 1.0))

        def _track():
            try:
                import win32gui
                import win32process

                own_pid = os.getpid()
                while not self._foreground_stop.wait(interval):
                    try:
                        hwnd = win32gui.GetForegroundWindow()
                        if not hwnd or not win32gui.IsWindowVisible(hwnd):
                            continue
                        _, process_id = win32process.GetWindowThreadProcessId(hwnd)
                        if process_id == own_pid:
                            continue
                        # Avoid remembering shell/desktop surfaces with no
                        # meaningful title as the user's target application.
                        if not (win32gui.GetWindowText(hwnd) or "").strip():
                            continue
                        with self._foreground_lock:
                            self._last_external_window = (
                                hwnd, process_id, time.monotonic()
                            )
                    except Exception:
                        logger.debug("Foreground tracking sample failed", exc_info=True)
            except Exception:
                logger.warning("Foreground tracker could not start", exc_info=True)

        self._foreground_thread = threading.Thread(
            target=_track,
            name="JARVIS-ForegroundTracker",
            daemon=True,
        )
        self._foreground_thread.start()
        return True

    def stop_foreground_tracker(self) -> None:
        """Stop the lightweight foreground-window observer."""
        self._foreground_stop.set()
        thread = self._foreground_thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=0.5)
        self._foreground_thread = None

    def _is_recent_external_target(self, hwnd: int, process_id: int) -> bool:
        """Return whether the user has stayed with this external app context."""
        with self._foreground_lock:
            remembered = self._last_external_window
        if not remembered:
            return False
        last_hwnd, last_pid, captured_at = remembered
        return (
            last_hwnd == hwnd
            and last_pid == process_id
            and time.monotonic() - captured_at <= 300
        )

    def _resolve_target_window_identity(self) -> Tuple[Optional[int], Optional[int]]:
        """Use the real foreground app, or the last valid external app if JARVIS is foreground."""
        try:
            import win32gui
            import win32process

            hwnd = win32gui.GetForegroundWindow()
            if not hwnd:
                return None, None
            _, process_id = win32process.GetWindowThreadProcessId(hwnd)
            if process_id != os.getpid():
                return hwnd, process_id

            with self._foreground_lock:
                remembered = self._last_external_window

            if not remembered:
                return None, None
            remembered_hwnd, remembered_pid, captured_at = remembered
            if time.monotonic() - captured_at > 900:
                return None, None
            if not win32gui.IsWindow(remembered_hwnd):
                return None, None
            if not win32gui.IsWindowVisible(remembered_hwnd) or win32gui.IsIconic(remembered_hwnd):
                return None, None
            _, current_pid = win32process.GetWindowThreadProcessId(remembered_hwnd)
            if current_pid != remembered_pid or current_pid == os.getpid():
                return None, None
            return remembered_hwnd, remembered_pid
        except Exception:
            logger.debug("Could not resolve target foreground window", exc_info=True)
            return None, None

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

            hwnd, process_id = self._resolve_target_window_identity()
            if not hwnd or not process_id:
                return []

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

    def resolve_point_target(
        self,
        target_name: str,
    ) -> Tuple[Optional[UIElement], str]:
        """Resolve one exact actionable control for visual pointing only."""
        elements = self.get_active_window_elements(max_depth=6, max_elements=160)
        return resolve_unique_control(elements, target_name)

    def focus_element_window(self, element: UIElement) -> bool:
        """
        Bring the exact target app forward only when JARVIS itself owns focus.

        This makes a typed command usable: the user can type into JARVIS, then
        see the target app and its numbered overlay. A different external app
        is never displaced.
        """
        if not _UIA_AVAILABLE or platform.system() != "Windows":
            return False
        try:
            import win32gui
            import win32process

            current_hwnd = win32gui.GetForegroundWindow()
            if not current_hwnd:
                return False
            _, current_pid = win32process.GetWindowThreadProcessId(current_hwnd)
            if current_hwnd == element.window_handle:
                return current_pid == element.process_id
            if current_pid != os.getpid():
                return False
            if not win32gui.IsWindow(element.window_handle):
                return False
            if win32gui.IsIconic(element.window_handle):
                return False
            _, target_pid = win32process.GetWindowThreadProcessId(element.window_handle)
            if target_pid != element.process_id or target_pid == os.getpid():
                return False

            win32gui.SetForegroundWindow(element.window_handle)
            deadline = time.monotonic() + 0.45
            while time.monotonic() < deadline:
                if win32gui.GetForegroundWindow() == element.window_handle:
                    return True
                time.sleep(0.025)
            return win32gui.GetForegroundWindow() == element.window_handle
        except Exception:
            logger.debug("Could not focus target application", exc_info=True)
            return False

    def show_numbered_targets(
        self,
        ttl_seconds: float = 20.0,
        limit: int = 48,
    ) -> List[dict]:
        """
        Snapshot actionable controls in the foreground window and assign
        short-lived local numbers. Returned records contain display data only.
        """
        self.clear_numbered_targets()
        if not _UIA_AVAILABLE or platform.system() != "Windows":
            return []

        elements = self.get_active_window_elements(max_depth=6, max_elements=160)
        ordered = ordered_control_targets(elements, limit=limit)
        if not ordered:
            return []

        first = ordered[0][1]
        hwnd = first.window_handle
        process_id = first.process_id
        if not hwnd or not process_id:
            return []

        mapping: dict[int, UIElement] = {}
        display: List[dict] = []
        for number, element in ordered:
            if element.window_handle != hwnd or element.process_id != process_id:
                continue
            label = clean_control_name(element.name)
            if not label:
                continue
            mapping[number] = element
            display.append({
                "number": number,
                "label": label,
                "role": actionable_role(element.control_type),
                "rect": list(element.rect),
            })

        if not mapping:
            return []

        # If a typed command made JARVIS foreground, restore only the original
        # target app so the overlay is drawn over the controls the user needs.
        if not self.focus_element_window(next(iter(mapping.values()))):
            return []

        ttl = max(1.0, min(float(ttl_seconds), 30.0))
        with self._numbered_lock:
            self._numbered_targets = mapping
            self._numbered_expires_at = time.monotonic() + ttl
            self._numbered_window_handle = hwnd
            self._numbered_process_id = process_id
        return display

    def clear_numbered_targets(self) -> None:
        """Invalidate the active numbered-target session."""
        with self._numbered_lock:
            self._numbered_targets.clear()
            self._numbered_expires_at = 0.0
            self._numbered_window_handle = None
            self._numbered_process_id = None

    def take_numbered_target(self, number: Any) -> Tuple[Optional[UIElement], str]:
        """
        Consume one numbered target from the current short-lived session.

        The session is one-shot and tied to the foreground HWND/PID from the
        original snapshot. Native activation performs another full recheck.
        """
        try:
            selected_number = int(number)
        except (TypeError, ValueError):
            return None, "invalid"
        if not 1 <= selected_number <= 48:
            return None, "invalid"

        with self._numbered_lock:
            if time.monotonic() >= self._numbered_expires_at:
                self._numbered_targets.clear()
                self._numbered_window_handle = None
                self._numbered_process_id = None
                self._numbered_expires_at = 0.0
                return None, "expired"

            element = self._numbered_targets.get(selected_number)
            expected_hwnd = self._numbered_window_handle
            expected_pid = self._numbered_process_id
            # Consume the entire set, even on a bad number, to prevent a stale
            # or repeated spoken number from acting on a later screen.
            self._numbered_targets.clear()
            self._numbered_window_handle = None
            self._numbered_process_id = None
            self._numbered_expires_at = 0.0

        if element is None:
            return None, "not_found"
        if not _UIA_AVAILABLE or platform.system() != "Windows":
            return None, "unsupported"

        try:
            import win32gui
            import win32process

            current_hwnd = win32gui.GetForegroundWindow()
            if not current_hwnd:
                return None, "stale"
            _, current_pid = win32process.GetWindowThreadProcessId(current_hwnd)
            if current_hwnd != expected_hwnd:
                # Typed commands and the confirmation banner run inside JARVIS.
                # Permit that one expected focus owner; a different external
                # application means the user changed context and the number is stale.
                if current_pid != os.getpid():
                    return None, "stale"
                if not self._is_recent_external_target(expected_hwnd, expected_pid):
                    return None, "stale"
                if not win32gui.IsWindow(expected_hwnd):
                    return None, "stale"
                _, target_pid = win32process.GetWindowThreadProcessId(expected_hwnd)
                if target_pid != expected_pid or target_pid == os.getpid():
                    return None, "stale"
                if win32gui.IsIconic(expected_hwnd):
                    return None, "stale"
            elif current_pid != expected_pid:
                return None, "stale"
        except Exception:
            return None, "stale"

        return element, "matched"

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
            if not hwnd:
                return "stale"
            _, foreground_pid = win32process.GetWindowThreadProcessId(hwnd)

            # If JARVIS's own window is foreground because the user submitted a
            # typed command or approved the action, restore only the exact
            # previously resolved target window. Never steal focus from a
            # different external application.
            if hwnd != element.window_handle:
                if foreground_pid != os.getpid():
                    return "stale"
                if not self._is_recent_external_target(element.window_handle, element.process_id):
                    return "stale"
                if not win32gui.IsWindow(element.window_handle):
                    return "stale"
                _, target_pid = win32process.GetWindowThreadProcessId(element.window_handle)
                if target_pid != element.process_id or target_pid == os.getpid():
                    return "stale"
                if win32gui.IsIconic(element.window_handle):
                    return "stale"
                win32gui.SetForegroundWindow(element.window_handle)
                deadline = time.monotonic() + 0.45
                while time.monotonic() < deadline:
                    if win32gui.GetForegroundWindow() == element.window_handle:
                        break
                    time.sleep(0.025)
                if win32gui.GetForegroundWindow() != element.window_handle:
                    return "stale"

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

            # Use each control's native UI Automation pattern, never a
            # coordinate-based mouse click. CheckBox exposes TogglePattern;
            # selection controls expose SelectionItem; buttons invoke.
            if element.control_type == "CheckBox":
                wrapper.toggle()
            elif element.control_type in ("RadioButton", "TabItem"):
                wrapper.select()
            elif element.control_type in ("Button", "Hyperlink", "MenuItem"):
                wrapper.invoke()
            else:
                return "unsupported"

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
