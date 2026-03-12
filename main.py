import os, sqlite3, json, asyncio, random
from datetime import datetime, timedelta
import discord
from discord import app_commands
from discord.ext import commands
from openai import OpenAI

# ═══════════════════════════════════════════════════════════════════════════════
# CREDENCIALES Y CONSTANTES
# ═══════════════════════════════════════════════════════════════════════════════
TOKEN    = os.environ['DISCORD_TOKEN']
AI_KEY   = os.environ['OPENROUTER_API_KEY']
ZYSCKO_ID = 894969111011016714

GEMINI_MODELOS = [
    "google/gemini-2.0-flash-lite-preview-02-05:free",
    "mistralai/mistral-7b-instruct:free",
    "openchat/openchat-7b:free",
]
MODELOS = {
    "gemini":   (GEMINI_MODELOS,                                    "GEMINI-FLASH-LITE"),
    "llama":    (["meta-llama/llama-3.3-70b-instruct:free"],        "LLAMA-3.3-70B"),
    "deepseek": (["deepseek/deepseek-chat:free"],                   "DEEPSEEK-CHAT"),
    "mistral":  (["mistralai/mistral-7b-instruct:free"],            "MISTRAL-7B"),
}
SYSTEM_PROMPT = (
    "Eres Artemis Guard, una IA de seguridad avanzada. "
    "Tu tono es serio, eficiente y con autoridad. Respondes con precisión y sin rodeos."
)
LISTA_NEGRA: set[int] = set()
ACCESO_DENEGADO = "❌ **Acceso Denegado.** Protocolo Zyscko activo."

ai_client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=AI_KEY)

# ═══════════════════════════════════════════════════════════════════════════════
# MOTOR DE FUENTES VISUALES
# ═══════════════════════════════════════════════════════════════════════════════
_OFFSETS = {
    "sans": {
        "U": 0x1D5A0 - ord('A'), "L": 0x1D5BA - ord('a'), "D": 0x1D7E2 - ord('0')
    },
    "bold": {
        "U": 0x1D400 - ord('A'), "L": 0x1D41A - ord('a'), "D": 0x1D7CE - ord('0')
    },
    "mono": {
        "U": 0x1D670 - ord('A'), "L": 0x1D68A - ord('a'), "D": 0x1D7F6 - ord('0')
    },
}

def aplicar_fuente(s: str, estilo: str) -> str:
    estilo = estilo.lower()
    if estilo not in _OFFSETS:
        return s
    off = _OFFSETS[estilo]
    r = []
    for c in s.upper():
        if 'A' <= c <= 'Z':  r.append(chr(ord(c) + off["U"]))
        elif '0' <= c <= '9': r.append(chr(ord(c) + off["D"]))
        else:                  r.append(c)
    return ''.join(r)

_EMOJI_MAP = [
    (["regla", "rule"],                        "📝"),
    (["bienvenid", "welcome"],                 "👋"),
    (["anunci", "news", "aviso"],              "📢"),
    (["log", "audit", "registro"],             "🔐"),
    (["report", "denuncia"],                   "📋"),
    (["admin", "staff", "mod"],                "🛡️"),
    (["chat", "general", "habla"],             "💬"),
    (["gaming", "game", "jueg"],               "🎮"),
    (["musica", "music", "song"],              "🎵"),
    (["duo", "dúo"],                           "👥"),
    (["trio", "trío", "squad"],                "👥"),
    (["trade", "trading", "invers", "bolsa"],  "📈"),
    (["crypto", "nft", "token"],               "🪙"),
    (["arte", "art", "diseño"],                "🎨"),
    (["rol", "roleplay", "lore"],              "🎭"),
    (["minecraft", "build", "construc"],       "⛏️"),
    (["valorant", "fps", "shooter"],           "🎯"),
    (["salida", "exit", "adiós"],              "🚪"),
    (["recurso", "info", "guia"],              "📚"),
    (["acerca", "about", "bot", "artemis"],    "🤖"),
    (["evento", "torneo"],                     "🏆"),
    (["economia", "econom", "dinero"],         "💰"),
    (["perfil", "profile", "rank"],            "🏅"),
    (["off", "random"],                        "🌀"),
]

def emoji_para(nombre: str) -> str:
    n = nombre.lower()
    for palabras, emoji in _EMOJI_MAP:
        if any(p in n for p in palabras):
            return emoji
    return "💠"

def formato_canal(nombre_plano: str, estilo: str = "", extra: str = "") -> str:
    emoji  = emoji_para(nombre_plano)
    styled = aplicar_fuente(nombre_plano.replace("-", " ").replace("_", " "), estilo) \
             if estilo else nombre_plano.lower().replace(" ", "-")
    return f"{emoji} | {styled}{(' ' + extra.strip()) if extra.strip() else ''}"

def formato_categoria(nombre_plano: str, estilo: str = "") -> str:
    return aplicar_fuente(nombre_plano.upper(), estilo) if estilo else nombre_plano.upper()

def limite_voz(nombre: str) -> int:
    n = nombre.lower()
    if "duo" in n or "dúo" in n:   return 2
    if "trio" in n or "trío" in n: return 3
    if "squad" in n or "team" in n: return 4
    return 0

# ═══════════════════════════════════════════════════════════════════════════════
# BASE DE DATOS
# ═══════════════════════════════════════════════════════════════════════════════
DB = "artemis.db"

def init_db():
    con = sqlite3.connect(DB)
    cur = con.cursor()
    cur.executescript("""
        CREATE TABLE IF NOT EXISTS sanciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            id_usuario INTEGER, tipo TEXT, motivo TEXT, moderador INTEGER, fecha TEXT
        );
        CREATE TABLE IF NOT EXISTS eventos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT, detalle TEXT, fecha TEXT
        );
        CREATE TABLE IF NOT EXISTS economia (
            id_usuario   INTEGER PRIMARY KEY,
            dinero       INTEGER DEFAULT 0,
            xp           INTEGER DEFAULT 0,
            nivel        INTEGER DEFAULT 0,
            ultimo_daily TEXT DEFAULT '',
            ultimo_work  TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS matrimonios (
            id_usuario1 INTEGER PRIMARY KEY,
            id_usuario2 INTEGER,
            fecha TEXT
        );
    """)
    con.commit(); con.close()

def _con(): return sqlite3.connect(DB)

def get_eco(uid: int) -> dict:
    con = _con()
    row = con.execute("SELECT dinero,xp,nivel,ultimo_daily,ultimo_work FROM economia WHERE id_usuario=?", (uid,)).fetchone()
    con.close()
    if row:
        return dict(zip(["dinero","xp","nivel","ultimo_daily","ultimo_work"], row))
    return {"dinero":0,"xp":0,"nivel":0,"ultimo_daily":"","ultimo_work":""}

def set_eco(uid: int, **kwargs):
    con = _con()
    con.execute("INSERT OR IGNORE INTO economia (id_usuario) VALUES (?)", (uid,))
    sets = ", ".join(f"{k}=?" for k in kwargs)
    con.execute(f"UPDATE economia SET {sets} WHERE id_usuario=?", (*kwargs.values(), uid))
    con.commit(); con.close()

def obtener_sanciones(uid: int) -> list:
    con = _con()
    rows = con.execute("SELECT tipo,motivo,fecha FROM sanciones WHERE id_usuario=?", (uid,)).fetchall()
    con.close(); return rows

def registrar_evento(tipo: str, detalle: str):
    con = _con()
    con.execute("INSERT INTO eventos(tipo,detalle,fecha) VALUES(?,?,?)",
                (tipo, detalle, datetime.utcnow().isoformat()))
    con.commit(); con.close()

def top_xp(limit=5) -> list:
    con = _con()
    rows = con.execute("SELECT id_usuario,xp,nivel FROM economia ORDER BY xp DESC LIMIT ?", (limit,)).fetchall()
    con.close(); return rows

def get_matrimonio(uid: int) -> int | None:
    con = _con()
    row = con.execute(
        "SELECT id_usuario2 FROM matrimonios WHERE id_usuario1=? "
        "UNION SELECT id_usuario1 FROM matrimonios WHERE id_usuario2=?", (uid, uid)
    ).fetchone()
    con.close(); return row[0] if row else None

def crear_matrimonio(u1: int, u2: int):
    con = _con()
    con.execute("INSERT OR REPLACE INTO matrimonios(id_usuario1,id_usuario2,fecha) VALUES(?,?,?)",
                (u1, u2, datetime.utcnow().isoformat()))
    con.commit(); con.close()

def borrar_matrimonio(uid: int):
    con = _con()
    con.execute("DELETE FROM matrimonios WHERE id_usuario1=? OR id_usuario2=?", (uid, uid))
    con.commit(); con.close()

# ═══════════════════════════════════════════════════════════════════════════════
# GIFs POR CATEGORÍA
# ═══════════════════════════════════════════════════════════════════════════════
GIFS = {
    "kiss": [
        "https://media.tenor.com/DN5gVGo0FwcAAAAC/anime-kiss.gif",
        "https://media.tenor.com/f_xIFRSwQzMAAAAC/kiss-anime.gif",
        "https://media.tenor.com/RpVUKN7bCEMAAAAC/anime-kiss.gif",
    ],
    "hug": [
        "https://media.tenor.com/cbMHBVbBFGEAAAAC/hug-anime.gif",
        "https://media.tenor.com/od_jKCrVoAoAAAAC/anime-hug.gif",
        "https://media.tenor.com/MFfr1Hn5WFMAAAAC/hug.gif",
    ],
    "slap": [
        "https://media.tenor.com/CdFstDBOhEoAAAAC/anime-slap.gif",
        "https://media.tenor.com/BWHiSoTlcC4AAAAC/slap-anime.gif",
        "https://media.tenor.com/Q1oJcNNFsGkAAAAC/anime-slap.gif",
    ],
    "pat": [
        "https://media.tenor.com/xCMnlv_G4-MAAAAC/anime-pat.gif",
        "https://media.tenor.com/RsOAjqhJlZIAAAAC/pat-anime.gif",
        "https://media.tenor.com/0h4UXWC5MEYAAAAC/anime-pat-head.gif",
    ],
    "kill": [
        "https://media.tenor.com/9rMhNGCfaIQAAAAC/anime-sword.gif",
        "https://media.tenor.com/8hLxwvdMBAsAAAAC/anime-kill.gif",
        "https://media.tenor.com/0i3pu5bDy9EAAAAC/kill-sword.gif",
    ],
    "cuddle": [
        "https://media.tenor.com/7EaQ9yGG4XIAAAAC/anime-cuddle.gif",
        "https://media.tenor.com/DI5EpQjAevAAAAAC/cuddle-anime.gif",
        "https://media.tenor.com/9bLXsG2LXPQAAAAC/anime-cuddle-sleep.gif",
    ],
}

MENSAJES_GIF = {
    "kiss":   ["{a} le dio un beso a {b} 💋❤️", "¡Sorpresa! {a} besó a {b} 😘", "{a} y {b} se besaron ❤️‍🔥"],
    "hug":    ["{a} abrazó fuerte a {b} 🤗", "¡{a} le dio un abrazo a {b}! 💛", "{a} envuelve a {b} en un abrazo 🫂"],
    "slap":   ["{a} le dio una bofetada a {b} 👋💥", "¡{a} cachetó a {b}! 😤", "{a} ELIMINÓ la cara de {b} 🤚"],
    "pat":    ["{a} le hace pat a {b} 🥰", "¡{a} palmaditas a {b}! 🤚✨", "{a} cuida a {b} con cariño 💕"],
    "kill":   ["{a} eliminó a {b} del mapa ⚔️💀", "¡{a} ejecutó a {b}! 🗡️", "RIP {b}, caíste ante {a} ☠️"],
    "cuddle": ["{a} y {b} se acurrucan juntos 🥰", "{a} abraza a {b} muy fuerte 💤", "{a} no suelta a {b} 🫶"],
}

# ═══════════════════════════════════════════════════════════════════════════════
# BOT
# ═══════════════════════════════════════════════════════════════════════════════
intents = discord.Intents.default()
intents.message_content = True
intents.members         = True
intents.guilds          = True
bot = commands.Bot(command_prefix="!", intents=intents)

# ── Utilidades generales ──────────────────────────────────────────────────────
def get_tc(guild, name):    return discord.utils.get(guild.text_channels, name=name)
def get_tc_sw(guild, pre):  return next((c for c in guild.text_channels if c.name.startswith(pre)), None)
def get_role(guild, name):  return discord.utils.get(guild.roles, name=name)

def tiene_poder(interaction: discord.Interaction) -> bool:
    u = interaction.user; g = interaction.guild
    if u.id == ZYSCKO_ID: return True
    if g and u.id == g.owner_id: return True
    if isinstance(u, discord.Member):
        if u.guild_permissions.administrator: return True
        if any(r.name == "Co-Owner" for r in u.roles): return True
    return False

def llamar_ia(modelos: list, mensajes: list) -> tuple[str, str]:
    last = None
    for m in modelos:
        try:
            r = ai_client.chat.completions.create(model=m, messages=mensajes)
            return r.choices[0].message.content, m
        except Exception as e:
            last = e
    raise RuntimeError(f"Todos los modelos fallaron: {last}")

def xp_para_nivel(nivel: int) -> int: return nivel * 100 + 100

# ── Vista: botón Aceptar Reglas ───────────────────────────────────────────────
class VerificacionView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="✅ Aceptar Reglas", style=discord.ButtonStyle.success,
                       custom_id="artemis:aceptar_reglas")
    async def aceptar(self, interaction: discord.Interaction, btn: discord.ui.Button):
        g, u = interaction.guild, interaction.user
        rol = get_role(g, "Verificado")
        if not rol:
            await interaction.response.send_message("⚠️ Rol `Verificado` no existe.", ephemeral=True); return
        if rol in u.roles:
            await interaction.response.send_message("Ya tienes acceso concedido.", ephemeral=True); return
        try:
            await u.add_roles(rol, reason="Artemis Guard: aceptó reglas")
            await interaction.response.send_message(
                f"**Acceso concedido, {u.display_name}.** Bienvenido al Reino Digital.", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message("Sin permisos para asignarte el rol.", ephemeral=True)

# ═══════════════════════════════════════════════════════════════════════════════
# on_ready
# ═══════════════════════════════════════════════════════════════════════════════
@bot.event
async def on_ready():
    init_db()
    bot.add_view(VerificacionView())
    await bot.tree.sync()
    await bot.change_presence(
        activity=discord.Activity(type=discord.ActivityType.watching, name="el Reino Digital"))
    print(f"⚔️  Artemis Guard v2.5 | Guilds: {len(bot.guilds)}")

# ── XP por mensaje ────────────────────────────────────────────────────────────
@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild: return
    uid = message.author.id
    eco = get_eco(uid)
    nuevo_xp = eco["xp"] + random.randint(5, 15)
    nuevo_nivel = eco["nivel"]
    if nuevo_xp >= xp_para_nivel(nuevo_nivel):
        nuevo_xp -= xp_para_nivel(nuevo_nivel); nuevo_nivel += 1
        try:
            await message.channel.send(
                f"🏅 ¡{message.author.mention} subió al **Nivel {nuevo_nivel}**! ⚔️", delete_after=10)
        except Exception: pass
    set_eco(uid, xp=nuevo_xp, nivel=nuevo_nivel)
    await bot.process_commands(message)

# ── on_guild_join ─────────────────────────────────────────────────────────────
@bot.event
async def on_guild_join(guild: discord.Guild):
    registrar_evento("guild_join", f"{guild.name} ({guild.id})")
    canal = guild.system_channel or next(
        (c for c in guild.text_channels if c.permissions_for(guild.me).create_instant_invite), None)
    inv = None
    if canal:
        try: inv = await canal.create_invite(max_age=86400)
        except discord.Forbidden: pass
    try:
        z = await bot.fetch_user(ZYSCKO_ID)
        e = discord.Embed(title="⚔️ Nuevo servidor", color=0x00aaff, timestamp=datetime.utcnow())
        e.add_field(name="Servidor",  value=guild.name,              inline=True)
        e.add_field(name="Miembros",  value=str(guild.member_count), inline=True)
        if inv: e.add_field(name="Enlace", value=inv.url,            inline=False)
        await z.send(embed=e)
    except Exception: pass

# ── Eventos de miembros ───────────────────────────────────────────────────────
@bot.event
async def on_member_join(member: discord.Member):
    g = member.guild
    if member.id in LISTA_NEGRA:
        try:
            await member.ban(reason="Artemis Guard: lista negra")
            ch = get_tc_sw(g, "🔐")
            if ch:
                await ch.send(embed=discord.Embed(
                    title="🚫 BAN AUTOMÁTICO",
                    description=f"{member.mention} estaba en lista negra.",
                    color=0xff0000, timestamp=datetime.utcnow()))
        except discord.Forbidden: pass
        return

    sanciones = obtener_sanciones(member.id)
    if sanciones:
        staff = get_tc_sw(g, "🛡️") or get_tc(g, "staff-seguridad")
        if staff:
            lista = "\n".join(f"• **{s[0]}** — {s[1]}" for s in sanciones)
            await staff.send(embed=discord.Embed(
                title="⚠️ ALERTA: Integrante con sanciones",
                description=f"{member.mention} tiene {len(sanciones)} sanción(es):\n{lista}",
                color=0xff8c00, timestamp=datetime.utcnow()))

    bienvenida = get_tc_sw(g, "👋") or get_tc(g, "bienvenida")
    if bienvenida:
        e = discord.Embed(
            title="Acceso en proceso de verificación",
            description=f"{member.mention} ingresó. Ve a `#reglas` para verificarte.",
            color=0x00aaff, timestamp=datetime.utcnow())
        e.set_thumbnail(url=member.display_avatar.url)
        await bienvenida.send(embed=e)

@bot.event
async def on_member_remove(member: discord.Member):
    ch = get_tc_sw(member.guild, "🚪") or get_tc(member.guild, "salidas")
    if ch:
        await ch.send(embed=discord.Embed(
            title="Acceso revocado",
            description=f"**{member.name}** abandonó el servidor.",
            color=0x808080, timestamp=datetime.utcnow()))

# ── Logs de mensajes ──────────────────────────────────────────────────────────
@bot.event
async def on_message_delete(msg: discord.Message):
    if msg.author.bot or not msg.guild: return
    ch = get_tc_sw(msg.guild, "🔐") or get_tc(msg.guild, "logs-artemis")
    if not ch: return
    e = discord.Embed(title="🗑️ Mensaje eliminado", color=0xff4444, timestamp=datetime.utcnow())
    e.add_field(name="Autor", value=f"{msg.author.mention}", inline=True)
    e.add_field(name="Canal", value=msg.channel.mention,      inline=True)
    e.add_field(name="Contenido", value=msg.content[:1024] or "_vacío_", inline=False)
    await ch.send(embed=e)

@bot.event
async def on_message_edit(before: discord.Message, after: discord.Message):
    if before.author.bot or before.content == after.content or not before.guild: return
    ch = get_tc_sw(before.guild, "🔐") or get_tc(before.guild, "logs-artemis")
    if not ch: return
    e = discord.Embed(title="✏️ Mensaje editado", color=0xffaa00, timestamp=datetime.utcnow())
    e.add_field(name="Autor",   value=f"{before.author.mention}", inline=True)
    e.add_field(name="Canal",   value=before.channel.mention,      inline=True)
    e.add_field(name="Antes",   value=before.content[:512] or "_vacío_", inline=False)
    e.add_field(name="Después", value=after.content[:512] or "_vacío_",  inline=False)
    await ch.send(embed=e)

# ═══════════════════════════════════════════════════════════════════════════════
# IA — /preguntar + núcleos
# ═══════════════════════════════════════════════════════════════════════════════
async def responder_ia(interaction: discord.Interaction, clave: str, pregunta: str):
    modelos, nombre = MODELOS[clave]
    await interaction.response.defer()
    try:
        contenido, usado = llamar_ia(modelos, [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": pregunta}
        ])
        e = discord.Embed(description=contenido, color=0x2f3136)
        e.set_author(name=f"⚔️ Artemis Guard — Núcleo {nombre}")
        e.set_footer(text=f"{usado} | {pregunta[:60]}{'…' if len(pregunta)>60 else ''}")
        await interaction.followup.send(embed=e)
    except Exception as ex:
        await interaction.followup.send(f"**[ ERROR — {nombre} ]**\n`{ex}`")

@bot.tree.command(name="preguntar", description="Pregúntale a Artemis Guard (Gemini)")
@app_commands.describe(pregunta="Tu consulta")
async def slash_preguntar(interaction: discord.Interaction, pregunta: str):
    await responder_ia(interaction, "gemini", pregunta)

@bot.tree.command(name="gemini",   description="Núcleo Gemini Flash Lite")
@app_commands.describe(pregunta="Tu consulta")
async def slash_gemini(interaction: discord.Interaction, pregunta: str):
    await responder_ia(interaction, "gemini", pregunta)

@bot.tree.command(name="llama",    description="Núcleo Llama 3.3 70B")
@app_commands.describe(pregunta="Tu consulta")
async def slash_llama(interaction: discord.Interaction, pregunta: str):
    await responder_ia(interaction, "llama", pregunta)

@bot.tree.command(name="deepseek", description="Núcleo DeepSeek Chat")
@app_commands.describe(pregunta="Tu consulta")
async def slash_deepseek(interaction: discord.Interaction, pregunta: str):
    await responder_ia(interaction, "deepseek", pregunta)

@bot.tree.command(name="mistral",  description="Núcleo Mistral Small 3.1")
@app_commands.describe(pregunta="Tu consulta")
async def slash_mistral(interaction: discord.Interaction, pregunta: str):
    await responder_ia(interaction, "mistral", pregunta)

# ═══════════════════════════════════════════════════════════════════════════════
# MÓDULO DE GIFs (Estilo Nekotina)
# ═══════════════════════════════════════════════════════════════════════════════
async def gif_cmd(interaction: discord.Interaction, tipo: str, objetivo: discord.Member):
    if objetivo.id == interaction.user.id:
        await interaction.response.send_message("No puedes hacer eso contigo mismo.", ephemeral=True)
        return
    a, b = interaction.user.display_name, objetivo.display_name
    msg  = random.choice(MENSAJES_GIF[tipo]).format(a=f"**{a}**", b=f"**{b}**")
    gif  = random.choice(GIFS[tipo])
    e = discord.Embed(description=msg, color=0xff6b9d)
    e.set_image(url=gif)
    e.set_footer(text="Artemis Guard — Módulo Social")
    await interaction.response.send_message(embed=e)

@bot.tree.command(name="kiss",   description="Besa a alguien 💋")
@app_commands.describe(usuario="¿A quién?")
async def slash_kiss(interaction: discord.Interaction, usuario: discord.Member):
    await gif_cmd(interaction, "kiss", usuario)

@bot.tree.command(name="hug",    description="Abraza a alguien 🤗")
@app_commands.describe(usuario="¿A quién?")
async def slash_hug(interaction: discord.Interaction, usuario: discord.Member):
    await gif_cmd(interaction, "hug", usuario)

@bot.tree.command(name="slap",   description="Bofetea a alguien 👋")
@app_commands.describe(usuario="¿A quién?")
async def slash_slap(interaction: discord.Interaction, usuario: discord.Member):
    await gif_cmd(interaction, "slap", usuario)

@bot.tree.command(name="pat",    description="Haz pat a alguien 🤚")
@app_commands.describe(usuario="¿A quién?")
async def slash_pat(interaction: discord.Interaction, usuario: discord.Member):
    await gif_cmd(interaction, "pat", usuario)

@bot.tree.command(name="kill",   description="Elimina a alguien ⚔️")
@app_commands.describe(usuario="¿A quién?")
async def slash_kill(interaction: discord.Interaction, usuario: discord.Member):
    await gif_cmd(interaction, "kill", usuario)

@bot.tree.command(name="cuddle", description="Acurrúcate con alguien 🥰")
@app_commands.describe(usuario="¿A quién?")
async def slash_cuddle(interaction: discord.Interaction, usuario: discord.Member):
    await gif_cmd(interaction, "cuddle", usuario)

# ═══════════════════════════════════════════════════════════════════════════════
# ECONOMÍA Y ROLES SOCIALES
# ═══════════════════════════════════════════════════════════════════════════════
@bot.tree.command(name="work", description="Trabaja y gana monedas 💼")
async def slash_work(interaction: discord.Interaction):
    uid = interaction.user.id
    eco = get_eco(uid)
    ahora = datetime.utcnow()
    if eco["ultimo_work"]:
        ultimo = datetime.fromisoformat(eco["ultimo_work"])
        restante = timedelta(hours=1) - (ahora - ultimo)
        if restante.total_seconds() > 0:
            mins = int(restante.total_seconds() // 60)
            await interaction.response.send_message(
                f"⏳ Ya trabajaste. Vuelve en **{mins} minutos**.", ephemeral=True); return
    ganancia = random.randint(50, 200)
    set_eco(uid, dinero=eco["dinero"] + ganancia, ultimo_work=ahora.isoformat())
    trabajos = [
        "programaste un bot", "vendiste mods de servidor", "enseñaste programación",
        "diseñaste logos", "moderaste un servidor grande", "escribiste código para un cliente",
    ]
    await interaction.response.send_message(
        f"💼 **{interaction.user.display_name}** {random.choice(trabajos)} y ganó **{ganancia} 🪙**.")

@bot.tree.command(name="daily", description="Recoge tu recompensa diaria 🎁")
async def slash_daily(interaction: discord.Interaction):
    uid = interaction.user.id
    eco = get_eco(uid)
    ahora = datetime.utcnow()
    if eco["ultimo_daily"]:
        ultimo = datetime.fromisoformat(eco["ultimo_daily"])
        if ahora - ultimo < timedelta(hours=24):
            horas = 24 - int((ahora - ultimo).total_seconds() // 3600)
            await interaction.response.send_message(
                f"⏳ Ya recogiste tu daily. Vuelve en **{horas}h**.", ephemeral=True); return
    recompensa = random.randint(100, 500)
    set_eco(uid, dinero=eco["dinero"] + recompensa, ultimo_daily=ahora.isoformat())
    await interaction.response.send_message(
        f"🎁 **{interaction.user.display_name}** recogió su recompensa diaria: **{recompensa} 🪙**!")

@bot.tree.command(name="profile", description="Ve tu perfil 🏅")
@app_commands.describe(usuario="Usuario a ver (vacío = tú)")
async def slash_profile(interaction: discord.Interaction, usuario: discord.Member = None):
    target = usuario or interaction.user
    eco    = get_eco(target.id)
    pareja = get_matrimonio(target.id)
    e = discord.Embed(title=f"⚔️ Perfil — {target.display_name}", color=0x2f3136,
                      timestamp=datetime.utcnow())
    e.set_thumbnail(url=target.display_avatar.url)
    e.add_field(name="💰 Dinero",  value=f"{eco['dinero']} 🪙",    inline=True)
    e.add_field(name="✨ XP",      value=f"{eco['xp']}",           inline=True)
    e.add_field(name="🏅 Nivel",   value=str(eco['nivel']),        inline=True)
    if pareja:
        try:
            par = await bot.fetch_user(pareja)
            e.add_field(name="💍 Casado/a con", value=par.display_name, inline=False)
        except Exception: pass
    e.set_footer(text="Artemis Guard v2.5")
    await interaction.response.send_message(embed=e)

@bot.tree.command(name="rank", description="Top 5 usuarios por XP 🏆")
async def slash_rank(interaction: discord.Interaction):
    await interaction.response.defer()
    top = top_xp(5)
    if not top:
        await interaction.followup.send("No hay datos de ranking aún."); return
    e = discord.Embed(title="🏆 Ranking de XP", color=0xf1c40f, timestamp=datetime.utcnow())
    medallas = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    for i, (uid, xp, nivel) in enumerate(top):
        try:
            u = await bot.fetch_user(uid)
            nombre = u.display_name
        except Exception:
            nombre = f"Usuario {uid}"
        e.add_field(name=f"{medallas[i]} {nombre}", value=f"Nivel {nivel} · {xp} XP", inline=False)
    e.set_footer(text="Artemis Guard v2.5")
    await interaction.followup.send(embed=e)

@bot.tree.command(name="marry", description="Propón matrimonio a alguien 💍")
@app_commands.describe(usuario="¿A quién?")
async def slash_marry(interaction: discord.Interaction, usuario: discord.Member):
    u1, u2 = interaction.user, usuario
    if u2.bot:
        await interaction.response.send_message("No puedes casarte con un bot.", ephemeral=True); return
    if u1.id == u2.id:
        await interaction.response.send_message("No puedes casarte contigo mismo.", ephemeral=True); return
    if get_matrimonio(u1.id):
        await interaction.response.send_message("Ya estás casado/a. Usa `/divorce` primero.", ephemeral=True); return
    if get_matrimonio(u2.id):
        await interaction.response.send_message(f"{u2.display_name} ya está casado/a.", ephemeral=True); return
    crear_matrimonio(u1.id, u2.id)
    await interaction.response.send_message(
        f"💍 **{u1.display_name}** y **{u2.display_name}** ahora están casados. ¡Felicidades! ❤️")

@bot.tree.command(name="divorce", description="Divorciarse 💔")
async def slash_divorce(interaction: discord.Interaction):
    uid = interaction.user.id
    pareja = get_matrimonio(uid)
    if not pareja:
        await interaction.response.send_message("No estás casado/a.", ephemeral=True); return
    borrar_matrimonio(uid)
    await interaction.response.send_message(
        f"💔 **{interaction.user.display_name}** se divorció. El amor es efímero.")

# ═══════════════════════════════════════════════════════════════════════════════
# /configurar_total — Motor de Construcción
# ═══════════════════════════════════════════════════════════════════════════════
PROMPT_ESTRUCTURA = (
    'Eres un arquitecto de servidores Discord. El servidor es para: "{plantilla}".\n\n'
    "Responde SOLO con JSON válido, sin markdown ni texto extra:\n"
    '{{"categorias":[{{"nombre":"NOMBRE MAYUSC","texto":["canal-uno"],'
    '"voz":[{{"nombre":"Nombre Voz","limite":0}}]}}],'
    '"roles":[{{"nombre":"NombreRol","color":"0x3498db","hoist":true}}]}}\n\n'
    "Reglas: 3-5 categorías (no incluyas STAFF SEGURIDAD). "
    "Primera categoría: INFORMACION con canales: reglas, bienvenida, anuncios. "
    "Canales texto en minúsculas con guiones. 3-5 roles temáticos (no Staff ni Verificado). "
    'Plantilla: "{plantilla}"'
)

def parsear_json(txt: str) -> dict | None:
    txt = txt.strip()
    if txt.startswith("```"):
        lineas = txt.split("\n")
        txt = "\n".join(lineas[1:(-1 if lineas[-1].strip()=="```" else len(lineas))])
    try: return json.loads(txt)
    except Exception:
        i, j = txt.find("{"), txt.rfind("}")+1
        if i != -1 and j > i:
            try: return json.loads(txt[i:j])
            except Exception: pass
    return None

def plantilla_estandar_zyscko() -> dict:
    """Plantilla local garantizada cuando toda la IA falla."""
    return {
        "categorias": [
            {
                "nombre": "INFORMACION",
                "texto":  ["reglas", "bienvenida", "anuncios", "acerca-de-artemis"],
                "voz":    []
            },
            {
                "nombre": "SOCIAL",
                "texto":  ["chat-general", "off-topic", "salidas"],
                "voz":    [{"nombre": "Sala General", "limite": 0}]
            },
            {
                "nombre": "GAMING",
                "texto":  ["gaming-general", "clips"],
                "voz":    [
                    {"nombre": "Duos",   "limite": 2},
                    {"nombre": "Trios",  "limite": 3},
                    {"nombre": "Squads", "limite": 4},
                ]
            },
            {
                "nombre": "ECONOMIA",
                "texto":  ["economia-general", "rank"],
                "voz":    []
            },
        ],
        "roles": [
            {"nombre": "VIP",       "color": "0xf1c40f", "hoist": True},
            {"nombre": "Miembro",   "color": "0x3498db", "hoist": False},
            {"nombre": "Novato",    "color": "0x95a5a6", "hoist": False},
        ]
    }

@bot.tree.command(name="configurar_total", description="IA diseña y construye el servidor completo")
@app_commands.describe(
    plantilla="Describe tu servidor (ej: 'Clan de Valorant')",
    estilo_fuente="Estilo visual: Sans, Bold, Mono (vacío = normal)"
)
@app_commands.choices(estilo_fuente=[
    app_commands.Choice(name="Sans (𝖲𝖠𝖭𝖲)",   value="sans"),
    app_commands.Choice(name="Bold (𝗕𝗢𝗟𝗗)",   value="bold"),
    app_commands.Choice(name="Mono (𝙼𝙾𝙽𝙾)",   value="mono"),
    app_commands.Choice(name="Normal (texto)", value=""),
])
async def configurar_total(
    interaction: discord.Interaction,
    plantilla: str,
    estilo_fuente: str = "sans"
):
    if not tiene_poder(interaction):
        await interaction.response.send_message(ACCESO_DENEGADO, ephemeral=True); return

    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild; yo = guild.me
    creados = []; errores = []
    estilo = estilo_fuente.lower()

    progreso = await interaction.followup.send(
        "🧠 **Artemis Guard v2.5** — Diseñando el servidor con IA...", ephemeral=True)

    # ── Generar estructura (IA con 3 intentos → plantilla local si todo falla) ──
    modelo_usado = "plantilla-local-zyscko"
    estructura   = None

    try:
        contenido, modelo_usado = llamar_ia(GEMINI_MODELOS, [
            {"role": "system", "content": "Responde SOLO con JSON válido."},
            {"role": "user",   "content": PROMPT_ESTRUCTURA.format(plantilla=plantilla)}
        ])
        estructura = parsear_json(contenido)
    except Exception:
        pass

    if not estructura:
        estructura   = plantilla_estandar_zyscko()
        modelo_usado = "plantilla-local-zyscko"
        await progreso.edit(content="⚙️ IA no disponible — usando Plantilla Zyscko garantizada...")
    else:
        await progreso.edit(content="⚙️ Estructura IA generada. Aplicando diseño visual...")

    # ── Roles base ────────────────────────────────────────────────────────────
    async def make_role(nombre, color, hoist):
        r = get_role(guild, nombre)
        if not r:
            r = await guild.create_role(name=nombre, color=discord.Color(color), hoist=hoist)
            creados.append(f"Rol `{nombre}`"); await asyncio.sleep(0.8)
        return r

    rol_v = await make_role("Verificado", 0x2ecc71, False)
    rol_s = await make_role("Staff",      0xe74c3c, True)

    for rd in estructura.get("roles", []):
        nom = rd.get("nombre","").strip()
        if not nom or get_role(guild, nom): continue
        try:
            await guild.create_role(name=nom, color=discord.Color(int(rd.get("color","0x3498db"),16)),
                                    hoist=bool(rd.get("hoist",False)))
            creados.append(f"Rol `{nom}`"); await asyncio.sleep(0.8)
        except Exception as ex: errores.append(f"Rol {nom}: {ex}")

    ow_pub = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        rol_v:              discord.PermissionOverwrite(view_channel=True),
        yo:                 discord.PermissionOverwrite(view_channel=True, send_messages=True),
    }
    ow_reg = {
        guild.default_role: discord.PermissionOverwrite(view_channel=True,  send_messages=False),
        rol_v:              discord.PermissionOverwrite(view_channel=True,  send_messages=False),
        yo:                 discord.PermissionOverwrite(view_channel=True,  send_messages=True),
    }
    ow_stf = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        rol_s:              discord.PermissionOverwrite(view_channel=True,  send_messages=True),
        yo:                 discord.PermissionOverwrite(view_channel=True,  send_messages=True),
    }

    canal_reglas_obj = None

    # ── Categorías temáticas ──────────────────────────────────────────────────
    for cat_d in estructura.get("categorias", []):
        nombre_cat = formato_categoria(cat_d.get("nombre","GENERAL"), estilo)
        try:
            cat = discord.utils.get(guild.categories, name=nombre_cat)
            if not cat:
                cat = await guild.create_category(nombre_cat, overwrites=ow_pub)
                creados.append(f"Categoría `{nombre_cat}`"); await asyncio.sleep(0.8)
        except Exception as ex: errores.append(f"Cat {nombre_cat}: {ex}"); continue

        for tc in cat_d.get("texto", []):
            es_reg = tc.strip().lower() == "reglas"
            disp   = formato_canal(tc, estilo)
            if any(c.name == disp for c in guild.text_channels): continue
            try:
                ch = await guild.create_text_channel(disp, category=cat,
                                                     overwrites=ow_reg if es_reg else ow_pub)
                creados.append(f"#{disp}")
                if es_reg: canal_reglas_obj = ch
                await asyncio.sleep(0.8)
            except Exception as ex: errores.append(f"#{tc}: {ex}")

        for vc in cat_d.get("voz", []):
            nom_vc = vc.get("nombre","Sala")
            lim    = limite_voz(nom_vc) or int(vc.get("limite",0))
            suf    = f"({lim})" if lim else ""
            disp   = formato_canal(nom_vc, estilo, suf)
            if any(c.name == disp for c in guild.voice_channels): continue
            try:
                await guild.create_voice_channel(disp, category=cat,
                                                  user_limit=lim, overwrites=ow_pub)
                creados.append(f"🔊 {disp}"); await asyncio.sleep(0.8)
            except Exception as ex: errores.append(f"Voz {nom_vc}: {ex}")

    # ── STAFF SEGURIDAD (siempre) ─────────────────────────────────────────────
    nom_cat_stf = formato_categoria("STAFF SEGURIDAD", estilo)
    cat_stf = discord.utils.get(guild.categories, name=nom_cat_stf)
    if not cat_stf:
        cat_stf = await guild.create_category(nom_cat_stf, overwrites=ow_stf)
        creados.append(f"Categoría `{nom_cat_stf}` (privada)"); await asyncio.sleep(0.8)

    for sc in ["logs-artemis", "reportes", "chat-admin"]:
        disp = formato_canal(sc, estilo)
        if any(c.name == disp for c in guild.text_channels): continue
        try:
            await guild.create_text_channel(disp, category=cat_stf, overwrites=ow_stf)
            creados.append(f"#{disp}"); await asyncio.sleep(0.8)
        except Exception as ex: errores.append(f"#{sc}: {ex}")

    # ── Canal Acerca de Artemis ───────────────────────────────────────────────
    disp_acerca = formato_canal("acerca-de-artemis", estilo)
    if not any(c.name == disp_acerca for c in guild.text_channels):
        try:
            cat_info = discord.utils.get(guild.categories, name=formato_categoria("INFORMACION", estilo))
            ch_acerca = await guild.create_text_channel(
                disp_acerca, category=cat_info or cat_stf, overwrites=ow_reg)
            creados.append(f"#{disp_acerca}"); await asyncio.sleep(0.8)
            e_cr = discord.Embed(title="⚔️ Artemis Guard v2.5", color=0x2f3136, timestamp=datetime.utcnow())
            e_cr.add_field(name="👑 Creador Supremo", value="**Zyscko (Emmanuel)**",      inline=False)
            e_cr.add_field(name="🤖 Sistema",         value="Artemis Guard v2.5",         inline=True)
            e_cr.add_field(name="🔧 Funciones",
                value="Moderación IA · Antiraid · Arquitectura de Servidores\n"
                      "Multi-Núcleo: Gemini · Llama · DeepSeek · Mistral\n"
                      "Economía · GIFs · Matrimonios · Ranking",          inline=False)
            e_cr.add_field(name="🔜 Próximamente",    value="Música y TTS",               inline=False)
            e_cr.set_footer(text="El sistema es la ley.")
            await ch_acerca.send(embed=e_cr)
        except Exception as ex: errores.append(f"Canal acerca: {ex}")

    # ── Reglas + botón ────────────────────────────────────────────────────────
    if canal_reglas_obj:
        e_reg = discord.Embed(
            title="⚔️ Leyes del Reino Digital",
            description=(
                f"**Servidor:** {plantilla}\n\n"
                "**1.** Respeto entre todos.\n**2.** Sin spam ni publicidad.\n"
                "**3.** Sigue las instrucciones del Staff.\n**4.** El incumplimiento conlleva sanción.\n\n"
                "Presiona el botón para confirmar tu aceptación y obtener acceso."
            ),
            color=0x2f3136, timestamp=datetime.utcnow())
        e_reg.set_footer(text="Artemis Guard v2.5 — Verificación")
        await canal_reglas_obj.send(embed=e_reg, view=VerificacionView())
        creados.append("📋 Embed de reglas + botón")

    # ── DM a Zyscko ───────────────────────────────────────────────────────────
    try:
        z = await bot.fetch_user(ZYSCKO_ID)
        e_dm = discord.Embed(title="⚔️ /configurar_total usado", color=0x00aaff, timestamp=datetime.utcnow())
        e_dm.add_field(name="Servidor",      value=f"{guild.name} (`{guild.id}`)",          inline=False)
        e_dm.add_field(name="Ejecutado por", value=f"{interaction.user} (`{interaction.user.id}`)", inline=False)
        e_dm.add_field(name="Plantilla",     value=plantilla,                               inline=False)
        e_dm.add_field(name="Estilo",        value=estilo or "normal",                      inline=True)
        e_dm.add_field(name="Elementos",     value=str(len(creados)),                       inline=True)
        e_dm.add_field(name="Modelo IA",     value=modelo_usado,                            inline=True)
        await z.send(embed=e_dm)
    except Exception: pass

    # ── Resumen ───────────────────────────────────────────────────────────────
    registrar_evento("configurar_total", f"{plantilla} | {len(creados)} elementos")
    resumen = "\n".join(f"• {c}" for c in creados) or "Nada nuevo creado."
    if errores: resumen += "\n\n⚠️ Errores:\n" + "\n".join(f"• {e}" for e in errores)
    e_fin = discord.Embed(
        title="⚔️ Servidor construido — Artemis Guard v2.5",
        description=f"**Plantilla:** {plantilla}\n**Estilo:** {estilo or 'normal'}\n\n{resumen}",
        color=0x2f3136, timestamp=datetime.utcnow())
    e_fin.set_footer(text=f"{len(creados)} elementos creados")
    await progreso.edit(content=None, embed=e_fin)

# ═══════════════════════════════════════════════════════════════════════════════
# /setup (legacy)
# ═══════════════════════════════════════════════════════════════════════════════
@bot.tree.command(name="setup", description="Crea los canales básicos de seguridad")
@app_commands.checks.has_permissions(administrator=True)
async def setup(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    g = interaction.guild; created = []
    for nombre in ["bienvenida", "salidas", "logs-artemis"]:
        if not get_tc(g, nombre):
            await g.create_text_channel(nombre); created.append(nombre)
            await asyncio.sleep(0.8)
    if not get_tc(g, "staff-seguridad"):
        ow = {g.default_role: discord.PermissionOverwrite(view_channel=False),
              g.me:           discord.PermissionOverwrite(view_channel=True, send_messages=True)}
        await g.create_text_channel("staff-seguridad", overwrites=ow)
        created.append("staff-seguridad")
    res = ("Creados:\n" + "\n".join(f"• `#{c}`" for c in created)) if created else "Todo ya existía."
    await interaction.followup.send(embed=discord.Embed(title="⚔️ Setup", description=res, color=0x2f3136), ephemeral=True)

# ═══════════════════════════════════════════════════════════════════════════════
# ARRANQUE
# ═══════════════════════════════════════════════════════════════════════════════
bot.run(TOKEN)
