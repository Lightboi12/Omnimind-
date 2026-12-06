import os
import sys
import asyncio
import logging
from aiohttp import web, ClientSession, ClientTimeout

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from aiogram.enums import ChatAction

from google import genai

import re

from database import (
    init_db,
    register_user,
    get_user_count,
    set_active_tool,
    get_active_tool,
    add_chat_message,
    get_chat_history,
    clear_chat_history,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("omnimind-ai")

print("PYTHON EXECUTABLE:", sys.executable, flush=True)

BOT_TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
PORT = int(os.getenv("PORT", "10000"))

# Four-provider fallback chain, matching Anonymous™ Mini:
# 1. OpenRouter -> 2. Groq -> 3. Gemini -> 4. Cerebras
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "").strip()

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "").strip()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip()

CEREBRAS_API_KEY = os.getenv("CEREBRAS_API_KEY", "").strip()
CEREBRAS_MODEL = os.getenv("CEREBRAS_MODEL", "").strip()

dp = Dispatcher()

SYSTEM_INSTRUCTION = (
    "You are OMNIMIND AI, a helpful, accurate, friendly and professional "
    "general-purpose assistant inside Telegram. Answer clearly and naturally. "
    "Do not use Markdown formatting. Never use asterisks (*) for bold, italics, "
    "or bullet points. Use plain headings and bullet character • instead. "
    "Adapt explanations to the user's level. Use concise formatting unless "
    "the user asks for detail. Never claim to have performed actions you did "
    "not perform. If uncertain, say so."
)


def main_menu():
    # Approved OMNIMIND palette: feature buttons blue, account green,
    # support red, and Back button red.
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🤖 AI Assistant", callback_data="assistant", style="primary")],
        [InlineKeyboardButton(text="🎬 TikTok Script Generator", callback_data="tiktok", style="primary")],
        [InlineKeyboardButton(text="📄 CV Maker", callback_data="cv", style="primary")],
        [InlineKeyboardButton(text="✍️ Caption Generator", callback_data="caption", style="primary")],
        [InlineKeyboardButton(text="🎓 Student Assistant", callback_data="student", style="primary")],
        [InlineKeyboardButton(text="📢 Business Advert Generator", callback_data="business", style="primary")],
        [InlineKeyboardButton(text="💎 Premium Membership", callback_data="premium", style="primary")],
        [InlineKeyboardButton(text="👤 My Account", callback_data="account", style="success")],
        [InlineKeyboardButton(text="💰 My Wallet", callback_data="wallet", style="primary")],
        [InlineKeyboardButton(text="📊 Usage Statistics", callback_data="usage", style="primary")],
        [InlineKeyboardButton(text="🆘 Help & Support", callback_data="help", style="danger")],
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


TOOL_MESSAGES = {
    "tiktok": (
        "🎬 <b>TikTok Script Generator</b>\n\n"
        "Create video concepts, scene-by-scene scripts, hooks and narration.\n\n"
        "This tool will be activated in a later development stage."
    ),
    "cv": (
        "📄 <b>CV Maker</b>\n\n"
        "Build a professional CV and export it as a PDF.\n\n"
        "This tool will be activated in a later development stage."
    ),
    "caption": (
        "✍️ <b>Caption Generator</b>\n\n"
        "Create engaging captions and hashtags for your social platforms.\n\n"
        "This tool will be activated in a later development stage."
    ),
    "student": (
        "🎓 <b>Student Assistant</b>\n\n"
        "Get clear explanations, revision notes and practice quizzes.\n\n"
        "This tool will be activated in a later development stage."
    ),
    "business": (
        "📢 <b>Business Advert Generator</b>\n\n"
        "Create promotional messages and adverts for products and services.\n\n"
        "This tool will be activated in a later development stage."
    ),
    "premium": (
        "💎 <b>OMNIMIND PREMIUM</b>\n\n"
        "Pro and Ultimate subscriptions will be introduced after the core tools."
    ),
    "account": (
        "👤 <b>My Account</b>\n\n"
        "Telegram ID: <code>{user_id}</code>\n"
        "Plan: Free\n"
        "Your account details will expand as more features are added."
    ),
    "wallet": (
        "💰 <b>My Wallet</b>\n\n"
        "Your wallet and payment history will appear here when the payment "
        "system is introduced."
    ),
    "usage": (
        "📊 <b>Usage Statistics</b>\n\n"
        "Your daily tool usage will appear here as usage tracking is added."
    ),
    "help": (
        "🆘 <b>Help &amp; Support</b>\n\n"
        "Choose a tool from the main menu. If you need help, contact the bot owner."
    ),
}


async def ask_openai_compatible(provider_name, api_url, api_key, model, history):
    if not api_key:
        raise RuntimeError(f"{provider_name} API key is not configured.")
    if not model:
        raise RuntimeError(f"{provider_name} model is not configured.")

    messages = [{"role": "system", "content": SYSTEM_INSTRUCTION}]
    messages.extend(history)

    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": 1800,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    if provider_name == "OpenRouter":
        headers["HTTP-Referer"] = "https://omnimind-ai.onrender.com"
        headers["X-Title"] = "OMNIMIND AI"

    timeout = ClientTimeout(total=50)
    async with ClientSession(timeout=timeout) as session:
        async with session.post(
            api_url,
            json=payload,
            headers=headers,
        ) as response:
            body = await response.json(content_type=None)
            if response.status >= 400:
                raise RuntimeError(
                    f"{provider_name} API error {response.status}: {str(body)[:400]}"
                )

            answer = (
                body.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
            )
            if isinstance(answer, list):
                answer = "\n".join(
                    part.get("text", "") for part in answer
                    if isinstance(part, dict)
                )
            answer = str(answer).strip()
            if not answer:
                raise RuntimeError(f"{provider_name} returned an empty response.")
            return answer


async def ask_gemini(history):
    if not GEMINI_API_KEY:
        raise RuntimeError("Gemini API key is not configured.")
    if not GEMINI_MODEL:
        raise RuntimeError("Gemini model is not configured.")

    client = genai.Client(api_key=GEMINI_API_KEY)
    contents = []
    for item in history:
        role = "model" if item["role"] == "assistant" else "user"
        contents.append({
            "role": role,
            "parts": [{"text": item["content"]}],
        })

    response = await client.aio.models.generate_content(
        model=GEMINI_MODEL,
        contents=contents,
        config={
            "system_instruction": SYSTEM_INSTRUCTION,
            "temperature": 0.7,
            "max_output_tokens": 1800,
        },
    )
    answer = (response.text or "").strip()
    if not answer:
        raise RuntimeError("Gemini returned an empty response.")
    return answer


async def generate_ai_reply(history):
    providers = [
        (
            "OpenRouter",
            lambda: ask_openai_compatible(
                "OpenRouter",
                "https://openrouter.ai/api/v1/chat/completions",
                OPENROUTER_API_KEY,
                OPENROUTER_MODEL,
                history,
            ),
            bool(OPENROUTER_API_KEY and OPENROUTER_MODEL),
        ),
        (
            "Groq",
            lambda: ask_openai_compatible(
                "Groq",
                "https://api.groq.com/openai/v1/chat/completions",
                GROQ_API_KEY,
                GROQ_MODEL,
                history,
            ),
            bool(GROQ_API_KEY and GROQ_MODEL),
        ),
        (
            "Gemini",
            lambda: ask_gemini(history),
            bool(GEMINI_API_KEY and GEMINI_MODEL),
        ),
        (
            "Cerebras",
            lambda: ask_openai_compatible(
                "Cerebras",
                "https://api.cerebras.ai/v1/chat/completions",
                CEREBRAS_API_KEY,
                CEREBRAS_MODEL,
                history,
            ),
            bool(CEREBRAS_API_KEY and CEREBRAS_MODEL),
        ),
    ]

    errors = []
    for provider_name, request_function, configured in providers:
        if not configured:
            logger.info("Skipping %s: API key or model is not configured.", provider_name)
            continue

        try:
            answer = await request_function()
            logger.info("AI request succeeded using %s.", provider_name)
            return answer, provider_name
        except Exception as exc:
            logger.warning("%s failed; trying next provider: %s", provider_name, exc)
            errors.append(f"{provider_name}: {exc}")

    if not errors:
        raise RuntimeError(
            "No AI provider is fully configured. Add each provider's API key "
            "and model name in Render Environment."
        )
    raise RuntimeError("All configured AI providers failed: " + " | ".join(errors))


def clean_ai_formatting(text: str) -> str:
    """Convert common Markdown asterisk formatting to clean Telegram plain text."""
    cleaned_lines = []
    for line in str(text).splitlines():
        # Replace Markdown bullet markers with a normal bullet character.
        line = re.sub(r"^(\\s*)\\*\\s+", r"\\1• ", line)
        # Remove bold/italic Markdown markers without removing the words.
        line = line.replace("**", "").replace("__", "")
        line = line.replace("*", "")
        cleaned_lines.append(line)
    return "\\n".join(cleaned_lines).strip()


async def send_long_message(message: Message, text: str):
    text = clean_ai_formatting(text)
    chunks = []
    remaining = text
    while len(remaining) > 3900:
        split_at = remaining.rfind("\n", 0, 3900)
        if split_at < 1500:
            split_at = 3900
        chunks.append(remaining[:split_at])
        remaining = remaining[split_at:].lstrip()
    if remaining:
        chunks.append(remaining)

    for chunk in chunks:
        await message.answer(chunk, parse_mode=None)


@dp.message(CommandStart())
async def start(message: Message):
    await register_user(message.from_user.id, message.from_user.username or "")
    await set_active_tool(message.from_user.id, "main")
    await message.answer(
        WELCOME_TEXT,
        reply_markup=main_menu(),
        parse_mode="HTML",
    )


@dp.message(Command("clear"))
async def clear_command(message: Message):
    await clear_chat_history(message.from_user.id)
    await message.answer("🧹 Your AI Assistant conversation has been cleared.")


@dp.message(Command("help"))
async def help_command(message: Message):
    await message.answer(
        "Use /start to open the main menu.\n"
        "Select AI Assistant to chat naturally with OMNIMIND AI.\n"
        "Use /clear to clear your AI conversation."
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


@dp.callback_query(F.data == "back_home")
async def back_home(callback: CallbackQuery):
    await set_active_tool(callback.from_user.id, "main")
    await callback.message.edit_text(
        WELCOME_TEXT,
        reply_markup=main_menu(),
        parse_mode="HTML",
    )
    await callback.answer()


@dp.callback_query(F.data == "assistant")
async def open_assistant(callback: CallbackQuery):
    await set_active_tool(callback.from_user.id, "assistant")
    await callback.message.edit_text(
        "🤖 <b>OMNIMIND AI Assistant</b>\n\n"
        "You're now in chat mode. Send me any question or task and I'll help.\n\n"
        "Examples:\n"
        "• Explain a difficult topic.\n"
        "• Translate or rewrite a message.\n"
        "• Summarise long text.\n"
        "• Generate ideas or help you solve a problem.\n\n"
        "Send /clear to start a fresh conversation.",
        reply_markup=back_menu(),
        parse_mode="HTML",
    )
    await callback.answer("AI Assistant activated")


@dp.callback_query(F.data.in_(set(TOOL_MESSAGES.keys())))
async def menu_router(callback: CallbackQuery):
    data = callback.data
    await set_active_tool(callback.from_user.id, data)

    message_text = TOOL_MESSAGES[data]
    if data == "account":
        message_text = message_text.format(user_id=callback.from_user.id)

    await callback.message.edit_text(
        message_text,
        reply_markup=back_menu(),
        parse_mode="HTML",
    )
    await callback.answer()


@dp.message(F.text)
async def handle_user_text(message: Message, bot: Bot):
    if message.from_user is None:
        return

    active_tool = await get_active_tool(message.from_user.id)
    if active_tool != "assistant":
        return

    user_text = (message.text or "").strip()
    if not user_text:
        return

    if len(user_text) > 8000:
        await message.answer(
            "That message is too long. Please send a shorter message "
            "(under 8,000 characters)."
        )
        return

    await add_chat_message(message.from_user.id, "user", user_text)
    history = await get_chat_history(message.from_user.id, limit=12)
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)

    try:
        answer, provider = await generate_ai_reply(history)
        await add_chat_message(message.from_user.id, "assistant", answer)
        await send_long_message(message, answer)
        logger.info(
            "AI reply completed using %s for user %s",
            provider,
            message.from_user.id,
        )
    except Exception:
        logger.exception("AI Assistant request failed")
        await message.answer(
            "⚠️ OMNIMIND AI couldn't get a response right now.\n"
            "Please try again in a little while. If the problem continues, "
            "contact support."
        )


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
    logger.info("Health server listening on port %s", PORT)


async def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is missing.")

    if not any([
        OPENROUTER_API_KEY and OPENROUTER_MODEL,
        GROQ_API_KEY and GROQ_MODEL,
        GEMINI_API_KEY and GEMINI_MODEL,
        CEREBRAS_API_KEY and CEREBRAS_MODEL,
    ]):
        logger.warning(
            "No complete AI provider configuration found. "
            "Add provider keys and model names in Render Environment."
        )

    await init_db()
    bot = Bot(BOT_TOKEN)
    await start_health_server()
    logger.info("Starting OMNIMIND AI polling...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
