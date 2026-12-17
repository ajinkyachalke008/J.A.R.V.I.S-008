# OpenSky-Inspired Desktop Control — Windows Smoke Test

This checklist is for a real Windows desktop. It is not covered by the Linux
GitHub Actions runner. Use a disposable test document and non-destructive UI
actions; do not test against banking, purchasing, production or admin systems.

## Before testing

- Use a Windows machine with the JARVIS dependencies installed, including
  pywinauto, pywin32 and the existing PyQt6 runtime.
- Start JARVIS and explicitly enable Full Desktop Access for the test session.
- Open a simple app such as Notepad and keep an unsaved scratch document.
- Confirm the JARVIS Orb and Dynamic Island still render normally.

## Numbered overlay

1. Open a target app, then switch to the JARVIS window and submit a typed
   `show numbers` command. The foreground tracker should resolve the last
   external app rather than accidentally listing JARVIS's own controls.
2. Confirm that numbered badges and target outlines appear over visible
   accessible controls in the target app.
3. Say or type: `show numbers`.
4. Confirm that numbered badges and target outlines appear over visible
   accessible controls in the foreground/last-used target app.
5. Click and type through the overlay area with the physical mouse/keyboard;
   the overlay must not capture input or take focus.
6. Wait for the 20-second expiry. The overlay must disappear.
7. Run `show numbers` and then `hide numbers`; confirm that both the overlay
   and its target session are cleared.
8. Open another external application after showing numbers. A subsequent
   numbered selection must be rejected as stale, not applied to the new window.
9. With JARVIS's confirmation banner focused, approve a numbered action; JARVIS
   should restore the exact originally selected application only if it is still
   valid. If another external app became foreground, the action must fail stale.

## Point-to without clicking

1. Open a menu or dialog containing an accessible control with a known label.
2. Say or type: `point to <exact label>`.
3. Confirm that JARVIS outlines the unique control for about six seconds.
4. Confirm that the control was not activated.
5. Repeat with duplicate accessible labels. JARVIS must report ambiguity rather
   than selecting the first matching control.

## Numbered click and confirmation

1. Run `show numbers` and note a harmless control such as a menu item that
   opens a local view or a safe checkbox.
2. Say or type: `click number <n>`.
3. Confirm that the existing JARVIS CONFIRM/CANCEL banner appears and describes
   the selected number and accessible control label.
4. Choose CANCEL. Confirm that the control remains unchanged.
5. Repeat and choose CONFIRM. Confirm that exactly the selected control is
   activated once.
6. Repeat, but switch to a different foreground application before pressing
   CONFIRM. The action must fail as stale and must not activate anything in the
   new window.
7. Repeat after the selection has expired. JARVIS must ask to show numbers again.

## Native control patterns

Where available, test each of these independently:
- Button: invoke once.
- CheckBox: toggle once; confirm the checked state changes exactly once.
- RadioButton: select the chosen option.
- TabItem: select the chosen tab.
- Hyperlink/MenuItem: invoke the exact selected item.

If the UI Automation provider does not expose a supported pattern, JARVIS must
report an unsupported/failed action. It must not silently send a second mouse
click.

## Regression and safety

- Verify existing click-by-label, coordinate click, scroll, typing and window
  focus actions still work with Full Desktop Access.
- Verify emergency stop interrupts any active desktop sequence.
- Verify a focus change between target lookup and activation produces a stale
  result and no action.
- Verify password/edit fields, tokens, OTPs and long sensitive-looking labels
  are not included in the model-facing UI summary or the numbered overlay.
- Test at 100%, 125%, 150% and 200% Windows display scaling.
- Test a multi-monitor layout with a monitor positioned left of or above the
  primary display.
- Close JARVIS while the overlay is visible; the overlay must close too.

## Pass criteria

A test passes only when the expected visible application state is observed.
A green CI result does not substitute for these checks. Record Windows version,
display scaling, monitor layout, application tested, and any unsupported UIA
patterns when reporting results.
