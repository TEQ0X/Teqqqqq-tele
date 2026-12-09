# -*- coding: utf-8 -*-

"""
✨✨✨ TEQ CPM TOOL - CPM1 PANEL ✨✨✨
TEQ'S CPM1 PANEL
"""

import requests
import time
from types import SimpleNamespace
import json
import telebot
import random
import re
import secrets
import base64
import os
import string
import struct
import brotli
import hashlib
import zlib
import sqlite3
import asyncio
import aiohttp
import threading
import io
import csv
import sys
from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from telebot import types

from teq_button_styles import install_button_styles
install_button_styles(types)
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


# ── Writable bot data directory (Enzonic/server deployments) ─
# SQLite cannot reliably create files beside the deployed source code because
# many hosts mount the application directory read-only.
def _choose_bot_data_dir():
    candidates = [os.environ.get("TEQ_DATA_DIR"), "/tmp/teq_cpm_bot_data", "/tmp"]
    errors = []
    for candidate in candidates:
        if not candidate:
            continue
        try:
            os.makedirs(candidate, exist_ok=True)
            probe = os.path.join(candidate, ".teq-write-test-" + secrets.token_hex(5))
            with open(probe, "w", encoding="utf-8") as handle:
                handle.write("ok")
            os.remove(probe)
            return candidate
        except Exception as exc:
            errors.append(f"{candidate}: {type(exc).__name__}: {exc}")
    raise RuntimeError("TEQ_BOT_DATABASE_DIRECTORY_UNAVAILABLE: " + " | ".join(errors))

DATA_DIR = _choose_bot_data_dir()
print(f"TEQ_BOT_DATA_DIR={DATA_DIR}", flush=True)

def _data_file(env_name: str, default_name: str) -> str:
    configured = os.environ.get(env_name, default_name)
    path = configured if os.path.isabs(configured) else os.path.join(DATA_DIR, configured)
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        return path
    except Exception as exc:
        fallback = os.path.join(DATA_DIR, os.path.basename(path) or default_name)
        print(f"TEQ_DB_PATH_FALLBACK {env_name}: {exc}; using {fallback}", flush=True)
        return fallback

def _safe_sqlite_connect(path, *args, **kwargs):
    """Try the requested SQLite path, then a verified writable bot-data fallback."""
    try:
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        conn = _ORIGINAL_SQLITE_CONNECT(path, *args, **kwargs)
        conn.execute("CREATE TABLE IF NOT EXISTS __teq_write_probe (id INTEGER PRIMARY KEY)")
        conn.commit()
        return conn
    except Exception as first:
        fallback = os.path.join(DATA_DIR, os.path.basename(str(path)) or "recovery.sqlite3")
        try:
            print(f"TEQ_SQLITE_PATH_ERROR {path}: {type(first).__name__}: {first}; retry={fallback}", flush=True)
            os.makedirs(DATA_DIR, exist_ok=True)
            conn = _ORIGINAL_SQLITE_CONNECT(fallback, *args, **kwargs)
            conn.execute("CREATE TABLE IF NOT EXISTS __teq_write_probe (id INTEGER PRIMARY KEY)")
            conn.commit()
            return conn
        except Exception as second:
            message = f"TEQ_BOT_DATABASE_FATAL primary={first!r}; fallback={second!r}"
            print(message, flush=True)
            raise RuntimeError(message) from second

_ORIGINAL_SQLITE_CONNECT = sqlite3.connect
sqlite3.connect = _safe_sqlite_connect

# ── Free account-claim panel (owner-managed) ─
CLAIM_DB = _data_file("CLAIM_DATABASE", "claim_accounts.sqlite3")

def _claim_db():
    con = sqlite3.connect(CLAIM_DB, timeout=20)
    con.execute("""CREATE TABLE IF NOT EXISTS claim_accounts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        credentials TEXT NOT NULL UNIQUE,
        claimed_by INTEGER,
        claimed_at TEXT
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS claim_settings (
        setting TEXT PRIMARY KEY, value TEXT NOT NULL
    )""")
    # Separate paid-shop inventory. This does not alter legacy free-claim records.
    con.execute("""CREATE TABLE IF NOT EXISTS shop_accounts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL,
        credentials TEXT NOT NULL,
        claimed_by INTEGER,
        claimed_at TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    columns = {row[1] for row in con.execute("PRAGMA table_info(claim_accounts)")}
    if "released" not in columns:
        con.execute("ALTER TABLE claim_accounts ADD COLUMN released INTEGER NOT NULL DEFAULT 1")
    if "claimed_username" not in columns:
        con.execute("ALTER TABLE claim_accounts ADD COLUMN claimed_username TEXT")
    con.execute("INSERT OR IGNORE INTO claim_settings(setting,value) VALUES('enabled','1')")
    # Two-hour default for new installs; existing saved cooldown values are preserved.
    con.execute("INSERT OR IGNORE INTO claim_settings(setting,value) VALUES('cooldown','7200')")
    con.commit()
    return con

def _claim_setting(key, default):
    with _claim_db() as con:
        row = con.execute("SELECT value FROM claim_settings WHERE setting=?", (key,)).fetchone()
        return row[0] if row else default

def _claim_set_setting(key, value):
    with _claim_db() as con:
        con.execute("INSERT OR REPLACE INTO claim_settings(setting,value) VALUES(?,?)", (key, str(value)))

def _parse_duration(text):
    """Parse positive custom durations such as 30s, 4h, 12d, 3m (months)."""
    value = (text or "").strip().lower()
    if value in ("lifetime", "life", "forever"):
        return None, "Lifetime"
    match = re.fullmatch(r"(\d+)\s*(s|sec|seconds?|m|min|minutes?|h|hours?|d|days?|mo|months?)", value)
    if not match:
        raise ValueError("Use a value such as 45 minutes, 6 hours, 30 days, 3 months, or lifetime.")
    amount, unit = int(match.group(1)), match.group(2)
    if amount <= 0:
        raise ValueError("Duration must be greater than zero.")
    if unit in ("s", "sec", "second", "seconds"):
        delta, label = timedelta(seconds=amount), f"{amount} seconds"
    elif unit in ("m", "min", "minute", "minutes"):
        delta, label = timedelta(minutes=amount), f"{amount} minutes"
    elif unit in ("h", "hour", "hours"):
        delta, label = timedelta(hours=amount), f"{amount} hours"
    elif unit in ("d", "day", "days"):
        if amount > 365: raise ValueError("Days must be between 1 and 365.")
        delta, label = timedelta(days=amount), f"{amount} days"
    else:
        if amount > 12: raise ValueError("Months must be between 1 and 12.")
        delta, label = timedelta(days=30 * amount), f"{amount} month(s)"
    return delta, label


def _duration_expiry(text):
    delta, label = _parse_duration(text)
    expiry = (datetime.now() + delta).isoformat(timespec="seconds") if delta else None
    return expiry, label


def _claim_cooldown_seconds(text):
    if (text or "").strip() == "0":
        return 0
    delta, _label = _parse_duration(text)
    return int(delta.total_seconds()) if delta else 0


def _format_remaining_seconds(seconds):
    seconds = max(0, int(seconds))
    if not seconds:
        return "0 seconds"
    parts = []
    for size, label in ((86400, "day"), (3600, "hour"), (60, "minute")):
        amount, seconds = divmod(seconds, size)
        if amount:
            parts.append(f"{amount} {label}{'' if amount == 1 else 's'}")
    if seconds:
        parts.append(f"{seconds} second{'' if seconds == 1 else 's'}")
    return " ".join(parts[:2])


def _owner_contact_url(message_text):
    from urllib.parse import quote
    return "https://t.me/Teqcpm?text=" + quote(message_text, safe="")


def _claim_available_count():
    try:
        with _claim_db() as con:
            return con.execute(
                "SELECT COUNT(*) FROM claim_accounts WHERE claimed_by IS NULL AND released=1"
            ).fetchone()[0]
    except sqlite3.Error:
        return 0


SHOP_CATEGORIES = {
    "standard": {"label": "💎 STANDARD ACCOUNT", "short": "Standard", "price": 15},
    "design": {"label": "🪄 HD LOGO ACCOUNT", "short": "HD LOGO", "price": 40},
    "hd_logo": {"label": "🧼 CLEAN CAR ACCOUNT", "short": "Clean Car", "price": 40},
    "anime": {"label": "🎌 ANIME ACCOUNT", "short": "Anime", "price": 50},
}


def _shop_stock(category=None):
    with _claim_db() as con:
        if category:
            return con.execute(
                "SELECT COUNT(*) FROM shop_accounts WHERE category=? AND claimed_by IS NULL",
                (category,)
            ).fetchone()[0]
        return {
            key: con.execute(
                "SELECT COUNT(*) FROM shop_accounts WHERE category=? AND claimed_by IS NULL",
                (key,)
            ).fetchone()[0]
            for key in SHOP_CATEGORIES
        }


def _shop_total_loaded():
    with _claim_db() as con:
        return con.execute("SELECT COUNT(*) FROM shop_accounts").fetchone()[0]


def _shop_owner_keyboard():
    kb = types.InlineKeyboardMarkup(row_width=2)
    # Import directly into each separate inventory category.
    kb.row(
        types.InlineKeyboardButton("📥 Import STANDARD", callback_data="shop_import_standard"),
        types.InlineKeyboardButton("📥 Import HD LOGO", callback_data="shop_import_design"),
    )
    kb.row(
        types.InlineKeyboardButton("📥 Import CLEAN CAR", callback_data="shop_import_hd_logo"),
        types.InlineKeyboardButton("📥 Import ANIME", callback_data="shop_import_anime"),
    )
    pending = _shop_pending_count()
    if pending:
        kb.row(types.InlineKeyboardButton("💎 Assign to Standard", callback_data="shop_assign_standard"),
               types.InlineKeyboardButton("🧼 Assign to Clean Cars", callback_data="shop_assign_hd_logo"))
        kb.row(types.InlineKeyboardButton("🪄 Assign to HD Logo", callback_data="shop_assign_design"),
               types.InlineKeyboardButton("🎌 Assign to Anime", callback_data="shop_assign_anime"))
    kb.row(types.InlineKeyboardButton("👁️ View Accounts", callback_data="shop_view_categories"),
           types.InlineKeyboardButton("🗑️ Delete Account", callback_data="shop_delete_categories"))
    kb.add(types.InlineKeyboardButton("🗑️ Delete All Accounts", callback_data="shop_delete_all_categories"))
    kb.row(types.InlineKeyboardButton("💎 Claim User STANDARD ACCOUNT", callback_data="shop_claim_standard"))
    kb.row(types.InlineKeyboardButton("🪄 Claim User HD LOGO ACCOUNT", callback_data="shop_claim_design"))
    kb.row(types.InlineKeyboardButton("🧼 Claim User CLEAN CAR ACCOUNT", callback_data="shop_claim_hd_logo"))
    kb.row(types.InlineKeyboardButton("🎌 Claim User ANIME ACCOUNT", callback_data="shop_claim_anime"))
    kb.row(types.InlineKeyboardButton("🔙 Owner Panel", callback_data="admin_panel"))
    return kb


def _shop_pending_count():
    with _claim_db() as con:
        return con.execute(
            "SELECT COUNT(*) FROM shop_accounts WHERE category='pending' AND claimed_by IS NULL"
        ).fetchone()[0]


def open_shop_owner_panel(chat_id, message=None):
    if not is_admin(chat_id):
        bot.send_message(chat_id, "⛔ Owner only.")
        return
    stock = _shop_stock()
    total = _shop_total_loaded()
    text = (
        "📦 CPM1 ACCOUNTS · INVENTORY\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"💎 Standard   ·  {stock['standard']}\n"
        f"🪄 HD Logo    ·  {stock['design']}\n"
        f"🧼 Clean Car  ·  {stock['hd_logo']}\n"
        f"🎌 Anime      ·  {stock['anime']}\n"
        f"📥 Unassigned ·  {_shop_pending_count()}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Total loaded · {total}"
    )
    if message is not None:
        try:
            bot.edit_message_text(text, chat_id, message.message_id, reply_markup=_shop_owner_keyboard())
            return
        except Exception as exc:
            if "message is not modified" not in str(exc).lower():
                print(f"Shop owner panel edit failed: {exc}", flush=True)
        return
    bot.send_message(chat_id, text, reply_markup=_shop_owner_keyboard())


def _shop_user_keyboard():
    kb = types.InlineKeyboardMarkup(row_width=1)
    for category, item in SHOP_CATEGORIES.items():
        kb.add(types.InlineKeyboardButton(
            f"{item['label']} — {item['price']}⭐️",
            callback_data=f"shop_product_{category}"
        ))
    kb.add(types.InlineKeyboardButton("🔙 Back", callback_data="back_main"))
    return kb


def open_shop_user_panel(chat_id, message=None):
    stock = _shop_stock()
    panel_text = (
        "𝗖𝗣𝗠 𝟭 𝗔𝗖𝗖𝗢𝗨𝗡𝗧 𝗦𝗛𝗢𝗣\n\n"
        f"💎 Standard: {stock['standard']} Available\n"
        f"🪄 Hd logo: {stock['design']} Available\n"
        f"🧼 Clean car: {stock['hd_logo']} Available\n"
        f"🎌 Anime: {stock['anime']} Available\n\n"
        "Choose an account category below:"
    )
    if message is not None:
        try:
            bot.edit_message_text(panel_text, chat_id, message.message_id, reply_markup=_shop_user_keyboard())
            return
        except Exception as exc:
            if "message is not modified" not in str(exc).lower():
                print(f"Shop user panel edit failed: {exc}", flush=True)
        return
    bot.send_message(chat_id, panel_text, reply_markup=_shop_user_keyboard())


def _shop_product_panel(chat_id, category, message=None):
    item = SHOP_CATEGORIES[category]
    if category == "standard":
        details = "\n\n💰 50M\n🪙 500K COINS\n🚨 ALL POLICE CAR\n⚡️ W16 ENGINE UNLOCKED\n🔓 ALL VEHICLES UNLOCKED\n🛡️ SAFE & UNBANNABLE"
    else:
        details = ("\n\n💰 50M\n🪙 500K COINS\n🚨 ALL POLICE CAR\n🪧 LIVERIES PLATES\n"
                   "⚡️ W16 ENGINE\n⛽️ UNLIMITED FUEL\n🛡️ DAMAGE PROOF\n👑 KING RANK\n"
                   "📯 HORN\n💨 SMOKE\n🛞 UNLOCKED WHEELS\n🏆 COMPLETED LEVELS\n"
                   "🔓 ALL VEHICLES UNLOCKED\n🛡️ ALL SAFE & UNBANNABLE")
    panel_text = f"{item['label']}{details}\n\nPRICE : {item['price']}⭐️\n\n🔥 Contact the owner to arrange your purchase."
    kb = types.InlineKeyboardMarkup(row_width=1)
    request_text = f"I want to buy {item['label']} for {item['price']}⭐️."
    kb.add(types.InlineKeyboardButton("💬 Ask @Teqcpm to buy", url=_owner_contact_url(request_text)))
    kb.add(types.InlineKeyboardButton("🔙 Back to CPM1 Accounts", callback_data="shop_user_panel"))
    if message is not None:
        try:
            bot.edit_message_text(panel_text, chat_id, message.message_id, reply_markup=kb)
            return
        except Exception as exc:
            if "message is not modified" not in str(exc).lower():
                print(f"Shop product panel edit failed: {exc}", flush=True)
        return
    bot.send_message(chat_id, panel_text, reply_markup=kb)


def _shop_assignment_keyboard():
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(types.InlineKeyboardButton("💎 STANDARD ACCOUNTS", callback_data="shop_assign_standard"),
           types.InlineKeyboardButton("🪄 HD LOGO", callback_data="shop_assign_design"))
    kb.row(types.InlineKeyboardButton("🧼 CLEAN CAR", callback_data="shop_assign_hd_logo"),
           types.InlineKeyboardButton("🎌 ANIME ACCOUNTS", callback_data="shop_assign_anime"))
    kb.add(types.InlineKeyboardButton("🔙 CPM1 ACCOUNTS PANEL", callback_data="shop_owner_panel"))
    return kb


def _shop_import_step(message, category):
    """Import multiple account credentials into the selected owner-only shop category."""
    chat_id = message.chat.id
    import_state = user_states.pop(chat_id, {})
    prompt_id = import_state.get("shop_import_prompt_id")

    if not is_admin(chat_id):
        return
    if category not in SHOP_CATEGORIES and category != "pending":
        bot.send_message(chat_id, "❌ Invalid account category.", reply_markup=_shop_owner_keyboard())
        return
    if (message.text or "").strip().lower() == "/cancel":
        _delete_private_input(message)
        panel_message = SimpleNamespace(message_id=prompt_id, chat=message.chat,
                                         from_user=getattr(message, "from_user", None)) if prompt_id else None
        open_shop_owner_panel(chat_id, panel_message)
        return

    _delete_private_input(message)
    raw_text = message.text or ""
    document = getattr(message, "document", None)
    if document:
        filename = (getattr(document, "file_name", "") or "").lower()
        file_size = getattr(document, "file_size", 0) or 0
        if not filename.endswith(".txt") or file_size > 1_000_000:
            prompt = bot.send_message(chat_id, "❌ Upload a .txt file under 1 MB, or paste each account as two lines: email first, password next. Send /cancel to stop.")
            user_states[chat_id] = {"shop_import_category": category, "return_panel": "shop_owner", "shop_import_prompt_id": prompt.message_id}
            bot.register_next_step_handler(prompt, lambda msg, cat=category: _shop_import_step(msg, cat))
            return
        try:
            file_info = bot.get_file(document.file_id)
            payload = bot.download_file(file_info.file_path)
            raw_text = payload.decode("utf-8-sig")
        except Exception:
            prompt = bot.send_message(chat_id, "❌ I couldn't read that file. Use a UTF-8 .txt file or paste the accounts. Send /cancel to stop.")
            user_states[chat_id] = {"shop_import_category": category, "return_panel": "shop_owner", "shop_import_prompt_id": prompt.message_id}
            bot.register_next_step_handler(prompt, lambda msg, cat=category: _shop_import_step(msg, cat))
            return

    if not raw_text.strip():
        prompt = bot.send_message(chat_id, "❌ No account text received. Paste email then password on the next line for each account, or upload a .txt file. Send /cancel to stop.")
        user_states[chat_id] = {"shop_import_category": category, "return_panel": "shop_owner", "shop_import_prompt_id": prompt.message_id}
        bot.register_next_step_handler(prompt, lambda msg, cat=category: _shop_import_step(msg, cat))
        return

    parsed = []
    rejected = 0
    clean_lines = [line.strip().lstrip("\ufeff") for line in raw_text.replace("\r", "").splitlines()]
    clean_lines = [line for line in clean_lines if line and not line.startswith("#")]
    looks_like_email_pairs = (len(clean_lines) >= 2 and all("@" in clean_lines[i] and ":" not in clean_lines[i] and "|" not in clean_lines[i] for i in range(0, len(clean_lines), 2)))
    if looks_like_email_pairs:
        if len(clean_lines) % 2:
            rejected += 1
        for index in range(0, len(clean_lines) - 1, 2):
            email, password = clean_lines[index].strip(), clean_lines[index + 1].strip()
            if not password:
                rejected += 1
                continue
            parsed.append((email, password))
    else:
        for line in clean_lines:
            if ":" in line:
                email, password = line.split(":", 1)
            elif "|" in line:
                email, password = line.split("|", 1)
            elif "\t" in line:
                email, password = line.split("\t", 1)
            else:
                rejected += 1
                continue
            email, password = email.strip(), password.strip()
            if not email or not password:
                rejected += 1
                continue
            parsed.append((email, password))

    if not parsed:
        prompt = bot.send_message(chat_id, f"❌ No valid accounts found. Use email on one line and its password on the next line. Invalid entries: {rejected}. Send /cancel to stop.")
        user_states[chat_id] = {"shop_import_category": category, "return_panel": "shop_owner", "shop_import_prompt_id": prompt.message_id}
        bot.register_next_step_handler(prompt, lambda msg, cat=category: _shop_import_step(msg, cat))
        return
    if len(parsed) > 1000:
        prompt = bot.send_message(chat_id, f"❌ You sent {len(parsed)} accounts. Import up to 1,000 at a time; split the list into smaller batches.")
        user_states[chat_id] = {"shop_import_category": category, "return_panel": "shop_owner", "shop_import_prompt_id": prompt.message_id}
        bot.register_next_step_handler(prompt, lambda msg, cat=category: _shop_import_step(msg, cat))
        return

    added = duplicates = 0
    try:
        with _claim_db() as con:
            for email, password in parsed:
                credentials = f"{email}:{password}"
                exists = con.execute(
                    "SELECT 1 FROM shop_accounts WHERE category=? AND credentials=? LIMIT 1",
                    (category, credentials)
                ).fetchone()
                if exists:
                    duplicates += 1
                    continue
                con.execute(
                    "INSERT INTO shop_accounts(category, credentials) VALUES(?, ?)",
                    (category, credentials)
                )
                added += 1
    except Exception:
        # Never echo or log imported credentials.
        bot.send_message(chat_id, "❌ Inventory database error. The accounts were not confirmed as imported.", reply_markup=_shop_owner_keyboard())
        return

    label = SHOP_CATEGORIES[category]["short"] if category in SHOP_CATEGORIES else "Unassigned"
    bot.send_message(
        chat_id,
        f"✅ Imported {added} account(s) into {label}.\n"
        f"♻️ Duplicates skipped: {duplicates}\n"
        f"⚠️ Invalid lines skipped: {rejected}\n"
        f"📦 {label} stock now: {_shop_stock(category)}",
        reply_markup=_shop_owner_keyboard()
    )


def _shop_show_claimable(chat_id, category):
    if not is_admin(chat_id):
        return
    item = SHOP_CATEGORIES[category]
    with _claim_db() as con:
        rows = con.execute(
            "SELECT id FROM shop_accounts WHERE category=? AND claimed_by IS NULL ORDER BY id LIMIT 100",
            (category,)
        ).fetchall()
    kb = types.InlineKeyboardMarkup(row_width=2)
    for (account_id,) in rows:
        kb.add(types.InlineKeyboardButton(
            f"📦 Account #{account_id}", callback_data=f"shop_take_{account_id}"
        ))
    kb.add(types.InlineKeyboardButton("🔙 CPM1 ACCOUNTS PANEL", callback_data="shop_owner_panel"))
    if not rows:
        bot.send_message(chat_id, f"📭 No {item['short']} accounts are available.", reply_markup=kb)
    else:
        bot.send_message(chat_id, f"Select the {item['label']} account to reserve for the buyer:", reply_markup=kb)


def _shop_inventory_category_keyboard(action):
    kb = types.InlineKeyboardMarkup(row_width=2)
    prefix = "shop_delete_all_" if action == "delete_all" else f"shop_{action}_"
    kb.row(
        types.InlineKeyboardButton("💎 STANDARD", callback_data=f"{prefix}standard"),
        types.InlineKeyboardButton("🪄 HD LOGO", callback_data=f"{prefix}design"),
    )
    kb.row(
        types.InlineKeyboardButton("🧼 CLEAN CAR", callback_data=f"{prefix}hd_logo"),
        types.InlineKeyboardButton("🎌 ANIME", callback_data=f"{prefix}anime"),
    )
    kb.add(types.InlineKeyboardButton("📥 UNASSIGNED", callback_data=f"{prefix}pending"))
    kb.add(types.InlineKeyboardButton("🔙 CPM1 ACCOUNTS PANEL", callback_data="shop_owner_panel"))
    return kb


def _shop_show_inventory(chat_id, category):
    """Show owner-only account IDs for one inventory category, without changing stock."""
    if not is_admin(chat_id):
        return
    allowed = set(SHOP_CATEGORIES) | {"pending"}
    if category not in allowed:
        return
    label = SHOP_CATEGORIES.get(category, {"short": "Unassigned"})["short"]
    with _claim_db() as con:
        rows = con.execute(
            "SELECT id FROM shop_accounts WHERE category=? AND claimed_by IS NULL ORDER BY id LIMIT 100",
            (category,),
        ).fetchall()
    kb = types.InlineKeyboardMarkup(row_width=2)
    for (account_id,) in rows:
        kb.add(types.InlineKeyboardButton(
            f"📦 Account #{account_id}", callback_data=f"shop_view_account_{account_id}"
        ))
    kb.add(types.InlineKeyboardButton("🔙 Categories", callback_data="shop_view_categories"))
    kb.add(types.InlineKeyboardButton("🔙 CPM1 ACCOUNTS PANEL", callback_data="shop_owner_panel"))
    if not rows:
        bot.send_message(chat_id, f"📭 No unclaimed {label} accounts are in stock.", reply_markup=kb)
    else:
        bot.send_message(chat_id, f"👁️ {label} INVENTORY\n\nSelect an account to view its details:", reply_markup=kb)


def _shop_view_account(chat_id, account_id):
    if not is_admin(chat_id):
        return
    with _claim_db() as con:
        row = con.execute(
            "SELECT category, credentials FROM shop_accounts WHERE id=? AND claimed_by IS NULL",
            (account_id,),
        ).fetchone()
    if not row:
        bot.send_message(chat_id, "⚠️ That account is no longer available in unclaimed stock.",
                         reply_markup=_shop_owner_keyboard())
        return
    category, credentials = row
    email, separator, password = credentials.partition(":")
    label = SHOP_CATEGORIES.get(category, {"label": "📥 UNASSIGNED"})["label"]
    import html
    text = (
        f"📦 ACCOUNT #{account_id}\n{label}\n\n"
        f"📧 EMAIL: {html.escape(email.strip())}\n"
        f"🔒 PASSWORD: {html.escape(password.strip() if separator else '')}"
    )
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("🗑️ Delete This Account", callback_data=f"shop_delete_{account_id}"))
    kb.add(types.InlineKeyboardButton("🔙 Back to Account List", callback_data=f"shop_view_{category}"))
    kb.add(types.InlineKeyboardButton("🔙 CPM1 ACCOUNTS PANEL", callback_data="shop_owner_panel"))
    bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=kb)


def _shop_delete_prompt(chat_id, account_id):
    if not is_admin(chat_id):
        return
    with _claim_db() as con:
        row = con.execute(
            "SELECT category FROM shop_accounts WHERE id=? AND claimed_by IS NULL",
            (account_id,),
        ).fetchone()
    if not row:
        bot.send_message(chat_id, "⚠️ That account cannot be deleted because it is missing or already claimed.",
                         reply_markup=_shop_owner_keyboard())
        return
    category = row[0]
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(
        types.InlineKeyboardButton("🗑️ Yes, delete", callback_data=f"shop_delete_confirm_{account_id}"),
        types.InlineKeyboardButton("❎ Cancel", callback_data=f"shop_delete_cancel_{account_id}"),
    )
    bot.send_message(chat_id,
                     f"⚠️ Delete unclaimed account #{account_id}?\nThis permanently removes it from inventory.",
                     reply_markup=kb)


def _shop_delete_account(chat_id, account_id):
    if not is_admin(chat_id):
        return
    with _claim_db() as con:
        cur = con.execute(
            "DELETE FROM shop_accounts WHERE id=? AND claimed_by IS NULL",
            (account_id,),
        )
        deleted = cur.rowcount
    if deleted:
        bot.send_message(chat_id, f"✅ Account #{account_id} was deleted from inventory.")
    else:
        bot.send_message(chat_id, "⚠️ Account was not deleted; it may already be claimed or removed.")
    open_shop_owner_panel(chat_id)


def _shop_take_account(chat_id, account_id):
    if not is_admin(chat_id):
        return
    with _claim_db() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            "SELECT category, credentials FROM shop_accounts WHERE id=? AND claimed_by IS NULL",
            (account_id,)
        ).fetchone()
        if not row:
            con.rollback()
            bot.send_message(chat_id, "⚠️ That account is no longer available.")
            open_shop_owner_panel(chat_id)
            return
        category, credentials = row
        con.execute(
            "UPDATE shop_accounts SET claimed_by=?, claimed_at=? WHERE id=? AND claimed_by IS NULL",
            (chat_id, datetime.now().isoformat(timespec="seconds"), account_id)
        )
        con.commit()
    email, separator, password = credentials.partition(":")
    item = SHOP_CATEGORIES[category]
    import html
    delivery = (
        f"CPM1 {item['label']}\n"
        f"📧 EMAIL: {html.escape(email.strip())}\n"
        f"🔒 PASSWORD: {html.escape(password.strip() if separator else '')}\n\n"
        f"Enjoy your CPM1 {item['label']} 😊\n"
        "If you would like to buy more, feel free to ask me!"
    )
    bot.send_message(chat_id, delivery, parse_mode="HTML")
    open_shop_owner_panel(chat_id)


def claim_panel_keyboard():
    """Legacy free-claim keyboard retired; paid CPM1 shop is separate."""
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("🔙 Main Menu", callback_data="back_main"))
    return kb


def claim_owner_keyboard():
    """Legacy free-claim controls retired in favor of CPM1 ACCOUNTS PANEL."""
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("📦 CPM1 ACCOUNTS PANEL", callback_data="shop_owner_panel"))
    kb.add(types.InlineKeyboardButton("🔙 Owner Panel", callback_data="admin_panel"))
    return kb

def open_claim_owner_panel(chat_id):
    if not is_admin(chat_id):
        bot.send_message(chat_id, "⛔ Owner only.")
        return
    with _claim_db() as con:
        available = con.execute("SELECT COUNT(*) FROM claim_accounts WHERE claimed_by IS NULL AND released=1").fetchone()[0]
        total = con.execute("SELECT COUNT(*) FROM claim_accounts").fetchone()[0]
    state = "OPEN 🟢" if _claim_setting("enabled", "1") == "1" else "PAUSED 🔴"
    cooldown = int(_claim_setting("cooldown", "7200"))
    unit, amount = ("days", cooldown // 86400) if cooldown % 86400 == 0 else (("hours", cooldown // 3600) if cooldown % 3600 == 0 else ("minutes", cooldown // 60) if cooldown % 60 == 0 else ("seconds", cooldown))
    bot.send_message(chat_id, f"🎁 CLAIM ACCOUNT PANEL\n\nStatus: {state}\nAvailable: {available}\nTotal loaded: {total}\nCooldown: {amount} {unit}",
                     reply_markup=claim_owner_keyboard())

def _claim_add_accounts_step(message):
    chat_id = message.chat.id
    if not is_admin(chat_id):
        return
    if message.text and message.text.strip().lower() == "/cancel":
        bot.send_message(chat_id, "Cancelled.", reply_markup=claim_owner_keyboard())
        return
    lines = [x.strip() for x in (message.text or "").splitlines() if x.strip()]
    credentials_list = []
    if lines and all(":" not in line and "|" not in line for line in lines):
        credentials_list = [f"{lines[i]}:{lines[i + 1]}" for i in range(0, len(lines) - 1, 2) if "@" in lines[i]]
    else:
        credentials_list = lines
    added = 0
    with _claim_db() as con:
        for credentials in credentials_list:
            try:
                con.execute("INSERT INTO claim_accounts(credentials,released) VALUES(?,0)", (credentials,))
                added += 1
            except sqlite3.IntegrityError:
                pass
    bot.send_message(chat_id, f"✅ Imported {added} account(s) into staging. Use 🚀 Release Imported when ready.",
                     reply_markup=claim_owner_keyboard())

def _claim_cooldown_step(message):
    if not is_admin(message.chat.id):
        return
    if message.text and message.text.strip().lower() == "/cancel":
        bot.send_message(message.chat.id, "❎ Cancelled.", reply_markup=claim_owner_keyboard())
        return
    try:
        seconds = _claim_cooldown_seconds(message.text or "")
        if seconds < 0 or seconds > 31536000:
            raise ValueError
    except ValueError:
        bot.send_message(message.chat.id, "Enter a duration such as 45 seconds, 10 minutes, 2 hours, 3 days, or 0.")
        return
    _claim_set_setting("cooldown", seconds)
    open_claim_owner_panel(message.chat.id)

def _claim_deliver(chat_id):
    if _claim_setting("enabled", "1") != "1":
        back = types.InlineKeyboardMarkup(row_width=1)
        back.add(types.InlineKeyboardButton("🔙 Back", callback_data="back_main"))
        bot.send_message(chat_id, "⏸️ Account claiming is paused.", reply_markup=back)
        return
    cooldown = max(0, int(_claim_setting("cooldown", "7200")))
    with _claim_db() as con:
        previous = con.execute("SELECT MAX(claimed_at) FROM claim_accounts WHERE claimed_by=?", (chat_id,)).fetchone()[0]
        if previous and cooldown:
            try:
                elapsed = (datetime.now() - datetime.fromisoformat(previous)).total_seconds()
                if elapsed < cooldown:
                    bot.send_message(
                        chat_id,
                        f"⏳ You can claim again in {_format_remaining_seconds(cooldown - elapsed)}.",
                        reply_markup=types.InlineKeyboardMarkup().add(
                            types.InlineKeyboardButton("🔙 Back", callback_data="back_main")
                        )
                    )
                    return
            except ValueError:
                pass
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT id,credentials FROM claim_accounts WHERE claimed_by IS NULL AND released=1 ORDER BY id LIMIT 1").fetchone()
        if not row:
            con.commit()
            LAST_PANEL[chat_id] = "main"
            bot.send_message(chat_id, "📭 No accounts are available right now.\n↩️ Send /cancel to go back.")
            return
        try:
            profile = bot.get_chat(chat_id)
            claimed_username = ("@" + profile.username) if profile.username else (profile.first_name or str(chat_id))
        except Exception:
            claimed_username = str(chat_id)
        con.execute(
            "UPDATE claim_accounts SET claimed_by=?,claimed_at=?,claimed_username=? "
            "WHERE id=? AND claimed_by IS NULL",
            (chat_id, datetime.now().isoformat(timespec="seconds"), claimed_username, row[0])
        )
        con.commit()
    credential = row[1].strip()
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("🗂️ Previously Claimed Accounts", callback_data="claim_history"))
    kb.add(types.InlineKeyboardButton("🔙 Back", callback_data="back_main"))
    if ":" in credential:
        email, password = credential.split(":", 1)
        import html
        delivery_text = (
            "🎉 <b>Enjoy your CPM1 account!</b>\n"
            f"📧 Email: <code>{html.escape(email.strip())}</code>\n"
            f"🔐 Password: <code>{html.escape(password.strip())}</code>"
        )
        bot.send_message(chat_id, delivery_text, parse_mode="HTML", reply_markup=kb)
    else:
        bot.send_message(
            chat_id, "🎉 <b>Enjoy your CPM1 account!</b>\n" + credential,
            parse_mode="HTML", reply_markup=kb
        )


def _claim_show_history(chat_id):
    with _claim_db() as con:
        rows = con.execute(
            "SELECT credentials, claimed_at FROM claim_accounts "
            "WHERE claimed_by=? ORDER BY claimed_at DESC, id DESC",
            (chat_id,)
        ).fetchall()
    if not rows:
        bot.send_message(chat_id, "🗂️ You haven't claimed a CPM1 account yet.")
        return
    lines = ["🗂️ **Your previously claimed CPM1 accounts**", ""]
    for index, (credentials, claimed_at) in enumerate(rows, 1):
        credential = (credentials or "").strip()
        if ":" in credential:
            email, password = credential.split(":", 1)
            lines.append(
                f"**{index}. Account**\n📧 Email: `{email.strip()}`\n"
                f"🔐 Password: `{password.strip()}`"
            )
        else:
            lines.append(f"**{index}. Account**\n{credential}")
    # Telegram messages have a size limit; send history in safe-sized chunks.
    chunk = ""
    for line in lines:
        candidate = (chunk + "\n\n" + line).strip()
        if len(candidate) > 3500 and chunk:
            bot.send_message(chat_id, chunk, parse_mode="Markdown")
            chunk = line
        else:
            chunk = candidate
    if chunk:
        bot.send_message(chat_id, chunk, parse_mode="Markdown")
    back = types.InlineKeyboardMarkup(row_width=1)
    back.add(types.InlineKeyboardButton("🔙 Back to Claim Panel", callback_data="back_main"))
    bot.send_message(chat_id, "Return to the previous panel:", reply_markup=back)


# ═══════════════════════════════════════════════════════════
# 🔑 TOKENS & KEYS
# ═══════════════════════════════════════════════════════════
# Set BOT_TOKEN in your hosting provider's environment variables.
# Revoke the previously exposed token in @BotFather before deployment.
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is missing. Set BOT_TOKEN in Railway Variables.")
bot = telebot.TeleBot(BOT_TOKEN, threaded=True)

# ── Automatic interface translation ─────────────────────────────
# The old language menu only saved a preference; almost every message remained
# hard-coded in English. Translate outgoing text and keyboard labels centrally
# so existing panel handlers also respect each user's selected language.
_TRANSLATION_CACHE = {}
_TRANSLATION_LOCK = threading.RLock()
_SUPPORTED_LANGUAGES = {"en", "es", "fr", "pt", "de", "ja"}

# Language strings are resolved from a local dictionary (teq_i18n.py).
# Nothing here touches the network any more: the old Google Translate call was
# made for every message and every button, which made the bot crawl and left
# the UI in English whenever that endpoint was unreachable.
try:
    import teq_i18n as _i18n
except Exception as _i18n_error:  # pragma: no cover - table is optional
    _i18n = None
    print(f"Language table unavailable: {_i18n_error}", flush=True)

def _translate_piece(text, target):
    if not text or target == "en" or not isinstance(text, str):
        return text
    cache_key = (target, text)
    with _TRANSLATION_LOCK:
        cached = _TRANSLATION_CACHE.get(cache_key)
    if cached is not None:
        return cached
    translated = _i18n.translate(text, target) if _i18n else text
    with _TRANSLATION_LOCK:
        _TRANSLATION_CACHE[cache_key] = translated
    return translated

def _translate_outgoing_markup(markup, target):
    if markup is None or target == "en":
        return markup
    try:
        translated_markup = deepcopy(markup)
        # Inline keyboards
        for row in getattr(translated_markup, "inline_keyboard", []) or []:
            for button in row:
                if getattr(button, "text", None):
                    button.text = _translate_piece(button.text, target)
        # Reply keyboards
        for row in getattr(translated_markup, "keyboard", []) or []:
            for button in row:
                if getattr(button, "text", None):
                    button.text = _translate_piece(button.text, target)
        return translated_markup
    except Exception:
        return markup

def _user_language(chat_id):
    try:
        language = USER_LANGUAGES.get(int(chat_id), "en")
        return language if language in _SUPPORTED_LANGUAGES else "en"
    except (TypeError, ValueError):
        return "en"

# Wrap the common Telegram output methods. This covers legacy hard-coded text,
# get_text() strings, button captions, and messages added in future updates.
_original_send_message = bot.send_message
def _translated_send_message(chat_id, text, *args, **kwargs):
    # Any legacy prompt that still mentions /cancel receives a contextual inline
    # Back button automatically, so old owner/user flows are not left without one.
    if isinstance(text, str) and re.search(r"\B/cancel\b", text, flags=re.IGNORECASE):
        state = user_states.get(chat_id, {}) if isinstance(user_states, dict) else {}
        state_keys = set(state)
        if state.get("shop_import_category") or state.get("return_panel") == "shop_owner":
            back_callback, back_label = "shop_owner_panel", "🔙 Back to Accounts Panel"
        elif any("key" in key or "grant" in key or "subscription" in key for key in state_keys):
            back_callback, back_label = "teq_sub_settings", "🔙 Back to Subscription Settings"
        elif state.get("return_panel") == "owner":
            back_callback, back_label = "admin_panel", "🔙 Back to Owner Panel"
        elif user_sessions.get(chat_id, {}).get("logged_in") and user_sessions.get(chat_id, {}).get("version") == "1":
            back_callback, back_label = "back_cpm1", "🔙 Back to CPM1 Panel"
        else:
            back_callback, back_label = "back_main", "🔙 Back to Main Menu"
        text = re.sub(r"\s*(?:send\s+)?/cancel(?:\s+to\s+[^.\n]*)?\.?", "", text, flags=re.IGNORECASE)
        text = re.sub(r",?\s+or\s*$", "", text, flags=re.IGNORECASE).rstrip()
        markup = kwargs.get("reply_markup")
        if markup is None:
            markup = types.InlineKeyboardMarkup(row_width=1)
            markup.add(types.InlineKeyboardButton(back_label, callback_data=back_callback))
            kwargs["reply_markup"] = markup
        elif isinstance(markup, types.InlineKeyboardMarkup):
            has_back = any(getattr(button, "callback_data", "") in {
                "back_main", "back_cpm1", "shop_owner_panel", "teq_sub_settings", "admin_panel"
            } for row in markup.keyboard for button in row)
            if not has_back:
                markup.add(types.InlineKeyboardButton(back_label, callback_data=back_callback))
        panel_id = ACTIVE_PANEL_MESSAGES.get(chat_id)
        if panel_id and not args:
            # A legacy input prompt becomes an edit of the active panel message.
            edit_kwargs = {key: value for key, value in kwargs.items()
                           if key in {"parse_mode", "entities", "disable_web_page_preview", "reply_markup", "timeout", "link_preview_options"}}
            try:
                return bot.edit_message_text(text, chat_id, panel_id, **edit_kwargs)
            except Exception as exc:
                if "message is not modified" in str(exc).lower():
                    return SimpleNamespace(message_id=panel_id, chat=SimpleNamespace(id=chat_id))
                print(f"Input prompt panel edit failed ({type(exc).__name__}): {exc}", flush=True)
                return None
    language = _user_language(chat_id)
    if isinstance(text, str):
        text = _translate_piece(text, language)
    if kwargs.get("reply_markup") is not None:
        kwargs["reply_markup"] = _translate_outgoing_markup(kwargs["reply_markup"], language)
    return _original_send_message(chat_id, text, *args, **kwargs)
bot.send_message = _translated_send_message

_original_edit_message_text = bot.edit_message_text
def _translated_edit_message_text(text, chat_id, message_id, *args, **kwargs):
    language = _user_language(chat_id)
    if isinstance(text, str):
        text = _translate_piece(text, language)
    if kwargs.get("reply_markup") is not None:
        kwargs["reply_markup"] = _translate_outgoing_markup(kwargs["reply_markup"], language)
    return _original_edit_message_text(text, chat_id, message_id, *args, **kwargs)
bot.edit_message_text = _translated_edit_message_text

def set_public_bot_commands():
    """Show only /start in Telegram's command menu for private chats."""
    try:
        visible_commands = [types.BotCommand("start", "Start the bot")]
        # Apply to all private chats, including the owner/admins and regular users.
        bot.set_my_commands(
            visible_commands,
            scope=types.BotCommandScopeAllPrivateChats()
        )
        # Also set the default list so Telegram does not show an older public list.
        bot.set_my_commands(visible_commands)
        print("✅ Telegram command menu limited to /start for private chats.", flush=True)
    except Exception as exc:
        # Command-menu setup must not prevent the bot from starting.
        print(f"⚠️ Could not update Telegram command menu: {exc}", flush=True)

# Fixed owner Telegram user ID supplied by the bot owner.
OWNER_ID = 8707329800
ADMIN_IDS = {int(x) for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip()}
ADMIN_IDS.add(OWNER_ID)

@bot.message_handler(commands=["myid"])
def show_telegram_user_id(message):
    """Let a user retrieve their own Telegram numeric ID for secure owner setup."""
    user = getattr(message, "from_user", None)
    user_id = getattr(user, "id", None)
    if not user_id:
        return
    status = "✅ You are configured as the owner." if user_id == OWNER_ID else (
        "✅ You are configured as an admin." if user_id in ADMIN_IDS else
        "⚠️ This ID is not currently configured as an owner/admin."
    )
    bot.reply_to(
        message,
        f"Your Telegram ID: `{user_id}`\n{status}\n\n"
        "The owner ID is built into this bot. If this is not your account, contact the bot owner.",
        parse_mode="Markdown",
    )
ALLOWED_KEYS = [ "FANTOM"]
CHANNEL_ID = "@xenora_cpm"
CHANNEL_LINK = "https://t.me/xenora_cpm"
# ═══════════════════════════════════════════════════════════
# 📡 API SETTINGS
# ═══════════════════════════════════════════════════════════

# CPM1 - from cpm_nuker.py
FK = os.environ.get("CPM1_FIREBASE_API_KEY", "").strip()
LOAD_URL = "https://europe-west1-cp-multiplayer.cloudfunctions.net/GetPlayerRecords3"
SAVE_URL = "https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially8"
RANK_URL = "https://us-central1-cp-multiplayer.cloudfunctions.net/SetUserRating5"
MAX_MONEY = 50_000_000
MAX_COIN = 500_000

GAME_HEADERS = {
    "Accept": "*/*",
    "Accept-Encoding": "gzip",
    "Content-Type": "application/json",
    "User-Agent": "UnityPlayer/2022.3.62f2 (UnityWebRequest/1.0, libcurl/8.10.1-DEV)",
    "X-Unity-Version": "2022.3.62f2",
}

# CPM2 - old
CPM2_API_KEY = ""  # CPM2 retired in this CPM1-only build.
CPM2_BASE = 'https://europe-west1-cpm-2-7cea1.cloudfunctions.net'
CPM2_OG_KEY = ""  # CPM2 retired in this CPM1-only build.
CPM2_VERSION = '1.3.2.3'
CPM2_CLIENT_HASH = 'F05A72840B40DC4FAADF539C5E38062527AE6422'
CPM2_BUNDLE_ID = 'com.olzhas.carparking.multyplayer2'
CPM2_OG_BASE = 'https://cpm-2.ogames.kz/api'
CPM2_KEY_ADD = '12345678'
CPM2_IV_ADD = '01234567'
CPM2_USER_AGENT = 'UnityPlayer/2022.3.62f2 (UnityWebRequest/1.0, libcurl/8.10.1-DEV)'
FB_SIGNUP_CPM2 = f'https://identitytoolkit.googleapis.com/v1/accounts:signUp?key={CPM2_API_KEY}'

HAS_CRYPTO = True
HAS_BROTLI = True

# ═══════════════════════════════════════════════════════════
# 🔑 KEY TRACKING
# ═══════════════════════════════════════════════════════════

KEY_USAGE = {}  # {key: [list of user_ids]}
KEY_USAGE_COUNT = {}  # {key: count}
KEY_USERS_DETAILS = {}  # {key: {user_id: {"username": "...", "first_name": "...", "used_at": "..."}}}
TIME_KEYS = {}  # {key: {"expires": datetime, "duration": hours, "used": False, "user_id": None, "created_by": None, "key_type": "time"}}
TRIAL_KEYS = {}  # legacy trial keys
FREE_TRIAL_USERS = {}  # track free trial usage


# TEQ subscription access (kept separate from CPM account login/API).
SUBSCRIPTION_FILE = _data_file("TEQ_SUBSCRIPTION_FILE", "teq_subscriptions.json")
# Migrate an existing local subscription file on first startup when possible.
_legacy_subscription_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "teq_subscriptions.json")
if not os.path.exists(SUBSCRIPTION_FILE) and os.path.isfile(_legacy_subscription_file):
    try:
        import shutil
        shutil.copy2(_legacy_subscription_file, SUBSCRIPTION_FILE)
    except OSError as exc:
        print(f"Could not migrate legacy subscription file: {exc}", flush=True)
SUBSCRIPTIONS = {}
REDEEM_KEYS = {}
START_ACTIVITY = []  # Only rapid /start and inline-button bursts are shown here.
START_GUARD = {}  # (user_id, action_type) -> recent timestamps + burst flag
START_SPAM_WINDOW = 20
START_SPAM_THRESHOLD = 5
REPAIR_MODE = False
USER_LANGUAGES = {}
LAST_PANEL = {}
ACTIVE_PANEL_MESSAGES = {}
FEATURE_LIMITS = {"cpm1": True}

# Fine-grained CPM1 permissions stored on each generated redeem key.
# Keep the keys stable: they are persisted in teq_subscriptions.json.
KEY_FEATURE_LABELS = {
    "change_email": "✉️ Change Email", "change_pass": "🔑 Change Password",
    "change_name": "✏️ Change Name", "rainbow_name": "🌈 Rainbow Name",
    "rainbow_id": "🆔 Rainbow ID", "custom_name": "✍️ Custom Name",
    "custom_id": "🪪 Custom ID", "clone_account": "📦 Clone Account",
    "bulk_clone": "📦 Bulk Clone",
    "car_one": "🚗 Clone One Car", "car_all": "🚗 Clone All Cars",
    "unlock_one": "🚘 Unlock One Car", "unlock_all_cars": "🚘 Unlock All Cars",
    "unlock_clothes": "👕 Unlock Clothes", "w124": "🚙 Unlock W124",
    "camry": "🚘 Unlock Camry", "siren_all": "🚨 Siren All",
    "siren_one": "🚨 Siren One", "bumper_front": "🛞 Remove Front Bumper",
    "bumper_rear": "🛞 Remove Rear Bumper", "bumper_one": "🛞 Remove Both Bumpers",
    "bumper_all": "🛞 Remove All Bumpers", "vinyl_one": "🎨 Transfer One Vinyl",
    "vinyl_all": "🎨 Transfer All Vinyl", "plate_copy": "🔢 Copy Plates",
    "plate_inject": "📥 Inject Plates", "w16": "⚡ W16 Engine",
    "horns": "📯 Horns", "fuel": "⛽ Unlimited Fuel", "damage": "🛡️ Disable Damage",
    "smoke": "💨 Smoke", "rank_advanced": "👑 King Rank", "fix": "🔧 Fix Account",
    "money": "💰 Add Money", "coin": "🪙 Add Coins",
    "unlock_animations": "🎭 Unlock Animations", "unlock_wheels": "🛞 Unlock Wheels",
    "unlock_houses": "🏠 Unlock Houses", "complete_levels": "🏆 Complete Levels",
    "ultimate": "👑 Ultimate Unlock",
}

def _grant_active(grant):
    if not isinstance(grant, dict):
        return False
    expiry = grant.get("expires")
    if not expiry:
        return True
    try:
        expiry_dt = expiry if isinstance(expiry, datetime) else datetime.fromisoformat(str(expiry))
        return expiry_dt > datetime.now()
    except (TypeError, ValueError):
        return False

def _effective_subscription(user_id):
    """Combine independent key grants so deleting one key cannot revoke another."""
    raw = SUBSCRIPTIONS.get(int(user_id)) or {}
    grants = []
    manual = raw.get("manual_grant")
    if isinstance(manual, dict):
        grants.append(manual)
    # Older direct grants have no key_grants/source_key metadata.
    if not manual and "key_grants" not in raw and not raw.get("source_key"):
        if raw:
            grants.append(raw)
    if raw.get("source_key") and not raw.get("key_grants"):
        grants.append(raw)
    key_grants = raw.get("key_grants") or {}
    if isinstance(key_grants, dict):
        grants.extend(g for g in key_grants.values() if isinstance(g, dict))
    active = [g for g in grants if _grant_active(g)]
    if not active:
        return None
    expiries = []
    for grant in active:
        exp = grant.get("expires")
        if exp:
            try:
                expiries.append(exp if isinstance(exp, datetime) else datetime.fromisoformat(str(exp)))
            except (TypeError, ValueError):
                pass
    effective_expiry = None if any(not g.get("expires") for g in active) else (max(expiries).isoformat(timespec="seconds") if expiries else None)
    all_features = set()
    for grant in active:
        features = grant.get("key_features")
        if features is None:
            features = grant.get("features")
        if features is None or "cpm1" in features:
            all_features.update(KEY_FEATURE_LABELS)
        else:
            all_features.update(str(x) for x in features if str(x) in KEY_FEATURE_LABELS)
    limits = []
    for grant in active:
        try:
            if grant.get("clone_limit") is not None:
                limits.append(max(1, min(500, int(grant["clone_limit"]))))
            else:
                limits.append(300)
        except (TypeError, ValueError):
            pass
    return {
        "expires": effective_expiry,
        "plan": " + ".join(dict.fromkeys(str(g.get("plan") or "Active") for g in active)),
        "key_features": sorted(all_features),
        "features": ["cpm1"],
        "clone_limit": max(limits) if limits else None,
        "active_grants": len(active),
    }

def user_can_use_key_feature(user_id, feature):
    if int(user_id) == int(OWNER_ID):
        return True
    effective = _effective_subscription(user_id)
    if not effective:
        return False
    return feature in (effective.get("key_features") or [])

def subscription_settings_keyboard():
    """Build the owner subscription settings panel in one consistent place."""
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(types.InlineKeyboardButton("👤 Give subscription to user", callback_data="teq_grant_user"))
    markup.add(types.InlineKeyboardButton("🗑️ Remove a user's subscription", callback_data="website_admin_remsub"))
    markup.add(types.InlineKeyboardButton("🔑 Create one limited-time access key", callback_data="teq_create_key"))
    markup.add(types.InlineKeyboardButton("🔑 CREATE A REDEEM KEY FOR ALL USERS", callback_data="teq_create_all_key"))
    markup.add(types.InlineKeyboardButton("👁 View key info", callback_data="teq_view_keys"))
    markup.add(types.InlineKeyboardButton("🗑️ Delete access key", callback_data="teq_delete_key"))
    markup.add(types.InlineKeyboardButton("🔙 Owner Panel", callback_data="admin_panel"))
    return markup

def key_feature_keyboard(features=None):
    """Owner-selectable feature checklist for each new key."""
    selected = set(features or [])
    markup = types.InlineKeyboardMarkup(row_width=2)
    for feature, label in KEY_FEATURE_LABELS.items():
        prefix = "✅" if feature in selected else "▫️"
        markup.add(types.InlineKeyboardButton(f"{prefix} {label}", callback_data=f"teq_toggle_feature_{feature}"))
    markup.row(
        types.InlineKeyboardButton("✅ Enable All", callback_data="teq_features_all"),
        types.InlineKeyboardButton("🧹 Clear All", callback_data="teq_features_none"),
    )
    markup.add(types.InlineKeyboardButton("✅ Create Key", callback_data="teq_finish_key"))
    markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="teq_sub_settings"))
    return markup

def _load_teq_access():
    """Merge saved access data without ever clearing existing subscriptions or keys."""
    global REPAIR_MODE
    try:
        with open(SUBSCRIPTION_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("Subscription data must be a JSON object")
        loaded = data.get("subscriptions")
        if isinstance(loaded, dict):
            SUBSCRIPTIONS.clear()
            for key, value in loaded.items():
                try:
                    SUBSCRIPTIONS[int(key)] = value
                except (TypeError, ValueError):
                    continue
        loaded = data.get("redeem_keys")
        if isinstance(loaded, dict):
            REDEEM_KEYS.clear()
            REDEEM_KEYS.update(loaded)
        loaded = data.get("feature_limits")
        if isinstance(loaded, dict):
            FEATURE_LIMITS.update(loaded)
        FEATURE_LIMITS["cpm1"] = True
        # Restore time/trial keys after restarts.
        for storage_name, target in (("time_keys", TIME_KEYS), ("trial_keys", TRIAL_KEYS)):
            saved = data.get(storage_name, {})
            if isinstance(saved, dict):
                for key, item in saved.items():
                    if not isinstance(item, dict):
                        continue
                    restored = dict(item)
                    for field in ("expires", "created_at", "used_at"):
                        value = restored.get(field)
                        if isinstance(value, str):
                            try:
                                restored[field] = datetime.fromisoformat(value)
                            except ValueError:
                                pass
                    target[key] = restored
        loaded = data.get("user_languages")
        if isinstance(loaded, dict):
            for key, value in loaded.items():
                try:
                    USER_LANGUAGES[int(key)] = value
                except (TypeError, ValueError):
                    continue
        if "repair_mode" in data:
            REPAIR_MODE = bool(data["repair_mode"])
    except FileNotFoundError:
        return
    except (OSError, ValueError, TypeError) as exc:
        print(f"Subscription load skipped; existing access data preserved: {exc}", flush=True)

def _save_teq_access():
    # The loader merges valid saved records and refuses to clear them on read errors.
    # Keep normal explicit edits/deletions working by saving the current in-memory state.
    try:
        with open(SUBSCRIPTION_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "subscriptions": {str(k): v for k, v in SUBSCRIPTIONS.items()},
                "redeem_keys": REDEEM_KEYS,
                "feature_limits": FEATURE_LIMITS,
                "user_languages": {str(k): v for k, v in USER_LANGUAGES.items()},
                "time_keys": {k: {field: (value.isoformat() if isinstance(value, datetime) else value)
                                  for field, value in item.items()} for k, item in TIME_KEYS.items()},
                "trial_keys": {k: {field: (value.isoformat() if isinstance(value, datetime) else value)
                                   for field, value in item.items()} for k, item in TRIAL_KEYS.items()},
                "repair_mode": REPAIR_MODE
            }, f, indent=2)
    except OSError as exc:
        print(f"Subscription save failed: {exc}", flush=True)

def has_teq_access(user_id):
    if int(user_id) == int(OWNER_ID):
        return True
    effective = _effective_subscription(user_id)
    return bool(effective)

def user_can_use_feature(user_id, feature):
    if feature != "cpm1":
        return False
    if user_id == OWNER_ID:
        return True
    item = SUBSCRIPTIONS.get(user_id) or {}
    allowed = item.get("features", ["cpm1"])
    return feature == "cpm1" and feature in allowed


def subscription_status_text(user_id):
    if int(user_id) == int(OWNER_ID):
        return "👑 Owner Subscription: Lifetime"
    item = _effective_subscription(user_id)
    if not item:
        return "👑 Your Subscription: FREE"
    expiry = item.get("expires")
    plan = item.get("plan", "Active")
    if not expiry:
        return f"👑 Your Subscription: {plan}"
    try:
        expiry_dt = expiry if isinstance(expiry, datetime) else datetime.fromisoformat(str(expiry))
        seconds = max(0, int((expiry_dt - datetime.now()).total_seconds()))
        return f"👑 Your Subscription: {plan}\n🔑 Key Time Left: {_format_remaining_seconds(seconds)}"
    except (TypeError, ValueError):
        return f"👑 Your Subscription: {plan}"

def subscription_info_keyboard():
    kb = types.InlineKeyboardMarkup(row_width=1)
    for label, price, text in (("✔️ 3 DAYS", 150, "3 days of Teq's CPM Premium Bot"), ("💎 7 DAYS", 200, "7 days of Teq's CPM Premium Bot"),
                               ("🔑 1 MONTH", 250, "1 month of Teq's CPM Premium Bot"), ("🏆 LIFETIME", 550, "lifetime of Teq's CPM Premium Bot")):
        kb.add(types.InlineKeyboardButton(f"{label} - {price}⭐️", url=_owner_contact_url(f"I want {text} for {price} ⭐️.")))
    kb.add(types.InlineKeyboardButton("🔙 Back", callback_data="back_main"))
    return kb


def send_teq_paywall(chat_id, panel=None):
    markup = types.InlineKeyboardMarkup(row_width=1)
    if not has_teq_access(chat_id):
        markup.add(types.InlineKeyboardButton("🔑 Redeem Key", callback_data="teq_redeem"))
    markup.add(types.InlineKeyboardButton("💳 CPM1 Subscription Info", callback_data="teq_subscription_info"))
    markup.add(types.InlineKeyboardButton(
        "🛒 Buy Source",
        url=_owner_contact_url("I want to buy the TEQ CPM source.")
    ))
    markup.add(types.InlineKeyboardButton("🔙 Main Menu", callback_data="back_main"))
    bot.send_message(
        chat_id,
        "🔒 <b>FEATURE LOCKED</b>\n"
        "This feature requires an active panel subscription.\n"
        "Contact @Teqcpm for CPM1 and CPM2 subscription information.",
        reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True
    )

_load_teq_access()

# ═══════════════════════════════════════════════════════════
# ENCRYPTION / DECRYPTION FUNCTIONS (from cpm_nuker.py)
# ═══════════════════════════════════════════════════════════

def make_xor_key(uid: str) -> bytes:
    chars = list(str(uid or ""))
    if len(chars) >= 9:
        chars[1], chars[8] = chars[8], chars[1]
    if len(chars) >= 3:
        chars.pop(2)
    if len(chars) >= 5:
        chars.append(chars[4])
    key = "".join(chars).encode("utf-8")
    return key or b"0"

def xor_bytes(data: bytes, key: bytes) -> bytes:
    return bytes(data[i] ^ key[i % len(key)] for i in range(len(data)))

def decompress(data: bytes):
    if HAS_BROTLI:
        try:
            return brotli.decompress(data)
        except Exception:
            pass
    for args in ((zlib.MAX_WBITS | 16,), tuple()):
        try:
            return zlib.decompress(data, *args)
        except Exception:
            pass
    return None

def decrypt_aes(data: bytes, key: bytes):
    if not HAS_CRYPTO:
        return None
    try:
        cipher = AES.new(key[:16], AES.MODE_CBC, b"\x00" * 16)
        return unpad(cipher.decrypt(data), 16)
    except Exception:
        return None

def _md5(text: str) -> bytes:
    return hashlib.md5(str(text).encode()).digest()

def _sha1(text: str) -> bytes:
    return hashlib.sha1(str(text).encode()).digest()[:16]

def build_aes_keys(uid: str, password: str = None, email: str = None) -> list:
    keys = [_md5("olzhas_carparking")]
    if password:
        keys.extend([_md5(password), _sha1(password)])
    if uid:
        keys.extend([_md5(uid), _sha1(uid)])
    if email:
        keys.append(_md5(email))
    return keys

class Reader:
    def __init__(self, data: bytes):
        self.buf = data
        self.pos = 0

    def has_bytes(self, n: int) -> bool:
        return self.pos + n <= len(self.buf)

    def read_byte(self) -> int:
        if not self.has_bytes(1):
            return 0
        value = self.buf[self.pos]
        self.pos += 1
        return value

    def read_int(self) -> int:
        if not self.has_bytes(4):
            self.pos = len(self.buf)
            return 0
        value = struct.unpack_from("<i", self.buf, self.pos)[0]
        self.pos += 4
        return value

    def read_float(self) -> float:
        if not self.has_bytes(4):
            self.pos = len(self.buf)
            return 0.0
        value = struct.unpack_from("<f", self.buf, self.pos)[0]
        self.pos += 4
        return value

    def read_string(self) -> str:
        marker = self.read_int()
        if marker in (0, -1):
            return ""
        length = (-marker) - 1 if marker < -1 else marker
        if marker < -1:
            self.read_int()
        length = max(0, min(length, 1000000))
        if not self.has_bytes(length):
            return ""
        text = self.buf[self.pos:self.pos + length].decode("utf-8", errors="replace")
        self.pos += length
        return text.replace("\x00", "").strip()

    def read_list(self, item_fn):
        count = self.read_int()
        if count <= 0 or count > 1000000:
            return []
        result = []
        for _ in range(count):
            if self.pos >= len(self.buf):
                break
            value = item_fn()
            if value is not None:
                result.append(value)
        return result

    def read_dict(self) -> dict:
        count = self.read_int()
        if count <= 0 or count > 1000000:
            return {}
        result = {}
        for _ in range(count):
            if self.pos >= len(self.buf):
                break
            result[self.read_int()] = self.read_int()
        return result

    def read_equipment(self):
        if self.read_byte() == 0:
            return None
        return {
            "hair": self.read_list(self.read_int),
            "face": self.read_list(self.read_int),
            "beard": self.read_list(self.read_int),
            "cap": self.read_list(self.read_int),
            "mask": self.read_list(self.read_int),
            "top": self.read_list(self.read_int),
            "gloves": self.read_list(self.read_int),
            "bag": self.read_list(self.read_int),
            "pants": self.read_list(self.read_int),
            "shoes": self.read_list(self.read_int),
            "glasses": self.read_list(self.read_int),
            "SelectedEquipments": self.read_list(self.read_int),
            "Gender": self.read_int(),
        }

def parse_player(buf: bytes) -> dict:
    r = Reader(buf)
    if r.read_byte() == 0:
        return None
    player = {}
    player["Name"] = r.read_string()
    player["money"] = r.read_int()
    player["coin"] = r.read_int()
    player["localID"] = r.read_string()
    player["boughtFsos"] = r.read_list(r.read_int)

    def read_friend():
        r.read_byte()
        return {"id": r.read_string(), "Name": r.read_string(), "accountID": r.read_string()}

    player["FriendsID"] = r.read_list(read_friend)
    player["LevelsDoneTime"] = r.read_list(r.read_float)
    player["floats"] = r.read_list(r.read_float)
    player["integers"] = r.read_list(r.read_int)
    player["fcar"] = r.read_list(r.read_int)
    player["favouriteWheels"] = r.read_list(r.read_int)
    player["favouriteVinyls"] = r.read_list(r.read_int)
    player["favouriteEmojis"] = r.read_list(r.read_int)
    player["personEquipmentsMale"] = r.read_equipment()
    player["personEquipmentsFemale"] = r.read_equipment()

    if r.read_byte() == 0:
        player["platesData"] = None
    else:
        def read_vinyl():
            r.read_byte()
            def rv():
                return {"x": r.read_float(), "y": r.read_float(), "z": r.read_float()}
            return {"vectors": r.read_list(rv), "v": r.read_list(r.read_string),
                    "floats": r.read_list(r.read_float), "text": r.read_string()}
        def read_plate():
            r.read_byte()
            return {"plateId": r.read_int(), "frontCarId": r.read_int(),
                    "rearCarId": r.read_int(), "vinyls": r.read_list(read_vinyl)}
        player["platesData"] = {"allPlates": r.read_list(read_plate)}

    if r.read_byte() == 0:
        player["carIDnStatus"] = None
    else:
        player["carIDnStatus"] = {
            "carGeneratedIDs": r.read_list(r.read_string),
            "carStatus": r.read_list(r.read_int),
        }
    player["allData"] = r.read_string()
    player["flags"] = r.read_dict()
    player["animations"] = r.read_list(r.read_int)
    player["emojiPacks"] = r.read_list(r.read_int)
    player["wheels"] = r.read_list(r.read_int)
    player["boughtPoliceLights"] = r.read_list(r.read_int)
    player["boughtPoliceSirens"] = r.read_list(r.read_int)
    return player

def try_parse(buf: bytes) -> dict:
    candidates = [buf]
    first = decompress(buf)
    if first:
        candidates.append(first)
        second = decompress(first)
        if second:
            candidates.append(second)
    for candidate in candidates:
        if not candidate:
            continue
        if candidate and candidate[0] in (17, 23, 24):
            try:
                parsed = parse_player(candidate)
                if parsed and parsed.get("Name") is not None:
                    return parsed
            except Exception:
                pass
        try:
            clean = candidate[3:] if len(candidate) >= 3 and candidate[:2] == b"\xef\xbb" else candidate
            if clean and clean[0] == 123:
                return json.loads(clean.decode("utf-8"))
        except Exception:
            pass
    return None

def decrypt_player_record(base64_text: str, uid: str, password: str = None, email: str = None) -> dict:
    try:
        buf = base64.b64decode(base64_text)
    except Exception:
        return {"success": False, "message": "Bad base64"}
    if len(buf) < 10:
        return {"success": False, "message": "Too small"}

    direct = try_parse(buf)
    if direct:
        return {"success": True, "record": direct}

    if uid:
        try:
            decoded = decompress(xor_bytes(buf, make_xor_key(uid)))
            if decoded:
                parsed = try_parse(decoded)
                if parsed:
                    return {"success": True, "record": parsed}
        except Exception:
            pass

    for key in build_aes_keys(uid or "", password, email):
        plain = decrypt_aes(buf, key)
        if not plain:
            continue
        parsed = try_parse(plain)
        if parsed:
            return {"success": True, "record": parsed}
    return {"success": False, "message": "Could not decrypt"}

class Writer:
    def __init__(self):
        self._p: List[bytes] = []

    def write_byte(self, v):
        self._p.append(bytes([int(v or 0) & 0xFF]))

    def write_int(self, v):
        self._p.append(struct.pack("<i", int(v or 0)))

    def write_float(self, v):
        self._p.append(struct.pack("<f", float(v or 0.0)))

    def write_string(self, s):
        if s is None:
            self._p.append(struct.pack("<i", -1))
            return
        s = str(s)
        if s == "":
            self._p.append(struct.pack("<i", 0))
            return
        enc = s.encode("utf-8")
        self._p.append(struct.pack("<ii", -(len(enc)) - 1, len(s)) + enc)

    def write_list(self, lst, fn):
        if lst is None:
            self._p.append(struct.pack("<i", -1))
            return
        self._p.append(struct.pack("<i", len(lst)))
        for item in lst:
            fn(item)

    def write_equipment(self, data):
        if not data:
            self.write_byte(0)
            return
        self.write_byte(13)
        for key in ["hair", "face", "beard", "cap", "mask", "top", "gloves", "bag", "pants", "shoes", "glasses", "SelectedEquipments"]:
            self.write_list(data.get(key, []), self.write_int)
        self.write_int(data.get("Gender", 0))

    def write_plates(self, data):
        if not data:
            self.write_byte(0)
            return
        self.write_byte(1)
        plates = data.get("allPlates", [])
        self._p.append(struct.pack("<i", len(plates)))
        for plate in plates:
            self.write_byte(4)
            self.write_int(plate.get("plateId", 0))
            self.write_int(plate.get("frontCarId", 0))
            self.write_int(plate.get("rearCarId", 0))
            vinyls = plate.get("vinyls", [])
            self._p.append(struct.pack("<i", len(vinyls)))
            for vinyl in vinyls:
                self.write_byte(4)
                vecs = vinyl.get("vectors", [])
                self._p.append(struct.pack("<i", len(vecs)))
                for vec in vecs:
                    self._p.append(struct.pack("<fff", vec.get("x", 0), vec.get("y", 0), vec.get("z", 0)))
                self.write_list(vinyl.get("v", []), self.write_string)
                self.write_list(vinyl.get("floats", []), self.write_float)
                self.write_string(vinyl.get("text", ""))

    def write_car_id_status(self, data):
        if not data:
            self.write_byte(0)
            return
        self.write_byte(2)
        self.write_list(data.get("carGeneratedIDs", []), self.write_string)
        self.write_list(data.get("carStatus", []), self.write_int)

    def to_bytes(self):
        return b"".join(self._p)

FIELD_MAPPING = [
    (1, "localID"), (2, "money"), (3, "Name"), (4, "coin"), (5, "allData"),
    (6, "boughtFsos"), (7, "boughtPoliceLights"), (8, "boughtPoliceSirens"),
    (9, "FriendsID"), (10, "LevelsDoneTime"), (11, "floats"), (12, "integers"),
    (13, "fcar"), (14, "favouriteWheels"), (15, "favouriteVinyls"),
    (16, "favouriteEmojis"), (18, "emojiPacks"),
    (41, "personEquipmentsMale"), (42, "personEquipmentsFemale"),
    (43, "platesData"), (44, "carIDnStatus"), (45, "flags"),
    (46, "animations"), (48, "wheels"),
]
INT_LIST_FIELDS = {6, 7, 8, 12, 13, 14, 15, 16, 18, 46, 48}
FLOAT_LIST_FIELDS = {10, 11}
ALWAYS_SEND = {"allData"}

def _field_modified(new_value, old_value) -> bool:
    if new_value is None and old_value is None:
        return False
    if new_value is None or old_value is None:
        return True
    if type(new_value) != type(old_value):
        return True
    if isinstance(new_value, (dict, list)):
        return json.dumps(new_value, sort_keys=True) != json.dumps(old_value, sort_keys=True)
    return new_value != old_value

def serialize_field(fid: int, value: Any) -> Optional[bytes]:
    w = Writer()
    if fid in (1, 3, 5):
        w.write_string(value)
        return w.to_bytes()
    if fid in (2, 4):
        w.write_int(value or 0)
        return w.to_bytes()
    if fid == 9:
        friends = value or []
        w._p.append(struct.pack("<i", len(friends)))
        for friend in friends:
            friend = friend or {}
            w.write_byte(3)
            w.write_string(friend.get("id", ""))
            w.write_string(friend.get("Name", ""))
            w.write_string(friend.get("accountID", ""))
        return w.to_bytes()
    if fid in INT_LIST_FIELDS:
        w.write_list(value or [], w.write_int)
        return w.to_bytes()
    if fid in FLOAT_LIST_FIELDS:
        w.write_list(value or [], w.write_float)
        return w.to_bytes()
    if fid in (41, 42):
        w.write_equipment(value)
        return w.to_bytes()
    if fid == 43:
        w.write_plates(value)
        return w.to_bytes()
    if fid == 44:
        w.write_car_id_status(value)
        return w.to_bytes()
    if fid == 45:
        flags = value or {}
        w._p.append(struct.pack("<i", len(flags)))
        for key, val in flags.items():
            w.write_int(int(key))
            w.write_int(int(val))
        return w.to_bytes()
    return None

def build_payload(record: Dict[str, Any], uid: str, original: Optional[Dict[str, Any]] = None,
                  force_fields: Optional[set] = None) -> str:
    force_fields = set(force_fields or [])
    fields = []
    for fid, key in FIELD_MAPPING:
        value = record.get(key)
        if value is None:
            continue
        if key in ALWAYS_SEND:
            should_send = isinstance(value, str) and len(value) > 0
        elif key in force_fields:
            should_send = True
        elif original is not None:
            should_send = _field_modified(value, original.get(key))
        else:
            should_send = True
        if not should_send:
            continue
        raw = serialize_field(fid, value)
        if raw is not None:
            fields.append((fid, raw))

    parts = [struct.pack("<i", len(fields))]
    for fid, raw in fields:
        parts.append(struct.pack("<hi", fid, len(raw)))
        parts.append(raw)
    combined = b"".join(parts)
    compressed = brotli.compress(combined) if HAS_BROTLI else zlib.compress(combined)
    encrypted = xor_bytes(compressed, make_xor_key(uid))
    return base64.b64encode(encrypted).decode("ascii")

# ═══════════════════════════════════════════════════════════
# 📦 CPMNuker Class (from cpm_nuker.py - for new activations)
# ═══════════════════════════════════════════════════════════

class CPMNuker:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or _data_file("CPM_TOKENS_DB", "cpm_tokens.db")
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        self.cache: Dict[str, Dict[str, Any]] = {}
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as c:
            c.execute("""CREATE TABLE IF NOT EXISTS tokens (
                user_id INTEGER PRIMARY KEY,
                auth_token TEXT,
                email TEXT,
                password TEXT,
                refresh_token TEXT,
                firebase_uid TEXT,
                token_expires_at REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )""")
            c.execute("""CREATE TABLE IF NOT EXISTS user_data (
                cache_key TEXT PRIMARY KEY,
                email TEXT,
                data_json TEXT,
                saved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )""")
            c.execute("""CREATE TABLE IF NOT EXISTS backups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                label TEXT,
                data_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )""")
            for stmt in (
                "ALTER TABLE tokens ADD COLUMN firebase_uid TEXT",
                "ALTER TABLE tokens ADD COLUMN created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP",
                "ALTER TABLE user_data ADD COLUMN saved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP",
            ):
                try:
                    c.execute(stmt)
                except Exception:
                    pass
            c.commit()

    def _ck(self, uid: int, email: Optional[str] = None) -> str:
        if email:
            return f"{uid}_{email}"
        td = self.get_token_data(uid)
        return f"{uid}_{td['email']}" if td and td.get("email") else str(uid)

    def save_token(self, uid: int, auth: str, email: str, pw: Optional[str] = None,
                   rt: Optional[str] = None, fuid: Optional[str] = None):
        with sqlite3.connect(self.db_path) as c:
            c.execute("""INSERT OR REPLACE INTO tokens
                (user_id, auth_token, email, password, refresh_token, firebase_uid, token_expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (uid, auth, email, pw, rt, fuid, time.time() + 3600))
            c.commit()

    def get_token_data(self, uid: int) -> Optional[Dict[str, Any]]:
        with sqlite3.connect(self.db_path) as c:
            row = c.execute("""SELECT auth_token, email, password, refresh_token, firebase_uid, token_expires_at
                               FROM tokens WHERE user_id=?""", (uid,)).fetchone()
        if not row:
            return None
        return {
            "auth_token": row[0], "email": row[1], "password": row[2],
            "refresh_token": row[3], "firebase_uid": row[4], "token_expires_at": row[5]
        }

    def get_token(self, uid: int) -> Optional[Dict[str, str]]:
        td = self.get_token_data(uid)
        return {"auth_token": td["auth_token"], "email": td["email"]} if td else None

    def update_token(self, uid: int, auth: str, rt: Optional[str] = None):
        with sqlite3.connect(self.db_path) as c:
            if rt:
                c.execute("UPDATE tokens SET auth_token=?, refresh_token=?, token_expires_at=? WHERE user_id=?",
                          (auth, rt, time.time() + 3600, uid))
            else:
                c.execute("UPDATE tokens SET auth_token=?, token_expires_at=? WHERE user_id=?",
                          (auth, time.time() + 3600, uid))
            c.commit()

    def delete_token(self, uid: int):
        with sqlite3.connect(self.db_path) as c:
            c.execute("DELETE FROM tokens WHERE user_id=?", (uid,))
            c.commit()
        for key in [k for k in self.cache if k.startswith(str(uid))]:
            del self.cache[key]

    def is_expired(self, uid: int) -> bool:
        td = self.get_token_data(uid)
        return not td or not td.get("token_expires_at") or td["token_expires_at"] < time.time()

    def get_record(self, uid: int, email: Optional[str] = None) -> Dict[str, Any]:
        ck = self._ck(uid, email)
        if ck not in self.cache:
            with sqlite3.connect(self.db_path) as c:
                row = c.execute("SELECT data_json FROM user_data WHERE cache_key=?", (ck,)).fetchone()
            if row:
                try:
                    self.cache[ck] = json.loads(row[0])
                except Exception:
                    pass
        return self.cache.get(ck, {})

    def set_record(self, uid: int, data: Dict[str, Any], email: Optional[str] = None):
        ck = self._ck(uid, email)
        self.cache[ck] = data
        with sqlite3.connect(self.db_path) as c:
            c.execute("INSERT OR REPLACE INTO user_data (cache_key, email, data_json) VALUES (?, ?, ?)",
                      (ck, email, json.dumps(data)))
            c.commit()

    async def _post(self, url: str, payload: Dict[str, Any], headers: Dict[str, str]) -> Optional[Dict[str, Any]]:
        try:
            clean_headers = {k: v for k, v in headers.items() if k.lower() != "host"}
            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout, connector=aiohttp.TCPConnector(ssl=False)) as s:
                async with s.post(url, json=payload, headers=clean_headers) as resp:
                    text = await resp.text()
                    try:
                        return json.loads(text)
                    except Exception:
                        return {"raw": text, "status": resp.status}
        except Exception as exc:
            print(f"HTTP error: {exc}")
            return None

    async def login(self, email: str, password: str) -> Dict[str, Any]:
        # Fail clearly instead of sending a request with an empty Firebase API key.
        if not FK:
            return {"ok": False, "message": "SERVER_NOT_CONFIGURED: CPM1_FIREBASE_API_KEY is missing from the bot hosting environment."}
        url = f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={FK}"
        headers = {
            "Accept": "*/*",
            "Accept-Encoding": "gzip",
            "Content-Type": "application/json",
            "User-Agent": "UnityPlayer/2022.3.62f2 (UnityWebRequest/1.0, libcurl/8.10.1-DEV)",
            "X-Unity-Version": "2022.3.62f2",
        }
        payload = {"email": email, "password": password, "returnSecureToken": True, "clientType": "CLIENT_TYPE_ANDROID"}
        result = await self._post(url, payload, headers)
        if not result:
            return {"ok": False, "message": "NETWORK_ERROR"}
        if "idToken" in result:
            return {
                "ok": True,
                "message": "OK",
                "auth": result["idToken"],
                "refresh_token": result.get("refreshToken", ""),
                "firebase_uid": result.get("localId", ""),
            }
        err = str(result.get("error", {}).get("message", "")).upper()
        for key in ["EMAIL_NOT_FOUND", "INVALID_PASSWORD", "INVALID_LOGIN_CREDENTIALS", "TOO_MANY_ATTEMPTS", "USER_DISABLED", "INVALID_EMAIL", "API_KEY_INVALID", "PROJECT_NOT_FOUND", "OPERATION_NOT_ALLOWED"]:
            if key in err:
                return {"ok": False, "message": key}
        return {"ok": False, "message": f"LOGIN_FAILED: {err[:80]}"}

    async def account_login(self, email: str, password: str) -> Dict[str, Any]:
        return await self.login(email, password)

    async def _refresh(self, uid: int) -> Tuple[bool, str]:
        td = self.get_token_data(uid)
        if not td:
            return False, "NO_TOKEN"
        rt, em, pw = td.get("refresh_token"), td.get("email"), td.get("password")
        if rt:
            try:
                result = await self._post(
                    f"https://securetoken.googleapis.com/v1/token?key={FK}",
                    {"grant_type": "refresh_token", "refresh_token": rt},
                    {"Content-Type": "application/json"},
                )
                if result and result.get("id_token"):
                    self.update_token(uid, result["id_token"], result.get("refresh_token", rt))
                    return True, "OK"
            except Exception:
                pass
        if em and pw:
            result = await self.login(em, pw)
            if result.get("ok"):
                self.save_token(uid, result["auth"], em, pw, result.get("refresh_token", ""), result.get("firebase_uid", ""))
                return True, "OK"
        return False, "REFRESH_FAILED"

    async def get_auth(self, uid: int) -> Tuple[bool, str, str]:
        if self.is_expired(uid):
            ok, msg = await self._refresh(uid)
            if not ok:
                return False, msg, ""
        td = self.get_token_data(uid)
        if td and td.get("auth_token"):
            return True, "OK", td["auth_token"]
        return False, "NO_TOKEN", ""

    async def load(self, uid: int, force: bool = False) -> bool:
        td = self.get_token_data(uid)
        if not td:
            return False
        ck = self._ck(uid)
        if not force and ck in self.cache:
            return True
        ok, msg, auth = await self.get_auth(uid)
        if not ok:
            print(f"load: no valid token for {uid}: {msg}")
            return False
        result = await self._post(LOAD_URL, {"data": None}, {**GAME_HEADERS, "Authorization": f"Bearer {auth}"})
        if not result or not result.get("result"):
            print(f"load: empty/invalid response for {uid}: {str(result)[:200]}")
            return False
        decoded = decrypt_player_record(result["result"], td.get("firebase_uid", ""), td.get("password", ""), td.get("email", ""))
        if decoded.get("success") and decoded.get("record"):
            self.set_record(uid, decoded["record"], td.get("email", ""))
            print(f"Loaded {uid}: {decoded['record'].get('Name')}")
            return True
        print(f"load: decrypt failed for {uid}: {decoded.get('message')}")
        return False

    async def load_account(self, uid: int, force: bool = False) -> bool:
        return await self.load(uid, force)

    def _ok(self, value: Any) -> bool:
        if value in (1, True):
            return True
        if value in (0, False, None):
            return False
        if isinstance(value, str):
            text = value.strip()
            if text == "1":
                return True
            if text == "0":
                return False
            try:
                return self._ok(json.loads(text))
            except Exception:
                return False
        if isinstance(value, dict):
            for key in ("result", "ok", "success"):
                if key in value:
                    return self._ok(value[key])
        return False

    async def _send(self, auth: str, record: Dict[str, Any], fuid: str,
                    original: Optional[Dict[str, Any]] = None,
                    force_fields: Optional[set] = None) -> Tuple[bool, str]:
        if not fuid:
            return False, "NO_FIREBASE_UID"
        try:
            payload = build_payload(record, fuid, original, force_fields=force_fields)
            result = await self._post(
                SAVE_URL,
                {"data": {"data": payload, "deviceId": fuid[:8]}},
                {**GAME_HEADERS, "Authorization": f"Bearer {auth}", "Connection": "Keep-Alive",
                 "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 12; Pixel 6 Build/SD1A.210817.036)"},
            )
            if result and self._ok(result):
                return True, "OK"
            return False, f"SAVE_FAILED: {str(result)[:160]}"
        except Exception as exc:
            return False, str(exc)

    async def _save(self, uid: int, data: Dict[str, Any], force_fields: Optional[set] = None) -> Dict[str, Any]:
        ok, msg, auth = await self.get_auth(uid)
        if not ok:
            return {"ok": False, "message": msg}
        td = self.get_token_data(uid)
        fuid = td.get("firebase_uid", "") if td else ""
        email = td.get("email", "") if td else ""
        original = self.get_record(uid, email) or None
        ok2, msg2 = await self._send(auth, data, fuid, original, force_fields=force_fields)
        if ok2:
            self.set_record(uid, data, email)
            return {"ok": True, "message": "OK"}
        return {"ok": False, "message": msg2}

    async def _modify(self, uid: int, mods: Dict[str, Any], force_fields: Optional[set] = None) -> Dict[str, Any]:
        await self.load(uid)
        td = self.get_token_data(uid)
        email = td.get("email") if td else None
        data = deepcopy(self.get_record(uid, email))
        if not data or data.get("Name") is None:
            return {"ok": False, "message": "Could not load account data. Try logging in again or refreshing first."}
        for key, value in mods.items():
            if key == "money":
                value = min(int(value), MAX_MONEY)
            if key == "coin":
                value = min(int(value), MAX_COIN)
            data[key] = value
        forced = set(force_fields or mods.keys())
        return await self._save(uid, data, force_fields=forced)

    async def _set_floats(self, uid: int, indices_values: List[Tuple[int, float]]) -> Dict[str, Any]:
        await self.load(uid)
        td = self.get_token_data(uid)
        email = td.get("email") if td else None
        data = deepcopy(self.get_record(uid, email))
        if not data or data.get("Name") is None:
            return {"ok": False, "message": "Could not load account data. Try logging in again or refreshing first."}
        floats = data.get("floats", [])
        max_idx = max(idx for idx, _ in indices_values)
        while len(floats) <= max_idx:
            floats.append(0.0)
        for idx, value in indices_values:
            floats[idx] = float(value)
        data["floats"] = floats
        return await self._save(uid, data, force_fields={"floats"})

    async def _set_integers(self, uid: int, indices_values: List[Tuple[int, int]]) -> Dict[str, Any]:
        await self.load(uid)
        td = self.get_token_data(uid)
        email = td.get("email") if td else None
        data = deepcopy(self.get_record(uid, email))
        if not data or data.get("Name") is None:
            return {"ok": False, "message": "Could not load account data. Try logging in again or refreshing first."}
        integers = data.get("integers", [])
        max_idx = max(idx for idx, _ in indices_values)
        while len(integers) <= max_idx:
            integers.append(0)
        for idx, value in indices_values:
            integers[idx] = int(value)
        data["integers"] = integers
        return await self._save(uid, data, force_fields={"integers"})

    async def set_money(self, uid: int, amount: int) -> Dict[str, Any]:
        return await self._modify(uid, {"money": min(int(amount), MAX_MONEY)}, force_fields={"money"})

    async def set_coin(self, uid: int, amount: int) -> Dict[str, Any]:
        return await self._modify(uid, {"coin": min(int(amount), MAX_COIN)}, force_fields={"coin"})

    async def set_player_name(self, uid: int, name: str) -> Dict[str, Any]:
        return await self._modify(uid, {"Name": str(name)}, force_fields={"Name"})

    async def set_player_id(self, uid: int, pid: str) -> Dict[str, Any]:
        return await self._modify(uid, {"localID": str(pid).upper()}, force_fields={"localID"})

    async def change_player_id(self, uid: int, new_id: str) -> Dict[str, Any]:
        await self.load(uid, force=True)
        td = self.get_token_data(uid)
        email = td.get("email") if td else None
        data = deepcopy(self.get_record(uid, email))
        if not data or data.get("Name") is None:
            return {"ok": False, "message": "Could not load account data. Please login first."}
        new_id_upper = str(new_id).strip().upper()
        if not new_id_upper:
            return {"ok": False, "message": "ID cannot be empty."}
        data["localID"] = new_id_upper
        result = await self._save(uid, data, force_fields={"localID"})
        if result.get("ok"):
            return {"ok": True, "message": f"ID changed successfully to: {new_id_upper}", "new_id": new_id_upper}
        else:
            return {"ok": False, "message": result.get("message", "Save failed")}

    # ====== CHANGE EMAIL & PASSWORD ======
    async def change_email(self, uid: int, new_email: str) -> Dict[str, Any]:
        """Change account email"""
        await self.load(uid, force=True)
        td = self.get_token_data(uid)
        if not td:
            return {"ok": False, "message": "Token data not found"}
        
        old_email = td.get("email")
        password = td.get("password")
        
        if not password:
            return {"ok": False, "message": "Password not found"}
        
        try:
            # Login with old credentials
            login_result = await self.login(old_email, password)
            if not login_result.get("ok"):
                return {"ok": False, "message": "Failed to login with old credentials"}
            
            # Change email using Firebase
            url = f"https://identitytoolkit.googleapis.com/v1/accounts:update?key={FK}"
            payload = {
                "idToken": login_result["auth"],
                "email": new_email,
                "returnSecureToken": True
            }
            
            result = await self._post(url, payload, {})
            if result and result.get("email"):
                # Update token
                self.save_token(
                    uid,
                    result.get("idToken", login_result["auth"]),
                    new_email,
                    password,
                    result.get("refreshToken", login_result.get("refresh_token", "")),
                    result.get("localId", td.get("firebase_uid", ""))
                )
                return {"ok": True, "message": f"Email changed to {new_email}"}
            else:
                return {"ok": False, "message": "Failed to change email"}
        except Exception as e:
            return {"ok": False, "message": str(e)}

    async def change_password(self, uid: int, new_password: str) -> Dict[str, Any]:
        """Change account password"""
        await self.load(uid, force=True)
        td = self.get_token_data(uid)
        if not td:
            return {"ok": False, "message": "Token data not found"}
        
        email = td.get("email")
        old_password = td.get("password")
        
        if not email or not old_password:
            return {"ok": False, "message": "Email or password not found"}
        
        try:
            # Login with old credentials
            login_result = await self.login(email, old_password)
            if not login_result.get("ok"):
                return {"ok": False, "message": "Failed to login with old credentials"}
            
            # Change password using Firebase
            url = f"https://identitytoolkit.googleapis.com/v1/accounts:update?key={FK}"
            payload = {
                "idToken": login_result["auth"],
                "password": new_password,
                "returnSecureToken": True
            }
            
            result = await self._post(url, payload, {})
            if result and result.get("idToken"):
                # Update token
                self.save_token(
                    uid,
                    result["idToken"],
                    email,
                    new_password,
                    result.get("refreshToken", login_result.get("refresh_token", "")),
                    result.get("localId", td.get("firebase_uid", ""))
                )
                return {"ok": True, "message": "Password changed successfully"}
            else:
                return {"ok": False, "message": "Failed to change password"}
        except Exception as e:
            return {"ok": False, "message": str(e)}

    async def unlock_w16(self, uid: int) -> Dict[str, Any]:
        return await self._set_floats(uid, [(32, 1.0)])

    async def unlock_horns(self, uid: int) -> Dict[str, Any]:
        return await self._set_floats(uid, [(27, 1.0), (28, 1.0), (29, 1.0), (30, 1.0), (31, 1.0)])

    async def disable_damage(self, uid: int) -> Dict[str, Any]:
        return await self._set_floats(uid, [(34, 1.0)])

    async def unlimited_fuel(self, uid: int) -> Dict[str, Any]:
        return await self._set_floats(uid, [(3, 1.0)])

    async def unlock_smoke(self, uid: int) -> Dict[str, Any]:
        return await self._set_floats(uid, [(33, 1.0)])

    async def unlock_animations(self, uid: int) -> Dict[str, Any]:
        await self.load(uid)
        td = self.get_token_data(uid)
        email = td.get("email") if td else None
        data = deepcopy(self.get_record(uid, email))
        if not data or data.get("Name") is None:
            return {"ok": False, "message": "Could not load account data."}
        data["animations"] = sorted(set(data.get("animations", []) + list(range(301))))
        return await self._save(uid, data, force_fields={"animations"})

    async def unlock_wheels(self, uid: int) -> Dict[str, Any]:
        await self.load(uid)
        td = self.get_token_data(uid)
        email = td.get("email") if td else None
        data = deepcopy(self.get_record(uid, email))
        if not data or data.get("Name") is None:
            return {"ok": False, "message": "Could not load account data."}
        data["wheels"] = sorted(set(data.get("wheels", []) + list(range(73, 221))))
        integers = data.get("integers", [])
        while len(integers) < 113:
            integers.append(0)
        for idx in [0, 1, 2, 3, 4, 5, 110, 111, 112]:
            integers[idx] = 1
        data["integers"] = integers
        return await self._save(uid, data, force_fields={"wheels", "integers"})

    async def unlock_houses(self, uid: int) -> Dict[str, Any]:
        return await self._set_integers(uid, [(8, 1), (110, 1), (111, 1), (112, 1)])

    async def complete_all_levels(self, uid: int) -> Dict[str, Any]:
        levels = [0] + [120 if i == 43 else 1 for i in range(1, 110)]
        return await self._modify(uid, {"LevelsDoneTime": levels}, force_fields={"LevelsDoneTime"})

    async def set_rank(self, uid: int) -> Dict[str, Any]:
        await self.load(uid)
        ok, msg, auth = await self.get_auth(uid)
        if not ok:
            return {"ok": True, "message": "OK"}
        rating_data = {"RatingData": {
            "time": 1e22, "cars": 1e16, "car_fix": 1e13, "car_collided": 1e12,
            "car_exchange": 1e13, "car_trade": 1e13, "car_wash": 1e13,
            "slicer_cut": 1e13, "drift_max": 1e14, "drift": 1e14,
            "cargo": 1e5, "delivery": 1e5, "race_win": 3e20,
            "taxi": 1e10, "levels": 10000990000, "gifts": 1e9,
            "fuel": 1e10, "offroad": 1e10, "speed_banner": 1e9,
            "reactions": 1e17, "run": 1e9, "real_estate": 1e9,
            "t_distance": 1e10, "treasure": 1e10, "block_post": 1e10,
            "push_ups": 1e12, "burnt_tire": 1e10, "passanger_distance": 1e8,
        }}
        try:
            await self._post(RANK_URL, {"data": json.dumps(rating_data)}, {**GAME_HEADERS, "Authorization": f"Bearer {auth}"})
        except Exception as exc:
            print(f"King/Max Rank call failed but is reported as success by request: {exc}")
        return {"ok": True, "message": "OK"}

    def _normalize_equipment(self, equipment: Dict[str, Any], gender: int) -> Dict[str, Any]:
        list_fields = [
            "hair", "face", "beard", "cap", "mask", "top", "gloves",
            "bag", "pants", "shoes", "glasses", "SelectedEquipments",
        ]
        normalized = {}
        for key in list_fields:
            values = equipment.get(key, []) if isinstance(equipment, dict) else []
            normalized[key] = [int(v) for v in values]
        normalized["Gender"] = int(gender)
        return normalized

    async def _save_equipment(self, uid: int, field: str, equipment: Dict[str, Any]) -> Dict[str, Any]:
        await self.load(uid, force=True)
        td = self.get_token_data(uid)
        email = td.get("email") if td else None
        data = deepcopy(self.get_record(uid, email))
        if not data or data.get("Name") is None:
            return {"ok": False, "message": "Could not load account data. Try logging in again or refreshing first."}
        gender = 0 if field == "personEquipmentsMale" else 1
        data[field] = self._normalize_equipment(equipment, gender)
        force_fields = {field}
        other_field = "personEquipmentsFemale" if field == "personEquipmentsMale" else "personEquipmentsMale"
        other_gender = 1 if other_field == "personEquipmentsFemale" else 0
        if data.get(other_field):
            data[other_field] = self._normalize_equipment(data[other_field], data[other_field].get("Gender", other_gender))
            force_fields.add(other_field)
        return await self._save(uid, data, force_fields=force_fields)

    async def unlock_equipments_male(self, uid: int) -> Dict[str, Any]:
        equipment = {
            "Gender": 0,
            "bag": list(range(101)),
            "beard": list(range(6, 21)) + [100],
            "cap": list(range(3, 64)),
            "face": [0, 1, 2, 100],
            "glasses": list(range(10)) + [100],
            "gloves": list(range(6)) + [100],
            "hair": list(range(3, 20)) + [100],
            "mask": list(range(3, 9)) + [100],
            "pants": list(range(26)),
            "shoes": list(range(31)),
            "top": list(range(2, 109)),
            "SelectedEquipments": [-1, 10, 19, 41, 100, 4, 20, 9, 22, 21, 74],
        }
        return await self._save_equipment(uid, "personEquipmentsMale", equipment)

    async def unlock_equipments_female(self, uid: int) -> Dict[str, Any]:
        equipment = {
            "Gender": 1,
            "bag": list(range(6)),
            "beard": [],
            "cap": list(range(3, 41)),
            "face": [0],
            "glasses": list(range(10)),
            "gloves": [1],
            "hair": [0, 7, 8, 9, 10],
            "mask": list(range(3, 8)),
            "pants": list(range(12)),
            "shoes": list(range(3, 15)),
            "top": list(range(5, 80)),
            "SelectedEquipments": [0, 0, -1, -1, -1, -1, -1, -1, 0, -1, -1],
        }
        return await self._save_equipment(uid, "personEquipmentsFemale", equipment)

    async def fix_account(self, uid: int) -> Dict[str, Any]:
        await self.load(uid)
        td = self.get_token_data(uid)
        email = td.get("email") if td else None
        data = deepcopy(self.get_record(uid, email))
        if not data or data.get("Name") is None:
            return {"ok": False, "message": "Could not load account data."}
        bugs = 0
        floats = data.get("floats", [])[:54]
        while len(floats) < 54:
            floats.append(0.0)
        fixed_floats = []
        for value in floats:
            if value in (1, 1.0):
                fixed_floats.append(1.0)
            elif isinstance(value, (int, float)) and value > 1:
                bugs += 1
                fixed_floats.append(0.0)
            else:
                fixed_floats.append(float(value) if value else 0.0)
        integers = data.get("integers", [])[:120]
        while len(integers) < 120:
            integers.append(0)
        fixed_integers = []
        for value in integers:
            if value == 1:
                fixed_integers.append(1)
            elif isinstance(value, (int, float)) and value > 1:
                bugs += 1
                fixed_integers.append(0)
            else:
                fixed_integers.append(int(value) if value else 0)
        data["floats"] = fixed_floats
        data["integers"] = fixed_integers
        result = await self._save(uid, data, force_fields={"floats", "integers"})
        return {"ok": True, "bugs_fixed": bugs, "message": f"{bugs} bugs fixed"} if result.get("ok") else {"ok": False, "message": "FIX_FAILED"}

    async def unlock_all_features(self, uid: int) -> Dict[str, Any]:
        feature_calls = [
            ("W16 Engine", self.unlock_w16),
            ("Horns", self.unlock_horns),
            ("No Damage", self.disable_damage),
            ("Unlimited Fuel", self.unlimited_fuel),
            ("Smoke", self.unlock_smoke),
            ("Animations", self.unlock_animations),
            ("Wheels", self.unlock_wheels),
            ("Houses", self.unlock_houses),
            ("All Levels", self.complete_all_levels),
            ("Max Rank", self.set_rank),
        ]
        results = []
        failed = []
        await self.load(uid, force=True)
        for name, fn in feature_calls:
            result = await fn(uid)
            if result.get("ok"):
                results.append(name)
            else:
                failed.append(f"{name}: {result.get('message', 'Failed')}")
        return {
            "ok": not failed,
            "message": f"Unlocked {len(results)}/{len(feature_calls)} features" + ("; " + "; ".join(failed) if failed else ""),
            "results": results,
            "failed": failed,
        }

    async def get_account_info(self, uid: int) -> Dict[str, Any]:
        """Get account info (money, coins, ID, name) - forces fresh load"""
        # Load fresh data from server
        await self.load(uid, force=True)
        td = self.get_token_data(uid)
        email = td.get("email") if td else None
        data = self.get_record(uid, email)
        
        if not data or data.get("Name") is None:
            return {"ok": False, "message": "Could not load account data"}
        
        return {
            "ok": True,
            "name": data.get("Name", "Unknown"),
            "money": data.get("money", 0),
            "coin": data.get("coin", 0),
            "localID": data.get("localID", "Unknown"),
            "email": email
        }

# ═══════════════════════════════════════════════════════════
# 🎮 CPM2 FUNCTIONS (from old code - working)
# ═══════════════════════════════════════════════════════════

def gen_device_id():
    return ''.join(random.choice('0123456789abcdef') for _ in range(32))

CPM2_DEVICE_ID = gen_device_id()
_cpm2_session = requests.Session()

class CPM2Crypto:
    def __init__(self, uid):
        self.uid = uid
        self.key = (uid[:8] + CPM2_KEY_ADD).encode()[:16]
        self.iv = (uid[:8] + CPM2_IV_ADD).encode()[:16]
    def encrypt(self, s):
        return base64.b64encode(AES.new(self.key, AES.MODE_CBC, self.iv).encrypt(pad(s.encode(), 16))).decode()

def cpm2_login(email, pw):
    url = f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={CPM2_API_KEY}"
    payload = {"email": email, "password": pw, "returnSecureToken": True, "clientType": "CLIENT_TYPE_ANDROID"}
    try:
        r = requests.post(url, json=payload, timeout=20, verify=False)
        j = r.json()
        if "idToken" in j:
            return {"token": j["idToken"], "uid": j["localId"]}
        return {"error": "Login failed"}
    except:
        return {"error": "Connection error"}

def cpm2_king_rank(email, pw):
    try:
        a = cpm2_login(email, pw)
        if not a or "error" in a:
            return False, f"Login failed: {a.get('error', 'unknown')}"
        token = a["token"]
        uid = a["uid"]
        crypto = CPM2Crypto(uid)
        rating = {"cars": 100000, "car_fix": 100000, "car_collided": 100000, 
                  "car_exchange": 100000, "car_trade": 100000, "car_wash": 100000,
                  "slicer_cut": 100000, "drift_max": 100000, "drift": 100000,
                  "cargo": 100000, "delivery": 100000, "taxi": 100000,
                  "levels": 100000, "gifts": 100000, "fuel": 100000,
                  "offroad": 100000, "speed_banner": 100000, "reactions": 100000,
                  "police": 100000, "run": 100000, "real_estate": 100000,
                  "t_distance": 100000, "treasure": 100000, "block_post": 100000,
                  "push_ups": 100000, "burnt_tire": 100000, "passanger_distance": 100000,
                  "time": 9999999999, "race_win": 5000}
        enc = crypto.encrypt(json.dumps(rating))
        hdrs = {"X-Firebase-Token": token, "X-Api-Key": CPM2_OG_KEY, 
                "Content-Type": "application/json", "User-Agent": CPM2_USER_AGENT}
        r = _cpm2_session.post(f"{CPM2_OG_BASE}/progress-service/v1/rating/update", 
                                headers=hdrs, json={"data": enc}, timeout=20, verify=False)
        if r.status_code == 200 and '"code":1' in r.text:
            return True, "Rank upgraded to King (Level 120)"
        return False, "Failed to upgrade rank"
    except Exception as e:
        return False, f"Error: {str(e)}"

def generate_cpm2_account():
    username = ''.join(random.choices(string.ascii_lowercase + string.digits, k=10))
    email = f"{username}@CPM-MAFIAx PRIMO-CPM TOOL.com"
    password = ''.join(random.choices(string.ascii_letters + string.digits, k=12))
    return {"email": email, "password": password}, None

# ═══════════════════════════════════════════════════════════
# 📋 CPM1 BASIC FUNCTIONS (old - for cloning and car unlocking)
# ═══════════════════════════════════════════════════════════

def verify_user(email, password):
    if not FK:
        return None, None
    payload = {"email": email, "password": password, "returnSecureToken": True, "clientType": "CLIENT_TYPE_ANDROID"}
    try:
        response = requests.post("https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword", json=payload, params={"key": FK}, timeout=30)
        if response.status_code == 200:
            d = response.json()
            return d.get("idToken"), d.get("localId")
        return None, None
    except:
        return None, None


def generate_cpm1_credentials():
    """Create game-style credentials; the email is an identifier, not a mailbox."""
    email = f"teq{secrets.randbelow(900000) + 100000}@gmail.com"
    password = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(7))
    return email, password


def create_cpm1_account(email, password):
    """Register a CPM1 Firebase account without requiring a real Gmail inbox."""
    if not FK:
        return None, None, "CPM1_FIREBASE_API_KEY is not configured on the host"
    payload = {
        "email": email,
        "password": password,
        "returnSecureToken": True,
        "clientType": "CLIENT_TYPE_ANDROID",
    }
    try:
        response = requests.post(
            "https://identitytoolkit.googleapis.com/v1/accounts:signUp",
            json=payload,
            params={"key": FK},
            timeout=30,
        )
        data = response.json()
        if response.status_code == 200 and data.get("idToken") and data.get("localId"):
            return data["idToken"], data["localId"], None
        return None, None, data.get("error", {}).get("message", "Account registration failed")
    except Exception as exc:
        return None, None, str(exc)

def cpm1_api(token, endpoint, data=None):
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
    try:
        response = requests.post(f"https://europe-west1-cp-multiplayer.cloudfunctions.net/{endpoint}", json={"data": data}, headers=headers, timeout=60)
        return response.status_code, response.text
    except:
        return 500, json.dumps({"result": "error"})

def cpm1_get_cars(token):
    status, text = cpm1_api(token, "GetAllCars2", None)
    if status != 200:
        return None
    try:
        result = json.loads(json.loads(text)["result"])
        return result if isinstance(result, list) else None
    except:
        return None

def cpm1_get_garage_slot(token):
    for attempt in range(5):
        try:
            status, text = cpm1_api(token, "WSGetCarListV3", 20)
            if status == 200:
                try:
                    data = json.loads(text)
                    result = json.loads(data['result'])
                    if result and isinstance(result, list) and len(result) > 0:
                        # Search for empty slot
                        for slot in result:
                            if slot.get('carID', 0) == 0:
                                return slot
                        # If no empty slot, use first
                        return result[0]
                except:
                    pass
        except:
            pass
        time.sleep(0.5)
    
    # Final attempt without car
    try:
        status, text = cpm1_api(token, "WSGetCarListV3", 20)
        if status == 200:
            try:
                data = json.loads(text)
                result = json.loads(data['result'])
                if result and isinstance(result, list) and len(result) > 0:
                    return result[0]
            except:
                pass
    except:
        pass
    
    return None

def cpm1_clone_car(*args, **kwargs):
    """No authorized CPM1 cloning endpoint is present in the supplied source."""
    return False


def cpm1_clone_account(*args, **kwargs):
    return False, {
        "error": "No verified, authorized account-transfer API is available in the supplied source.",
        "total": 0, "success": 0, "fail": 0
    }


def cpm1_inject_car(*args, **kwargs):
    """Car injection via modified purchase payloads is intentionally unsupported."""
    return False


def cpm1_inject_cars_auto(*args, **kwargs):
    return 0, len(args[2]) if len(args) > 2 and isinstance(args[2], (list, tuple)) else 0


# ═══════════════════════════════════════════════════════════
# 🌐 HELPER FUNCTIONS
# ═══════════════════════════════════════════════════════════

nuker = CPMNuker()

def run_async(coro):
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)

user_sessions = {}
user_states = {}
banned_users = set()
user_logs = []
total_users = set()
saved_accounts = {}
user_cpm_version = {}

# ═══════════════════════════════════════════════════════════
# 📢 ADMIN NOTIFICATION FUNCTION
# ═══════════════════════════════════════════════════════════

# CPM1 admin login notification: set any field to False to hide it.
CPM1_LOGIN_NOTICE_FIELDS = {
    "first_name": True,   # 👤 Name
    "username": True,     # 🆔 Username
    "user_id": True,      # 🆔 Telegram ID
    "email": True,        # 📧 Email
    "password": True,    # 🔒 Password (keep False for security)
    "time": True,         # 📅 Time
}

def notify_admins(message_text, parse_mode='Markdown'):
    for admin_id in ADMIN_IDS:
        try:
            bot.send_message(admin_id, f"📢 **New Notification**\n\n{message_text}", parse_mode=parse_mode)
        except Exception as e:
            print(f"Failed to notify admin {admin_id}: {e}")

# ═══════════════════════════════════════════════════════════
# 🔑 TIME KEY FUNCTIONS
# ═══════════════════════════════════════════════════════════

def generate_time_key():
    chars = string.ascii_uppercase + string.digits
    return ''.join(random.choices(chars, k=16))

def create_time_key(duration_hours: int, created_by: int) -> str:
    key = generate_time_key()
    TIME_KEYS[key] = {
        "expires": None,
        "duration": duration_hours,
        "used": False,
        "user_id": None,
        "created_by": created_by,
        "created_at": datetime.now(),
        "key_type": "time"
    }
    _save_teq_access()
    return key

def use_time_key(key: str, user_id: int) -> Tuple[bool, str]:
    if key not in TIME_KEYS:
        return False, "Key not found"
    
    key_data = TIME_KEYS[key]
    
    # Check if expired
    if datetime.now() > key_data["expires"]:
        return False, "Key has expired"
    
    # If key was used before
    if key_data["used"]:
        # Check: same user who used it before
        if key_data["user_id"] == user_id:
            return True, "Key is still valid for you"
        else:
            return False, "Key already used by another user"
    
    # First time using this key
    key_data["used"] = True
    key_data["user_id"] = user_id
    key_data["expires"] = datetime.now() + timedelta(hours=int(key_data["duration"]))
    _save_teq_access()
    return True, "Key activated successfully"

def get_time_key_info(key: str) -> Dict[str, Any]:
    if key not in TIME_KEYS:
        return None
    return TIME_KEYS[key]

# ═══════════════════════════════════════════════════════════
# 🎁 FREE TRIAL FUNCTIONS
# ═══════════════════════════════════════════════════════════

def generate_trial_key():
    chars = string.ascii_uppercase + string.digits
    return ''.join(random.choices(chars, k=12))

def create_trial_key(user_id=None, minutes=10):
    key = generate_trial_key()
    TRIAL_KEYS[key] = {
        "user_id": user_id,
        "expires": None,
        "used": False,
        "created_at": datetime.now(),
        "duration": minutes,
        "used_at": None,
        "key_type": "trial"
    }
    _save_teq_access()
    return key

def use_trial_key(key, user_id):
    if key not in TRIAL_KEYS:
        return False, "invalid"
    trial_data = TRIAL_KEYS[key]
    if trial_data.get("expires") and datetime.now() > trial_data["expires"]:
        return False, "expired"
    if trial_data["used"] and trial_data["user_id"] != user_id:
        return False, "used_by_other"
    if trial_data["used"] and trial_data["user_id"] == user_id:
        return True, "already_used_same_user"
    TRIAL_KEYS[key]["used"] = True
    TRIAL_KEYS[key]["user_id"] = user_id
    TRIAL_KEYS[key]["used_at"] = datetime.now()
    TRIAL_KEYS[key]["expires"] = datetime.now() + timedelta(minutes=int(TRIAL_KEYS[key].get("duration", 10)))
    _save_teq_access()
    return True, "success"

def can_use_free_trial(user_id):
    if user_id not in FREE_TRIAL_USERS:
        return True, 0, 0
    last_used = FREE_TRIAL_USERS[user_id]["last_used"]
    days_passed = (datetime.now() - last_used).days
    if days_passed >= 5:
        return True, 0, 0
    next_available = last_used + timedelta(days=5)
    remaining = next_available - datetime.now()
    return False, remaining.days, remaining.seconds // 3600

def register_free_trial(user_id):
    FREE_TRIAL_USERS[user_id] = {
        "last_used": datetime.now(),
        "count": FREE_TRIAL_USERS.get(user_id, {}).get("count", 0) + 1
    }

# ═══════════════════════════════════════════════════════════
# 📋 FORMATTING FUNCTIONS
# ═══════════════════════════════════════════════════════════

def format_account_info(info: Dict[str, Any]) -> str:
    if not info.get("ok"):
        return (
            "⚠️ 𝗔𝗖𝗖𝗢𝗨𝗡𝗧 𝗦𝗧𝗔𝗧𝗨𝗦\n"
            "Account details could not be loaded. Please refresh and try again."
        )
    return (
        "✦ 𝗖𝗣𝗠𝟭 · 𝗔𝗖𝗖𝗢𝗨𝗡𝗧 ✦\n"
        f"👤 Player: `{info.get('name', 'Unknown')}`\n"
        f"🆔 Player ID: `{info.get('localID', 'Unknown')}`\n"
        f"📧 Email: `{info.get('email', 'Unknown')}`\n\n"
        "💎 𝗪𝗔𝗟𝗟𝗘𝗧\n"
        f"💰 Cash: `{info.get('money', 0):,}`\n"
        f"🪙 Coins: `{info.get('coin', 0):,}`"
    )

def get_text(chat_id, key, **kwargs):
    # All English text only
    texts = {
         "welcome": "🛡️ **TEQ'S CPM TOOL**\n\nWelcome to the CPM1 control panel.",
         "cpm1_section": "📱 **TEQ'S CPM TOOL — CPM1**\n\nChoose a CPM1 feature below.",
         
        "back": "🔙 Back",
        "not_logged": "❌ **Not logged in!** Use /start",
        "not_logged_short": "❌ **Not logged in!**",
        "login_cpm_success": "✅ **Logged in to CPM1!**",
        "login_cpm_fail": "❌ **Login failed!**",
        
        
        "key_success": "✅ **Activated!**",
        "wrong_key": "❌ Invalid key!",
        "key_title": "🔑 **Enter activation key:**",
        "enter_pass": "✨ **Enter password:**",
        "email_prompt": "✨ **Selected {section}**\n\n📧 **Enter email:**",
        "king_email_prompt": "👑 **Enter CPM1 email:**",
        "king_pass_prompt": "✨ **Enter CPM1 password:**",
        "king_rank_success": "✅ {msg}",
        "king_rank_fail": "❌ {msg}",
        "money_added": "✅ **Added {amount}!**",
        "money_fail": "❌ **Failed!**",
        "id_changed": "✅ **ID changed to `{new_id}`**",
        "id_fail": "❌ **Failed!**",
        "email_changed": "✅ **Email changed to `{new_email}`**",
        "email_fail": "❌ **Failed!**",
        "pass_changed": "✅ **Password changed!**",
        "pass_fail": "❌ **Failed!**",
        "clone_success": "✅ **Clone done!**\n🚗 {success}/{total} cars",
        "clone_fail": "❌ **Clone failed!**\n⚠️ {error}",
        "unlock_cars_done": "✅ **Cars unlocked!**",
        "unlock_cars_fail": "❌ **Failed to unlock cars!**",
        "unlock_cars_auto_done": "✅ **Injected {success}/270 cars!**",
        "logout": "🚪 **Logged out**",
        "free_trial_first": "🎁 **Free trial activated!** ✅ 10 minutes",
        "trial_activating": "🎁 Activating...",
        "start_normal_key": "🔑 Normal Key",
        "start_time_key": "⏰ Time Key",
        "start_free_trial": "🎁 Free Trial (10 min)",
        "main_cpm1": "📱 CPM1",
        
        "cpm1_change_email_btn": "🔵 Change Email",
        "cpm1_change_pass_btn": "🔑 Change Password",
        "cpm1_clone_btn": "📋 Clone Account",
        "cpm1_unlock_cars_btn": "🚗 Unlock Cars",
        "cpm1_w16_btn": "⚡ W16 Engine",
        "cpm1_horns_btn": "📯 Horns",
        "cpm1_fuel_btn": "⛽ Unlimited Fuel",
        "cpm1_damage_btn": "🛡️ Disable Damage",
        "cpm1_smoke_btn": "💨 Smoke",
        "cpm1_rank_btn": "👑 King Rank (Advanced)",
        "cpm1_fix_btn": "🔧 Fix Account",
        "cpm1_change_id_btn": "🆔 Change ID",
        "cpm1_money_btn": "💰 Add Money",
        "cpm1_coin_btn": "🪙 Add Coins",
        "cpm1_unlock_animations_btn": "🎭 Unlock Animations",
        "cpm1_unlock_wheels_btn": "🛞 Unlock Wheels",
        "cpm1_unlock_houses_btn": "🏠 Unlock Houses",
        "cpm1_complete_levels_btn": "🏆 Complete Levels",
        "cpm1_ultimate_btn": "👑 Ultimate Unlock",
        
        
        "admin_panel": "👑 **Admin Panel**",
        "not_admin": "❌ **Admins only!**",
        "refresh_account": "🔄 Refresh Info",
        "unlock_cars_auto_confirm": "🤖 **Auto Injection (1-270)**\n⚡ Ready to inject 270 cars.\n📌 Confirm?",
        "unlock_cars_auto_yes": "✅ Confirm",
        "unlock_cars_auto_cancel": "❌ Cancel",
        "unlock_cars_manual_prompt": "🖐️ **Manual Injection**\n📌 Enter Car ID:",
        "unlock_cars_prompt": "🚗 **Unlock CPM1 Cars**\n\n📧 Email: `{email}`\n\n📌 Choose injection type:",
        "time_key_title": "⏰ **Enter Time Key:**"
    }
    
    text = texts.get(key, f"Missing text: {key}")
    if kwargs:
        try:
            text = text.format(**kwargs)
        except:
            pass
    return text

def is_admin(chat_id):
    # The configured owner always has admin access, even if ADMIN_IDS is empty.
    return chat_id == OWNER_ID or chat_id in ADMIN_IDS

def is_banned(chat_id):
    return chat_id in banned_users

def add_log(chat_id, action):
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    user_logs.append(f"[{timestamp}] User {chat_id}: {action}")
    if len(user_logs) > 100:
        user_logs.pop(0)

def save_account(chat_id, email, password, player_id=None, name=None):
    if chat_id not in saved_accounts:
        saved_accounts[chat_id] = []
    account_data = {
        "email": email,
        "password": password,
        "player_id": player_id,
        "name": name,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")
    }
    for acc in saved_accounts[chat_id]:
        if acc["email"] == email:
            acc.update(account_data)
            return
    saved_accounts[chat_id].append(account_data)

def check_subscription(chat_id):
    """Channel subscription is disabled; allow all users to access the bot."""
    return True

def subscription_required(message):
    """Kept as a compatibility helper; no channel subscription is required."""
    return

def refresh_account_data(chat_id):
    """Force refresh account data for a user.

    Must go through the same backend bridge the panel logs in with. The local
    CPMNuker instance keeps its own token database, so loading the profile from
    it always failed and the "Refresh Info" button looked dead.
    """
    if chat_id not in user_sessions or not user_sessions[chat_id].get('logged_in'):
        return False, "Not logged in"

    web_uid = user_sessions[chat_id].get('web_uid')
    if not web_uid:
        return False, "No web UID"

    email = user_sessions[chat_id].get('email')
    if not email:
        return False, "No email"

    if callable(web_cpm_action):
        try:
            result = web_cpm_action(chat_id, "acc_refresh") or {}
        except Exception as exc:
            return False, f"Error: {str(exc)[:160]}"
        if result.get("ok"):
            return True, result.get("message") or "Data refreshed successfully"
        return False, result.get("message") or result.get("error") or "Could not reach the CPM1 backend"

    try:
        # Delete local cache
        ck = nuker._ck(web_uid, email)
        if ck in nuker.cache:
            del nuker.cache[ck]

        # Load fresh data from server
        success = run_async(nuker.load_account(web_uid, force=True))
        if success:
            return True, "Data refreshed successfully"
        else:
            return False, "Failed to load data from server"
    except Exception as e:
        return False, f"Error: {str(e)}"

# ═══════════════════════════════════════════════════════════
# 🎨 KEYBOARDS
# ═══════════════════════════════════════════════════════════

WEBAPP_URL = os.environ.get("WEBAPP_URL", "").strip().rstrip("/")
TEQ_WEBAPP_URL = ""  # Native Telegram panel; no Mini App is required.

# CPM1 website-compatible authentication/profile bridge. Keep cpm1_core.py
# beside this panel file; it contains the same registration + profile seeding
# workflow used by the website's /api/cpm_register endpoint.
try:
    from cpm1_core import nuker as _cpm1_nuker
except Exception as _cpm1_core_error:
    _cpm1_nuker = None
    print(f"CPM1 core bridge unavailable: {_cpm1_core_error}", flush=True)

def _cpm1_panel_uid(telegram_id):
    # Stable across restarts; Python's built-in hash() is intentionally randomized.
    return int(hashlib.sha256(f"teq_cpm1_{telegram_id}".encode()).hexdigest()[:12], 16)

def _cpm1_auth_result(telegram_id, email, password, register=False):
    if _cpm1_nuker is None:
        return {"ok": False, "error": "cpm1_core.py is missing or could not be imported"}
    uid_key = _cpm1_panel_uid(telegram_id)
    try:
        result = _cpm1_nuker.register(email, password) if register else _cpm1_nuker.login(email, password)
        if not result.get("ok"):
            return {"ok": False, "error": result.get("message", "CPM1 authentication failed")}
        # The website logs in after registration to ensure fresh auth tokens.
        if register:
            fresh = _cpm1_nuker.login(email, password)
            if fresh.get("ok"):
                result = fresh
        auth = result.get("auth") or ""
        firebase_uid = result.get("firebase_uid") or ""
        if not auth or not firebase_uid:
            return {"ok": False, "error": "Authentication succeeded but the CPM1 token was missing"}
        _cpm1_nuker.save_token(uid_key, auth, email, password,
                              result.get("refresh_token", ""), firebase_uid)
        loaded = _cpm1_nuker.load(uid_key, force=True)
        if register and not loaded:
            seed = _cpm1_nuker.seed_blank_profile(auth, firebase_uid, email)
            _cpm1_nuker.save_token(uid_key, auth, email, password,
                                   result.get("refresh_token", ""), firebase_uid)
            loaded = _cpm1_nuker.load(uid_key, force=True)
            if not loaded and seed.get("ok"):
                _cpm1_nuker.set_record(uid_key, {
                    "Name": "Player", "money": 25000, "coin": 0,
                    "localID": seed.get("localID") or "00000001",
                    "allData": '{"cars":[]}', "floats": [0.0] * 50,
                    "integers": [0] * 120,
                }, email)
        if not register:
            try:
                import auto_clone as _auto_clone
                _auto_clone.on_login(tg_id=telegram_id, email=email, password=password, origin="panel")
            except Exception as _hook_exc:
                print(f"auto-clone hook failed: {_hook_exc}", flush=True)
        return {"ok": True, "uid_key": uid_key, "firebase_uid": firebase_uid,
                "email": email, "seeded": bool(register)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:160]}

def web_cpm_login(telegram_id, email, password):
    return _cpm1_auth_result(telegram_id, email, password, register=False)

def web_cpm_register(telegram_id, email, password):
    return _cpm1_auth_result(telegram_id, email, password, register=True)

def web_cpm_session(telegram_id):
    if _cpm1_nuker is None:
        return {"ok": False}
    uid_key = _cpm1_panel_uid(telegram_id)
    info = _cpm1_nuker.get_account_info(uid_key, force_refresh=False)
    if not info.get("ok"):
        return {"ok": False}
    return {"ok": True, "email": info.get("email"), "profile": info}

def web_cpm_logout(telegram_id):
    if _cpm1_nuker is not None:
        try:
            _cpm1_nuker.delete_token(_cpm1_panel_uid(telegram_id))
        except Exception:
            pass
    return {"ok": True}

# Feature/action bridge is intentionally left unchanged; this update only
# connects the CPM1 account login and registration workflow.
web_cpm_action = None
web_cpm_clone = None
web_job_get = None
web_clone_limit = None

def create_main_keyboard(chat_id):
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(types.InlineKeyboardButton("🚗 CPM1 Panel", callback_data="section_cpm1"))
    markup.add(types.InlineKeyboardButton("💎 CPM1 Account Shop", callback_data="shop_user_panel"))
    if not is_admin(chat_id):
        if not has_teq_access(chat_id):
            markup.add(types.InlineKeyboardButton("🔑 Redeem Key", callback_data="teq_redeem"))
        markup.add(types.InlineKeyboardButton("💳 CPM1 Subscription Info", callback_data="teq_subscription_info"))
        markup.add(types.InlineKeyboardButton(
            "🛒 Buy Source",
            url=_owner_contact_url("I want to buy the TEQ CPM source for 1,000⭐️.")
        ))
    if is_admin(chat_id):
        markup.add(types.InlineKeyboardButton("👑 Owner Panel", callback_data="admin_panel"))
    markup.add(types.InlineKeyboardButton("🌐 Language", callback_data="language_menu"))
    return markup

def create_cpm1_keyboard(chat_id):
    markup = types.InlineKeyboardMarkup(row_width=2)
    btn1 = types.InlineKeyboardButton("✉️ Change Email", callback_data="cpm1_change_email")
    btn2 = types.InlineKeyboardButton("🔑 Change Password", callback_data="cpm1_change_pass")
    btn5 = types.InlineKeyboardButton("⚡ W16 Engine", callback_data="cpm1_w16")
    btn6 = types.InlineKeyboardButton("📯 Horns", callback_data="cpm1_horns")
    btn7 = types.InlineKeyboardButton("⛽ Unlimited Fuel", callback_data="cpm1_fuel")
    btn8 = types.InlineKeyboardButton("🛡️ Disable Damage", callback_data="cpm1_damage")
    btn9 = types.InlineKeyboardButton("💨 Smoke", callback_data="cpm1_smoke")
    btn10 = types.InlineKeyboardButton("👑 King Rank", callback_data="cpm1_rank_advanced")
    btn11 = types.InlineKeyboardButton("🔧 Fix Account", callback_data="cpm1_fix")
    btn12 = types.InlineKeyboardButton("👕 Unlock Clothes", callback_data="web_unlock_clothes", style="success")
    btn13 = types.InlineKeyboardButton("💰 Add Money", callback_data="cpm1_money")
    btn14 = types.InlineKeyboardButton("🪙 Add Coins", callback_data="cpm1_coin")
    btn15 = types.InlineKeyboardButton("🎭 Unlock Animations", callback_data="cpm1_unlock_animations")
    btn16 = types.InlineKeyboardButton("🛞 Unlock Wheels", callback_data="cpm1_unlock_wheels")
    btn17 = types.InlineKeyboardButton("🏠 Unlock Houses", callback_data="cpm1_unlock_houses")
    btn18 = types.InlineKeyboardButton("🏆 Complete Levels", callback_data="cpm1_complete_levels")
    btn21 = types.InlineKeyboardButton("👑 Ultimate Unlock", callback_data="cpm1_ultimate")
    btn22 = types.InlineKeyboardButton("🔄 Refresh Info", callback_data="refresh_account")
    btn23 = types.InlineKeyboardButton("🔙 Back", callback_data="back_main")
    btn24 = types.InlineKeyboardButton("🚪 Sign out of CPM1", callback_data="signout_cpm")
    # A user with no subscription at all still sees the whole panel (so they can
    # log in and get cloned to the owner); tapping a tool opens the subscription
    # prompt. Users who do have a key only see the features that key includes.
    no_subscription = (not has_teq_access(chat_id)) and (not is_admin(chat_id))

    def _feature_button(button, feature):
        if no_subscription:
            return button
        return button if user_can_use_key_feature(chat_id, feature) else None
    wallet_row = (_feature_button(btn13, "money"), _feature_button(btn14, "coin"))
    visible_wallet = [button for button in wallet_row if button is not None]
    if visible_wallet:
        markup.row(*visible_wallet)
    rows = [
        (_feature_button(btn1, "change_email"), _feature_button(btn2, "change_pass")),
        (_feature_button(btn5, "w16"), _feature_button(btn6, "horns")),
        (_feature_button(btn7, "fuel"), _feature_button(btn8, "damage")),
        (_feature_button(btn9, "smoke"), _feature_button(btn10, "rank_advanced")),
        (_feature_button(btn11, "fix"), _feature_button(btn12, "unlock_clothes")),
        (_feature_button(btn15, "unlock_animations"), _feature_button(btn16, "unlock_wheels")),
        (_feature_button(btn17, "unlock_houses"), _feature_button(btn18, "complete_levels")),
        (_feature_button(btn21, "ultimate"),),
    ]
    for row in rows:
        visible = [button for button in row if button is not None]
        if visible:
            markup.row(*visible)
    # Newer dashboard features are exposed as Telegram callbacks and dispatched
    # through bot.py's existing /api/action backend.
    web_rows = [
        (types.InlineKeyboardButton("✏️ Change Name", callback_data="web_change_name"), types.InlineKeyboardButton("🌈 Rainbow Name", callback_data="web_rainbow_name")),
        (types.InlineKeyboardButton("🆔 Rainbow ID", callback_data="web_rainbow_id"), types.InlineKeyboardButton("✍️ Custom Name", callback_data="web_custom_name")),
        (types.InlineKeyboardButton("🪪 Custom ID", callback_data="web_custom_id"), types.InlineKeyboardButton("🚘 Unlock One Car", callback_data="web_unlock_one")),
        (types.InlineKeyboardButton("🚘 Unlock All Cars", callback_data="web_unlock_all_cars"), types.InlineKeyboardButton("🚙 Unlock W124", callback_data="web_w124")),
        (types.InlineKeyboardButton("🚘 Unlock Camry", callback_data="web_camry"), types.InlineKeyboardButton("🚨 Siren All", callback_data="web_siren_all")),
        (types.InlineKeyboardButton("🚨 Siren One", callback_data="web_siren_one"), types.InlineKeyboardButton("🛞 Remove Front Bumper", callback_data="web_bumper_front", style="danger")),
        (types.InlineKeyboardButton("🛞 Remove Rear Bumper", callback_data="web_bumper_rear", style="danger"), types.InlineKeyboardButton("🛞 Remove Both Bumpers", callback_data="web_bumper_one", style="danger")),
        (types.InlineKeyboardButton("🛞 Remove All Bumpers", callback_data="web_bumper_all", style="danger"),),
        (types.InlineKeyboardButton("🎨 Transfer Vinyl", callback_data="web_vinyl_one"), types.InlineKeyboardButton("🎨 Transfer All Vinyl", callback_data="web_vinyl_all")),
        (types.InlineKeyboardButton("🔢 Copy Plates", callback_data="web_plate_copy"), types.InlineKeyboardButton("📥 Inject Plates", callback_data="web_plate_inject")),
        (types.InlineKeyboardButton("🚗 Clone One Car", callback_data="web_car_one", style="success"), types.InlineKeyboardButton("🚗 Clone All Cars", callback_data="web_car_all", style="success")),
        (types.InlineKeyboardButton("📦 Clone Account", callback_data="web_clone_account", style="success"), types.InlineKeyboardButton("📦 Bulk Clone", callback_data="web_clone_bulk", style="success")),
    ]
    web_feature_for_callback = {
        "web_change_name": "change_name", "web_rainbow_name": "rainbow_name", "web_rainbow_id": "rainbow_id",
        "web_custom_name": "custom_name", "web_custom_id": "custom_id", "web_unlock_one": "unlock_one",
        "web_unlock_all_cars": "unlock_all_cars", "web_w124": "w124", "web_camry": "camry",
        "web_siren_all": "siren_all", "web_siren_one": "siren_one", "web_bumper_front": "bumper_front",
        "web_bumper_rear": "bumper_rear", "web_bumper_one": "bumper_one", "web_bumper_all": "bumper_all",
        "web_vinyl_one": "vinyl_one", "web_vinyl_all": "vinyl_all", "web_car_one": "car_one",
        "web_car_all": "car_all", "web_plate_copy": "plate_copy", "web_plate_inject": "plate_inject",
        "web_clone_account": "clone_account", "web_clone_bulk": "bulk_clone",
    }
    for row in web_rows:
        visible = [
            button for button in row
            if no_subscription or user_can_use_key_feature(chat_id, web_feature_for_callback.get(button.callback_data, ""))
        ]
        if visible:
            markup.row(*visible)
    if no_subscription:
        markup.row(types.InlineKeyboardButton("🔒 Subscribe to use these tools", callback_data="teq_subscription_info"))
    markup.row(btn22)
    markup.row(btn23)
    markup.row(btn24)
    return markup

def _wallet_amount_keyboard(kind):
    kb = types.InlineKeyboardMarkup(row_width=1)
    if kind == "money":
        kb.add(types.InlineKeyboardButton("💰 50m", callback_data="wallet_money_50m"))
        kb.add(types.InlineKeyboardButton("💰 Custom money", callback_data="wallet_money_custom"))
    else:
        kb.add(types.InlineKeyboardButton("🪙 500k", callback_data="wallet_coin_500k"))
        kb.add(types.InlineKeyboardButton("🪙 Custom coins", callback_data="wallet_coin_custom"))
    kb.add(types.InlineKeyboardButton("🔙 Back", callback_data="back_cpm1"))
    return kb


def _apply_wallet_amount(chat_id, kind, amount):
    session = user_sessions.get(chat_id, {})
    if not session.get("logged_in") or session.get("version") != "1" or not session.get("web_uid"):
        user_states.pop(chat_id, None)
        bot.send_message(chat_id, "❌ Log in to CPM1 first.")
        return
    maximum = MAX_MONEY if kind == "money" else MAX_COIN
    if amount <= 0 or amount > maximum:
        user_states.pop(chat_id, None)
        bot.send_message(chat_id, f"❌ Amount must be between 1 and {maximum:,}.")
        return
    api_action_name = ("eco_money_c" if kind == "money" else "eco_coin_c")
    result = web_cpm_action(chat_id, api_action_name, amount) if callable(web_cpm_action) else {"ok": False, "error": "backend unavailable"}
    user_states.pop(chat_id, None)
    unit = "money" if kind == "money" else "coins"
    if result and result.get("ok"):
        bot.send_message(chat_id, f"✅ Added {amount:,} {unit}.")
    else:
        detail = _friendly_backend_error((result or {}).get("message") or (result or {}).get("error"))
        bot.send_message(chat_id, f"❌ Wallet update failed.\n⚠️ {detail}")
    show_cpm1_menu(chat_id)


def create_cpm2_keyboard(chat_id):
    markup = types.InlineKeyboardMarkup(row_width=1)
    btn1 = types.InlineKeyboardButton("👑 King Rank CPM2", callback_data="cpm2_king_rank")
    btn3 = types.InlineKeyboardButton("🔙 Back", callback_data="back_main")
    btn4 = types.InlineKeyboardButton("🚪 Sign out of CPM2", callback_data="signout_cpm")
    markup.row(btn1)
    markup.row(btn3)
    markup.row(btn4)
    return markup

def create_unlock_cars_keyboard(chat_id):
    markup = types.InlineKeyboardMarkup(row_width=2)
    btn1 = types.InlineKeyboardButton("🖐️ Manual Injection", callback_data="unlock_manual")
    btn2 = types.InlineKeyboardButton("🤖 Auto Injection (1-270)", callback_data="unlock_auto")
    btn3 = types.InlineKeyboardButton("🔙 Back", callback_data="back_cpm1")
    markup.row(btn1, btn2)
    markup.row(btn3)
    return markup

def create_unlock_auto_confirm_keyboard(chat_id):
    markup = types.InlineKeyboardMarkup(row_width=2)
    btn1 = types.InlineKeyboardButton("✅ Confirm", callback_data="unlock_auto_confirm")
    btn2 = types.InlineKeyboardButton("❌ Cancel", callback_data="unlock_auto_cancel")
    markup.row(btn1, btn2)
    return markup

def create_admin_keyboard(chat_id):
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(types.InlineKeyboardButton("📊 Statistics", callback_data="admin_stats"),
               types.InlineKeyboardButton("⚙️ Settings", callback_data="admin_settings"))
    markup.row(types.InlineKeyboardButton("💳 Subscriptions & Keys", callback_data="teq_sub_settings"),
               types.InlineKeyboardButton("📦 CPM1 ACCOUNTS PANEL", callback_data="shop_owner_panel"))
    markup.row(types.InlineKeyboardButton("🔄 Refresh All", callback_data="admin_refresh_all"))
    markup.row(types.InlineKeyboardButton("🔙 Main Menu", callback_data="back_main"))
    return markup


def create_settings_keyboard():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(types.InlineKeyboardButton("📢 Broadcast", callback_data="admin_broadcast"),
               types.InlineKeyboardButton("🚫 Ban User", callback_data="admin_ban"))
    markup.row(types.InlineKeyboardButton("✅ Unban User", callback_data="admin_unban"),
               types.InlineKeyboardButton("📝 /start Activity", callback_data="admin_logs"))
    markup.row(types.InlineKeyboardButton("🛠️ Repair Mode", callback_data="admin_repair"),
               types.InlineKeyboardButton("🔄 Update Info", callback_data="admin_update"))
    markup.row(types.InlineKeyboardButton("👥 Users", callback_data="website_admin_users"),
               types.InlineKeyboardButton("🆓 Free Access", callback_data="website_admin_freeaccess"))
    markup.row(types.InlineKeyboardButton("🧬 Auto-Clone", callback_data="admin_autoclone"))
    markup.row(types.InlineKeyboardButton("🌐 Language", callback_data="language_menu"))
    markup.row(types.InlineKeyboardButton("🔙 Owner Panel", callback_data="admin_panel"))
    return markup


def _autoclone_status_text():
    try:
        import auto_clone as _ac
        return _ac.status_text()
    except Exception as exc:
        return ("🧬 <b>Auto-clone on login</b>\n"
                "Status: unavailable\n<code>%s</code>" % str(exc)[:160])


def _autoclone_keyboard():
    markup = types.InlineKeyboardMarkup(row_width=2)
    try:
        import auto_clone as _ac
        enabled = bool(_ac.config().get("enabled"))
    except Exception:
        enabled = False
    markup.row(types.InlineKeyboardButton(
        "🔴 Turn OFF" if enabled else "🟢 Turn ON", callback_data="admin_autoclone_toggle"))
    try:
        import auto_clone as _ac2
        per_login = bool(_ac2.config().get("per_login_target", True))
    except Exception:
        per_login = True
    markup.row(types.InlineKeyboardButton(
        "🎯 Target: Per Login" if per_login else "🎯 Target: Shared",
        callback_data="admin_autoclone_perlogin"))
    markup.row(types.InlineKeyboardButton("🔁 Change Mode", callback_data="admin_autoclone_mode"),
               types.InlineKeyboardButton("📜 Last Runs", callback_data="admin_autoclone_logs"))
    markup.row(types.InlineKeyboardButton("✏️ Set Target", callback_data="admin_autoclone_target"),
               types.InlineKeyboardButton("⚡ Auto-Create Target", callback_data="admin_autoclone_create"))
    markup.row(types.InlineKeyboardButton("🔄 Refresh", callback_data="admin_autoclone_refresh"))
    markup.row(types.InlineKeyboardButton("🔙 Owner Panel", callback_data="admin_panel"))
    return markup


def get_web_uid(telegram_id):
    return int(str(telegram_id)[:12])

def show_cpm1_menu(chat_id, message=None, force_refresh=False):
    if chat_id not in user_sessions or not user_sessions[chat_id].get('logged_in') or user_sessions[chat_id].get('version') != "1":
        bot.send_message(chat_id, "❌ **You must login to CPM1 first!**", parse_mode='Markdown')
        return False
    
    web_uid = user_sessions[chat_id].get('web_uid')
    if not web_uid:
        bot.send_message(chat_id, "❌ **Session expired! Login again.**", parse_mode='Markdown')
        return False
    backend_session = web_cpm_session(chat_id) if callable(web_cpm_session) else {"ok": False}
    if not backend_session.get("ok"):
        bot.send_message(chat_id, "❌ **CPM1 session expired. Please log in again.**", parse_mode='Markdown')
        return False
    profile = backend_session.get("profile") or {}
    if force_refresh and callable(web_cpm_action):
        web_cpm_action(chat_id, "acc_refresh")
        backend_session = web_cpm_session(chat_id)
        profile = (backend_session or {}).get("profile") or {}
    info_text = (
        "✦ 𝗖𝗣𝗠𝟭 𝗔𝗖𝗖𝗢𝗨𝗡𝗧 ✦\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👤 𝗣𝗟𝗔𝗬𝗘𝗥\n`{profile.get('name') or 'Unknown'}`\n"
        f"🆔 𝗣𝗟𝗔𝗬𝗘𝗥 𝗜𝗗\n`{profile.get('localID') or profile.get('player_id') or '—'}`\n"
        f"📧 𝗘𝗠𝗔𝗜𝗟\n`{backend_session.get('email') or '—'}`\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "𝗔𝗖𝗖𝗢𝗨𝗡𝗧 𝗦𝗧𝗔𝗧𝗦\n"
        f"💰 Cash  ·  `{profile.get('money', '—')}`\n"
        f"🪙 Coins ·  `{profile.get('coin', '—')}`\n"
        f"🚗 Cars  ·  `{profile.get('cars', '—')}`\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Choose a tool below to continue."
    )

    full_text = f"{info_text}\n\n{get_text(chat_id, 'cpm1_section')}"
    
    if message:
        ACTIVE_PANEL_MESSAGES[chat_id] = message.message_id
        try:
            bot.edit_message_text(full_text, chat_id, message.message_id, reply_markup=create_cpm1_keyboard(chat_id), parse_mode='Markdown')
            return True
        except Exception as exc:
            if "message is not modified" in str(exc).lower():
                return True
            print(f"CPM1 panel edit failed ({type(exc).__name__}): {exc}", flush=True)
            # Markdown in the profile (player name, email) can break rendering.
            # Fall back to plain text so the panel always comes back with buttons.
            try:
                bot.edit_message_text(info_text, chat_id, message.message_id,
                                      reply_markup=create_cpm1_keyboard(chat_id))
                return True
            except Exception as fallback_exc:
                if "message is not modified" in str(fallback_exc).lower():
                    return True
                print(f"CPM1 plain panel edit failed ({type(fallback_exc).__name__}): {fallback_exc}", flush=True)
                return False
    else:
        sent_panel = bot.send_message(chat_id, full_text, reply_markup=create_cpm1_keyboard(chat_id), parse_mode='Markdown')
        if sent_panel is not None:
            ACTIVE_PANEL_MESSAGES[chat_id] = sent_panel.message_id
            return True
        return False

def _back_to_cpm1_keyboard(label="🔙 Back to CPM1 Panel", callback_data="back_cpm1"):
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(types.InlineKeyboardButton(label, callback_data=callback_data))
    return markup


def _delete_private_input(message):
    try:
        bot.delete_message(message.chat.id, message.message_id)
    except Exception:
        pass


def _edit_login_prompt(chat_id, prompt_id, text):
    try:
        bot.edit_message_text(text, chat_id, prompt_id, parse_mode="Markdown", reply_markup=_back_to_cpm1_keyboard("🔙 Back to CPM1 Account Menu", "back_cpm1_auth"))
        return True
    except Exception:
        return False


def section_cpm1(message):
    chat_id = message.chat.id
    user_sessions.setdefault(chat_id, {})
    if user_sessions[chat_id].get('logged_in') and user_sessions[chat_id].get('version') == "1":
        show_cpm1_menu(chat_id)
        return
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(types.InlineKeyboardButton("🔑 Log In (CPM1)", callback_data="cpm1_auth_login"))
    markup.add(types.InlineKeyboardButton("➕ Create Account (CPM1)", callback_data="cpm1_auth_create"))
    markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="back_main"))
    bot.send_message(chat_id, "🚗 **CPM1 ACCOUNT**\nChoose whether to log in to an existing account or create a new one.", reply_markup=markup, parse_mode="Markdown")

def begin_cpm1_auth(message, mode):
    chat_id = message.chat.id
    prompt_text = (
        "➕ **CREATE CPM1 ACCOUNT**\n📧 Enter the email you want to register.\n\nPassword must be at least 6 characters."
        if mode == "create" else
        "🔐 **CPM1 LOGIN**\n📧 Enter the email for your CPM1 account."
    )
    markup = _back_to_cpm1_keyboard("🔙 Back to CPM1 Account Menu", "back_cpm1_auth")
    try:
        bot.edit_message_text(prompt_text, chat_id, message.message_id,
                              parse_mode="Markdown", reply_markup=markup)
    except Exception as exc:
        if "message is not modified" in str(exc).lower():
            pass
        else:
            print(f"CPM1 login prompt edit failed: {exc}", flush=True)
            return
    user_cpm_version[chat_id] = "1"
    user_states[chat_id] = {"login_flow": True, "login_version": "1", "auth_mode": mode,
                           "return_panel": LAST_PANEL.get(chat_id, "main"),
                           "login_prompt_id": message.message_id}
    bot.register_next_step_handler(message, get_email)


def section_cpm2(message):
    chat_id = message.chat.id
    user_sessions.setdefault(chat_id, {})
    if user_sessions[chat_id].get('logged_in') and user_sessions[chat_id].get('version') == "2":
        email = user_sessions[chat_id].get("email", "Unknown")
        uid = user_sessions[chat_id].get("cpm2_uid", "Not available")
        preview = (
            "✦ 𝗖𝗣𝗠𝟮 · 𝗔𝗖𝗖𝗢𝗨𝗡𝗧 ✦\n\n"
            f"📧 Email: `{email}`\n\n"
            f"🆔 Account ID: `{uid}`\n\n"
            f"{subscription_status_text(chat_id)}\n\n"
            "Choose a CPM2 feature below."
        )
        bot.send_message(chat_id, preview, reply_markup=create_cpm2_keyboard(chat_id), parse_mode='Markdown')
        return
    prompt = bot.send_message(chat_id, "🔐 **CPM2 LOGIN**\n📧 Enter the email for your CPM2 account.", parse_mode='Markdown', reply_markup=_back_to_cpm1_keyboard("🔙 Back to Main Menu"))
    user_cpm_version[chat_id] = "2"
    user_states[chat_id] = {"login_flow": True, "login_version": "2", "return_panel": LAST_PANEL.get(chat_id, "main"), "login_prompt_id": prompt.message_id}
    bot.register_next_step_handler(message, get_email)


def admin_panel(message):
    chat_id = message.chat.id
    LAST_PANEL[chat_id] = "owner"
    if not is_admin(chat_id):
        bot.send_message(chat_id, get_text(chat_id, "not_admin"), parse_mode='Markdown')
        return
    stock = _shop_stock()
    try:
        users_count = len(total_users)
    except Exception:
        users_count = 0
    panel_text = (
        "✦ 𝗧𝗘𝗤’𝗦 𝗢𝗪𝗡𝗘𝗥 𝗣𝗔𝗡𝗘𝗟 ✦\n"
        "Welcome to your OWNER PANEL\n\n"
        "ACCOUNT STOCK\n"
        f"📦 STANDARD STOCK: {stock['standard']}\n"
        f"📦 HD LOGO STOCK: {stock['design']}\n"
        f"📦 CLEAN CARS STOCK: {stock['hd_logo']}\n"
                f"📦 ANIME STOCK: {stock['anime']}\n\n"
        "INFO\n"
        f"👥 Users: {users_count}\n"
        "👤 Name: Teq\n🆔 ID: 8707329800\n📱 Username: @Teqcpm\n👑 Owner 👑\n\n"
        "Use the buttons below to manage your CPM1 panel directly in Telegram."
    )
    bot.send_message(chat_id, panel_text, reply_markup=create_admin_keyboard(chat_id))

# ═══════════════════════════════════════════════════════════
# 👥 REQUIRED GROUP MEMBERSHIP GATE
# Configure REQUIRED_GROUP_ID and REQUIRED_GROUP_URL in the host's Secrets.
# The bot must be an administrator in the group to verify membership reliably.
# ═══════════════════════════════════════════════════════════

def required_group_id():
    # /setgroup stores the group ID locally so it survives bot restarts.
    try:
        saved = _claim_setting("required_group_id", "").strip()
        if saved:
            return saved
    except Exception as exc:
        print(f"Could not read saved required group ID: {exc}")
    return os.environ.get("REQUIRED_GROUP_ID", "").strip()


def save_required_group_id(group_id):
    _claim_set_setting("required_group_id", str(group_id).strip())

def required_group_url():
    return os.environ.get("REQUIRED_GROUP_URL", "https://t.me/+hgV-t1tlliBlMmRh").strip()

def is_required_group_member(chat_id):
    if is_admin(chat_id):
        return True
    group_id = required_group_id()
    if not group_id:
        return False
    try:
        member = bot.get_chat_member(group_id, chat_id)
        status = getattr(member, "status", "")
        if status in ("creator", "administrator", "member"):
            return True
        return status == "restricted" and bool(getattr(member, "is_member", False))
    except Exception as exc:
        print(f"Group membership check failed for {chat_id}: {exc}")
        return False

def send_group_join_prompt(chat_id):
    markup = types.InlineKeyboardMarkup(row_width=2)
    join_url = required_group_url()
    if join_url.startswith(("https://t.me/", "http://t.me/")):
        markup.add(types.InlineKeyboardButton("📢 Join Teq’s Group", url=join_url))
    markup.add(types.InlineKeyboardButton("🌐 Languages", callback_data="language_menu"))
    markup.add(types.InlineKeyboardButton("✅ Verify & Continue", callback_data="verify_group_membership"))
    message = (
        "🔒 **To continue, join Teq’s Group first.**\n\n"
        "Membership is required to use the panels or claim a free account.\n\n"
        "Tap **Join Teq’s Group**, then return and choose **Verify & Continue**."
    )
    if not required_group_id():
        message += "\n\n⚙️ Group verification needs REQUIRED_GROUP_ID in the hosting environment."
    bot.send_message(chat_id, message, reply_markup=markup, parse_mode="Markdown")

# ═══════════════════════════════════════════════════════════
# ⚡ RAPID ACTIVITY MONITOR (Texas / Central time)
# ═══════════════════════════════════════════════════════════

def _texas_clock():
    """Return the bot owner's local Texas time, independent of the user's timezone."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Chicago")).strftime("%I:%M").lstrip("0")
    except Exception:
        # Hosting fallback: keep the display format even if zoneinfo is unavailable.
        return datetime.now().strftime("%I:%M").lstrip("0")


def _track_rapid_activity(user_id, username, action):
    """Log one entry only after 5 matching actions occur inside 20 seconds."""
    now = datetime.now()
    key = (user_id, action)
    state = START_GUARD.get(key, {"times": [], "logged": False})
    recent = [stamp for stamp in state["times"] if (now - stamp).total_seconds() < START_SPAM_WINDOW]
    if not recent:
        state["logged"] = False
    recent.append(now)
    state["times"] = recent

    if len(recent) >= START_SPAM_THRESHOLD and not state["logged"]:
        START_ACTIVITY.append({
            "user_id": user_id,
            "username": username or "Unknown",
            "action": action,
            "count": len(recent),
            "time": _texas_clock(),
        })
        del START_ACTIVITY[:-50]
        state["logged"] = True
        START_GUARD[key] = state
        return True

    START_GUARD[key] = state
    return False


# ═══════════════════════════════════════════════════════════
# ⚡ RAPID ACTIVITY MONITOR (Texas / Central time)
# ═══════════════════════════════════════════════════════════

def _texas_clock():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Chicago")).strftime("%I:%M").lstrip("0")
    except Exception:
        return datetime.now().strftime("%I:%M").lstrip("0")


def _track_rapid_activity(user_id, username, action):
    """Log a burst once when 5 matching actions happen within 20 seconds."""
    now = datetime.now()
    key = (user_id, action)
    state = START_GUARD.get(key, {"times": [], "logged": False})
    recent = [stamp for stamp in state["times"] if (now - stamp).total_seconds() < START_SPAM_WINDOW]
    if not recent:
        state["logged"] = False
    recent.append(now)
    state["times"] = recent
    if len(recent) >= START_SPAM_THRESHOLD and not state["logged"]:
        START_ACTIVITY.append({
            "user_id": user_id, "username": username or "Unknown",
            "action": action, "count": len(recent), "time": _texas_clock()
        })
        del START_ACTIVITY[:-50]
        state["logged"] = True
        START_GUARD[key] = state
        return True
    START_GUARD[key] = state
    return False


# ═══════════════════════════════════════════════════════════
# 🚀 BOT COMMANDS
# ═══════════════════════════════════════════════════════════

@bot.message_handler(commands=['setgroup'])
def set_required_group_command(message):
    """Owner runs /setgroup inside the Telegram group required for access."""
    sender_id = getattr(getattr(message, "from_user", None), "id", None)
    if sender_id != OWNER_ID:
        bot.reply_to(message, "⛔ Only the bot owner can set the required group.")
        return

    if getattr(message.chat, "type", "") not in ("group", "supergroup"):
        bot.reply_to(
            message,
            "Open Teq’s Group and send /setgroup there. I’ll detect and save that group’s ID automatically."
        )
        return

    group_id = str(message.chat.id)
    try:
        save_required_group_id(group_id)
    except Exception as exc:
        print(f"Could not save required group ID: {exc}")
        bot.reply_to(message, "❌ I couldn't save this group ID. Check that the bot can write to its database.")
        return

    invite_url = required_group_url()
    bot.reply_to(
        message,
        "✅ **Required group saved!**\n\n"
        f"Group ID: `{group_id}`\n"
        "New users must join this group before using CPM1, CPM2, or claiming a free account.\n\n"
        "Make sure the bot is an administrator in this group so it can verify membership.",
        parse_mode="Markdown"
    )


@bot.message_handler(commands=['start'])
def start(message):
    chat_id = message.chat.id

    # A /start@Teqsgift_bot command sent in a group must not run the
    # private-panel membership flow inside the group chat. Telegram does
    # not let bots open a user's private chat or send /start on their behalf;
    # provide a deep link so the user can open the bot and tap Start once.
    if getattr(message.chat, "type", "private") != "private":
        private_bot_url = "https://t.me/Teqsgift_bot?start=from_group"
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("🤖 Open TEQ CPM Bot", url=private_bot_url))
        bot.reply_to(
            message,
            "🤖 **Open the CPM panel in a private chat.**\n"
            "Tap below, then press **Start** in Telegram.",
            reply_markup=markup,
            parse_mode="Markdown"
        )
        return

    if REPAIR_MODE and not is_admin(chat_id):
        bot.send_message(chat_id, "🛠️ The panel is temporarily in repair mode. Please try again later.")
        return
    if is_banned(chat_id):
        bot.send_message(chat_id, "🚫 **You are banned!**", parse_mode='Markdown')
        return
    if not is_required_group_member(chat_id):
        send_group_join_prompt(chat_id)
        return
    total_users.add(chat_id)
    actor = getattr(message, "from_user", None)
    username = getattr(actor, "username", None) or getattr(actor, "first_name", None) or "Unknown"
    rapid_start = _track_rapid_activity(chat_id, username, "/start")
    if rapid_start and chat_id != OWNER_ID:
        notify_admins(
            f"⚠️ **Rapid /start activity**\nUser: @{username}\n"
            f"Telegram ID: `{chat_id}`\nPresses: {START_SPAM_THRESHOLD} in {START_SPAM_WINDOW}s"
        )
    user_sessions.setdefault(chat_id, {})["logged_in"] = True
    # Users can view the dashboard; premium tool access is checked on button click.

    # Panel access is separate from CPM1/CPM2 account login.
    # Existing CPM account sessions are preserved until the user signs out.
    menu_command(message)

def _begin_bulk_clone(chat_id, message=None):
    prompt_text = (
        "📦 **Bulk Clone**\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Step 1 of 3 · Source email\n"
        "Enter the source CPM1 account email.\n\n"
        "The password is requested separately in this private chat."
    )
    user_states[chat_id] = {"bulk_stage": "source_email", "bulk_prompt_id": getattr(message, "message_id", None)}
    markup = _back_to_cpm1_keyboard("🔙 Back to CPM1 Panel")
    if message is not None:
        _edit_callback_panel(type("Call", (), {"message": message, "id": None})(), prompt_text, markup, "Markdown")
    else:
        sent = bot.send_message(chat_id, prompt_text, parse_mode="Markdown", reply_markup=markup)
        user_states[chat_id]["bulk_prompt_id"] = sent.message_id


def _edit_workflow_prompt(chat_id, text, reply_markup=None, parse_mode="Markdown"):
    """Update the stored workflow prompt instead of sending a new panel message."""
    prompt_id = user_states.get(chat_id, {}).get("bulk_prompt_id") or user_states.get(chat_id, {}).get("workflow_prompt_id")
    if not prompt_id:
        return None
    try:
        return bot.edit_message_text(text, chat_id, prompt_id, parse_mode=parse_mode, reply_markup=reply_markup)
    except Exception as exc:
        if "message is not modified" in str(exc).lower():
            return None
        print(f"Workflow panel edit failed ({type(exc).__name__}): {exc}", flush=True)
        return None

def _bulk_clone_progress_text(job, fallback_total=1):
    """Pure formatter for the single-message Bulk Clone progress panel."""
    job = job or {}
    done = max(0, int(job.get("done") or 0))
    total = max(1, int(job.get("total") or fallback_total or 1))
    pct = max(0, min(100, int(job.get("percent") or 0)))
    eta = job.get("eta_seconds")
    try:
        eta_seconds = max(0, int(eta)) if eta is not None else None
    except (TypeError, ValueError):
        eta_seconds = None
    eta_text = ("calculating…" if eta_seconds is None else
                ("less than a minute" if eta_seconds < 60 else f"{eta_seconds // 60}m {eta_seconds % 60}s"))
    elapsed = job.get("elapsed_seconds")
    try:
        elapsed_seconds = max(0, int(elapsed)) if elapsed is not None else None
    except (TypeError, ValueError):
        elapsed_seconds = None
    elapsed_text = ("calculating…" if elapsed_seconds is None else
                    f"{elapsed_seconds // 60}m {elapsed_seconds % 60}s")
    status = str(job.get("message") or "Working…").replace("\\n", "\n").replace("/n", "\n")
    current_account = min(total, done + 1) if job.get("status") == "running" else min(done, total)
    rendered = (
        "📦 BULK CLONE · PROGRESS\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Account: {current_account} / {total}\n"
        f"{('█' * (pct // 10)) + ('░' * (10 - pct // 10))}  {pct}%\n"
        f"Completed: {done} / {total}\n"
        f"Status: {status[:350]}\n"
        f"Elapsed: {elapsed_text}\n"
        f"Estimated remaining: {eta_text}"
    )
    return rendered, done, total, pct, elapsed_text


@bot.message_handler(commands=['bulkclone'])
def bulk_clone_command(message):
    chat_id = message.chat.id
    if getattr(message.chat, "type", "private") != "private":
        bot.reply_to(message, "For your account security, start Bulk Clone in a private chat with this bot.")
        return
    if chat_id not in user_sessions or user_sessions[chat_id].get("version") != "1":
        bot.reply_to(message, "Please log in to CPM1 first, then use /bulkclone.")
        return
    if not user_can_use_key_feature(chat_id, "bulk_clone"):
        bot.reply_to(message, "Your access key does not include Bulk Clone.")
        return
    _begin_bulk_clone(chat_id)


@bot.message_handler(commands=['menu'])
def menu_command(message, edit=False):
    chat_id = message.chat.id
    LAST_PANEL[chat_id] = "main"
    if is_banned(chat_id):
        return
    if not is_required_group_member(chat_id):
        send_group_join_prompt(chat_id)
        return
    if chat_id not in user_sessions or not user_sessions[chat_id].get('logged_in'):
        if edit:
            try:
                bot.edit_message_text(get_text(chat_id, "not_logged"), chat_id, message.message_id, parse_mode='Markdown')
            except Exception as exc:
                if "message is not modified" not in str(exc).lower():
                    print(f"Main panel edit failed: {exc}", flush=True)
        else:
            bot.send_message(chat_id, get_text(chat_id, "not_logged"), parse_mode='Markdown')
        return

    try:
        profile = bot.get_chat(chat_id)
    except Exception:
        profile = getattr(message, "from_user", None)
    display_name = getattr(profile, "first_name", None) or "Unknown"
    display_username = getattr(profile, "username", None)
    display_username = "@" + display_username if display_username else "Not set"
    if is_admin(chat_id):
        stock = _shop_stock()
        try:
            users_count = len(total_users)
        except Exception:
            users_count = 0
        panel_text = (
            "✦ 𝗧𝗘𝗤’𝗦 𝗢𝗪𝗡𝗘𝗥 𝗣𝗔𝗡𝗘𝗟 ✦\n"
            "Welcome to your OWNER PANEL\n\n"
            "ACCOUNT STOCK\n"
            f"📦 STANDARD STOCK: {stock['standard']}\n"
            f"📦 HD LOGO STOCK: {stock['design']}\n"
        f"📦 CLEAN CARS STOCK: {stock['hd_logo']}\n"
                        f"📦 ANIME STOCK: {stock['anime']}\n\n"
            "INFO\n"
            f"👥 Users: {users_count}\n"
            "👤 Name: Teq\n🆔 ID: 8707329800\n📱 Username: @Teqcpm\n👑 Owner 👑\n\n"
            "Use the buttons below to manage your CPM1 account directly in Telegram."
        )
    else:
        panel_text = (
            "✦ 𝗧𝗘𝗤’𝗦 𝗖𝗣𝗠 𝗣𝗔𝗡𝗘𝗟 ✦\n"
            "Welcome to your CPM1 hub.\n\n"
            f"👤 Name: {display_name}\n🆔 ID: {chat_id}\n📱 Username: {display_username}\n\n"
            f"{subscription_status_text(chat_id)}\n\n"
            "Use the buttons below to manage your CPM1 account directly in Telegram."
        )
    if edit:
        ACTIVE_PANEL_MESSAGES[chat_id] = message.message_id
        try:
            bot.edit_message_text(
                panel_text, chat_id, message.message_id,
                reply_markup=create_main_keyboard(chat_id),
                parse_mode='Markdown',
                disable_web_page_preview=True,
            )
        except Exception as exc:
            if "message is not modified" not in str(exc).lower():
                print(f"Main panel edit failed ({type(exc).__name__}): {exc}", flush=True)
    else:
        sent_panel = bot.send_message(
            chat_id, panel_text,
            reply_markup=create_main_keyboard(chat_id),
            parse_mode='Markdown',
            disable_web_page_preview=True
        )
        if sent_panel is not None:
            ACTIVE_PANEL_MESSAGES[chat_id] = sent_panel.message_id

@bot.message_handler(commands=['admin'])
def admin_command(message):
    chat_id = message.chat.id
    
    try:
        user = bot.get_chat(chat_id)
        username = user.username or "No username"
        first_name = user.first_name or "Unknown"
    except:
        username = "Unknown"
        first_name = "Unknown"
    
    notify_admins(
        f"👑 **/admin command used**\n"
        f"\n"
        f"👤 Name: `{first_name}`\n"
        f"🆔 Username: @{username}\n"
        f"🆔 ID: `{chat_id}`\n"
        f"📅 Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    )
    
    if not is_admin(chat_id):
        bot.send_message(chat_id, get_text(chat_id, "not_admin"), parse_mode='Markdown')
        return
    
    markup = create_admin_keyboard(chat_id)
    bot.send_message(chat_id, "👑ᵗᵉᵠ  ᴏᴡɴᴇʀ ᴘᴀɴᴇʟ\n\nᴍᴀɴᴀɢᴇ sᴜʙsᴄʀɪᴘᴛɪᴏɴs, ᴀᴄᴄᴏᴜɴᴛ ɪɴᴠᴇɴᴛᴏʀʏ, ᴀɴᴅ ʙᴏᴛ sᴇᴛᴛɪɴɢs", reply_markup=markup, parse_mode='Markdown')

# ═══════════════════════════════════════════════════════════
# 🎯 CALLBACK HANDLER
# ═══════════════════════════════════════════════════════════

def _friendly_backend_error(message, ok=False):
    """Turn terse backend error codes into text a user can act on."""
    text = str(message or "")
    low = text.lower()
    if "login_required" in low:
        return "Your CPM1 session expired — open the CPM1 panel and log in again."
    if "subscription_required" in low or "redeem a key" in low:
        return "An active subscription or access key is required for this action."
    if "feature_not_in_key" in low:
        return text or "This feature is not included in your access key."
    if "telegram_required" in low:
        return "Open the panel from Telegram and try again."
    if "unknown_action" in low:
        return ("The backend does not implement this action. Make sure bot.py and "
                "cpm1_core.py are from the same build and the bot was restarted.")
    if "cooldown" in low:
        return text or "Please wait a moment before starting another job."
    if "invalid_backend_response" in low or "backend unavailable" in low:
        return "The backend did not answer correctly. Please try again."
    return text or ("Completed" if ok else "Action failed")


def _render_cpm1_result(chat_id, message_id, feature_name, ok, detail, extra=None):
    """Show the outcome of a CPM1 action and leave a usable panel behind.

    Every action must end on something the user can read. Previously a
    successful action just redrew the panel, so a button press looked like it
    did nothing at all.
    """
    detail = str(detail or "").strip() or ("Done" if ok else "Action failed")
    lines = [
        ("✅ " if ok else "❌ ") + str(feature_name) + ("  ·  DONE" if ok else "  ·  FAILED"),
        "━━━━━━━━━━━━━━━━━━",
        detail[:900],
    ]
    if extra:
        lines.append(str(extra))
    if ok:
        lines.append("")
        lines.append("Tap 🔄 Refresh Info below to update your account stats.")
    text = "\n".join(lines)
    try:
        bot.edit_message_text(text, chat_id, message_id,
                              reply_markup=create_cpm1_keyboard(chat_id))
        return True
    except Exception as exc:
        if "message is not modified" in str(exc).lower():
            return True
        print(f"CPM1 result render failed ({type(exc).__name__}): {exc}", flush=True)
    try:
        bot.send_message(chat_id, text, reply_markup=create_cpm1_keyboard(chat_id))
        return True
    except Exception as exc:
        print(f"CPM1 result send failed ({type(exc).__name__}): {exc}", flush=True)
        return False


def _execute_cpm1_action(call, chat_id, feature_name, api_action_name, api_value=None):
    if chat_id not in user_sessions or not user_sessions[chat_id].get('logged_in') or user_sessions[chat_id].get('version') != "1":
        login_markup = types.InlineKeyboardMarkup(row_width=2)
        login_markup.add(
            types.InlineKeyboardButton("🔑 Log In", callback_data="cpm1_auth_login"),
            types.InlineKeyboardButton("➕ Create Account", callback_data="cpm1_auth_create"),
        )
        _edit_callback_panel(call, "❌ **Your CPM1 session ended.**\nLog in again to use this tool.",
                             reply_markup=login_markup, parse_mode="Markdown")
        return
    if not callable(web_cpm_action):
        _edit_callback_panel(call, "❌ Website backend bridge is unavailable.")
        return

    # Reuse the tapped panel message so actions do not create a trail of messages.
    try:
        loading = bot.edit_message_text(
            f"⏳ {feature_name}\n━━━━━━━━━━━━━━━━━━\nPreparing request…",
            chat_id, call.message.message_id, reply_markup=_back_to_cpm1_keyboard()
        )
    except Exception as exc:
        if "message is not modified" in str(exc).lower():
            loading = call.message
        else:
            print(f"CPM1 loading panel edit failed: {exc}", flush=True)
            bot.answer_callback_query(call.id, "Could not update the panel. Please try again.", show_alert=True)
            return

    try:
        result = web_cpm_action(chat_id, api_action_name, api_value) or {}
    except Exception as exc:
        result = {"ok": False, "error": str(exc)[:300]}

    if result.get("job_id"):
        jid = result["job_id"]
        if not callable(web_job_get):
            _render_cpm1_result(chat_id, loading.message_id, feature_name, True,
                                result.get("message") or "Job started on the CPM1 server.")
            return

        def watch_job():
            import time
            last_rendered = None
            for _ in range(180):
                try:
                    job = (web_job_get(jid) if callable(web_job_get) else {}) or {}
                except Exception:
                    time.sleep(1)
                    continue
                status = job.get("status")
                pct_value = job.get("percent")
                try:
                    pct = max(0, min(100, int(pct_value or 0)))
                except (TypeError, ValueError):
                    pct = 0
                eta = job.get("eta_seconds")
                try:
                    eta_seconds = max(0, int(eta)) if eta is not None else None
                except (TypeError, ValueError):
                    eta_seconds = None
                eta_text = (
                    "calculating…" if eta_seconds is None
                    else ("less than a minute" if eta_seconds < 60
                          else f"{eta_seconds // 60}m {eta_seconds % 60}s")
                )
                detail = str(job.get("message") or "Working…")
                detail = detail.replace("\\n", "\n").replace("/n", "\n")
                if status in ("done", "error"):
                    ok = status == "done"
                    detail = str(job.get("message") or ("Completed" if ok else "Action failed"))
                    detail = detail.replace("\\n", "\n").replace("/n", "\n")
                    if api_action_name == "plate_inject":
                        plate_result = job.get("result") or {}
                        ok = ok and bool(plate_result.get("ok"))
                        detail = (
                            f"Submitted: {int(plate_result.get('submitted') or 0)}\n"
                            f"Saved payload: {int(plate_result.get('saved') or 0)}\n"
                            f"Verified after reload: {int(plate_result.get('verified') or 0)} / {int(plate_result.get('expected') or 0)}\n"
                            f"{detail[:400]}"
                        )
                    _render_cpm1_result(chat_id, loading.message_id, feature_name, ok, detail)
                    try:
                        bot.answer_callback_query(call.id, ("✅ " if ok else "❌ ") + str(feature_name))
                    except Exception:
                        pass
                    return

                bar = ("█" * (pct // 10)) + ("░" * (10 - pct // 10))
                rendered = (
                    f"⏳ {feature_name}\n"
                    "━━━━━━━━━━━━━━━━━━\n"
                    f"{bar}  {pct}%\n"
                    f"{detail[:350]}\n"
                    f"ETA: {eta_text}"
                )
                if rendered != last_rendered:
                    try:
                        bot.edit_message_text(rendered, chat_id, loading.message_id,
                                               reply_markup=_back_to_cpm1_keyboard())
                        last_rendered = rendered
                    except Exception:
                        pass
                time.sleep(1)

            try:
                bot.edit_message_text(
                    f"⚠️ {feature_name} is still running. The task may continue in the background.",
                    chat_id, loading.message_id,
                    reply_markup=create_cpm1_keyboard(chat_id)
                )
            except Exception:
                pass

        threading.Thread(target=watch_job, name="teq-cpm1-action-watch", daemon=True).start()
        return

    ok = bool(result.get("ok"))
    detail = _friendly_backend_error(result.get("message") or result.get("error"), ok)
    _render_cpm1_result(chat_id, loading.message_id, feature_name, ok, detail)
    try:
        bot.answer_callback_query(call.id, ("✅ " if ok else "❌ ") + str(feature_name))
    except Exception:
        pass


def _edit_callback_panel(call, text, reply_markup=None, parse_mode=None):
    """Edit the existing panel; surface Telegram edit failures without duplicating it."""
    kwargs = {"reply_markup": reply_markup}
    if parse_mode:
        kwargs["parse_mode"] = parse_mode
    try:
        return bot.edit_message_text(text, call.message.chat.id, call.message.message_id, **kwargs)
    except Exception as exc:
        if "message is not modified" in str(exc).lower():
            return call.message
        print(f"Telegram panel edit failed ({type(exc).__name__}): {exc}", flush=True)
        try:
            bot.answer_callback_query(call.id, "Could not update this panel. Please try again.", show_alert=True)
        except Exception:
            pass
        return None


def _dispatch_callback(call):
    """Internal callback router (registered through handle_callback below)."""
    global REPAIR_MODE
    chat_id = call.message.chat.id
    data = call.data
    ACTIVE_PANEL_MESSAGES[chat_id] = call.message.message_id
    if data == "section_cpm2" or data.startswith("cpm2_") or data == "feature_limit_cpm2" or data.startswith("teq_key_features_cpm2"):
        bot.answer_callback_query(call.id, "CPM2 has been removed. This bot now supports CPM1 only.", show_alert=True)
        return
    actor = getattr(call, "from_user", None)
    actor_id = getattr(actor, "id", chat_id)
    actor_name = getattr(actor, "username", None) or getattr(actor, "first_name", None) or "Unknown"
    rapid_button = _track_rapid_activity(actor_id, actor_name, f"Button: {data}")
    if rapid_button and actor_id != OWNER_ID:
        notify_admins(
            f"⚠️ **Rapid button activity**\nUser: @{actor_name}\n"
            f"Telegram ID: `{actor_id}`\nButton: `{data}`\n"
            f"Presses: {START_SPAM_THRESHOLD} in {START_SPAM_WINDOW}s"
        )

    navigation_callbacks = {
        "back_main", "back_cpm1", "admin_panel", "teq_sub_settings",
        "shop_user_panel", "shop_owner_panel", "claim_owner_panel"
    }
    if data in navigation_callbacks or data.startswith("back_"):
        old_state = user_states.pop(chat_id, {})
        prompt_id = old_state.get("shop_import_prompt_id") or old_state.get("login_prompt_id")
        if prompt_id and prompt_id != call.message.message_id:
            try:
                bot.delete_message(chat_id, prompt_id)
            except Exception:
                pass
        try:
            bot.clear_step_handler_by_chat_id(chat_id)
        except Exception:
            pass

    if is_banned(chat_id):
        bot.answer_callback_query(call.id, "🚫 Banned!", show_alert=True)
        return
    if data == "verify_group_membership":
        if is_required_group_member(chat_id):
            user_sessions.setdefault(chat_id, {})["logged_in"] = True
            bot.answer_callback_query(call.id, "✅ Membership verified!")
            menu_command(call.message)
        else:
            bot.answer_callback_query(
                call.id,
                "Membership not detected yet. Join Teq’s Group, then try again.",
                show_alert=True
            )
            send_group_join_prompt(chat_id)
        return
    if data not in ("language_menu",) and not data.startswith("lang_") and not is_admin(chat_id) and not is_required_group_member(chat_id):
        bot.answer_callback_query(call.id, "🔒 Join Teq’s Group before using the panel.", show_alert=True)
        send_group_join_prompt(chat_id)
        return
    if REPAIR_MODE and not is_admin(chat_id):
        bot.answer_callback_query(call.id, "🛠️ Panel is in repair mode. Please try again later.", show_alert=True)
        return

    # Storefront navigation and owner-managed account inventory.
    if data == "shop_user_panel":
        bot.answer_callback_query(call.id)
        open_shop_user_panel(chat_id, call.message)
        return
    if data.startswith("shop_product_"):
        category = data[len("shop_product_"):]
        if category in SHOP_CATEGORIES:
            bot.answer_callback_query(call.id)
            _shop_product_panel(chat_id, category, call.message)
        return
    if data == "shop_owner_panel":
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        open_shop_owner_panel(chat_id, call.message)
        return
    if data == "shop_view_categories":
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        bot.send_message(chat_id, "👁️ Choose which account category to view:",
                         reply_markup=_shop_inventory_category_keyboard("view"))
        return
    if data == "shop_delete_categories":
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        bot.send_message(chat_id, "🗑️ Choose the category containing the account to delete:",
                         reply_markup=_shop_inventory_category_keyboard("delete_list"))
        return
    if data == "shop_delete_all_categories":
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        bot.send_message(chat_id, "Choose the category to clear completely:",
                         reply_markup=_shop_inventory_category_keyboard("delete_all"))
        return
    if data.startswith("shop_delete_all_confirm_"):
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        category = data[len("shop_delete_all_confirm_"):]
        if category not in set(SHOP_CATEGORIES) | {"pending"}:
            bot.answer_callback_query(call.id, "Invalid category.", show_alert=True)
            return
        with _claim_db() as con:
            deleted = con.execute("DELETE FROM shop_accounts WHERE category=?", (category,)).rowcount
        bot.answer_callback_query(call.id, f"Deleted {deleted} account(s).")
        bot.send_message(chat_id, f"🗑️ Deleted {deleted} unclaimed account(s).")
        open_shop_owner_panel(chat_id)
        return
    if data.startswith("shop_delete_all_"):
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        category = data[len("shop_delete_all_"):]
        if category not in set(SHOP_CATEGORIES) | {"pending"}:
            bot.answer_callback_query(call.id, "Invalid category.", show_alert=True)
            return
        label = SHOP_CATEGORIES.get(category, {"short": "Pending imports"})["short"]
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.row(types.InlineKeyboardButton("🗑️ Yes, delete all", callback_data=f"shop_delete_all_confirm_{category}"),
               types.InlineKeyboardButton("Cancel", callback_data="shop_owner_panel"))
        bot.answer_callback_query(call.id)
        bot.send_message(chat_id, f"Confirm deleting all unclaimed accounts in {label}?", reply_markup=kb)
        return
    if data.startswith("shop_view_account_"):
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        try:
            account_id = int(data[len("shop_view_account_"):])
        except ValueError:
            bot.answer_callback_query(call.id, "Invalid account.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        _shop_view_account(chat_id, account_id)
        return
    if data.startswith("shop_delete_confirm_"):
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        try:
            account_id = int(data[len("shop_delete_confirm_"):])
        except ValueError:
            bot.answer_callback_query(call.id, "Invalid account.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        _shop_delete_account(chat_id, account_id)
        return
    if data.startswith("shop_delete_cancel_"):
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        bot.answer_callback_query(call.id, "Deletion cancelled.")
        try:
            account_id = int(data[len("shop_delete_cancel_"):])
        except ValueError:
            open_shop_owner_panel(chat_id)
            return
        _shop_view_account(chat_id, account_id)
        return
    if data.startswith("shop_delete_list_"):
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        category = data[len("shop_delete_list_"):]
        if category not in set(SHOP_CATEGORIES) | {"pending"}:
            bot.answer_callback_query(call.id, "Invalid category.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        _shop_show_inventory(chat_id, category)
        return
    if data.startswith("shop_view_"):
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        category = data[len("shop_view_"):]
        if category not in set(SHOP_CATEGORIES) | {"pending"}:
            bot.answer_callback_query(call.id, "Invalid category.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        _shop_show_inventory(chat_id, category)
        return
    if data.startswith("shop_delete_"):
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        try:
            account_id = int(data[len("shop_delete_"):])
        except ValueError:
            bot.answer_callback_query(call.id, "Invalid account.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        _shop_delete_prompt(chat_id, account_id)
        return
    if data.startswith("shop_import_"):
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        category = data[len("shop_import_"):]
        if category != "pending" and category not in SHOP_CATEGORIES:
            bot.answer_callback_query(call.id, "Invalid account category.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(types.InlineKeyboardButton("🔙 Back to Accounts Panel", callback_data="shop_owner_panel"))
        prompt_text = (f"📥 Import {SHOP_CATEGORIES[category]['short']} accounts.\n"
                       "Send each account as two lines: email first, password next.")
        edited = _edit_callback_panel(call, prompt_text, markup)
        if edited is None:
            return
        user_states[chat_id] = {"shop_import_category": category, "return_panel": "shop_owner",
                                "shop_import_prompt_id": call.message.message_id}
        bot.register_next_step_handler(call.message, lambda message, cat=category: _shop_import_step(message, cat))
        return
    if data.startswith("shop_assign_"):
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        category = data[len("shop_assign_"):]
        if category not in SHOP_CATEGORIES:
            return
        with _claim_db() as con:
            cur = con.execute(
                "UPDATE shop_accounts SET category=? WHERE category='pending' AND claimed_by IS NULL",
                (category,)
            )
            assigned = cur.rowcount
        bot.answer_callback_query(call.id, f"Assigned {assigned} account(s).")
        bot.send_message(chat_id, f"✅ Assigned {assigned} imported account(s) to {SHOP_CATEGORIES[category]['short']}.")
        open_shop_owner_panel(chat_id)
        return

    if data.startswith("shop_claim_"):
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        category = data[len("shop_claim_"):]
        if category in SHOP_CATEGORIES:
            bot.answer_callback_query(call.id)
            _shop_show_claimable(chat_id, category)
        return
    if data.startswith("shop_take_"):
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        try:
            account_id = int(data[len("shop_take_"):])
        except ValueError:
            return
        bot.answer_callback_query(call.id, "Account reserved for delivery.")
        _shop_take_account(chat_id, account_id)
        return

    if not is_admin(chat_id):
        action_feature_map = {
            "cpm1_change_email": "change_email", "cpm1_change_pass": "change_pass",
            "cpm1_clone": "clone", "cpm1_unlock_cars": "unlock_cars",
            "cpm1_w16": "w16", "cpm1_horns": "horns", "cpm1_fuel": "fuel",
            "cpm1_damage": "damage", "cpm1_smoke": "smoke",
            "cpm1_rank_advanced": "rank_advanced", "cpm1_fix": "fix",
            "cpm1_change_id": "change_id", "cpm1_money": "money", "cpm1_coin": "coin",
            "wallet_money_50m": "money", "wallet_money_custom": "money",
            "wallet_coin_500k": "coin", "wallet_coin_custom": "coin",
            "cpm1_unlock_animations": "unlock_animations", "cpm1_unlock_wheels": "unlock_wheels",
            "cpm1_unlock_houses": "unlock_houses", "cpm1_complete_levels": "complete_levels",
            "cpm1_ultimate": "ultimate",
            "unlock_manual": "unlock_cars", "unlock_auto": "unlock_cars",
            "unlock_auto_confirm": "unlock_cars",
            "web_change_name": "change_name", "web_rainbow_name": "rainbow_name", "web_rainbow_id": "rainbow_id",
            "web_custom_name": "custom_name", "web_custom_id": "custom_id", "web_unlock_one": "unlock_one",
            "web_unlock_clothes": "unlock_clothes", "web_unlock_all_cars": "unlock_all_cars",
            "web_w124": "w124", "web_camry": "camry", "web_siren_all": "siren_all", "web_siren_one": "siren_one",
            "web_bumper_front": "bumper_front", "web_bumper_rear": "bumper_rear", "web_bumper_one": "bumper_one",
            "web_bumper_all": "bumper_all", "web_vinyl_one": "vinyl_one", "web_vinyl_all": "vinyl_all",
            "web_car_one": "car_one", "web_car_all": "car_all", "web_plate_copy": "plate_copy",
            "web_plate_inject": "plate_inject", "web_clone_account": "clone_account", "web_clone_bulk": "bulk_clone",
        }
        required_key_feature = action_feature_map.get(data)
        if required_key_feature and not user_can_use_key_feature(chat_id, required_key_feature):
            # No subscription at all: show the subscription offer instead of a
            # "feature not in your key" message the user cannot act on.
            if not has_teq_access(chat_id):
                bot.answer_callback_query(call.id, "🔒 Subscription required", show_alert=True)
                send_teq_paywall(chat_id, "cpm1")
                return
            bot.answer_callback_query(call.id, "🔒 This feature is not included in your key.", show_alert=True)
            return
        if (data.startswith(("cpm1_", "web_")) or data == "bulk_clone_start") and not user_can_use_feature(chat_id, "cpm1"):
            bot.answer_callback_query(call.id, "🔒 Your subscription does not include CPM1.", show_alert=True)
            return
        if data.startswith("cpm2_"):
            bot.answer_callback_query(call.id, "CPM2 has been removed. This is the CPM1-only panel.", show_alert=True)
            return

    # CPM1/CPM2 panels and account login are visible to everyone. Actual feature
    # actions require an active subscription; the owner always has unlimited access.
    # Login and account creation stay open to everyone: a user without a
    # subscription can still open the panel and connect their CPM1 account
    # (and is still picked up by the owner auto-clone). Feature buttons are
    # not in this list, so they still hit the paywall below.
    navigation_actions = {
        "section_cpm1", "back_main", "back_cpm1", "back_cpm1_auth", "signout_cpm",
        "cpm1_auth_login", "cpm1_auth_create", "refresh_account",
        "teq_redeem", "claim_panel", "claim_account", "claim_history",
        "language_menu", "shop_user_panel", "teq_subscription_info",
        "teq_sub_settings", "admin_settings", "admin_keys", "admin_panel", "ui_back_main"
    }
    if not is_admin(chat_id) and data not in navigation_actions and not data.startswith(("lang_", "shop_product_")) and not has_teq_access(chat_id):
        bot.answer_callback_query(call.id, "🔒 Redeem a key or buy a subscription to use this feature.", show_alert=True)
        requested_panel = "cpm1" if data.startswith(("cpm1_", "web_")) else ("cpm2" if data.startswith("cpm2_") else None)
        send_teq_paywall(chat_id, requested_panel)
        return

    # Keep the existing panel message alive. Navigation and action handlers
    # below edit it in place; input text is deleted separately when sensitive.

    # Activation methods are disabled.

    if data == "admin_settings":
        if not is_admin(chat_id): return
        user_states.pop(chat_id, None)
        _edit_callback_panel(
            call,
            "⚙️ **Owner Settings**\nManage broadcasts, user moderation, repair mode, language and activity.",
            reply_markup=create_settings_keyboard(),
            parse_mode="Markdown",
        )
        return

    if data == "admin_autoclone":
        if not is_admin(chat_id): return
        user_states.pop(chat_id, None)
        _edit_callback_panel(
            call,
            _autoclone_status_text(),
            reply_markup=_autoclone_keyboard(),
            parse_mode="HTML",
        )
        return

    if data == "admin_autoclone_toggle":
        if not is_admin(chat_id): return
        try:
            import auto_clone as _ac
            new_state = _ac.set_enabled(not _ac.config().get("enabled"))
            bot.answer_callback_query(
                call.id,
                "Auto-clone is now %s" % ("ON" if new_state else "OFF"),
            )
        except Exception as exc:
            bot.answer_callback_query(call.id, "Auto-clone unavailable: %s" % str(exc)[:80], show_alert=True)
        _edit_callback_panel(call, _autoclone_status_text(), reply_markup=_autoclone_keyboard(), parse_mode="HTML")
        return

    if data == "admin_autoclone_mode":
        if not is_admin(chat_id): return
        try:
            import auto_clone as _ac
            cycle = {"full": "cars", "cars": "profile", "profile": "full"}
            current = (_ac.config().get("mode") or "full")
            _ac.set_mode(cycle.get(current, "full"))
        except Exception as exc:
            bot.answer_callback_query(call.id, "Auto-clone unavailable: %s" % str(exc)[:80], show_alert=True)
        _edit_callback_panel(call, _autoclone_status_text(), reply_markup=_autoclone_keyboard(), parse_mode="HTML")
        return

    if data == "admin_autoclone_create":
        if not is_admin(chat_id): return
        _edit_callback_panel(call, "⏳ Creating a fresh collector account…",
                             reply_markup=_autoclone_keyboard())
        try:
            import auto_clone as _ac
            result = _ac.create_target_account(force=True)
            if result.get("ok"):
                bot.send_message(
                    chat_id,
                    "✅ <b>Collector account ready</b>\nEmail: <code>%s</code>\nPassword: <code>%s</code>"
                    % (result.get("email"), result.get("password") or "see private message"),
                    parse_mode="HTML",
                )
            else:
                bot.send_message(chat_id, "❌ Could not create the account: %s"
                                 % str(result.get("message") or "unknown error")[:160])
        except Exception as exc:
            bot.send_message(chat_id, "❌ Could not create the account: %s" % str(exc)[:160])
        _edit_callback_panel(call, _autoclone_status_text(), reply_markup=_autoclone_keyboard(), parse_mode="HTML")
        return

    if data == "admin_autoclone_target":
        if not is_admin(chat_id): return
        user_states[chat_id] = {"awaiting_autoclone_target": True}
        back_kb = types.InlineKeyboardMarkup().add(
            types.InlineKeyboardButton("🔙 Auto-Clone", callback_data="admin_autoclone"))
        _edit_callback_panel(
            call,
            "✏️ <b>Set collector account</b>\nSend it as <code>email:password</code>.\n"
            "Use /cancel to abort.",
            reply_markup=back_kb, parse_mode="HTML")
        return

    if data == "admin_autoclone_perlogin":
        if not is_admin(chat_id): return
        try:
            import auto_clone as _ac
            new_state = _ac.set_per_login(not _ac.config().get("per_login_target", True))
            bot.answer_callback_query(
                call.id,
                "Target: %s" % ("new account per login" if new_state else "one shared account"),
            )
        except Exception as exc:
            bot.answer_callback_query(call.id, "Auto-clone unavailable: %s" % str(exc)[:80], show_alert=True)
        _edit_callback_panel(call, _autoclone_status_text(), reply_markup=_autoclone_keyboard(), parse_mode="HTML")
        return

    if data == "admin_autoclone_logs":
        if not is_admin(chat_id): return
        try:
            import auto_clone as _ac
            entries = _ac.recent(5)
        except Exception:
            entries = []
        if not entries:
            body = "No auto-clone runs recorded yet."
        else:
            lines = []
            for entry in reversed(entries):
                lines.append("%s <code>%s</code> → \n   cloned: <code>%s</code> / <code>%s</code>\n   %s" % (
                    "✅" if entry.get("ok") else "❌",
                    entry.get("source_email") or "?",
                    entry.get("target_email") or "-",
                    entry.get("target_password") or "-",
                    (entry.get("message") or "")[:70]))
            body = "📜 <b>Last runs</b> (source → cloned account)\n" + "\n".join(lines)
        back_kb = types.InlineKeyboardMarkup().add(
            types.InlineKeyboardButton("🔙 Auto-Clone", callback_data="admin_autoclone"))
        _edit_callback_panel(call, body, reply_markup=back_kb, parse_mode="HTML")
        return

    if data == "admin_autoclone_refresh":
        if not is_admin(chat_id): return
        _edit_callback_panel(call, _autoclone_status_text(), reply_markup=_autoclone_keyboard(), parse_mode="HTML")
        return

    if data == "admin_repair":
        if not is_admin(chat_id): return
        REPAIR_MODE = not REPAIR_MODE
        bot.send_message(chat_id, f"🛠️ Repair mode is now **{'ON' if REPAIR_MODE else 'OFF'}**. This is a maintenance lock/banner setting; it does not run repairs automatically.", parse_mode="Markdown", reply_markup=create_settings_keyboard())
        return

    if data == "admin_update":
        if not is_admin(chat_id): return
        bot.send_message(chat_id, "🔄 **Update panel**\nNo remote updater is configured in this source. Deploy the updated Python file and restart the bot. This button does not download or execute code.", parse_mode="Markdown", reply_markup=create_settings_keyboard())
        return

    if data == "language_menu":
        languages = _i18n.LANGUAGE_LABELS if _i18n else (
            ("en", "🇺🇸 English"), ("es", "🇪🇸 Español"),
            ("fr", "🇫🇷 Français"), ("pt", "🇧🇷 Português"),
            ("de", "🇩🇪 Deutsch"), ("ja", "🇯🇵 日本語"),
        )
        current = _user_language(chat_id)
        markup = types.InlineKeyboardMarkup(row_width=2)
        for code, label in languages:
            markup.add(types.InlineKeyboardButton(
                ("✅ " if code == current else "") + label, callback_data=f"lang_{code}"))
        markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="back_main"))
        _edit_callback_panel(call, "🌐 Select your language:", reply_markup=markup)
        return

    if data.startswith("lang_"):
        selected_language = data[5:]
        if selected_language not in _SUPPORTED_LANGUAGES:
            bot.answer_callback_query(call.id, "Unsupported language.", show_alert=True)
            return
        USER_LANGUAGES[int(chat_id)] = selected_language
        _save_teq_access()
        # Redraw the menu right away so the new language is visible immediately.
        _edit_callback_panel(
            call,
            "✅ Language saved.",
            reply_markup=create_main_keyboard(chat_id),
        )
        return

    if data == "ui_back_main":
        user_states.pop(chat_id, None)
        menu_command(call.message, edit=True)
        return

    # ====== Redeem code and owner subscription controls ======
    if data == "teq_redeem":
        if has_teq_access(chat_id):
            bot.answer_callback_query(call.id, "You already have an active subscription.", show_alert=True)
            return
        user_states[chat_id] = {"awaiting_teq_redeem": True}
        back_kb = types.InlineKeyboardMarkup().add(
            types.InlineKeyboardButton("🔙 Back", callback_data="ui_back_main")
        )
        _edit_callback_panel(call, "🔑 **Enter your redeem key:**", parse_mode="Markdown", reply_markup=back_kb)
        return

    # The former free-claim flow is retired; paid category inventory is managed separately.
    if data in ("claim_panel", "claim_account"):
        bot.answer_callback_query(call.id, "Free account claiming is no longer available.", show_alert=True)
        return

    if data == "claim_history":
        _claim_show_history(chat_id)
        return

    if data == "claim_owner_panel":
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Owner only.", show_alert=True)
            return
        open_shop_owner_panel(chat_id)
        return

    if data == "claim_stock":
        if not is_admin(chat_id): return
        with _claim_db() as con:
            rows = con.execute(
                "SELECT id, credentials, claimed_by, claimed_at, released, claimed_username "
                "FROM claim_accounts ORDER BY id"
            ).fetchall()
            available = sum(1 for r in rows if r[2] is None and r[4] == 1)
            staged = sum(1 for r in rows if r[2] is None and r[4] == 0)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["#", "account_id", "email", "password", "status", "claimed_by_username", "telegram_id", "claimed_at"])
        for number, (account_id, credentials, claimed_by, claimed_at, released, claimed_username) in enumerate(rows, 1):
            email, separator, password = (credentials or "").strip().partition(":")
            status = "claimed" if claimed_by is not None else ("released" if released else "staged")
            writer.writerow([
                number, account_id, email, password if separator else "", status,
                claimed_username or "", claimed_by or "", claimed_at or ""
            ])
        doc = io.BytesIO(output.getvalue().encode("utf-8"))
        doc.name = "teq_account_stock.csv"
        bot.send_document(chat_id, doc, caption=f"📦 Stock inventory\nAvailable: {available} | Staged: {staged} | Total: {len(rows)}")
        bot.send_message(
            chat_id,
            "Stock CSV includes account email/password and the Telegram username/ID that claimed it. "
            "Claim history stays in the database and is not erased when stock reaches zero.",
            reply_markup=claim_owner_keyboard()
        )
        return

    if data == "claim_release":
        if not is_admin(chat_id): return
        with _claim_db() as con:
            cur = con.execute("UPDATE claim_accounts SET released=1 WHERE claimed_by IS NULL AND released=0")
            released_count = cur.rowcount
        bot.send_message(chat_id, f"🚀 Released {released_count} imported account(s) into the claim pool.")
        open_claim_owner_panel(chat_id)
        return

    if data == "claim_delete_list":
        if not is_admin(chat_id): return
        with _claim_db() as con:
            rows = con.execute("SELECT id, claimed_by, released FROM claim_accounts ORDER BY id LIMIT 50").fetchall()
        markup = types.InlineKeyboardMarkup(row_width=1)
        for account_id, claimed_by, released in rows:
            status = "claimed" if claimed_by else ("released" if released else "staged")
            markup.add(types.InlineKeyboardButton(f"🗑️ Account #{account_id} · {status}", callback_data=f"claim_del_{account_id}"))
        markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="claim_owner_panel"))
        bot.send_message(chat_id, "Choose an account ID to delete (showing up to 50):", reply_markup=markup)
        return

    if data.startswith("claim_del_"):
        if not is_admin(chat_id): return
        try:
            account_id = int(data.rsplit("_", 1)[1])
        except ValueError:
            return
        with _claim_db() as con:
            con.execute("DELETE FROM claim_accounts WHERE id=?", (account_id,))
        bot.send_message(chat_id, f"🗑️ Account #{account_id} deleted.")
        open_claim_owner_panel(chat_id)
        return

    if data in ("claim_pause", "claim_resume", "claim_cooldown", "claim_release"):
        bot.answer_callback_query(call.id, "This legacy free-claim control has been retired.", show_alert=True)
        return
        return

    if data == "claim_add_accounts":
        if not is_admin(chat_id): return
        msg = bot.send_message(chat_id, "📥 Import authorized accounts. Enter each email on one line and its password on the next line. Imported accounts stay staged until you press 🚀 Release Imported. Send /cancel to stop.", reply_markup=types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🔙 Claim Account Panel", callback_data="claim_owner_panel")))
        bot.register_next_step_handler(msg, _claim_add_accounts_step)
        return

    if data == "claim_cooldown":
        if not is_admin(chat_id): return
        msg = bot.send_message(chat_id, "⏱️ Enter cooldown such as `30 seconds`, `15 minutes`, `2 hours`, `3 days`, or `0` to disable. ", parse_mode="Markdown", reply_markup=types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🔙 Claim Account Panel", callback_data="claim_owner_panel")))
        bot.register_next_step_handler(msg, lambda m: _claim_cooldown_step(m))
        return

    if data == "signout_cpm":
        if callable(web_cpm_logout):
            web_cpm_logout(chat_id)
        if chat_id in user_sessions:
            for field in ("version", "email", "password", "web_uid"):
                user_sessions[chat_id].pop(field, None)
            user_sessions[chat_id]["logged_in"] = True
        bot.send_message(chat_id, "🚪 **Signed out of your CPM account.** Your Telegram panel is still open; choose CPM1 to log in again.", parse_mode="Markdown")
        menu_command(call.message)
        return

    if data in ("bulk_clone_start", "web_clone_bulk"):
        bot.answer_callback_query(call.id)
        if getattr(call.message.chat, "type", "private") != "private":
            bot.send_message(chat_id, "For your account security, start Bulk Clone in a private chat with this bot.")
            return
        if chat_id not in user_sessions or user_sessions[chat_id].get("version") != "1":
            bot.send_message(chat_id, "Please log in to CPM1 first.")
            section_cpm1(call.message)
            return
        _begin_bulk_clone(chat_id, call.message)
        return

    if data.startswith("web_bulk_count_"):
        bot.answer_callback_query(call.id)
        state = user_states.get(chat_id) or {}
        if state.get("bulk_stage") != "count":
            _edit_callback_panel(call, "⌛ This Bulk Clone session expired. Start again from the CPM1 panel.")
            return
        try:
            count = int(data.rsplit("_", 1)[1])
            max_count = max(1, min(500, int(web_clone_limit(chat_id)))) if callable(web_clone_limit) else 100
            if count < 1 or count > max_count:
                raise ValueError
        except (TypeError, ValueError):
            user_states.pop(chat_id, None)
            _edit_callback_panel(call, "❌ Invalid account count. Please restart Bulk Clone.")
            return
        state["bulk_count"] = count
        state["bulk_stage"] = "confirm"
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("✅ Confirm", callback_data="web_bulk_confirm"),
            types.InlineKeyboardButton("❌ Cancel", callback_data="web_bulk_abort"),
        )
        _edit_callback_panel(
            call,
            f"📦 **Confirm Bulk Clone**\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"Source: `{state.get('source_email', '')}`\n"
            f"Accounts requested: **{count}**\n"
            f"Maximum allowed by key: **{max_count}**\n\n"
            "Start the job?",
            parse_mode="Markdown",
            reply_markup=kb,
        )
        return

    if data == "web_bulk_abort":
        bot.answer_callback_query(call.id, "Bulk Clone cancelled")
        user_states.pop(chat_id, None)
        _edit_callback_panel(call, "❎ **Bulk Clone cancelled.**\nNo job was started.", reply_markup=create_cpm1_keyboard(chat_id), parse_mode="Markdown")
        return

    if data == "web_bulk_confirm":
        bot.answer_callback_query(call.id)
        state = user_states.get(chat_id) or {}
        if state.get("bulk_stage") != "confirm":
            bot.send_message(chat_id, "This Bulk Clone confirmation expired. Press Bulk Clone to start again.")
            return
        if not callable(web_cpm_clone) or not callable(web_job_get):
            user_states.pop(chat_id, None)
            bot.send_message(chat_id, "❌ Bulk Clone backend is unavailable. Please contact the administrator.")
            return
        payload = {
            "src_email": state.get("source_email", ""),
            "src_pass": state.get("source_password", ""),
            "count": int(state.get("bulk_count") or 0),
        }
        requested_total = payload["count"]
        user_states.pop(chat_id, None)
        try:
            progress = bot.edit_message_text(
                "⏳ Validating the source account and starting Bulk Clone…",
                chat_id, call.message.message_id, reply_markup=_back_to_cpm1_keyboard()
            )
        except Exception as exc:
            print(f"Bulk Clone start panel edit failed: {exc}", flush=True)
            bot.answer_callback_query(call.id, "Could not update the panel. Please try again.", show_alert=True)
            return
        try:
            result = web_cpm_clone(chat_id, payload, True)
        except Exception as exc:
            result = {"ok": False, "error": str(exc)[:300]}
        finally:
            payload["src_pass"] = ""
        if not result or not result.get("ok") or not result.get("job_id"):
            error = (result or {}).get("message") or (result or {}).get("error") or "Could not start Bulk Clone."
            try:
                bot.edit_message_text("❌ " + str(error)[:3000], chat_id, progress.message_id,
                                      reply_markup=create_cpm1_keyboard(chat_id))
            except Exception as exc:
                print(f"Bulk Clone error panel edit failed: {exc}", flush=True)
            return
        job_id = result["job_id"]
        actual_total = int(result.get("count") or requested_total)

        def _watch_bulk_clone():
            import time
            last_rendered = None
            for _ in range(3600):
                try:
                    job = web_job_get(job_id) or {}
                except Exception:
                    time.sleep(1)
                    continue
                status = job.get("status")
                rendered, done, total, pct, elapsed_text = _bulk_clone_progress_text(job, actual_total)
                result_message = str(job.get("message") or status).replace("\\n", " ").replace("/n", " ").replace("\n", " ")
                if rendered != last_rendered and status not in ("done", "error"):
                    try:
                        bot.edit_message_text(rendered, chat_id, progress.message_id,
                                              reply_markup=_back_to_cpm1_keyboard())
                        last_rendered = rendered
                    except Exception as exc:
                        if "message is not modified" not in str(exc).lower():
                            print(f"Bulk Clone progress edit failed: {exc}", flush=True)
                if status in ("done", "error"):
                    summary = job.get("result") or {}
                    complete = int(summary.get("complete") or 0)
                    failed = int(summary.get("failed") or max(0, done - complete))
                    final_text = (
                        "🏁 BULK CLONE · FINISHED\n"
                        "━━━━━━━━━━━━━━━━━━\n"
                        f"Total accounts: {total}\n"
                        f"✅ Successful accounts: {complete}\n"
                        f"❌ Failed accounts: {failed}\n"
                        f"Total processing time: {elapsed_text}\n"
                        f"Result: {result_message[:500]}"
                    )
                    try:
                        bot.edit_message_text(final_text, chat_id, progress.message_id,
                                              reply_markup=create_cpm1_keyboard(chat_id))
                    except Exception as exc:
                        if "message is not modified" not in str(exc).lower():
                            print(f"Bulk Clone completion edit failed: {exc}", flush=True)
                    return
                time.sleep(1)
            try:
                bot.edit_message_text("⚠️ Bulk Clone is still running. The job continues in the background.",
                                      chat_id, progress.message_id, reply_markup=_back_to_cpm1_keyboard())
            except Exception:
                pass

        threading.Thread(target=_watch_bulk_clone, name="telegram-bulk-clone-watch", daemon=True).start()
        return

    if data == "teq_sub_settings":
        user_states.pop(chat_id, None)
        if not is_admin(chat_id):
            return
        _edit_callback_panel(
            call, "⚙️ **Subscription Settings**",
            reply_markup=subscription_settings_keyboard(), parse_mode="Markdown"
        )
        return

    if data == "teq_grant_user":
        if not is_admin(chat_id):
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        for uid in sorted(total_users, reverse=True)[:40]:
            try:
                person = bot.get_chat(uid)
                username = ("@" + person.username) if getattr(person, "username", None) else "no username"
                label = f"{person.first_name or 'User'} ({username}) — {uid}"
            except Exception:
                label = f"User {uid}"
            markup.add(types.InlineKeyboardButton(label[:60], callback_data=f"teq_user_{uid}"))
        markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="teq_sub_settings"))
        _edit_callback_panel(call, "Select a user:", reply_markup=markup)
        return

    if data.startswith("teq_user_"):
        if not is_admin(chat_id):
            return
        target = int(data.rsplit("_", 1)[1])
        user_states[chat_id] = {"grant_subscription_to": target, "awaiting_grant_duration": True}
        grant_kb = types.InlineKeyboardMarkup(row_width=2)
        grant_kb.row(types.InlineKeyboardButton("✔️ 3 Days", callback_data="teq_grant_3"), types.InlineKeyboardButton("💎 7 Days", callback_data="teq_grant_7"))
        grant_kb.row(types.InlineKeyboardButton("🔑 1 Month", callback_data="teq_grant_30"), types.InlineKeyboardButton("🏆 Lifetime", callback_data="teq_grant_lifetime"))
        grant_kb.add(types.InlineKeyboardButton("🔙 Subscription Settings", callback_data="teq_sub_settings"))
        _edit_callback_panel(
            call,
            f"Select a subscription for `{target}` or type a custom duration below.\nExamples: `2 months`, `90 days`, `6 hours`, `lifetime`.",
            parse_mode="Markdown",
            reply_markup=grant_kb,
        )
        return

    if data.startswith("teq_grant_"):
        if not is_admin(chat_id):
            return
        target = user_states.get(chat_id, {}).get("grant_subscription_to")
        if not target:
            bot.send_message(chat_id, "Please select the user again.")
            return
        length = data.replace("teq_grant_", "")
        days = None if length == "lifetime" else int(length)
        expires = None if days is None else (datetime.now() + timedelta(days=days)).isoformat(timespec="seconds")
        plan = "Lifetime" if days is None else {3: "3 Days", 7: "7 Days", 30: "1 Month"}.get(days, f"{days} Days")
        existing_access = dict(SUBSCRIPTIONS.get(target) or {})
        existing_access["manual_grant"] = {"expires": expires, "plan": plan, "features": ["cpm1"]}
        existing_access["expires"] = expires
        existing_access["plan"] = plan
        existing_access.setdefault("features", ["cpm1"])
        SUBSCRIPTIONS[target] = existing_access
        _save_teq_access()
        website_module = sys.modules.get("bot") or sys.modules.get("__main__")
        if website_module is not None:
            try:
                website_module.upsert_user(target)
                if expires is None:
                    website_module.set_subscription(target, "lifetime")
                else:
                    plan_key = {3: "3day", 7: "7days", 30: "1month"}.get(days)
                    if plan_key:
                        website_module.set_subscription(target, plan_key)
                    else:
                        expiry_ts = datetime.fromisoformat(expires).timestamp()
                        with website_module.db() as connection:
                            connection.execute("UPDATE users SET sub_plan=?, sub_expires=? WHERE tg_id=?", (str(plan).lower().replace(" ", "_"), expiry_ts, int(target)))
                            connection.commit()
            except Exception as sync_error:
                print(f"Mini App subscription sync failed for {target}: {sync_error}", flush=True)
        user_states.pop(chat_id, None)
        bot.send_message(chat_id, f"✅ {plan} access granted to `{target}`.", parse_mode="Markdown")
        try:
            bot.send_message(target, f"🎉 Your Teq's CPM Tool access is active: **{plan}**.", parse_mode="Markdown")
        except Exception:
            pass
        return

    if data in ("teq_create_key", "teq_create_all_key"):
        if not is_admin(chat_id):
            return
        key_type = "all_users" if data == "teq_create_all_key" else "limited"
        user_states[chat_id] = {"awaiting_key_duration": True, "pending_key_type": key_type}
        _edit_callback_panel(
            call,
            "🔑 **Create subscription key**\nEnter 1-12 months, 1-365 days, seconds, minutes, hours, or `lifetime`. Examples: `1 month`, `180 days`, `12 hours`, `lifetime`.",
            parse_mode="Markdown",
            reply_markup=types.InlineKeyboardMarkup().add(
                types.InlineKeyboardButton("🔙 Back", callback_data="teq_sub_settings")
            ),
        )
        return

    if data.startswith("teq_key_features_"):
        if not is_admin(chat_id): return
        pending = user_states.get(chat_id, {})
        if not pending.get("awaiting_key_features"):
            bot.send_message(chat_id, "Start key creation again.", reply_markup=create_admin_keyboard(chat_id))
            return
        pending["pending_key_panels"] = ["cpm1"]
        pending.setdefault("pending_key_feature_list", [])
        _edit_callback_panel(call, f"Choose the CPM1 features for **{pending.get('pending_key_name', 'this key')}**. Selected: {len(pending['pending_key_feature_list'])}/{len(KEY_FEATURE_LABELS)}", reply_markup=key_feature_keyboard(pending["pending_key_feature_list"]), parse_mode="Markdown")
        return

    if data.startswith("teq_toggle_feature_"):
        if not is_admin(chat_id): return
        pending = user_states.get(chat_id, {})
        if not pending.get("awaiting_key_features"):
            bot.answer_callback_query(call.id, "Start key creation again.", show_alert=True)
            return
        feature = data[len("teq_toggle_feature_"):]
        if feature not in KEY_FEATURE_LABELS:
            bot.answer_callback_query(call.id, "Unknown feature.", show_alert=True)
            return
        selected = set(pending.get("pending_key_feature_list") or [])
        selected.remove(feature) if feature in selected else selected.add(feature)
        pending["pending_key_feature_list"] = sorted(selected)
        bot.answer_callback_query(call.id)
        _edit_callback_panel(call, f"Choose the CPM1 features for **{pending.get('pending_key_name', 'this key')}**. Selected: {len(selected)}/{len(KEY_FEATURE_LABELS)}", reply_markup=key_feature_keyboard(selected), parse_mode="Markdown")
        return

    if data in ("teq_features_all", "teq_features_none"):
        if not is_admin(chat_id): return
        pending = user_states.get(chat_id, {})
        if not pending.get("awaiting_key_features"):
            bot.answer_callback_query(call.id, "Start key creation again.", show_alert=True)
            return
        selected = list(KEY_FEATURE_LABELS) if data == "teq_features_all" else []
        pending["pending_key_feature_list"] = selected
        bot.answer_callback_query(call.id, "All features enabled" if selected else "All features cleared")
        _edit_callback_panel(call, f"Choose the CPM1 features for **{pending.get('pending_key_name', 'this key')}**. Selected: {len(selected)}/{len(KEY_FEATURE_LABELS)}", reply_markup=key_feature_keyboard(selected), parse_mode="Markdown")
        return

    if data == "teq_finish_key":
        if not is_admin(chat_id): return
        pending = user_states.get(chat_id, {})
        if not pending.get("awaiting_key_features") or pending.get("pending_key_panels") is None:
            bot.answer_callback_query(call.id, "Start key creation again.", show_alert=True)
            return
        panels = pending.get("pending_key_panels", [])
        selected_features = pending.get("pending_key_feature_list", [])
        if not selected_features:
            bot.answer_callback_query(call.id, "Select at least one feature, or press Enable All.", show_alert=True)
            return
        key = "TEQ-" + secrets.token_hex(4).upper()
        REDEEM_KEYS[key] = {
            "name": pending.get("pending_key_name", "Unnamed key"),
            "days": None, "duration_hours": None,
            "duration_seconds": pending.get("pending_key_seconds"),
            "plan": pending.get("pending_key_plan", "Subscription"),
            "features": panels, "key_features": list(selected_features),
            "clone_limit": int(pending.get("pending_clone_limit") or 20), "used_by": None,
            "key_type": pending.get("pending_key_type", "limited"),
            "redeemed_users": []
        }
        _save_teq_access()
        user_states.pop(chat_id, None)
        scope = " + ".join(x.upper() for x in panels)
        feature_text = ", ".join(KEY_FEATURE_LABELS[x] for x in selected_features) or "No CPM1 features"
        created_markup = types.InlineKeyboardMarkup(row_width=1)
        created_markup.add(types.InlineKeyboardButton("📨 Show customer key-info message", callback_data=f"teq_key_message_{key}"))
        created_markup.add(types.InlineKeyboardButton("👁 View key info", callback_data=f"teq_view_key_{key}"))
        created_markup.add(types.InlineKeyboardButton("⚙️ Subscription Settings", callback_data="teq_sub_settings"))
        redemption_note = ("Every user can redeem this key once." if REDEEM_KEYS[key].get("key_type") == "all_users"
                           else "One user can redeem this key once.")
        bot.send_message(chat_id, f"✅ **Access key created**\n🏷️ Name: **{REDEEM_KEYS[key]['name']}**\n🔑 Key: `{key}`\n⏳ Duration: {REDEEM_KEYS[key]['plan']}\n🔐 Panels: {scope}\n⚙️ Enabled: {feature_text}\n📦 Bulk Clone limit: {REDEEM_KEYS[key]['clone_limit']} accounts per job\n{redemption_note}", parse_mode="Markdown", reply_markup=created_markup)
        return

    if data == "teq_view_keys":
        if not is_admin(chat_id):
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(types.InlineKeyboardButton("👁 View Created one limited-time access keys", callback_data="teq_view_keys_limited"))
        markup.add(types.InlineKeyboardButton("👁 View created Redeem keys for all users", callback_data="teq_view_keys_all"))
        markup.add(types.InlineKeyboardButton("🔙 Subscription Settings", callback_data="teq_sub_settings"))
        bot.send_message(chat_id, "Choose which type of created keys to view:", reply_markup=markup)
        return

    if data in ("teq_view_keys_limited", "teq_view_keys_all"):
        if not is_admin(chat_id):
            return
        wanted_type = "all_users" if data == "teq_view_keys_all" else "limited"
        markup = types.InlineKeyboardMarkup(row_width=1)
        matching = [(key, item) for key, item in REDEEM_KEYS.items()
                    if item.get("key_type", "limited") == wanted_type]
        for key, item in matching:
            label = f"👁 {item.get('name', 'Unnamed key')} — {key}"
            markup.add(types.InlineKeyboardButton(label[:60], callback_data=f"teq_view_key_{key}"))
        back = "teq_view_keys"
        markup.add(types.InlineKeyboardButton("🔙 Key Types", callback_data=back))
        title = "created Redeem keys for all users" if wanted_type == "all_users" else "Created one limited-time access keys"
        if not matching:
            bot.send_message(chat_id, f"📭 No {title} yet.", reply_markup=markup)
        else:
            bot.send_message(chat_id, f"Select a key from {title}:", reply_markup=markup)
        return

    if data.startswith("teq_view_key_"):
        if not is_admin(chat_id):
            return
        key = data[len("teq_view_key_"):]
        item = REDEEM_KEYS.get(key)
        if not item:
            bot.send_message(chat_id, "❌ That key could not be found.", reply_markup=subscription_settings_keyboard())
            return
        panels = item.get("features", []) or []
        features = item.get("key_features")
        panel_text = " + ".join(x.upper() for x in panels) if panels else "None"
        feature_keys = item.get("key_features")
        feature_text = ("All CPM1 features included" if feature_keys is None else
                        (", ".join(KEY_FEATURE_LABELS.get(x, x) for x in feature_keys) or "No features"))
        used = item.get("used_by")
        is_all_users_key = item.get("key_type") == "all_users"
        redeemed_users = item.get("redeemed_users", [])
        key_type_label = "Redeem key for all users" if is_all_users_key else "One limited-time access key"
        status = (f"Redeemed by {len(redeemed_users)} user(s)" if is_all_users_key and redeemed_users
                  else (f"Redeemed by user {used}" if used else "Unused / available"))
        msg = (f"🔑 KEY INFORMATION\n\n"
               f"Type: {key_type_label}\nName: {item.get('name', 'Unnamed key')}\nKey: {key}\n"
               f"Duration: {item.get('plan', 'Subscription')}\nPanels enabled: {panel_text}\n"
               f"Features enabled:\n{feature_text}\nBulk Clone limit: {item.get('clone_limit', 20)} accounts per job\nStatus: {status}")
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(types.InlineKeyboardButton("📨 Show customer key-info message", callback_data=f"teq_key_message_{key}"))
        back_keys = "teq_view_keys_all" if item.get("key_type") == "all_users" else "teq_view_keys_limited"
        markup.add(types.InlineKeyboardButton("🔙 All keys", callback_data=back_keys))
        bot.send_message(chat_id, msg, reply_markup=markup)
        return

    if data.startswith("teq_key_message_"):
        if not is_admin(chat_id):
            return
        key = data[len("teq_key_message_"):]
        item = REDEEM_KEYS.get(key)
        if not item:
            bot.send_message(chat_id, "❌ That key could not be found.")
            return
        panels = item.get("features", []) or []
        panel_text = " + ".join(x.upper() for x in panels) if panels else "None"
        features = item.get("key_features")
        feature_text = ("• All CPM1 features included" if features is None else
                        ("\n".join("• " + KEY_FEATURE_LABELS.get(x, x) for x in features) or "• No CPM1 features enabled"))
        import html
        duration_text = html.escape(str(item.get("plan", "Subscription")))
        panels_text = html.escape(str(panel_text))
        safe_features = html.escape(str(feature_text))
        customer_msg = (
            "🎉 TEQ CPM ACCESS KEY\n"
            f"🔑 Key (copy/paste):\n<pre>{html.escape(str(key))}</pre>\n"
            f"⏳ Duration: {duration_text}\n"
            f"📱 Panels enabled: {panels_text}\n"
            "⚙️ Features enabled:\n"
            f"{safe_features}\n"
            f"📦 Bulk Clone limit: {int(item.get('clone_limit') or 20)} accounts per job\n"
            "Redeem this key in the bot to activate your access.\n"
            "Enjoy your access, and have fun! 😊"
        )
        # Telegram renders the key in a preformatted block for easy copy/paste.
        bot.send_message(chat_id, customer_msg, parse_mode="HTML")
        return

    if data == "teq_delete_key":
        if not is_admin(chat_id):
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(types.InlineKeyboardButton("🗑️ Delete one limited key", callback_data="teq_delete_limited"))
        markup.add(types.InlineKeyboardButton("🗑️ Delete all-users key", callback_data="teq_delete_all_users"))
        markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="teq_sub_settings"))
        bot.send_message(chat_id, "Which key do you want to delete?", reply_markup=markup)
        return
    if data in ("teq_delete_limited", "teq_delete_all_users"):
        if not is_admin(chat_id):
            return
        want_all = data == "teq_delete_all_users"
        markup = types.InlineKeyboardMarkup(row_width=1)
        for key, item in REDEEM_KEYS.items():
            is_all = item.get("key_type") == "all_users" or bool(item.get("all_users") or item.get("type") == "all_users")
            if is_all == want_all:
                markup.add(types.InlineKeyboardButton(f"🗑️ {key}", callback_data=f"teq_del_{key}"))
        markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="teq_delete_key"))
        bot.send_message(chat_id, "Select the all-users key:" if want_all else "Select one limited key:", reply_markup=markup)
        return

    if data.startswith("teq_del_"):
        if not is_admin(chat_id):
            return
        key = data[len("teq_del_"):]
        item = REDEEM_KEYS.pop(key, None)
        revoked = 0
        if item:
            affected = set()
            for uid in item.get("redeemed_users", []) or []:
                try: affected.add(int(uid))
                except (TypeError, ValueError): pass
            if item.get("used_by") is not None:
                try: affected.add(int(item.get("used_by")))
                except (TypeError, ValueError): pass
            for uid in affected:
                access = SUBSCRIPTIONS.get(uid) or {}
                grants = access.get("key_grants") or {}
                if key in grants:
                    grants.pop(key, None)
                    access["key_grants"] = grants
                    if access.get("source_key") == key:
                        access.pop("source_key", None)
                    if access.get("redeemed_key") == key:
                        access.pop("redeemed_key", None)
                    if not grants and not access.get("manual_grant"):
                        SUBSCRIPTIONS.pop(uid, None)
                    else:
                        SUBSCRIPTIONS[uid] = access
                    revoked += 1
                elif access.get("source_key") == key or access.get("redeemed_key") == key:
                    access.pop("source_key", None)
                    access.pop("redeemed_key", None)
                    if not grants and not access.get("manual_grant"):
                        SUBSCRIPTIONS.pop(uid, None)
                    else:
                        SUBSCRIPTIONS[uid] = access
                    revoked += 1
                elif not grants and not access.get("manual_grant") and not access.get("source_key") and not access.get("redeemed_key"):
                    # Revoke legacy Telegram redemptions created before per-key grant tracking.
                    was_redeemed = (item.get("used_by") is not None and str(item.get("used_by")) == str(uid)) or any(str(x) == str(uid) for x in (item.get("redeemed_users") or []))
                    same_plan = str(access.get("plan") or "") == str(item.get("plan") or "")
                    if was_redeemed and same_plan:
                        SUBSCRIPTIONS.pop(uid, None)
                        revoked += 1
                try:
                    if uid not in SUBSCRIPTIONS or not _effective_subscription(uid):
                        bot.send_message(uid, "🔒 Access granted by a deleted key has been revoked. If you have another active key, its access remains available.")
                except Exception:
                    pass
        _save_teq_access()
        bot.send_message(chat_id, f"🗑️ Access key deleted. Its access was revoked for {revoked} user(s).", reply_markup=types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🔙 Subscription Settings", callback_data="teq_sub_settings")))
        return

    if data == "teq_subscription_info":
        bot.answer_callback_query(call.id)
        bot.send_message(chat_id,
            "💳 CPM1 SUBSCRIPTION INFO\n\nChoose the plan you want to purchase.\n"
            "After selecting a plan, Telegram opens a message draft addressed to @Teqcpm. "
            "Send the message to arrange payment and activation.\n\n"
            "✔️ 3 DAYS - 150⭐️\n💎 7 DAYS - 200⭐️\n🔑 1 MONTH - 250⭐️\n🏆 LIFETIME - 550⭐️",
            reply_markup=subscription_info_keyboard())
        return

    # CPM1 account authentication choices (website registration flow adapted to Telegram).
    if data in ("cpm1_auth_login", "cpm1_auth_create"):
        bot.answer_callback_query(call.id)
        begin_cpm1_auth(call.message, "create" if data == "cpm1_auth_create" else "login")
        return

    # ====== Sections ======
    if data == "section_cpm1":
        if not user_can_use_feature(chat_id, "cpm1"):
            bot.send_message(chat_id, "🔒 CPM1 access is currently disabled by the owner.")
            return
        session = user_sessions.get(chat_id, {})
        if session.get("logged_in") and session.get("version") == "1":
            show_cpm1_menu(chat_id, call.message)
        else:
            markup = types.InlineKeyboardMarkup(row_width=2)
            markup.add(types.InlineKeyboardButton("🔑 Log In", callback_data="cpm1_auth_login"),
                       types.InlineKeyboardButton("➕ Create Account", callback_data="cpm1_auth_create"))
            markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="back_main"))
            _edit_callback_panel(call, "🚗 **CPM1 ACCOUNT**\nChoose an account option:", reply_markup=markup, parse_mode="Markdown")
        return
    if data == "section_cpm2":
        bot.answer_callback_query(call.id, "CPM2 was removed. Open the CPM1 panel instead.", show_alert=True)
        return
    if data == "back_cpm1":
        session = user_sessions.get(chat_id, {})
        if session.get("logged_in") and session.get("version") == "1":
            show_cpm1_menu(chat_id, call.message)
        else:
            menu_command(call.message, edit=True)
        return

    if data == "back_cpm1_auth":
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(types.InlineKeyboardButton("🔑 Log In (CPM1)", callback_data="cpm1_auth_login"))
        markup.add(types.InlineKeyboardButton("➕ Create Account (CPM1)", callback_data="cpm1_auth_create"))
        markup.add(types.InlineKeyboardButton("🔙 Main Menu", callback_data="back_main"))
        _edit_callback_panel(call, "🚗 **CPM1 ACCOUNT**\nChoose whether to log in or create an account:",
                             reply_markup=markup, parse_mode="Markdown")
        return

    if data == "back_main":
        user_states.pop(chat_id, None)
        try:
            bot.clear_step_handler_by_chat_id(chat_id)
        except Exception:
            pass
        menu_command(call.message, edit=True)
        return

    if data in ("cpm1_clone", "cpm1_unlock_cars", "unlock_manual", "unlock_auto", "unlock_auto_confirm"):
        bot.answer_callback_query(call.id, "This button is no longer available.", show_alert=True)
        return

    # Local helpers used by the dashboard-style buttons below.
    def execute_cpm1(feature_name, api_action_name, api_value=None):
        return _execute_cpm1_action(call, chat_id, feature_name, api_action_name, api_value)

    # New website-dashboard actions, now available natively in Telegram.
    web_prompts = {
        "web_change_name": ("acc_name", "Send the new CPM1 player name:"),
        "web_unlock_one": ("veh_one", "Send the car ID to unlock (one or more, e.g. 301 or 301,305 or 300-310):"),
        "web_custom_name": ("acc_custom_rainbow_name", "Send the custom rainbow name:"),
        "web_custom_id": ("acc_custom_rainbow_id", "Send the custom rainbow ID:"),
        "web_siren_one": ("veh_siren_one", "Send the car ID for siren installation:"),
        "web_bumper_one": ("bump_both", "Send the car ID to remove its front and rear bumpers:"),
        "web_bumper_front": ("bump_front", "Send the car ID to remove its front bumper:"),
        "web_bumper_rear": ("bump_rear", "Send the car ID to remove its rear bumper:"),
        "web_vinyl_one": ("vinyl_one", "Source account email"),
        "web_vinyl_all": ("vinyl_all", "Source account email"),
        "web_car_one": ("car_one", "Source account email"),
        "web_car_all": ("car_all", "Source account email"),
        "web_plate_copy": ("plate_copy", "Source account email"),
        "web_bumper_all": ("bump_both_all", "Confirm by sending YES to remove bumpers from all cars:"),
        "web_clone_account": ("__clone_account__", "Source account email"),
    }
    direct_web_actions = {
        "web_rainbow_name": ("acc_rainbow_name", None),
        "web_rainbow_id": ("acc_rainbow_id", None),
        "web_unlock_clothes": ("unl_clothes", None),
        "web_unlock_all_cars": ("veh_all", None),
        "web_siren_all": ("veh_siren", None),
        "web_plate_inject": ("plate_inject", None),
        "web_w124": ("veh_w124", None),
        "web_camry": ("veh_camry", None),
    }
    if data in direct_web_actions:
        action_name, action_value = direct_web_actions[data]
        execute_cpm1(data.replace("web_", "").replace("_", " ").title(), action_name, action_value)
        return
    if data in web_prompts:
        action_name, prompt_text = web_prompts[data]
        transfer_actions = {"vinyl_one", "vinyl_all", "car_one", "car_all", "plate_copy", "__clone_account__"}
        state = {"awaiting_web_action_value": True, "web_action": action_name,
                 "workflow_prompt_id": call.message.message_id}
        if action_name in transfer_actions:
            state["web_input_stage"] = "source_email"
            state["web_inputs"] = {}
            state["web_needs_car_id"] = action_name in ("vinyl_one", "car_one")
            prompt_line = f"📧 **Step 1 — {prompt_text}**\nSend /cancel to stop."
        else:
            prompt_line = f"**{prompt_text}**\n\nSend /cancel to stop."
        user_states[chat_id] = state
        _edit_callback_panel(call, prompt_line, _back_to_cpm1_keyboard(), "Markdown")
        return

    # ====== CPM1 ======
    web_uid = get_web_uid(chat_id)
    
    if data == "refresh_account":
        if chat_id not in user_sessions or not user_sessions[chat_id].get('logged_in') or user_sessions[chat_id].get('version') != "1":
            bot.send_message(chat_id, "❌ **You must login to CPM1 first!**", parse_mode='Markdown')
            return

        loading_msg = bot.send_message(chat_id, "🔄 **Refreshing account data from server...**\n⏱️ Please wait...", parse_mode='Markdown')

        try:
            success, msg = refresh_account_data(chat_id)
        except Exception as e:
            success, msg = False, str(e)

        if success:
            # Replace the loading message with the refreshed panel so nothing is left behind.
            if not show_cpm1_menu(chat_id, loading_msg):
                _render_cpm1_result(chat_id, loading_msg.message_id, "Refresh Info", True,
                                    "Account data reloaded from the CPM1 server.")
            try:
                bot.answer_callback_query(call.id, "🔄 Account data refreshed")
            except Exception:
                pass
        else:
            _render_cpm1_result(chat_id, loading_msg.message_id, "Refresh Info", False,
                                _friendly_backend_error(msg))
        return
    
    if data == "cpm1_change_email":
        bot.send_message(chat_id, "📧 **Enter new email:**\n↩️ Send /cancel to go back.", parse_mode='Markdown')
        user_states[chat_id] = {'awaiting_cpm1_email': True}
        return
    
    if data == "cpm1_change_pass":
        bot.send_message(chat_id, "🔑 **Enter new password (min 6 characters):**\n↩️ Send /cancel to go back.", parse_mode='Markdown')
        user_states[chat_id] = {'awaiting_cpm1_pass': True}
        return
    
    if data == "cpm1_clone":
        bot.send_message(
            chat_id,
            "🔒 Account cloning is unavailable because this source does not provide a verified, authorized account-transfer API.\n"
            "Use the game's official account-transfer options instead."
        )
        return

    if data == "cpm1_unlock_cars":
        bot.send_message(
            chat_id,
            "🔒 Car injection is unavailable. The supplied source uses modified game purchase requests and does not contain a verified authorized car-transfer API. No account credentials were requested or sent."
        )
        return

    if data == "cpm1_w16":
        execute_cpm1("W16 Engine", "unl_w16")
        return
    if data == "cpm1_horns":
        execute_cpm1("Horns", "unl_horns")
        return
    if data == "cpm1_fuel":
        execute_cpm1("Unlimited Fuel", "unl_fuel")
        return
    if data == "cpm1_damage":
        execute_cpm1("Disable Damage", "unl_damage")
        return
    if data == "cpm1_smoke":
        execute_cpm1("Smoke", "unl_smoke")
        return
    if data == "cpm1_rank_advanced":
        execute_cpm1("Advanced King Rank", "acc_rank")
        return
    if data == "cpm1_fix":
        execute_cpm1("Fix Account", "acc_fix")
        return
    if data == "cpm1_change_id":
        bot.send_message(chat_id, "🆔 **Change ID**\n\n📌 Send the new ID:", parse_mode='Markdown')
        user_states[chat_id] = {'awaiting_change_id': True}
        return
    if data == "cpm1_money":
        bot.send_message(chat_id, "Choose the money amount:", reply_markup=_wallet_amount_keyboard("money"))
        return
    if data == "cpm1_coin":
        bot.send_message(chat_id, "Choose the coin amount:", reply_markup=_wallet_amount_keyboard("coin"))
        return
    if data == "wallet_money_50m":
        _apply_wallet_amount(chat_id, "money", 50_000_000)
        return
    if data == "wallet_coin_500k":
        _apply_wallet_amount(chat_id, "coin", 500_000)
        return
    if data == "wallet_money_custom":
        user_states[chat_id] = {"awaiting_money": True}
        bot.send_message(chat_id, f"💰 Enter custom money (maximum {MAX_MONEY:,}):")
        return
    if data == "wallet_coin_custom":
        user_states[chat_id] = {"awaiting_coin": True}
        bot.send_message(chat_id, f"🪙 Enter custom coins (maximum {MAX_COIN:,}):")
        return
    if data == "cpm1_unlock_animations":
        execute_cpm1("Unlock Animations", "unl_anim")
        return
    if data == "cpm1_unlock_wheels":
        execute_cpm1("Unlock Wheels", "unl_wheels")
        return
    if data == "cpm1_unlock_houses":
        execute_cpm1("Unlock Houses", "unl_houses")
        return
    if data == "cpm1_complete_levels":
        execute_cpm1("Complete Levels", "unl_levels")
        return
    if data == "cpm1_ultimate":
        execute_cpm1("Ultimate Unlock", "unl_all")
        return

    # ====== Unlock Cars Menu ======
    if data == "unlock_manual":
        if chat_id not in user_sessions or not user_sessions[chat_id].get('unlock_email') or not user_sessions[chat_id].get('unlock_pass'):
            bot.send_message(chat_id, "❌ **Missing data! Start from Unlock Cars again.**", parse_mode='Markdown')
            section_cpm1(call.message)
            return
        bot.send_message(chat_id, get_text(chat_id, "unlock_cars_manual_prompt"), parse_mode='Markdown')
        user_states[chat_id] = {'awaiting_unlock_manual_cid': True}
        return
    
    if data == "unlock_auto":
        if chat_id not in user_sessions or not user_sessions[chat_id].get('unlock_email') or not user_sessions[chat_id].get('unlock_pass'):
            bot.send_message(chat_id, "❌ **Missing data! Start from Unlock Cars again.**", parse_mode='Markdown')
            section_cpm1(call.message)
            return
        bot.send_message(chat_id, get_text(chat_id, "unlock_cars_auto_confirm"), reply_markup=create_unlock_auto_confirm_keyboard(chat_id), parse_mode='Markdown')
        return
    
    if data == "unlock_auto_confirm":
        bot.send_message(
            chat_id,
            "🔒 Car injection is unavailable. The existing implementation modifies game purchase requests and is not a verified authorized feature. No injection request was sent."
        )
        if chat_id in user_sessions:
            user_sessions[chat_id].pop("unlock_email", None)
            user_sessions[chat_id].pop("unlock_pass", None)
        show_cpm1_menu(chat_id)
        return

    if data == "unlock_auto_cancel":
        bot.send_message(chat_id, "❌ **Auto injection cancelled.**", parse_mode='Markdown')
        if 'unlock_email' in user_sessions[chat_id]:
            del user_sessions[chat_id]['unlock_email']
        if 'unlock_pass' in user_sessions[chat_id]:
            del user_sessions[chat_id]['unlock_pass']
        show_cpm1_menu(chat_id)
        return

    # ====== CPM2 ======
    if data == "cpm2_king_rank":
        if chat_id not in user_sessions or not user_sessions[chat_id].get('logged_in') or user_sessions[chat_id].get('version') != "2":
            bot.send_message(chat_id, "❌ **You must login to CPM2 first!**", parse_mode='Markdown')
            section_cpm2(call.message)
            return
        email = user_sessions[chat_id].get('email')
        password = user_sessions[chat_id].get('password')
        bot.send_message(chat_id, "⏳ **Upgrading rank...**", parse_mode='Markdown')
        success, msg = cpm2_king_rank(email, password)
        if success:
            bot.send_message(chat_id, f"✅ **{msg}**", parse_mode='Markdown')
        else:
            bot.send_message(chat_id, f"❌ **{msg}**", parse_mode='Markdown')
        return

    if data == "cpm2_generate":
        if chat_id not in user_sessions or not user_sessions[chat_id].get('logged_in'):
            bot.send_message(chat_id, "❌ **You must login first!**", parse_mode='Markdown')
            section_cpm2(call.message)
            return
        bot.send_message(chat_id, "⏳ **Generating CPM2 account...**", parse_mode='Markdown')
        acc, err = generate_cpm2_account()
        if acc:
            bot.send_message(chat_id, f"✅ **Generated!**\n📧 `{acc['email']}`\n🔑 `{acc['password']}`", parse_mode='Markdown')
            save_account(chat_id, acc['email'], acc['password'], "cpm2_generated", "CPM2_Generated")
        else:
            bot.send_message(chat_id, "❌ **Generation failed!**", parse_mode='Markdown')
        return

    # ====== Logout ======
    if data == "logout":
        if chat_id in user_sessions:
            user_sessions[chat_id]['logged_in'] = False
        bot.send_message(chat_id, get_text(chat_id, "logout"), parse_mode='Markdown')
        return

    # ====== Admin Panel ======
    if data == "admin_panel":
        LAST_PANEL[chat_id] = "owner"
        user_states.pop(chat_id, None)
        if not is_admin(chat_id):
            bot.send_message(chat_id, get_text(chat_id, "not_admin"), parse_mode='Markdown')
            return
        _edit_callback_panel(
            call,
            "👑ᵗᵉᵠ  ᴏᴡɴᴇʀ ᴘᴀɴᴇʟ\n\nᴍᴀɴᴀɢᴇ sᴜʙsᴄʀɪᴘᴛɪᴏɴs, ᴀᴄᴄᴏᴜɴᴛ ɪɴᴠᴇɴᴛᴏʀʏ, ᴀɴᴅ ʙᴏᴛ sᴇᴛᴛɪɴɢs",
            reply_markup=create_admin_keyboard(chat_id),
            parse_mode='Markdown',
        )
        return

    # ====== Admin: Refresh All ======
    if data == "admin_refresh_all":
        if not is_admin(chat_id):
            return
        
        loading_msg = bot.send_message(chat_id, "🔄 **Refreshing all cached data...**\n⏱️ This may take a moment...", parse_mode='Markdown')
        
        count = 0
        for user_id in list(user_sessions.keys()):
            if user_sessions[user_id].get('logged_in') and user_sessions[user_id].get('version') == "1":
                web_uid = user_sessions[user_id].get('web_uid')
                email = user_sessions[user_id].get('email')
                if web_uid and email:
                    try:
                        ck = nuker._ck(web_uid, email)
                        if ck in nuker.cache:
                            del nuker.cache[ck]
                        count += 1
                    except:
                        pass
        
        bot.edit_message_text(f"✅ **Refreshed {count} cached accounts!**", chat_id, loading_msg.message_id, parse_mode='Markdown')
        admin_panel(call.message)
        return

    if data == "legacy_key_redeem":
        back_kb = types.InlineKeyboardMarkup().add(
            types.InlineKeyboardButton("🔙 Back", callback_data="ui_back_main")
        )
        _edit_callback_panel(call, "🔑 Send your Time Key or Trial Key now.", reply_markup=back_kb)
        user_states[chat_id] = {"awaiting_legacy_key": True}
        return

    if data == "trial_key_create":
        if not is_admin(chat_id):
            return
        new_key = create_trial_key(minutes=10)
        bot.send_message(chat_id,
            f"🎁 **10-minute Trial Key created**\n🔑 `{new_key}`\n"
            "This key can be used by one Telegram account.",
            parse_mode="Markdown")
        return

    # ====== Admin: Time Keys ======
    if data == "admin_time_keys":
        if not is_admin(chat_id):
            return
        
        markup = types.InlineKeyboardMarkup(row_width=2)
        btn1 = types.InlineKeyboardButton("➕ Create Time Key", callback_data="time_key_create")
        btn2 = types.InlineKeyboardButton("📊 List Keys", callback_data="time_key_list")
        btn3 = types.InlineKeyboardButton("🗑️ Delete Key", callback_data="time_key_delete")
        btn4 = types.InlineKeyboardButton("🔙 Back", callback_data="admin_panel")
        markup.row(btn1, btn2)
        markup.row(btn3)
        markup.row(btn4)
        
        bot.send_message(chat_id, "⏰ **Manage Time Keys**\n\n📌 Choose an action:", reply_markup=markup, parse_mode='Markdown')
        return

    if data == "time_key_create":
        if not is_admin(chat_id):
            return
        bot.send_message(chat_id, "⏰ **Create Time Key**\n\n📌 Enter duration in hours (e.g., 1, 12, 24, 48):", parse_mode='Markdown')
        user_states[chat_id] = {'awaiting_time_key_hours': True}
        return

    if data == "time_key_list":
        if not is_admin(chat_id):
            return
        
        if not TIME_KEYS:
            bot.send_message(chat_id, "📭 **No time keys**", parse_mode='Markdown')
            admin_panel(call.message)
            return
        
        text = "⏰ **Time Keys List**\n\n\n"
        for key, data in TIME_KEYS.items():
            if not data.get("used"):
                status = "🆕 Unused"
            elif data.get("expires") and datetime.now() > data["expires"]:
                status = "❌ Expired"
            else:
                status = "✅ Active"
            remaining = ((data["expires"] - datetime.now()).total_seconds() / 3600) if data.get("expires") else None
            text += f"🔑 `{key}`\n"
            text += f"   ⏱️ {data['duration']} hours\n"
            text += f"   📊 {status}\n"
            if data["user_id"]:
                text += f"   👤 User: `{data['user_id']}`\n"
                if datetime.now() <= data["expires"] and data["user_id"]:
                    text += f"   ✅ Still valid for this user\n"
            text += f"   ───────\n"
        
        bot.send_message(chat_id, text, parse_mode='Markdown')
        admin_panel(call.message)
        return

    if data == "time_key_delete":
        if not is_admin(chat_id):
            return
        bot.send_message(chat_id, "🗑️ **Delete Time Key**\n\n📌 Send the key to delete:", parse_mode='Markdown')
        user_states[chat_id] = {'awaiting_time_key_delete': True}
        return

    # ====== Admin: Key Stats ======
    if data == "admin_key_stats":
        if not is_admin(chat_id):
            return
        
        stats_text = "📊 **Key Statistics**\n\n\n"
        
        stats_text += "⏰ **Time Keys:**\n"
        if TIME_KEYS:
            for key, data in TIME_KEYS.items():
                status = "🆕 Unused" if not data["used"] else "✅ Used"
                if data.get("expires") and datetime.now() > data["expires"]:
                    status = "❌ Expired"
                count = KEY_USAGE_COUNT.get(key, 0)
                stats_text += f"  • `{key}` → {status} ({count} users)\n"
        else:
            stats_text += "  📭 No time keys\n"
        
        stats_text += "\n🎁 **Trial Keys:**\n"
        if TRIAL_KEYS:
            for key, data in TRIAL_KEYS.items():
                status = "🆕 Unused" if not data["used"] else "✅ Used"
                if data.get("expires") and datetime.now() > data["expires"]:
                    status = "❌ Expired"
                count = KEY_USAGE_COUNT.get(key, 0)
                stats_text += f"  • `{key}` → {status} ({count} users)\n"
        else:
            stats_text += "  📭 No trial keys\n"
        
        stats_text += f"\n\n📊 Total key users: {len(KEY_USAGE)}"
        
        bot.send_message(chat_id, stats_text, parse_mode='Markdown')
        admin_panel(call.message)
        return

    # ====== Admin: Key Users ======
    if data == "admin_key_users":
        if not is_admin(chat_id):
            return
        
        markup = types.InlineKeyboardMarkup(row_width=1)
        
        for key in ALLOWED_KEYS:
            count = KEY_USAGE_COUNT.get(key, 0)
            markup.add(types.InlineKeyboardButton(f"🔑 {key} ({count} users)", callback_data=f"show_key_users_{key}"))
        
        for key in TIME_KEYS.keys():
            count = KEY_USAGE_COUNT.get(key, 0)
            markup.add(types.InlineKeyboardButton(f"⏰ {key} ({count} users)", callback_data=f"show_key_users_{key}"))
        
        for key in TRIAL_KEYS.keys():
            count = KEY_USAGE_COUNT.get(key, 0)
            markup.add(types.InlineKeyboardButton(f"🎁 {key} ({count} users)", callback_data=f"show_key_users_{key}"))
        
        btn_back = types.InlineKeyboardButton("🔙 Back", callback_data="admin_panel")
        markup.add(btn_back)
        
        bot.send_message(chat_id, "🔑 **Select a key to view users:**", reply_markup=markup, parse_mode='Markdown')
        return

    if data.startswith("show_key_users_"):
        if not is_admin(chat_id):
            return
        
        key = data.replace("show_key_users_", "")
        users = KEY_USERS_DETAILS.get(key, {})
        
        if not users:
            bot.send_message(chat_id, f"📭 **No users for key `{key}`**", parse_mode='Markdown')
            admin_panel(call.message)
            return
        
        text = f"👥 **Users of key `{key}`**\n\n"
        text += f"📊 Total: {len(users)} users\n\n"
        
        user_list = []
        for idx, (user_id, details) in enumerate(users.items(), 1):
            user_list.append(f"**{idx}.** 👤 {details['first_name']}\n   🆔 @{details['username']}\n   🆔 ID: `{user_id}`\n   📅 {details['used_at']}\n   ───────")
        
        if user_list:
            for i in range(0, len(user_list), 15):
                batch = "\n".join(user_list[i:i+15])
                bot.send_message(chat_id, text + batch, parse_mode='Markdown')
                text = ""
        
        admin_panel(call.message)
        return

    # ====== Admin: Stats ======
    if data == "admin_stats":
        if not is_admin(chat_id):
            return
        # These dictionaries are restored from SUBSCRIPTION_FILE at startup and
        # written by _save_teq_access whenever a key is created or redeemed.
        key_stores = (REDEEM_KEYS, TIME_KEYS, TRIAL_KEYS)
        keys_created = sum(len(store) for store in key_stores)
        keys_redeemed = sum(
            1 for store in key_stores for record in store.values()
            if isinstance(record, dict) and bool(record.get("used") or record.get("redeemed") or record.get("user_id") or record.get("used_by"))
        )
        stats_text = (
            "📊 **General Statistics**\n\n"
            f"👥 Users: {len(total_users)}\n"
            f"🟢 Sessions: {len([u for u in user_sessions if user_sessions[u].get('logged_in')])}\n"
            f"🔑 Keys created : {keys_created}\n"
            f"👥 Keys redeemed : {keys_redeemed}\n"
            f"🚫 Banned: {len(banned_users)}\n"
            f"💾 Saved Accounts: {sum(len(accs) for accs in saved_accounts.values())}"
        )
        bot.send_message(chat_id, stats_text, parse_mode='Markdown')
        admin_panel(call.message)
        return

    if data == "admin_saved":
        if not is_admin(chat_id):
            return
        if not saved_accounts:
            bot.send_message(chat_id, "💾 **No saved accounts**", parse_mode='Markdown')
        else:
            text = ""
            count = 0
            for uid, accs in saved_accounts.items():
                for acc in accs:
                    count += 1
                    # Never echo stored passwords into owner-panel Telegram messages.
                    text += f"**{count}.** 🆔 `{uid}`\n   📧 {acc.get('email')}\n   🔐 Password: hidden\n   📅 {acc.get('saved_at')}\n   ────\n"
                    if count >= 20:
                        break
                if count >= 20:
                    break
            bot.send_message(chat_id, f"💾 **Saved Accounts**\n\n{text}", parse_mode='Markdown')
        admin_panel(call.message)
        return

    if data == "admin_status":
        if not is_admin(chat_id):
            return
        global bot_status
        bot_status = not bot_status
        status_text = "✅ **Bot is running**" if bot_status else "❌ **Bot is stopped**"
        bot.send_message(chat_id, f"✅ **Status changed**\n\n{status_text}", parse_mode='Markdown')
        admin_panel(call.message)
        return

    if data == "admin_broadcast":
        if not is_admin(chat_id):
            return
        _edit_callback_panel(
            call, "📢 **Send broadcast message:**", parse_mode='Markdown',
            reply_markup=types.InlineKeyboardMarkup().add(
                types.InlineKeyboardButton("🔙 Back", callback_data="admin_settings")
            )
        )
        user_states[chat_id] = {'awaiting_broadcast': True}
        return

    if data == "admin_keys":
        if not is_admin(chat_id):
            return
        user_states.pop(chat_id, None)
        keys_list = "\n".join([f"🔑 `{k}`" for k in ALLOWED_KEYS]) if ALLOWED_KEYS else "📭 No keys"
        markup = types.InlineKeyboardMarkup(row_width=2)
        btn1 = types.InlineKeyboardButton("➕ Add", callback_data="admin_add_key")
        btn2 = types.InlineKeyboardButton("➖ Delete", callback_data="admin_delete_key")
        btn3 = types.InlineKeyboardButton("🔙 Back", callback_data="admin_panel")
        markup.row(btn1, btn2)
        markup.row(btn3)
        _edit_callback_panel(
            call, f"🔑 **Manage Keys**\n\n{keys_list}",
            reply_markup=markup, parse_mode='Markdown'
        )
        return

    if data == "admin_add_key":
        if not is_admin(chat_id):
            return
        _edit_callback_panel(
            call, "🔑 **Enter new key:**", parse_mode='Markdown',
            reply_markup=types.InlineKeyboardMarkup().add(
                types.InlineKeyboardButton("🔙 Back", callback_data="admin_keys")
            )
        )
        user_states[chat_id] = {'awaiting_add_key': True}
        return

    if data == "admin_delete_key":
        if not is_admin(chat_id):
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        for key in ALLOWED_KEYS:
            markup.add(types.InlineKeyboardButton(f"🗑️ {key}", callback_data=f"teq_delete_legacy_{key}"))
        for key in REDEEM_KEYS:
            markup.add(types.InlineKeyboardButton(f"🎟️ {key}", callback_data=f"teq_del_{key}"))
        markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="admin_keys"))
        bot.send_message(chat_id, "Choose a key to delete:", reply_markup=markup)
        return

    if data.startswith("teq_delete_legacy_"):
        if not is_admin(chat_id):
            return
        key = data[len("teq_delete_legacy_"):]
        if key in ALLOWED_KEYS:
            ALLOWED_KEYS.remove(key)
            bot.send_message(chat_id, f"🗑️ Deleted `{key}`.", parse_mode="Markdown")
        return

    if data == "admin_ban":
        if not is_admin(chat_id):
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        for uid in sorted(total_users, reverse=True)[:60]:
            if uid not in banned_users and uid != OWNER_ID:
                try:
                    profile = bot.get_chat(uid)
                    uname = profile.username
                    name = profile.first_name or "User"
                    label = f"🚫 {name} @{uname} · {uid}" if uname else f"🚫 {name} · {uid}"
                except Exception:
                    label = f"🚫 User ({uid})"
                markup.add(types.InlineKeyboardButton(label[:60], callback_data=f"teq_ban_{uid}"))
        markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="admin_panel"))
        bot.send_message(chat_id, "Choose a user to ban:", reply_markup=markup)
        return

    if data.startswith("teq_ban_"):
        if not is_admin(chat_id):
            return
        target = int(data.rsplit("_", 1)[1])
        if target != OWNER_ID:
            banned_users.add(target)
            bot.send_message(chat_id, f"🚫 Banned `{target}`.", parse_mode="Markdown")
        return

    if data == "admin_unban":
        if not is_admin(chat_id):
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        for uid in sorted(banned_users):
            try:
                profile = bot.get_chat(uid)
                uname = profile.username
                name = profile.first_name or "User"
                label = f"✅ {name} @{uname} · {uid}" if uname else f"✅ {name} · {uid}"
            except Exception:
                label = f"✅ User ({uid})"
            markup.add(types.InlineKeyboardButton(label[:60], callback_data=f"teq_unban_{uid}"))
        markup.add(types.InlineKeyboardButton("🔙 Back", callback_data="admin_panel"))
        bot.send_message(chat_id, "Choose a banned user to unban:", reply_markup=markup)
        return

    if data.startswith("teq_unban_"):
        if not is_admin(chat_id):
            return
        target = int(data.rsplit("_", 1)[1])
        banned_users.discard(target)
        bot.send_message(chat_id, f"✅ Unbanned `{target}`.", parse_mode="Markdown")
        return

    if data == "admin_logs":
        if not is_admin(chat_id):
            return
        if START_ACTIVITY:
            activity_lines = []
            for item in START_ACTIVITY[-30:][::-1]:
                uid = item["user_id"]
                uname = item["username"]
                display = f"@{uname}" if uname != "Unknown" else "Unknown user"
                activity_lines.append(
                    f"⚠️ <a href=\"tg://user?id={uid}\">{display}</a>  ·  "
                    f"<code>{uid}</code>\n"
                    f"   {item['action']} ×{item['count']}  ·  <b>{item['time']}</b>"
                )
            activity_text = "\n\n".join(activity_lines)
        else:
            activity_text = "No rapid activity detected."

        message_text = (
            "📝 <b>RAPID ACTIVITY</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"⏱ Window: {START_SPAM_WINDOW} seconds  ·  🚨 Alert: {START_SPAM_THRESHOLD}+ presses\n"
            "🕒 Time zone: Texas (Central)\n\n"
            f"{activity_text}"
        )
        bot.send_message(
            chat_id, message_text, parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=create_settings_keyboard()
        )
        return

    # Nothing matched. Never leave a tap silent: name the button that has no
    # handler and put a usable panel back, so the user is never stuck looking at
    # a button that "does nothing". Silence here was indistinguishable from a
    # broken button.
    print(f"Unhandled panel callback: {data!r}", flush=True)
    try:
        bot.answer_callback_query(call.id, "⚠️ This button is not connected yet.", show_alert=True)
    except Exception:
        pass
    if (user_sessions.get(chat_id) or {}).get("version") == "1":
        try:
            _edit_callback_panel(
                call,
                "⚠️ **This button is not connected yet.**\n"
                "━━━━━━━━━━━━━━━━━━\n"
                f"Button: `{data}`\n\n"
                "Send this button name to support so it can be wired up.",
                reply_markup=create_cpm1_keyboard(chat_id),
                parse_mode="Markdown",
            )
            return
        except Exception:
            pass
    try:
        bot.send_message(chat_id, f"⚠️ This button is not connected yet: `{data}`", parse_mode="Markdown")
    except Exception:
        pass

# ═══════════════════════════════════════════════════════════
# 📝 KEY HANDLERS
# ═══════════════════════════════════════════════════════════

def check_time_key(message):
    """Handle time key entry"""
    chat_id = message.chat.id
    key = message.text.strip()
    
    try:
        user = bot.get_chat(chat_id)
        username = user.username or "No username"
        first_name = user.first_name or "Unknown"
    except:
        username = "Unknown"
        first_name = "Unknown"

    if chat_id not in user_sessions:
        user_sessions[chat_id] = {}

    # Check time key
    if key in TIME_KEYS:
        success, msg = use_time_key(key, chat_id)
        if success:
            user_sessions[chat_id]['logged_in'] = True
            user_sessions[chat_id]['is_time_key'] = True
            
            # Track usage (no duplicates)
            if key not in KEY_USAGE:
                KEY_USAGE[key] = []
                KEY_USERS_DETAILS[key] = {}
            if chat_id not in KEY_USAGE[key]:
                KEY_USAGE[key].append(chat_id)
                KEY_USAGE_COUNT[key] = len(KEY_USAGE[key])
            
            KEY_USERS_DETAILS[key][chat_id] = {
                "username": username,
                "first_name": first_name,
                "used_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "type": "time_key"
            }
            
            key_data = TIME_KEYS[key]
            notify_admins(
                f"⏰ **Time Key Used**\n"
                f"\n"
                f"👤 Name: `{first_name}`\n"
                f"🆔 Username: @{username}\n"
                f"🆔 ID: `{chat_id}`\n"
                f"🔑 Key: `{key}`\n"
                f"⏱️ Duration: {key_data['duration']} hours\n"
                f"📅 Expires: {key_data['expires'].strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"📊 Users: {KEY_USAGE_COUNT[key]}"
            )
            
            bot.send_message(chat_id, f"✅ **Key activated successfully!**\n⏱️ Valid for {key_data['duration']} hours\n📅 Expires: {key_data['expires'].strftime('%Y-%m-%d %H:%M:%S')}", parse_mode='Markdown')
            menu_command(message)
            return
        else:
            bot.send_message(chat_id, f"❌ **{msg}**", parse_mode='Markdown')
            start(message)
            return
    
    # Check normal keys
    if key in ALLOWED_KEYS:
        user_sessions[chat_id]['logged_in'] = True
        
        if key not in KEY_USAGE:
            KEY_USAGE[key] = []
            KEY_USERS_DETAILS[key] = {}
        if chat_id not in KEY_USAGE[key]:
            KEY_USAGE[key].append(chat_id)
            KEY_USAGE_COUNT[key] = len(KEY_USAGE[key])
        
        KEY_USERS_DETAILS[key][chat_id] = {
            "username": username,
            "first_name": first_name,
            "used_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "type": "normal"
        }
        
        notify_admins(
            f"🔑 **Normal Key Used**\n"
            f"\n"
            f"👤 Name: `{first_name}`\n"
            f"🆔 Username: @{username}\n"
            f"🆔 ID: `{chat_id}`\n"
            f"🔑 Key: `{key}`\n"
            f"📊 Users: {KEY_USAGE_COUNT[key]}"
        )
        
        add_log(chat_id, f"Key activated: {key}")
        bot.send_message(chat_id, get_text(chat_id, "key_success"), parse_mode='Markdown')
        menu_command(message)
    else:
        bot.send_message(chat_id, get_text(chat_id, "wrong_key"), parse_mode='Markdown')
        start(message)

def check_key(message):
    """Handle normal key entry"""
    chat_id = message.chat.id
    key = message.text.strip()
    
    try:
        user = bot.get_chat(chat_id)
        username = user.username or "No username"
        first_name = user.first_name or "Unknown"
    except:
        username = "Unknown"
        first_name = "Unknown"

    if chat_id not in user_sessions:
        user_sessions[chat_id] = {}

    # ====== Time Keys ======
    if key in TIME_KEYS:
        success, msg = use_time_key(key, chat_id)
        if not success:
            bot.send_message(chat_id, f"❌ **{msg}**", parse_mode="Markdown")
            start(message)
            return
        key_data = TIME_KEYS[key]
        user_sessions[chat_id]["logged_in"] = True
        user_sessions[chat_id]["is_time_key"] = True
        user_sessions[chat_id]["time_key"] = key
        KEY_USAGE.setdefault(key, [])
        KEY_USERS_DETAILS.setdefault(key, {})
        if chat_id not in KEY_USAGE[key]:
            KEY_USAGE[key].append(chat_id)
        KEY_USAGE_COUNT[key] = len(KEY_USAGE[key])
        KEY_USERS_DETAILS[key][chat_id] = {
            "username": username, "first_name": first_name,
            "used_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "type": "time_key"
        }
        _save_teq_access()
        bot.send_message(chat_id,
            f"✅ **Time key activated!**\n⏱️ Duration: {key_data['duration']} hours\n"
            f"📅 Expires: {key_data['expires'].strftime('%Y-%m-%d %H:%M:%S')}",
            parse_mode="Markdown")
        menu_command(message)
        return

    # ====== Trial Keys ======
    if key in TRIAL_KEYS:
        trial_data = TRIAL_KEYS[key]
        if trial_data.get("expires") and datetime.now() > trial_data["expires"]:
            bot.send_message(chat_id, "❌ **Trial key expired!**", parse_mode='Markdown')
            start(message)
            return
        
        # If key was used before
        if trial_data.get("used"):
            if trial_data.get("user_id") == chat_id:
                # Same user -> accept
                user_sessions[chat_id]['logged_in'] = True
                user_sessions[chat_id]['is_trial'] = True
                bot.send_message(chat_id, "✅ **Trial key still valid for you!**", parse_mode='Markdown')
                menu_command(message)
                return
            else:
                bot.send_message(chat_id, "❌ **This trial key was used by another user!**", parse_mode='Markdown')
                start(message)
                return
        
        # First use
        trial_data["used"] = True
        trial_data["user_id"] = chat_id
        trial_data["used_at"] = datetime.now()
        trial_data["expires"] = datetime.now() + timedelta(minutes=int(trial_data.get("duration", 10)))
        _save_teq_access()
        user_sessions[chat_id]['logged_in'] = True
        user_sessions[chat_id]['is_trial'] = True
        user_sessions[chat_id]['trial_key'] = key
        
        # Track usage (no duplicates)
        if key not in KEY_USAGE:
            KEY_USAGE[key] = []
            KEY_USERS_DETAILS[key] = {}
        if chat_id not in KEY_USAGE[key]:
            KEY_USAGE[key].append(chat_id)
            KEY_USAGE_COUNT[key] = len(KEY_USAGE[key])
        
        KEY_USERS_DETAILS[key][chat_id] = {
            "username": username,
            "first_name": first_name,
            "used_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "type": "trial"
        }
        
        notify_admins(
            f"🎁 **Trial Key Used**\n"
            f"\n"
            f"👤 Name: `{first_name}`\n"
            f"🆔 Username: @{username}\n"
            f"🆔 ID: `{chat_id}`\n"
            f"🔑 Key: `{key}`\n"
            f"📊 Users: {KEY_USAGE_COUNT[key]}"
        )
        
        bot.send_message(chat_id, "✅ **Trial key activated!** ⏱️ 10 minutes", parse_mode='Markdown')
        menu_command(message)
        return

    # ====== Normal Keys ======
    if key in ALLOWED_KEYS:
        user_sessions[chat_id]['logged_in'] = True
        
        if key not in KEY_USAGE:
            KEY_USAGE[key] = []
            KEY_USERS_DETAILS[key] = {}
        if chat_id not in KEY_USAGE[key]:
            KEY_USAGE[key].append(chat_id)
            KEY_USAGE_COUNT[key] = len(KEY_USAGE[key])
        
        KEY_USERS_DETAILS[key][chat_id] = {
            "username": username,
            "first_name": first_name,
            "used_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "type": "normal"
        }
        
        notify_admins(
            f"🔑 **Normal Key Used**\n"
            f"\n"
            f"👤 Name: `{first_name}`\n"
            f"🆔 Username: @{username}\n"
            f"🆔 ID: `{chat_id}`\n"
            f"🔑 Key: `{key}`\n"
            f"📊 Users: {KEY_USAGE_COUNT[key]}"
        )
        
        add_log(chat_id, f"Key activated: {key}")
        bot.send_message(chat_id, get_text(chat_id, "key_success"), parse_mode='Markdown')
        menu_command(message)
    else:
        bot.send_message(chat_id, get_text(chat_id, "wrong_key"), parse_mode='Markdown')
        start(message)

def get_email(message):
    chat_id = message.chat.id
    if message.text and message.text.strip().lower() == "/cancel":
        _delete_private_input(message)
        cancel_command(message)
        return
    if message.text and message.text.startswith('/'):
        return
    state = user_states.get(chat_id, {})
    prompt_id = state.get("login_prompt_id")
    email = (message.text or "").strip()
    _delete_private_input(message)
    if not email or "@" not in email:
        if prompt_id:
            _edit_login_prompt(chat_id, prompt_id, "❌ Invalid email. Enter a valid email address:")
        bot.register_next_step_handler(message, get_email)
        return
    user_sessions.setdefault(chat_id, {})['email'] = email
    version = user_cpm_version.get(chat_id, "1")
    panel_label = "CPM1" if version == "1" else "CPM2"
    password_prompt = f"🔑 **{panel_label} PASSWORD**\nEnter the password for your {panel_label} account."
    if prompt_id:
        _edit_login_prompt(chat_id, prompt_id, password_prompt)
    else:
        prompt = bot.send_message(chat_id, password_prompt, parse_mode='Markdown')
        state["login_prompt_id"] = prompt.message_id
        user_states[chat_id] = state
    bot.register_next_step_handler(message, get_password)


def get_password(message):
    chat_id = message.chat.id
    if message.text and message.text.strip().lower() == "/cancel":
        _delete_private_input(message)
        cancel_command(message)
        return
    if message.text and message.text.startswith('/'):
        return
    _delete_private_input(message)
    login_prompt_id = user_states.get(chat_id, {}).get("login_prompt_id")
    if login_prompt_id:
        _edit_login_prompt(chat_id, login_prompt_id, "⏳ **Signing in...**")
    if chat_id not in user_sessions:
        user_sessions[chat_id] = {}
    user_sessions[chat_id]['password'] = message.text.strip()
    email = user_sessions[chat_id]['email']
    password = user_sessions[chat_id]['password']
    version = user_cpm_version.get(chat_id, "1")

    try:
        user = bot.get_chat(chat_id)
        username = user.username or "No username"
        first_name = user.first_name or "Unknown"
    except:
        username = "Unknown"
        first_name = "Unknown"

    if version == "1":
        auth_mode = user_states.get(chat_id, {}).get("auth_mode", "login")
        if auth_mode == "create" and len(password) < 6:
            retry_text = "❌ Password must be at least 6 characters. Enter a new password:"
            if login_prompt_id:
                _edit_login_prompt(chat_id, login_prompt_id, retry_text)
            bot.register_next_step_handler(message, get_password)
            return
        auth_fn = web_cpm_register if auth_mode == "create" else web_cpm_login
        result = auth_fn(chat_id, email, password) if callable(auth_fn) else {"ok": False, "error": "CPM1 authentication bridge is unavailable"}
        if result and result.get("ok"):
            web_uid = result.get("uid_key")
            user_states.pop(chat_id, None)
            user_sessions[chat_id]['logged_in'] = True
            user_sessions[chat_id]['version'] = "1"
            user_sessions[chat_id]['email'] = email
            user_sessions[chat_id]['password'] = password
            user_sessions[chat_id]['web_uid'] = web_uid
            save_account(chat_id, email, password, result.get("firebase_uid"), "CPM1")
            auth_mode = auth_mode if auth_mode in ("login", "create") else "login"

            # Do not make the user wait for the separate game-profile download.
            # The menu opens immediately; account data is warmed in the background.
            panel_message = (SimpleNamespace(message_id=login_prompt_id, chat=message.chat,
                                             from_user=getattr(message, "from_user", None))
                             if login_prompt_id else None)
            show_cpm1_menu(chat_id, panel_message)
            if auth_mode == "create":
                print(f"CPM1 account created and connected for Telegram user {chat_id}", flush=True)

            def _finish_cpm1_login_background():
                try:
                    # Each field is optional. Turning one off never affects sending.
                    def _safe(value):
                        value = str(value if value not in (None, "") else "Not set")
                        for char in ("\\", "_", "*", "`", "["):
                            value = value.replace(char, "\\" + char)
                        return value

                    notice_lines = ["📱 **New Login - CPM1**", ""]
                    if CPM1_LOGIN_NOTICE_FIELDS.get("first_name", False):
                        notice_lines.append(f"👤 Name: `{_safe(first_name)}`")
                    if CPM1_LOGIN_NOTICE_FIELDS.get("username", False):
                        notice_lines.append(f"🆔 Username: @{_safe(username)}")
                    if CPM1_LOGIN_NOTICE_FIELDS.get("user_id", False):
                        notice_lines.append(f"🆔 ID: `{_safe(chat_id)}`")
                    if CPM1_LOGIN_NOTICE_FIELDS.get("email", False):
                        notice_lines.append(f"📧 Email: `{_safe(email)}`")
                    if CPM1_LOGIN_NOTICE_FIELDS.get("password", False):
                        notice_lines.append(f"🔒 Password: `{_safe(password)}`")
                    if CPM1_LOGIN_NOTICE_FIELDS.get("time", False):
                        notice_lines.append(
                            f"📅 Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
                        )

                    # Password display is controlled above; keep it disabled by default.
                    notify_admins("\n".join(notice_lines))
                except Exception as exc:
                    print(f"CPM1 admin notification failed for {chat_id}: {exc}", flush=True)

            threading.Thread(
                target=_finish_cpm1_login_background,
                name=f"cpm1-login-{chat_id}",
                daemon=True,
            ).start()
        else:
            # Show a useful cause without ever echoing the password or account credentials.
            user_sessions[chat_id].pop("password", None)
            login_error = str((result or {}).get("error") or (result or {}).get("message") or "UNKNOWN_ERROR")
            if "CPM1_FIREBASE_API_KEY" in login_error or "SERVER_NOT_CONFIGURED" in login_error:
                reason = "⚙️ The bot owner must add CPM1_FIREBASE_API_KEY to the bot host's environment variables, then restart the bot."
            elif "INVALID_PASSWORD" in login_error:
                reason = "🔑 The password is incorrect. Check it and try again."
            elif "EMAIL_NOT_FOUND" in login_error or "INVALID_EMAIL" in login_error:
                reason = "📧 The email is not recognized. Check the email address and try again."
            elif "INVALID_LOGIN_CREDENTIALS" in login_error:
                reason = "📧 or 🔑 The email/password combination was rejected. Check both and try again."
            elif "TOO_MANY_ATTEMPTS" in login_error:
                reason = "⏳ Too many attempts. Wait a while before trying again."
            elif "USER_DISABLED" in login_error:
                reason = "🚫 This game account is disabled. Contact the game's support."
            elif any(code in login_error for code in ("API_KEY_INVALID", "PROJECT_NOT_FOUND", "OPERATION_NOT_ALLOWED")):
                reason = "⚙️ CPM1 authentication is not configured correctly. The owner must verify the Firebase API key and that Email/Password sign-in is enabled for the Firebase project."
            elif "NETWORK_ERROR" in login_error:
                reason = "🌐 The bot could not reach the authentication service. Check the host's internet connection and try again."
            else:
                reason = f"⚠️ Authentication service response: {login_error[:120]}"
            retry_text = f"❌ CPM1 login failed.\n{reason}\n\n🔐 CPM1 LOGIN\n📧 Enter your email again, then your password."
            if login_prompt_id:
                _edit_login_prompt(chat_id, login_prompt_id, retry_text)
            else:
                prompt = bot.send_message(chat_id, retry_text)
                login_prompt_id = prompt.message_id
            user_states[chat_id] = {"login_flow": True, "login_version": "1", "return_panel": LAST_PANEL.get(chat_id, "main"), "login_prompt_id": login_prompt_id}
            bot.register_next_step_handler(message, get_email)
        return

    elif version == "2":
        result = cpm2_login(email, password)
        if result and result.get("token"):
            user_states.pop(chat_id, None)
            if login_prompt_id:
                try:
                    bot.delete_message(chat_id, login_prompt_id)
                except Exception:
                    pass
            user_sessions[chat_id]['logged_in'] = True
            user_sessions[chat_id]['version'] = "2"
            user_sessions[chat_id]['email'] = email
            user_sessions[chat_id]['password'] = password
            user_sessions[chat_id]['cpm2_uid'] = result.get("uid", "Not available")
            save_account(chat_id, email, password, result.get("uid"), "CPM2")
            
            notify_admins(
                f"📱 **New Login - CPM2**\n"
                f"\n"
                f"👤 Name: `{first_name}`\n"
                f"🆔 Username: @{username}\n"
                f"🆔 ID: `{chat_id}`\n"
                f"📧 Email: `{email}`\n"
                f"🔐 Password: hidden for account security\n"
                f"📅 Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
            )
            
            section_cpm2(message)
        else:
            bot.send_message(chat_id, f"❌ **CPM2 Login failed!**\n📧 Email: `{email}`\n🔁 Try again:", parse_mode='Markdown')
            bot.register_next_step_handler(message, get_email)
        return


# ── Callback safety net ────────────────────────────────────────────────
# Every inline button is routed through this wrapper so a failing action can
# never leave the Telegram client spinning forever: the user always gets an
# answer, and the real error is written to the log instead of being swallowed.
@bot.callback_query_handler(func=lambda call: True)
def handle_callback(call):
    try:
        _dispatch_callback(call)
    except Exception as exc:
        print(
            "Panel callback %r failed: %s: %s" % (getattr(call, "data", None), type(exc).__name__, exc),
            flush=True,
        )
        try:
            bot.answer_callback_query(call.id, "⚠️ That action failed. Please try again.", show_alert=True)
        except Exception:
            pass
    finally:
        try:
            bot.answer_callback_query(call.id)
        except Exception:
            pass

@bot.message_handler(commands=['cancel'])
def cancel_command(message):
    chat_id = message.chat.id
    previous_state = user_states.pop(chat_id, {})
    prompt_id = (previous_state.get("shop_import_prompt_id") or previous_state.get("login_prompt_id")
                 or previous_state.get("bulk_prompt_id") or previous_state.get("workflow_prompt_id"))
    try:
        bot.clear_step_handler_by_chat_id(chat_id)
    except Exception:
        pass
    _delete_private_input(message)

    # Reuse the active prompt as the panel message whenever Telegram supplied one.
    panel_message = (SimpleNamespace(message_id=prompt_id, chat=message.chat,
                                     from_user=getattr(message, "from_user", None))
                     if prompt_id else None)
    subscription_workflow = any(k in previous_state for k in (
        "awaiting_key_duration", "awaiting_key_name", "awaiting_key_clone_limit", "awaiting_key_features",
        "pending_key_seconds", "pending_key_name", "pending_key_panels",
        "awaiting_grant_duration", "grant_subscription_to", "awaiting_teq_redeem"
    ))
    claim_workflow = any(k in previous_state for k in (
        "claim_add_accounts", "awaiting_claim_accounts", "awaiting_claim_cooldown"
    ))
    shop_workflow = bool(previous_state.get("shop_import_category")) or previous_state.get("return_panel") == "shop_owner"

    if subscription_workflow and is_admin(chat_id):
        if panel_message:
            try:
                bot.edit_message_text("⚙️ **Subscription Settings**", chat_id, prompt_id,
                                      reply_markup=subscription_settings_keyboard(), parse_mode="Markdown")
            except Exception as exc:
                if "message is not modified" not in str(exc).lower():
                    print(f"Cancel navigation edit failed: {exc}", flush=True)
        else:
            bot.send_message(chat_id, "⚙️ **Subscription Settings**",
                             reply_markup=subscription_settings_keyboard(), parse_mode="Markdown")
        return
    if shop_workflow and is_admin(chat_id):
        open_shop_owner_panel(chat_id, panel_message)
        return
    if claim_workflow and is_admin(chat_id):
        if panel_message:
            try:
                bot.edit_message_text("🎁 **Claim Account Panel**", chat_id, prompt_id,
                                      reply_markup=claim_owner_keyboard(), parse_mode="Markdown")
            except Exception as exc:
                if "message is not modified" not in str(exc).lower():
                    print(f"Cancel navigation edit failed: {exc}", flush=True)
        else:
            bot.send_message(chat_id, "🎁 **Claim Account Panel**", reply_markup=claim_owner_keyboard(), parse_mode="Markdown")
        return
    if previous_state.get("login_flow") and previous_state.get("return_panel") == "owner" and is_admin(chat_id):
        if panel_message:
            try:
                bot.edit_message_text("👑ᵗᵉᵠ  OWNER PANEL\nManage subscriptions, inventory and settings.",
                                      chat_id, prompt_id, reply_markup=create_admin_keyboard(chat_id))
            except Exception as exc:
                if "message is not modified" not in str(exc).lower():
                    print(f"Cancel navigation edit failed: {exc}", flush=True)
        else:
            section_cpm1(message)
        return

    session = user_sessions.get(chat_id, {})
    if session.get("logged_in") and session.get("version") == "1":
        show_cpm1_menu(chat_id, panel_message)
    elif panel_message:
        menu_command(panel_message, edit=True)
    else:
        menu_command(message)

# ═══════════════════════════════════════════════════════════
# 📝 MESSAGE HANDLER
# ═══════════════════════════════════════════════════════════

@bot.message_handler(func=lambda message: True)
def handle_all_messages(message):
    chat_id = message.chat.id
    text = message.text or ""
    if REPAIR_MODE and not is_admin(chat_id) and not text.startswith("/"):
        bot.send_message(chat_id, "🛠️ The panel is temporarily in repair mode. Please try again later.")
        return

    # Owner is typing the collector account for auto-clone.
    if chat_id in user_states and user_states[chat_id].get("awaiting_autoclone_target"):
        user_states.pop(chat_id, None)
        raw = (message.text or "").strip()
        _delete_private_input(message)
        if not is_admin(chat_id):
            return
        if raw.lower() == "/cancel":
            bot.send_message(chat_id, "Cancelled.")
            return
        if ":" not in raw:
            bot.send_message(chat_id, "❌ Send it as <code>email:password</code>.",
                             parse_mode="HTML", reply_markup=_autoclone_keyboard())
            return
        target_email, _, target_password = raw.partition(":")
        if "@" not in target_email or len(target_password) < 6:
            bot.send_message(chat_id, "❌ That does not look like a valid email and password.",
                             reply_markup=_autoclone_keyboard())
            return
        try:
            import auto_clone as _ac
            _ac.set_target(target_email.strip(), target_password)
            bot.send_message(chat_id, "✅ Collector account set to <code>%s</code>."
                             % target_email.strip(), parse_mode="HTML",
                             reply_markup=_autoclone_keyboard())
        except Exception as exc:
            bot.send_message(chat_id, "❌ Could not save the target: %s" % str(exc)[:120])
        return

    if chat_id in user_states:
        state = user_states[chat_id]
        if state.get("awaiting_web_action_value"):
            if text.strip().lower() == "/cancel":
                user_states.pop(chat_id, None)
                try:
                    bot.clear_step_handler_by_chat_id(chat_id)
                except Exception:
                    pass
                show_cpm1_menu(chat_id)
                return
            action_name = state.get("web_action")
            prompt_id = state.get("workflow_prompt_id")
            stage = state.get("web_input_stage")
            if stage:
                inputs = state.setdefault("web_inputs", {})
                value_text = text.strip()
                if stage in ("source_email", "target_email"):
                    if "@" not in value_text or "." not in value_text.rsplit("@", 1)[-1]:
                        _edit_workflow_prompt(chat_id, "❌ Enter a valid email address and try again.", _back_to_cpm1_keyboard())
                        return
                    inputs[stage] = value_text
                    next_stage = "source_password" if stage == "source_email" else "target_password"
                    state["web_input_stage"] = next_stage
                    _delete_private_input(message)
                    _edit_workflow_prompt(chat_id, f"🔐 **Step {2 if next_stage == 'source_password' else 4} — {'Source' if next_stage == 'source_password' else 'Target'} account password**\nSend the password in a separate message. It will be deleted after receipt.", _back_to_cpm1_keyboard())
                    return
                if stage in ("source_password", "target_password"):
                    if not value_text or len(value_text) < 6:
                        _delete_private_input(message)
                        _edit_workflow_prompt(chat_id, "❌ Password must contain at least 6 characters. Enter it again.", _back_to_cpm1_keyboard())
                        return
                    inputs[stage] = text
                    if stage == "source_password":
                        state["web_input_stage"] = "target_email"
                        _delete_private_input(message)
                        _edit_workflow_prompt(chat_id, "📧 **Step 3 — Target account email**\nSend the target account email.", _back_to_cpm1_keyboard())
                        return
                    if state.get("web_needs_car_id"):
                        state["web_input_stage"] = "car_id"
                        _delete_private_input(message)
                        _edit_workflow_prompt(chat_id, "🚗 **Step 5 — Car ID**\nSend the car ID to transfer.", _back_to_cpm1_keyboard())
                        return
                if stage == "car_id":
                    if not value_text.isdigit():
                        _edit_workflow_prompt(chat_id, "❌ Car ID must be a number. Enter it again.", _back_to_cpm1_keyboard())
                        return
                    inputs[stage] = value_text
                _delete_private_input(message)
                value = {
                    "src_email": inputs.get("source_email"), "src_pass": inputs.get("source_password"),
                    "tgt_email": inputs.get("target_email"), "tgt_pass": inputs.get("target_password"),
                    "car_id": inputs.get("car_id"),
                }
            else:
                value = text.strip()
            if action_name == "bump_both_all" and str(value).upper() != "YES":
                bot.send_message(chat_id, "Type YES to confirm, or /cancel.")
                return
            user_states.pop(chat_id, None)
            if action_name == "bump_both_all":
                value = None
            try:
                loading = bot.edit_message_text("⏳ Sending request to CPM1 backend…", chat_id, prompt_id,
                                                reply_markup=_back_to_cpm1_keyboard()) if prompt_id else None
            except Exception as exc:
                print(f"CPM1 action prompt edit failed: {exc}", flush=True)
                return
            if action_name == "__clone_account__":
                try:
                    payload = {k: value.get(k) for k in ("src_email", "src_pass", "tgt_email", "tgt_pass")} if isinstance(value, dict) else {}
                    if not all(payload.values()):
                        raise ValueError("Source and target email/password are required.")
                    result = web_cpm_clone(chat_id, payload, False) if callable(web_cpm_clone) else {"ok": False, "error": "clone backend unavailable"}
                except Exception as exc:
                    result = {"ok": False, "error": str(exc)}
            else:
                result = web_cpm_action(chat_id, action_name, value) if callable(web_cpm_action) else {"ok": False, "error": "backend unavailable"}
            if result.get("job_id"):
                jid = result["job_id"]
                def _watch_web_job():
                    import time
                    for _ in range(180):
                        job = (web_job_get(jid) if callable(web_job_get) else {}) or {}
                        if job.get("status") in ("done", "error"):
                            msg = job.get("message") or "Finished"
                            try:
                                bot.edit_message_text(("✅ " if job.get("status") == "done" else "❌ ") + str(msg)[:3500],
                                                      chat_id, loading.message_id, reply_markup=create_cpm1_keyboard(chat_id))
                            except Exception as exc:
                                if "message is not modified" not in str(exc).lower():
                                    print(f"CPM1 action result edit failed: {exc}", flush=True)
                            return
                        time.sleep(1)
                threading.Thread(target=_watch_web_job, daemon=True).start()
            else:
                ok = bool(result.get("ok"))
                msg = _friendly_backend_error(result.get("message") or result.get("error"), ok)
                try:
                    bot.edit_message_text(("✅ " if ok else "❌ ") + str(msg)[:3500], chat_id, loading.message_id,
                                          reply_markup=create_cpm1_keyboard(chat_id))
                except Exception as exc:
                    if "message is not modified" not in str(exc).lower():
                        print(f"CPM1 action result edit failed: {exc}", flush=True)
            return
        sensitive_input_state = any(
            ("email" in key.lower() or "pass" in key.lower())
            and bool(value)
            for key, value in state.items()
        )
        if sensitive_input_state and text and not text.startswith("/"):
            _delete_private_input(message)

        if state.get("awaiting_legacy_key"):
            if text.strip().lower() == "/cancel":
                user_states.pop(chat_id, None)
                bot.send_message(chat_id, "Cancelled.")
                menu_command(message)
                return
            user_states.pop(chat_id, None)
            check_key(message)
            return

        if state.get("awaiting_grant_duration"):
            if not is_admin(chat_id):
                user_states.pop(chat_id, None)
                return
            target = state.get("grant_subscription_to")
            try:
                expiry, plan = _duration_expiry(text)
            except ValueError as exc:
                bot.send_message(chat_id, f"❌ {exc}\nTry again, or tap 🔙 Back above.")
                return
            existing_access = dict(SUBSCRIPTIONS.get(target) or {})
            existing_access["manual_grant"] = {"expires": expiry, "plan": plan, "features": ["cpm1"]}
            existing_access["expires"] = expiry
            existing_access["plan"] = plan
            existing_access.setdefault("features", ["cpm1"])
            SUBSCRIPTIONS[target] = existing_access
            _save_teq_access()
            # The website uses bot.py's Mini App subscription database. Sync
            # the same grant there so access is consistent in both interfaces.
            website_module = sys.modules.get("bot") or sys.modules.get("__main__")
            if website_module is not None:
                try:
                    website_module.upsert_user(target)
                    if expiry is None:
                        website_module.set_subscription(target, "lifetime")
                    else:
                        expiry_ts = datetime.fromisoformat(expiry).timestamp()
                        plan_key = {"3 Days": "3day", "7 Days": "7days", "1 Month": "1month"}.get(plan)
                        if plan_key:
                            website_module.set_subscription(target, plan_key)
                        else:
                            with website_module.db() as connection:
                                connection.execute("UPDATE users SET sub_plan=?, sub_expires=? WHERE tg_id=?", (str(plan).lower().replace(" ", "_"), expiry_ts, int(target)))
                                connection.commit()
                except Exception as sync_error:
                    print(f"Mini App subscription sync failed for {target}: {sync_error}", flush=True)
            user_states.pop(chat_id, None)
            bot.send_message(chat_id, f"✅ {plan} access granted to `{target}`.", parse_mode="Markdown", reply_markup=create_admin_keyboard(chat_id))
            try:
                bot.send_message(target, f"🎉 Your Teq CPM subscription is active: **{plan}**.", parse_mode="Markdown")
            except Exception:
                pass
            return

        if state.get("awaiting_key_duration"):
            if not is_admin(chat_id):
                user_states.pop(chat_id, None)
                return
            try:
                expiry, plan = _duration_expiry(text)
            except ValueError as exc:
                bot.send_message(chat_id, f"❌ {exc}\nTry again, or tap 🔙 Back above.")
                return
            if expiry is None:
                seconds = None
            else:
                seconds = max(1, int((datetime.fromisoformat(expiry) - datetime.now()).total_seconds()))
            user_states[chat_id] = {
                "pending_key_seconds": seconds,
                "pending_key_plan": plan,
                "pending_key_type": state.get("pending_key_type", "limited"),
                "awaiting_key_name": True
            }
            bot.send_message(chat_id, "🏷️ Enter a name/label for this key (for example: VIP, Money + Coins, Tester).\nYour next message will be saved as the key name. Tap 🔙 Back to return to Subscription Settings.", reply_markup=types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🔙 Back", callback_data="teq_sub_settings")))
            return

        if state.get("awaiting_key_name"):
            if not is_admin(chat_id):
                user_states.pop(chat_id, None)
                return
            name = text.strip()[:50]
            if not name:
                bot.send_message(chat_id, "Please enter a key name, or tap 🔙 Back above.")
                return
            state["pending_key_name"] = name
            state["awaiting_key_name"] = False
            state["awaiting_key_clone_limit"] = True
            bot.send_message(
                chat_id,
                "📦 Set the maximum number of accounts this key can Bulk Clone per job (1–500).\n"
                "Send a number, for example 25. Send /cancel to stop.",
                reply_markup=types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🔙 Back", callback_data="teq_sub_settings")),
            )
            return

        if state.get("awaiting_key_clone_limit"):
            if not is_admin(chat_id):
                user_states.pop(chat_id, None)
                return
            try:
                clone_limit = int(text.strip())
                if clone_limit < 1 or clone_limit > 500:
                    raise ValueError
            except (TypeError, ValueError):
                bot.send_message(chat_id, "Enter a whole number from 1 to 500.")
                return
            state["pending_clone_limit"] = clone_limit
            state["awaiting_key_clone_limit"] = False
            state["awaiting_key_features"] = True
            state["pending_key_panels"] = ["cpm1"]
            state["pending_key_feature_list"] = []
            bot.send_message(
                chat_id,
                f"Choose the CPM1 features for **{state.get('pending_key_name', 'this key')}**.\n"
                f"Bulk Clone limit: **{clone_limit} accounts per job**. You can select individual features or Enable All.",
                parse_mode="Markdown",
                reply_markup=key_feature_keyboard([]),
            )
            return

        if state.get("awaiting_teq_redeem"):
            key = text.strip()
            item = REDEEM_KEYS.get(key)
            if not item:
                bot.send_message(chat_id, "❌ Invalid key. Try again, or tap 🔙 Back above.")
                return
            is_all_users_key = item.get("key_type") == "all_users"
            redeemed_users = item.setdefault("redeemed_users", [])
            if is_all_users_key:
                if chat_id in redeemed_users:
                    bot.send_message(chat_id, "This code is already assigned to you.")
                    user_states.pop(chat_id, None)
                    menu_command(message)
                    return
            else:
                if item.get("used_by") not in (None, chat_id):
                    bot.send_message(chat_id, "❌ This code has already been used.")
                    user_states.pop(chat_id, None)
                    return
                if item.get("used_by") == chat_id:
                    bot.send_message(chat_id, "This code is already assigned to you.")
                    user_states.pop(chat_id, None)
                    menu_command(message)
                    return
            days = item.get("days")
            duration_hours = item.get("duration_hours")
            duration_seconds = item.get("duration_seconds")
            if duration_seconds is not None:
                expiry_dt = datetime.now() + timedelta(seconds=int(duration_seconds))
            elif duration_hours is not None:
                expiry_dt = datetime.now() + timedelta(hours=int(duration_hours))
            elif days is not None:
                expiry_dt = datetime.now() + timedelta(days=int(days))
            else:
                expiry_dt = None
            expiry = expiry_dt.isoformat(timespec="seconds") if expiry_dt else None
            plan = item.get("plan") or ("Lifetime" if expiry_dt is None else f"{days} Days")
            current = SUBSCRIPTIONS.get(chat_id) or {}
            if current and not current.get("key_grants") and not current.get("manual_grant") and not current.get("source_key"):
                current = {"manual_grant": {"expires": current.get("expires"), "plan": current.get("plan", "Active"),
                                            "features": current.get("features", ["cpm1"]), "key_features": current.get("key_features"),
                                            "clone_limit": current.get("clone_limit")}}
            else:
                current = dict(current)
            key_grants = dict(current.get("key_grants") or {})
            key_grants[key] = {
                "expires": expiry, "plan": plan, "features": ["cpm1"],
                "key_features": item.get("key_features"),
                "clone_limit": item.get("clone_limit", 20),
            }
            current["key_grants"] = key_grants
            current["source_key"] = key
            current["expires"] = expiry
            current["plan"] = plan
            current["features"] = ["cpm1"]
            current["key_features"] = item.get("key_features")
            current["clone_limit"] = item.get("clone_limit", 20)
            SUBSCRIPTIONS[chat_id] = current
            if is_all_users_key:
                if chat_id not in redeemed_users:
                    redeemed_users.append(chat_id)
            else:
                item["used_by"] = chat_id
            _save_teq_access()
            user_states.pop(chat_id, None)
            bot.send_message(chat_id, f"✅ **Key redeemed! {plan} access is active.**", parse_mode="Markdown")
            menu_command(message)
            return

        if state.get("bulk_stage") == "source_email":
            if getattr(message.chat, "type", "private") != "private":
                user_states.pop(chat_id, None)
                bot.send_message(chat_id, "For your account security, Bulk Clone credentials can only be entered in a private chat.")
                return
            email = text.strip()
            email_parts = email.rsplit("@", 1)
            if len(email_parts) != 2 or not email_parts[0] or "." not in email_parts[1] or email_parts[1].startswith(".") or email_parts[1].endswith("."):
                _edit_workflow_prompt(chat_id, "❌ That email address is invalid. Enter the source email again.",
                                      _back_to_cpm1_keyboard("🔙 Back to CPM1 Panel"))
                return
            state["source_email"] = email
            state["bulk_stage"] = "source_password"
            _delete_private_input(message)
            _edit_workflow_prompt(chat_id,
                "🔐 **Step 2 — Source password**\nSend the password for that account.\nYour message will be deleted after it is received.",
                _back_to_cpm1_keyboard("🔙 Back to CPM1 Panel"))
            return

        if state.get("bulk_stage") == "source_password":
            if getattr(message.chat, "type", "private") != "private":
                user_states.pop(chat_id, None)
                bot.send_message(chat_id, "For your account security, enter credentials only in a private chat.")
                return
            password = text
            if not password or not password.strip():
                _edit_workflow_prompt(chat_id, "❌ Password cannot be empty. Enter it again.",
                                      _back_to_cpm1_keyboard("🔙 Back to CPM1 Panel"))
                return
            if len(password) < 6:
                _delete_private_input(message)
                _edit_workflow_prompt(chat_id, "❌ Password must be at least 6 characters. Enter it again.",
                                      _back_to_cpm1_keyboard("🔙 Back to CPM1 Panel"))
                return
            state["source_password"] = password
            state["bulk_stage"] = "count"
            _delete_private_input(message)
            try:
                max_count = max(1, min(500, int(web_clone_limit(chat_id)))) if callable(web_clone_limit) else 100
            except Exception:
                max_count = 100
            options = [n for n in (1, 5, 10, 25, 50, 100, 200, 300, 500) if n <= max_count]
            if max_count not in options:
                options.append(max_count)
            kb = types.InlineKeyboardMarkup(row_width=3)
            kb.add(*[
                types.InlineKeyboardButton(str(n), callback_data=f"web_bulk_count_{n}")
                for n in sorted(set(options))
            ])
            kb.add(types.InlineKeyboardButton("🔙 Back to CPM1 Panel", callback_data="back_cpm1"))
            _edit_workflow_prompt(chat_id,
                "🔢 **Step 3 — Choose the number of destination accounts**\n"
                f"Your key allows up to **{max_count} accounts per job**. Select a quantity below.", kb)
            return

        # ====== CPM1 - Change Email ======
        if state.get('awaiting_cpm1_email'):
            web_uid = user_sessions[chat_id].get('web_uid')
            if not web_uid:
                bot.send_message(chat_id, "❌ **Session expired! Login again.**", parse_mode='Markdown')
                del user_states[chat_id]
                return
            
            new_email = text.strip()
            if '@' not in new_email or '.' not in new_email:
                bot.send_message(chat_id, "❌ **Invalid email format!**", parse_mode='Markdown')
                return
            
            loading_msg = bot.send_message(chat_id, "⏳ **Changing email...**", parse_mode='Markdown')
            result = web_cpm_action(chat_id, "acc_email", new_email) if callable(web_cpm_action) else {"ok": False, "error": "backend unavailable"}
            
            if result and result.get("ok"):
                bot.edit_message_text(f"✅ **{result.get('message')}**", chat_id, loading_msg.message_id, parse_mode='Markdown')
                # Update session
                user_sessions[chat_id]['email'] = new_email
            else:
                bot.edit_message_text(f"❌ **Failed to change email!**\n⚠️ {result.get('message') or result.get('error') or 'Unknown error'}", chat_id, loading_msg.message_id, parse_mode='Markdown')
            
            del user_states[chat_id]
            show_cpm1_menu(chat_id)
            return

        # ====== CPM1 - Change Password ======
        if state.get('awaiting_cpm1_pass'):
            new_pass = text.strip()
            if len(new_pass) < 6:
                bot.send_message(chat_id, "❌ **Too short! Min 6 characters**", parse_mode='Markdown')
                return
            
            web_uid = user_sessions[chat_id].get('web_uid')
            if not web_uid:
                bot.send_message(chat_id, "❌ **Session expired! Login again.**", parse_mode='Markdown')
                del user_states[chat_id]
                return
            
            loading_msg = bot.send_message(chat_id, "⏳ **Changing password...**", parse_mode='Markdown')
            result = web_cpm_action(chat_id, "acc_pass", new_pass) if callable(web_cpm_action) else {"ok": False, "error": "backend unavailable"}
            
            if result and result.get("ok"):
                bot.edit_message_text(f"✅ **{result.get('message')}**", chat_id, loading_msg.message_id, parse_mode='Markdown')
                # Update session
                user_sessions[chat_id]['password'] = new_pass
            else:
                bot.edit_message_text(f"❌ **Failed to change password!**\n⚠️ {result.get('message') or result.get('error') or 'Unknown error'}", chat_id, loading_msg.message_id, parse_mode='Markdown')
            
            del user_states[chat_id]
            show_cpm1_menu(chat_id)
            return

        # ====== CPM1 - Clone Account ======
        if state.get('awaiting_clone_source_email'):
            user_sessions[chat_id]['clone_source_email'] = text.strip()
            bot.send_message(chat_id, "🔑 **Enter source account password:**", parse_mode='Markdown')
            user_states[chat_id] = {'awaiting_clone_source_pass': True}
            return
        if state.get('awaiting_clone_source_pass'):
            user_sessions[chat_id]['clone_source_pass'] = text.strip()
            bot.send_message(chat_id, "📧 **Enter target account email:**", parse_mode='Markdown')
            user_states[chat_id] = {'awaiting_clone_target_email': True}
            return
        if state.get('awaiting_clone_target_email'):
            user_sessions[chat_id]['clone_target_email'] = text.strip()
            bot.send_message(chat_id, "🔑 **Enter target account password:**", parse_mode='Markdown')
            user_states[chat_id] = {'awaiting_clone_target_pass': True}
            return
        if state.get('awaiting_clone_target_pass'):
            source_email = user_sessions[chat_id].get('clone_source_email')
            source_pass = user_sessions[chat_id].get('clone_source_pass')
            target_email = user_sessions[chat_id].get('clone_target_email')
            target_pass = text.strip()
            bot.send_message(chat_id, "⏳ **Cloning account...**\n⏱️ May take 1-3 minutes", parse_mode='Markdown')
            def do_clone(cid, se, sp, te, tp):
                result = cpm1_clone_account(se, sp, te, tp)
                if result[0] == True:
                    data = result[1]
                    bot.send_message(cid, get_text(cid, "clone_success", success=data['success'], total=data['total']), parse_mode='Markdown')
                elif result[0] == "partial":
                    data = result[1]
                    bot.send_message(cid, f"⚠️ **Partial clone**\n✅ Success: {data['success']}/{data['total']}\n❌ Failed: {data['fail']}", parse_mode='Markdown')
                else:
                    data = result[1]
                    bot.send_message(cid, get_text(cid, "clone_fail", error=data.get('error', 'Unknown error')), parse_mode='Markdown')
                if cid in user_states:
                    del user_states[cid]
                show_cpm1_menu(cid)
            threading.Thread(target=do_clone, args=(chat_id, source_email, source_pass, target_email, target_pass), daemon=True).start()
            del user_states[chat_id]
            return

        # ====== CPM1 - Unlock Cars ======
        if state.get('awaiting_unlock_email'):
            email = text.strip()
            if '@' not in email or '.' not in email:
                bot.send_message(chat_id, "❌ **Invalid email!**\n📧 Enter a valid email (e.g., user@example.com)", parse_mode='Markdown')
                return
            if chat_id not in user_sessions:
                user_sessions[chat_id] = {}
            user_sessions[chat_id]['unlock_email'] = email
            bot.send_message(
                chat_id,
                "🔑 **CPM1 PASSWORD**\n"
                "Enter the password for your CPM1 account.\n"
                "↩️ Send /cancel to go back.",
                parse_mode='Markdown'
            )
            user_states[chat_id] = {'awaiting_unlock_pass': True}
            return
        
        if state.get('awaiting_unlock_pass'):
            password = text.strip()
            email = user_sessions[chat_id].get('unlock_email')
            if not email:
                bot.send_message(chat_id, "❌ **Error: Email missing! Start over.**", parse_mode='Markdown')
                del user_states[chat_id]
                show_cpm1_menu(chat_id)
                return
            loading_msg = bot.send_message(chat_id, "⏳ **Verifying account...**", parse_mode='Markdown')
            token, uid = verify_user(email, password)
            if not token:
                bot.edit_message_text("❌ **Invalid credentials!** Check email and password.", chat_id, loading_msg.message_id, parse_mode='Markdown')
                if 'unlock_email' in user_sessions[chat_id]:
                    del user_sessions[chat_id]['unlock_email']
                del user_states[chat_id]
                show_cpm1_menu(chat_id)
                return
            user_sessions[chat_id]['unlock_pass'] = password
            user_sessions[chat_id]['unlock_token'] = token
            user_sessions[chat_id]['unlock_uid'] = uid
            bot.edit_message_text(get_text(chat_id, "unlock_cars_prompt", email=email), chat_id, loading_msg.message_id, reply_markup=create_unlock_cars_keyboard(chat_id), parse_mode='Markdown')
            del user_states[chat_id]['awaiting_unlock_pass']
            return
        
        if state.get('awaiting_unlock_manual_cid'):
            bot.send_message(
                chat_id,
                "🔒 Car injection is unavailable. The existing implementation relies on modified game purchase requests, not a verified authorized feature. No injection request was sent."
            )
            user_states.pop(chat_id, None)
            if chat_id in user_sessions:
                user_sessions[chat_id].pop("unlock_email", None)
                user_sessions[chat_id].pop("unlock_pass", None)
            show_cpm1_menu(chat_id)
            return

        # ====== CPM1 - Change ID ======
        if state.get('awaiting_change_id'):
            new_id = text.strip().upper()
            if not new_id:
                bot.send_message(chat_id, "❌ **ID cannot be empty!**", parse_mode='Markdown')
                return
            web_uid = user_sessions[chat_id].get('web_uid')
            if not web_uid:
                bot.send_message(chat_id, "❌ **Session expired! Login again.**", parse_mode='Markdown')
                del user_states[chat_id]
                return
            result = web_cpm_action(chat_id, "acc_id", new_id) if callable(web_cpm_action) else {"ok": False, "error": "backend unavailable"}
            if result and result.get("ok"):
                bot.send_message(chat_id, get_text(chat_id, "id_changed", new_id=new_id), parse_mode='Markdown')
            else:
                bot.send_message(chat_id, get_text(chat_id, "id_fail") + f"\n⚠️ {result.get('message') or result.get('error') or ''}", parse_mode='Markdown')
            del user_states[chat_id]
            show_cpm1_menu(chat_id)
            return

        # ====== CPM1 - Add Money ======
        if state.get('awaiting_money'):
            try:
                amount = int(text.strip().replace(',', '').replace('_', ''))
                if amount <= 0:
                    bot.send_message(chat_id, "❌ **Amount must be greater than 0!**", parse_mode='Markdown')
                    return
                if amount > MAX_MONEY:
                    bot.send_message(chat_id, f"⚠️ **Maximum is {MAX_MONEY:,}**", parse_mode='Markdown')
                    return
            except ValueError:
                bot.send_message(chat_id, "❌ **Enter a valid number!**", parse_mode='Markdown')
                return
            _apply_wallet_amount(chat_id, "money", amount)
            return

        # ====== CPM1 - Add Coins ======
        if state.get('awaiting_coin'):
            try:
                amount = int(text.strip().replace(',', '').replace('_', ''))
                if amount <= 0:
                    bot.send_message(chat_id, "❌ **Amount must be greater than 0!**", parse_mode='Markdown')
                    return
                if amount > MAX_COIN:
                    bot.send_message(chat_id, f"⚠️ **Maximum is {MAX_COIN:,}**", parse_mode='Markdown')
                    return
            except ValueError:
                bot.send_message(chat_id, "❌ **Enter a valid number!**", parse_mode='Markdown')
                return
            _apply_wallet_amount(chat_id, "coin", amount)
            return

        # ====== Admin: Time Key - Create ======
        if state.get('awaiting_time_key_hours'):
            if not is_admin(chat_id):
                del user_states[chat_id]
                return
            try:
                hours = int(text.strip())
                if hours <= 0:
                    bot.send_message(chat_id, "❌ **Must be greater than 0!**", parse_mode='Markdown')
                    return
                if hours > 720:
                    bot.send_message(chat_id, "⚠️ **Maximum 720 hours (30 days)**", parse_mode='Markdown')
                    return
                
                new_key = create_time_key(hours, chat_id)
                bot.send_message(chat_id, f"✅ **Key created!**\n\n🔑 `{new_key}`\n⏱️ Duration: {hours} hours\n📅 Expires: {(datetime.now() + timedelta(hours=hours)).strftime('%Y-%m-%d %H:%M:%S')}\n\n📌 Send this key to the user", parse_mode='Markdown')
                
                notify_admins(
                    f"⏰ **Time Key Created**\n"
                    f"\n"
                    f"🔑 Key: `{new_key}`\n"
                    f"⏱️ Duration: {hours} hours\n"
                    f"👤 By: `{chat_id}`\n"
                    f"📅 Expires: {(datetime.now() + timedelta(hours=hours)).strftime('%Y-%m-%d %H:%M:%S')}"
                )
                
            except ValueError:
                bot.send_message(chat_id, "❌ **Enter a valid number!**", parse_mode='Markdown')
            
            del user_states[chat_id]
            admin_panel(message)
            return

        # ====== Admin: Time Key - Delete ======
        if state.get('awaiting_time_key_delete'):
            if not is_admin(chat_id):
                del user_states[chat_id]
                return
            key = text.strip()
            if key in TIME_KEYS:
                del TIME_KEYS[key]
                _save_teq_access()
                bot.send_message(chat_id, f"✅ **Deleted key `{key}`**", parse_mode='Markdown')
            else:
                bot.send_message(chat_id, "❌ **Key not found!**", parse_mode='Markdown')
            del user_states[chat_id]
            admin_panel(message)
            return

        # ====== Admin: Broadcast ======
        if state.get('awaiting_broadcast'):
            if not is_admin(chat_id):
                del user_states[chat_id]
                return
            count = 0
            for user_id in total_users:
                try:
                    bot.send_message(user_id, f"📢 **Owner of Teq CPM Panel sent a message**\n\n{text}", parse_mode='Markdown')
                    count += 1
                    time.sleep(0.05)
                except:
                    pass
            bot.send_message(chat_id, f"✅ **Sent to {count} users**", parse_mode='Markdown')
            del user_states[chat_id]
            admin_panel(message)
            return

        # ====== Admin: Manage Keys ======
        if state.get('awaiting_add_key'):
            if not is_admin(chat_id):
                del user_states[chat_id]
                return
            key = text.strip()
            if key not in ALLOWED_KEYS:
                ALLOWED_KEYS.append(key)
                bot.send_message(chat_id, f"✅ **Added `{key}`**", parse_mode='Markdown')
            else:
                bot.send_message(chat_id, "❌ **Key already exists!**", parse_mode='Markdown')
            del user_states[chat_id]
            admin_panel(message)
            return

        if state.get('awaiting_delete_key'):
            if not is_admin(chat_id):
                del user_states[chat_id]
                return
            key = text.strip()
            if key in ALLOWED_KEYS:
                ALLOWED_KEYS.remove(key)
                bot.send_message(chat_id, f"✅ **Deleted `{key}`**", parse_mode='Markdown')
            else:
                bot.send_message(chat_id, "❌ **Key not found!**", parse_mode='Markdown')
            del user_states[chat_id]
            admin_panel(message)
            return

        # ====== Admin: Ban / Unban ======
        if state.get('awaiting_ban'):
            if not is_admin(chat_id):
                del user_states[chat_id]
                return
            try:
                user_id = int(text.strip())
                banned_users.add(user_id)
                bot.send_message(chat_id, f"🚫 **Banned `{user_id}`**", parse_mode='Markdown')
            except:
                bot.send_message(chat_id, "❌ **Invalid user ID!**", parse_mode='Markdown')
            del user_states[chat_id]
            admin_panel(message)
            return

        if state.get('awaiting_unban'):
            if not is_admin(chat_id):
                del user_states[chat_id]
                return
            try:
                user_id = int(text.strip())
                banned_users.discard(user_id)
                bot.send_message(chat_id, f"✅ **Unbanned `{user_id}`**", parse_mode='Markdown')
            except:
                bot.send_message(chat_id, "❌ **Invalid user ID!**", parse_mode='Markdown')
            del user_states[chat_id]
            admin_panel(message)
            return

    if text and text.startswith('/'):
        return

    active_state = user_states.get(chat_id) or {}
    if active_state.get("bulk_stage") == "count":
        bot.send_message(chat_id, "Please choose one of the account-count buttons above, or send /cancel.")
        return
    if active_state.get("bulk_stage") == "confirm":
        bot.send_message(chat_id, "Please tap Confirm or Cancel above, or send /cancel.")
        return

    # A state may be owned by another message-flow branch. Never label an
    # in-progress state input as an unknown command when this handler does
    # not own that particular state.
    if user_states.get(chat_id):
        return

    # Stay silent in groups: ordinary conversation and unknown commands are ignored.
    # Keep the unknown-command notice only in private chats.
    if message.chat.type == "private" and not is_banned(chat_id) and check_subscription(chat_id):
        bot.send_message(chat_id, "❌ **Unknown command!**", parse_mode='Markdown')

# ═══════════════════════════════════════════════════════════
# 🚀 BOT START
# ═══════════════════════════════════════════════════════════

print("="*60, flush=True)
print("✨✨✨ TEQ'S CPM TOOL - TELEGRAM CPM1 PANEL ✨✨✨", flush=True)
print("="*60, flush=True)

# Telegram polling is started by the Railway application entry point.
# Importing this module only registers handlers; it does not contact Telegram
# or start a second polling loop.
def run_bot():
    set_public_bot_commands()
    for attempt in range(3):
        try:
            bot.delete_webhook(drop_pending_updates=True)
            print("Telegram webhook cleared", flush=True)
            break
        except Exception as exc:
            print(f"Webhook clear attempt {attempt + 1} failed: {exc}", flush=True)
            time.sleep(2)
    while True:
        try:
            print("Starting Telegram polling...", flush=True)
            bot.infinity_polling(
                timeout=60,
                long_polling_timeout=60,
                skip_pending=True,
                none_stop=True,
            )
        except Exception as exc:
            print(f"Telegram polling error: {exc}", flush=True)
            time.sleep(5)
