import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import aternos_server_bot as bot


class RuntimeCompatibilityTests(unittest.TestCase):
    def test_accepts_python_311(self):
        bot.ensure_python_311((3, 11, 9))

    def test_rejects_other_python_versions(self):
        for version in ((3, 10, 14), (3, 12, 0), (3, 15, 3)):
            with self.subTest(version=version):
                with self.assertRaisesRegex(RuntimeError, "Python 3.11"):
                    bot.ensure_python_311(version)


class ConfigTests(unittest.TestCase):
    def base_env(self):
        return {
            "DISCORD_TOKEN": "token",
            "ATERNOS_USERNAME": "user",
            "ATERNOS_PASSWORD": "pass",
            "ATERNOS_SERVER_NAME": "mi-servidor.aternos.me",
        }

    def test_load_config_uses_defaults_and_normalizes_server_name(self):
        env = self.base_env()
        env["ATERNOS_SERVER_NAME"] = " https://Mi-Servidor.aternos.me:12345/path/ "

        cfg = bot.load_config(env)

        self.assertEqual(cfg.discord_token, "token")
        self.assertEqual(cfg.aternos_username, "user")
        self.assertEqual(cfg.aternos_password, "pass")
        self.assertEqual(cfg.server_name, "mi-servidor.aternos.me")
        self.assertEqual(cfg.channel_name, "bot-cmnds")
        self.assertEqual(cfg.start_timeout, 600.0)
        self.assertEqual(cfg.poll_interval, 5.0)
        self.assertEqual(cfg.ping_timeout, 5.0)

    def test_load_config_reads_optional_overrides(self):
        env = self.base_env()
        env.update(
            {
                "CHANNEL_NAME": "comandos",
                "START_TIMEOUT_SECONDS": "120",
                "STATUS_POLL_INTERVAL_SECONDS": "2.5",
                "PING_TIMEOUT_SECONDS": "1.5",
            }
        )

        cfg = bot.load_config(env)

        self.assertEqual(cfg.channel_name, "comandos")
        self.assertEqual(cfg.start_timeout, 120.0)
        self.assertEqual(cfg.poll_interval, 2.5)
        self.assertEqual(cfg.ping_timeout, 1.5)

    def test_load_config_missing_required_variable_names_it(self):
        env = self.base_env()
        del env["DISCORD_TOKEN"]

        with self.assertRaises(ValueError) as ctx:
            bot.load_config(env)

        self.assertIn("DISCORD_TOKEN", str(ctx.exception))

    def test_load_config_rejects_invalid_timeouts(self):
        for value in ("0", "-1", "abc"):
            with self.subTest(value=value):
                env = self.base_env()
                env["START_TIMEOUT_SECONDS"] = value
                with self.assertRaises(ValueError) as ctx:
                    bot.load_config(env)
                self.assertIn("START_TIMEOUT_SECONDS", str(ctx.exception))

    def test_normalize_server_name(self):
        self.assertEqual(
            bot.normalize_server_name("HTTPS://Foo.Aternos.me:1234/bar/"),
            "foo.aternos.me",
        )
        self.assertEqual(
            bot.normalize_server_name("foo.aternos.me."),
            "foo.aternos.me",
        )


class FindServerTests(unittest.TestCase):
    def make_server(self, domain):
        return SimpleNamespace(domain=domain, fetch=Mock())

    def test_find_server_matches_domain_after_fetch(self):
        other = self.make_server("otro.aternos.me")
        match = self.make_server("Mi-Servidor.aternos.me")
        client = SimpleNamespace(
            account=SimpleNamespace(list_servers=lambda: [other, match])
        )

        result = bot.find_server(client, "https://mi-servidor.aternos.me:25565")

        self.assertIs(result, match)
        other.fetch.assert_called_once()
        match.fetch.assert_called_once()

    def test_find_server_no_match_lists_available_domains(self):
        other = self.make_server("otro.aternos.me")
        client = SimpleNamespace(
            account=SimpleNamespace(list_servers=lambda: [other])
        )

        with self.assertRaises(RuntimeError) as ctx:
            bot.find_server(client, "no-existe.aternos.me")

        self.assertIn("no-existe.aternos.me", str(ctx.exception))
        self.assertIn("otro.aternos.me", str(ctx.exception))

    def test_find_server_without_servers_raises(self):
        client = SimpleNamespace(account=SimpleNamespace(list_servers=lambda: []))

        with self.assertRaises(RuntimeError):
            bot.find_server(client, "mi-servidor.aternos.me")


class FakeWss:
    def __init__(self):
        self.connected = False
        self.closed = False

    async def connect(self):
        self.connected = True

    async def close(self):
        self.closed = True


class FakeServer:
    def __init__(self, fail=False):
        self.wss_obj = FakeWss()
        self.autoconfirm = None
        self.started = False
        self.fail = fail

    def wss(self, autoconfirm=False):
        self.autoconfirm = autoconfirm
        return self.wss_obj

    def start(self):
        self.started = True
        if self.fail:
            raise RuntimeError("start failed")


class StartAndWaitTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_true_when_ping_comes_online(self):
        server = FakeServer()
        ping = AsyncMock(return_value=True)

        with patch.object(bot, "ping_server", ping):
            result = await bot.start_and_wait(
                server,
                "mi-servidor.aternos.me:25565",
                timeout=1,
                poll_interval=0.01,
                ping_timeout=0.5,
            )

        self.assertTrue(result)
        self.assertTrue(server.started)
        self.assertTrue(server.autoconfirm)
        self.assertTrue(server.wss_obj.connected)
        self.assertTrue(server.wss_obj.closed)
        ping.assert_awaited_with("mi-servidor.aternos.me:25565", 0.5)

    async def test_returns_false_when_timeout_expires(self):
        server = FakeServer()
        ping = AsyncMock(return_value=False)

        with patch.object(bot, "ping_server", ping):
            result = await bot.start_and_wait(
                server,
                "mi-servidor.aternos.me:25565",
                timeout=0.05,
                poll_interval=0.01,
                ping_timeout=0.5,
            )

        self.assertFalse(result)
        self.assertTrue(server.wss_obj.closed)
        self.assertGreaterEqual(ping.await_count, 1)

    async def test_closes_websocket_when_start_fails(self):
        server = FakeServer(fail=True)
        ping = AsyncMock(return_value=False)

        with patch.object(bot, "ping_server", ping):
            with self.assertRaises(RuntimeError):
                await bot.start_and_wait(
                    server,
                    "mi-servidor.aternos.me:25565",
                    timeout=1,
                    poll_interval=0.01,
                    ping_timeout=0.5,
                )

        self.assertTrue(server.wss_obj.closed)
        ping.assert_not_awaited()

    async def test_returns_true_when_aternos_reports_online_even_if_ping_fails(self):
        server = FakeServer()
        server.status = "online"
        server.is_online = True
        ping = AsyncMock(return_value=False)

        with patch.object(bot, "ping_server", ping):
            result = await bot.start_and_wait(
                server,
                "mi-servidor.aternos.me:0",
                timeout=1,
                poll_interval=0.01,
                ping_timeout=0.5,
            )

        self.assertTrue(result)
        self.assertTrue(server.wss_obj.closed)
        ping.assert_not_awaited()

    async def test_uses_updated_server_address_for_ping(self):
        server = FakeServer()
        server.address = "mi-servidor.aternos.me:45678"
        ping = AsyncMock(return_value=True)

        with patch.object(bot, "ping_server", ping):
            result = await bot.start_and_wait(
                server,
                "mi-servidor.aternos.me:25565",
                timeout=1,
                poll_interval=0.01,
                ping_timeout=0.5,
            )

        self.assertTrue(result)
        ping.assert_awaited_with("mi-servidor.aternos.me:45678", 0.5)


class FakeAuthor:
    def __init__(self, name, is_bot=False):
        self.name = name
        self.bot = is_bot
        self.id = 1

    def __str__(self):
        return self.name


class FakeMessage:
    def __init__(self, content, author="Alice#1234", channel_name="bot-cmnds", is_bot=False):
        self.content = content
        self.author = FakeAuthor(author, is_bot)
        self.channel = SimpleNamespace(name=channel_name, send=AsyncMock())
        self.guild = object()
        self._state = None
        self.attachments = []


class FakeContext(bot.commands.Context):
    async def send(self, *args, **kwargs):
        return await self.channel.send(*args, **kwargs)


class TestAternosDiscordBot(bot.AternosDiscordBot):
    async def get_context(self, origin, /, *, cls=FakeContext):
        return await super().get_context(origin, cls=cls)


class DiscordBotTests(unittest.IsolatedAsyncioTestCase):
    def make_config(self):
        return bot.Config(
            discord_token="token",
            aternos_username="user",
            aternos_password="pass",
            server_name="mi-servidor.aternos.me",
        )

    async def make_bot(self):
        discord_bot = TestAternosDiscordBot(self.make_config())
        await discord_bot._async_setup_hook()
        discord_bot._connection.user = SimpleNamespace(id=999)
        await discord_bot.setup_hook()
        return discord_bot

    async def process_message(self, discord_bot, message):
        message._state = discord_bot._connection
        await discord_bot.on_message(message)

    async def test_bot_registers_expected_commands(self):
        discord_bot = await self.make_bot()

        self.assertEqual(
            set(discord_bot.all_commands),
            {"hello", "server_start", "server_stop"},
        )

    async def test_commands_remain_case_insensitive_and_trim_whitespace(self):
        discord_bot = await self.make_bot()
        message = FakeMessage("  ?HELLO  ")

        await self.process_message(discord_bot, message)

        message.channel.send.assert_awaited_once_with("Hello Alice!")

    async def test_unknown_and_extra_argument_messages_are_ignored(self):
        discord_bot = await self.make_bot()
        messages = [
            FakeMessage("?unknown"),
            FakeMessage("?hello extra"),
            FakeMessage("?server_start extra"),
        ]
        factory = Mock()

        with patch.object(bot, "create_aternos_server", factory):
            for message in messages:
                await self.process_message(discord_bot, message)

        factory.assert_not_called()
        for message in messages:
            message.channel.send.assert_not_awaited()

    async def test_commands_are_ignored_outside_configured_channel(self):
        discord_bot = await self.make_bot()
        message = FakeMessage("?hello", channel_name="general")

        await self.process_message(discord_bot, message)

        message.channel.send.assert_not_awaited()

    async def test_commands_are_ignored_in_dms(self):
        discord_bot = await self.make_bot()
        message = FakeMessage("?hello")
        message.guild = None
        message.channel = SimpleNamespace(
            name=discord_bot.config.channel_name, send=AsyncMock()
        )

        await self.process_message(discord_bot, message)

        message.channel.send.assert_not_awaited()

    async def test_bot_authored_commands_are_ignored(self):
        discord_bot = await self.make_bot()
        message = FakeMessage("?hello", is_bot=True)

        await self.process_message(discord_bot, message)

        message.channel.send.assert_not_awaited()

    async def test_bot_enables_message_content_intent(self):
        discord_bot = await self.make_bot()

        self.assertTrue(discord_bot.intents.message_content)
        self.assertTrue(discord_bot.intents.messages)

    async def test_create_aternos_server_logs_in_and_selects_server(self):
        server = SimpleNamespace(
            domain="mi-servidor.aternos.me", fetch=Mock()
        )
        fake_client = SimpleNamespace(
            login=Mock(),
            account=SimpleNamespace(list_servers=lambda: [server]),
        )

        with patch.object(bot, "Client", return_value=fake_client):
            result = bot.create_aternos_server(self.make_config())

        self.assertIs(result, server)
        fake_client.login.assert_called_once_with("user", "pass")

    async def test_get_server_caches_selected_server(self):
        discord_bot = await self.make_bot()
        server = object()
        factory = Mock(return_value=server)

        with patch.object(bot, "create_aternos_server", factory):
            first = await discord_bot.get_server()
            second = await discord_bot.get_server()

        self.assertIs(first, server)
        self.assertIs(second, server)
        factory.assert_called_once_with(discord_bot.config)

    async def test_hello_command_replies_in_configured_channel(self):
        discord_bot = await self.make_bot()
        message = FakeMessage("?hello")

        await self.process_message(discord_bot, message)

        message.channel.send.assert_awaited_once_with("Hello Alice!")

    async def test_ignores_bots_other_channels_and_dms(self):
        discord_bot = await self.make_bot()
        bot_message = FakeMessage("?hello", is_bot=True)
        other_channel = FakeMessage("?hello", channel_name="general")
        dm = FakeMessage("?hello")
        dm.channel = SimpleNamespace(send=AsyncMock())

        for message in (bot_message, other_channel, dm):
            await self.process_message(discord_bot, message)

        for message in (bot_message, other_channel, dm):
            message.channel.send.assert_not_awaited()

    async def test_start_command_announces_when_online(self):
        discord_bot = await self.make_bot()
        server = SimpleNamespace(address="mi-servidor.aternos.me:25565")
        message = FakeMessage("?server_start")
        start_wait = AsyncMock(return_value=True)

        with patch.object(bot, "create_aternos_server", return_value=server):
            with patch.object(bot, "start_and_wait", start_wait):
                await self.process_message(discord_bot, message)

        texts = [call.args[0] for call in message.channel.send.await_args_list]
        self.assertTrue(any("Iniciando" in text for text in texts))
        self.assertTrue(
            any("mi-servidor.aternos.me:25565" in text for text in texts)
        )

    async def test_start_command_reports_timeout(self):
        discord_bot = await self.make_bot()
        server = SimpleNamespace(address="mi-servidor.aternos.me:25565")
        message = FakeMessage("?server_start")

        with patch.object(bot, "create_aternos_server", return_value=server):
            with patch.object(
                bot, "start_and_wait", AsyncMock(return_value=False)
            ):
                await self.process_message(discord_bot, message)

        texts = " ".join(
            call.args[0] for call in message.channel.send.await_args_list
        )
        self.assertIn("no estuvo en línea", texts.lower())

    async def test_start_command_reports_error(self):
        discord_bot = await self.make_bot()
        message = FakeMessage("?server_start")

        with patch.object(
            bot, "create_aternos_server", side_effect=RuntimeError("boom")
        ):
            await self.process_message(discord_bot, message)

        texts = " ".join(
            call.args[0] for call in message.channel.send.await_args_list
        )
        self.assertIn("boom", texts)

    async def test_second_command_reports_operation_in_progress(self):
        discord_bot = await self.make_bot()
        message = FakeMessage("?server_start")

        async with discord_bot._operation_lock:
            await self.process_message(discord_bot, message)

        message.channel.send.assert_awaited_once()
        self.assertIn(
            "operación en curso",
            message.channel.send.await_args.args[0].lower(),
        )

    async def test_failed_start_invalidates_cached_server(self):
        discord_bot = await self.make_bot()
        first_server = SimpleNamespace(address="mi-servidor.aternos.me:25565")
        second_server = SimpleNamespace(address="mi-servidor.aternos.me:25565")
        factory = Mock(side_effect=[first_server, second_server])
        start_wait = AsyncMock(side_effect=[RuntimeError("sesión expirada"), True])

        with patch.object(bot, "create_aternos_server", factory):
            with patch.object(bot, "start_and_wait", start_wait):
                await self.process_message(discord_bot, FakeMessage("?server_start"))
                await self.process_message(discord_bot, FakeMessage("?server_start"))

        self.assertEqual(factory.call_count, 2)
        self.assertIs(discord_bot._aternos_server, second_server)

    async def test_failed_stop_invalidates_cached_server(self):
        discord_bot = await self.make_bot()
        first_server = SimpleNamespace(
            stop=Mock(side_effect=RuntimeError("sesión expirada"))
        )
        second_server = SimpleNamespace(stop=Mock())
        factory = Mock(side_effect=[first_server, second_server])

        with patch.object(bot, "create_aternos_server", factory):
            await self.process_message(discord_bot, FakeMessage("?server_stop"))
            await self.process_message(discord_bot, FakeMessage("?server_stop"))

        self.assertEqual(factory.call_count, 2)
        second_server.stop.assert_called_once()
        self.assertIs(discord_bot._aternos_server, second_server)

    async def test_stop_command_stops_server(self):
        discord_bot = await self.make_bot()
        server = SimpleNamespace(stop=Mock())
        message = FakeMessage("?server_stop")

        with patch.object(bot, "create_aternos_server", return_value=server):
            await self.process_message(discord_bot, message)

        server.stop.assert_called_once()
        texts = " ".join(
            call.args[0] for call in message.channel.send.await_args_list
        )
        self.assertIn("detenido", texts.lower())

    async def test_main_fails_cleanly_without_env(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(SystemExit) as ctx:
                bot.main()

        self.assertIn("DISCORD_TOKEN", str(ctx.exception))
