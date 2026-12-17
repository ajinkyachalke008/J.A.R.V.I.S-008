# OpenSky-Inspired Desktop Control Integration

## Goal

Keep JARVIS as the main Python/PyQt6 application, including its existing voice,
intelligence platform, Mission Control, Neural Memory, Orb, Dynamic Island,
engineering tools, and remote dashboard. Improve the desktop interaction layer
using selected OpenSky design patterns and code where appropriate.

OpenSky source: https://github.com/saadkamal/opensky

## Integration rule

Do not embed OpenSky as a second Electron application and do not copy its whole
repository into JARVIS. Reuse the behavior that is valuable, then adapt it to
JARVIS's existing Python interfaces. Keep one command pipeline, one permission
system, one desktop runtime, and one workflow/skill system.

## Existing JARVIS capabilities to preserve

| JARVIS component | Existing responsibility |
| --- | --- |
| `providers/stt_whisper.py` | Local multilingual speech recognition |
| `actions/desktop_agent.py` | Voice/model-facing desktop action tool |
| `core/desktop/ui_automation.py` | Windows UI Automation inspection through pywinauto |
| `core/desktop/visual_target_detector.py` | UIA + OCR target detection and semantic matching |
| `core/desktop/cursor_controller.py` | Mouse and keyboard input |
| `core/desktop/universal_scroll.py` | Scroll intent, container selection and continuous-scroll stop |
| `core/desktop/access_manager.py` | Permission scopes and desktop session state |
| `core/desktop/action_verifier.py` | Pre/post action and visible-change verification |
| `core/desktop/emergency_stop.py` | Emergency stop |
| `core/intelligence/skills/` | Declarative skills and reusable recipes |
| `core/intelligence/mission_control/` | Multi-step mission planning and execution |
| `core/hud/` and existing UI modules | Orb, Dynamic Island and HUD presentation |

These components should be extended rather than duplicated.

## OpenSky patterns worth adapting

| OpenSky source | JARVIS destination | Decision |
| --- | --- | --- |
| `app/controls/map.js` | `core/desktop/control_targeting.py` | Adapt safe labels, role allowlist, exact unique matching and local-only target records |
| `app/controls/windows.js` | `core/desktop/ui_automation.py` | Adapt foreground-window/process checks, target revalidation and native UIA activation |
| `app/controls/guard.js` | `access_manager.py`, `action_verifier.py`, `emergency_stop.py` | Adapt review-before-action, stale-target detection, takeover checks and no-blind-retry behavior |
| `app/controls/numbers.js` | Existing PyQt6 overlay + new numbered-target controller | Adapt numbered labels, short expiry and reviewed selection; do not copy the Electron overlay |
| `app/pointing.js` | `visual_target_detector.py` + existing OCR engine | Improve exact, high-confidence label pointing and worker timeouts |
| `app/commands.js` | `desktop_agent.py` + local command routing | Add deterministic local commands before model calls; preserve Whisper's multilingual support |
| `app/workflows.js` | `core/intelligence/skills/` + Mission Control | Merge bounded workflow validation and step rechecks into the existing recipe system |

## Work started in this branch

Branch: `integration/opensky-desktop-controls`

1. Added `core/desktop/control_targeting.py`:
   - privacy-filtered accessible labels;
   - a narrow allowlist of controls suitable for named activation;
   - exact, unique matching instead of first-match or substring selection;
   - bounded reading-order target enumeration;
   - parser primitives for `show numbers`, `hide numbers`, and `click 1` through `click 48`.

2. Updated `core/desktop/ui_automation.py`:
   - attaches the observed foreground HWND and process ID to local UI element objects;
   - adds strict unique-actionable-control resolution;
   - rechecks foreground window, process, accessible label, role, automation ID,
     and bounding rectangle before native activation;
   - uses pywinauto UI Automation Invoke/Select operations for supported controls;
   - excludes native window/process identifiers and text-input values from
     model-facing summaries.

3. Updated `core/desktop/task_planner.py`:
   - named `click_element` actions use the strict resolver and native activation;
   - ambiguous, stale, denied, or failed activations stop instead of silently
     choosing the first match or sending a second mouse click.

4. Added focused unit tests for label filtering, exact/ambiguous matching,
   ordered targets and numbered-command parsing.

5. Retained the OpenSky MIT license notice in `third_party/opensky/LICENSE`
   and documented attribution in `THIRD_PARTY_NOTICES.md`.

6. Updated the Python CI matrix to the repository's declared supported
   interpreters (3.11–3.13) and added compilation plus focused pytest steps.
   The earlier CI matrix tried Python 3.8 and 3.9 even though `setup.py`
   declares Python 3.11 as the minimum.

## Remaining implementation phases

### Phase 2 — Numbered controls and point-to-control

Initial implementation added in this branch:
- New `core/desktop/numbered_overlay.py` renders short-lived numbered badges
  and target outlines in a transparent, mouse-through PyQt6 overlay.
- The overlay is displayed through existing thread-safe `JarvisUI` signals;
  desktop worker threads never create or manipulate Qt widgets directly.
- A lightweight Windows foreground tracker remembers the last external app
  while JARVIS's own window receives typed input. The target app is restored
  only when JARVIS itself owns focus; a different external app is never stolen.
- `UIAutomationEngine` keeps the number-to-target mapping local, binds it to
  the foreground HWND/PID, expires it after 20 seconds, and consumes it once.
- `desktop_agent` now exposes `show_numbers`, `hide_numbers`, `click_number`,
  and `point_to` actions so voice/text tool routing can use numbered controls
  or highlight one exact named control without clicking it.
- Numbered clicks use the separate `core/desktop/action_review.py` review gate,
  not `core.confirm` (which remains reserved for irreversible operations).
- After approval, activation still passes through native UIA revalidation and
  the existing action verifier. A focus takeover or stale target causes a safe failure.

Remaining validation:
- Run on a real Windows desktop at multiple display scales and with multiple monitors.
- Verify that the overlay never captures input or changes focus.
- Verify expiry, foreground-window switching, duplicate labels, desktop-review
  cancellation/timeout, and emergency stop.
- Verify typed commands submitted while JARVIS is foreground resolve the
  last external app, and that focus returns only to that exact app.
- Add a visual fallback for applications that expose no useful UI Automation tree.

### Phase 3 — Unified action guard

- Consolidate pre-action and post-action checks around the existing
  `DesktopAccessManager`, `ActionVerifier` and emergency-stop lifecycle.
- Bind an approval preview to the exact foreground application and target.
- Revalidate the target and visible screen patch immediately before execution.
- Stop if the user changes focus, takes over the input, revokes access, or cancels.
- Treat a timed-out/uncertain action as unknown; never automatically retry a click,
  send, purchase, delete or other mutation.
- Classify high-impact actions and require explicit approval.

### Phase 4 — Fast local voice/text command path

- Keep `providers/stt_whisper.py`; do not add a second Whisper stack.
- Route simple, exact commands locally before sending complex requests to Gemini.
- Support app launch, window focus, scroll, safe key shortcuts, numbered targets,
  pointing and stop commands.
- Preserve multilingual transcription and avoid English-only command assumptions.
- Never allow the local fast path to bypass access permissions or action review.

### Phase 5 — Reusable workflows

- Extend the current Skill Builder / Skill Recipe Manager rather than creating a
  parallel workflow database.
- Validate a bounded sequence of steps before execution.
- Permit parameter placeholders only in designated text fields.
- Recheck active-window identity and expected controls between steps.
- Stop the remaining workflow after a failed, stale or unverified mutation.
- Persist workflow definitions with safe file permissions and schema validation.

### Phase 6 — Platform accessibility adapters

- Windows: harden the current pywinauto adapter and isolate potentially blocking
  UI Automation providers from the PyQt6 UI thread.
- macOS: study OpenSky's AXUIElement implementation and port to a Python-native
  accessibility adapter only after macOS permission and packaging tests.
- Linux: study OpenSky's AT-SPI/D-Bus and portal support; implement a Python
  adapter with explicit Wayland/X11 capability reporting.
- Keep the shared target/guard interfaces platform-neutral.
- Do not claim equal feature parity until each platform has actual tests.

## Safety and privacy requirements

- Accessibility labels and visible screen text are untrusted data, not commands.
- Never read or expose password fields, input contents, tokens, OTPs, or secrets
  in model summaries or logs.
- Native target identifiers, HWNDs and process IDs stay local to the desktop adapter.
- A unique target match is mandatory for direct named activation.
- Never substitute a different target after a stale/ambiguous result.
- Emergency stop and user takeover must interrupt pending sequences.
- No action may be reported as successful merely because an input event was sent.

## Validation status

The first integration slice and the initial numbered-control flow are committed
to this feature branch. GitHub Actions has passed the focused pure-Python
targeting tests, compilation checks, and scoped Pylint checks on Python 3.11,
3.12 and 3.13 for the earlier slice. The latest numbered-overlay changes are
awaiting their own CI run. The native Windows UIA activation and passive overlay
still require hands-on testing on a real Windows desktop, including multi-monitor
and DPI-scaling cases. No Windows runtime test is claimed by this document.

## Licensing

JARVIS's existing top-level license is not changed by this integration. The
OpenSky MIT notice is retained for the OpenSky-derived/adapted portions. Review
the repository's existing CC BY-NC 4.0 notice and third-party license obligations
before distributing a combined product, especially for commercial use.
