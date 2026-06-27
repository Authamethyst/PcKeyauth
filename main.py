import os
import random
import string
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes, ConversationHandler
)
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn
from database import db

logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
OWNER_IDS_RAW = os.environ.get("OWNER_IDS", "")
OWNER_IDS = [int(x.strip()) for x in OWNER_IDS_RAW.split(",") if x.strip()]

KEY_COSTS = {1: 2, 7: 5, 31: 8, 0: 20}

def ce(emoji_id: str, fallback: str) -> str:
    return f'<tg-emoji emoji-id="{emoji_id}">{fallback}</tg-emoji>'

CE_ADMIN    = ce("5904630315946611415", "👤")
CE_RESELLER = ce("6032594876506312598", "👥")
CE_KEYS     = ce("6005570495603282482", "🔑")
CE_ACTIVE   = ce("5774022692642492953", "✅")
CE_BANNED   = ce("5774077015388852135", "🚫")
CE_EXPIRED  = ce("5775896410780079073", "⏰")
CE_STATS    = ce("6032924188828767321", "📊")
CE_ADD      = ce("5397976749436842796", "➕")
CE_LABEL    = ce("5886285355279193209", "🏷")
CE_KEYVAL   = ce("5843918217323484232", "🔑")

CE_ORDER    = ce("5956561916573782596", "🧾")
CE_PRODUCT  = ce("6037373985400819577", "📦")
CE_PLAN     = ce("5775896410780079073", "⏰")
CE_QTY      = ce("5884479287171485878", "1️⃣")
CE_PRICE    = ce("5904462880941545555", "💵")
CE_KEYLINE  = ce("6005570495603282482", "🔑")
CE_RESET    = ce("5850346984501680054", "🔄")
CE_BANKEY   = ce("5938215362473496448", "🚫")
CE_GEN      = ce("6005570495603282482", "🔑")
CE_CHECK    = ce("6037622221625626773", "🔍")
CE_BAL_ADD  = ce("5904462880941545555", "💰")
CE_BAN_ST   = ce("5776227595708273495", "🚫")

PRODUCT_NAME = "MIGUL PRO"

PLAN_PRICES = {1: "$2 USD", 7: "$5 USD", 31: "$8 USD", 0: "$20 USD"}

ADMIN_ADD_RESELLER       = 10
ADMIN_SELECT_ADD_BAL     = 11
ADMIN_ENTER_ADD_BAL      = 12
ADMIN_SELECT_REM_BAL     = 13
ADMIN_ENTER_REM_BAL      = 14
ADMIN_REMOVE_RESELLER    = 15
ADMIN_ADD_ADMIN          = 16
ADMIN_REMOVE_ADMIN       = 17
ADMIN_CREATE_KEY_DUR     = 18
ADMIN_CREATE_KEY_LABEL   = 19

RESELLER_GEN_DURATION    = 20
RESELLER_BAN_KEY         = 21
RESELLER_RESET_KEY       = 22
RESELLER_CHECK_KEY       = 23
ADMIN_RESET_HWID         = 24
ADMIN_BAN_KEY            = 25

api = FastAPI(title="KeyBot Auth API")
api.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class AuthRequest(BaseModel):
    key: str
    hwid: str


class AuthResponse(BaseModel):
    success: bool
    message: str
    username: Optional[str] = None
    expires_at: Optional[str] = None


@api.post("/auth", response_model=AuthResponse)
async def authenticate(req: AuthRequest):
    key = db.get_key(req.key)
    if not key:
        return AuthResponse(success=False, message="Invalid key.")
    if key.banned:
        return AuthResponse(success=False, message="This key has been banned.")
    if key.expires_at and datetime.utcnow() > key.expires_at:
        return AuthResponse(success=False, message="Key has expired.")
    if key.hwid and key.hwid != req.hwid:
        return AuthResponse(success=False, message="Key is already linked to another device.")
    if not key.hwid:
        db.bind_hwid(req.key, req.hwid)
    expires_str = key.expires_at.strftime("%Y-%m-%d %H:%M:%S UTC") if key.expires_at else "Never"
    return AuthResponse(
        success=True,
        message="Authenticated successfully.",
        username=key.label or key.key_value[:8],
        expires_at=expires_str,
    )


@api.get("/healthz")
async def health():
    return {"status": "ok"}


def is_admin(user_id: int) -> bool:
    return user_id in OWNER_IDS or db.is_db_admin(user_id)


def generate_key() -> str:
    return "".join(random.choices(string.ascii_uppercase + string.digits, k=16))


def key_status_emoji(key) -> str:
    if key.banned:
        return "🚫"
    if key.expires_at and datetime.utcnow() > key.expires_at:
        return "⏰"
    return "✅"


def back_btn(cb: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data=cb)]])


def get_creator_name(telegram_id: Optional[int]) -> str:
    if not telegram_id:
        return "admin"
    r = db.get_reseller(telegram_id)
    if r and r.username:
        return f"@{r.username}"
    a = db.get_admin(telegram_id)
    if a and a.username:
        return f"@{a.username}"
    return str(telegram_id)


async def notify_admins(bot, message: str):
    all_admins = list(OWNER_IDS) + [a.telegram_id for a in db.list_admins() if a.telegram_id not in OWNER_IDS]
    for admin_id in all_admins:
        try:
            await bot.send_message(chat_id=admin_id, text=message, parse_mode="Markdown")
        except Exception:
            pass


async def notify_admins_key(bot, message: str, reply_markup=None):
    all_admins = list(OWNER_IDS) + [a.telegram_id for a in db.list_admins() if a.telegram_id not in OWNER_IDS]
    for admin_id in all_admins:
        try:
            await bot.send_message(chat_id=admin_id, text=message, parse_mode="HTML", reply_markup=reply_markup)
        except Exception:
            pass


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id
    username = user.username or user.first_name or str(user_id)

    if is_admin(user_id):
        db.update_admin_username(user_id, username)
        await show_admin_panel(update, context)
        return ConversationHandler.END

    reseller = db.get_reseller(user_id)
    if reseller:
        db.update_reseller_username(user_id, username)
        await show_reseller_panel(update, context, reseller)
        return ConversationHandler.END

    await update.message.reply_text(
        "❌ *Access Denied*\n\nYou are not registered.\nContact the admin to get access.",
        parse_mode="Markdown"
    )
    return ConversationHandler.END


async def show_admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE, note: str = None):
    stats = db.get_stats()
    msg = (
        f"{CE_ADMIN} <b>Admin Panel</b>\n\n"
        f"{CE_ADMIN} Admins: <code>{stats['admins']}</code>\n"
        f"{CE_RESELLER} Resellers: <code>{stats['resellers']}</code>\n"
        f"{CE_KEYS} Total Keys: <code>{stats['total']}</code>\n"
        f"{CE_ACTIVE} Active: <code>{stats['active']}</code>  "
        f"{CE_BANNED} Banned: <code>{stats['banned']}</code>  "
        f"{CE_EXPIRED} Expired: <code>{stats['expired']}</code>\n"
        + (f"\n<i>{note}</i>\n" if note else "")
        + "\nChoose an action:"
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("Create Key",       callback_data="admin_create_key"),
         InlineKeyboardButton("All Keys",         callback_data="admin_all_keys")],
        [InlineKeyboardButton("Reset HWID",       callback_data="admin_reset_hwid"),
         InlineKeyboardButton("Ban Key",          callback_data="admin_ban_key")],
        [InlineKeyboardButton("Add Reseller",     callback_data="admin_add_reseller"),
         InlineKeyboardButton("Remove Reseller",  callback_data="admin_remove_reseller")],
        [InlineKeyboardButton("Add Balance",      callback_data="admin_add_bal"),
         InlineKeyboardButton("Remove Balance",   callback_data="admin_rem_bal")],
        [InlineKeyboardButton("View Resellers",   callback_data="admin_view_resellers"),
         InlineKeyboardButton("Stats",            callback_data="admin_stats")],
        [InlineKeyboardButton("Add Admin",        callback_data="admin_add_admin"),
         InlineKeyboardButton("Remove Admin",     callback_data="admin_remove_admin")],
        [InlineKeyboardButton("View Admins",      callback_data="admin_view_admins")],
    ])
    if update.callback_query:
        await update.callback_query.edit_message_text(msg, reply_markup=keyboard, parse_mode="HTML")
    else:
        await update.message.reply_text(msg, reply_markup=keyboard, parse_mode="HTML")


async def show_reseller_panel(update: Update, context: ContextTypes.DEFAULT_TYPE, reseller=None):
    user_id = update.effective_user.id
    if reseller is None:
        reseller = db.get_reseller(user_id)
    msg = (
        f"{CE_RESELLER} <b>Reseller Panel</b>\n\n"
        f"{CE_KEYS} Balance: <code>{reseller.balance:.0f} credits</code>\n\n"
        f"{CE_STATS} <b>Key Prices:</b>\n"
        f"{CE_PLAN} 1 day → <code>2 cr</code>  |  7 days → <code>5 cr</code>\n"
        f"{CE_PLAN} 31 days → <code>8 cr</code>  |  Lifetime → <code>20 cr</code>\n\n"
        f"{CE_GEN} Generate Key  |  {CE_CHECK} Check Key\n"
        f"{CE_BANKEY} Ban Key  |  {CE_RESET} Reset HWID\n\n"
        f"{CE_ADD} Choose an action:"
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("Generate Key",  callback_data="res_gen"),
         InlineKeyboardButton("Ban Key",       callback_data="res_ban")],
        [InlineKeyboardButton("Reset HWID",    callback_data="res_reset"),
         InlineKeyboardButton("Check Key",     callback_data="res_check")],
        [InlineKeyboardButton("View My Keys",  callback_data="res_view")],
    ])
    if update.callback_query:
        await update.callback_query.edit_message_text(msg, reply_markup=keyboard, parse_mode="HTML")
    else:
        await update.message.reply_text(msg, reply_markup=keyboard, parse_mode="HTML")


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    data = query.data

    if data == "admin_panel":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        await show_admin_panel(update, context)
        return ConversationHandler.END

    if data == "reseller_panel":
        reseller = db.get_reseller(user_id)
        if is_admin(user_id):
            await show_admin_panel(update, context)
        elif reseller:
            await show_reseller_panel(update, context, reseller)
        else:
            await query.edit_message_text("❌ Not authorized.")
        return ConversationHandler.END

    if data == "admin_create_key":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("1 Day",      callback_data="akey_dur_1"),
             InlineKeyboardButton("7 Days",     callback_data="akey_dur_7")],
            [InlineKeyboardButton("31 Days",    callback_data="akey_dur_31"),
             InlineKeyboardButton("Lifetime",   callback_data="akey_dur_0")],
            [InlineKeyboardButton("Back",       callback_data="admin_panel")],
        ])
        await query.edit_message_text(
            f'{CE_KEYS} <b>Create Key (Admin)</b>\n\nSelect duration — no credit cost:',
            reply_markup=keyboard,
            parse_mode="HTML"
        )
        return ADMIN_CREATE_KEY_DUR

    if data.startswith("akey_dur_"):
        if not is_admin(user_id):
            return ConversationHandler.END
        days = int(data.replace("akey_dur_", ""))
        context.user_data["akey_days"] = days
        dur_text = f"{days} day(s)" if days > 0 else "Lifetime"
        await query.edit_message_text(
            f'{CE_LABEL} <b>Key Label (optional)</b>\n\nDuration: {dur_text}\n\nSend a label for this key, or <code>-</code> to skip:',
            parse_mode="HTML"
        )
        return ADMIN_CREATE_KEY_LABEL

    if data == "admin_add_reseller":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        await query.edit_message_text(
            "➕ *Add Reseller*\n\nSend the Telegram user ID of the new reseller:\n_(They can get it from @userinfobot)_",
            parse_mode="Markdown"
        )
        return ADMIN_ADD_RESELLER

    if data == "admin_remove_reseller":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        resellers = db.list_resellers()
        if not resellers:
            await query.edit_message_text("❌ No resellers found.", reply_markup=back_btn("admin_panel"))
            return ConversationHandler.END
        buttons = [[InlineKeyboardButton(
            f"🗑 {r.username or r.telegram_id} ({r.balance:.0f} cr)",
            callback_data=f"do_rem_reseller_{r.telegram_id}"
        )] for r in resellers]
        buttons.append([InlineKeyboardButton("Back", callback_data="admin_panel")])
        await query.edit_message_text(
            "🗑 *Remove Reseller* — select one:",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode="Markdown"
        )
        return ADMIN_REMOVE_RESELLER

    if data.startswith("do_rem_reseller_"):
        if not is_admin(user_id):
            return ConversationHandler.END
        tid = int(data.replace("do_rem_reseller_", ""))
        r = db.get_reseller(tid)
        db.remove_reseller(tid)
        label = r.username or str(tid) if r else str(tid)
        await query.edit_message_text(
            f"✅ Reseller `{label}` removed.",
            reply_markup=back_btn("admin_panel"),
            parse_mode="Markdown"
        )
        return ConversationHandler.END

    if data == "admin_add_bal":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        resellers = db.list_resellers()
        if not resellers:
            await query.edit_message_text("❌ No resellers found.", reply_markup=back_btn("admin_panel"))
            return ConversationHandler.END
        buttons = [[InlineKeyboardButton(
            f"{r.username or r.telegram_id} — {r.balance:.0f} cr",
            callback_data=f"sel_add_bal_{r.telegram_id}"
        )] for r in resellers]
        buttons.append([InlineKeyboardButton("Back", callback_data="admin_panel")])
        await query.edit_message_text(
            "💰 *Add Balance* — select reseller:",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode="Markdown"
        )
        return ADMIN_SELECT_ADD_BAL

    if data.startswith("sel_add_bal_"):
        if not is_admin(user_id):
            return ConversationHandler.END
        tid = int(data.replace("sel_add_bal_", ""))
        context.user_data["bal_target"] = tid
        r = db.get_reseller(tid)
        await query.edit_message_text(
            f"💰 *Add Balance to {r.username or tid}*\n"
            f"Current: `{r.balance:.0f} credits`\n\nSend amount to add:",
            parse_mode="Markdown"
        )
        return ADMIN_ENTER_ADD_BAL

    if data == "admin_rem_bal":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        resellers = db.list_resellers()
        if not resellers:
            await query.edit_message_text("❌ No resellers found.", reply_markup=back_btn("admin_panel"))
            return ConversationHandler.END
        buttons = [[InlineKeyboardButton(
            f"{r.username or r.telegram_id} — {r.balance:.0f} cr",
            callback_data=f"sel_rem_bal_{r.telegram_id}"
        )] for r in resellers]
        buttons.append([InlineKeyboardButton("Back", callback_data="admin_panel")])
        await query.edit_message_text(
            "💸 *Remove Balance* — select reseller:",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode="Markdown"
        )
        return ADMIN_SELECT_REM_BAL

    if data.startswith("sel_rem_bal_"):
        if not is_admin(user_id):
            return ConversationHandler.END
        tid = int(data.replace("sel_rem_bal_", ""))
        context.user_data["bal_target"] = tid
        r = db.get_reseller(tid)
        await query.edit_message_text(
            f"💸 *Remove Balance from {r.username or tid}*\n"
            f"Current: `{r.balance:.0f} credits`\n\nSend amount to remove:",
            parse_mode="Markdown"
        )
        return ADMIN_ENTER_REM_BAL

    if data == "admin_view_resellers":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        resellers = db.list_resellers()
        if not resellers:
            text = f"{CE_RESELLER} No resellers yet."
        else:
            lines = [f"{CE_RESELLER} <b>Resellers</b>\n"]
            for r in resellers:
                label = f"@{r.username}" if r.username else str(r.telegram_id)
                lines.append(f"• {label}\n  ID: <code>{r.telegram_id}</code> | Balance: <code>{r.balance:.0f} cr</code>")
            text = "\n".join(lines)
        await query.edit_message_text(text, reply_markup=back_btn("admin_panel"), parse_mode="HTML")
        return ConversationHandler.END

    if data == "admin_all_keys":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        keys = db.list_all_keys(limit=20)
        if not keys:
            text = f"{CE_KEYS} No keys found."
        else:
            lines = [f"{CE_STATS} <b>All Keys (last 20)</b>\n"]
            for k in keys:
                if k.banned:
                    icon = CE_BAN_ST
                    ban_label = " — <b>BANNED</b>"
                elif k.expires_at and datetime.utcnow() > k.expires_at:
                    icon = CE_EXPIRED
                    ban_label = ""
                else:
                    icon = CE_ACTIVE
                    ban_label = ""
                exp = k.expires_at.strftime("%Y-%m-%d") if k.expires_at else "∞"
                creator = get_creator_name(k.created_by)
                lines.append(f"{icon} {CE_KEYVAL} <code>{k.key_value}</code> {CE_EXPIRED} Exp:{exp} by {creator}{ban_label}")
            text = "\n".join(lines)
        await query.edit_message_text(text, reply_markup=back_btn("admin_panel"), parse_mode="HTML")
        return ConversationHandler.END

    if data == "admin_stats":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        stats = db.get_stats()
        text = (
            f"{CE_STATS} <b>Statistics</b>\n\n"
            f"{CE_ADMIN} Admins: <code>{stats['admins']}</code>\n"
            f"{CE_RESELLER} Resellers: <code>{stats['resellers']}</code>\n"
            f"{CE_KEYS} Total Keys: <code>{stats['total']}</code>\n"
            f"{CE_ACTIVE} Active: <code>{stats['active']}</code>\n"
            f"{CE_BANNED} Banned: <code>{stats['banned']}</code>\n"
            f"{CE_EXPIRED} Expired: <code>{stats['expired']}</code>\n"
        )
        await query.edit_message_text(text, reply_markup=back_btn("admin_panel"), parse_mode="HTML")
        return ConversationHandler.END

    if data == "admin_add_admin":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        await query.edit_message_text(
            "👤 *Add Admin*\n\nSend the Telegram user ID of the new admin:\n_(They can get it from @userinfobot)_",
            parse_mode="Markdown"
        )
        return ADMIN_ADD_ADMIN

    if data == "admin_remove_admin":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        admins = db.list_admins()
        removable = [a for a in admins if a.telegram_id not in OWNER_IDS]
        if not removable:
            await query.edit_message_text(
                "❌ No removable admins.\n_(Owner IDs from env cannot be removed here)_",
                reply_markup=back_btn("admin_panel"),
                parse_mode="Markdown"
            )
            return ConversationHandler.END
        buttons = [[InlineKeyboardButton(
            f"❌ {a.username or a.telegram_id}",
            callback_data=f"do_rem_admin_{a.telegram_id}"
        )] for a in removable]
        buttons.append([InlineKeyboardButton("Back", callback_data="admin_panel")])
        await query.edit_message_text(
            "❌ *Remove Admin* — select one:",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode="Markdown"
        )
        return ADMIN_REMOVE_ADMIN

    if data.startswith("do_rem_admin_"):
        if not is_admin(user_id):
            return ConversationHandler.END
        tid = int(data.replace("do_rem_admin_", ""))
        if tid in OWNER_IDS:
            await query.edit_message_text("❌ Cannot remove owner admins.", reply_markup=back_btn("admin_panel"))
            return ConversationHandler.END
        a = db.get_admin(tid)
        db.remove_admin(tid)
        label = a.username or str(tid) if a else str(tid)
        await query.edit_message_text(
            f"✅ Admin `{label}` removed.",
            reply_markup=back_btn("admin_panel"),
            parse_mode="Markdown"
        )
        return ConversationHandler.END

    if data == "admin_view_admins":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        admins = db.list_admins()
        owner_lines = [f"• `{oid}` (owner)" for oid in OWNER_IDS]
        db_lines = []
        for a in admins:
            if a.telegram_id not in OWNER_IDS:
                label = f"@{a.username}" if a.username else str(a.telegram_id)
                db_lines.append(f"• {label} | `{a.telegram_id}`")
        all_lines = owner_lines + db_lines
        text = "👤 *Admins*\n\n" + ("\n".join(all_lines) if all_lines else "None")
        await query.edit_message_text(text, reply_markup=back_btn("admin_panel"), parse_mode="Markdown")
        return ConversationHandler.END

    if data == "admin_reset_hwid":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        await query.edit_message_text(
            f'{CE_RESET} <b>Admin — Reset HWID</b>\n\n'
            f'Send the key to unlink from its device:\n'
            f'<i>(Works on any key)</i>',
            parse_mode="HTML"
        )
        return ADMIN_RESET_HWID

    if data == "admin_ban_key":
        if not is_admin(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        await query.edit_message_text(
            f'{CE_BANKEY} <b>Admin — Ban Key</b>\n\n'
            f'Send the key to ban:\n'
            f'<i>(Works on any key)</i>',
            parse_mode="HTML"
        )
        return ADMIN_BAN_KEY

    if data.startswith("quick_reset_"):
        if not is_admin(user_id):
            await query.answer("❌ Not authorized.", show_alert=True)
            return ConversationHandler.END
        key_val = data[len("quick_reset_"):]
        key = db.get_key(key_val)
        if not key:
            await query.answer("❌ Key not found.", show_alert=True)
            return ConversationHandler.END
        db.reset_hwid(key_val)
        await query.answer("✅ HWID reset successfully.", show_alert=True)
        return ConversationHandler.END

    if data.startswith("quick_ban_"):
        if not is_admin(user_id):
            await query.answer("❌ Not authorized.", show_alert=True)
            return ConversationHandler.END
        key_val = data[len("quick_ban_"):]
        key = db.get_key(key_val)
        if not key:
            await query.answer("❌ Key not found.", show_alert=True)
            return ConversationHandler.END
        db.ban_key(key_val)
        await query.answer("🚫 Key banned successfully.", show_alert=True)
        return ConversationHandler.END

    if data == "res_gen":
        reseller = db.get_reseller(user_id)
        if not reseller:
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("1 Day — 2 cr",      callback_data="gen_dur_1"),
             InlineKeyboardButton("7 Days — 5 cr",     callback_data="gen_dur_7")],
            [InlineKeyboardButton("31 Days — 8 cr",    callback_data="gen_dur_31"),
             InlineKeyboardButton("Lifetime — 20 cr",  callback_data="gen_dur_0")],
            [InlineKeyboardButton("Back",               callback_data="reseller_panel")],
        ])
        await query.edit_message_text(
            f"🔑 *Generate Key*\n\nBalance: `{reseller.balance:.0f} credits`\n\nSelect duration:",
            reply_markup=keyboard,
            parse_mode="Markdown"
        )
        return RESELLER_GEN_DURATION

    if data.startswith("gen_dur_"):
        reseller = db.get_reseller(user_id)
        if not reseller:
            return ConversationHandler.END
        days = int(data.replace("gen_dur_", ""))
        cost = KEY_COSTS.get(days, 0)
        if reseller.balance < cost:
            await query.edit_message_text(
                f"❌ *Insufficient Credits*\n\nNeed `{cost} cr`, have `{reseller.balance:.0f} cr`.\n\nContact admin to top up.",
                reply_markup=back_btn("reseller_panel"),
                parse_mode="Markdown"
            )
            return ConversationHandler.END
        if not db.deduct_reseller_balance(user_id, cost):
            await query.edit_message_text("❌ Failed to deduct. Try again.")
            return ConversationHandler.END

        key_val = generate_key()
        expires_at = datetime.utcnow() + timedelta(days=days) if days > 0 else None
        username = query.from_user.username or query.from_user.first_name or str(user_id)
        db.create_key(key_val, expires_at=expires_at, label=username, created_by=user_id)
        reseller_after = db.get_reseller(user_id)
        dur_text = f"{days} Day" if days == 1 else (f"{days} Days" if days > 0 else "Lifetime")
        price_text = PLAN_PRICES.get(days, f"${cost} USD")

        order_msg = (
            f'{CE_ORDER} <b>ORDER SUMMARY</b>\n'
            f'━━━━━━━━━━━━━━━━━━━━\n'
            f'— {CE_PRODUCT} Product: {PRODUCT_NAME}\n'
            f'— {CE_PLAN} Plan: {dur_text}\n'
            f'— {CE_QTY} Quantity: 1\n'
            f'— {CE_PRICE} Unit price: {price_text}\n'
            f'— {CE_KEYLINE} Key: <code>{key_val}</code>\n'
            f'━━━━━━━━━━━━━━━━━━━━\n\n'
            f'<i>NOTE : After completing the setup, open the game, enter your key, and send us a screenshot along with your feedback.</i>'
        )
        await query.edit_message_text(
            order_msg,
            reply_markup=back_btn("reseller_panel"),
            parse_mode="HTML"
        )

        admin_notice = (
            f'{CE_ORDER} <b>New Key Generated by Reseller</b>\n'
            f'━━━━━━━━━━━━━━━━━━━━\n'
            f'{CE_RESELLER} Reseller: @{username} (<code>{user_id}</code>)\n'
            f'{CE_KEYLINE} Key: <code>{key_val}</code>\n'
            f'{CE_PLAN} Plan: {dur_text}\n'
            f'{CE_PRICE} Cost: {cost} cr\n'
            f'{CE_KEYS} Balance left: <code>{reseller_after.balance:.0f} cr</code>\n'
            f'━━━━━━━━━━━━━━━━━━━━'
        )
        await notify_admins_key(context.bot, admin_notice, reply_markup=None)
        return ConversationHandler.END

    if data == "res_ban":
        if not db.is_reseller(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        await query.edit_message_text(
            f'{CE_BANKEY} <b>Ban Key</b>\n\nSend the key to ban:',
            parse_mode="HTML"
        )
        return RESELLER_BAN_KEY

    if data == "res_reset":
        if not db.is_reseller(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        await query.edit_message_text(
            f'{CE_RESET} <b>Reset HWID</b>\n\nSend the key to unlink from its device:',
            parse_mode="HTML"
        )
        return RESELLER_RESET_KEY

    if data == "res_check":
        if not db.is_reseller(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        await query.edit_message_text("🔍 *Check Key*\n\nSend the key to check:", parse_mode="Markdown")
        return RESELLER_CHECK_KEY

    if data == "res_view":
        if not db.is_reseller(user_id):
            await query.edit_message_text("❌ Not authorized.")
            return ConversationHandler.END
        keys = db.list_keys_by_reseller(user_id, limit=20)
        if not keys:
            text = f"{CE_KEYS} You have not generated any keys yet."
        else:
            lines = [f"{CE_KEYS} <b>Your Keys ({len(keys)})</b>\n"]
            for k in keys:
                if k.banned:
                    icon = CE_BAN_ST
                    status = "BANNED"
                elif k.expires_at and datetime.utcnow() > k.expires_at:
                    icon = CE_EXPIRED
                    status = "Expired"
                else:
                    icon = CE_ACTIVE
                    status = None
                exp = k.expires_at.strftime("%Y-%m-%d") if k.expires_at else "∞"
                ban_label = f" — <b>{status}</b>" if status and status != "Expired" else ""
                lines.append(f"{icon} {CE_KEYVAL} <code>{k.key_value}</code> {CE_EXPIRED} Exp:{exp}{ban_label}")
            text = "\n".join(lines)
        await query.edit_message_text(text, reply_markup=back_btn("reseller_panel"), parse_mode="HTML")
        return ConversationHandler.END

    return ConversationHandler.END


async def handle_admin_add_reseller(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return ConversationHandler.END
    try:
        tid = int(update.message.text.strip())
    except ValueError:
        await update.message.reply_text("❌ Invalid ID. Send a numeric Telegram user ID:")
        return ADMIN_ADD_RESELLER
    if db.get_reseller(tid):
        await update.message.reply_text(
            f"⚠️ `{tid}` is already a reseller.",
            reply_markup=back_btn("admin_panel"), parse_mode="Markdown"
        )
        return ConversationHandler.END
    db.add_reseller(tid)
    await update.message.reply_text(
        f"✅ *Reseller Added*\n\nID: `{tid}`\nStarting balance: 0 credits",
        reply_markup=back_btn("admin_panel"), parse_mode="Markdown"
    )
    try:
        await context.bot.send_message(
            chat_id=tid,
            text="✅ You have been added as a reseller!\n\nSend /start to open your panel."
        )
    except Exception:
        pass
    return ConversationHandler.END


async def handle_admin_enter_add_bal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return ConversationHandler.END
    try:
        amount = float(update.message.text.strip())
        if amount <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Enter a positive number:")
        return ADMIN_ENTER_ADD_BAL
    tid = context.user_data.get("bal_target")
    new_bal = db.add_reseller_balance(tid, amount)
    r = db.get_reseller(tid)
    label = r.username or str(tid) if r else str(tid)
    await update.message.reply_text(
        f"✅ *Balance Added*\n\nReseller: `{label}`\nAdded: `{amount:.0f} cr`\nNew balance: `{new_bal:.0f} cr`",
        reply_markup=back_btn("admin_panel"), parse_mode="Markdown"
    )
    try:
        await context.bot.send_message(
            chat_id=tid,
            text=f"{CE_BAL_ADD} <b>Balance Added!</b>\n\n+{amount:.0f} credits added.\nNew balance: <code>{new_bal:.0f} credits</code>",
            parse_mode="HTML"
        )
    except Exception:
        pass
    return ConversationHandler.END


async def handle_admin_enter_rem_bal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return ConversationHandler.END
    try:
        amount = float(update.message.text.strip())
        if amount <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Enter a positive number:")
        return ADMIN_ENTER_REM_BAL
    tid = context.user_data.get("bal_target")
    new_bal = db.remove_reseller_balance(tid, amount)
    r = db.get_reseller(tid)
    label = r.username or str(tid) if r else str(tid)
    await update.message.reply_text(
        f"✅ *Balance Removed*\n\nReseller: `{label}`\nRemoved: `{amount:.0f} cr`\nNew balance: `{new_bal:.0f} cr`",
        reply_markup=back_btn("admin_panel"), parse_mode="Markdown"
    )
    try:
        await context.bot.send_message(
            chat_id=tid,
            text=f"💸 Balance adjusted.\nNew balance: `{new_bal:.0f} credits`",
            parse_mode="Markdown"
        )
    except Exception:
        pass
    return ConversationHandler.END


async def handle_admin_create_key_label(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return ConversationHandler.END
    user = update.effective_user
    user_id = user.id
    username = user.username or user.first_name or str(user_id)
    label = update.message.text.strip()
    if label == "-":
        label = ""
    days = context.user_data.get("akey_days", 0)
    key_val = generate_key()
    expires_at = datetime.utcnow() + timedelta(days=days) if days > 0 else None
    db.create_key(key_val, expires_at=expires_at, label=label, created_by=user_id)
    dur_text = f"{days} Day" if days == 1 else (f"{days} Days" if days > 0 else "Lifetime")
    price_text = PLAN_PRICES.get(days, "Free")

    order_msg = (
        f'{CE_ORDER} <b>ORDER SUMMARY</b>\n'
        f'━━━━━━━━━━━━━━━━━━━━\n'
        f'— {CE_PRODUCT} Product: {PRODUCT_NAME}\n'
        f'— {CE_PLAN} Plan: {dur_text}\n'
        f'— {CE_QTY} Quantity: 1\n'
        f'— {CE_PRICE} Unit price: {price_text}\n'
        f'— {CE_KEYLINE} Key: <code>{key_val}</code>\n'
        f'━━━━━━━━━━━━━━━━━━━━\n\n'
        f'<i>NOTE : After completing the setup, open the game, enter your key, and send us a screenshot along with your feedback.</i>'
    )
    await update.message.reply_text(
        order_msg,
        reply_markup=back_btn("admin_panel"),
        parse_mode="HTML"
    )

    admin_notice = (
        f'{CE_KEYLINE} <b>New Key Created</b>\n\n'
        f'By: @{username} (<code>{user_id}</code>) [Admin]\n'
        f'Key: <code>{key_val}</code>\n'
        f'Plan: {dur_text} | Label: {label or "—"}'
    )
    admin_buttons = InlineKeyboardMarkup([[
        InlineKeyboardButton("Reset HWID", callback_data=f"quick_reset_{key_val}"),
        InlineKeyboardButton("Ban Key",    callback_data=f"quick_ban_{key_val}"),
    ]])
    await notify_admins_key(context.bot, admin_notice, admin_buttons)
    return ConversationHandler.END


async def handle_admin_add_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return ConversationHandler.END
    try:
        tid = int(update.message.text.strip())
    except ValueError:
        await update.message.reply_text("❌ Invalid ID. Send a numeric Telegram user ID:")
        return ADMIN_ADD_ADMIN
    if db.is_db_admin(tid) or tid in OWNER_IDS:
        await update.message.reply_text(
            f"⚠️ `{tid}` is already an admin.",
            reply_markup=back_btn("admin_panel"), parse_mode="Markdown"
        )
        return ConversationHandler.END
    db.add_admin(tid)
    await update.message.reply_text(
        f"✅ *Admin Added*\n\nID: `{tid}`\nThey can now use the admin panel.",
        reply_markup=back_btn("admin_panel"), parse_mode="Markdown"
    )
    try:
        await context.bot.send_message(
            chat_id=tid,
            text="✅ You have been added as an admin!\n\nSend /start to open the admin panel."
        )
    except Exception:
        pass
    return ConversationHandler.END


async def handle_reseller_ban_key(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not db.is_reseller(user_id):
        return ConversationHandler.END
    key_val = update.message.text.strip()
    key = db.get_key(key_val)
    if not key:
        await update.message.reply_text("❌ Key not found.", reply_markup=back_btn("reseller_panel"))
        return ConversationHandler.END
    if key.created_by != user_id:
        await update.message.reply_text("❌ You can only manage keys you generated.", reply_markup=back_btn("reseller_panel"))
        return ConversationHandler.END
    db.ban_key(key_val)
    await update.message.reply_text(
        f'{CE_BANKEY} <b>Key Banned</b>\n\n<code>{key_val}</code>',
        reply_markup=back_btn("reseller_panel"), parse_mode="HTML"
    )
    return ConversationHandler.END


async def handle_reseller_reset_key(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not db.is_reseller(user_id):
        return ConversationHandler.END
    key_val = update.message.text.strip()
    key = db.get_key(key_val)
    if not key:
        await update.message.reply_text("❌ Key not found.", reply_markup=back_btn("reseller_panel"))
        return ConversationHandler.END
    if key.created_by != user_id:
        await update.message.reply_text("❌ You can only manage keys you generated.", reply_markup=back_btn("reseller_panel"))
        return ConversationHandler.END
    db.reset_hwid(key_val)
    await update.message.reply_text(
        f'{CE_RESET} <b>HWID Reset</b>\n\n<code>{key_val}</code>\nDevice unlinked.',
        reply_markup=back_btn("reseller_panel"), parse_mode="HTML"
    )
    return ConversationHandler.END


async def handle_reseller_check_key(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not db.is_reseller(user_id):
        return ConversationHandler.END
    key_val = update.message.text.strip()
    key = db.get_key(key_val)
    if not key:
        await update.message.reply_text("❌ Key not found.", reply_markup=back_btn("reseller_panel"))
        return ConversationHandler.END
    if key.created_by != user_id:
        await update.message.reply_text("❌ You can only check keys you generated.", reply_markup=back_btn("reseller_panel"))
        return ConversationHandler.END
    icon = key_status_emoji(key)
    status = "Banned" if key.banned else ("Expired" if key.expires_at and datetime.utcnow() > key.expires_at else "Active")
    exp = key.expires_at.strftime("%Y-%m-%d %H:%M UTC") if key.expires_at else "Never (Lifetime)"
    hwid_info = f"`{key.hwid[:24]}...`" if key.hwid else "Not bound"
    created = key.created_at.strftime("%Y-%m-%d %H:%M UTC")
    await update.message.reply_text(
        f"🔍 *Key Info*\n\n"
        f"Key: `{key.key_value}`\n"
        f"Status: {icon} {status}\n"
        f"HWID: {hwid_info}\n"
        f"Expires: `{exp}`\n"
        f"Created: `{created}`",
        reply_markup=back_btn("reseller_panel"), parse_mode="Markdown"
    )
    return ConversationHandler.END


async def handle_admin_reset_hwid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return ConversationHandler.END
    key_val = update.message.text.strip()
    key = db.get_key(key_val)
    if not key:
        await update.message.reply_text("❌ Key not found.", reply_markup=back_btn("admin_panel"))
        return ConversationHandler.END
    db.reset_hwid(key_val)
    await update.message.reply_text(
        f'{CE_RESET} <b>HWID Reset</b>\n\n'
        f'Key: <code>{key_val}</code>\n'
        f'Device unlinked successfully.',
        reply_markup=back_btn("admin_panel"),
        parse_mode="HTML"
    )
    return ConversationHandler.END


async def handle_admin_ban_key(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return ConversationHandler.END
    key_val = update.message.text.strip()
    key = db.get_key(key_val)
    if not key:
        await update.message.reply_text("❌ Key not found.", reply_markup=back_btn("admin_panel"))
        return ConversationHandler.END
    db.ban_key(key_val)
    await update.message.reply_text(
        f'{CE_BANKEY} <b>Key Banned</b>\n\n'
        f'Key: <code>{key_val}</code>\n'
        f'Banned successfully.',
        reply_markup=back_btn("admin_panel"),
        parse_mode="HTML"
    )
    return ConversationHandler.END


async def cmd_reset_hwid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if is_admin(user_id):
        await update.message.reply_text(
            f'{CE_RESET} <b>Reset HWID</b>\n\n'
            f'Send the key to unlink from its device:\n'
            f'<i>(Works on any key)</i>',
            parse_mode="HTML"
        )
        return ADMIN_RESET_HWID
    elif db.is_reseller(user_id):
        await update.message.reply_text(
            f'{CE_RESET} <b>Reset HWID</b>\n\n'
            f'Send the key to unlink from its device:\n'
            f'<i>(Only your own keys)</i>',
            parse_mode="HTML"
        )
        return RESELLER_RESET_KEY
    else:
        await update.message.reply_text("❌ Not authorized.")
        return ConversationHandler.END


async def cmd_ban_key(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if is_admin(user_id):
        await update.message.reply_text(
            f'{CE_BANKEY} <b>Ban Key</b>\n\n'
            f'Send the key to ban:\n'
            f'<i>(Works on any key)</i>',
            parse_mode="HTML"
        )
        return ADMIN_BAN_KEY
    elif db.is_reseller(user_id):
        await update.message.reply_text(
            f'{CE_BANKEY} <b>Ban Key</b>\n\n'
            f'Send the key to ban:\n'
            f'<i>(Only your own keys)</i>',
            parse_mode="HTML"
        )
        return RESELLER_BAN_KEY
    else:
        await update.message.reply_text("❌ Not authorized.")
        return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    uid = update.effective_user.id
    cb = "admin_panel" if is_admin(uid) else "reseller_panel"
    await update.message.reply_text("❌ Cancelled.", reply_markup=back_btn(cb))
    return ConversationHandler.END


def build_app():
    application = Application.builder().token(BOT_TOKEN).build()
    conv = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            CommandHandler("hwid", cmd_reset_hwid),
            CommandHandler("bankey", cmd_ban_key),
            CallbackQueryHandler(button_handler),
        ],
        states={
            ADMIN_ADD_RESELLER:    [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_admin_add_reseller)],
            ADMIN_SELECT_ADD_BAL:  [CallbackQueryHandler(button_handler)],
            ADMIN_ENTER_ADD_BAL:   [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_admin_enter_add_bal)],
            ADMIN_SELECT_REM_BAL:  [CallbackQueryHandler(button_handler)],
            ADMIN_ENTER_REM_BAL:   [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_admin_enter_rem_bal)],
            ADMIN_REMOVE_RESELLER: [CallbackQueryHandler(button_handler)],
            ADMIN_ADD_ADMIN:       [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_admin_add_admin)],
            ADMIN_REMOVE_ADMIN:    [CallbackQueryHandler(button_handler)],
            ADMIN_CREATE_KEY_DUR:  [CallbackQueryHandler(button_handler)],
            ADMIN_CREATE_KEY_LABEL:[MessageHandler(filters.TEXT & ~filters.COMMAND, handle_admin_create_key_label)],
            RESELLER_GEN_DURATION: [CallbackQueryHandler(button_handler)],
            RESELLER_BAN_KEY:      [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_reseller_ban_key)],
            RESELLER_RESET_KEY:    [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_reseller_reset_key)],
            RESELLER_CHECK_KEY:    [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_reseller_check_key)],
            ADMIN_RESET_HWID:      [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_admin_reset_hwid)],
            ADMIN_BAN_KEY:         [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_admin_ban_key)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )
    application.add_handler(conv)
    return application


async def main():
    db.init(seed_admin_ids=OWNER_IDS)

    bot_app = build_app()

    config = uvicorn.Config(api, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), log_level="warning")
    server = uvicorn.Server(config)

    async with bot_app:
        await bot_app.start()
        await bot_app.updater.start_polling(drop_pending_updates=True)
        logger.info("Bot and API server running.")
        await server.serve()
        await bot_app.updater.stop()
        await bot_app.stop()


if __name__ == "__main__":
    asyncio.run(main())
