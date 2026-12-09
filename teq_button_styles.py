"""Apply native Telegram inline-keyboard button colors across TEQ panels.

Telegram Bot API 9.4 supports the `style` field on inline keyboard buttons.
The project uses pyTelegramBotAPI, so requirements.txt must install a release
that serializes that field. This patch supplies sensible defaults to every
InlineKeyboardButton created by the shared `telebot.types` module, including
buttons built inside teq_panel_features.py.
"""

from functools import wraps
import inspect
import re


_DANGER_WORDS = re.compile(
    r"\b(back|cancel|delete|remove|revoke|ban|deny|abort|stop|exit)\b", re.I
)
_SUCCESS_WORDS = re.compile(
    r"\b(confirm|approve|claim|redeem|start|release|save|submit|create|enable|accept|yes)\b",
    re.I,
)


def _default_style(text, callback_data=None, url=None):
    """Choose a native Telegram color without changing button behavior."""
    value = " ".join(str(part or "") for part in (text, callback_data, url))
    if _DANGER_WORDS.search(value) or any(mark in value for mark in ("🗑", "❌", "⛔")):
        return "danger"       # red
    if _SUCCESS_WORDS.search(value) or any(mark in value for mark in ("✅", "✔️", "🟢")):
        return "success"      # green
    return "primary"          # blue


def install_button_styles(types_module):
    """Enable Telegram's native blue/green/red styles for all inline buttons.

    Explicit styles supplied by the project are preserved. Buttons created
    without a style receive a default based on their label/action. If the
    installed Telegram library cannot serialize native styles, fail loudly
    instead of silently sending uncolored buttons.
    """
    button_class = getattr(types_module, "InlineKeyboardButton", None)
    if button_class is None:
        raise RuntimeError("pyTelegramBotAPI InlineKeyboardButton is unavailable")

    if getattr(button_class, "_teq_native_styles_installed", False):
        return types_module

    original_init = button_class.__init__
    signature = inspect.signature(original_init)
    if "style" not in signature.parameters:
        raise RuntimeError(
            "Colored Telegram buttons require pyTelegramBotAPI >= 4.37.1. "
            "Update the dependency in requirements.txt and redeploy."
        )

    @wraps(original_init)
    def styled_init(self, *args, **kwargs):
        bound = signature.bind_partial(self, *args, **kwargs)
        if bound.arguments.get("style") is None:
            kwargs["style"] = _default_style(
                bound.arguments.get("text", ""),
                bound.arguments.get("callback_data"),
                bound.arguments.get("url"),
            )
        original_init(self, *args, **kwargs)

    button_class.__init__ = styled_init
    button_class._teq_native_styles_installed = True
    return types_module
