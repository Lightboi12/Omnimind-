import os, sys, asyncio, logging, re
from datetime import datetime
from aiohttp import web, ClientSession, ClientTimeout
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, BotCommand, BotCommandScopeDefault, BotCommandScopeChat, BufferedInputFile
from aiogram.enums import ChatAction, ChatMemberStatus
from google import genai
import database as db
from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable, KeepTogether

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("omnimind-ai")
BOT_TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
PORT = int(os.getenv("PORT", "10000"))
OPENROUTER_API_KEY=os.getenv("OPENROUTER_API_KEY","").strip(); OPENROUTER_MODEL=os.getenv("OPENROUTER_MODEL","").strip()
GROQ_API_KEY=os.getenv("GROQ_API_KEY","").strip(); GROQ_MODEL=os.getenv("GROQ_MODEL","").strip()
GEMINI_API_KEY=os.getenv("GEMINI_API_KEY","").strip(); GEMINI_MODEL=os.getenv("GEMINI_MODEL","").strip()
CEREBRAS_API_KEY=os.getenv("CEREBRAS_API_KEY","").strip(); CEREBRAS_MODEL=os.getenv("CEREBRAS_MODEL","").strip()
dp=Dispatcher()

BASE_SYSTEM = ("You are OMNIMIND AI, a helpful, accurate and professional assistant in Telegram. "
"Use readable plain text. Preserve paragraph breaks and blank lines. Put headings on their own lines. "
"Put each bullet on a separate line using •. Put numbered steps on separate lines. "
"Never join paragraphs together. Do not use Markdown asterisks, bold or italic markers. "
"Keep normal spaces between all words. Do not output literal backslash-n characters.")
FEATURES={"assistant":"AI Assistant", "tiktok":"TikTok Script Generator", "cv":"CV Maker", "caption":"Caption Generator", "student":"Student Assistant", "business":"Business Advert Generator"}
FREE_LIMITS={"assistant":5,"tiktok":2,"student":5}
PRO_LIMITS={"assistant":100,"tiktok":20,"cv":10,"caption":50,"student":100,"business":30}
PAID_ONLY={"cv","caption","business"}

WELCOME_TEXT=("🧠 <b>WELCOME TO OMNIMIND AI</b>\n\nYour personal AI-powered productivity platform.\nCreate, learn, work and grow with one assistant.\nChoose a tool below to get started.\n\n<i>Powered by omnimind</i>")

def button(text, data, style="primary"):
    return InlineKeyboardButton(text=text, callback_data=data, style=style)
def main_menu():
    rows=[[button("🤖 AI Assistant","assistant")],[button("🎬 TikTok Script Generator","tiktok")],[button("📄 CV Maker","cv")],[button("✍️ Caption Generator","caption")],[button("🎓 Student Assistant","student")],[button("📢 Business Advert Generator","business")],[button("💎 Premium Membership","premium")],[button("👤 My Account","account","success")],[button("💰 My Wallet","wallet")],[button("📊 Usage Statistics","usage")],[button("🆘 Help & Support","help","danger")]]
    return InlineKeyboardMarkup(inline_keyboard=rows)
def back_menu(): return InlineKeyboardMarkup(inline_keyboard=[[button("⬅️ Back to Main Menu","back_home","danger")]])
def premium_menu():
    return InlineKeyboardMarkup(inline_keyboard=[[button("Pro — ₦1,000/month","buy_pro")],[button("Ultimate — ₦2,500/month","buy_ultimate")],[button("⬅️ Back","back_home","danger")]])

def payment_review_keyboard(payment_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [button("✅ Approve Pro — 30 days", f"payapprove:{payment_id}:PRO:30", "success")],
        [button("✅ Approve Ultimate — 30 days", f"payapprove:{payment_id}:ULTIMATE:30", "success")],
        [button("❌ Reject payment", f"payreject:{payment_id}", "danger")],
    ])

def clean_ai_formatting(text):
    # Normalize actual newlines; remove Markdown markers without collapsing whitespace.
    value=str(text or "").replace("\r\n","\n").replace("\r","\n")
    lines=[]
    for line in value.split("\n"):
        line=re.sub(r"^([ \t]*)\*[ \t]+",r"\1• ",line)
        line=line.replace("**","").replace("__","").replace("*","")
        lines.append(line.rstrip())
    # Keep intentional blank lines, but avoid huge vertical gaps.
    value=re.sub(r"\n{3,}","\n\n","\n".join(lines)).strip()
    return value

async def send_text(message, text):
    text=clean_ai_formatting(text)
    while len(text)>3900:
        cut=text.rfind("\n",0,3900)
        if cut<1200: cut=3900
        await message.answer(text[:cut],parse_mode=None)
        text=text[cut:].lstrip("\n")
    if text: await message.answer(text,parse_mode=None)

async def is_admin(uid): return await db.is_admin(uid,OWNER_ID)
async def owner_only(uid): return uid==OWNER_ID

async def force_join_ok(bot, uid):
    if uid==OWNER_ID: return True
    requirements=await db.list_force_join()
    for item in requirements:
        try:
            member=await bot.get_chat_member(item["chat_id"],uid)
            if member.status in (ChatMemberStatus.LEFT,ChatMemberStatus.KICKED): return False
        except Exception as exc:
            logger.warning("Force-join check failed for %s: %s",item["chat_id"],exc)
            return False
    return True

async def force_join_prompt(message, bot):
    items=await db.list_force_join()
    rows=[]
    for item in items:
        rows.append([InlineKeyboardButton(text="Join: "+item["title"][:45],url=item["invite_url"])])
    rows.append([button("✅ I've Joined — Verify","verify_join")])
    await message.answer("🔐 <b>Membership Required</b>\n\nPlease join every channel and group below, then tap Verify to continue.",reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),parse_mode="HTML")

async def access_status(uid, tool, bot=None):
    # Owner/admins bypass plans and quotas, but only owner bypasses force-join.
    if bot and not await force_join_ok(bot,uid): return False,"forcejoin"
    if await is_admin(uid): return True,"admin"
    sub=await db.get_subscription(uid)
    plan=sub["plan"] if sub else "FREE"
    if tool in PAID_ONLY and not sub: return False,"paid"
    limit=(PRO_LIMITS.get(tool) if plan=="PRO" else None) if sub else FREE_LIMITS.get(tool)
    if limit is None: return True,"ok"
    used=await db.get_usage(uid,tool)
    if used>=limit: return False,"limit"
    return True,"ok"

async def ask_openai_compatible(name,url,key,model,history,system):
    if not key or not model: raise RuntimeError(name+" is not configured")
    payload={"model":model,"messages":[{"role":"system","content":system}]+history,"temperature":0.7,"max_tokens":2200}
    headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"}
    if name=="OpenRouter": headers.update({"HTTP-Referer":"https://omnimind-ai.onrender.com","X-Title":"OMNIMIND AI"})
    async with ClientSession(timeout=ClientTimeout(total=55)) as session:
        async with session.post(url,json=payload,headers=headers) as resp:
            body=await resp.json(content_type=None)
            if resp.status>=400: raise RuntimeError(f"{name} error {resp.status}: {str(body)[:250]}")
            content=body.get("choices",[{}])[0].get("message",{}).get("content","")
            if isinstance(content,list): content="\n".join(x.get("text","") for x in content if isinstance(x,dict))
            if not str(content).strip(): raise RuntimeError(name+" returned an empty response")
            return str(content).strip()

async def generate_ai(history, system):
    providers=[("OpenRouter",OPENROUTER_API_KEY,OPENROUTER_MODEL,lambda:ask_openai_compatible("OpenRouter","https://openrouter.ai/api/v1/chat/completions",OPENROUTER_API_KEY,OPENROUTER_MODEL,history,system)),
    ("Groq",GROQ_API_KEY,GROQ_MODEL,lambda:ask_openai_compatible("Groq","https://api.groq.com/openai/v1/chat/completions",GROQ_API_KEY,GROQ_MODEL,history,system)),
    ("Gemini",GEMINI_API_KEY,GEMINI_MODEL,None),
    ("Cerebras",CEREBRAS_API_KEY,CEREBRAS_MODEL,lambda:ask_openai_compatible("Cerebras","https://api.cerebras.ai/v1/chat/completions",CEREBRAS_API_KEY,CEREBRAS_MODEL,history,system))]
    errors=[]
    for name,key,model,call in providers:
        if not key or not model: continue
        try:
            if name=="Gemini":
                client=genai.Client(api_key=key)
                contents=[{"role":"model" if x["role"]=="assistant" else "user","parts":[{"text":x["content"]}]} for x in history]
                response=await client.aio.models.generate_content(model=model,contents=contents,config={"system_instruction":system,"temperature":0.7,"max_output_tokens":2200})
                answer=(response.text or "").strip()
                if not answer: raise RuntimeError("Gemini returned an empty response")
            else: answer=await call()
            return answer,name
        except Exception as e:
            logger.warning("%s failed: %s",name,e); errors.append(name+": "+str(e)[:180])
    raise RuntimeError("No AI provider succeeded. "+(" | ".join(errors) if errors else "Configure an API key and model in Render."))

TOOL_PROMPTS={
"assistant":"Answer the user's request naturally and accurately.",
"tiktok":"Act as a viral short-form video scriptwriter. Create a strong hook, scene-by-scene visuals, narration, and a caption. Ask a brief clarifying question only if essential.",
"student":"Act as a patient tutor. Explain step by step at the student's level. Show workings for calculations and give a short recap.",
"cv":"Act as a professional CV writer. Collect missing details if needed and create a clean, truthful, ATS-friendly CV. Never invent experience or qualifications.",
"caption":"Generate engaging platform-appropriate captions and relevant hashtags. Ask what platform or topic only if missing.",
"business":"Create persuasive but truthful business adverts, product descriptions, promotions and sales messages."
}

CV_INTAKE_PROMPT = ("📄 <b>CV MAKER — DETAILS TO PROVIDE</b>\n\n"
"Please copy this checklist, fill in what you can, and send it in one message. "
"If you have no work experience, write <b>No formal work experience yet</b>.\n\n"
"1. Full name: \n"
"2. Phone number: \n"
"3. Email address: \n"
"4. City and country: \n"
"5. Career/job you are applying for: \n"
"6. Professional summary or objective (if you have one): \n"
"7. Education (school, qualification, course, dates): \n"
"8. Work experience (job title, employer, duties, dates): \n"
"9. Skills: \n"
"10. Certificates/trainings: \n"
"11. Projects, volunteering or achievements (optional): \n"
"12. Languages (optional): \n\n"
"Do not send passwords, bank details or other sensitive information. "
"I will ask for any important missing details and will never invent qualifications or experience.\n\nOnce you send your details, OMNIMIND AI will prepare your CV and send it as a downloadable PDF document.")

def build_cv_pdf(cv_text: str) -> bytes:
    """Render the AI-generated CV as a clean, downloadable A4 PDF."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, rightMargin=19*mm, leftMargin=19*mm,
        topMargin=18*mm, bottomMargin=18*mm,
        title="OMNIMIND AI - CV", author="OMNIMIND AI"
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "CVTitle", parent=styles["Title"], fontName="Helvetica-Bold",
        fontSize=19, leading=23, textColor=colors.HexColor("#172554"),
        alignment=TA_CENTER, spaceAfter=5*mm
    )
    heading_style = ParagraphStyle(
        "CVHeading", parent=styles["Heading2"], fontName="Helvetica-Bold",
        fontSize=11, leading=14, textColor=colors.HexColor("#164E8A"),
        spaceBefore=4*mm, spaceAfter=1.5*mm, keepWithNext=True
    )
    body_style = ParagraphStyle(
        "CVBody", parent=styles["BodyText"], fontName="Helvetica",
        fontSize=9.5, leading=13, textColor=colors.HexColor("#202124"),
        alignment=TA_LEFT, spaceAfter=1.5*mm
    )
    bullet_style = ParagraphStyle("CVBullet", parent=body_style, leftIndent=5*mm, firstLineIndent=-3*mm)
    story = []
    lines = clean_ai_formatting(cv_text).split("\n")
    first_nonempty = True
    for raw in lines:
        line = raw.strip()
        if not line:
            if story and not isinstance(story[-1], Spacer):
                story.append(Spacer(1, 1.2*mm))
            continue
        # Strip common markdown heading markers and convert plain text safely.
        line = re.sub(r"^#{1,6}\s*", "", line)
        line = re.sub(r"^[-•]\s*", "• ", line)
        safe = escape(line).replace("&lt;br&gt;", "<br/>")
        if first_nonempty:
            story.append(Paragraph(safe, title_style))
            story.append(HRFlowable(width="100%", thickness=0.8, color=colors.HexColor("#94A3B8"), spaceAfter=3*mm))
            first_nonempty = False
        elif line.endswith(":") or (len(line) < 65 and line.isupper()):
            story.append(Paragraph(safe.rstrip(":"), heading_style))
        elif line.startswith("• "):
            story.append(Paragraph("• " + escape(line[2:]), bullet_style))
        else:
            story.append(Paragraph(safe, body_style))
    if not story:
        story = [Paragraph("Curriculum Vitae", title_style), Paragraph("No CV content was generated. Please try again.", body_style)]
    def footer(canvas, document):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#CBD5E1"))
        canvas.line(19*mm, 13*mm, A4[0]-19*mm, 13*mm)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(19*mm, 8*mm, "Created with OMNIMIND AI")
        canvas.drawRightString(A4[0]-19*mm, 8*mm, f"Page {document.page}")
        canvas.restoreState()
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


async def configure_bot_commands(bot):
    # Telegram command names must be lowercase. Admin commands are exposed only
    # in the command menu for the owner and registered additional admins.
    user_commands = [
        BotCommand(command="start", description="Open OMNIMIND AI"),
        BotCommand(command="clear", description="Clear AI conversation"),
    ]
    admin_commands = user_commands + [
        BotCommand(command="stats", description="View bot statistics"),
        BotCommand(command="broadcast", description="Broadcast a message to users"),
        BotCommand(command="addprem", description="Activate Pro/Ultimate membership"),
        BotCommand(command="delprem", description="Remove premium membership"),
        BotCommand(command="listperm", description="List premium members"),
        BotCommand(command="setbank", description="Update bank transfer details"),
        BotCommand(command="bank", description="View saved bank details"),
        BotCommand(command="payments", description="List pending payment proofs"),
        BotCommand(command="reply", description="Reply to a support user"),
        BotCommand(command="setforcejoin", description="Add a force-join requirement"),
        BotCommand(command="delforcejoin", description="Remove a force-join requirement"),
        BotCommand(command="listforcejoin", description="List force-join requirements"),
        BotCommand(command="addadmin", description="Add an administrator (owner only)"),
        BotCommand(command="deladmin", description="Remove an administrator (owner only)"),
    ]
    await bot.set_my_commands(user_commands, scope=BotCommandScopeDefault())
    admin_ids = set(await db.list_admins())
    if OWNER_ID:
        admin_ids.add(OWNER_ID)
    for admin_id in admin_ids:
        try:
            await bot.set_my_commands(admin_commands, scope=BotCommandScopeChat(chat_id=admin_id))
        except Exception as exc:
            logger.warning("Could not publish admin command menu for %s: %s", admin_id, exc)


@dp.message(CommandStart())
async def start(message:Message,bot:Bot):
    uid=message.from_user.id
    await db.register_user(uid,message.from_user.username or "")
    await db.set_active_tool(uid,"main")
    if not await force_join_ok(bot,uid): return await force_join_prompt(message,bot)
    await message.answer(WELCOME_TEXT,reply_markup=main_menu(),parse_mode="HTML")

@dp.callback_query(F.data=="verify_join")
async def verify_join(call:CallbackQuery,bot:Bot):
    if await force_join_ok(bot,call.from_user.id):
        await call.message.edit_text(WELCOME_TEXT,reply_markup=main_menu(),parse_mode="HTML")
        await call.answer("Membership verified")
    else: await call.answer("You still need to join every required channel/group.",show_alert=True)

@dp.callback_query(F.data=="back_home")
async def back_home(call:CallbackQuery,bot:Bot):
    if not await force_join_ok(bot,call.from_user.id):
        await call.answer("Join the required channels/groups first.",show_alert=True); return
    await db.set_active_tool(call.from_user.id,"main")
    await call.message.edit_text(WELCOME_TEXT,reply_markup=main_menu(),parse_mode="HTML"); await call.answer()

@dp.callback_query(F.data.in_(set(FEATURES)))
async def open_tool(call:CallbackQuery,bot:Bot):
    uid=call.from_user.id; tool=call.data
    ok,reason=await access_status(uid,tool,bot)
    if not ok:
        if reason=="forcejoin": await call.message.answer("🔐 Join all required channels/groups first."); await force_join_prompt(call.message,bot)
        elif reason=="paid": await call.answer("This tool is available to Pro and Ultimate members.",show_alert=True)
        else: await call.answer("Daily limit reached. Upgrade your plan for more access.",show_alert=True)
        return
    await db.set_active_tool(uid,tool)
    intro=f"<b>{FEATURES[tool]}</b>\n\nSend your request here. I'll help you create it."
    if tool=="assistant": intro="🤖 <b>OMNIMIND AI Assistant</b>\n\nSend any question or task. Your conversation is kept in context. Use /clear to clear it."
    elif tool=="cv": intro=CV_INTAKE_PROMPT
    await call.message.edit_text(intro,reply_markup=back_menu(),parse_mode="HTML"); await call.answer()

@dp.callback_query(F.data=="premium")
async def premium(call:CallbackQuery,bot:Bot):
    if not await force_join_ok(bot,call.from_user.id): await call.answer("Join required channels/groups first.",show_alert=True); return
    await db.set_active_tool(call.from_user.id,"main")
    await call.message.edit_text("💎 <b>OMNIMIND PREMIUM</b>\n\n<b>Pro — ₦1,000/month</b>\nAccess to all tools with limited usage.\n\n<b>Ultimate — ₦2,500/month</b>\nUnlimited usage across all tools while active.\n\nChoose a plan to view the current bank transfer details.",reply_markup=premium_menu(),parse_mode="HTML"); await call.answer()

@dp.callback_query(F.data.in_({"buy_pro","buy_ultimate"}))
async def buy_plan(call:CallbackQuery,bot:Bot):
    if not await force_join_ok(bot,call.from_user.id): await call.answer("Join required channels/groups first.",show_alert=True); return
    plan="PRO" if call.data=="buy_pro" else "ULTIMATE"
    bank=await db.get_setting("bank_name"); acct=await db.get_setting("bank_account_name"); number=await db.get_setting("bank_account_number")
    if not all((bank,acct,number)):
        await call.answer("Payment details are not available yet. Please contact support.",show_alert=True); return
    payment_id=await db.create_payment(call.from_user.id,plan)
    await call.message.answer(f"💳 <b>{plan} PAYMENT</b>\n\nAmount: <b>{'₦1,000' if plan=='PRO' else '₦2,500'}</b>\nBank: {bank}\nAccount name: {acct}\nAccount number: <code>{number}</code>\n\nAfter transferring, send your receipt/screenshot in this chat with the caption: <code>PAYMENT {payment_id}</code>.\n\nAn admin will review it and choose Pro or Ultimate. Premium is activated only after the money is confirmed in the bank account.",parse_mode="HTML")
    await call.answer("Payment instructions sent")

@dp.callback_query(F.data=="account")
async def account(call:CallbackQuery,bot:Bot):
    uid=call.from_user.id
    if not await force_join_ok(bot,uid): await call.answer("Join required channels/groups first.",show_alert=True); return
    sub=await db.get_subscription(uid); plan=sub["plan"] if sub else "Free"
    expiry=sub["expires_at"] if sub else "—"
    await call.message.edit_text(f"👤 <b>My Account</b>\n\nTelegram ID: <code>{uid}</code>\nPlan: <b>{plan}</b>\nExpires: {expiry}",reply_markup=back_menu(),parse_mode="HTML"); await call.answer()

@dp.callback_query(F.data=="wallet")
async def wallet(call:CallbackQuery,bot:Bot):
    if not await force_join_ok(bot,call.from_user.id): await call.answer("Join required channels/groups first.",show_alert=True); return
    await call.message.edit_text("💰 <b>My Wallet</b>\n\nPremium purchases are handled by manual bank transfer verification. Open Premium Membership to view payment details.",reply_markup=back_menu(),parse_mode="HTML"); await call.answer()

@dp.callback_query(F.data=="usage")
async def usage(call:CallbackQuery,bot:Bot):
    uid=call.from_user.id
    if not await force_join_ok(bot,uid): await call.answer("Join required channels/groups first.",show_alert=True); return
    lines=[]
    for tool in FEATURES:
        used=await db.get_usage(uid,tool); lines.append(f"• {FEATURES[tool]}: {used} used today")
    await call.message.edit_text("📊 <b>Today's Usage</b>\n\n"+"\n".join(lines),reply_markup=back_menu(),parse_mode="HTML"); await call.answer()

@dp.callback_query(F.data=="help")
async def help_menu(call:CallbackQuery,bot:Bot):
    if not await force_join_ok(bot,call.from_user.id): await call.answer("Join required channels/groups first.",show_alert=True); return
    await db.set_active_tool(call.from_user.id,"support")
    await call.message.edit_text("🆘 <b>Help & Support</b>\n\nSend your support message now. It will be delivered directly to the bot owner.",reply_markup=back_menu(),parse_mode="HTML"); await call.answer()

@dp.message(Command("clear"))
async def clear(message:Message):
    await db.clear_chat_history(message.from_user.id); await message.answer("🧹 Your AI conversation has been cleared.")

async def admin_check(message):
    if not await is_admin(message.from_user.id): await message.answer("⛔ Admin only."); return False
    return True

@dp.message(Command("stats"))
async def stats(message:Message):
    if not await admin_check(message): return
    subs=await db.list_subscriptions(); admins=await db.list_admins()
    await message.answer(f"📊 OMNIMIND STATS\nUsers: {await db.get_user_count()}\nActive premium records: {len(subs)}\nAdditional admins: {len(admins)}")

@dp.message(Command("broadcast"))
async def broadcast(message:Message,bot:Bot):
    if not await admin_check(message): return
    content=message.text.partition(" ")[2].strip()
    if not content: await message.answer("Usage: /Broadcast your announcement"); return
    sent=0; failed=0
    for uid in await db.get_all_users():
        try: await bot.send_message(uid,content); sent+=1
        except Exception: failed+=1
    await message.answer(f"📣 Broadcast finished.\nSent: {sent}\nFailed: {failed}")

@dp.message(Command("addprem"))
async def addprem(message:Message):
    if not await admin_check(message): return
    parts=message.text.split()
    if len(parts)!=4: await message.answer("Usage: /Addprem USER_ID PRO|ULTIMATE DAYS\nExample: /Addprem 123456789 PRO 30"); return
    try: uid=int(parts[1]); plan=parts[2].upper(); days=int(parts[3])
    except ValueError: await message.answer("Invalid user ID or duration."); return
    if plan not in ("PRO","ULTIMATE") or days<1 or days>3650: await message.answer("Plan must be PRO or ULTIMATE and duration 1–3650 days."); return
    await db.set_subscription(uid,plan,days,message.from_user.id)
    await message.answer(f"✅ {plan} activated for {uid} for {days} day(s).")

@dp.message(Command("delprem"))
async def delprem(message:Message):
    if not await admin_check(message): return
    parts=message.text.split()
    if len(parts)!=2: await message.answer("Usage: /Delperm USER_ID"); return
    try: uid=int(parts[1])
    except ValueError: await message.answer("Invalid user ID."); return
    await db.delete_subscription(uid); await message.answer(f"Premium removed for {uid}.")

@dp.message(Command("listperm"))
async def listperm(message:Message):
    if not await admin_check(message): return
    rows=await db.list_subscriptions()
    if not rows: await message.answer("No premium subscriptions recorded."); return
    out="\n".join(f"{r['telegram_id']} — {r['plan']} — expires {r['expires_at']}" for r in rows)
    await send_text(message,"💎 ACTIVE PREMIUM\n\n"+out)

@dp.message(Command("payments"))
async def pending_payments(message:Message):
    if not await admin_check(message): return
    rows=await db.list_pending_payments()
    if not rows:
        await message.answer("There are no pending payment proofs."); return
    text="\n".join(f"Ref {r['id']} — user {r['telegram_id']} — {r['plan']} — {r['created_at']}" for r in rows)
    await send_text(message,"💳 PENDING PAYMENTS\n\n"+text)

@dp.message(Command("setbank"))
async def setbank(message:Message):
    if not await admin_check(message): return
    parts=message.text.partition(" ")[2].split("|")
    if len(parts)!=3 or not all(x.strip() for x in parts): await message.answer("Usage: /Setbank Bank Name | Account Name | Account Number"); return
    await db.set_setting("bank_name",parts[0].strip()); await db.set_setting("bank_account_name",parts[1].strip()); await db.set_setting("bank_account_number",parts[2].strip())
    await message.answer("✅ Bank details updated. New payment requests will use these details.")

@dp.message(Command("bank"))
async def bank(message:Message):
    if not await admin_check(message): return
    await message.answer(f"Bank: {await db.get_setting('bank_name','Not set')}\nAccount name: {await db.get_setting('bank_account_name','Not set')}\nAccount number: {await db.get_setting('bank_account_number','Not set')}")

@dp.message(Command("setforcejoin"))
async def setforcejoin(message:Message, bot:Bot):
    if not await admin_check(message): return
    raw = message.text.partition(" ")[2].strip()
    if not raw or len(raw.split()) != 1 or not raw.startswith("@"):
        await message.answer("Usage: /Setforcejoin @channel\n\nUse the public username of the channel or group. The bot will fetch its title and join link automatically.")
        return

    try:
        chat = await bot.get_chat(raw)
        chat_id = str(chat.id)
        title = chat.title or raw.lstrip("@")

        # Membership checks require the bot to be an administrator in the target chat.
        bot_member = await bot.get_chat_member(chat.id, bot.id)
        if bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR):
            await message.answer("❌ I found the chat, but I'm not an administrator there. Add me as an administrator, then try again.")
            return

        # Public chats have a stable t.me username link. For private chats,
        # ask Telegram for an invite link the bot is permitted to create.
        if getattr(chat, "username", None):
            invite_url = f"https://t.me/{chat.username}"
        else:
            try:
                invite_url = await bot.export_chat_invite_link(chat.id)
            except Exception:
                await message.answer("❌ I found the chat, but Telegram wouldn't let me create an invite link. Give me permission to invite users, or use a public @username.")
                return

        await db.add_force_join(chat_id, title, invite_url)
        await message.answer(
            f"✅ Force-join requirement added.\n\n"
            f"Chat: {title}\n"
            f"Username: {raw}\n\n"
            "Users must join this chat before using the bot."
        )
    except Exception as exc:
        logger.warning("Could not configure force-join for %s: %s", raw, exc)
        await message.answer(
            "❌ I couldn't access that channel or group. Check the @username, "
            "make sure I'm already an administrator there, and try again."
        )

@dp.message(Command("delforcejoin"))
async def delforcejoin(message:Message):
    if not await admin_check(message): return
    chat=message.text.partition(" ")[2].strip()
    if not chat: await message.answer("Usage: /Delforcejoin @channel_or_group"); return
    await db.remove_force_join(chat); await message.answer("Force-join requirement removed.")

@dp.message(Command("listforcejoin"))
async def listforcejoin(message:Message):
    if not await admin_check(message): return
    items=await db.list_force_join()
    await message.answer("\n".join(f"{x['chat_id']} — {x['title']} — {x['invite_url']}" for x in items) if items else "No force-join requirements set.")

@dp.message(Command("addadmin"))
async def addadmin(message:Message,bot:Bot):
    if message.from_user.id!=OWNER_ID: await message.answer("Only the owner can add admins."); return
    try:
        uid=int(message.text.split()[1]); await db.add_admin(uid)
        await configure_bot_commands(bot)
        await message.answer(f"Admin added: {uid}. Their admin command menu is now available.")
    except (IndexError,ValueError): await message.answer("Usage: /Addadmin USER_ID")

@dp.message(Command("deladmin"))
async def deladmin(message:Message,bot:Bot):
    if message.from_user.id!=OWNER_ID: await message.answer("Only the owner can remove admins."); return
    try:
        uid=int(message.text.split()[1]); await db.remove_admin(uid)
        await bot.set_my_commands([BotCommand(command="start", description="Open OMNIMIND AI"), BotCommand(command="clear", description="Clear AI conversation")], scope=BotCommandScopeChat(chat_id=uid))
        await message.answer(f"Admin removed: {uid}. Their admin command menu has been removed.")
    except (IndexError,ValueError): await message.answer("Usage: /Deladmin USER_ID")

@dp.message(Command("reply"))
async def reply_user(message:Message,bot:Bot):
    if not await admin_check(message): return
    parts=message.text.split(maxsplit=2)
    if len(parts)<3: await message.answer("Usage: /Reply USER_ID your message"); return
    try: await bot.send_message(int(parts[1]),parts[2]); await message.answer("✅ Reply sent.")
    except Exception as e: await message.answer("Could not send reply: "+str(e)[:200])

@dp.message(F.photo | F.document)
async def payment_proof(message:Message,bot:Bot):
    caption=message.caption or ""
    if not caption.upper().startswith("PAYMENT "):
        return
    try:
        payment_id=int(caption.split()[1])
    except (IndexError,ValueError):
        await message.answer("Invalid payment reference. Please use the PAYMENT number shown in your payment instructions.")
        return
    payment=await db.get_payment(payment_id)
    if not payment or int(payment["telegram_id"]) != message.from_user.id:
        await message.answer("I couldn't match that payment reference to your account. Please open Premium Membership and use your latest payment reference.")
        return
    if payment["status"] != "pending":
        await message.answer("This payment reference has already been reviewed. If you need help, contact support.")
        return
    if not OWNER_ID:
        await message.answer("Payment review is temporarily unavailable. Please contact support.")
        return
    try:
        await bot.forward_message(OWNER_ID,message.chat.id,message.message_id)
        await bot.send_message(
            OWNER_ID,
            f"💳 PAYMENT PROOF — PENDING REVIEW\nReference: {payment_id}\nUser: {message.from_user.id}\nRequested plan: {payment['plan']}\n\nCheck your bank account before approving. Choose the plan and activation duration below.",
            reply_markup=payment_review_keyboard(payment_id)
        )
        await message.answer("✅ Your payment proof has been sent for manual review. Your subscription will only activate after an admin confirms the money has arrived in the bank account.")
    except Exception:
        logger.exception("Payment proof forwarding failed")
        await message.answer("I couldn't forward the proof. Please contact support.")

@dp.callback_query(F.data.startswith("payapprove:"))
async def approve_payment(call:CallbackQuery):
    if not await is_admin(call.from_user.id):
        await call.answer("Admin only.",show_alert=True); return
    try:
        _,raw_id,plan,raw_days=call.data.split(":")
        payment_id=int(raw_id); days=int(raw_days); plan=plan.upper()
        if plan not in ("PRO","ULTIMATE") or not 1 <= days <= 3650: raise ValueError
    except ValueError:
        await call.answer("Invalid approval request.",show_alert=True); return
    payment=await db.get_payment(payment_id)
    if not payment or payment["status"] != "pending":
        await call.answer("This payment has already been reviewed.",show_alert=True); return
    # A reviewer may grant either plan, but the bank transfer must be confirmed first.
    changed=await db.set_payment_status(payment_id,"approved",call.from_user.id,plan)
    if not changed:
        await call.answer("This payment has already been reviewed.",show_alert=True); return
    uid=int(payment["telegram_id"])
    await db.set_subscription(uid,plan,days,call.from_user.id)
    try:
        await call.bot.send_message(uid,f"🎉 Your {plan} membership has been activated for {days} days. Enjoy OMNIMIND AI!")
    except Exception:
        logger.warning("Could not notify user %s after premium approval",uid)
    await call.message.edit_reply_markup(reply_markup=None)
    await call.message.answer(f"✅ Payment {payment_id} approved. {plan} activated for user {uid} for {days} days.")
    await call.answer("Subscription activated")

@dp.callback_query(F.data.startswith("payreject:"))
async def reject_payment(call:CallbackQuery):
    if not await is_admin(call.from_user.id):
        await call.answer("Admin only.",show_alert=True); return
    try: payment_id=int(call.data.split(":")[1])
    except (IndexError,ValueError): await call.answer("Invalid payment reference.",show_alert=True); return
    payment=await db.get_payment(payment_id)
    if not payment or payment["status"] != "pending":
        await call.answer("This payment has already been reviewed.",show_alert=True); return
    changed=await db.set_payment_status(payment_id,"rejected",call.from_user.id)
    if not changed:
        await call.answer("This payment has already been reviewed.",show_alert=True); return
    try: await call.bot.send_message(int(payment["telegram_id"]),"❌ Your payment proof was not approved. Please contact support if you believe this is a mistake.")
    except Exception: pass
    await call.message.edit_reply_markup(reply_markup=None)
    await call.message.answer(f"Payment {payment_id} rejected. No premium access was activated.")
    await call.answer("Payment rejected")

@dp.message(F.text)
async def user_text(message:Message,bot:Bot):
    uid=message.from_user.id
    if not await force_join_ok(bot,uid): await force_join_prompt(message,bot); return
    active=await db.get_active_tool(uid)
    if active=="support":
        if OWNER_ID:
            try:
                await bot.send_message(OWNER_ID,f"🆘 SUPPORT MESSAGE\nFrom: {message.from_user.full_name}\nUser ID: {uid}\nUsername: @{message.from_user.username or 'none'}\n\n{message.text}")
                await message.answer("✅ Your message has been delivered to support.")
            except Exception: await message.answer("Support delivery failed. Please try again later.")
        else: await message.answer("Support is temporarily unavailable.")
        return
    if active not in FEATURES: return
    ok,reason=await access_status(uid,active,bot)
    if not ok:
        if reason=="paid": await message.answer("🔒 This feature requires Pro or Ultimate. Open Premium Membership from /start.")
        elif reason=="limit": await message.answer("⏳ You've reached today's limit. Upgrade your plan for more usage.")
        else: await force_join_prompt(message,bot)
        return
    if len(message.text)>8000: await message.answer("Please keep your request under 8,000 characters."); return
    history=await db.get_chat_history(uid,10) if active=="assistant" else []
    history.append({"role":"user","content":message.text})
    system=BASE_SYSTEM+"\n\nCurrent tool: "+FEATURES[active]+".\n"+TOOL_PROMPTS[active]
    await bot.send_chat_action(message.chat.id,ChatAction.TYPING)
    try:
        answer,provider=await generate_ai(history,system)
        if active == "cv":
            pdf_bytes = build_cv_pdf(answer)
            document = BufferedInputFile(pdf_bytes, filename=f"OMNIMIND_CV_{uid}.pdf")
            await message.answer("✅ Your CV is ready. Download the PDF below. Please review all details before using it.")
            await message.answer_document(document, caption="📄 Your downloadable CV — created with OMNIMIND AI")
        else:
            await send_text(message,answer)
        if active=="assistant":
            await db.add_chat_message(uid,"user",message.text); await db.add_chat_message(uid,"assistant",answer)
        if not await is_admin(uid): await db.increment_usage(uid,active)
        logger.info("%s response via %s for %s",active,provider,uid)
    except Exception as exc:
        logger.exception("Tool request failed"); await message.answer("⚠️ OMNIMIND AI couldn't complete that request right now. Please try again shortly.")

async def health(request): return web.Response(text="OMNIMIND AI is running.")
async def start_health_server():
    app=web.Application(); app.router.add_get("/",health); app.router.add_get("/health",health)
    runner=web.AppRunner(app); await runner.setup(); await web.TCPSite(runner,"0.0.0.0",PORT).start()

async def main():
    if not BOT_TOKEN: raise RuntimeError("BOT_TOKEN environment variable is missing.")
    if not OWNER_ID: raise RuntimeError("OWNER_ID environment variable is missing. Set it to your Telegram numeric ID.")
    await db.init_db(); bot=Bot(BOT_TOKEN)
    await configure_bot_commands(bot)
    await start_health_server()
    logger.info("OMNIMIND AI polling started")
    await dp.start_polling(bot)

if __name__=="__main__": asyncio.run(main())
                       
