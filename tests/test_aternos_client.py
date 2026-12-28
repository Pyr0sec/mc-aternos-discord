import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import client as ac


TOKEN_SCRIPT = """<head><script type='text/javascript'>(() => /*window[AJAX_TOKEN]=(window["document"]["prepend"]!==window["document"]["append"])?"NAVEGADOR":"BOT";*/{window[["EN","K","X_TO","AJA"].reverse().join('')]=(window[["ap","M"].reverse().join('')]["prototype"]&&window["document"]&&window["document"]["getElementById"]&&window[["oemiTtes","tu"].map(s => s.split('').reverse().join('')).join('')]&&window["document"]["prepend"]&&window["document"]["prepend"]!==window["document"]["append"])?("NAVE"+"GADOR"):("BO"+"T");})();</script></head>"""


class TokenExtractionTests(unittest.TestCase):
    def test_uses_browser_branch_of_aternos_check(self):
        self.assertEqual(ac._extract_ajax_token(TOKEN_SCRIPT), "NAVEGADOR")

    def test_raises_when_page_has_no_token_script(self):
        with self.assertRaises(ac.AternosError):
            ac._extract_ajax_token("<head></head><body>login</body>")


class ServerTests(unittest.TestCase):
    def make_client(self):
        client = SimpleNamespace()
        client._http = Mock()
        client._ajax_post = Mock()
        return client

    def make_server(self, client=None):
        return ac.AternosServer(client or self.make_client(), "srv-1")

    def test_fetch_parses_last_status(self):
        client = self.make_client()
        client._http.return_value = SimpleNamespace(
            text=(
                "<script>var lastStatus = "
                '{"ip":"Mi-Servidor.aternos.me","port":25565,'
                '"status":2,"lang":"starting",'
                '"queue":{"pending":"pending"}};'
                "</script>"
            ),
            raise_for_status=Mock(),
        )
        server = self.make_server(client)

        server.fetch()

        self.assertEqual(server.domain, "Mi-Servidor.aternos.me")
        self.assertEqual(server.port, 25565)
        self.assertEqual(server.address, "Mi-Servidor.aternos.me:25565")
        self.assertEqual(server.status, "starting")
        self.assertTrue(server.queue_pending)
        client._http.assert_called_once_with(
            "GET",
            "https://aternos.org/server",
            cookies={"ATERNOS_SERVER": "srv-1"},
        )

    def test_start_retries_with_accept_eula(self):
        client = self.make_client()
        client._ajax_post.side_effect = [
            {"success": False, "error": None, "data": {"status": "eula"}},
            {"success": True, "error": None, "data": {"status": "inline"}},
        ]
        server = self.make_server(client)

        server.start()

        self.assertEqual(client._ajax_post.call_count, 2)
        first = client._ajax_post.call_args_list[0]
        second = client._ajax_post.call_args_list[1]
        self.assertEqual(first.args[0], "server/start")
        self.assertEqual(first.args[1], {"access-credits": False})
        self.assertEqual(first.kwargs, {"server_id": "srv-1"})
        self.assertEqual(
            second.args[1], {"access-credits": False, "acceptEula": True}
        )
        self.assertEqual(second.kwargs, {"server_id": "srv-1"})

    def test_start_already_is_not_an_error(self):
        client = self.make_client()
        client._ajax_post.return_value = {
            "success": False,
            "error": None,
            "data": {"status": "already"},
        }
        server = self.make_server(client)

        server.start()

        client._ajax_post.assert_called_once()

    def test_start_raises_clear_error_on_rejection(self):
        client = self.make_client()
        client._ajax_post.return_value = {
            "success": False,
            "error": None,
            "data": {"status": "credits"},
        }
        server = self.make_server(client)

        with self.assertRaisesRegex(ac.AternosStartError, "créditos"):
            server.start()

    def test_stop_raises_when_aternos_rejects(self):
        client = self.make_client()
        client._ajax_post.return_value = {
            "success": False,
            "error": "boom",
            "data": None,
        }
        server = self.make_server(client)

        with self.assertRaisesRegex(ac.AternosError, "boom"):
            server.stop()

    def test_queue_confirmer_confirms_pending_queue(self):
        server = self.make_server()
        server._info = {"queue": {"pending": "pending"}}
        server.fetch = Mock()
        server.confirm_queue = Mock()
        confirmer = ac.QueueAutoConfirmer(server, autoconfirm=True)

        confirmer._check_once()

        server.fetch.assert_called_once()
        server.confirm_queue.assert_called_once()

    def test_queue_confirmer_ignores_non_pending_status(self):
        server = self.make_server()
        server._info = {"queue": None}
        server.fetch = Mock()
        server.confirm_queue = Mock()
        confirmer = ac.QueueAutoConfirmer(server, autoconfirm=True)

        confirmer._check_once()

        server.confirm_queue.assert_not_called()

    def test_is_online_reflects_aternos_status(self):
        server = self.make_server()
        server._info = {"status": 2, "class": "loading", "lang": "starting"}
        self.assertFalse(server.is_online)

        server._info = {"status": 1, "class": "loading", "lang": "loading"}
        self.assertTrue(server.is_online)

        server._info = {"status": 0, "class": "online", "lang": "offline"}
        self.assertTrue(server.is_online)

        server._info = {"status": 0, "class": "offline", "lang": "online"}
        self.assertTrue(server.is_online)

        server._info = {"status": 0, "class": "offline", "lang": "offline"}
        self.assertFalse(server.is_online)


if __name__ == "__main__":
    unittest.main()
