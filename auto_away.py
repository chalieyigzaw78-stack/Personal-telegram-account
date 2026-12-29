"""
Telegram Personal-Account Auto-Away Responder + Math Calculator + YouTube Bridge
-----------------------------------------------
Logs in as YOUR Telegram account (not a bot) using Telethon.

FEATURES:
  - Away mode (toggle with .away / .back in Saved Messages)
  - Robot image sent before away text reply
  - Math calculator (any private chat)
  - Auto-forward from specific private chats
  - Forward EVERYTHING sent to you (any private chat) to one main account
  - Group mirror: forward EVERYTHING from one group to another
  - Media auto-save
  - Daily digest
  - Offline status when away
  - Session keepalive (get_me every 3 days to prevent session expiry)
  - YouTube downloader bridge (built in, same client/session):
      scheduler bot -> "DOWNLOAD:<url>[|<row_id>]" -> @Gozilla_bot -> video back

ENV VARS:
  TG_API_ID=
  TG_API_HASH=
  TG_SESSION_STRING=
  AWAY_MESSAGE=Hi {name}! Chalie is currently not active, will reply soon.
  AWAY_IMAGE_PATH=./away_robot.jpg
  AWAY_DEFAULT_HOURS=0   (auto-expire away mode after N hours when you send plain .away; 0 = never)
  AWAY_REPLY_COOLDOWN_MIN=60   (a person gets the away message again after this many minutes; 0 = every message)
  AWAY_DELETE_AFTER=10   (seconds before the away message is deleted from their chat; 0 = never delete)
  AWAY_NOTIFY_CONTACTS=true   (message everyone who got the away reply when you are back)
  AWAY_BACK_MESSAGE=Chalie is back online 👋
  FORWARD_TARGET=            (your main account: numeric ID or @username)
  FORWARD_EVERYTHING=true    (forward EVERY private message sent to you to FORWARD_TARGET)
  FORWARD_ALL_FROM=id1,id2,@username3
  FORWARD_KEYWORDS=urgent,invoice
  FORWARD_ON_MEDIA=true
  FORWARD_EXCLUDE=609517172  (never forward messages from these IDs/usernames)
  MEDIA_SAVE_DIR=./saved_media
  DIGEST_ENABLED=true
  DIGEST_TIME=20:00
  GROUP_SOURCE=  (comma-separated group usernames or IDs to mirror FROM)
  GROUP_TARGET=  (group username or ID to mirror TO)

  --- YouTube bridge (leave YT_SCHEDULER_BOT empty to disable) ---
  YT_SCHEDULER_BOT=   your scheduler bot username e.g. @MyYTSchedulerBot
  DOWNLOADER_BOT=     default Gozilla_bot
  QUALITY=            default 854p
  JOB_TIMEOUT=        seconds to wait per download (default 300)

  --- Lyrics bot (leave empty to disable) ---
  LYRICS_BOT_TOKEN=   token of YOUR new bot from @BotFather
  LYRICS_SOURCE_BOT=  username of the existing lyrics bot to ask
  LYRICS_TIMEOUT=     seconds to wait for each source-bot reply (default 60)
  LYRICS_PICK_TIMEOUT= seconds the user has to choose a track (default 90)
"""

import os
import re
import math as _math
import asyncio
import threading
import time
import tempfile
from urllib.parse import quote_plus
from datetime import datetime, date
from http.server import BaseHTTPRequestHandler, HTTPServer
from dotenv import load_dotenv
from telethon import TelegramClient, events, utils, Button
from telethon.sessions import StringSession
from telethon.tl.types import User
from telethon.tl.functions.account import UpdateStatusRequest

load_dotenv()

API_ID = int(os.environ["TG_API_ID"])
API_HASH = os.environ["TG_API_HASH"]
SESSION_STRING = os.environ.get("TG_SESSION_STRING", "")

AWAY_MESSAGE = os.environ.get(
    "AWAY_MESSAGE",
    "Hi {name}! Chalie is currently not active, will reply soon."
)

AWAY_IMAGE_PATH = os.environ.get("AWAY_IMAGE_PATH", "./away_robot.jpg")
AWAY_DEFAULT_HOURS = float(os.environ.get("AWAY_DEFAULT_HOURS", "0") or 0)
AWAY_NOTIFY_CONTACTS = os.environ.get("AWAY_NOTIFY_CONTACTS", "true").lower() == "true"
AWAY_REPLY_COOLDOWN_MIN = float(os.environ.get("AWAY_REPLY_COOLDOWN_MIN", "60") or 0)
AWAY_DELETE_AFTER = int(os.environ.get("AWAY_DELETE_AFTER", "10") or 0)
AWAY_BACK_MESSAGE = os.environ.get("AWAY_BACK_MESSAGE", "Chalie is back online 👋")

# --- Auto-forward config ---
FORWARD_TARGET = os.environ.get("FORWARD_TARGET", "")
FORWARD_KEYWORDS = [
    k.strip().lower() for k in os.environ.get("FORWARD_KEYWORDS", "").split(",") if k.strip()
]
FORWARD_ON_MEDIA = os.environ.get("FORWARD_ON_MEDIA", "false").lower() == "true"
# NEW: forward EVERY private message sent to you to FORWARD_TARGET
FORWARD_EVERYTHING = os.environ.get("FORWARD_EVERYTHING", "false").lower() == "true"
FORWARD_ALL_FROM_RAW = [
    x.strip() for x in os.environ.get("FORWARD_ALL_FROM", "").split(",") if x.strip()
]

# --- Forward exclude list (never forward messages from these IDs/usernames) ---
FORWARD_EXCLUDE_RAW = [
    x.strip() for x in os.environ.get("FORWARD_EXCLUDE", "609517172").split(",") if x.strip()
]

# --- Group mirror config ---
# GROUP_SOURCE supports multiple comma-separated channels: @chan1,@chan2,123456
GROUP_SOURCE_RAW = [
    x.strip() for x in os.environ.get("GROUP_SOURCE", "").split(",") if x.strip()
]
GROUP_TARGET = os.environ.get("GROUP_TARGET", "")

# GROUP_MIRROR_PAIRS: comma-separated @source>@target pairs
# e.g. @chan1>@dest1,@chan2>@dest2
GROUP_MIRROR_PAIRS_RAW = [
    x.strip() for x in os.environ.get("GROUP_MIRROR_PAIRS", "").split(",") if x.strip()
]

# --- Media organizer config ---
MEDIA_SAVE_DIR = os.environ.get("MEDIA_SAVE_DIR", "./saved_media")

# --- Daily digest config ---
DIGEST_ENABLED = os.environ.get("DIGEST_ENABLED", "false").lower() == "true"
DIGEST_TIME = os.environ.get("DIGEST_TIME", "20:00")

# --- YouTube bridge config ---
YT_SCHEDULER_BOT = os.environ.get("YT_SCHEDULER_BOT", "").strip().lstrip("@")
DOWNLOADER_BOT = os.environ.get("DOWNLOADER_BOT", "Gozilla_bot").strip().lstrip("@")
QUALITY = os.environ.get("QUALITY", "854p")
JOB_TIMEOUT = int(os.environ.get("JOB_TIMEOUT", "300"))
BRIDGE_ENABLED = bool(YT_SCHEDULER_BOT)

# --- About-me bot config ---
ABOUT_BOT_TOKEN = os.environ.get("ABOUT_BOT_TOKEN", "").strip()


# --- Lyrics bot config (users -> YOUR bot -> source lyrics bot -> back to user) ---
LYRICS_BOT_TOKEN = os.environ.get("LYRICS_BOT_TOKEN", "").strip()
LYRICS_SOURCE_BOT = os.environ.get("LYRICS_SOURCE_BOT", "").strip().lstrip("@")
LYRICS_TIMEOUT = int(os.environ.get("LYRICS_TIMEOUT", "60"))
LYRICS_PICK_TIMEOUT = int(os.environ.get("LYRICS_PICK_TIMEOUT", "90"))
LYRICS_ENABLED = bool(LYRICS_BOT_TOKEN and LYRICS_SOURCE_BOT)

lyrics_client = None
lyrics_jobs = None
lyrics_username = ""
lyrics_current = {"user_id": None, "job_id": 0, "stage": None, "clicked": set(),
                  "choices": [], "title": "", "last": 0.0,
                  "listed": None, "picked": None, "first": None}

# In-memory state
is_away = False
already_replied_to = set()
away_until = None             # monotonic time when away mode expires (None = never)
away_started = None           # monotonic time when away mode started
away_senders = {}             # {sender_id: {"name", "count"}} who wrote while away
away_last_reply = {}          # {sender_id: monotonic time of the last away reply}
my_id = None                  # your own Telegram user id (set in main)
forward_target_entity = None
forward_all_from_ids = set()
forward_exclude_ids = set()   # never forward from these IDs
group_source_ids = set()      # normalized marked chat ids for ALL source channels
group_target_entity = None
mirror_pairs = {}             # {source_chat_id: target_entity} from GROUP_MIRROR_PAIRS
daily_stats = {}
last_digest_date = None

# About-me pages (set via Saved Messages: .set1 Title | Content)
about_pages = {}              # {title: content} ordered dict of topic pages
about_shown_to = {}           # {sender_id: title} — one topic per person

# Album buffering: {grouped_id: (target, [messages], flush_task)}
_album_buffer = {}

# Bridge state: one download at a time so Gozilla replies can't get mixed up
bridge_jobs = None  # created in main() once the event loop is running
bridge_current = {"job": None, "done": None, "clicked": set()}

client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)

# Secondary bot client — used ONLY for sending inline-button messages and
# handling their CallbackQuery events (personal accounts cannot do this).
bot_client = None  # initialized in main() if ABOUT_BOT_TOKEN is set


# --- Session keepalive (prevents Telegram from expiring the session) ----------

async def session_keepalive_loop():
    """
    Call get_me() every 3 days to prevent Telegram from expiring the session
    due to "terminate inactive sessions". This is the fix for weekly disconnects.
    """
    INTERVAL = 3 * 24 * 60 * 60  # 3 days in seconds
    while True:
        await asyncio.sleep(INTERVAL)
        try:
            me = await client.get_me()
            print(f"[keepalive] Session active — logged in as {me.first_name} (ID {me.id})")
        except Exception as e:
            print(f"[keepalive] get_me() failed: {e}")


# --- Offline-status control ---

async def set_telegram_offline(offline: bool):
    try:
        await client(UpdateStatusRequest(offline=offline))
        print(f"[presence] Set account -> {'offline' if offline else 'online'}")
    except Exception as e:
        print(f"[presence] Failed: {e}")


async def offline_keepalive_loop():
    while True:
        if is_away:
            await set_telegram_offline(True)
        await asyncio.sleep(30)


# --- Away expiry + "I'm back" notification ---

def _fmt_duration(seconds: int) -> str:
    seconds = int(seconds)
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    parts = []
    if d:
        parts.append(f"{d}d")
    if h:
        parts.append(f"{h}h")
    if m or not parts:
        parts.append(f"{m}m")
    return " ".join(parts)


async def notify_me(text: str):
    """
    Messages sent by a BOT to you trigger a real push notification.
    Messages you send to your own Saved Messages do not, so we use a bot when
    one is configured (you must press /start on that bot once) and fall back
    to Saved Messages otherwise.
    """
    if my_id:
        for bot in (bot_client, lyrics_client):
            if bot is not None:
                try:
                    await bot.send_message(my_id, text)
                    return
                except Exception as e:
                    print(f"[notify] bot send failed (press /start on the bot?): {e}")
    try:
        await client.send_message("me", text)
    except Exception as e:
        print(f"[notify] Saved Messages send failed: {e}")


async def end_away(reason: str):
    """Turn away mode off (reason: 'manual' or 'expired') and notify you."""
    global is_away, away_until, away_started
    if not is_away:
        return
    elapsed = int(time.monotonic() - away_started) if away_started else 0
    senders = dict(away_senders)
    replied = set(already_replied_to)

    is_away = False
    away_until = None
    away_started = None
    already_replied_to.clear()
    away_senders.clear()
    away_last_reply.clear()
    await set_telegram_offline(False)

    head = "⏰ Away mode expired" if reason == "expired" else "✅ Away mode ended"
    lines = [f"{head} — you were away {_fmt_duration(elapsed)}."]
    if senders:
        total = sum(v["count"] for v in senders.values())
        lines.append(f"📨 {total} message(s) from {len(senders)} person(s):")
        for v in sorted(senders.values(), key=lambda x: -x["count"]):
            lines.append(f"  • {v['name']}: {v['count']}")
    else:
        lines.append("📭 Nobody wrote to you while you were away.")
    await notify_me("\n".join(lines))
    print(f"[state] Away mode ended ({reason})")

    # Optional: tell the people who got the away reply that you are back
    if AWAY_NOTIFY_CONTACTS:
        for uid in replied:
            try:
                name = senders.get(uid, {}).get("name", "")
                try:
                    msg = AWAY_BACK_MESSAGE.format(name=name)
                except (KeyError, IndexError):
                    msg = AWAY_BACK_MESSAGE
                await client.send_message(uid, msg)
                await asyncio.sleep(2)
            except Exception as e:
                print(f"[state] Could not notify {uid}: {e}")


async def away_expiry_loop():
    while True:
        await asyncio.sleep(15)
        if is_away and away_until is not None and time.monotonic() >= away_until:
            print("[state] Away mode expired")
            try:
                await end_away("expired")
            except Exception as e:
                print(f"[state] end_away failed: {e}")


async def _delete_later(chat_id, messages, delay):
    await asyncio.sleep(delay)
    try:
        ids = [m.id for m in messages if m is not None]
        if ids:
            await client.delete_messages(chat_id, ids, revoke=True)
            print(f"[auto-reply] Deleted away message(s) in chat {chat_id}")
    except Exception as e:
        print(f"[auto-reply] Could not delete away message: {e}")


def schedule_away_delete(chat_id, messages):
    """Delete the away reply (for both sides) a few seconds after sending it."""
    if AWAY_DELETE_AFTER > 0 and messages:
        asyncio.create_task(_delete_later(chat_id, messages, AWAY_DELETE_AFTER))


# --- Math calculator (scientific, full order of operations) ---

# Safe names allowed inside eval
_SAFE_GLOBALS = {
    "__builtins__": {},
    "abs": abs, "round": round, "pow": pow,
    "sqrt": _math.sqrt, "log": _math.log, "log10": _math.log10,
    "log2": _math.log2, "sin": _math.sin, "cos": _math.cos,
    "tan": _math.tan, "asin": _math.asin, "acos": _math.acos,
    "atan": _math.atan, "atan2": _math.atan2,
    "floor": _math.floor, "ceil": _math.ceil,
    "pi": _math.pi, "e": _math.e,
    "factorial": _math.factorial,
}


def _clean_expr(expr: str) -> str:
    """Normalise an expression string so Python eval can handle it."""
    expr = expr.strip()
    # Remove thousands-separating commas (e.g. 1,000 → 1000)
    expr = re.sub(r'(\d),(\d)', r'\1\2', expr)
    # Replace common alternate symbols
    expr = expr.replace("×", "*").replace("÷", "/").replace("^", "**")
    # Replace 'x' used as multiply only when surrounded by digits/spaces
    expr = re.sub(r'(?<=[\d\s])[xX](?=[\d\s])', '*', expr)
    return expr


def _safe_eval(expr: str):
    """Evaluate a mathematical expression safely. Returns (result, error_str)."""
    try:
        result = eval(expr, _SAFE_GLOBALS, {})   # noqa: S307
        return result, None
    except ZeroDivisionError:
        return None, "Division by zero"
    except Exception as e:
        return None, str(e)


def _fmt(value) -> str:
    """Format a number nicely — no trailing .0 for integers."""
    if isinstance(value, float) and value.is_integer():
        return f"{int(value):,}"
    if isinstance(value, float):
        # Up to 10 significant digits, strip trailing zeros
        s = f"{value:.10g}"
        return s
    return f"{value:,}"


def parse_and_calculate(text: str):
    """
    Scientific calculator.

    Handles:
      • Full order-of-operations:  3+6*5+9  →  42
      • Multi-line with per-line results + grand total
      • Optional label prefix:  "Apples = 3*5"
      • Functions: sqrt(), sin(), log(), factorial(), …
      • Constants: pi, e
      • Exponent: 2^10 or 2**10
      • Percent: 200*15% → 30  (% converted to /100)
    """
    lines = text.strip().splitlines()
    results = []
    grand_total = 0.0
    found_any = False

    for raw_line in lines:
        raw_line = raw_line.strip()
        if not raw_line:
            continue

        # Try to split "Label = expression" or just "expression"
        label = ""
        expr_part = raw_line
        label_match = re.match(r'^([^=\d(]+?)\s*=\s*(.+)$', raw_line)
        if label_match:
            possible_label = label_match.group(1).strip()
            possible_expr = label_match.group(2).strip()
            # Only treat as label if the left side has no digits (avoid "3+2 = ?" style)
            if not re.search(r'\d', possible_label):
                label = possible_label
                expr_part = possible_expr

        # Normalise percent signs before cleaning  e.g. 15% → 0.15
        expr_part = re.sub(r'(\d+(?:\.\d+)?)\s*%', lambda m: str(float(m.group(1)) / 100), expr_part)

        clean = _clean_expr(expr_part)

        # Only try eval if the expression contains a digit or known constant
        if not re.search(r'[\d]|pi|e\b', clean):
            results.append(raw_line)
            continue

        value, err = _safe_eval(clean)
        if err is not None or value is None:
            results.append(raw_line)
            continue

        found_any = True
        try:
            grand_total += float(value)
        except (TypeError, ValueError):
            pass

        fmt_val = _fmt(value)
        if label:
            results.append(f"{label} = {expr_part} = {fmt_val}")
        else:
            results.append(f"{expr_part} = {fmt_val}")

    if not found_any:
        return None

    if len([r for r in results if "=" in r]) > 1:
        # Only show grand total when there are multiple calculations
        results.append("")
        results.append(f"Total = {_fmt(grand_total)}")

    return "\n".join(results)


# --- Helpers ---

def sender_display_name(sender) -> str:
    if isinstance(sender, User):
        name = " ".join(filter(None, [sender.first_name, sender.last_name])).strip()
        if not name:
            name = sender.username or f"id{sender.id}"
        return name
    return getattr(sender, "title", None) or f"id{getattr(sender, 'id', 'unknown')}"


def build_away_message(sender) -> str:
    if isinstance(sender, User) and sender.first_name:
        name = sender.first_name
    else:
        name = sender_display_name(sender)
    try:
        return AWAY_MESSAGE.format(name=name)
    except (KeyError, IndexError):
        return AWAY_MESSAGE


def safe_filename_part(name: str) -> str:
    return re.sub(r'[^a-zA-Z0-9_-]', "_", name)[:40]


# --- Resolve helpers ---

async def resolve_from_dialogs(target_id: int):
    """
    Search dialogs for a match by either the bare entity id OR the
    normalized 'marked' peer id (the form Telethon uses for event.chat_id,
    e.g. -100xxxxxxxxxx for supergroups/channels).
    """
    try:
        async for dialog in client.iter_dialogs():
            if dialog.entity.id == target_id or utils.get_peer_id(dialog.entity) == target_id:
                return dialog.entity
    except Exception as e:
        print(f"[resolve] Error: {e}")
    return None


async def resolve_any_chat(value: str):
    """
    Resolve a username or numeric ID (bare or marked/-100 form) to an entity.
    """
    value = value.strip()
    if not value:
        raise ValueError("empty value")

    if value.lstrip("-").isdigit():
        raw_id = int(value)
        found = await resolve_from_dialogs(raw_id)
        if found:
            return found
        try:
            return await client.get_entity(raw_id)
        except Exception:
            pass
        if str(raw_id).startswith("-100"):
            try:
                bare_id = int(str(raw_id)[4:])
                return await client.get_entity(bare_id)
            except Exception:
                pass
        raise ValueError(f"could not resolve ID {raw_id}")

    return await client.get_entity(value)


async def resolve_forward_target():
    global forward_target_entity
    if not FORWARD_TARGET:
        print("[forward] No FORWARD_TARGET set.")
        return
    try:
        forward_target_entity = await resolve_any_chat(FORWARD_TARGET)
        print(f"[forward] Target resolved: {sender_display_name(forward_target_entity)}")
    except Exception as e:
        print(f"[forward] Could not resolve FORWARD_TARGET: {e}")


async def resolve_forward_all_from():
    global forward_all_from_ids
    if not FORWARD_ALL_FROM_RAW:
        print("[forward] No FORWARD_ALL_FROM set.")
        return
    print(f"[forward] Resolving {len(FORWARD_ALL_FROM_RAW)} FORWARD_ALL_FROM entries...")
    for entry in FORWARD_ALL_FROM_RAW:
        try:
            if entry.lstrip("-").isdigit():
                target_id = int(entry)
                entity = await resolve_from_dialogs(target_id)
                forward_all_from_ids.add(target_id)
                name = sender_display_name(entity) if entity else str(target_id)
                print(f"[forward] ✅ {name} → ID {target_id}")
            else:
                entity = await client.get_entity(entry)
                forward_all_from_ids.add(entity.id)
                print(f"[forward] ✅ {entry} → ID {entity.id}")
        except Exception as e:
            print(f"[forward] ❌ Could not resolve '{entry}': {e}")
    print(f"[forward] Active IDs: {forward_all_from_ids}")


async def resolve_forward_exclude():
    global forward_exclude_ids
    for entry in FORWARD_EXCLUDE_RAW:
        try:
            if entry.lstrip("-").isdigit():
                forward_exclude_ids.add(int(entry))
                print(f"[forward] 🚫 Excluded ID: {entry}")
            else:
                entity = await client.get_entity(entry)
                forward_exclude_ids.add(entity.id)
                print(f"[forward] 🚫 Excluded: {entry} → ID {entity.id}")
        except Exception as e:
            print(f"[forward] ❌ Could not resolve exclude '{entry}': {e}")


async def resolve_group_mirror():
    """
    Resolves all GROUP_SOURCE entries (comma-separated) and GROUP_TARGET.
    group_source_ids holds the normalized 'marked' peer ids for direct
    comparison against event.chat_id.
    """
    global group_source_ids, group_target_entity

    print(f"[mirror] GROUP_SOURCE_RAW = {GROUP_SOURCE_RAW}")
    print(f"[mirror] GROUP_TARGET = {GROUP_TARGET!r}")

    if not GROUP_SOURCE_RAW or not GROUP_TARGET:
        print("[mirror] GROUP_SOURCE or GROUP_TARGET not set — mirror disabled.")
        return

    print(f"[mirror] Resolving {len(GROUP_SOURCE_RAW)} source channel(s)...")
    for entry in GROUP_SOURCE_RAW:
        try:
            print(f"[mirror] Trying to resolve '{entry}'...")
            source_entity = await resolve_any_chat(entry)
            marked_id = utils.get_peer_id(source_entity)
            group_source_ids.add(marked_id)
            title = getattr(source_entity, 'title', entry)
            print(f"[mirror] ✅ Source: {title} → chat_id {marked_id}")
        except Exception as e:
            print(f"[mirror] ❌ Could not resolve source '{entry}': {type(e).__name__}: {e}")

    if not group_source_ids:
        print("[mirror] ❌ No sources resolved — mirror disabled.")
        return

    try:
        print(f"[mirror] Trying to resolve target '{GROUP_TARGET}'...")
        group_target_entity = await resolve_any_chat(GROUP_TARGET)
        print(f"[mirror] ✅ Target: {getattr(group_target_entity, 'title', GROUP_TARGET)}")
    except Exception as e:
        print(f"[mirror] ❌ Could not resolve GROUP_TARGET: {type(e).__name__}: {e}")


async def resolve_mirror_pairs():
    """
    Resolves GROUP_MIRROR_PAIRS entries like @source>@target
    into {source_chat_id: target_entity} stored in mirror_pairs.
    """
    global mirror_pairs
    if not GROUP_MIRROR_PAIRS_RAW:
        print("[pairs] No GROUP_MIRROR_PAIRS set.")
        return
    print(f"[pairs] Resolving {len(GROUP_MIRROR_PAIRS_RAW)} mirror pair(s)...")
    for pair in GROUP_MIRROR_PAIRS_RAW:
        if ">" not in pair:
            print(f"[pairs] ❌ Invalid pair (no '>'): {pair!r}")
            continue
        src_raw, _, tgt_raw = pair.partition(">")
        src_raw = src_raw.strip()
        tgt_raw = tgt_raw.strip()
        try:
            src_entity = await resolve_any_chat(src_raw)
            src_id = utils.get_peer_id(src_entity)
        except Exception as e:
            print(f"[pairs] ❌ Could not resolve source '{src_raw}': {e}")
            continue
        try:
            tgt_entity = await resolve_any_chat(tgt_raw)
        except Exception as e:
            print(f"[pairs] ❌ Could not resolve target '{tgt_raw}': {e}")
            continue
        mirror_pairs[src_id] = tgt_entity
        src_title = getattr(src_entity, 'title', src_raw)
        tgt_title = getattr(tgt_entity, 'title', tgt_raw)
        print(f"[pairs] ✅ {src_title} → {tgt_title} (src_id={src_id})")
    print(f"[pairs] Active pairs: {len(mirror_pairs)}")


# --- Mirror copy helper ---

def _strip_links(text: str, target_username: str = "") -> str:
    """
    Clean mirrored message text:
    - Keep first #hashtag line (title)
    - Remove all other #hashtag lines/words
    - Remove entire line if it contains any URL
    - Replace @username mentions with target channel username
    """
    if not text:
        return text

    lines = text.splitlines()
    cleaned = []
    first_hashtag_seen = False

    for line in lines:
        # Remove entire line if it contains a URL
        if re.search(r'https?://\S+|t\.me/\S+|tiktok\.com/\S+', line):
            continue

        # Handle lines with hashtags
        if '#' in line:
            if not first_hashtag_seen:
                # Keep the first hashtag line as-is (it's the title)
                first_hashtag_seen = True
                cleaned.append(line)
            else:
                # Remove hashtags from the line, keep other text
                new_line = re.sub(r'#\S+', '', line).strip()
                if new_line:
                    cleaned.append(new_line)
            continue

        cleaned.append(line)

    result = "\n".join(cleaned)

    # Replace @username mentions with target username
    if target_username:
        tgt = target_username if target_username.startswith("@") else f"@{target_username}"
        result = re.sub(r'@[\w]+', tgt, result)

    # Clean up extra blank lines and spaces
    result = re.sub(r' {2,}', ' ', result)
    result = re.sub(r'\n{3,}', '\n\n', result)
    return result.strip()


async def mirror_copy(message, target):
    """
    Re-send a message as our own (not forwarded).
    - Keeps first #hashtag (title), removes rest
    - Removes entire lines that contain URLs
    - Replaces @mentions with target username
    - Re-sends media with cleaned caption
    """
    import tempfile
    try:
        # Get target username for @mention replacement
        target_username = getattr(target, 'username', '') or ''

        raw_text = message.text or message.message or ""
        clean_text = _strip_links(raw_text, target_username)

        if message.media:
            # Download to a temp file and re-send
            with tempfile.TemporaryDirectory() as tmpdir:
                path = await client.download_media(message, file=tmpdir)
                if path:
                    await client.send_file(
                        target,
                        file=path,
                        caption=clean_text or None,
                        force_document=False,
                    )
                    print(f"[mirror] ✅ Re-sent media to target")
                else:
                    print(f"[mirror] ⚠️ Could not download media — skipped")
        elif clean_text:
            await client.send_message(target, clean_text)
            print(f"[mirror] ✅ Re-sent text to target")
        else:
            print(f"[mirror] ⚠️ Empty message after stripping — skipped")
    except Exception as e:
        print(f"[mirror] ❌ mirror_copy failed: {e}")


# --- Handlers ---

@client.on(events.NewMessage(outgoing=True, chats="me"))
async def toggle_handler(event):
    global is_away, already_replied_to, about_pages, away_until, away_started
    raw = (event.raw_text or "").strip()
    text = raw.lower()

    away_match = re.match(r'^\.away(?:\s+(\d+)\s*([mhd]))?$', text)
    if away_match:
        # .away          -> AWAY_DEFAULT_HOURS (0 = until .back)
        # .away 30m / .away 2h / .away 1d -> auto-expire after that time
        amount, unit = away_match.groups()
        seconds = 0
        if amount:
            seconds = int(amount) * {"m": 60, "h": 3600, "d": 86400}[unit]
        elif AWAY_DEFAULT_HOURS > 0:
            seconds = int(AWAY_DEFAULT_HOURS * 3600)
        is_away = True
        already_replied_to.clear()
        away_senders.clear()
        away_last_reply.clear()
        away_started = time.monotonic()
        away_until = (away_started + seconds) if seconds else None
        await set_telegram_offline(True)
        when = f"for {_fmt_duration(seconds)}" if seconds else "until you send .back"
        await event.reply(f"✅ Away mode ON {when}")
        print(f"[state] Away mode enabled ({when})")

    elif text == ".back":
        if is_away:
            await end_away("manual")
            await event.reply("✅ Away mode OFF")
        else:
            await event.reply("You are not in away mode.")

    elif re.match(r'^\.set\d+\s+', raw, re.IGNORECASE):
        # Format: .set1 Title | Content
        # or:     .set2 Title (content on next lines after |)
        body = re.sub(r'^\.set\d+\s+', '', raw, count=1, flags=re.IGNORECASE)
        if '|' in body:
            title_part, _, content_part = body.partition('|')
            title = title_part.strip()
            content = content_part.strip()
        else:
            title = body.strip()
            content = ""
        if title:
            about_pages[title] = content
            count = len(about_pages)
            topics_list = "\n".join(f"  {i+1}. {t}" for i, t in enumerate(about_pages.keys()))
            await event.reply(
                f"✅ Saved topic: *{title}*\n\n"
                f"📋 All topics ({count}):\n{topics_list}\n\n"
                f"To remove, use: .del {title}"
            )
            print(f"[about] Set topic '{title}' ({len(content)} chars)")

    elif re.match(r'^\.del\s+', raw, re.IGNORECASE):
        title = re.sub(r'^\.del\s+', '', raw, count=1, flags=re.IGNORECASE).strip()
        if title in about_pages:
            del about_pages[title]
            await event.reply(f"🗑 Removed topic: *{title}*")
            print(f"[about] Removed topic '{title}'")
        else:
            await event.reply(f"❓ Topic not found: {title}")

    elif text == ".topics":
        if about_pages:
            lines = "\n".join(f"  {i+1}. {t}" for i, t in enumerate(about_pages.keys()))
            await event.reply(f"📋 Saved topics ({len(about_pages)}):\n{lines}")
        else:
            await event.reply("No topics set yet. Use: .set1 Title | Content")


about_bot_username = ""   # resolved at startup from bot_client


async def user_send_about_prompt(sender_id: int):
    """
    Personal account sends the yes/no prompt and returns the sent message.
    - If bot is available: URL button -> opens bot with deep link (works without prior /start)
    - Fallback: plain text asking them to reply
    """
    if about_bot_username:
        # URL button — personal accounts CAN send these
        deep_link = f"https://t.me/{about_bot_username}?start=ab{sender_id}"
        sent = await client.send_message(
            sender_id,
            "ቻሌ አሁን ኦንላይን አይደለም።\n\nስለ ቻሌ ማወቅ ይፈልጋሉ?",
            buttons=[
                [Button.url("አዎ — ስለ ቻሌ ✅", url=deep_link)]
            ]
        )
        print(f"[about] Sent URL-button prompt to {sender_id}")
        return sent
    else:
        # No bot — plain away message
        return await client.send_message(
            sender_id,
            "ቻሌ አሁን ኦንላይን አይደለም።\n\nስለ ቻሌ ማወቅ ይፈልጋሉ?\n\n👉 አዎ ወይም አይ ብለው ይላኩ"
        )


async def bot_send_topic_menu(sender_id: int):
    """Bot sends the topic-selection inline-button menu."""
    if bot_client is None or not about_pages:
        return
    try:
        topic_buttons = [
            [Button.inline(title, data=f"tp:{sender_id}:{i}")]
            for i, title in enumerate(about_pages.keys())
        ]
        await bot_client.send_message(
            sender_id,
            "ስለ ቻሌ ምን ማወቅ ይፈልጋሉ?\n\nከዚህ ውስጥ አንዱን ይምረጡ:",
            buttons=topic_buttons
        )
        print(f"[about] Bot sent topic menu to {sender_id}")
    except Exception as e:
        print(f"[about] ❌ Bot failed to send topic menu: {e}")


def register_bot_handlers():
    """Register handlers on the bot client."""

    @bot_client.on(events.NewMessage(pattern=r"^/start ab(\d+)$"))
    async def on_start_deep(event):
        """User opened bot via deep link — show topic menu immediately."""
        sender_id = int(event.pattern_match.group(1))
        if not about_pages:
            await event.respond("ቻሌ ሲመለስ ያነጋግሩ። 🙏")
            return
        topic_buttons = [
            [Button.inline(title, data=f"tp:{sender_id}:{i}")]
            for i, title in enumerate(about_pages.keys())
        ]
        await event.respond(
            "ስለ ቻሌ ምን ማወቅ ይፈልጋሉ?\n\nከዚህ ውስጥ አንዱን ይምረጡ:",
            buttons=topic_buttons
        )

    @bot_client.on(events.NewMessage(pattern=r"^/start$"))
    async def on_start_plain(event):
        await event.respond("ሰላም! 👋 ይህ ስለ ቻሌ የሚነግርዎ AI ነው።")

    @bot_client.on(events.CallbackQuery(pattern=b"^ay:"))
    async def on_no(event):
        await event.answer()
        await event.edit("እሺ! ቻሌ ሲመለስ ይጠብቁ። 🙏", buttons=None)

    @bot_client.on(events.CallbackQuery(pattern=b"^tp:"))
    async def on_topic(event):
        parts = event.data.decode().split(":", 2)
        sender_id = int(parts[1])
        idx = int(parts[2])
        titles = list(about_pages.keys())
        if idx >= len(titles):
            await event.answer("ርዕሱ አልተገኘም።", alert=True)
            return
        title = titles[idx]
        if sender_id in about_shown_to:
            already = about_shown_to[sender_id]
            await event.answer(f"አስቀድሞ «{already}» አይተዋል። አንድ ርዕስ ብቻ።", alert=True)
            return
        content = about_pages.get(title, "")
        about_shown_to[sender_id] = title
        await event.edit(f"📌 *{title}*\n\n{content}", buttons=None)
        await event.answer()
        print(f"[about] Showed topic '{title}' to {sender_id}")


@client.on(events.NewMessage(incoming=True))
async def message_handler(event):
    """Handle ALL incoming messages — private and group."""

    # ── GROUP MIRROR ──────────────────────────────────────────────────────
    if not event.is_private:
        # Determine target for this message
        mirror_target = None
        if group_source_ids and group_target_entity and event.chat_id in group_source_ids:
            mirror_target = group_target_entity
        elif event.chat_id in mirror_pairs:
            mirror_target = mirror_pairs[event.chat_id]

        if mirror_target:
            msg = event.message
            gid = getattr(msg, 'grouped_id', None)
            if gid:
                # Album: buffer messages and flush together after short delay
                if gid in _album_buffer:
                    _album_buffer[gid][1].append(msg)
                    # Reset flush timer
                    _album_buffer[gid][2].cancel()
                else:
                    _album_buffer[gid] = [mirror_target, [msg], None]

                async def flush_album(grouped_id=gid):
                    await asyncio.sleep(1.5)
                    entry = _album_buffer.pop(grouped_id, None)
                    if not entry:
                        return
                    tgt, msgs, _ = entry
                    # Sort by message id to preserve order
                    msgs.sort(key=lambda m: m.id)
                    # Send as album: collect media files first
                    import tempfile
                    try:
                        target_username = getattr(tgt, 'username', '') or ''
                        # Caption from last message that has text
                        caption_msg = next((m for m in reversed(msgs) if m.text or m.message), msgs[-1])
                        raw_text = caption_msg.text or caption_msg.message or ""
                        clean_caption = _strip_links(raw_text, target_username)
                        with tempfile.TemporaryDirectory() as tmpdir:
                            files = []
                            for m in msgs:
                                if m.media:
                                    p = await client.download_media(m, file=tmpdir)
                                    if p:
                                        files.append(p)
                            if files:
                                await client.send_file(
                                    tgt,
                                    file=files,
                                    caption=clean_caption or None,
                                    force_document=False,
                                )
                                print(f"[mirror] ✅ Sent album ({len(files)} files) to target")
                            elif clean_caption:
                                await client.send_message(tgt, clean_caption)
                    except Exception as e:
                        print(f"[mirror] ❌ Album flush failed: {e}")

                task = asyncio.create_task(flush_album())
                _album_buffer[gid][2] = task
            else:
                await mirror_copy(msg, mirror_target)

        return

    # ── PRIVATE CHAT ──────────────────────────────────────────────────────
    sender = await event.get_sender()
    # Bots (including the scheduler bot and Gozilla) are handled by the
    # bridge handlers below, never by the away/calculator logic.
    if sender is None or getattr(sender, "bot", False):
        return

    sender_id = sender.id
    message_text = event.raw_text or ""

    # Daily stats
    name = sender_display_name(sender)
    entry = daily_stats.setdefault(sender_id, {"name": name, "count": 0})
    entry["count"] += 1
    entry["name"] = name

    # Remember who wrote while away (for the "I'm back" summary)
    if is_away:
        rec = away_senders.setdefault(sender_id, {"name": name, "count": 0})
        rec["count"] += 1
        rec["name"] = name

    # Media organizer
    if event.message.media:
        try:
            os.makedirs(MEDIA_SAVE_DIR, exist_ok=True)
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            prefix = f"{safe_filename_part(name)}_{ts}"
            saved_path = await client.download_media(
                event.message, file=os.path.join(MEDIA_SAVE_DIR, prefix)
            )
            if saved_path:
                print(f"[media] Saved from {name} -> {saved_path}")
        except Exception as e:
            print(f"[media] Failed to save media from {name}: {e}")

    # Auto-forward
    should_forward = False
    if forward_target_entity is not None and sender_id not in forward_exclude_ids:
        if FORWARD_EVERYTHING:
            # Forward every private message sent to you to the main account
            should_forward = True
        elif forward_all_from_ids and sender_id in forward_all_from_ids:
            should_forward = True
            print(f"[forward] Matched FORWARD_ALL_FROM: {name}")
        elif event.message.media and FORWARD_ON_MEDIA:
            should_forward = True
        elif FORWARD_KEYWORDS and message_text:
            if any(kw in message_text.lower() for kw in FORWARD_KEYWORDS):
                should_forward = True
    elif sender_id in forward_exclude_ids:
        print(f"[forward] Skipped (excluded): {name}")

    if should_forward:
        try:
            await client.forward_messages(forward_target_entity, event.message)
            print(f"[forward] ✅ Forwarded from {name}")
        except Exception as e:
            print(f"[forward] ❌ Failed: {e}")

    # Math calculator
    calc_result = parse_and_calculate(message_text)
    if calc_result:
        await event.reply(calc_result)
        print(f"[math] Replied with calculation to {name}")
        return

    # Auto-away reply
    if not is_away:
        return

    # Per-person timer: a person gets the away message again only after the cooldown
    now_m = time.monotonic()
    last = away_last_reply.get(sender_id)
    if last is not None and (now_m - last) < AWAY_REPLY_COOLDOWN_MIN * 60:
        return
    away_last_reply[sender_id] = now_m
    already_replied_to.add(sender_id)

    sent = []   # everything we send here is deleted again after AWAY_DELETE_AFTER seconds

    # Send robot image first, then away text
    if AWAY_IMAGE_PATH and os.path.exists(AWAY_IMAGE_PATH):
        try:
            sent.append(await client.send_file(sender_id, AWAY_IMAGE_PATH))
        except Exception as e:
            print(f"[auto-reply] Failed to send image to {name}: {e}")
    else:
        print(f"[auto-reply] Image not found ({AWAY_IMAGE_PATH}), skipping.")

    try:
        # If about_pages exist, send the interactive about-me prompt
        if about_pages:
            sent.append(await user_send_about_prompt(sender_id))
            print(f"[auto-reply] Sent about-prompt to {name}")
        else:
            sent.append(await event.reply(build_away_message(sender)))
            print(f"[auto-reply] Sent image + away message to {name}")
    except Exception as e:
        print(f"[auto-reply] Failed to send away message to {name}: {e}")

    schedule_away_delete(sender_id, sent)


# --- YouTube downloader bridge (runs on the same client as everything above) ---

async def bridge_worker():
    """Process download jobs one at a time so Gozilla replies can't get mixed up."""
    while True:
        url, row_id = await bridge_jobs.get()
        done = asyncio.Event()
        bridge_current.update(job=(url, row_id), done=done, clicked=set())
        try:
            print(f"[bridge] Sending to @{DOWNLOADER_BOT}: {url} (row={row_id})")
            await client.send_message(DOWNLOADER_BOT, url)
            await asyncio.wait_for(done.wait(), JOB_TIMEOUT)
        except asyncio.TimeoutError:
            print(f"[bridge] ❌ Timed out waiting for video: {url}")
        except Exception as e:
            print(f"[bridge] ❌ Job failed: {e}")
        finally:
            bridge_current.update(job=None, done=None)


async def bridge_click_quality(msg):
    if msg.id in bridge_current["clicked"]:
        return
    buttons = [b for row in msg.buttons for b in row]
    choice = next((b for b in buttons if QUALITY.lower() in (b.text or "").lower()), None)
    if choice is None:
        choice = next(
            (b for b in buttons if "p -" in (b.text or "") or "MB" in (b.text or "")), None
        )
    if choice:
        bridge_current["clicked"].add(msg.id)
        print(f"[bridge] Clicking: {choice.text}")
        await choice.click()


async def bridge_gozilla_handler(event):
    """Gozilla replies: click the quality button, then pass the video on."""
    msg = event.message
    job = bridge_current["job"]
    if not job:
        return  # not expecting anything

    if msg.buttons:
        await bridge_click_quality(msg)
        return

    if msg.video or msg.document:
        url, row_id = job
        try:
            scheduler = await client.get_entity(YT_SCHEDULER_BOT)
            if row_id:
                # Auto-repost: re-send with ROW:<id> caption so the bot can match it
                await client.send_file(scheduler, msg.media, caption=f"ROW:{row_id}")
            else:
                # Manual flow: plain forward
                await client.forward_messages(scheduler, msg)
            print(f"[bridge] ✅ Video sent to @{YT_SCHEDULER_BOT} (row={row_id})")
        except Exception as e:
            print(f"[bridge] ❌ Failed to send video: {e}")
        finally:
            if bridge_current["done"]:
                bridge_current["done"].set()


async def bridge_scheduler_handler(event):
    """Download requests from the scheduler bot: DOWNLOAD:<url>[|<row_id>]."""
    text = (event.message.text or "").strip()
    if not text.startswith("DOWNLOAD:"):
        return
    payload = text[len("DOWNLOAD:"):].strip()
    url, _, row = payload.partition("|")
    row_id = int(row) if row.strip().isdigit() else None
    print(f"[bridge] Queued: {url.strip()} (row={row_id})")
    await bridge_jobs.put((url.strip(), row_id))


def register_bridge_handlers():
    client.add_event_handler(
        bridge_gozilla_handler, events.NewMessage(from_users=DOWNLOADER_BOT)
    )
    client.add_event_handler(
        bridge_gozilla_handler, events.MessageEdited(from_users=DOWNLOADER_BOT)
    )
    client.add_event_handler(
        bridge_scheduler_handler, events.NewMessage(from_users=YT_SCHEDULER_BOT)
    )
    print(f"[bridge] ✅ Enabled: @{YT_SCHEDULER_BOT} ⇄ @{DOWNLOADER_BOT} (quality {QUALITY})")


# --- Lyrics bot bridge ---
# Flow:
#   1. user sends a song name to YOUR bot -> we send it to the source bot
#   2. source bot returns a list (buttons) -> we show it to the USER as buttons
#   3. user taps a track -> we click that same result on the source bot
#   4. we click its [Lyrics] button
#   5. source bot sends the lyrics text -> we copy it to the user (text only, no audio)
#   6. we add a "Search on YouTube" link button so the user can listen legally

SKIP_BUTTONS = ("more tracks", "create your own")
MAX_CHOICES = 8


def _flat_buttons(msg):
    if not msg.buttons:
        return []
    return [b for row in msg.buttons for b in row]


def _clean_title(text: str) -> str:
    """Remove a leading '• 4:37 •' duration marker from a result title."""
    t = re.sub(r'^\s*[•·]?\s*\d{1,2}:\d{2}\s*[•·]?\s*', '', text or "").strip()
    return t or (text or "").strip()


async def lyrics_send_to_user(msg, user_id):
    """Send TEXT only back to the user (audio files are not relayed)."""
    text = _strip_links(msg.text or "", lyrics_username)
    if not text:
        return
    for i in range(0, len(text), 4000):
        await lyrics_client.send_message(user_id, text[i:i + 4000])


async def lyrics_worker():
    """One request at a time so replies can't get mixed between users."""
    while True:
        user_id, query = await lyrics_jobs.get()
        cur = lyrics_current
        cur.update(
            user_id=user_id, job_id=int(time.time() * 1000), stage="search",
            clicked=set(), choices=[], title="", last=0.0,
            listed=asyncio.Event(), picked=asyncio.Event(), first=asyncio.Event(),
        )
        try:
            print(f"[lyrics] Step 1: sending '{query}' to @{LYRICS_SOURCE_BOT}")
            await client.send_message(LYRICS_SOURCE_BOT, query)
            await asyncio.wait_for(cur["listed"].wait(), LYRICS_TIMEOUT)      # list shown to user
            await asyncio.wait_for(cur["picked"].wait(), LYRICS_PICK_TIMEOUT)  # user taps a track
            await asyncio.wait_for(cur["first"].wait(), LYRICS_TIMEOUT)        # lyrics arrive
            # wait until the source bot has been quiet for 3 seconds (long lyrics = several messages)
            while time.monotonic() - cur["last"] < 3:
                await asyncio.sleep(1)
            if cur["title"]:
                url = "https://www.youtube.com/results?search_query=" + quote_plus(cur["title"])
                await lyrics_client.send_message(
                    user_id, "🎧 Want to listen to the song?",
                    buttons=[[Button.url("▶️ Search on YouTube", url=url)]],
                )
            print("[lyrics] ✅ Done")
        except asyncio.TimeoutError:
            stage = cur["stage"]
            print(f"[lyrics] ⏱ Timed out at stage '{stage}'")
            if stage == "choose":
                text = "⌛ Selection expired. Send the song name again."
            else:
                text = "😕 No result. Try another song name."
            try:
                await lyrics_client.send_message(user_id, text)
            except Exception as e:
                print(f"[lyrics] ❌ {e}")
        except Exception as e:
            print(f"[lyrics] ❌ {e}")
        finally:
            cur.update(user_id=None, stage=None, choices=[])


async def lyrics_source_handler(event):
    """Messages from the source bot."""
    cur = lyrics_current
    user_id = cur["user_id"]
    if not user_id:
        return
    msg = event.message
    stage = cur["stage"]
    try:
        buttons = _flat_buttons(msg)
        if buttons:
            if msg.id in cur["clicked"]:
                return
            if stage == "search":
                # Step 2: show the result list to the user as buttons
                choices = [
                    b for b in buttons
                    if (b.text or "").strip()
                    and not any(x in b.text.lower() for x in SKIP_BUTTONS)
                ][:MAX_CHOICES]
                if not choices:
                    return
                cur["clicked"].add(msg.id)
                cur["choices"] = choices
                cur["stage"] = "choose"
                rows = [
                    [Button.inline(_clean_title(b.text)[:60], data=f"lp:{cur['job_id']}:{i}".encode())]
                    for i, b in enumerate(choices)
                ]
                await lyrics_client.send_message(user_id, "🎵 Choose a track:", buttons=rows)
                print(f"[lyrics] Step 2: showed {len(choices)} results to user")
                cur["listed"].set()
            elif stage == "track":
                # Step 4: click the Lyrics button under the track
                choice = next((b for b in buttons if "lyrics" in (b.text or "").lower()), None)
                if choice:
                    cur["clicked"].add(msg.id)
                    cur["stage"] = "lyrics"
                    print("[lyrics] Step 4: clicking Lyrics")
                    await choice.click()
            return

        # Step 5: the lyrics text (or "Lyrics are not available...")
        if stage == "lyrics" and not msg.media:
            text = (msg.text or "").strip()
            if not text or "create your own" in text.lower():
                return
            await lyrics_send_to_user(msg, user_id)
            cur["last"] = time.monotonic()
            if cur["first"]:
                cur["first"].set()
    except Exception as e:
        print(f"[lyrics] ❌ handler failed: {e}")


def register_lyrics_handlers():
    @lyrics_client.on(events.NewMessage(pattern=r"^/start"))
    async def on_start(event):
        await event.respond("🎵 Send me a song name and artist.")

    @lyrics_client.on(events.NewMessage(incoming=True))
    async def on_query(event):
        q = (event.raw_text or "").strip()
        if not q or q.startswith("/"):
            return
        if lyrics_jobs.qsize() >= 20:
            await event.respond("Busy, try again in a minute.")
            return
        await event.respond("🔎 Searching...")
        await lyrics_jobs.put((event.sender_id, q))

    @lyrics_client.on(events.CallbackQuery(pattern=rb"^lp:"))
    async def on_pick(event):
        """Step 3: the user tapped a track -> click the same result on the source bot."""
        cur = lyrics_current
        try:
            _, job, idx = event.data.decode().split(":")
            idx = int(idx)
        except Exception:
            await event.answer()
            return
        if (cur["user_id"] != event.sender_id or str(cur["job_id"]) != job
                or cur["stage"] != "choose" or idx >= len(cur["choices"])):
            await event.answer("This list expired. Send the song name again.", alert=True)
            return
        choice = cur["choices"][idx]
        cur["stage"] = "track"
        cur["title"] = _clean_title(choice.text)
        await event.answer()
        try:
            await event.edit(f"⏳ Getting lyrics for: {cur['title']}", buttons=None)
        except Exception:
            pass
        cur["picked"].set()
        try:
            print(f"[lyrics] Step 3: user picked: {cur['title']}")
            await choice.click()
        except Exception as e:
            print(f"[lyrics] ❌ click on source bot failed: {e}")

    # The source bot may add buttons later by editing a message, so handle both
    client.add_event_handler(
        lyrics_source_handler, events.NewMessage(from_users=LYRICS_SOURCE_BOT)
    )
    client.add_event_handler(
        lyrics_source_handler, events.MessageEdited(from_users=LYRICS_SOURCE_BOT)
    )


# --- Daily digest ---

async def digest_loop():
    global last_digest_date, daily_stats
    if not DIGEST_ENABLED:
        print("[digest] Disabled.")
        return
    try:
        target_hour, target_minute = (int(p) for p in DIGEST_TIME.split(":"))
    except Exception:
        print(f"[digest] Invalid DIGEST_TIME. Disabled.")
        return
    print(f"[digest] Will send at {DIGEST_TIME} each day.")
    while True:
        now = datetime.now()
        today = date.today()
        if now.hour == target_hour and now.minute == target_minute and last_digest_date != today:
            await send_digest()
            last_digest_date = today
        await asyncio.sleep(30)


async def send_digest():
    if not daily_stats:
        summary = "📊 Daily digest: no incoming private messages today."
    else:
        lines = ["📊 Daily digest — incoming private messages:"]
        total = 0
        for stats in sorted(daily_stats.values(), key=lambda s: -s["count"]):
            lines.append(f"  • {stats['name']}: {stats['count']}")
            total += stats["count"]
        lines.append("")
        lines.append(f"Total messages: {total}")
        lines.append(f"Unique senders: {len(daily_stats)}")
        summary = "\n".join(lines)
    try:
        await client.send_message("me", summary)
        print("[digest] Sent daily digest")
    except Exception as e:
        print(f"[digest] Failed: {e}")
    daily_stats.clear()


# --- HTTP keep-alive ---

class PingHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/plain")
        self.end_headers()
        status = "AWAY" if is_away else "ACTIVE"
        fwd_ids = ",".join(str(i) for i in forward_all_from_ids) or "none"
        if group_source_ids and group_target_entity:
            src_list = ",".join(str(i) for i in group_source_ids)
            mirror = f"{src_list}→{getattr(group_target_entity, 'id', '?')}"
        else:
            mirror = "disabled"
        pairs = f"{len(mirror_pairs)} pairs" if mirror_pairs else "disabled"
        bridge = "on" if BRIDGE_ENABLED else "off"
        fwd_everything = "on" if FORWARD_EVERYTHING else "off"
        self.wfile.write(
            f"OK - status: {status} - forward_everything: {fwd_everything} - forward_all_from: {fwd_ids} - mirror: {mirror} - pairs: {pairs} - bridge: {bridge}".encode()
        )

    def log_message(self, format, *args):
        pass


def start_ping_server():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), PingHandler)
    print(f"[keep-alive] Ping server on port {port}")
    server.serve_forever()


# --- Main ---

async def main():
    global bridge_jobs, bot_client, lyrics_client, lyrics_jobs, lyrics_username, my_id
    threading.Thread(target=start_ping_server, daemon=True).start()
    print("Logging in...")
    await client.start()
    print("Logged in. Listening for messages.")
    my_id = (await client.get_me()).id
    print("Send '.away' or '.back' to your Saved Messages to toggle.")

    if not SESSION_STRING:
        print("\n[!] Save this to TG_SESSION_STRING:\n")
        print(client.session.save())
        print()

    await resolve_forward_target()
    await resolve_forward_all_from()
    await resolve_forward_exclude()
    await resolve_group_mirror()
    await resolve_mirror_pairs()

    if FORWARD_EVERYTHING:
        if forward_target_entity is None:
            print("[forward] ⚠️ FORWARD_EVERYTHING is on but FORWARD_TARGET could not be resolved.")
        else:
            print("[forward] ✅ FORWARD_EVERYTHING on — all private messages go to the target.")

    if is_away:
        await set_telegram_offline(True)

    asyncio.create_task(offline_keepalive_loop())
    asyncio.create_task(away_expiry_loop())
    asyncio.create_task(session_keepalive_loop())   # <-- prevents session expiry

    # Start secondary bot client for inline buttons
    if ABOUT_BOT_TOKEN:
        global about_bot_username
        bot_client = TelegramClient("about_bot", API_ID, API_HASH)
        await bot_client.start(bot_token=ABOUT_BOT_TOKEN)
        bot_me = await bot_client.get_me()
        about_bot_username = bot_me.username or ""
        register_bot_handlers()
        print(f"[about] ✅ About-me bot @{about_bot_username} started")
    else:
        print("[about] ABOUT_BOT_TOKEN not set — about feature uses text fallback")

    if BRIDGE_ENABLED:
        bridge_jobs = asyncio.Queue()
        register_bridge_handlers()
        asyncio.create_task(bridge_worker())
    else:
        print("[bridge] YT_SCHEDULER_BOT not set — bridge disabled.")

    if LYRICS_ENABLED:
        lyrics_jobs = asyncio.Queue()
        lyrics_client = TelegramClient("lyrics_bot", API_ID, API_HASH)
        await lyrics_client.start(bot_token=LYRICS_BOT_TOKEN)
        lyrics_username = (await lyrics_client.get_me()).username or ""
        register_lyrics_handlers()
        asyncio.create_task(lyrics_worker())
        print(f"[lyrics] ✅ @{lyrics_username} ⇄ @{LYRICS_SOURCE_BOT}")
    else:
        print("[lyrics] LYRICS_BOT_TOKEN / LYRICS_SOURCE_BOT not set — lyrics bot disabled.")

    if DIGEST_ENABLED:
        asyncio.create_task(digest_loop())

    await client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
