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
from aiogram.types import Message, CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder
from database import init_db, register_user, get_user_count

logging.basicConfig(level=logging.INFO)
BOT_TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
PORT = int(os.getenv("PORT", "10000"))

dp = Dispatcher()

def main_menu():
    kb = InlineKeyboardBuilder()
    buttons = [
        ("🤖 AI Assistant", "assistant"),
        ("🎬 TikTok Script Generator", "tiktok"),
        ("📄 CV Maker", "cv"),
        ("✍️ Caption Generator", "caption"),
        ("🎓 Student Assistant", "student"),
        ("📢 Business Advert Generator", "business"),
        ("💎 Premium Membership", "premium"),
        ("👤 My Account", "account"),
        ("🆘 Help & Support", "help"),
    ]
    for label, data in buttons:
        kb.button(text=label, callback_data=data)
    kb.adjust(1)
    return kb.as_markup()

@dp.message(CommandStart())
async def start(message: Message):
    await register_user(message.from_user.id, message.from_user.username or "")
    await message.answer(
        "🧠 <b>WELCOME TO OMNIMIND AI</b>\n\n"
        "Your personal AI-powered productivity platform.\n\n"
        "Create, learn, work and grow with one assistant.\n\n"
        "Choose a tool below to get started.",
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
        await message.answer(f"🛠 <b>Admin overview</b>\nRegistered users: <b>{count}</b>", parse_mode="HTML")
    else:
        await message.answer("This command is for the bot administrator only.")

@dp.callback_query(F.data.in_({"assistant","tiktok","cv","caption","student","business","premium","account","help"}))
async def menu_router(callback: CallbackQuery):
    data = callback.data
    messages = {
        "assistant": "🤖 <b>AI Assistant</b>\n\nThis tool will let you ask questions, explain topics, translate and write text.\n\nComing in the next build.",
        "tiktok": "🎬 <b>TikTok Script Generator</b>\n\nCreate video concepts, scene-by-scene scripts and narration.\n\nComing in the next build.",
        "cv": "📄 <b>CV Maker</b>\n\nBuild a professional CV and export it as a PDF.\n\nComing in the next build.",
        "caption": "✍️ <b>Caption Generator</b>\n\nCreate captions and hashtags for your social platforms.\n\nComing in the next build.",
        "student": "🎓 <b>Student Assistant</b>\n\nGet explanations, revision notes and practice quizzes.\n\nComing in the next build.",
        "business": "📢 <b>Business Advert Generator</b>\n\nCreate promotional copy for products and services.\n\nComing in the next build.",
        "premium": "💎 <b>OMNIMIND PREMIUM</b>\n\nSubscription plans and automatic payment verification will be added after the core tools are ready.",
        "account": f"👤 <b>My Account</b>\n\nTelegram ID: <code>{callback.from_user.id}</code>\nPlan: Free\n\nUsage tracking will be added with the AI tools.",
        "help": "🆘 <b>Help & Support</b>\n\nUse the menu to select a tool. Contact the bot owner if you need assistance.",
    }
    await callback.message.edit_text(messages[data], reply_markup=main_menu(), parse_mode="HTML")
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
  
