import os
import discord
from discord.ext import commands
from openai import OpenAI

TOKEN = os.environ['DISCORD_TOKEN']
AI_KEY = os.environ['OPENROUTER_API_KEY']

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=AI_KEY,
)

MODELOS = {
    "gemini":   ("google/gemini-2.0-flash-exp:free",              "Núcleo GEMINI-2.0-FLASH"),
    "llama":    ("meta-llama/llama-3.3-70b-instruct:free",        "Núcleo LLAMA-3.3-70B"),
    "mistral":  ("mistralai/mistral-small-3.1-24b-instruct:free", "Núcleo MISTRAL-3.1-24B"),
    "qwen":     ("qwen/qwen3-4b:free",                            "Núcleo QWEN3-4B"),
    "deepseek": ("deepseek/deepseek-chat:free",                    "Núcleo DEEPSEEK-CHAT"),
}

SYSTEM_PROMPT = (
    "Eres Artemis Guard, una IA de seguridad avanzada. "
    "Tu tono es serio, eficiente y con autoridad. "
    "Respondes con precisión y sin rodeos."
)

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix='!', intents=intents)


async def consultar_modelo(ctx, clave: str, pregunta: str):
    modelo_id, nombre_nucleo = MODELOS[clave]
    async with ctx.typing():
        try:
            response = client.chat.completions.create(
                model=modelo_id,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": pregunta}
                ]
            )
            respuesta = response.choices[0].message.content
            await ctx.send(f"**[ {nombre_nucleo} ]**\n{respuesta}")
        except Exception as e:
            await ctx.send(f"**[ ERROR — {nombre_nucleo} ]**\nFallo en la conexión: `{e}`")


@bot.event
async def on_ready():
    await bot.change_presence(
        activity=discord.Activity(type=discord.ActivityType.watching, name="el Reino Digital")
    )
    print("⚔️ Artemis Guard ⚔️ conectada. El sistema es la ley.")
    print(f"Núcleos activos: {', '.join(MODELOS.keys())}")


@bot.command()
async def gemini(ctx, *, pregunta):
    await consultar_modelo(ctx, "gemini", pregunta)


@bot.command()
async def llama(ctx, *, pregunta):
    await consultar_modelo(ctx, "llama", pregunta)


@bot.command()
async def mistral(ctx, *, pregunta):
    await consultar_modelo(ctx, "mistral", pregunta)


@bot.command()
async def qwen(ctx, *, pregunta):
    await consultar_modelo(ctx, "qwen", pregunta)


@bot.command()
async def deepseek(ctx, *, pregunta):
    await consultar_modelo(ctx, "deepseek", pregunta)


bot.run(TOKEN)
