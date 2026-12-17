"""
actions/desktop_agent.py — Autonomous multi-step desktop automation agent for J.A.R.V.I.S. — 008.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from core import outcome
from core.desktop.access_manager import get_access_manager
from core.desktop.task_planner import get_task_planner
from core.desktop.ui_automation import get_ui_automation

logger = logging.getLogger("JARVIS.Action.DesktopAgent")


def desktop_agent(
    parameters: dict[str, Any],
    player: Optional[Any] = None,
    speak: Optional[Any] = None,
    session_memory: Optional[Any] = None,
) -> str:
    """Dispatches atomic or planned multi-step desktop interactions."""
    access_mgr = get_access_manager()
    action = str(parameters.get("action", "")).strip().lower()
    task = str(parameters.get("task", "")).strip()

    # 1. State / Permission inspection
    if action == "status":
        st = access_mgr.get_status_dict()
        return outcome.done("status", **st)

    if action == "inspect_controls":
        uia = get_ui_automation()
        summary = uia.format_tree_summary()
        if player and hasattr(player, "show_content"):
            player.show_content("ACTIVE UI CONTROLS", summary)
        return outcome.done("inspect_controls", count=len(summary.splitlines()) - 1)

    # Showing/hiding labels is an observation aid, not a desktop mutation.
    if action == "show_numbers":
        uia = get_ui_automation()
        targets = uia.show_numbered_targets(ttl_seconds=20, limit=48)
        if not targets:
            if player and hasattr(player, "hide_numbered_controls"):
                player.hide_numbered_controls()
            return outcome.failed(
                "show_numbers",
                "No supported visible controls were found in the foreground window. "
                "On this build, numbered native controls are currently supported on Windows.",
            )

        if player and hasattr(player, "show_numbered_controls"):
            player.show_numbered_controls(targets)
        if player and hasattr(player, "show_content"):
            lines = [
                f"{item['number']}. {item['label']} ({item['role']})"
                for item in targets
            ]
            lines.append("")
            lines.append("Say or type: click number 3. The list expires after 20 seconds.")
            player.show_content("NUMBERED CONTROLS", "\n".join(lines))
        return outcome.done("show_numbers", count=len(targets), expires_in_seconds=20)

    if action == "hide_numbers":
        get_ui_automation().clear_numbered_targets()
        if player and hasattr(player, "hide_numbered_controls"):
            player.hide_numbered_controls()
        return outcome.done("hide_numbers")

    if action == "point_to":
        target = str(parameters.get("target") or parameters.get("name") or "").strip()
        if not target:
            return outcome.failed("point_to", "Provide the exact visible control label to point to.")

        uia = get_ui_automation()
        element, resolution = uia.resolve_point_target(target)
        if element is None:
            if resolution == "ambiguous":
                reason = f"More than one visible control is named '{target}'. Use a more specific label."
            elif resolution == "invalid_query":
                reason = "The control label is empty or contains sensitive/unsupported text."
            else:
                reason = f"No unique visible actionable control named '{target}' was found."
            return outcome.failed("point_to", reason)

        if not uia.focus_element_window(element):
            return outcome.failed(
                "point_to",
                "The original target app is no longer the active JARVIS target. Switch back to it and retry.",
            )

        if player and hasattr(player, "show_numbered_controls"):
            player.show_numbered_controls(
                [{
                    "number": 1,
                    "label": element.name,
                    "role": element.control_type,
                    "rect": list(element.rect),
                }],
                ttl_ms=6000,
            )
        if player and hasattr(player, "show_content"):
            player.show_content("POINTING TO CONTROL", f"JARVIS found: {element.name} ({element.control_type}).")
        return outcome.done("point_to", target=element.name, expires_in_seconds=6)

    # Stop scroll is an immediate failsafe that does not require full control
    if action in ("stop_scroll", "stop"):
        planner = get_task_planner()
        return planner.execute_atomic_action(action, parameters)

    # 2. Execution actions require control permission
    if not access_mgr.is_control_enabled:
        return outcome.failed(
            action or "desktop_task",
            "Desktop access is disabled. Please enable 'FULL DESKTOP ACCESS' in the JARVIS HUD first.",
            permission_state=access_mgr.state.value,
        )

    planner = get_task_planner()

    # Numbered selections always require a human confirmation. The number is
    # resolved and consumed now; activation revalidates the exact UIA target
    # after confirmation, so a focus/window change makes it fail safely.
    if action == "click_number":
        uia = get_ui_automation()
        number = parameters.get("number", parameters.get("target"))
        element, resolution = uia.take_numbered_target(number)
        uia.clear_numbered_targets()
        if player and hasattr(player, "hide_numbered_controls"):
            player.hide_numbered_controls()

        if element is None:
            reasons = {
                "invalid": "The control number is invalid.",
                "expired": "The numbered-control session expired. Show numbers again.",
                "stale": "The active window changed. Show numbers again before selecting a control.",
                "unsupported": "Numbered native controls are not available on this platform.",
                "not_found": "That number is not in the current numbered-control list.",
            }
            return outcome.failed(
                "click_number",
                reasons.get(resolution, "The numbered target is no longer available. Show numbers again."),
            )

        if not (
            player
            and hasattr(player, "show_desktop_review")
            and hasattr(player, "hide_desktop_review")
        ):
            return outcome.failed(
                "click_number",
                "The desktop action-review interface is unavailable. No click was performed.",
            )

        from core.desktop import action_review
        return action_review.request(
            key=f"click-number-{int(number)}",
            title=f"Click {element.name}",
            detail=(
                f"Numbered control {int(number)}: {element.name} ({element.control_type}). "
                "Confirm only if this is the exact control you intended to activate."
            ),
            run=lambda: planner._activate_named_ui_element("click_number", element),
            show=player.show_desktop_review,
            hide=player.hide_desktop_review,
            log=player.write_log if hasattr(player, "write_log") else None,
        )

    # 3. Composite or atomic execution
    atomic_actions = (
        "click_element", "click_coord", "click", "double_click", "right_click",
        "type", "type_text", "hotkey", "wait", "focus_window",
        "scroll", "scroll_again", "find_and_click",
    )
    if action in atomic_actions:
        return planner.execute_atomic_action(action, parameters)

    if task:
        # If a list of steps is provided
        steps = parameters.get("steps") or [{"action": action, **parameters}] if action else []
        if steps:
            return planner.run_multi_step_task(task, steps)
        return outcome.done("desktop_task", task=task[:50], status="planned")

    return outcome.failed("desktop_agent", "No valid action or task provided.")


TOOL = {
    "name": "desktop_agent",
    "description": (
        "Desktop interaction agent. For requests like 'show numbers' call action=show_numbers; "
        "for 'click number 3' call action=click_number with number=3; 'hide numbers' calls action=hide_numbers; "
        "for 'point to Save' call action=point_to with target='Save'. "
        "It can also open/focus applications, identify controls, click, type, scroll and run bounded multi-step tasks."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "status | inspect_controls | point_to | show_numbers | hide_numbers | click_number | click_element | click_coord | "
                    "double_click | right_click | type_text | hotkey | wait | focus_window | "
                    "scroll | scroll_again | stop_scroll | find_and_click"
                ),
            },
            "task": {
                "type": "STRING",
                "description": "High-level description of the desktop task to perform.",
            },
            "target": {
                "type": "STRING",
                "description": "Exact accessible label of a visible control, or target for visual search.",
            },
            "number": {
                "type": "INTEGER",
                "description": "Number shown by show_numbers. Valid only for the current 20-second numbered-control session.",
                "minimum": 1,
                "maximum": 48,
            },
            "text": {
                "type": "STRING",
                "description": "Text to type into the focused field.",
            },
            "clear_first": {
                "type": "BOOLEAN",
                "description": "Whether to select all and clear existing text before typing (default: false).",
            },
            "x": {
                "type": "INTEGER",
                "description": "Horizontal pixel coordinate for click.",
            },
            "y": {
                "type": "INTEGER",
                "description": "Vertical pixel coordinate for click.",
            },
            "direction": {
                "type": "STRING",
                "description": "Scroll direction: down | up | left | right | to_top | to_bottom | page_down | page_up.",
            },
            "amount": {
                "type": "STRING",
                "description": "Scroll magnitude: subtle | normal | more | page | extreme.",
            },
            "keys": {
                "type": "STRING",
                "description": "Key shortcut e.g. 'ctrl+s', 'alt+tab', 'enter'.",
            },
            "title": {
                "type": "STRING",
                "description": "Window title to focus for focus_window.",
            },
            "seconds": {
                "type": "NUMBER",
                "description": "Seconds to wait.",
            },
        },
        "required": ["action"],
    },
    "handler": desktop_agent,
    "tier": "core",
}
