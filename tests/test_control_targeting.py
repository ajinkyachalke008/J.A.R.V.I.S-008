from types import SimpleNamespace

from core.desktop.control_targeting import (
    clean_control_name,
    ordered_control_targets,
    parse_number_command,
    resolve_unique_control,
)


def control(name, left=10, top=10, control_type="Button", enabled=True, visible=True):
    return SimpleNamespace(
        name=name,
        control_type=control_type,
        rect=(left, top, left + 100, top + 30),
        is_enabled=enabled,
        is_visible=visible,
    )


def test_clean_control_name_rejects_sensitive_or_unbounded_labels():
    assert clean_control_name("  Save   changes  ") == "Save changes"
    assert clean_control_name("user@example.com") == ""
    assert clean_control_name("Enter verification code") == ""
    assert clean_control_name("x" * 100) == ""


def test_resolve_unique_control_requires_exact_unique_actionable_name():
    save = control("Save")
    match, status = resolve_unique_control([save, control("Save As")], "save")
    assert match is save
    assert status == "matched"

    match, status = resolve_unique_control([save, control("Save")], "save")
    assert match is None
    assert status == "ambiguous"

    match, status = resolve_unique_control([control("Save As")], "Save")
    assert match is None
    assert status == "not_found"


def test_resolve_unique_control_ignores_hidden_disabled_and_non_actionable_items():
    hidden = control("Save", visible=False)
    disabled = control("Save", enabled=False)
    edit = control("Save", control_type="Edit")
    button = control("Save")
    match, status = resolve_unique_control([hidden, disabled, edit, button], "Save")
    assert match is button
    assert status == "matched"


def test_numbered_control_helpers_are_bounded_and_sorted():
    elements = [control("Later", top=80), control("Earlier", top=20)]
    ordered = ordered_control_targets(elements, limit=48)
    assert [number for number, _ in ordered] == [1, 2]
    assert [element.name for _, element in ordered] == ["Earlier", "Later"]
    assert len(ordered_control_targets(elements, limit=0)) == 1


def test_number_command_supports_digits_and_spoken_numbers():
    assert parse_number_command("show numbers") == "show"
    assert parse_number_command("hide the numbers") == "hide"
    assert parse_number_command("click 3") == 3
    assert parse_number_command("click number twenty one") == 21
    assert parse_number_command("click 49") == "invalid"
    assert parse_number_command("click", active=True) == "invalid"
    assert parse_number_command("scroll down") is None
