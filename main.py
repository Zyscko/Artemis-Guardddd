import os
import discord
from discord.ext import commands
from openai import OpenAI

# Recuperar las llaves del candado
TOKEN = os.environ['DISCORD_TOKEN']
AI_KEY = os.environ['OPENROUTER_API_KEY']

# Configurar el cerebro (OpenRouter)
client = OpenAI(
  base_url="https://openrouter.ai/api/v1",
  api_key=AI_KEY,
)

# Configurar el bot (Artemis Guard)
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix='!', intents=intents)

@bot.event
async def on_ready():
    await bot.change_presence(activity=discord.Activity(type=discord.ActivityType.watching, name="el Reino Digital"))
    print(f'⚔️ Artemis Guard ⚔️ conectada. El sistema es la ley.')

@bot.command()
async def preguntar(ctx, *, pregunta):
    async with ctx.typing():
        response = client.chat.completions.create(
          model="google/gemini-2.0-flash-exp:free",
          messages=[
            {"role": "system", "content": "Eres Artemis Guard, una IA de seguridad avanzada, seria, eficiente y poderosa."},
            {"role": "user", "content": pregunta}
          ]
        )
        await ctx.send(response.choices[0].message.content)

bot.run(TOKEN)
