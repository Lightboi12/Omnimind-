import os
import sys
import logging
import asyncio

print("PYTHON EXECUTABLE:", sys.executable, flush=True)

import aiohttp
print("AIOHTTP VERSION:", aiohttp.__version__, flush=True)

from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)

from database import init_db, register_user, get_user_count

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
PORT = int(os.getenv("PORT", "10000"))

dp = Dispatcher()


def main_menu():
    # Telegram supports actual inline-button background styles:
    # primary = blue, success = green, danger = red.
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🤖 AI Assistant",
            callback_data="assistant",
            style="primary",
        )],
        [InlineKeyboardButton(
            text="🎬 TikTok Script Generator",
            callback_data="tiktok",
            style="primary",
        )],
        [InlineKeyboardButton(
            text="📄 CV Maker",
            callback_data="cv",
            style="primary",
        )],
        [InlineKeyboardButton(
            text="✍️ Caption Generator",
            callback_data="caption",
            style="primary",
        )],
        [InlineKeyboardButton(
            text="🎓 Student Assistant",
            callback_data="student",
            style="primary",
        )],
        [InlineKeyboardButton(
            text="📢 Business Advert Generator",
            callback_data="business",
            style="primary",
        )],
        [InlineKeyboardButton(
            text="💎 Premium Membership",
            callback_data="premium",
            style="primary",
        )],
        [InlineKeyboardButton(
            text="👤 My Account",
            callback_data="account",
            style="success",
        )],
        [InlineKeyboardButton(
            text="🆘 Help & Support",
            callback_data="help",
            style="danger",
        )],
    ])


def back_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="⬅️ Back to Main Menu",
            callback_data="back_home",
            style="danger",
        )]
    ])


WELCOME_TEXT = (
    "🧠 <b>WELCOME TO OMNIMIND AI</b>\n\n"
    "Your personal AI-powered productivity platform.\n"
    "Create, learn, work and grow with one assistant.\n"
    "Choose a tool below to get started.\n\n"
    "<i>Powered by omnimind</i>"
)


@dp.message(CommandStart())
async def start(message: Message):
    await register_user(message.from_user.id, message.from_user.username or "")
    await message.answer(
        WELCOME_TEXT,
        reply_markup=main_menu(),
        parse_mode="HTML",
    )


@dp.message(Command("help"))
async def help_command(message: Message):
    await message.answer(
        "Choose a tool from the main menu. Some tools are being prepared.\n"
        "For support, contact the bot owner."
    )


@dp.message(Command("admin"))
async def admin(message: Message):
    if OWNER_ID and message.from_user.id == OWNER_ID:
        count = await get_user_count()
        await message.answer(
            f"🛠 <b>Admin overview</b>\nRegistered users: <b>{count}</b>",
            parse_mode="HTML",
        )
    else:
        await message.answer("This command is for the bot administrator only.")


TOOL_MESSAGES = {
    "assistant": (
        "🤖 <b>AI Assistant</b>\n\n"
        "Ask questions, understand difficult topics, translate languages "
        "and write helpful content.\n\n"
        "🛠 This tool is coming in the next build."
    ),
    "tiktok": (
        "🎬 <b>TikTok Script Generator</b>\n\n"
        "Create video concepts, scene-by-scene scripts, hooks and narration.\n\n"
        "🛠 This tool is coming in the next build."
    ),
    "cv": (
        "📄 <b>CV Maker</b>\n\n"
        "Build a professional CV and export it as a PDF.\n\n"
        "🛠 This tool is coming in the next build."
    ),
    "caption": (
        "✍️ <b>Caption Generator</b>\n\n"
        "Create engaging captions and hashtags for your social platforms.\n\n"
        "🛠 This tool is coming in the next build."
    ),
    "student": (
        "🎓 <b>Student Assistant</b>\n\n"
        "Get clear explanations, revision notes and practice quizzes.\n\n"
        "🛠 This tool is coming in the next build."
    ),
    "business": (
        "📢 <b>Business Advert Generator</b>\n\n"
        "Create promotional messages and adverts for products and services.\n\n"
        "🛠 This tool is coming in the next build."
    ),
    "premium": (
        "💎 <b>OMNIMIND PREMIUM</b>\n\n"
        "Premium plans and payment options will be introduced after the core "
        "tools are ready."
    ),
    "account": (
        "👤 <b>My Account</b>\n\n"
        "Telegram ID: <code>{user_id}</code>\n"
        "Plan: Free\n\n"
        "Usage tracking will be added with the AI tools."
    ),
    "help": (
        "🆘 <b>Help &amp; Support</b>\n\n"
        "Choose a tool from the main menu to get started. "
        "Contact the bot owner if you need assistance."
    ),
}


@dp.callback_query(F.data == "back_home")
async def back_home(callback: CallbackQuery):
    await callback.message.edit_text(
        WELCOME_TEXT,
        reply_markup=main_menu(),
        parse_mode="HTML",
    )
    await callback.answer()


@dp.callback_query(F.data.in_(set(TOOL_MESSAGES.keys())))
async def menu_router(callback: CallbackQuery):
    data = callback.data
    message_text = TOOL_MESSAGES[data]

    if data == "account":
        message_text = message_text.format(user_id=callback.from_user.id)

    # Selecting a tool replaces the welcome screen and its keyboard.
    # The only remaining button is Back to Main Menu.
    await callback.message.edit_text(
        message_text,
        reply_markup=back_menu(),
        parse_mode="HTML",
    )
    await callback.answer()


async def health(request):
    return web.Response(text="OMNIMIND AI is running.")


async def start_health_server():
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)

    runner = web.AppRunner(app)
    await runner.setup()

    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()

    logging.info("Health server listening on port %s", PORT)


async def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is missing.")

    await init_db()

    bot = Bot(BOT_TOKEN)
    await start_health_server()

    logging.info("Starting OMNIMIND AI polling...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
