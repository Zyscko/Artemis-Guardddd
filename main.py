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
    cur.execute("""
        CREATE TABLE IF NOT EXISTS eventos (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo     TEXT NOT NULL,
            detalle  TEXT NOT NULL,
            fecha    TEXT NOT NULL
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

def registrar_evento(tipo: str, detalle: str):
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute(
        "INSERT INTO eventos (tipo, detalle, fecha) VALUES (?, ?, ?)",
        (tipo, detalle, datetime.utcnow().isoformat())
    )
    con.commit()
    con.close()

# ── Bot ───────────────────────────────────────────────────────────────────────
intents = discord.Intents.default()
intents.message_content = True
intents.members         = True
intents.guilds          = True

bot = commands.Bot(command_prefix="!", intents=intents)

# ── Utilidades ────────────────────────────────────────────────────────────────
def get_channel_by_name(guild: discord.Guild, name: str) -> discord.TextChannel | None:
    return discord.utils.get(guild.text_channels, name=name)

def get_role_by_name(guild: discord.Guild, name: str) -> discord.Role | None:
    return discord.utils.get(guild.roles, name=name)

# ── Vista persistente: Botón Aceptar Reglas ───────────────────────────────────
class VerificacionView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="✅ Aceptar Reglas",
        style=discord.ButtonStyle.success,
        custom_id="artemis:aceptar_reglas"
    )
    async def aceptar_reglas(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild  = interaction.guild
        member = interaction.user

        rol_verificado = get_role_by_name(guild, "Verificado")
        if not rol_verificado:
            await interaction.response.send_message(
                "⚠️ El rol `Verificado` no existe. Ejecuta `/setup_comunidad` primero.",
                ephemeral=True
            )
            return

        if rol_verificado in member.roles:
            await interaction.response.send_message(
                "Ya tienes el acceso concedido. Bienvenido de nuevo al sistema.",
                ephemeral=True
            )
            return

        try:
            await member.add_roles(rol_verificado, reason="[Artemis Guard] Aceptó las reglas.")
            registrar_evento("verificacion", f"Usuario {member.id} verificado en {guild.id}")
            await interaction.response.send_message(
                f"**Acceso concedido, {member.display_name}.**\n"
                "Has aceptado las leyes del Reino Digital. "
                "Mantén el orden y gozarás de todos los privilegios del servidor.",
                ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "No tengo permisos para asignarte el rol. Contacta a un administrador.",
                ephemeral=True
            )

# ── on_ready ──────────────────────────────────────────────────────────────────
@bot.event
async def on_ready():
    init_db()
    bot.add_view(VerificacionView())
    await bot.tree.sync()
    await bot.change_presence(
        activity=discord.Activity(type=discord.ActivityType.watching, name="el Reino Digital")
    )
    print("⚔️  Artemis Guard conectada. El sistema es la ley.")
    print(f"Slash commands sincronizados | Guilds: {len(bot.guilds)}")

# ── on_guild_join: Notificación al Owner ──────────────────────────────────────
@bot.event
async def on_guild_join(guild: discord.Guild):
    registrar_evento("guild_join", f"Nuevo servidor: {guild.id} — {guild.name}")

    canal_principal = (
        guild.system_channel
        or next((c for c in guild.text_channels if c.permissions_for(guild.me).create_instant_invite), None)
    )

    invitacion = None
    if canal_principal:
        try:
            invitacion = await canal_principal.create_invite(max_age=86400, max_uses=0, reason="Artemis Guard — notificación al Owner")
        except discord.Forbidden:
            invitacion = None

    owner = await bot.fetch_user(bot.application.owner.id)
    if owner:
        embed = discord.Embed(
            title="⚔️ Expansión del Reino Digital",
            description=f"Artemis Guard ha ingresado a un nuevo servidor.",
            color=0x00aaff,
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Servidor",   value=guild.name,                    inline=True)
        embed.add_field(name="ID",         value=str(guild.id),                 inline=True)
        embed.add_field(name="Miembros",   value=str(guild.member_count),       inline=True)
        embed.add_field(name="Propietario",value=str(guild.owner),              inline=True)
        if invitacion:
            embed.add_field(name="Enlace de acceso", value=invitacion.url, inline=False)
        embed.set_thumbnail(url=guild.icon.url if guild.icon else discord.Embed.Empty)
        try:
            await owner.send(embed=embed)
        except discord.Forbidden:
            pass

# ── /setup_comunidad ──────────────────────────────────────────────────────────
@bot.tree.command(name="setup_comunidad", description="Construye la estructura completa del Reino Digital")
@app_commands.checks.has_permissions(administrator=True)
async def setup_comunidad(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    guild   = interaction.guild
    yo      = guild.me
    creados = []

    # ── Roles ─────────────────────────────────────────────────────────────────
    roles_config = [
        ("Staff",      0xe74c3c, True),
        ("Verificado", 0x2ecc71, False),
        ("Usuario",    0x95a5a6, False),
    ]
    roles_creados = {}
    for nombre, color, hoist in roles_config:
        rol = get_role_by_name(guild, nombre)
        if not rol:
            rol = await guild.create_role(name=nombre, color=discord.Color(color), hoist=hoist)
            creados.append(f"Rol `{nombre}`")
        roles_creados[nombre] = rol

    rol_verificado = roles_creados["Verificado"]
    rol_staff      = roles_creados["Staff"]

    # Permisos base: solo Verificado ve los canales públicos
    ow_publico = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        rol_verificado:     discord.PermissionOverwrite(view_channel=True),
        yo:                 discord.PermissionOverwrite(view_channel=True, send_messages=True),
    }
    ow_staff = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        rol_staff:          discord.PermissionOverwrite(view_channel=True, send_messages=True),
        yo:                 discord.PermissionOverwrite(view_channel=True, send_messages=True),
    }
    ow_reglas = {
        guild.default_role: discord.PermissionOverwrite(view_channel=True, send_messages=False),
        rol_verificado:     discord.PermissionOverwrite(view_channel=True, send_messages=False),
        yo:                 discord.PermissionOverwrite(view_channel=True, send_messages=True),
    }

    # ── Categoría: INFORMACIÓN ────────────────────────────────────────────────
    cat_info = discord.utils.get(guild.categories, name="INFORMACIÓN")
    if not cat_info:
        cat_info = await guild.create_category("INFORMACIÓN")
        creados.append("Categoría `INFORMACIÓN`")

    for nombre_canal, ow in [("reglas", ow_reglas), ("bienvenida", ow_publico), ("anuncios", ow_reglas)]:
        if not get_channel_by_name(guild, nombre_canal):
            await guild.create_text_channel(nombre_canal, category=cat_info, overwrites=ow)
            creados.append(f"#{nombre_canal}")

    # ── Categoría: SOCIAL ─────────────────────────────────────────────────────
    cat_social = discord.utils.get(guild.categories, name="SOCIAL")
    if not cat_social:
        cat_social = await guild.create_category("SOCIAL", overwrites=ow_publico)
        creados.append("Categoría `SOCIAL`")

    for nombre_canal in ["chat-general", "memes", "salidas"]:
        if not get_channel_by_name(guild, nombre_canal):
            await guild.create_text_channel(nombre_canal, category=cat_social, overwrites=ow_publico)
            creados.append(f"#{nombre_canal}")

    # ── Categoría: GAMING ─────────────────────────────────────────────────────
    cat_gaming = discord.utils.get(guild.categories, name="GAMING")
    if not cat_gaming:
        cat_gaming = await guild.create_category("GAMING", overwrites=ow_publico)
        creados.append("Categoría `GAMING`")

    if not get_channel_by_name(guild, "gaming-general"):
        await guild.create_text_channel("gaming-general", category=cat_gaming, overwrites=ow_publico)
        creados.append("#gaming-general")

    canales_voz = [("🎮 Dúos", 2), ("🎮 Tríos", 3), ("🎮 Squads", 4)]
    for nombre_voz, limite in canales_voz:
        if not discord.utils.get(guild.voice_channels, name=nombre_voz):
            await guild.create_voice_channel(
                nombre_voz, category=cat_gaming,
                user_limit=limite, overwrites=ow_publico
            )
            creados.append(f"🔊 {nombre_voz} (límite: {limite})")

    # ── Categoría: STAFF (privada) ────────────────────────────────────────────
    cat_staff = discord.utils.get(guild.categories, name="STAFF")
    if not cat_staff:
        cat_staff = await guild.create_category("STAFF", overwrites=ow_staff)
        creados.append("Categoría `STAFF` (privada)")

    for nombre_canal in ["staff-seguridad", "logs-artemis"]:
        if not get_channel_by_name(guild, nombre_canal):
            await guild.create_text_channel(nombre_canal, category=cat_staff, overwrites=ow_staff)
            creados.append(f"#{nombre_canal}")

    # ── Embed de reglas con botón ─────────────────────────────────────────────
    canal_reglas = get_channel_by_name(guild, "reglas")
    if canal_reglas:
        embed_reglas = discord.Embed(
            title="⚔️ Leyes del Reino Digital",
            description=(
                "El acceso a este servidor implica la aceptación irrevocable de las siguientes normas:\n\n"
                "**1.** Respeto absoluto entre todos los integrantes.\n"
                "**2.** Prohibido el spam, publicidad no autorizada y flood.\n"
                "**3.** Prohibido el contenido NSFW fuera de los canales designados.\n"
                "**4.** Las decisiones del Staff son definitivas.\n"
                "**5.** El uso de exploits, raids o cualquier forma de sabotaje resulta en ban inmediato.\n\n"
                "Presiona el botón para confirmar que has leído y aceptas las leyes."
            ),
            color=0x2f3136,
            timestamp=datetime.utcnow()
        )
        embed_reglas.set_footer(text="Artemis Guard — Sistema de Verificación")
        await canal_reglas.send(embed=embed_reglas, view=VerificacionView())
        creados.append("📋 Embed de reglas con botón de verificación")

    # ── Respuesta final ───────────────────────────────────────────────────────
    resumen = "\n".join(f"• {c}" for c in creados) if creados else "Todo ya estaba configurado."
    embed_res = discord.Embed(
        title="⚔️ Comunidad desplegada",
        description=resumen,
        color=0x2f3136,
        timestamp=datetime.utcnow()
    )
    embed_res.set_footer(text="El Reino Digital está operativo.")
    await interaction.followup.send(embed=embed_res, ephemeral=True)

# ── /setup (legacy: solo canales básicos de seguridad) ───────────────────────
@bot.tree.command(name="setup", description="Crea los canales esenciales de Artemis Guard")
@app_commands.checks.has_permissions(administrator=True)
async def setup(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    guild   = interaction.guild
    created = []

    for nombre in ["bienvenida", "salidas", "logs-artemis"]:
        if not get_channel_by_name(guild, nombre):
            await guild.create_text_channel(nombre)
            created.append(nombre)

    if not get_channel_by_name(guild, "staff-seguridad"):
        ow = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me:           discord.PermissionOverwrite(view_channel=True, send_messages=True),
        }
        for role in guild.roles:
            if role.permissions.manage_guild:
                ow[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
        await guild.create_text_channel("staff-seguridad", overwrites=ow)
        created.append("staff-seguridad (privado)")

    resultado = ("**Canales creados:**\n" + "\n".join(f"• `#{c}`" for c in created)) if created else "Todos los canales ya existían."
    embed = discord.Embed(title="⚔️ Setup completado", description=resultado, color=0x2f3136)
    embed.set_footer(text="Sistema operativo.")
    await interaction.followup.send(embed=embed, ephemeral=True)

# ── Eventos de miembros ───────────────────────────────────────────────────────
@bot.event
async def on_member_join(member: discord.Member):
    guild = member.guild

    if member.id in LISTA_NEGRA:
        try:
            await member.ban(reason="[Artemis Guard] Usuario en lista negra.")
            canal_logs = get_channel_by_name(guild, "logs-artemis")
            if canal_logs:
                embed = discord.Embed(
                    title="🚫 BAN AUTOMÁTICO — Lista Negra",
                    description=f"{member.mention} (`{member.id}`) fue baneado al intentar unirse.",
                    color=0xff0000, timestamp=datetime.utcnow()
                )
                await canal_logs.send(embed=embed)
        except discord.Forbidden:
            pass
        return

    sanciones = obtener_sanciones(member.id)
    canal_staff = get_channel_by_name(guild, "staff-seguridad")
    if sanciones and canal_staff:
        lista = "\n".join(f"• **{s[0]}** — {s[1]} ({s[2][:10]})" for s in sanciones)
        embed = discord.Embed(
            title="⚠️ ALERTA DE RIESGO — Integrante con sanciones",
            description=(
                f"{member.mention} (`{member.id}`) acaba de unirse y tiene "
                f"**{len(sanciones)} sanción(es)**:\n\n{lista}"
            ),
            color=0xff8c00, timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        await canal_staff.send(embed=embed)

    canal_bienvenida = get_channel_by_name(guild, "bienvenida")
    if canal_bienvenida:
        embed = discord.Embed(
            title="Acceso en proceso de verificación",
            description=(
                f"**{member.mention}** ha ingresado al sistema.\n"
                f"Dirígete a `#reglas` y acepta las leyes del Reino Digital para obtener acceso completo."
            ),
            color=0x00aaff, timestamp=datetime.utcnow()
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
            color=0x808080, timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        await canal_salidas.send(embed=embed)

# ── Sistema de logs ───────────────────────────────────────────────────────────
@bot.event
async def on_message_delete(message: discord.Message):
    if message.author.bot or not message.guild:
        return
    canal_logs = get_channel_by_name(message.guild, "logs-artemis")
    if not canal_logs:
        return
    embed = discord.Embed(title="🗑️ Mensaje eliminado", color=0xff4444, timestamp=datetime.utcnow())
    embed.add_field(name="Autor",    value=f"{message.author.mention} (`{message.author.id}`)", inline=True)
    embed.add_field(name="Canal",    value=message.channel.mention,                             inline=True)
    embed.add_field(name="Contenido", value=message.content[:1024] or "_vacío_",               inline=False)
    await canal_logs.send(embed=embed)

@bot.event
async def on_message_edit(before: discord.Message, after: discord.Message):
    if before.author.bot or before.content == after.content or not before.guild:
        return
    canal_logs = get_channel_by_name(before.guild, "logs-artemis")
    if not canal_logs:
        return
    embed = discord.Embed(title="✏️ Mensaje editado", color=0xffaa00, timestamp=datetime.utcnow())
    embed.add_field(name="Autor",   value=f"{before.author.mention} (`{before.author.id}`)", inline=True)
    embed.add_field(name="Canal",   value=before.channel.mention,                            inline=True)
    embed.add_field(name="Antes",   value=before.content[:512] or "_vacío_",                inline=False)
    embed.add_field(name="Después", value=after.content[:512] or "_vacío_",                 inline=False)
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
        embed = discord.Embed(description=respuesta, color=0x2f3136)
        embed.set_author(name=f"⚔️ Artemis Guard — Núcleo {nombre}")
        embed.set_footer(text=f"Consulta: {pregunta[:80]}{'…' if len(pregunta) > 80 else ''}")
        await interaction.followup.send(embed=embed)
    except Exception as e:
        await interaction.followup.send(f"**[ ERROR — Núcleo {nombre} ]**\nFallo en la conexión: `{e}`")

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

# ── /configurar_total ────────────────────────────────────────────────────────
PROMPT_ESTRUCTURA = """
Eres un arquitecto de servidores de Discord. El usuario quiere crear un servidor para: "{plantilla}".

Genera una estructura JSON con este formato EXACTO (sin texto extra, solo JSON válido):
{{
  "categorias": [
    {{
      "nombre": "NOMBRE CATEGORÍA EN MAYÚSCULAS",
      "texto": ["nombre-canal-1", "nombre-canal-2"],
      "voz": [
        {{"nombre": "Nombre Voz", "limite": 0}}
      ]
    }}
  ],
  "roles": [
    {{"nombre": "NombreRol", "color": "0xHEXCOLOR", "hoist": true}}
  ]
}}

Reglas:
- Genera entre 3 y 5 categorías temáticas (sin incluir STAFF SEGURIDAD, esa la añade el sistema automáticamente).
- Siempre incluye una categoría de INFORMACIÓN con canales: reglas, bienvenida, anuncios.
- Los nombres de canales de texto deben ser en minúsculas con guiones, sin tildes ni espacios.
- Los canales de voz con limite 0 = ilimitado.
- Crea entre 3 y 5 roles temáticos relevantes para "{plantilla}" (sin crear Staff ni Verificado, esos ya existen).
- Los colores de roles deben ser hexadecimales válidos (ej: "0x3498db").
- Responde ÚNICAMENTE con el JSON, sin explicaciones, sin markdown, sin bloques de código.
"""

def parsear_estructura(texto: str) -> dict | None:
    texto = texto.strip()
    if texto.startswith("```"):
        lineas = texto.split("\n")
        texto = "\n".join(lineas[1:-1] if lineas[-1].strip() == "```" else lineas[1:])
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        inicio = texto.find("{")
        fin    = texto.rfind("}") + 1
        if inicio != -1 and fin > inicio:
            try:
                return json.loads(texto[inicio:fin])
            except json.JSONDecodeError:
                return None
    return None

@bot.tree.command(
    name="configurar_total",
    description="La IA diseña y construye un servidor completo según tu descripción"
)
@app_commands.describe(plantilla="Describe tu servidor (ej: 'Clan de Valorant', 'Comunidad de Trading')")
@app_commands.checks.has_permissions(administrator=True)
async def configurar_total(interaction: discord.Interaction, plantilla: str):
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild

    # ── 1. Consultar IA para generar la estructura ────────────────────────────
    progreso = await interaction.followup.send(
        "🧠 **Artemis Guard** analizando la plantilla con IA...", ephemeral=True
    )

    try:
        prompt = PROMPT_ESTRUCTURA.format(plantilla=plantilla)
        respuesta_ia = ai_client.chat.completions.create(
            model="google/gemini-2.0-flash-exp:free",
            messages=[
                {"role": "system", "content": "Eres un arquitecto de servidores Discord. Respondes SOLO con JSON válido."},
                {"role": "user",   "content": prompt}
            ]
        )
        contenido = respuesta_ia.choices[0].message.content
    except Exception as e:
        await progreso.edit(content=f"❌ Error al consultar la IA: `{e}`")
        return

    estructura = parsear_estructura(contenido)
    if not estructura:
        await progreso.edit(content=f"❌ La IA devolvió una respuesta inválida. Intenta con otra descripción.\n```{contenido[:300]}```")
        return

    await progreso.edit(content="⚙️ Estructura generada. Construyendo el servidor...")
    await asyncio.sleep(1)

    creados   = []
    errores   = []
    yo        = guild.me

    # ── 2. Roles base (siempre) ───────────────────────────────────────────────
    rol_verificado = get_role_by_name(guild, "Verificado")
    if not rol_verificado:
        rol_verificado = await guild.create_role(
            name="Verificado", color=discord.Color(0x2ecc71), hoist=False
        )
        creados.append("Rol `Verificado`")
        await asyncio.sleep(0.5)

    rol_staff = get_role_by_name(guild, "Staff")
    if not rol_staff:
        rol_staff = await guild.create_role(
            name="Staff", color=discord.Color(0xe74c3c), hoist=True
        )
        creados.append("Rol `Staff`")
        await asyncio.sleep(0.5)

    # ── 3. Roles temáticos generados por la IA ────────────────────────────────
    for r in estructura.get("roles", []):
        nombre_rol = r.get("nombre", "")
        if not nombre_rol or get_role_by_name(guild, nombre_rol):
            continue
        try:
            color_hex = int(r.get("color", "0x3498db"), 16)
            hoist     = bool(r.get("hoist", False))
            await guild.create_role(
                name=nombre_rol, color=discord.Color(color_hex), hoist=hoist
            )
            creados.append(f"Rol `{nombre_rol}`")
            await asyncio.sleep(0.6)
        except Exception as e:
            errores.append(f"Rol `{nombre_rol}`: {e}")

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

    # ── 4. Categorías y canales de la IA ─────────────────────────────────────
    canal_reglas_obj = None

    for cat_data in estructura.get("categorias", []):
        nombre_cat = cat_data.get("nombre", "SIN NOMBRE").upper()
        try:
            cat = discord.utils.get(guild.categories, name=nombre_cat)
            if not cat:
                cat = await guild.create_category(nombre_cat, overwrites=ow_publico)
                creados.append(f"Categoría `{nombre_cat}`")
                await asyncio.sleep(0.8)
        except Exception as e:
            errores.append(f"Categoría `{nombre_cat}`: {e}")
            continue

        for nombre_tc in cat_data.get("texto", []):
            if get_channel_by_name(guild, nombre_tc):
                continue
            try:
                ow = ow_reglas if nombre_tc == "reglas" else ow_publico
                ch = await guild.create_text_channel(nombre_tc, category=cat, overwrites=ow)
                creados.append(f"#{nombre_tc}")
                if nombre_tc == "reglas":
                    canal_reglas_obj = ch
                await asyncio.sleep(0.6)
            except Exception as e:
                errores.append(f"#{nombre_tc}: {e}")

        for vc_data in cat_data.get("voz", []):
            nombre_vc = vc_data.get("nombre", "Sala")
            limite    = int(vc_data.get("limite", 0))
            if discord.utils.get(guild.voice_channels, name=nombre_vc):
                continue
            try:
                await guild.create_voice_channel(
                    nombre_vc, category=cat,
                    user_limit=limite, overwrites=ow_publico
                )
                creados.append(f"🔊 {nombre_vc}" + (f" (límite {limite})" if limite else ""))
                await asyncio.sleep(0.6)
            except Exception as e:
                errores.append(f"Voz `{nombre_vc}`: {e}")

    # ── 5. Categoría STAFF SEGURIDAD (siempre, privada) ──────────────────────
    cat_staff_seg = discord.utils.get(guild.categories, name="STAFF SEGURIDAD")
    if not cat_staff_seg:
        cat_staff_seg = await guild.create_category("STAFF SEGURIDAD", overwrites=ow_staff)
        creados.append("Categoría `STAFF SEGURIDAD` (privada)")
        await asyncio.sleep(0.8)

    for nombre_sc in ["logs-artemis", "reportes", "chat-admin"]:
        if not get_channel_by_name(guild, nombre_sc):
            try:
                await guild.create_text_channel(nombre_sc, category=cat_staff_seg, overwrites=ow_staff)
                creados.append(f"#{nombre_sc}")
                await asyncio.sleep(0.6)
            except Exception as e:
                errores.append(f"#{nombre_sc}: {e}")

    # ── 6. Embed de reglas + botón de verificación ────────────────────────────
    if canal_reglas_obj:
        embed_reglas = discord.Embed(
            title="⚔️ Leyes del Reino Digital",
            description=(
                f"Servidor: **{plantilla}**\n\n"
                "Lee y acepta las reglas del servidor para obtener acceso completo.\n\n"
                "**1.** Respeto entre todos los integrantes.\n"
                "**2.** Sin spam, flood ni publicidad no autorizada.\n"
                "**3.** Sigue las instrucciones del Staff en todo momento.\n"
                "**4.** El incumplimiento resulta en sanción inmediata.\n\n"
                "Presiona el botón para confirmar tu aceptación."
            ),
            color=0x2f3136,
            timestamp=datetime.utcnow()
        )
        embed_reglas.set_footer(text="Artemis Guard — Sistema de Verificación")
        await canal_reglas_obj.send(embed=embed_reglas, view=VerificacionView())
        creados.append("📋 Embed de reglas + botón de verificación")

    # ── 7. Resumen final ──────────────────────────────────────────────────────
    resumen_creados = "\n".join(f"• {c}" for c in creados) or "Nada nuevo (todo ya existía)."
    resumen_errores = ("\n\n⚠️ **Errores:**\n" + "\n".join(f"• {e}" for e in errores)) if errores else ""

    embed_final = discord.Embed(
        title="⚔️ Servidor construido",
        description=f"**Plantilla:** {plantilla}\n\n{resumen_creados}{resumen_errores}",
        color=0x2f3136,
        timestamp=datetime.utcnow()
    )
    embed_final.set_footer(text=f"Artemis Guard — {len(creados)} elementos creados")
    await progreso.edit(content=None, embed=embed_final)

    registrar_evento("configurar_total", f"Plantilla: {plantilla} | Creados: {len(creados)}")

# ── Arranque ──────────────────────────────────────────────────────────────────
bot.run(TOKEN)
