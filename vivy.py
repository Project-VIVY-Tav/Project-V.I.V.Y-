import logging
import os
import sqlite3
import threading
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
DB_PATH = os.getenv("DB_PATH", "vivy.db")
MODEL_ID = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
TEST_GUILD_ID = os.getenv("TEST_GUILD_ID")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
if not GEMINI_API_KEY or not DISCORD_TOKEN:
    raise RuntimeError("Missing GEMINI_API_KEY or DISCORD_TOKEN environment variable.")

SYSTEM_PROMPT = (
    "You are V.I.V.Y, an expressive, warm, and witty AI assistant living in Discord. "
    "Keep answers clear, concise, and helpful, using expressive emojis naturally."
)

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

intents = discord.Intents.default()
intents.message_content = True

class VivyBot(discord.Client):
    def __init__(self) -> None:
        super().__init__(
            intents=intents,
            activity=discord.Activity(type=discord.ActivityType.listening, name="/ask ✨"),
        )
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self) -> None:
        init_db()
        if TEST_GUILD_ID:
            guild = discord.Object(id=int(TEST_GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()

bot = VivyBot()

@bot.event
async def on_ready() -> None:
    print(f"V.I.V.Y is online as {bot.user}!")

@bot.tree.command(name="stats", description="Show V.I.V.Y beta reach and daily quota info")
async def stats(interaction: discord.Interaction) -> None:
    member_total = sum((g.member_count or 0) for g in bot.guilds)
    with open_db() as conn:
        total_queries = conn.execute("SELECT COALESCE(SUM(count), 0) FROM usage").fetchone()[0]

    embed = discord.Embed(title="🪻 V.I.V.Y Beta Telemetry", color=0x9B59B6)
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
        if status == "user_limit":
            notice = f"You've hit the `{DAILY_LIMIT}/day` free beta limit."
        else:
            notice = "V.I.V.Y has reached today's shared limit."
        await interaction.response.send_message(f"{notice} Resets at 00:00 UTC.", ephemeral=True)
        return

    sent_any = False
    try:
        if not interaction.response.is_done():
            await interaction.response.defer()
        response = await ai_client.aio.models.generate_content(
            model=MODEL_ID,
            contents=prompt,
            config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT),
        )

        chunks = smart_chunk(response.text or "")
        if len(chunks) > MAX_CHUNKS:
            chunks = chunks[:MAX_CHUNKS]
            chunks[-1] += "\n… (reply cut short)"
        chunks[-1] += f"\n\n-# Quota: {used}/{DAILY_LIMIT} today"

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
    if message.author.bot:
        return
    if "vivy" in (message.content or "").lower():
        try:
            await message.add_reaction("🪻")
        except discord.HTTPException:
            pass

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
    bot.run(DISCORD_TOKEN, root_logger=True)
