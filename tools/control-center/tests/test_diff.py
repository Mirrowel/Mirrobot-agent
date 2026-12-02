"""Changes, plans, masking and the diff text."""

from __future__ import annotations

from control_center.diff import ApplyResult, Change, Plan, mask, pretty, unified


def test_mask_hides_secret_leaves_and_headers() -> None:
    data = {
        "provider": {"p": {"options": {"apiKey": "sk-live", "baseURL": "https://x"}}},
        "mcp": {"m": {"headers": {"x-api-key": "abc"}}},
        "model": "p/m",
        "token": "t",
    }
    masked = mask(data)
    assert masked["provider"]["p"]["options"]["apiKey"] == "***"
    assert masked["provider"]["p"]["options"]["baseURL"] == "https://x"
    assert masked["mcp"]["m"]["headers"] == {"x-api-key": "***"}
    assert masked["model"] == "p/m"
    assert masked["token"] == "***"
    assert "sk-live" not in pretty(masked)


def test_unified_reports_added_and_removed_lines() -> None:
    lines = unified("a\nb\n", "a\nc\n", "f")
    assert "-b" in lines and "+c" in lines
    assert lines[0].startswith("---")
    assert unified(None, "x\n", "f")[0] == "--- /dev/null"


def test_plan_with_errors_writes_nothing() -> None:
    ran: list[str] = []
    from control_center.gh import Action

    plan = Plan(errors=["bad"], changes=[Change("variable", "update", "X", run=lambda: ran.append("x") or Action("v", "X"))])
    result = plan.execute()
    assert ran == []
    assert result.actions == []
    assert result.errors == ["bad"]


def test_secret_change_never_carries_the_value() -> None:
    change = Change("secret", "update", "S", old="set", new="set from token.txt (40 bytes)")
    assert "40 bytes" in "\n".join(change.lines())
    assert "old" not in change.detail
