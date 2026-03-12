import os
import sqlite3
import discord
from discord import app_commands
from discord.ext import commands
from openai import OpenAI
from datetime import datetime

# ── Credenciales ──────────────────────────────────────────────────────────────
TOKEN  = os.environ['DISCORD_TOKEN']
AI_KEY = os.environ['OPENROUTER_API_KEY']

# ── Cliente OpenRouter ────────────────────────────────────────────────────────
ai_client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=AI_KEY,
)

# ── Modelos disponibles ───────────────────────────────────────────────────────
MODELOS = {
    "gemini":   ("google/gemini-2.0-flash-exp:free",              "GEMINI-2.0-FLASH"),
    "llama":    ("meta-llama/llama-3.3-70b-instruct:free",        "LLAMA-3.3-70B"),
    "deepseek": ("deepseek/deepseek-chat:free",                   "DEEPSEEK-CHAT"),
    "mistral":  ("mistralai/mistral-small-3.1-24b-instruct:free", "MISTRAL-3.1-24B"),
}

SYSTEM_PROMPT = (
    "Eres Artemis Guard, una IA de seguridad avanzada. "
    "Tu tono es serio, eficiente y con autoridad. "
    "Respondes con precisión y sin rodeos."
)

# Lista negra local (IDs de usuarios raiders/estafadores conocidos)
LISTA_NEGRA: set[int] = set()

# ── Base de datos ─────────────────────────────────────────────────────────────
DB_PATH = "artemis.db"

def init_db():
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS sanciones (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            id_usuario  INTEGER NOT NULL,
            tipo        TEXT NOT NULL,
            motivo      TEXT NOT NULL,
            moderador   INTEGER NOT NULL,
            fecha       TEXT NOT NULL
        )
    """)
    con.commit()
    con.close()

def registrar_sancion(id_usuario: int, tipo: str, motivo: str, moderador: int):
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute(
        "INSERT INTO sanciones (id_usuario, tipo, motivo, moderador, fecha) VALUES (?, ?, ?, ?, ?)",
        (id_usuario, tipo, motivo, moderador, datetime.utcnow().isoformat())
    )
    con.commit()
    con.close()

def obtener_sanciones(id_usuario: int) -> list:
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("SELECT tipo, motivo, fecha FROM sanciones WHERE id_usuario = ?", (id_usuario,))
    rows = cur.fetchall()
    con.close()
    return rows

# ── Bot ───────────────────────────────────────────────────────────────────────
intents = discord.Intents.default()
intents.message_content = True
intents.members         = True
intents.guilds          = True

bot = commands.Bot(command_prefix="!", intents=intents)

# ── Utilidades de canal ───────────────────────────────────────────────────────
def get_channel_by_name(guild: discord.Guild, name: str) -> discord.TextChannel | None:
    return discord.utils.get(guild.text_channels, name=name)

# ── on_ready ──────────────────────────────────────────────────────────────────
@bot.event
async def on_ready():
    init_db()
    await bot.tree.sync()
    await bot.change_presence(
        activity=discord.Activity(type=discord.ActivityType.watching, name="el Reino Digital")
    )
    print("⚔️  Artemis Guard conectada. El sistema es la ley.")
    print(f"Slash commands sincronizados | Guilds: {len(bot.guilds)}")

# ── /setup ────────────────────────────────────────────────────────────────────
@bot.tree.command(name="setup", description="Crea los canales esenciales de Artemis Guard")
@app_commands.checks.has_permissions(administrator=True)
async def setup(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild
    created = []

    canales_publicos = ["bienvenida", "salidas", "logs-artemis"]
    for nombre in canales_publicos:
        if not get_channel_by_name(guild, nombre):
            await guild.create_text_channel(nombre)
            created.append(nombre)

    if not get_channel_by_name(guild, "staff-seguridad"):
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me:           discord.PermissionOverwrite(view_channel=True, send_messages=True),
        }
        for role in guild.roles:
            if role.permissions.manage_guild:
                overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)

        await guild.create_text_channel("staff-seguridad", overwrites=overwrites)
        created.append("staff-seguridad (privado)")

    if created:
        resultado = "**Canales creados:**\n" + "\n".join(f"• `#{c}`" for c in created)
    else:
        resultado = "Todos los canales ya existían. No se realizaron cambios."

    embed = discord.Embed(
        title="⚔️ Setup Artemis Guard completado",
        description=resultado,
        color=0x2f3136
    )
    embed.set_footer(text="Sistema operativo.")
    await interaction.followup.send(embed=embed, ephemeral=True)

# ── Eventos de miembros ───────────────────────────────────────────────────────
@bot.event
async def on_member_join(member: discord.Member):
    guild = member.guild

    # Auto-mod: verificar lista negra
    if member.id in LISTA_NEGRA:
        try:
            await member.ban(reason="[Artemis Guard] Usuario en lista negra de raiders/estafadores.")
            canal_logs = get_channel_by_name(guild, "logs-artemis")
            if canal_logs:
                embed = discord.Embed(
                    title="🚫 BAN AUTOMÁTICO — Lista Negra",
                    description=f"{member.mention} (`{member.id}`) fue baneado al intentar unirse.",
                    color=0xff0000,
                    timestamp=datetime.utcnow()
                )
                await canal_logs.send(embed=embed)
        except discord.Forbidden:
            pass
        return

    # Alertas de riesgo: verificar sanciones en BD
    sanciones = obtener_sanciones(member.id)
    canal_staff = get_channel_by_name(guild, "staff-seguridad")
    if sanciones and canal_staff:
        lista = "\n".join(f"• **{s[0]}** — {s[1]} _(_{s[2][:10]}_)_" for s in sanciones)
        embed = discord.Embed(
            title="⚠️ ALERTA DE RIESGO — Integrante con sanciones",
            description=(
                f"{member.mention} (`{member.id}`) acaba de unirse y tiene "
                f"**{len(sanciones)} sanción(es)** registrada(s):\n\n{lista}"
            ),
            color=0xff8c00,
            timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        await canal_staff.send(embed=embed)

    # Mensaje de bienvenida
    canal_bienvenida = get_channel_by_name(guild, "bienvenida")
    if canal_bienvenida:
        embed = discord.Embed(
            title="Acceso concedido",
            description=(
                f"**{member.mention}** ha ingresado al sistema.\n"
                f"Bienvenido a **{guild.name}**. Acata las normas. El orden garantiza la seguridad."
            ),
            color=0x00aaff,
            timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.set_footer(text=f"Integrante #{guild.member_count}")
        await canal_bienvenida.send(embed=embed)

@bot.event
async def on_member_remove(member: discord.Member):
    canal_salidas = get_channel_by_name(member.guild, "salidas")
    if canal_salidas:
        embed = discord.Embed(
            title="Acceso revocado",
            description=f"**{member.name}** (`{member.id}`) ha abandonado el servidor.",
            color=0x808080,
            timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        await canal_salidas.send(embed=embed)

# ── Sistema de logs ───────────────────────────────────────────────────────────
@bot.event
async def on_message_delete(message: discord.Message):
    if message.author.bot:
        return
    canal_logs = get_channel_by_name(message.guild, "logs-artemis")
    if not canal_logs:
        return
    embed = discord.Embed(
        title="🗑️ Mensaje eliminado",
        color=0xff4444,
        timestamp=datetime.utcnow()
    )
    embed.add_field(name="Autor", value=f"{message.author.mention} (`{message.author.id}`)", inline=True)
    embed.add_field(name="Canal", value=message.channel.mention, inline=True)
    embed.add_field(name="Contenido", value=message.content[:1024] or "_vacío_", inline=False)
    await canal_logs.send(embed=embed)

@bot.event
async def on_message_edit(before: discord.Message, after: discord.Message):
    if before.author.bot or before.content == after.content:
        return
    canal_logs = get_channel_by_name(before.guild, "logs-artemis")
    if not canal_logs:
        return
    embed = discord.Embed(
        title="✏️ Mensaje editado",
        color=0xffaa00,
        timestamp=datetime.utcnow()
    )
    embed.add_field(name="Autor", value=f"{before.author.mention} (`{before.author.id}`)", inline=True)
    embed.add_field(name="Canal", value=before.channel.mention, inline=True)
    embed.add_field(name="Antes", value=before.content[:512] or "_vacío_", inline=False)
    embed.add_field(name="Después", value=after.content[:512] or "_vacío_", inline=False)
    await canal_logs.send(embed=embed)

# ── Función genérica de consulta IA ──────────────────────────────────────────
async def consultar_ia(interaction: discord.Interaction, clave: str, pregunta: str):
    modelo_id, nombre = MODELOS[clave]
    await interaction.response.defer()
    try:
        response = ai_client.chat.completions.create(
            model=modelo_id,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": pregunta}
            ]
        )
        respuesta = response.choices[0].message.content
        embed = discord.Embed(
            description=respuesta,
            color=0x2f3136
        )
        embed.set_author(name=f"⚔️ Artemis Guard — Núcleo {nombre}")
        embed.set_footer(text=f"Consulta: {pregunta[:80]}{'…' if len(pregunta) > 80 else ''}")
        await interaction.followup.send(embed=embed)
    except Exception as e:
        await interaction.followup.send(
            f"**[ ERROR — Núcleo {nombre} ]**\nFallo en la conexión: `{e}`"
        )

# ── Slash commands de IA ──────────────────────────────────────────────────────
@bot.tree.command(name="gemini", description="Consulta al núcleo Gemini 2.0 Flash")
@app_commands.describe(pregunta="Tu consulta para Artemis Guard")
async def slash_gemini(interaction: discord.Interaction, pregunta: str):
    await consultar_ia(interaction, "gemini", pregunta)

@bot.tree.command(name="llama", description="Consulta al núcleo Llama 3.3 70B")
@app_commands.describe(pregunta="Tu consulta para Artemis Guard")
async def slash_llama(interaction: discord.Interaction, pregunta: str):
    await consultar_ia(interaction, "llama", pregunta)

@bot.tree.command(name="deepseek", description="Consulta al núcleo DeepSeek Chat")
@app_commands.describe(pregunta="Tu consulta para Artemis Guard")
async def slash_deepseek(interaction: discord.Interaction, pregunta: str):
    await consultar_ia(interaction, "deepseek", pregunta)

@bot.tree.command(name="mistral", description="Consulta al núcleo Mistral Small 3.1 24B")
@app_commands.describe(pregunta="Tu consulta para Artemis Guard")
async def slash_mistral(interaction: discord.Interaction, pregunta: str):
    await consultar_ia(interaction, "mistral", pregunta)

# ── Arranque ──────────────────────────────────────────────────────────────────
bot.run(TOKEN)
