"""Human decisions are separate from test data and never contain entered values."""
import sys

from .vscode_tabs import in_vscode, request_editor


def ask(message, *, approval=False):
    print(message, flush=True)
    if in_vscode():
        response = request_editor({"kind": "approve" if approval else "notice", "message": message},
                                  90 if approval else 3)
        if response is not None:
            return response == "approved" and approval
    if approval and sys.stdin.isatty():
        try:
            return input("Allow this action? [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            return False
    return False


def sensitive_fields(page):
    """Recognize common sign-in challenges without reading any field contents."""
    fields = []
    for label, selector in (
        ("Email or username", "input[type=email], input[autocomplete=username]"),
        ("Password", "input[type=password], input[autocomplete=current-password], input[autocomplete=new-password]"),
        ("Verification code", "input[autocomplete=one-time-code], input[name=otp]"),
    ):
        if any(item.is_visible() for item in page.locator(selector).all()):
            fields.append(label)
    if fields == ["Email or username"]:
        return []
    return fields


def manual_message(side, fields):
    build = "Previous" if side == "base" else "Current"
    return (f"{build} build. Enter {', '.join(fields)} directly in the browser tab. "
            "Complete the prompt there. This check needs manual verification.")
