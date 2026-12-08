"""Apply Telegram Bot API 9.4 native button colors across the TEQ bot.

Requires pyTelegramBotAPI >= 4.38.0.  The wrappers only add a style when the
caller did not explicitly choose one, and preserve all existing button data.
"""
from __future__ import annotations

from functools import wraps

_STYLED = False


def _pick_style(text: object = "", callback_data: object = "") -> str:
    label = str(text or "").strip().lower()
    callback = str(callback_data or "").strip().lower()
    combined = f"{label} {callback}"

    # Destructive / exit actions are red. Ordinary Back/navigation remains blue.
    danger_terms = (
        "delete", "remove", "cancel", "abort", "sign out", "signout",
        "logout", "log out", "ban", "revoke", "clear all", "reset all",
    )
    if any(term in combined for term in danger_terms):
        return "danger"

    # Positive / completion actions are green.
    success_terms = (
        "confirm", "verify", "continue", "inject", "unlock", "claim",
        "create", "activate", "approve", "release", "redeem", "apply",
        "yes", "start", "save", "submit", "complete", "buy", "purchase",
        "import", "assign", "grant", "enable", "finish", "done",
    )
    if any(term in combined for term in success_terms):
        return "success"

    # Primary blue is the consistent default for navigation, tools and info.
    return "primary"


def install_button_styles(types_module) -> None:
    """Patch pyTelegramBotAPI button constructors once, for inline and reply UIs."""
    global _STYLED
    if _STYLED:
        return

    for class_name in ("InlineKeyboardButton", "KeyboardButton"):
        button_class = getattr(types_module, class_name, None)
        if button_class is None or getattr(button_class, "_teq_style_wrapped", False):
            continue

        original_init = button_class.__init__

        @wraps(original_init)
        def styled_init(self, *args, __original=original_init, **kwargs):
            if kwargs.get("style") is None:
                label = kwargs.get("text", args[0] if args else "")
                callback = kwargs.get("callback_data", "")
                kwargs["style"] = _pick_style(label, callback)
            __original(self, *args, **kwargs)

        button_class.__init__ = styled_init
        button_class._teq_style_wrapped = True

    _STYLED = True
