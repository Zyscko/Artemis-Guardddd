import os
import sqlite3
import json
import asyncio
import discord
from discord import app_commands
from discord.ext import commands
from openai import OpenAI
from datetime import datetime

# ── Credenciales ──────────────────────────────────────────────────────────────
TOKEN  = os.environ['DISCORD_TOKEN']
AI_KEY = os.environ['OPENROUTER_API_KEY']

# ── Jerarquía de poder ────────────────────────────────────────────────────────
# Nivel 1 — Zyscko (Emmanuel): ID del creador supremo, acceso total en todo servidor
ZYSCKO_ID = 894969111011016714

def tiene_poder(interaction: discord.Interaction) -> bool:
    """
    Nivel 1: Zyscko (Emmanuel) — acceso en cualquier servidor.
    Nivel 2: Dueño del servidor actual.
    Nivel 3: Administrador o rol 'Co-Owner'.
    """
    user = interaction.user
    guild = interaction.guild
    if user.id == ZYSCKO_ID:
        return True
    if guild and user.id == guild.owner_id:
        return True
    if isinstance(user, discord.Member):
        if user.guild_permissions.administrator:
            return True
        if any(r.name == "Co-Owner" for r in user.roles):
            return True
    return False

ACCESO_DENEGADO = (
    "❌ **Acceso Denegado.**\n"
    "Este comando solo puede ser ejecutado por **Zyscko**, "
    "el **Dueño del Servidor** o un **Co-Owner** autorizado."
)

# ── Cliente OpenRouter ────────────────────────────────────────────────────────
ai_client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=AI_KEY,
)

# ── Modelos disponibles ───────────────────────────────────────────────────────
# Modelos primario y fallback para Gemini / configurar_total
GEMINI_MODELOS = [
    "google/gemini-2.0-flash-lite-001:free",
    "google/gemini-flash-1.5-8b:free",
]

MODELOS = {
    "gemini":   (GEMINI_MODELOS,                                  "GEMINI-2.0-FLASH-LITE"),
    "llama":    (["meta-llama/llama-3.3-70b-instruct:free"],      "LLAMA-3.3-70B"),
    "deepseek": (["deepseek/deepseek-chat:free"],                 "DEEPSEEK-CHAT"),
    "mistral":  (["mistralai/mistral-small-3.1-24b-instruct:free"], "MISTRAL-3.1-24B"),
}

SYSTEM_PROMPT = (
    "Eres Artemis Guard, una IA de seguridad avanzada. "
    "Tu tono es serio, eficiente y con autoridad. "
    "Respondes con precisión y sin rodeos."
)

LISTA_NEGRA: set[int] = set()

# ─────────────────────────────────────────────────────────────────────────────
# MOTOR DE DISEÑO VISUAL
# ─────────────────────────────────────────────────────────────────────────────

_SANS_UPPER_OFFSET = 0x1D5A0 - ord('A')   # 𝖠…𝖹
_SANS_DIGIT_OFFSET = 0x1D7E2 - ord('0')   # 𝟢…𝟫

def texto_sans(s: str) -> str:
    """Convierte texto a fuente Mathematical Sans-Serif (𝖠𝖡𝖢…)."""
    result = []
    for c in s.upper():
        if 'A' <= c <= 'Z':
            result.append(chr(ord(c) + _SANS_UPPER_OFFSET))
        elif '0' <= c <= '9':
            result.append(chr(ord(c) + _SANS_DIGIT_OFFSET))
        else:
            result.append(c)
    return ''.join(result)

# Mapa de emojis por palabra clave en el nombre del canal
_EMOJI_MAP = [
    (["regla", "rule", "ley"],                                  "📝"),
    (["bienvenid", "welcome", "entrada"],                       "👋"),
    (["anunci", "news", "notic", "aviso"],                      "📢"),
    (["log", "audit", "registro"],                              "🔐"),
    (["report", "denuncia"],                                    "📋"),
    (["admin", "staff", "mod"],                                 "🛡️"),
    (["chat", "general", "habla", "text"],                      "💬"),
    (["gaming", "game", "jueg", "play"],                        "🎮"),
    (["musica", "music", "song", "playlist"],                   "🎵"),
    (["voz", "voice", "sala", "room"],                          "🔊"),
    (["duo", "dúo", "duo"],                                     "👥"),
    (["trio", "trío"],                                          "👥"),
    (["squad", "grupo", "team"],                                "👥"),
    (["trade", "trading", "invers", "bolsa", "mercado"],        "📈"),
    (["crypto", "nft", "token"],                                "🪙"),
    (["arte", "art", "diseño", "design", "creative"],           "🎨"),
    (["rol", "roleplay", "lore", "historia"],                   "🎭"),
    (["minecraft", "build", "construc"],                        "⛏️"),
    (["valorant", "cs", "fps", "shooter"],                      "🎯"),
    (["salida", "exit", "adiós", "bye"],                        "🚪"),
    (["recurso", "resource", "info", "guia", "tutorial"],       "📚"),
    (["acerca", "about", "bot", "artemis"],                     "🤖"),
    (["evento", "event", "torneo", "tournament"],               "🏆"),
    (["offtopic", "off-topic", "random"],                       "🌀"),
]

def emoji_para(nombre: str) -> str:
    nombre_lower = nombre.lower()
    for palabras, emoji in _EMOJI_MAP:
        if any(p in nombre_lower for p in palabras):
            return emoji
    return "💠"

def nombre_canal(nombre_plano: str, extra: str = "") -> str:
    """
    Genera nombre de canal con formato: {emoji} | {𝖤𝖲𝖳𝖨𝖫𝖮}.
    extra: texto adicional tras el nombre (ej: ' (2)').
    """
    emoji = emoji_para(nombre_plano)
    styled = texto_sans(nombre_plano.replace("-", " ").replace("_", " "))
    sufijo = f" {extra.strip()}" if extra.strip() else ""
    return f"{emoji} | {styled}{sufijo}"

def nombre_categoria(nombre_plano: str) -> str:
    """Categoría en sans-serif mayúsculas sin emoji."""
    return texto_sans(nombre_plano.upper())

# Limites de voz por palabra clave
def limite_voz(nombre: str) -> int:
    n = nombre.lower()
    if any(p in n for p in ["duo", "dúo", "duo"]):   return 2
    if any(p in n for p in ["trio", "trío"]):         return 3
    if any(p in n for p in ["squad", "team", "grupo"]): return 4
    return 0

# ─────────────────────────────────────────────────────────────────────────────
# BASE DE DATOS
# ─────────────────────────────────────────────────────────────────────────────
DB_PATH = "artemis.db"

def init_db():
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS sanciones (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            id_usuario INTEGER NOT NULL,
            tipo       TEXT NOT NULL,
            motivo     TEXT NOT NULL,
            moderador  INTEGER NOT NULL,
            fecha      TEXT NOT NULL
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS eventos (
            id      INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo    TEXT NOT NULL,
            detalle TEXT NOT NULL,
            fecha   TEXT NOT NULL
        )
    """)
    con.commit()
    con.close()

def registrar_sancion(id_usuario: int, tipo: str, motivo: str, moderador: int):
    con = sqlite3.connect(DB_PATH)
    con.execute(
        "INSERT INTO sanciones (id_usuario, tipo, motivo, moderador, fecha) VALUES (?,?,?,?,?)",
        (id_usuario, tipo, motivo, moderador, datetime.utcnow().isoformat())
    )
    con.commit(); con.close()

def obtener_sanciones(id_usuario: int) -> list:
    con = sqlite3.connect(DB_PATH)
    cur = con.execute("SELECT tipo, motivo, fecha FROM sanciones WHERE id_usuario=?", (id_usuario,))
    rows = cur.fetchall(); con.close(); return rows

def registrar_evento(tipo: str, detalle: str):
    con = sqlite3.connect(DB_PATH)
    con.execute(
        "INSERT INTO eventos (tipo, detalle, fecha) VALUES (?,?,?)",
        (tipo, detalle, datetime.utcnow().isoformat())
    )
    con.commit(); con.close()

# ─────────────────────────────────────────────────────────────────────────────
# BOT
# ─────────────────────────────────────────────────────────────────────────────
intents = discord.Intents.default()
intents.message_content = True
intents.members         = True
intents.guilds          = True

bot = commands.Bot(command_prefix="!", intents=intents)

# ── Utilidades ────────────────────────────────────────────────────────────────
def get_tc(guild: discord.Guild, name: str) -> discord.TextChannel | None:
    return discord.utils.get(guild.text_channels, name=name)

def get_tc_startswith(guild: discord.Guild, prefix: str) -> discord.TextChannel | None:
    for ch in guild.text_channels:
        if ch.name.startswith(prefix):
            return ch
    return None

def get_role(guild: discord.Guild, name: str) -> discord.Role | None:
    return discord.utils.get(guild.roles, name=name)

# ── Vista persistente: botón Aceptar Reglas ───────────────────────────────────
class VerificacionView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="✅ Aceptar Reglas",
        style=discord.ButtonStyle.success,
        custom_id="artemis:aceptar_reglas"
    )
    async def aceptar(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild  = interaction.guild
        member = interaction.user
        rol    = get_role(guild, "Verificado")
        if not rol:
            await interaction.response.send_message(
                "⚠️ El rol `Verificado` no existe aún. Ejecuta `/configurar_total` o `/setup_comunidad`.",
                ephemeral=True
            )
            return
        if rol in member.roles:
            await interaction.response.send_message(
                "Ya tienes acceso concedido. Bienvenido de nuevo al sistema.",
                ephemeral=True
            )
            return
        try:
            await member.add_roles(rol, reason="[Artemis Guard] Aceptó las reglas.")
            registrar_evento("verificacion", f"Usuario {member.id} en {guild.id}")
            await interaction.response.send_message(
                f"**Acceso concedido, {member.display_name}.**\n"
                "Has aceptado las leyes del Reino Digital. "
                "Mantén el orden y gozarás de todos los privilegios del servidor.",
                ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "Sin permisos para asignarte el rol. Contacta a un administrador.",
                ephemeral=True
            )

# ─────────────────────────────────────────────────────────────────────────────
# on_ready
# ─────────────────────────────────────────────────────────────────────────────
@bot.event
async def on_ready():
    init_db()
    bot.add_view(VerificacionView())
    await bot.tree.sync()
    await bot.change_presence(
        activity=discord.Activity(type=discord.ActivityType.watching, name="el Reino Digital")
    )
    print("⚔️  Artemis Guard v2.5 conectada. El sistema es la ley.")
    print(f"Slash commands sincronizados | Guilds: {len(bot.guilds)}")

# ─────────────────────────────────────────────────────────────────────────────
# on_guild_join — DM al Owner
# ─────────────────────────────────────────────────────────────────────────────
async def notificar_owner(guild: discord.Guild, titulo: str, extra: str = ""):
    canal_principal = guild.system_channel or next(
        (c for c in guild.text_channels if c.permissions_for(guild.me).create_instant_invite), None
    )
    invitacion = None
    if canal_principal:
        try:
            invitacion = await canal_principal.create_invite(max_age=86400, max_uses=0)
        except discord.Forbidden:
            pass

    try:
        owner = await bot.fetch_user(bot.application.owner.id)
        embed = discord.Embed(title=f"⚔️ {titulo}", color=0x00aaff, timestamp=datetime.utcnow())
        embed.add_field(name="Servidor",    value=guild.name,              inline=True)
        embed.add_field(name="Miembros",    value=str(guild.member_count), inline=True)
        embed.add_field(name="ID",          value=str(guild.id),           inline=True)
        if extra:
            embed.add_field(name="Detalle", value=extra, inline=False)
        if invitacion:
            embed.add_field(name="Enlace",  value=invitacion.url,          inline=False)
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        await owner.send(embed=embed)
    except Exception:
        pass

@bot.event
async def on_guild_join(guild: discord.Guild):
    registrar_evento("guild_join", f"{guild.name} ({guild.id})")
    await notificar_owner(guild, "Expansión del Reino Digital", "Artemis Guard ha ingresado a un nuevo servidor.")

# ─────────────────────────────────────────────────────────────────────────────
# EVENTOS DE MIEMBROS
# ─────────────────────────────────────────────────────────────────────────────
@bot.event
async def on_member_join(member: discord.Member):
    guild = member.guild

    if member.id in LISTA_NEGRA:
        try:
            await member.ban(reason="[Artemis Guard] Usuario en lista negra.")
            logs = get_tc_startswith(guild, "🔐")
            if logs:
                e = discord.Embed(
                    title="🚫 BAN AUTOMÁTICO — Lista Negra",
                    description=f"{member.mention} (`{member.id}`) baneado al intentar unirse.",
                    color=0xff0000, timestamp=datetime.utcnow()
                )
                await logs.send(embed=e)
        except discord.Forbidden:
            pass
        return

    sanciones = obtener_sanciones(member.id)
    if sanciones:
        staff_ch = get_tc_startswith(guild, "🛡️") or get_tc(guild, "staff-seguridad")
        if staff_ch:
            lista = "\n".join(f"• **{s[0]}** — {s[1]} ({s[2][:10]})" for s in sanciones)
            e = discord.Embed(
                title="⚠️ ALERTA DE RIESGO — Integrante con sanciones",
                description=f"{member.mention} tiene **{len(sanciones)} sanción(es)**:\n\n{lista}",
                color=0xff8c00, timestamp=datetime.utcnow()
            )
            e.set_thumbnail(url=member.display_avatar.url)
            await staff_ch.send(embed=e)

    bienvenida = get_tc_startswith(guild, "👋") or get_tc(guild, "bienvenida")
    if bienvenida:
        e = discord.Embed(
            title="Acceso en proceso de verificación",
            description=(
                f"**{member.mention}** ha ingresado al sistema.\n"
                "Dirígete a `#reglas` y acepta las leyes del Reino Digital para obtener acceso completo."
            ),
            color=0x00aaff, timestamp=datetime.utcnow()
        )
        e.set_thumbnail(url=member.display_avatar.url)
        e.set_footer(text=f"Integrante #{guild.member_count}")
        await bienvenida.send(embed=e)

@bot.event
async def on_member_remove(member: discord.Member):
    salidas = get_tc_startswith(member.guild, "🚪") or get_tc(member.guild, "salidas")
    if salidas:
        e = discord.Embed(
            title="Acceso revocado",
            description=f"**{member.name}** (`{member.id}`) abandonó el servidor.",
            color=0x808080, timestamp=datetime.utcnow()
        )
        e.set_thumbnail(url=member.display_avatar.url)
        await salidas.send(embed=e)

# ─────────────────────────────────────────────────────────────────────────────
# SISTEMA DE LOGS
# ─────────────────────────────────────────────────────────────────────────────
@bot.event
async def on_message_delete(message: discord.Message):
    if message.author.bot or not message.guild:
        return
    logs = get_tc_startswith(message.guild, "🔐") or get_tc(message.guild, "logs-artemis")
    if not logs:
        return
    e = discord.Embed(title="🗑️ Mensaje eliminado", color=0xff4444, timestamp=datetime.utcnow())
    e.add_field(name="Autor",     value=f"{message.author.mention} (`{message.author.id}`)", inline=True)
    e.add_field(name="Canal",     value=message.channel.mention,                             inline=True)
    e.add_field(name="Contenido", value=message.content[:1024] or "_vacío_",                 inline=False)
    await logs.send(embed=e)

@bot.event
async def on_message_edit(before: discord.Message, after: discord.Message):
    if before.author.bot or before.content == after.content or not before.guild:
        return
    logs = get_tc_startswith(before.guild, "🔐") or get_tc(before.guild, "logs-artemis")
    if not logs:
        return
    e = discord.Embed(title="✏️ Mensaje editado", color=0xffaa00, timestamp=datetime.utcnow())
    e.add_field(name="Autor",   value=f"{before.author.mention} (`{before.author.id}`)", inline=True)
    e.add_field(name="Canal",   value=before.channel.mention,                            inline=True)
    e.add_field(name="Antes",   value=before.content[:512] or "_vacío_",                inline=False)
    e.add_field(name="Después", value=after.content[:512] or "_vacío_",                 inline=False)
    await logs.send(embed=e)

# ─────────────────────────────────────────────────────────────────────────────
# SLASH COMMANDS DE IA
# ─────────────────────────────────────────────────────────────────────────────
def llamar_ia_con_fallback(modelos: list, mensajes: list) -> tuple[str, str]:
    """Intenta cada modelo en orden; devuelve (contenido, modelo_usado)."""
    ultimo_error = None
    for modelo_id in modelos:
        try:
            resp = ai_client.chat.completions.create(
                model=modelo_id,
                messages=mensajes
            )
            return resp.choices[0].message.content, modelo_id
        except Exception as ex:
            ultimo_error = ex
    raise RuntimeError(f"Todos los modelos fallaron. Último error: {ultimo_error}")

async def consultar_ia(interaction: discord.Interaction, clave: str, pregunta: str):
    modelos_lista, nombre = MODELOS[clave]
    await interaction.response.defer()
    try:
        contenido, modelo_usado = llamar_ia_con_fallback(
            modelos_lista,
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": pregunta}
            ]
        )
        e = discord.Embed(description=contenido, color=0x2f3136)
        e.set_author(name=f"⚔️ Artemis Guard — Núcleo {nombre}")
        e.set_footer(text=f"Modelo: {modelo_usado} | Consulta: {pregunta[:60]}{'…' if len(pregunta) > 60 else ''}")
        await interaction.followup.send(embed=e)
    except Exception as ex:
        await interaction.followup.send(f"**[ ERROR — Núcleo {nombre} ]**\n`{ex}`")

@bot.tree.command(name="gemini",   description="Consulta al núcleo Gemini 2.0 Flash Lite")
@app_commands.describe(pregunta="Tu consulta para Artemis Guard")
async def slash_gemini(interaction: discord.Interaction, pregunta: str):
    await consultar_ia(interaction, "gemini", pregunta)

@bot.tree.command(name="llama",    description="Consulta al núcleo Llama 3.3 70B")
@app_commands.describe(pregunta="Tu consulta para Artemis Guard")
async def slash_llama(interaction: discord.Interaction, pregunta: str):
    await consultar_ia(interaction, "llama", pregunta)

@bot.tree.command(name="deepseek", description="Consulta al núcleo DeepSeek Chat")
@app_commands.describe(pregunta="Tu consulta para Artemis Guard")
async def slash_deepseek(interaction: discord.Interaction, pregunta: str):
    await consultar_ia(interaction, "deepseek", pregunta)

@bot.tree.command(name="mistral",  description="Consulta al núcleo Mistral Small 3.1 24B")
@app_commands.describe(pregunta="Tu consulta para Artemis Guard")
async def slash_mistral(interaction: discord.Interaction, pregunta: str):
    await consultar_ia(interaction, "mistral", pregunta)

# ─────────────────────────────────────────────────────────────────────────────
# /setup — canales básicos de seguridad (legacy)
# ─────────────────────────────────────────────────────────────────────────────
@bot.tree.command(name="setup", description="Crea los canales esenciales de seguridad")
@app_commands.checks.has_permissions(administrator=True)
async def setup(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    guild   = interaction.guild
    created = []
    for nombre in ["bienvenida", "salidas", "logs-artemis"]:
        if not get_tc(guild, nombre):
            await guild.create_text_channel(nombre)
            created.append(nombre)
            await asyncio.sleep(0.8)
    if not get_tc(guild, "staff-seguridad"):
        ow = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me:           discord.PermissionOverwrite(view_channel=True, send_messages=True),
        }
        await guild.create_text_channel("staff-seguridad", overwrites=ow)
        created.append("staff-seguridad (privado)")
    resultado = ("**Canales creados:**\n" + "\n".join(f"• `#{c}`" for c in created)) if created else "Todo ya existía."
    e = discord.Embed(title="⚔️ Setup completado", description=resultado, color=0x2f3136)
    await interaction.followup.send(embed=e, ephemeral=True)

# ─────────────────────────────────────────────────────────────────────────────
# /configurar_total — Arquitectura definitiva con diseño visual
# ─────────────────────────────────────────────────────────────────────────────
PROMPT_ESTRUCTURA = (
    'Eres un arquitecto de servidores Discord. El servidor es para: "{plantilla}".\n\n'
    "Genera SOLO un JSON válido con esta estructura exacta, sin texto extra ni markdown:\n"
    '{{\n'
    '  "categorias": [\n'
    '    {{\n'
    '      "nombre": "NOMBRE EN MAYUSCULAS",\n'
    '      "texto": ["canal-uno", "canal-dos"],\n'
    '      "voz":   [{{"nombre": "Nombre Voz", "limite": 0}}]\n'
    '    }}\n'
    '  ],\n'
    '  "roles": [\n'
    '    {{"nombre": "NombreRol", "color": "0x3498db", "hoist": true}}\n'
    '  ]\n'
    '}}\n\n'
    "Reglas:\n"
    "- 3 a 5 categorías temáticas (no incluyas STAFF SEGURIDAD).\n"
    "- Primera categoría siempre: INFORMACION con canales: reglas, bienvenida, anuncios.\n"
    "- Nombres de canales de texto: minúsculas, sin tildes, con guiones.\n"
    "- Nombres de canales de voz: título con mayúscula, creativos.\n"
    "- limite 0 = ilimitado.\n"
    "- 3 a 5 roles temáticos (no incluyas Staff ni Verificado).\n"
    "- Colores hex válidos (ej: 0xe74c3c).\n"
    'Plantilla: "{plantilla}"'
)

def parsear_json(texto: str) -> dict | None:
    texto = texto.strip()
    if texto.startswith("```"):
        lineas = texto.split("\n")
        fin = -1 if lineas[-1].strip() == "```" else len(lineas)
        texto = "\n".join(lineas[1:fin])
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        i, j = texto.find("{"), texto.rfind("}") + 1
        if i != -1 and j > i:
            try:
                return json.loads(texto[i:j])
            except json.JSONDecodeError:
                return None
    return None

async def crear_rol_si_no_existe(guild: discord.Guild, nombre: str,
                                  color: int = 0x95a5a6, hoist: bool = False) -> discord.Role:
    rol = get_role(guild, nombre)
    if not rol:
        rol = await guild.create_role(name=nombre, color=discord.Color(color), hoist=hoist)
        await asyncio.sleep(0.8)
    return rol

async def crear_tc_si_no_existe(guild: discord.Guild, nombre_display: str,
                                 categoria: discord.CategoryChannel,
                                 overwrites: dict) -> discord.TextChannel | None:
    if any(ch.name == nombre_display for ch in guild.text_channels):
        return None
    ch = await guild.create_text_channel(nombre_display, category=categoria, overwrites=overwrites)
    await asyncio.sleep(0.8)
    return ch

async def crear_vc_si_no_existe(guild: discord.Guild, nombre_display: str,
                                 categoria: discord.CategoryChannel,
                                 overwrites: dict, limite: int = 0) -> bool:
    if any(ch.name == nombre_display for ch in guild.voice_channels):
        return False
    await guild.create_voice_channel(
        nombre_display, category=categoria, user_limit=limite, overwrites=overwrites
    )
    await asyncio.sleep(0.8)
    return True

@bot.tree.command(
    name="configurar_total",
    description="La IA diseña y construye un servidor completo con estilo visual"
)
@app_commands.describe(plantilla="Describe tu servidor (ej: 'Clan de Valorant', 'Comunidad de Trading')")
async def configurar_total(interaction: discord.Interaction, plantilla: str):
    if not tiene_poder(interaction):
        await interaction.response.send_message(ACCESO_DENEGADO, ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    guild   = interaction.guild
    creados = []
    errores = []

    progreso = await interaction.followup.send(
        "🧠 **Artemis Guard v2.5** — Consultando IA para diseñar el servidor...", ephemeral=True
    )

    # ── 1. Generar estructura con IA (con fallback automático) ───────────────
    try:
        prompt = PROMPT_ESTRUCTURA.format(plantilla=plantilla)
        contenido, modelo_usado = llamar_ia_con_fallback(
            GEMINI_MODELOS,
            [
                {"role": "system", "content": "Respondes SOLO con JSON válido sin texto adicional."},
                {"role": "user",   "content": prompt}
            ]
        )
    except Exception as ex:
        await progreso.edit(content=f"❌ Error al consultar la IA: `{ex}`")
        return

    estructura = parsear_json(contenido)
    if not estructura:
        await progreso.edit(
            content=f"❌ La IA devolvió una respuesta inválida. Intenta con otra descripción.\n```{contenido[:400]}```"
        )
        return

    await progreso.edit(content="⚙️ Estructura generada. Aplicando diseño visual y construyendo...")
    yo = guild.me

    # ── 2. Roles base ─────────────────────────────────────────────────────────
    rol_verificado = await crear_rol_si_no_existe(guild, "Verificado", 0x2ecc71, False)
    rol_staff      = await crear_rol_si_no_existe(guild, "Staff",      0xe74c3c, True)
    creados.extend(["Rol `Verificado`", "Rol `Staff`"])

    # ── 3. Roles temáticos de la IA ───────────────────────────────────────────
    for r in estructura.get("roles", []):
        nombre_r = r.get("nombre", "").strip()
        if not nombre_r or get_role(guild, nombre_r):
            continue
        try:
            color_int = int(r.get("color", "0x3498db"), 16)
            await guild.create_role(
                name=nombre_r,
                color=discord.Color(color_int),
                hoist=bool(r.get("hoist", False))
            )
            creados.append(f"Rol `{nombre_r}`")
            await asyncio.sleep(0.8)
        except Exception as ex:
            errores.append(f"Rol `{nombre_r}`: {ex}")

    # ── Permisos base ──────────────────────────────────────────────────────────
    ow_publico = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        rol_verificado:     discord.PermissionOverwrite(view_channel=True),
        yo:                 discord.PermissionOverwrite(view_channel=True, send_messages=True),
    }
    ow_reglas = {
        guild.default_role: discord.PermissionOverwrite(view_channel=True,  send_messages=False),
        rol_verificado:     discord.PermissionOverwrite(view_channel=True,  send_messages=False),
        yo:                 discord.PermissionOverwrite(view_channel=True,  send_messages=True),
    }
    ow_staff = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        rol_staff:          discord.PermissionOverwrite(view_channel=True,  send_messages=True),
        yo:                 discord.PermissionOverwrite(view_channel=True,  send_messages=True),
    }

    # ── 4. Categorías y canales temáticos ─────────────────────────────────────
    canal_reglas_obj = None

    for cat_data in estructura.get("categorias", []):
        nombre_cat_plano = cat_data.get("nombre", "GENERAL").strip()
        nombre_cat_disp  = nombre_categoria(nombre_cat_plano)

        try:
            cat = discord.utils.get(guild.categories, name=nombre_cat_disp)
            if not cat:
                cat = await guild.create_category(nombre_cat_disp, overwrites=ow_publico)
                creados.append(f"Categoría `{nombre_cat_disp}`")
                await asyncio.sleep(0.8)
        except Exception as ex:
            errores.append(f"Categoría `{nombre_cat_plano}`: {ex}")
            continue

        for tc_plano in cat_data.get("texto", []):
            tc_plano = tc_plano.strip().lower()
            es_reglas = tc_plano == "reglas"
            disp      = nombre_canal(tc_plano)
            ow        = ow_reglas if es_reglas else ow_publico
            try:
                ch = await crear_tc_si_no_existe(guild, disp, cat, ow)
                if ch:
                    creados.append(f"#{disp}")
                    if es_reglas:
                        canal_reglas_obj = ch
            except Exception as ex:
                errores.append(f"#{tc_plano}: {ex}")

        for vc_data in cat_data.get("voz", []):
            vc_nombre  = vc_data.get("nombre", "Sala").strip()
            vc_limite  = limite_voz(vc_nombre) or int(vc_data.get("limite", 0))
            sufijo     = f"({vc_limite})" if vc_limite else ""
            disp       = nombre_canal(vc_nombre, sufijo)
            try:
                ok = await crear_vc_si_no_existe(guild, disp, cat, ow_publico, vc_limite)
                if ok:
                    creados.append(f"🔊 {disp}")
            except Exception as ex:
                errores.append(f"Voz `{vc_nombre}`: {ex}")

    # ── 5. Categoría STAFF SEGURIDAD (siempre, privada) ──────────────────────
    nombre_cat_staff = nombre_categoria("STAFF SEGURIDAD")
    cat_staff = discord.utils.get(guild.categories, name=nombre_cat_staff)
    if not cat_staff:
        cat_staff = await guild.create_category(nombre_cat_staff, overwrites=ow_staff)
        creados.append(f"Categoría `{nombre_cat_staff}` (privada)")
        await asyncio.sleep(0.8)

    for canal_staff_plano in ["logs-artemis", "reportes", "chat-admin"]:
        disp = nombre_canal(canal_staff_plano)
        try:
            ch = await crear_tc_si_no_existe(guild, disp, cat_staff, ow_staff)
            if ch:
                creados.append(f"#{disp}")
        except Exception as ex:
            errores.append(f"#{canal_staff_plano}: {ex}")

    # ── 6. Canal de identidad: 🤖 | 𝖠𝖢𝖤𝖱𝖢𝖠-𝖣𝖤-𝖠𝖱𝖳𝖤𝖬𝖨𝖲 ──────────────────────
    nombre_acerca = nombre_canal("acerca-de-artemis")
    cat_info = discord.utils.get(guild.categories, name=nombre_categoria("INFORMACION"))
    cat_destino_acerca = cat_info or cat_staff

    canal_acerca = None
    if not any(ch.name == nombre_acerca for ch in guild.text_channels):
        try:
            canal_acerca = await guild.create_text_channel(
                nombre_acerca, category=cat_destino_acerca, overwrites=ow_reglas
            )
            creados.append(f"#{nombre_acerca}")
            await asyncio.sleep(0.8)
        except Exception as ex:
            errores.append(f"Canal acerca: {ex}")

    if canal_acerca:
        embed_acerca = discord.Embed(
            title="⚔️ Artemis Guard v2.5",
            color=0x2f3136,
            timestamp=datetime.utcnow()
        )
        embed_acerca.add_field(name="👑 Creador Supremo",  value="**Zyscko (Emmanuel)**",                inline=False)
        embed_acerca.add_field(name="🤖 IA",               value="Artemis Guard v2.5",                  inline=True)
        embed_acerca.add_field(name="🔧 Funciones",
            value=(
                "Moderación IA · Seguridad Antiraid\n"
                "Arquitectura de Servidores\n"
                "Multi-Núcleo Gemini / Llama / DeepSeek / Mistral"
            ),
            inline=False
        )
        embed_acerca.add_field(name="🔜 Próximamente",     value="Sistema de música y TTS",             inline=False)
        embed_acerca.set_footer(text="El sistema es la ley.")
        await canal_acerca.send(embed=embed_acerca)

    # ── 7. Embed de reglas + botón de verificación ────────────────────────────
    if canal_reglas_obj:
        embed_reglas = discord.Embed(
            title="⚔️ Leyes del Reino Digital",
            description=(
                f"**Servidor:** {plantilla}\n\n"
                "Lee y acepta las reglas para obtener acceso completo al servidor.\n\n"
                "**1.** Respeto absoluto entre todos los integrantes.\n"
                "**2.** Sin spam, flood ni publicidad no autorizada.\n"
                "**3.** Sigue las instrucciones del Staff en todo momento.\n"
                "**4.** El incumplimiento resulta en sanción inmediata.\n\n"
                "Presiona el botón para confirmar tu aceptación."
            ),
            color=0x2f3136,
            timestamp=datetime.utcnow()
        )
        embed_reglas.set_footer(text="Artemis Guard v2.5 — Sistema de Verificación")
        await canal_reglas_obj.send(embed=embed_reglas, view=VerificacionView())
        creados.append("📋 Embed de reglas + botón de verificación")

    # ── 8. Notificar al Owner del bot y a Zyscko ─────────────────────────────
    await notificar_owner(
        guild,
        "Configuración completada",
        f"Plantilla: **{plantilla}**\nElementos creados: **{len(creados)}**"
    )

    # DM directo a Zyscko con detalle del uso del comando
    try:
        zyscko = await bot.fetch_user(ZYSCKO_ID)
        embed_dm = discord.Embed(
            title="⚔️ /configurar_total — Comando usado",
            color=0x00aaff,
            timestamp=datetime.utcnow()
        )
        embed_dm.add_field(name="Servidor",   value=f"{guild.name} (`{guild.id}`)",                        inline=False)
        embed_dm.add_field(name="Ejecutado por", value=f"{interaction.user} (`{interaction.user.id}`)",    inline=False)
        embed_dm.add_field(name="Plantilla",  value=plantilla,                                             inline=False)
        embed_dm.add_field(name="Elementos",  value=str(len(creados)),                                     inline=True)
        embed_dm.add_field(name="Modelo IA",  value=modelo_usado,                                          inline=True)
        embed_dm.set_footer(text="Artemis Guard v2.5")
        await zyscko.send(embed=embed_dm)
    except Exception:
        pass

    # ── 9. Resumen final ──────────────────────────────────────────────────────
    registrar_evento("configurar_total", f"Plantilla: {plantilla} | Creados: {len(creados)}")

    resumen = "\n".join(f"• {c}" for c in creados) or "Nada nuevo (todo ya existía)."
    if errores:
        resumen += "\n\n⚠️ **Errores:**\n" + "\n".join(f"• {e}" for e in errores)

    embed_final = discord.Embed(
        title="⚔️ Servidor construido — Artemis Guard v2.5",
        description=f"**Plantilla:** {plantilla}\n\n{resumen}",
        color=0x2f3136,
        timestamp=datetime.utcnow()
    )
    embed_final.set_footer(text=f"{len(creados)} elementos creados | El Reino Digital está operativo.")
    await progreso.edit(content=None, embed=embed_final)

# ─────────────────────────────────────────────────────────────────────────────
# ARRANQUE
# ─────────────────────────────────────────────────────────────────────────────
bot.run(TOKEN)
