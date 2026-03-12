import os, sqlite3, json, asyncio, random, io
from datetime import datetime, timedelta
import discord
from discord import app_commands
from discord.ext import commands
from openai import OpenAI
import aiohttp
from PIL import Image, ImageOps, ImageEnhance

# ═══════════════════════════════════════════════════════════════════════════════
# CREDENCIALES Y CONSTANTES
# ═══════════════════════════════════════════════════════════════════════════════
TOKEN     = os.environ['DISCORD_TOKEN']
AI_KEY    = os.environ['OPENROUTER_API_KEY']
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

# ── Defensa del creador ───────────────────────────────────────────────────────
_PALABRAS_CREADOR  = ["zyscko", "emmanuel"]
_PALABRAS_INSULTO  = [
    "idiota","estupido","estúpido","imbecil","imbécil","tonto","maldito","hdp",
    "gilipollas","bastardo","inutil","inútil","pendejo","moron","idiot","stupid",
    "dumb","hate","trash","loser","odio","basura","asco",
]

# ── Estado de trolls ──────────────────────────────────────────────────────────
TROLL_ESTADOS: dict[int, str]           = {}  # uid -> tipo
TROLL_TASKS:   dict[int, asyncio.Task]  = {}  # uid -> task (infinite-typing)

# ═══════════════════════════════════════════════════════════════════════════════
# MOTOR DE FUENTES VISUALES
# ═══════════════════════════════════════════════════════════════════════════════
_OFFSETS = {
    "sans": {"U": 0x1D5A0-ord('A'), "D": 0x1D7E2-ord('0')},
    "bold": {"U": 0x1D400-ord('A'), "D": 0x1D7CE-ord('0')},
    "mono": {"U": 0x1D670-ord('A'), "D": 0x1D7F6-ord('0')},
}
def aplicar_fuente(s: str, estilo: str) -> str:
    off = _OFFSETS.get(estilo.lower())
    if not off: return s
    r = []
    for c in s.upper():
        if 'A' <= c <= 'Z': r.append(chr(ord(c)+off["U"]))
        elif '0' <= c <= '9': r.append(chr(ord(c)+off["D"]))
        else: r.append(c)
    return ''.join(r)

_EMOJI_MAP = [
    (["regla","rule"],                       "📝"),
    (["bienvenid","welcome"],                "👋"),
    (["anunci","news","aviso"],              "📢"),
    (["log","audit","registro"],             "🔐"),
    (["report","denuncia"],                  "📋"),
    (["admin","staff","mod"],                "🛡️"),
    (["chat","general","habla"],             "💬"),
    (["gaming","game","jueg"],               "🎮"),
    (["musica","music","song"],              "🎵"),
    (["duo","dúo","trio","trío","squad"],    "👥"),
    (["trade","trading","invers","bolsa"],   "📈"),
    (["crypto","nft","token"],               "🪙"),
    (["arte","art","diseño"],                "🎨"),
    (["rol","roleplay","lore"],              "🎭"),
    (["minecraft","build"],                  "⛏️"),
    (["valorant","fps","shooter"],           "🎯"),
    (["salida","exit","adiós"],              "🚪"),
    (["acerca","about","bot","artemis"],     "🤖"),
    (["evento","torneo"],                    "🏆"),
    (["econom","dinero","work"],             "💰"),
    (["rank","perfil","profile"],            "🏅"),
    (["off","random"],                       "🌀"),
    (["clips","media","foto"],               "📸"),
]
def emoji_para(n: str) -> str:
    nl = n.lower()
    for kws, em in _EMOJI_MAP:
        if any(k in nl for k in kws): return em
    return "💠"

def formato_canal(nombre: str, estilo: str = "", extra: str = "") -> str:
    em = emoji_para(nombre)
    st = aplicar_fuente(nombre.replace("-"," ").replace("_"," "), estilo) if estilo \
         else nombre.lower().replace(" ","-")
    return f"{em} | {st}{(' '+extra.strip()) if extra.strip() else ''}"

def formato_categoria(nombre: str, estilo: str = "") -> str:
    return aplicar_fuente(nombre.upper(), estilo) if estilo else nombre.upper()

def limite_voz(n: str) -> int:
    nl = n.lower()
    if "duo" in nl or "dúo" in nl: return 2
    if "trio" in nl or "trío" in nl: return 3
    if "squad" in nl or "team" in nl: return 4
    return 0

# ═══════════════════════════════════════════════════════════════════════════════
# BASE DE DATOS
# ═══════════════════════════════════════════════════════════════════════════════
DB = "artemis.db"
def init_db():
    con = sqlite3.connect(DB)
    con.executescript("""
        CREATE TABLE IF NOT EXISTS sanciones(id INTEGER PRIMARY KEY AUTOINCREMENT,
            id_usuario INTEGER,tipo TEXT,motivo TEXT,moderador INTEGER,fecha TEXT);
        CREATE TABLE IF NOT EXISTS eventos(id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT,detalle TEXT,fecha TEXT);
        CREATE TABLE IF NOT EXISTS economia(id_usuario INTEGER PRIMARY KEY,
            dinero INTEGER DEFAULT 0,xp INTEGER DEFAULT 0,nivel INTEGER DEFAULT 0,
            ultimo_daily TEXT DEFAULT '',ultimo_work TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS matrimonios(id_usuario1 INTEGER PRIMARY KEY,
            id_usuario2 INTEGER,fecha TEXT);
    """)
    con.commit(); con.close()

def _con(): return sqlite3.connect(DB)

def get_eco(uid):
    con=_con(); row=con.execute(
        "SELECT dinero,xp,nivel,ultimo_daily,ultimo_work FROM economia WHERE id_usuario=?",(uid,)).fetchone()
    con.close()
    return dict(zip(["dinero","xp","nivel","ultimo_daily","ultimo_work"],row)) \
           if row else {"dinero":0,"xp":0,"nivel":0,"ultimo_daily":"","ultimo_work":""}

def set_eco(uid,**kw):
    con=_con(); con.execute("INSERT OR IGNORE INTO economia(id_usuario) VALUES(?)",(uid,))
    sets=", ".join(f"{k}=?" for k in kw)
    con.execute(f"UPDATE economia SET {sets} WHERE id_usuario=?",(*kw.values(),uid))
    con.commit(); con.close()

def obtener_sanciones(uid):
    con=_con(); r=con.execute("SELECT tipo,motivo,fecha FROM sanciones WHERE id_usuario=?",(uid,)).fetchall()
    con.close(); return r

def registrar_evento(tipo,detalle):
    con=_con(); con.execute("INSERT INTO eventos(tipo,detalle,fecha) VALUES(?,?,?)",
        (tipo,detalle,datetime.utcnow().isoformat()))
    con.commit(); con.close()

def top_xp(limit=5):
    con=_con(); r=con.execute("SELECT id_usuario,xp,nivel FROM economia ORDER BY xp DESC LIMIT?",(limit,)).fetchall()
    con.close(); return r

def get_matrimonio(uid):
    con=_con(); r=con.execute(
        "SELECT id_usuario2 FROM matrimonios WHERE id_usuario1=? "
        "UNION SELECT id_usuario1 FROM matrimonios WHERE id_usuario2=?",(uid,uid)).fetchone()
    con.close(); return r[0] if r else None

def crear_matrimonio(u1,u2):
    con=_con(); con.execute("INSERT OR REPLACE INTO matrimonios(id_usuario1,id_usuario2,fecha) VALUES(?,?,?)",
        (u1,u2,datetime.utcnow().isoformat()))
    con.commit(); con.close()

def borrar_matrimonio(uid):
    con=_con(); con.execute("DELETE FROM matrimonios WHERE id_usuario1=? OR id_usuario2=?",(uid,uid))
    con.commit(); con.close()

# ═══════════════════════════════════════════════════════════════════════════════
# GIFs POR ACCIÓN (16 acciones)
# ═══════════════════════════════════════════════════════════════════════════════
GIFS = {
    "kiss":      ["https://media.tenor.com/DN5gVGo0FwcAAAAC/anime-kiss.gif",
                  "https://media.tenor.com/f_xIFRSwQzMAAAAC/kiss-anime.gif"],
    "hug":       ["https://media.tenor.com/cbMHBVbBFGEAAAAC/hug-anime.gif",
                  "https://media.tenor.com/od_jKCrVoAoAAAAC/anime-hug.gif"],
    "slap":      ["https://media.tenor.com/CdFstDBOhEoAAAAC/anime-slap.gif",
                  "https://media.tenor.com/BWHiSoTlcC4AAAAC/slap-anime.gif"],
    "kill":      ["https://media.tenor.com/9rMhNGCfaIQAAAAC/anime-sword.gif",
                  "https://media.tenor.com/8hLxwvdMBAsAAAAC/anime-kill.gif"],
    "pat":       ["https://media.tenor.com/xCMnlv_G4-MAAAAC/anime-pat.gif",
                  "https://media.tenor.com/RsOAjqhJlZIAAAAC/pat-anime.gif"],
    "cuddle":    ["https://media.tenor.com/7EaQ9yGG4XIAAAAC/anime-cuddle.gif",
                  "https://media.tenor.com/DI5EpQjAevAAAAAC/cuddle-anime.gif"],
    "bite":      ["https://media.tenor.com/evHWMHFjF5EAAAAC/anime-bite.gif",
                  "https://media.tenor.com/KVRfGWDrTGIAAAAC/anime-bite.gif"],
    "punch":     ["https://media.tenor.com/oeKYjMHnTkEAAAAC/anime-punch.gif",
                  "https://media.tenor.com/1oMDjLxC0NMAAAAC/punch-anime.gif"],
    "dance":     ["https://media.tenor.com/2tCgUYRvNaAAAAAC/anime-dance.gif",
                  "https://media.tenor.com/ODFON8EKtRoAAAAC/anime-dancing.gif"],
    "highfive":  ["https://media.tenor.com/I3IbDQZQfEMAAAAC/high-five-anime.gif",
                  "https://media.tenor.com/cDK3LDLRrBIAAAAC/anime-high-five.gif"],
    "poke":      ["https://media.tenor.com/bfDLHFzQSRcAAAAC/poke-anime.gif",
                  "https://media.tenor.com/gOjNekrZYxIAAAAC/anime-poke.gif"],
    "stare":     ["https://media.tenor.com/0ySaGLxH5F0AAAAC/anime-stare.gif",
                  "https://media.tenor.com/Ud0JBpCXrHkAAAAC/stare-anime.gif"],
    "lick":      ["https://media.tenor.com/VoKqnkHnqj8AAAAC/anime-lick.gif",
                  "https://media.tenor.com/TGkH-0U1H74AAAAC/lick-anime.gif"],
    "cry":       ["https://media.tenor.com/a9KCqYQhqjkAAAAC/anime-crying.gif",
                  "https://media.tenor.com/y2lGxFJOi6UAAAAC/cry-anime.gif"],
    "wave":      ["https://media.tenor.com/vA1abPBCHCYAAAAC/anime-wave.gif",
                  "https://media.tenor.com/MNJiWWGxDmkAAAAC/wave-anime.gif"],
    "blush":     ["https://media.tenor.com/pqBpEg4ScbAAAAAC/anime-blush.gif",
                  "https://media.tenor.com/GE4XJZE5AQMAAAAC/blush-anime.gif"],
}
MSG_SOCIAL = {
    "kiss":     ["{a} le dio un beso a {b} 💋❤️",    "¡{a} besó a {b}! 😘",            "{a} y {b} se besaron ❤️‍🔥"],
    "hug":      ["{a} abrazó a {b} fuerte 🤗",        "¡{a} le dio un abrazo a {b}! 💛", "{a} envuelve a {b} 🫂"],
    "slap":     ["{a} cachetó a {b} 👋💥",            "¡{a} le dio una bofetada a {b}!",  "{a} ELIMINÓ la cara de {b} 🤚"],
    "kill":     ["{a} eliminó a {b} ⚔️💀",            "RIP {b}, caíste ante {a} ☠️",     "¡{a} ejecutó a {b}! 🗡️"],
    "pat":      ["{a} le hace pat a {b} 🥰",           "¡{a} cuida a {b} con cariño! 💕",  "{a} palmaditas a {b} 🤚✨"],
    "cuddle":   ["{a} y {b} se acurrucan 🥰",          "{a} no suelta a {b} 🫶",           "{a} abraza a {b} muy fuerte 💤"],
    "bite":     ["{a} mordió a {b} 🦷😤",              "¡{a} le pegó un mordisco a {b}!",  "{a} atacó a {b} con los dientes 😈"],
    "punch":    ["{a} le dio un puñetazo a {b} 👊💥",  "¡{a} golpeó a {b}!",              "{a} noqueó a {b} 🥊"],
    "dance":    ["{a} y {b} bailan juntos 💃🕺",        "¡{a} invitó a {b} a bailar! 🎵",   "{a} y {b} on fire 🔥"],
    "highfive": ["{a} y {b}: ¡choca esos cinco! ✋",    "¡{a} le dio un high-five a {b}!",  "¡Equipo! {a} + {b} ✋"],
    "poke":     ["{a} pinchó a {b} 👆",                "¡{a} molestó a {b}!",              "¿{b}? ¿Estás ahí? — {a} 👉"],
    "stare":    ["{a} mira fijamente a {b} 👀",         "{b} siente los ojos de {a} 😳",    "El silencio de {a} asusta a {b} 🫢"],
    "lick":     ["{a} lamió a {b} 👅",                  "¡{a} atacó a {b} con la lengua!",   "{b} no sabe qué hacer con {a} 😳"],
    "cry":      ["{a} llora por {b} 😭",                "{b} hizo llorar a {a} 💔",          "Las lágrimas de {a} son tu culpa, {b} 😢"],
    "wave":     ["{a} le saluda a {b} 👋",              "¡{a} le dice hola a {b}! 🖐️",      "{a} y {b}: ¡buenas! 😄"],
    "blush":    ["{a} se ruborizó por {b} 😊💕",        "{b} hizo que {a} se pusiera rojo/a 🌸", "{a} y {b}: momento tierno 🌺"],
}

# ═══════════════════════════════════════════════════════════════════════════════
# COMENTARIOS SARCÁSTICOS PARA LOGS
# ═══════════════════════════════════════════════════════════════════════════════
SAR_EDIT  = ["Oh vaya, alguien se arrepintió. Registrado.", "¿Cambiando la historia? Clásico.",
             "Revisión detectada. Nada se pierde aquí.", "Edición nerviosa captada. 📸"]
SAR_DEL   = ["Demasiado tarde. Ya está en mis registros.", "¿Borrarlo? Qué ingenuo.",
             "Mensaje eliminado, pero nunca olvidado.", "RIP mensaje. Yo lo recordaré."]
SAR_VOICE = ["Movimiento táctico registrado.", "Nueva posición adoptada.",
             "¿Huyendo de alguien? Sospechoso.", "Cambio de sala. Interesante."]
SAR_NICK  = ["¿Crisis de identidad? Registrado.", "Nuevo alias... misma persona.",
             "Reinvención detectada. Original.", "Cambio de apodo archivado."]
SAR_ROLE  = ["Ascenso detectado. El poder corrompe, dicen.", "Nuevo rol creado. La jerarquía crece.",
             "Rol eliminado. El ciclo continúa.", "Cambios de jerarquía registrados."]

# ═══════════════════════════════════════════════════════════════════════════════
# AYUDA — DATOS POR CATEGORÍA
# ═══════════════════════════════════════════════════════════════════════════════
HELP_CATS = {
    "🤖 Inteligencia Artificial": [
        "`/preguntar` — Pregúntale a Gemini con estilo elegante",
        "`/gemini` `/llama` `/deepseek` `/mistral` — Núcleos de IA directos",
    ],
    "🎭 Interacción Social": [
        "`/social [acción] @user` — 16 acciones: kiss, hug, slap, kill, pat, cuddle,",
        "bite, punch, dance, highfive, poke, stare, lick, cry, wave, blush",
    ],
    "😈 Módulo Troll": [
        "`/troll @user [tipo]` — Tipos: anti-delete, infinite-typing,",
        "reverse-card, fake-ban, repetidor, detener",
    ],
    "💰 Economía": [
        "`/work` — Trabaja (cooldown 1h) · `/daily` — Recompensa diaria",
        "`/rob @user` — Robar monedas · `/profile` `/rank`",
        "`/marry @user` — Casarse · `/divorce` — Divorciarse",
    ],
    "🖼️ Utilidad": [
        "`/canvas [filtro] @user` — Filtros: invert, grayscale, sepia",
        "`/limpieza_total` — Borra 100 mensajes (solo Zyscko)",
        "`/help` — Este menú",
    ],
    "🛡️ Moderación": [
        "`/setup` — Canales básicos de seguridad",
        "`/setup_comunidad` — Estructura completa del servidor",
        "`/configurar_total [plantilla] [estilo]` — IA diseña el servidor",
    ],
}

# ═══════════════════════════════════════════════════════════════════════════════
# BOT
# ═══════════════════════════════════════════════════════════════════════════════
intents = discord.Intents.default()
intents.message_content = True
intents.members         = True
intents.guilds          = True
bot = commands.Bot(command_prefix="!", intents=intents)

# ── Utilidades ────────────────────────────────────────────────────────────────
def get_tc(g, n):    return discord.utils.get(g.text_channels, name=n)
def get_tc_sw(g, p): return next((c for c in g.text_channels if c.name.startswith(p)), None)
def get_role(g, n):  return discord.utils.get(g.roles, name=n)

def tiene_poder(i: discord.Interaction) -> bool:
    u, g = i.user, i.guild
    if u.id == ZYSCKO_ID: return True
    if g and u.id == g.owner_id: return True
    if isinstance(u, discord.Member):
        if u.guild_permissions.administrator: return True
        if any(r.name == "Co-Owner" for r in u.roles): return True
    return False

def llamar_ia(modelos, mensajes):
    last = None
    for m in modelos:
        try:
            r = ai_client.chat.completions.create(model=m, messages=mensajes)
            return r.choices[0].message.content, m
        except Exception as e: last = e
    raise RuntimeError(str(last))

def xp_a_nivel(n): return n*100+100

def sarcasmo_en_sarcase(texto: str) -> str:
    return ''.join(c.upper() if i%2==0 else c.lower() for i, c in enumerate(texto))

async def typing_loop_fn(user: discord.User):
    try:
        dm = await user.create_dm()
        for _ in range(20):
            await dm.trigger_typing()
            await asyncio.sleep(8)
    except Exception: pass

# ── Imágenes ──────────────────────────────────────────────────────────────────
async def descargar_avatar(url: str) -> Image.Image:
    async with aiohttp.ClientSession() as s:
        async with s.get(str(url)) as r:
            data = await r.read()
    return Image.open(io.BytesIO(data)).convert("RGB").resize((256,256))

def aplicar_filtro_img(img: Image.Image, tipo: str) -> io.BytesIO:
    if tipo == "invert":
        img = ImageOps.invert(img)
    elif tipo == "grayscale":
        img = ImageOps.grayscale(img).convert("RGB")
    elif tipo == "sepia":
        px = img.load()
        for y in range(img.height):
            for x in range(img.width):
                r,g,b = px[x,y]
                px[x,y] = (min(255,int(r*.393+g*.769+b*.189)),
                            min(255,int(r*.349+g*.686+b*.168)),
                            min(255,int(r*.272+g*.534+b*.131)))
    buf = io.BytesIO(); img.save(buf, "PNG"); buf.seek(0); return buf

# ═══════════════════════════════════════════════════════════════════════════════
# VIEWS
# ═══════════════════════════════════════════════════════════════════════════════
class VerificacionView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)

    @discord.ui.button(label="✅ Aceptar Reglas", style=discord.ButtonStyle.success,
                       custom_id="artemis:aceptar_reglas")
    async def aceptar(self, i: discord.Interaction, _btn):
        rol = get_role(i.guild, "Verificado")
        if not rol:
            await i.response.send_message("⚠️ Rol `Verificado` no existe.", ephemeral=True); return
        if rol in i.user.roles:
            await i.response.send_message("Ya tienes acceso.", ephemeral=True); return
        try:
            await i.user.add_roles(rol)
            await i.response.send_message(
                f"**Acceso concedido, {i.user.display_name}.** Bienvenido al Reino Digital.", ephemeral=True)
        except discord.Forbidden:
            await i.response.send_message("Sin permisos para asignarte el rol.", ephemeral=True)

class HelpView(discord.ui.View):
    def __init__(self): super().__init__(timeout=120)

    @discord.ui.select(
        placeholder="📂 Selecciona una categoría...",
        options=[discord.SelectOption(label=k, value=k) for k in HELP_CATS],
    )
    async def seleccionar(self, i: discord.Interaction, sel: discord.ui.Select):
        cat = sel.values[0]
        e = discord.Embed(title=f"⚔️ Ayuda — {cat}", color=0x2f3136,
                          description="\n".join(HELP_CATS[cat]))
        e.set_footer(text="Artemis Guard v2.5 | El sistema es la ley.")
        await i.response.edit_message(embed=e, view=self)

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

# ═══════════════════════════════════════════════════════════════════════════════
# on_guild_join
# ═══════════════════════════════════════════════════════════════════════════════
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
        e.add_field(name="Servidor", value=guild.name, inline=True)
        e.add_field(name="Miembros", value=str(guild.member_count), inline=True)
        if inv: e.add_field(name="Enlace", value=inv.url, inline=False)
        await z.send(embed=e)
    except Exception: pass

# ═══════════════════════════════════════════════════════════════════════════════
# VIGILANCIA OJO DE DIOS
# ═══════════════════════════════════════════════════════════════════════════════
def log_ch(guild): return get_tc_sw(guild,"🔐") or get_tc(guild,"logs-artemis")

@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild: await bot.process_commands(message); return
    uid  = message.author.id
    text = message.content.lower()

    # Defensa del Creador
    if any(c in text for c in _PALABRAS_CREADOR) and any(i in text for i in _PALABRAS_INSULTO):
        try:
            await message.delete()
            if isinstance(message.author, discord.Member):
                until = datetime.utcnow() + timedelta(minutes=1)
                await message.author.timeout(until, reason="Insulto al Creador")
            await message.channel.send(
                f"⚠️ **Protocolo de defensa activo.** No hables así de mi Dios.\n"
                f"{message.author.mention} ha sido silenciado por 1 minuto.")
        except discord.Forbidden: pass
        return

    # Troll: repetidor
    if uid in TROLL_ESTADOS and TROLL_ESTADOS[uid] == "repetidor":
        await message.channel.send(sarcasmo_en_sarcase(message.content))

    # Troll: reverse-card (responde a sus mensajes con la carta)
    if uid in TROLL_ESTADOS and TROLL_ESTADOS[uid] == "reverse-card":
        await message.reply("🃏 **Reverse Card!** Tu mensaje fue ignorado por el protocolo troll.")

    # XP por mensaje
    eco = get_eco(uid)
    nxp = eco["xp"] + random.randint(5,15)
    nniv = eco["nivel"]
    if nxp >= xp_a_nivel(nniv):
        nxp -= xp_a_nivel(nniv); nniv += 1
        try:
            await message.channel.send(
                f"🏅 ¡{message.author.mention} subió al **Nivel {nniv}**! ⚔️", delete_after=10)
        except Exception: pass
    set_eco(uid, xp=nxp, nivel=nniv)
    await bot.process_commands(message)

@bot.event
async def on_message_delete(msg: discord.Message):
    if msg.author.bot or not msg.guild: return
    # Troll: anti-delete
    if msg.author.id in TROLL_ESTADOS and TROLL_ESTADOS[msg.author.id] == "anti-delete":
        try:
            await msg.channel.send(
                f"👀 **{msg.author.display_name}** intentó borrar esto:\n>>> {msg.content[:500]}")
        except Exception: pass
    ch = log_ch(msg.guild)
    if not ch: return
    e = discord.Embed(title="🗑️ Mensaje eliminado", color=0xff4444, timestamp=datetime.utcnow())
    e.add_field(name="Autor",    value=f"{msg.author.mention}", inline=True)
    e.add_field(name="Canal",    value=msg.channel.mention,     inline=True)
    e.add_field(name="Contenido",value=msg.content[:1024] or "_vacío_", inline=False)
    e.set_footer(text=random.choice(SAR_DEL))
    await ch.send(embed=e)

@bot.event
async def on_message_edit(before: discord.Message, after: discord.Message):
    if before.author.bot or before.content==after.content or not before.guild: return
    ch = log_ch(before.guild)
    if not ch: return
    e = discord.Embed(title="✏️ Mensaje editado", color=0xffaa00, timestamp=datetime.utcnow())
    e.add_field(name="Autor",   value=before.author.mention,          inline=True)
    e.add_field(name="Canal",   value=before.channel.mention,         inline=True)
    e.add_field(name="Antes",   value=before.content[:512] or"_vacío_",inline=False)
    e.add_field(name="Después", value=after.content[:512] or "_vacío_",inline=False)
    e.set_footer(text=random.choice(SAR_EDIT))
    await ch.send(embed=e)

@bot.event
async def on_voice_state_update(member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
    if member.bot: return
    ch = log_ch(member.guild)
    if not ch: return
    if before.channel == after.channel: return
    if before.channel is None:
        desc = f"{member.mention} entró a **{after.channel.name}**"
    elif after.channel is None:
        desc = f"{member.mention} salió de **{before.channel.name}**"
    else:
        desc = f"{member.mention} se movió de **{before.channel.name}** → **{after.channel.name}**"
    e = discord.Embed(title="🔊 Cambio de sala de voz", description=desc,
                      color=0x9b59b6, timestamp=datetime.utcnow())
    e.set_footer(text=random.choice(SAR_VOICE))
    await ch.send(embed=e)

@bot.event
async def on_member_update(before: discord.Member, after: discord.Member):
    if before.nick == after.nick: return
    ch = log_ch(after.guild)
    if not ch: return
    e = discord.Embed(title="📛 Cambio de apodo", color=0x1abc9c, timestamp=datetime.utcnow())
    e.add_field(name="Usuario", value=after.mention, inline=True)
    e.add_field(name="Antes",   value=before.nick or before.name, inline=True)
    e.add_field(name="Después", value=after.nick  or after.name,  inline=True)
    e.set_footer(text=random.choice(SAR_NICK))
    await ch.send(embed=e)

@bot.event
async def on_guild_role_create(role: discord.Role):
    ch = log_ch(role.guild)
    if not ch: return
    e = discord.Embed(title="🎭 Nuevo rol creado", color=role.color, timestamp=datetime.utcnow())
    e.add_field(name="Rol", value=f"`{role.name}`", inline=True)
    e.set_footer(text=random.choice(SAR_ROLE))
    await ch.send(embed=e)

@bot.event
async def on_guild_role_delete(role: discord.Role):
    ch = log_ch(role.guild)
    if not ch: return
    e = discord.Embed(title="🗑️ Rol eliminado", color=0x808080, timestamp=datetime.utcnow())
    e.add_field(name="Rol eliminado", value=f"`{role.name}`", inline=True)
    e.set_footer(text=random.choice(SAR_ROLE))
    await ch.send(embed=e)

@bot.event
async def on_member_join(member: discord.Member):
    g = member.guild
    if member.id in LISTA_NEGRA:
        try:
            await member.ban(reason="Artemis Guard: lista negra")
            if ch := log_ch(g):
                await ch.send(embed=discord.Embed(
                    title="🚫 BAN AUTOMÁTICO", color=0xff0000,
                    description=f"{member.mention} estaba en lista negra.", timestamp=datetime.utcnow()))
        except discord.Forbidden: pass
        return
    sanciones = obtener_sanciones(member.id)
    if sanciones:
        staff = get_tc_sw(g,"🛡️") or get_tc(g,"staff-seguridad")
        if staff:
            lista = "\n".join(f"• **{s[0]}** — {s[1]}" for s in sanciones)
            await staff.send(embed=discord.Embed(
                title="⚠️ ALERTA: Integrante con sanciones",
                description=f"{member.mention} tiene {len(sanciones)} sanción(es):\n{lista}",
                color=0xff8c00, timestamp=datetime.utcnow()))
    if bienvenida := get_tc_sw(g,"👋") or get_tc(g,"bienvenida"):
        e = discord.Embed(title="Acceso en proceso de verificación",
                          description=f"{member.mention} ingresó. Ve a `#reglas` para verificarte.",
                          color=0x00aaff, timestamp=datetime.utcnow())
        e.set_thumbnail(url=member.display_avatar.url); await bienvenida.send(embed=e)

@bot.event
async def on_member_remove(member: discord.Member):
    if ch := get_tc_sw(member.guild,"🚪") or get_tc(member.guild,"salidas"):
        await ch.send(embed=discord.Embed(
            title="Acceso revocado",
            description=f"**{member.name}** abandonó el servidor.",
            color=0x808080, timestamp=datetime.utcnow()))

# ═══════════════════════════════════════════════════════════════════════════════
# INTELIGENCIA ARTIFICIAL
# ═══════════════════════════════════════════════════════════════════════════════
async def resp_ia(i: discord.Interaction, clave: str, pregunta: str):
    modelos, nombre = MODELOS[clave]
    await i.response.defer()
    try:
        contenido, usado = llamar_ia(modelos, [
            {"role":"system","content":SYSTEM_PROMPT},
            {"role":"user",  "content":pregunta}])
        e = discord.Embed(description=contenido, color=0x2f3136)
        e.set_author(name=f"⚔️ Artemis Guard — Núcleo {nombre}")
        e.set_footer(text=f"{usado} | {pregunta[:60]}{'…' if len(pregunta)>60 else ''}")
        await i.followup.send(embed=e)
    except Exception as ex:
        await i.followup.send(f"**[ ERROR — {nombre} ]**\n`{ex}`")

@bot.tree.command(name="preguntar", description="Pregúntale a Artemis Guard ⚔️")
@app_commands.describe(pregunta="Tu consulta")
async def slash_preguntar(i: discord.Interaction, pregunta: str):
    await resp_ia(i, "gemini", pregunta)

@bot.tree.command(name="gemini",   description="Núcleo Gemini Flash Lite")
@app_commands.describe(pregunta="Tu consulta")
async def slash_gemini(i: discord.Interaction, pregunta: str): await resp_ia(i,"gemini",pregunta)

@bot.tree.command(name="llama",    description="Núcleo Llama 3.3 70B")
@app_commands.describe(pregunta="Tu consulta")
async def slash_llama(i: discord.Interaction, pregunta: str): await resp_ia(i,"llama",pregunta)

@bot.tree.command(name="deepseek", description="Núcleo DeepSeek Chat")
@app_commands.describe(pregunta="Tu consulta")
async def slash_deepseek(i: discord.Interaction, pregunta: str): await resp_ia(i,"deepseek",pregunta)

@bot.tree.command(name="mistral",  description="Núcleo Mistral 7B")
@app_commands.describe(pregunta="Tu consulta")
async def slash_mistral(i: discord.Interaction, pregunta: str): await resp_ia(i,"mistral",pregunta)

# ═══════════════════════════════════════════════════════════════════════════════
# MÓDULO TROLL
# ═══════════════════════════════════════════════════════════════════════════════
@bot.tree.command(name="troll", description="😈 Activa el protocolo troll en un usuario")
@app_commands.describe(usuario="Víctima", tipo="Tipo de troll")
@app_commands.choices(tipo=[
    app_commands.Choice(name="anti-delete   — Reenvía lo que borre",      value="anti-delete"),
    app_commands.Choice(name="infinite-typing — Typing infinito en sus DMs",value="infinite-typing"),
    app_commands.Choice(name="reverse-card  — Ignora sus mensajes 🃏",    value="reverse-card"),
    app_commands.Choice(name="fake-ban      — Falso ban aterrador",        value="fake-ban"),
    app_commands.Choice(name="repetidor     — Habla en sArCaSmO",          value="repetidor"),
    app_commands.Choice(name="detener       — Desactiva el troll",         value="detener"),
])
async def slash_troll(i: discord.Interaction, usuario: discord.Member, tipo: str):
    if not tiene_poder(i):
        await i.response.send_message(ACCESO_DENEGADO, ephemeral=True); return
    if usuario.bot:
        await i.response.send_message("No puedo trollear a un bot.", ephemeral=True); return

    uid = usuario.id

    if tipo == "detener":
        TROLL_ESTADOS.pop(uid, None)
        task = TROLL_TASKS.pop(uid, None)
        if task: task.cancel()
        await i.response.send_message(f"✅ Troll desactivado para **{usuario.display_name}**.", ephemeral=True)
        return

    if tipo == "fake-ban":
        e = discord.Embed(
            title="🔨 Has sido baneado",
            description="Eres un peligro para la comunidad. Tu cuenta ha sido **permanentemente** suspendida.\n\nApela en discord.com/ban-appeals",
            color=0xff0000, timestamp=datetime.utcnow())
        e.set_footer(text="Discord Trust & Safety Team")
        try:
            await usuario.send(embed=e)
            await asyncio.sleep(5)
            e2 = discord.Embed(title="😂 Era broma",
                               description="Relájate. No eres tan importante para ser baneado. — Artemis Guard",
                               color=0x2ecc71)
            await usuario.send(embed=e2)
        except discord.Forbidden: pass
        await i.response.send_message(f"💀 Fake ban enviado a **{usuario.display_name}**.", ephemeral=True)
        return

    TROLL_ESTADOS[uid] = tipo

    if tipo == "infinite-typing":
        old = TROLL_TASKS.pop(uid, None)
        if old: old.cancel()
        TROLL_TASKS[uid] = asyncio.create_task(typing_loop_fn(usuario))
        await i.response.send_message(
            f"⌨️ Typing infinito activado en los DMs de **{usuario.display_name}**.", ephemeral=True)
    else:
        nombres = {
            "anti-delete": "Anti-Delete (reenvía sus mensajes borrados)",
            "reverse-card": "Reverse Card (ignora sus mensajes con 🃏)",
            "repetidor": "Repetidor en sArCaSmO",
        }
        await i.response.send_message(
            f"😈 **{nombres.get(tipo, tipo)}** activado para **{usuario.display_name}**.", ephemeral=True)

# ═══════════════════════════════════════════════════════════════════════════════
# MÓDULO SOCIAL (16 acciones)
# ═══════════════════════════════════════════════════════════════════════════════
_SOCIAL_CHOICES = [
    app_commands.Choice(name=a, value=a)
    for a in ["kiss","hug","slap","kill","pat","cuddle","bite",
              "punch","dance","highfive","poke","stare","lick","cry","wave","blush"]
]

@bot.tree.command(name="social", description="🎭 Interactúa con alguien")
@app_commands.describe(accion="Tipo de acción", usuario="Objetivo")
@app_commands.choices(accion=_SOCIAL_CHOICES)
async def slash_social(i: discord.Interaction, accion: str, usuario: discord.Member):
    if usuario.id == i.user.id:
        await i.response.send_message("No puedes hacerlo a ti mismo.", ephemeral=True); return
    a, b = i.user.display_name, usuario.display_name
    msg  = random.choice(MSG_SOCIAL[accion]).format(a=f"**{a}**", b=f"**{b}**")
    gif  = random.choice(GIFS[accion])
    e = discord.Embed(description=msg, color=0xff6b9d)
    e.set_image(url=gif)
    e.set_footer(text="Artemis Guard — Módulo Social")
    await i.response.send_message(embed=e)

# ═══════════════════════════════════════════════════════════════════════════════
# ECONOMÍA
# ═══════════════════════════════════════════════════════════════════════════════
@bot.tree.command(name="work", description="💼 Trabaja y gana monedas (cooldown 1h)")
async def slash_work(i: discord.Interaction):
    uid = i.user.id; eco = get_eco(uid); ahora = datetime.utcnow()
    if eco["ultimo_work"]:
        restante = timedelta(hours=1)-(ahora-datetime.fromisoformat(eco["ultimo_work"]))
        if restante.total_seconds()>0:
            await i.response.send_message(
                f"⏳ Vuelve en **{int(restante.total_seconds()//60)} minutos**.", ephemeral=True); return
    ganancia = random.randint(50,200)
    set_eco(uid, dinero=eco["dinero"]+ganancia, ultimo_work=ahora.isoformat())
    trabajos=["programaste un bot","moderaste un server","diseñaste logos","escribiste código",
              "vendiste mods","diste clases de Discord"]
    await i.response.send_message(
        f"💼 **{i.user.display_name}** {random.choice(trabajos)} y ganó **{ganancia} 🪙**.")

@bot.tree.command(name="daily", description="🎁 Recompensa diaria")
async def slash_daily(i: discord.Interaction):
    uid = i.user.id; eco = get_eco(uid); ahora = datetime.utcnow()
    if eco["ultimo_daily"]:
        restante = timedelta(hours=24)-(ahora-datetime.fromisoformat(eco["ultimo_daily"]))
        if restante.total_seconds()>0:
            horas=int(restante.total_seconds()//3600)
            await i.response.send_message(f"⏳ Vuelve en **{horas}h**.", ephemeral=True); return
    r = random.randint(100,500)
    set_eco(uid, dinero=eco["dinero"]+r, ultimo_daily=ahora.isoformat())
    await i.response.send_message(f"🎁 **{i.user.display_name}** recogió **{r} 🪙** de recompensa diaria!")

@bot.tree.command(name="rob", description="🦹 Intenta robarle monedas a alguien")
@app_commands.describe(usuario="Víctima del robo")
async def slash_rob(i: discord.Interaction, usuario: discord.Member):
    if usuario.bot or usuario.id==i.user.id:
        await i.response.send_message("No puedes robar a esa persona.", ephemeral=True); return
    ladron = get_eco(i.user.id); victima = get_eco(usuario.id)
    if victima["dinero"] < 50:
        await i.response.send_message(f"{usuario.display_name} no tiene suficiente dinero.", ephemeral=True); return
    if random.random() < 0.5:  # Éxito
        robo = random.randint(20, min(200, victima["dinero"]//3))
        set_eco(i.user.id,   dinero=ladron["dinero"]+robo)
        set_eco(usuario.id,  dinero=victima["dinero"]-robo)
        await i.response.send_message(
            f"🦹 **{i.user.display_name}** robó **{robo} 🪙** a {usuario.mention}. ¡Impresionante!")
    else:  # Fallo
        multa = random.randint(30,100)
        set_eco(i.user.id, dinero=max(0, ladron["dinero"]-multa))
        await i.response.send_message(
            f"🚔 **{i.user.display_name}** intentó robar a {usuario.mention} y fue atrapado. "
            f"Perdió **{multa} 🪙** de multa.")

@bot.tree.command(name="profile", description="🏅 Ver tu perfil")
@app_commands.describe(usuario="Usuario a ver (vacío = tú)")
async def slash_profile(i: discord.Interaction, usuario: discord.Member = None):
    t = usuario or i.user; eco = get_eco(t.id); pareja = get_matrimonio(t.id)
    e = discord.Embed(title=f"⚔️ Perfil — {t.display_name}", color=0x2f3136, timestamp=datetime.utcnow())
    e.set_thumbnail(url=t.display_avatar.url)
    e.add_field(name="💰 Dinero", value=f"{eco['dinero']} 🪙", inline=True)
    e.add_field(name="✨ XP",     value=str(eco['xp']),         inline=True)
    e.add_field(name="🏅 Nivel",  value=str(eco['nivel']),      inline=True)
    if pareja:
        try:
            par = await bot.fetch_user(pareja)
            e.add_field(name="💍 Pareja", value=par.display_name, inline=False)
        except Exception: pass
    e.set_footer(text="Artemis Guard v2.5")
    await i.response.send_message(embed=e)

@bot.tree.command(name="rank", description="🏆 Top 5 por XP")
async def slash_rank(i: discord.Interaction):
    await i.response.defer(); top = top_xp(5)
    if not top: await i.followup.send("Sin datos aún."); return
    e = discord.Embed(title="🏆 Ranking XP", color=0xf1c40f, timestamp=datetime.utcnow())
    for idx,(uid,xp,niv) in enumerate(top):
        try: u = await bot.fetch_user(uid); nom = u.display_name
        except Exception: nom = f"Usuario {uid}"
        e.add_field(name=f"{'🥇🥈🥉4️⃣5️⃣'[idx*2:idx*2+2]} {nom}",
                    value=f"Nivel {niv} · {xp} XP", inline=False)
    await i.followup.send(embed=e)

@bot.tree.command(name="marry", description="💍 Propón matrimonio")
@app_commands.describe(usuario="¿A quién?")
async def slash_marry(i: discord.Interaction, usuario: discord.Member):
    if usuario.bot or usuario.id==i.user.id:
        await i.response.send_message("No válido.", ephemeral=True); return
    if get_matrimonio(i.user.id):
        await i.response.send_message("Ya estás casado/a. Usa `/divorce` primero.", ephemeral=True); return
    if get_matrimonio(usuario.id):
        await i.response.send_message(f"{usuario.display_name} ya está casado/a.", ephemeral=True); return
    crear_matrimonio(i.user.id, usuario.id)
    await i.response.send_message(f"💍 **{i.user.display_name}** y **{usuario.display_name}** están casados. ❤️")

@bot.tree.command(name="divorce", description="💔 Divorciarse")
async def slash_divorce(i: discord.Interaction):
    if not get_matrimonio(i.user.id):
        await i.response.send_message("No estás casado/a.", ephemeral=True); return
    borrar_matrimonio(i.user.id)
    await i.response.send_message(f"💔 **{i.user.display_name}** se divorció. El amor es efímero.")

# ═══════════════════════════════════════════════════════════════════════════════
# /canvas — FILTROS DE IMAGEN
# ═══════════════════════════════════════════════════════════════════════════════
@bot.tree.command(name="canvas", description="🎨 Aplica un filtro a la foto de perfil")
@app_commands.describe(filtro="Tipo de filtro", usuario="Usuario objetivo")
@app_commands.choices(filtro=[
    app_commands.Choice(name="Invert (negativo)",    value="invert"),
    app_commands.Choice(name="Grayscale (escala grises)", value="grayscale"),
    app_commands.Choice(name="Sepia (tono vintage)", value="sepia"),
])
async def slash_canvas(i: discord.Interaction, filtro: str, usuario: discord.Member = None):
    await i.response.defer()
    target = usuario or i.user
    try:
        img = await descargar_avatar(target.display_avatar.url)
        buf = aplicar_filtro_img(img, filtro)
        archivo = discord.File(buf, filename=f"canvas_{filtro}.png")
        e = discord.Embed(
            title=f"🎨 Canvas — {filtro.capitalize()}",
            description=f"Filtro aplicado al avatar de **{target.display_name}**",
            color=0x2f3136)
        e.set_image(url=f"attachment://canvas_{filtro}.png")
        e.set_footer(text="Artemis Guard — Motor Visual")
        await i.followup.send(embed=e, file=archivo)
    except Exception as ex:
        await i.followup.send(f"❌ Error al procesar la imagen: `{ex}`")

# ═══════════════════════════════════════════════════════════════════════════════
# UTILIDAD
# ═══════════════════════════════════════════════════════════════════════════════
@bot.tree.command(name="limpieza_total", description="🧹 Borra 100 mensajes (solo Zyscko)")
async def slash_limpieza(i: discord.Interaction):
    if i.user.id != ZYSCKO_ID:
        await i.response.send_message(ACCESO_DENEGADO, ephemeral=True); return
    await i.response.defer(ephemeral=True)
    borrados = await i.channel.purge(limit=100)
    await i.followup.send(f"🧹 **{len(borrados)} mensajes** eliminados.", ephemeral=True)

@bot.tree.command(name="help", description="📖 Menú de ayuda interactivo")
async def slash_help(i: discord.Interaction):
    e = discord.Embed(
        title="⚔️ Artemis Guard v2.5 — Centro de Comandos",
        description="Selecciona una categoría del menú desplegable para ver los comandos disponibles.",
        color=0x2f3136, timestamp=datetime.utcnow())
    e.add_field(name="Categorías", value="\n".join(HELP_CATS.keys()), inline=False)
    e.set_footer(text="Creado por Zyscko (Emmanuel) | El sistema es la ley.")
    await i.response.send_message(embed=e, view=HelpView())

# ═══════════════════════════════════════════════════════════════════════════════
# /setup (legacy)
# ═══════════════════════════════════════════════════════════════════════════════
@bot.tree.command(name="setup", description="🛡️ Crea canales básicos de seguridad")
@app_commands.checks.has_permissions(administrator=True)
async def setup(i: discord.Interaction):
    await i.response.defer(ephemeral=True); g=i.guild; c=[]
    for n in ["bienvenida","salidas","logs-artemis"]:
        if not get_tc(g,n): await g.create_text_channel(n); c.append(n); await asyncio.sleep(0.8)
    if not get_tc(g,"staff-seguridad"):
        ow={g.default_role:discord.PermissionOverwrite(view_channel=False),
            g.me:discord.PermissionOverwrite(view_channel=True,send_messages=True)}
        await g.create_text_channel("staff-seguridad",overwrites=ow); c.append("staff-seguridad")
    res=("Creados:\n"+"\n".join(f"• `#{x}`" for x in c)) if c else "Todo ya existía."
    await i.followup.send(embed=discord.Embed(title="⚔️ Setup",description=res,color=0x2f3136),ephemeral=True)

# ═══════════════════════════════════════════════════════════════════════════════
# /configurar_total
# ═══════════════════════════════════════════════════════════════════════════════
PROMPT_ESTRUCTURA = (
    'Eres un arquitecto de servidores Discord. El servidor es para: "{plantilla}".\n'
    "Responde SOLO con JSON válido:\n"
    '{{"categorias":[{{"nombre":"NOMBRE","texto":["canal"],"voz":[{{"nombre":"Voz","limite":0}}]}}],'
    '"roles":[{{"nombre":"Rol","color":"0x3498db","hoist":true}}]}}\n'
    "Reglas: 3-5 categorías (no STAFF SEGURIDAD). Primera: INFORMACION con reglas,bienvenida,anuncios. "
    "Canales en minúsculas-con-guiones. 3-5 roles temáticos (no Staff/Verificado). "
    'Plantilla: "{plantilla}"'
)

def parsear_json(txt):
    txt=txt.strip()
    if txt.startswith("```"):
        ls=txt.split("\n"); txt="\n".join(ls[1:(-1 if ls[-1].strip()=="```" else len(ls))])
    try: return json.loads(txt)
    except Exception:
        i,j=txt.find("{"),txt.rfind("}")+1
        if i!=-1 and j>i:
            try: return json.loads(txt[i:j])
            except Exception: pass
    return None

def plantilla_estandar_zyscko():
    return {"categorias":[
        {"nombre":"INFORMACION","texto":["reglas","bienvenida","anuncios","acerca-de-artemis"],"voz":[]},
        {"nombre":"SOCIAL","texto":["chat-general","off-topic","salidas"],
         "voz":[{"nombre":"Sala General","limite":0}]},
        {"nombre":"GAMING","texto":["gaming-general","clips"],
         "voz":[{"nombre":"Duos","limite":2},{"nombre":"Trios","limite":3},{"nombre":"Squads","limite":4}]},
        {"nombre":"ECONOMIA","texto":["economia-general","rank-chat"],"voz":[]},
    ],"roles":[
        {"nombre":"VIP","color":"0xf1c40f","hoist":True},
        {"nombre":"Miembro","color":"0x3498db","hoist":False},
        {"nombre":"Novato","color":"0x95a5a6","hoist":False},
    ]}

@bot.tree.command(name="configurar_total", description="🤖 IA diseña y construye el servidor completo")
@app_commands.describe(
    plantilla="Describe tu servidor (ej: 'Clan de Valorant')",
    estilo_fuente="Estilo visual de los canales")
@app_commands.choices(estilo_fuente=[
    app_commands.Choice(name="Sans  (𝖲𝖠𝖭𝖲)",  value="sans"),
    app_commands.Choice(name="Bold  (𝗕𝗢𝗟𝗗)",  value="bold"),
    app_commands.Choice(name="Mono  (𝙼𝙾𝙽𝙾)",  value="mono"),
    app_commands.Choice(name="Normal (texto)", value=""),
])
async def configurar_total(i: discord.Interaction, plantilla: str, estilo_fuente: str = "sans"):
    if not tiene_poder(i):
        await i.response.send_message(ACCESO_DENEGADO, ephemeral=True); return
    await i.response.defer(ephemeral=True)
    guild=i.guild; yo=guild.me; creados=[]; errores=[]; estilo=estilo_fuente.lower()
    prog = await i.followup.send("🧠 **Artemis Guard v2.5** — Consultando IA...", ephemeral=True)

    modelo_usado="plantilla-local-zyscko"; estructura=None
    try:
        contenido, modelo_usado = llamar_ia(GEMINI_MODELOS,[
            {"role":"system","content":"Responde SOLO con JSON válido."},
            {"role":"user",  "content":PROMPT_ESTRUCTURA.format(plantilla=plantilla)}])
        estructura = parsear_json(contenido)
    except Exception: pass

    if not estructura:
        estructura=plantilla_estandar_zyscko(); modelo_usado="plantilla-local-zyscko"
        await prog.edit(content="⚙️ IA no disponible — Plantilla Zyscko garantizada activada...")
    else:
        await prog.edit(content="⚙️ IA respondió. Aplicando diseño visual...")

    async def mk_role(n,c,h):
        r=get_role(guild,n)
        if not r: r=await guild.create_role(name=n,color=discord.Color(c),hoist=h); creados.append(f"Rol `{n}`"); await asyncio.sleep(0.8)
        return r

    rol_v=await mk_role("Verificado",0x2ecc71,False)
    rol_s=await mk_role("Staff",0xe74c3c,True)

    for rd in estructura.get("roles",[]):
        n=rd.get("nombre","").strip()
        if not n or get_role(guild,n): continue
        try:
            await guild.create_role(name=n,color=discord.Color(int(rd.get("color","0x3498db"),16)),hoist=bool(rd.get("hoist",False)))
            creados.append(f"Rol `{n}`"); await asyncio.sleep(0.8)
        except Exception as ex: errores.append(f"Rol {n}: {ex}")

    ow_pub={guild.default_role:discord.PermissionOverwrite(view_channel=False),
            rol_v:discord.PermissionOverwrite(view_channel=True),
            yo:discord.PermissionOverwrite(view_channel=True,send_messages=True)}
    ow_reg={guild.default_role:discord.PermissionOverwrite(view_channel=True,send_messages=False),
            rol_v:discord.PermissionOverwrite(view_channel=True,send_messages=False),
            yo:discord.PermissionOverwrite(view_channel=True,send_messages=True)}
    ow_stf={guild.default_role:discord.PermissionOverwrite(view_channel=False),
            rol_s:discord.PermissionOverwrite(view_channel=True,send_messages=True),
            yo:discord.PermissionOverwrite(view_channel=True,send_messages=True)}

    canal_reglas=None
    for cd in estructura.get("categorias",[]):
        nc=formato_categoria(cd.get("nombre","GENERAL"),estilo)
        try:
            cat=discord.utils.get(guild.categories,name=nc)
            if not cat: cat=await guild.create_category(nc,overwrites=ow_pub); creados.append(f"Cat `{nc}`"); await asyncio.sleep(0.8)
        except Exception as ex: errores.append(f"Cat {nc}: {ex}"); continue
        for tc in cd.get("texto",[]):
            es_reg=tc.strip().lower()=="reglas"
            disp=formato_canal(tc,estilo)
            if any(c.name==disp for c in guild.text_channels): continue
            try:
                ch=await guild.create_text_channel(disp,category=cat,overwrites=ow_reg if es_reg else ow_pub)
                creados.append(f"#{disp}")
                if es_reg: canal_reglas=ch
                await asyncio.sleep(0.8)
            except Exception as ex: errores.append(f"#{tc}: {ex}")
        for vc in cd.get("voz",[]):
            nv=vc.get("nombre","Sala"); lim=limite_voz(nv) or int(vc.get("limite",0))
            disp=formato_canal(nv,estilo,f"({lim})" if lim else "")
            if any(c.name==disp for c in guild.voice_channels): continue
            try: await guild.create_voice_channel(disp,category=cat,user_limit=lim,overwrites=ow_pub); creados.append(f"🔊 {disp}"); await asyncio.sleep(0.8)
            except Exception as ex: errores.append(f"Voz {nv}: {ex}")

    # STAFF SEGURIDAD
    nc_stf=formato_categoria("STAFF SEGURIDAD",estilo)
    cat_stf=discord.utils.get(guild.categories,name=nc_stf)
    if not cat_stf: cat_stf=await guild.create_category(nc_stf,overwrites=ow_stf); creados.append(f"Cat `{nc_stf}` (privada)"); await asyncio.sleep(0.8)
    for sc in ["logs-artemis","reportes","chat-admin"]:
        disp=formato_canal(sc,estilo)
        if not any(c.name==disp for c in guild.text_channels):
            try: await guild.create_text_channel(disp,category=cat_stf,overwrites=ow_stf); creados.append(f"#{disp}"); await asyncio.sleep(0.8)
            except Exception as ex: errores.append(f"#{sc}: {ex}")

    # Canal Acerca de Artemis
    disp_ac=formato_canal("acerca-de-artemis",estilo)
    if not any(c.name==disp_ac for c in guild.text_channels):
        try:
            cat_inf=discord.utils.get(guild.categories,name=formato_categoria("INFORMACION",estilo))
            ch_ac=await guild.create_text_channel(disp_ac,category=cat_inf or cat_stf,overwrites=ow_reg)
            creados.append(f"#{disp_ac}"); await asyncio.sleep(0.8)
            e_ac=discord.Embed(title="⚔️ Artemis Guard v2.5",color=0x2f3136,timestamp=datetime.utcnow())
            e_ac.add_field(name="👑 Creador Supremo",value="**Zyscko (Emmanuel)**",inline=False)
            e_ac.add_field(name="🤖 Sistema",value="Artemis Guard v2.5",inline=True)
            e_ac.add_field(name="🔧 Funciones",
                value="Moderación IA · Antiraid · Arquitectura de Servidores\n"
                      "Multi-Núcleo: Gemini · Llama · DeepSeek · Mistral\n"
                      "Economía · GIFs · Matrimonios · Ranking · Canvas · Troll",inline=False)
            e_ac.add_field(name="🔜 Próximamente",value="Música y TTS",inline=False)
            e_ac.set_footer(text="El sistema es la ley.")
            await ch_ac.send(embed=e_ac)
        except Exception as ex: errores.append(f"Canal acerca: {ex}")

    # Reglas + botón
    if canal_reglas:
        e_r=discord.Embed(title="⚔️ Leyes del Reino Digital",
            description=(f"**Servidor:** {plantilla}\n\n"
                "**1.** Respeto entre todos.\n**2.** Sin spam ni publicidad.\n"
                "**3.** Sigue las instrucciones del Staff.\n**4.** El incumplimiento = sanción.\n\n"
                "Presiona el botón para aceptar y obtener acceso."),
            color=0x2f3136,timestamp=datetime.utcnow())
        e_r.set_footer(text="Artemis Guard v2.5 — Verificación")
        await canal_reglas.send(embed=e_r,view=VerificacionView()); creados.append("📋 Embed de reglas")

    # DM a Zyscko
    try:
        z=await bot.fetch_user(ZYSCKO_ID)
        e_dm=discord.Embed(title="⚔️ /configurar_total usado",color=0x00aaff,timestamp=datetime.utcnow())
        e_dm.add_field(name="Servidor",value=f"{guild.name}",inline=True)
        e_dm.add_field(name="Por",value=f"{i.user}",inline=True)
        e_dm.add_field(name="Plantilla",value=plantilla,inline=False)
        e_dm.add_field(name="Modelo",value=modelo_usado,inline=True)
        e_dm.add_field(name="Elementos",value=str(len(creados)),inline=True)
        await z.send(embed=e_dm)
    except Exception: pass

    registrar_evento("configurar_total",f"{plantilla}|{len(creados)}")
    resumen="\n".join(f"• {c}" for c in creados) or "Nada nuevo."
    if errores: resumen+="\n\n⚠️ Errores:\n"+"\n".join(f"• {e}" for e in errores)
    e_fin=discord.Embed(title="⚔️ Servidor construido",
        description=f"**Plantilla:** {plantilla}\n**Estilo:** {estilo or 'normal'}\n\n{resumen}",
        color=0x2f3136,timestamp=datetime.utcnow())
    e_fin.set_footer(text=f"{len(creados)} elementos creados | El Reino Digital opera.")
    await prog.edit(content=None,embed=e_fin)

# ═══════════════════════════════════════════════════════════════════════════════
# ARRANQUE
# ═══════════════════════════════════════════════════════════════════════════════
bot.run(TOKEN)
