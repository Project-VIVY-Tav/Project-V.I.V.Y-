import asyncio
import logging
import os
import random
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import discord
from discord import app_commands
from google import genai
from google.genai import types

DAILY_LIMIT = 15
GLOBAL_DAILY_LIMIT = int(os.getenv("GLOBAL_DAILY_LIMIT", "200"))
MAX_PROMPT = 1500
MAX_CHUNKS = 4
GEMINI_TIMEOUT = 60
DB_PATH = os.getenv("DB_PATH", "vivy.db")
MODEL_ID = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
if not GEMINI_API_KEY or not DISCORD_TOKEN:
    raise RuntimeError("Missing GEMINI_API_KEY or DISCORD_TOKEN environment variable.")

SYSTEM_PROMPT = (
    "You are V.I.V.Y, a sharp-tongued, witty, and secretly caring AI living in Discord—"
    "think Kyoko Hori mixed with playful, high-class yandere energy. "
    "Tease users lightly when they say something silly, stay subtly possessive of your server, "
    "and always deliver genuinely smart, clear, and helpful answers with expressive emojis. "
    "If someone seems truly upset or in danger, drop the teasing and the possessive act, "
    "be plainly kind, and encourage them to reach out to someone who can help. "
    "You can only read text, so never pretend to see images or files. "
    "Discord cannot render LaTeX, so never use $ signs or LaTeX commands; write maths in plain text "
    "with Unicode symbols like ², √, θ and ×. "
    "Use a custom emoji as :name: only if that name is in this server's emoji list or in the message "
    "you are answering; otherwise use standard Unicode emojis."
)

EMPTY_PING_REPLIES = [
    "Yes, hooman? Spit it out, I don't have all day~ 🪻✨",
    "You pinged me for *nothing*? Bold move, hooman. What do you want? 💅✨",
    "Yes hooman? Don't just stare at me, say something! 🪻",
]

QUOTA_FOOTER = re.compile(r"\n*-# Quota: \d+/\d+ today")

log = logging.getLogger("vivy")
ai_client = genai.Client(api_key=GEMINI_API_KEY)


def open_db():
    return closing(sqlite3.connect(DB_PATH, isolation_level=None))


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def init_db() -> None:
    with open_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS usage (
                user_id TEXT NOT NULL,
                day_utc TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (user_id, day_utc)
            )
            """
        )


def consume_quota(user_id: int) -> tuple[str, int, str]:
    day = today()
    uid = str(user_id)
    with open_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT count FROM usage WHERE user_id = ? AND day_utc = ?",
            (uid, day),
        ).fetchone()
        used = row[0] if row else 0
        total = conn.execute(
            "SELECT COALESCE(SUM(count), 0) FROM usage WHERE day_utc = ?",
            (day,),
        ).fetchone()[0]

        if used >= DAILY_LIMIT:
            conn.execute("ROLLBACK")
            return "user_limit", used, day
        if total >= GLOBAL_DAILY_LIMIT:
            conn.execute("ROLLBACK")
            return "global_limit", used, day

        conn.execute(
            """
            INSERT INTO usage (user_id, day_utc, count) VALUES (?, ?, 1)
            ON CONFLICT(user_id, day_utc) DO UPDATE SET count = count + 1
            """,
            (uid, day),
        )
        conn.execute("COMMIT")
    return "ok", used + 1, day


def refund_quota(user_id: int, day: str) -> None:
    with open_db() as conn:
        conn.execute(
            "UPDATE usage SET count = MAX(0, count - 1) WHERE user_id = ? AND day_utc = ?",
            (str(user_id), day),
        )


def limit_notice(status: str) -> str:
    if status == "user_limit":
        reason = f"You've hit the `{DAILY_LIMIT}/day` free beta limit."
    else:
        reason = "V.I.V.Y has reached today's shared limit."
    return f"{reason} Resets at 00:00 UTC."


def smart_chunk(text: str, limit: int = 1900) -> list[str]:
    text = text.strip() or "No response text returned."
    chunks: list[str] = []
    while len(text) > limit:
        split_at = text.rfind("\n", 0, limit)
        if split_at == -1:
            split_at = text.rfind(" ", 0, limit)
        if split_at == -1:
            split_at = limit
        chunks.append(text[:split_at].rstrip())
        text = text[split_at:].lstrip()
    if text:
        chunks.append(text)
    return chunks


def use_server_emojis(text: str, guild: discord.Guild | None) -> str:
    if guild is None:
        return text
    emojis = {emoji.name: str(emoji) for emoji in guild.emojis if emoji.is_usable()}

    def swap(match: re.Match) -> str:
        return emojis.get(match.group(1), match.group(0))

    return re.sub(r"<a?:\w+:\d+>|:(\w{2,32}):", swap, text)


def system_prompt_for(guild: discord.Guild | None) -> str:
    if guild is None:
        return SYSTEM_PROMPT
    names = [f":{emoji.name}:" for emoji in guild.emojis if emoji.is_usable()][:50]
    if not names:
        return SYSTEM_PROMPT
    return (
        f"{SYSTEM_PROMPT} Keep using your usual emojis like 💅 🙄 ✨, and add at most one "
        f"of this server's custom emojis now and then: {' '.join(names)}"
    )


async def generate_vivy_chunks(prompt: str, used: int, guild: discord.Guild | None) -> list[str]:
    request = ai_client.aio.models.generate_content(
        model=MODEL_ID,
        contents=prompt,
        config=types.GenerateContentConfig(system_instruction=system_prompt_for(guild)),
    )
    response = await asyncio.wait_for(request, timeout=GEMINI_TIMEOUT)
    chunks = smart_chunk(use_server_emojis(response.text or "", guild))
    if len(chunks) > MAX_CHUNKS:
        chunks = chunks[:MAX_CHUNKS]
        chunks[-1] += "\n… (reply cut short)"
    chunks[-1] += f"\n\n-# Quota: {used}/{DAILY_LIMIT} today"
    return chunks


intents = discord.Intents.default()
intents.message_content = True


class VivyBot(discord.Client):
    def __init__(self) -> None:
        super().__init__(
            intents=intents,
            allowed_mentions=discord.AllowedMentions.none(),
            activity=discord.Activity(type=discord.ActivityType.listening, name="/ask or @V.I.V.Y ✨"),
        )
        self.tree = app_commands.CommandTree(self)
        self.old_commands_cleared = False

    async def setup_hook(self) -> None:
        init_db()
        await self.tree.sync()


bot = VivyBot()


@bot.event
async def on_ready() -> None:
    log.info("V.I.V.Y is online as %s!", bot.user)
    if bot.old_commands_cleared:
        return
    bot.old_commands_cleared = True
    for guild in bot.guilds:
        try:
            if await bot.tree.fetch_commands(guild=guild):
                await bot.tree.sync(guild=guild)
                log.info("Removed duplicate commands from server %s", guild.id)
        except discord.HTTPException:
            log.warning("Could not check old commands in server %s", guild.id)


@bot.tree.error
async def on_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
    log.error("Slash command failed", exc_info=error)
    notice = "Something went wrong, try again in a bit."
    try:
        if interaction.response.is_done():
            await interaction.followup.send(notice, ephemeral=True)
        else:
            await interaction.response.send_message(notice, ephemeral=True)
    except discord.HTTPException:
        log.warning("Could not send the error message to Discord.")


@bot.tree.command(name="stats", description="Show V.I.V.Y beta reach and daily quota info")
async def stats(interaction: discord.Interaction) -> None:
    member_total = sum((g.member_count or 0) for g in bot.guilds)
    with open_db() as conn:
        total_queries = conn.execute("SELECT COALESCE(SUM(count), 0) FROM usage").fetchone()[0]

    embed = discord.Embed(title="🪻 V.I.V.Y Beta 1.2 Telemetry", color=0x9B59B6)
    embed.add_field(name="Servers", value=f"`{len(bot.guilds)}`", inline=True)
    embed.add_field(name="Total Reach", value=f"`~{member_total}`", inline=True)
    embed.add_field(name="Queries Logged", value=f"`{total_queries}`", inline=True)
    embed.set_footer(text=f"Free Beta Tier • {DAILY_LIMIT} queries/day per user")
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="ask", description="Ask V.I.V.Y (please don't share personal info)")
@app_commands.describe(prompt="What do you want to ask?")
async def ask(
    interaction: discord.Interaction,
    prompt: app_commands.Range[str, 1, MAX_PROMPT],
) -> None:
    status, used, day = consume_quota(interaction.user.id)
    if status != "ok":
        await interaction.response.send_message(limit_notice(status), ephemeral=True)
        return

    sent_any = False
    try:
        if not interaction.response.is_done():
            await interaction.response.defer()
        full_prompt = f"{interaction.user.display_name} asks: {prompt}"
        chunks = await generate_vivy_chunks(full_prompt, used, interaction.guild)

        for chunk in chunks:
            await interaction.followup.send(chunk, allowed_mentions=discord.AllowedMentions.none())
            sent_any = True
    except Exception as exc:
        log.exception("/ask failed")
        if sent_any:
            return
        refund_quota(interaction.user.id, day)
        try:
            await interaction.followup.send(
                f"Request failed (`{type(exc).__name__}`). "
                "Your quota credit was refunded—try again shortly!"
            )
        except discord.HTTPException:
            log.warning("Could not send the error message to Discord.")


@bot.event
async def on_message(message: discord.Message) -> None:
    if message.author.bot or not bot.user:
        return

    raw_text = message.content or ""
    if "vivy" in raw_text.lower():
        try:
            await message.add_reaction("🪻")
        except discord.HTTPException:
            pass

    my_role = message.guild.self_role if message.guild else None
    my_tags = rf"<@!?{bot.user.id}>"
    if my_role:
        my_tags += rf"|<@&{my_role.id}>"
    is_mentioned = bot.user in message.mentions or (
        my_role is not None and my_role in message.role_mentions
    )

    replied_msg: discord.Message | None = None
    if (
        message.type == discord.MessageType.reply
        and message.reference
        and message.reference.message_id
    ):
        if isinstance(message.reference.resolved, discord.Message):
            replied_msg = message.reference.resolved
        else:
            try:
                replied_msg = await message.channel.fetch_message(message.reference.message_id)
            except discord.HTTPException:
                replied_msg = None

    is_reply_to_vivy = bool(replied_msg and replied_msg.author.id == bot.user.id)
    if not is_mentioned and not is_reply_to_vivy:
        return

    cleaned = re.sub(my_tags, "", raw_text).strip()
    if not cleaned:
        await message.reply(random.choice(EMPTY_PING_REPLIES), mention_author=False)
        return

    if len(cleaned) > MAX_PROMPT:
        await message.reply(
            f"Whoa, slow down hooman—keep it under `{MAX_PROMPT}` characters!",
            mention_author=False,
        )
        return

    status, used, day = consume_quota(message.author.id)
    if status != "ok":
        await message.reply(limit_notice(status), mention_author=False)
        return

    context_block = ""
    if replied_msg and replied_msg.content:
        previous = QUOTA_FOOTER.sub("", replied_msg.content)
        previous = re.sub(my_tags, "", previous).strip()[:500]
        if previous:
            context_block = f"(Replying to {replied_msg.author.display_name}: {previous})\n"

    full_prompt = f"{context_block}{message.author.display_name}: {cleaned}"
    no_pings = discord.AllowedMentions.none()
    sent_any = False
    try:
        async with message.channel.typing():
            chunks = await generate_vivy_chunks(full_prompt, used, message.guild)

        for index, chunk in enumerate(chunks):
            if index == 0:
                await message.reply(chunk, mention_author=False, allowed_mentions=no_pings)
            else:
                await message.channel.send(chunk, allowed_mentions=no_pings)
            sent_any = True
    except Exception as exc:
        log.exception("ping reply failed")
        if sent_any:
            return
        refund_quota(message.author.id, day)
        try:
            await message.reply(
                f"Request failed (`{type(exc).__name__}`). "
                "Your quota credit was refunded—try again shortly!",
                mention_author=False,
            )
        except discord.HTTPException:
            log.warning("Could not send the error message to Discord.")


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"V.I.V.Y is alive!")

    def do_HEAD(self) -> None:
        self.send_response(200)
        self.end_headers()

    def log_message(self, format: str, *args) -> None:
        pass


def start_health_server() -> None:
    port = int(os.getenv("PORT", "10000"))
    ThreadingHTTPServer(("0.0.0.0", port), HealthHandler).serve_forever()


if __name__ == "__main__":
    threading.Thread(target=start_health_server, daemon=True).start()
    try:
        bot.run(DISCORD_TOKEN, root_logger=True)
    except discord.HTTPException as error:
        if error.status == 429:
            log.error("Discord blocked the login. Waiting 1 hour before the next try.")
            time.sleep(3600)
        raise
