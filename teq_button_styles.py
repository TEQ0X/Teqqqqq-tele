"""Compatibility shim for optional Telegram inline-button styling.

Telegram Bot API button styling is not available in every pyTelegramBotAPI
version. The project calls install_button_styles(types) during startup; keeping
this helper side-effect-free preserves the existing interface and lets the
library's normal InlineKeyboardButton implementation work everywhere.
"""

def install_button_styles(types_module):
    """Install no-op compatibility support; standard buttons remain unchanged."""
    return types_module
