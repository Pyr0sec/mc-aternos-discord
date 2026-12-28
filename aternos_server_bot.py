"""Bot de Discord para iniciar y detener un servidor de Aternos."""

import asyncio
import logging
import math
import os
import sys
from dataclasses import dataclass
from typing import Mapping


def ensure_python_311(version: tuple[int, int, int]) -> None:
    """Rechaza runtimes que no sean Python 3.11 antes de importar dependencias."""
    if version[:2] != (3, 11):
        raise RuntimeError(
            "Este bot requiere Python 3.11; "
            f"se detectó {version[0]}.{version[1]}.{version[2]}"
        )


ensure_python_311(sys.version_info[:3])

import discord
from discord.ext import commands
from mcstatus import JavaServer

from aternos_client import Client

logger = logging.getLogger(__name__)

DEFAULT_CHANNEL_NAME = "bot-cmnds"
DEFAULT_START_TIMEOUT = 600.0
DEFAULT_POLL_INTERVAL = 5.0
DEFAULT_PING_TIMEOUT = 5.0

REQUIRED_ENV_VARS = (
    "DISCORD_TOKEN",
    "ATERNOS_USERNAME",
    "ATERNOS_PASSWORD",
    "ATERNOS_SERVER_NAME",
)


@dataclass(frozen=True)
class Config:
    discord_token: str
    aternos_username: str
    aternos_password: str
    server_name: str
    channel_name: str = DEFAULT_CHANNEL_NAME
    start_timeout: float = DEFAULT_START_TIMEOUT
    poll_interval: float = DEFAULT_POLL_INTERVAL
    ping_timeout: float = DEFAULT_PING_TIMEOUT


def normalize_server_name(value: str) -> str:
    """Normaliza un dominio de Aternos a `host` en minúsculas."""
    host = value.strip().lower()
    if "://" in host:
        host = host.split("://", 1)[1]
    host = host.split("/", 1)[0]
    if ":" in host:
        host = host.split(":", 1)[0]
    return host.rstrip(".")


def _positive_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name} debe ser un número positivo") from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} debe ser un número positivo")
    return value


def load_config(environ: Mapping[str, str]) -> Config:
    """Lee y valida la configuración desde variables de entorno."""
    missing = [
        name
        for name in REQUIRED_ENV_VARS
        if not environ.get(name, "").strip()
    ]
    if missing:
        raise ValueError(
            "Faltan variables de entorno obligatorias: "
            + ", ".join(missing)
        )

    server_name = normalize_server_name(environ["ATERNOS_SERVER_NAME"])
    if not server_name:
        raise ValueError("ATERNOS_SERVER_NAME no es un dominio válido")

    channel_name = (
        environ.get("CHANNEL_NAME", DEFAULT_CHANNEL_NAME).strip()
        or DEFAULT_CHANNEL_NAME
    )

    return Config(
        discord_token=environ["DISCORD_TOKEN"].strip(),
        aternos_username=environ["ATERNOS_USERNAME"].strip(),
        aternos_password=environ["ATERNOS_PASSWORD"],
        server_name=server_name,
        channel_name=channel_name,
        start_timeout=_positive_float(
            environ, "START_TIMEOUT_SECONDS", DEFAULT_START_TIMEOUT
        ),
        poll_interval=_positive_float(
            environ, "STATUS_POLL_INTERVAL_SECONDS", DEFAULT_POLL_INTERVAL
        ),
        ping_timeout=_positive_float(
            environ, "PING_TIMEOUT_SECONDS", DEFAULT_PING_TIMEOUT
        ),
    )


def find_server(client, server_name: str):
    """Selecciona el servidor de Aternos cuyo dominio coincide."""
    target = normalize_server_name(server_name)
    servers = client.account.list_servers()
    if not servers:
        raise RuntimeError("La cuenta de Aternos no tiene servidores")

    domains = []
    for server in servers:
        server.fetch()
        domain = normalize_server_name(server.domain)
        domains.append(domain)
        if domain == target:
            return server

    raise RuntimeError(
        f"No se encontró el servidor '{target}'. "
        f"Dominios disponibles: {', '.join(domains)}"
    )


async def ping_server(address: str, timeout: float) -> bool:
    """Comprueba si el servidor de Minecraft responde."""
    try:
        server = await asyncio.to_thread(JavaServer.lookup, address, timeout)
        await server.async_status()
        return True
    except Exception as exc:  # mcstatus lanza varios tipos de error de red
        logger.debug("Ping fallido a %s: %s", address, exc)
        return False


async def start_and_wait(
    server,
    address: str,
    *,
    timeout: float,
    poll_interval: float,
    ping_timeout: float,
) -> bool:
    """Inicia el servidor y espera hasta que responda o venza el timeout."""
    wss = server.wss(autoconfirm=True)
    await wss.connect()
    try:
        await asyncio.to_thread(server.start)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        last_status = None
        while loop.time() < deadline:
            current_status = getattr(server, "status", None)
            if current_status and current_status != last_status:
                logger.info("Estado de Aternos: %s", current_status)
                last_status = current_status
            current_address = getattr(server, "address", None) or address
            if getattr(server, "is_online", False):
                logger.info(
                    "Aternos reporta el servidor en línea (%s)",
                    current_address,
                )
                return True
            if await ping_server(current_address, ping_timeout):
                return True
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            await asyncio.sleep(min(poll_interval, remaining))
        return False
    finally:
        await wss.close()


def create_aternos_server(config: Config):
    """Inicia sesión en Aternos y devuelve el servidor configurado."""
    client = Client()
    client.login(config.aternos_username, config.aternos_password)
    return find_server(client, config.server_name)


def _command_prefix(_bot, message):
    content = message.content
    leading_whitespace = content[: len(content) - len(content.lstrip())]
    return f"{leading_whitespace}?"


def _is_exact_command(ctx: commands.Context) -> bool:
    command = ctx.command
    return (
        command is not None
        and ctx.message.content.strip().lower() == f"?{command.name}"
    )


class AternosDiscordBot(commands.Bot):
    """Bot de Discord con comandos de control de Aternos."""

    def __init__(self, config: Config):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(
            command_prefix=_command_prefix,
            case_insensitive=True,
            help_command=None,
            intents=intents,
            strip_after_prefix=False,
        )
        self.config = config
        self._aternos_server = None
        self._operation_lock = asyncio.Lock()
        self.add_check(_is_exact_command)

    async def setup_hook(self):
        await self.add_cog(AternosCommands(self))

    async def get_server(self):
        if self._aternos_server is None:
            self._aternos_server = await asyncio.to_thread(
                create_aternos_server, self.config
            )
        return self._aternos_server

    async def on_ready(self):
        logger.info("Bot conectado como %s", self.user)

    async def on_message(self, message):
        if (
            message.author.bot
            or message.author == self.user
            or message.guild is None
        ):
            return

        channel_name = getattr(message.channel, "name", None)
        if channel_name != self.config.channel_name:
            return

        logger.info("%s: %s (%s)", message.author, message.content, channel_name)
        await self.process_commands(message)

    async def on_command_error(
        self, ctx: commands.Context, error: commands.CommandError
    ):
        if isinstance(
            error,
            (
                commands.CheckFailure,
                commands.CommandNotFound,
                commands.TooManyArguments,
            ),
        ):
            return
        logger.error(
            "Error al procesar el comando %s: %s",
            ctx.command,
            error,
            exc_info=(type(error), error, error.__traceback__),
        )

    async def _handle_start(self, message):
        if self._operation_lock.locked():
            await message.channel.send("Ya hay una operación en curso.")
            return
        await self._operation_lock.acquire()
        try:
            await message.channel.send("Iniciando servidor de Aternos...")
            server = await self.get_server()
            online = await start_and_wait(
                server,
                server.address,
                timeout=self.config.start_timeout,
                poll_interval=self.config.poll_interval,
                ping_timeout=self.config.ping_timeout,
            )
            if online:
                await message.channel.send(
                    "¡El servidor está en línea! Puedes entrar en "
                    f"{server.address} (puede tardar 2-3 minutos en "
                    "aceptar conexiones)."
                )
            else:
                await message.channel.send(
                    "El servidor no estuvo en línea tras "
                    f"{int(self.config.start_timeout)} segundos. "
                    "Revisa la consola de Aternos."
                )
        except Exception as exc:
            self._aternos_server = None
            logger.exception("Error al iniciar el servidor")
            await message.channel.send(
                f"No se pudo iniciar el servidor: {exc}"
            )
        finally:
            self._operation_lock.release()

    async def _handle_stop(self, message):
        if self._operation_lock.locked():
            await message.channel.send("Ya hay una operación en curso.")
            return
        await self._operation_lock.acquire()
        try:
            server = await self.get_server()
            await asyncio.to_thread(server.stop)
            await message.channel.send("Servidor detenido.")
        except Exception as exc:
            self._aternos_server = None
            logger.exception("Error al detener el servidor")
            await message.channel.send(
                f"No se pudo detener el servidor: {exc}"
            )
        finally:
            self._operation_lock.release()


class AternosCommands(commands.Cog):
    """Comandos de Discord que controlan el servidor de Aternos."""

    def __init__(self, bot: AternosDiscordBot):
        self.bot = bot

    @commands.command()
    async def hello(self, ctx: commands.Context):
        username = str(ctx.author).split("#")[0]
        await ctx.send(f"Hello {username}!")

    @commands.command()
    async def server_start(self, ctx: commands.Context):
        await self.bot._handle_start(ctx.message)

    @commands.command()
    async def server_stop(self, ctx: commands.Context):
        await self.bot._handle_stop(ctx.message)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        config = load_config(os.environ)
    except ValueError as exc:
        raise SystemExit(f"Error de configuración: {exc}") from None

    bot = AternosDiscordBot(config)
    bot.run(config.discord_token)


if __name__ == "__main__":
    main()
