"""Cliente mínimo para la API actual de Aternos.

Sustituye a `python-aternos`, que quedó sin mantenimiento y falla con el
nuevo frontend de Aternos (login con `X-Ajax-Token`, peticiones JSON y
rutas `/ajax/server/...?SERVER=<id>`).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import js2py
from cloudscraper import CloudScraper
from lxml import html as lxml_html

logger = logging.getLogger(__name__)

BASE_URL = "https://aternos.org"
SESSION_FILE = Path(
    os.environ.get("ATERNOS_SESSION_FILE", "~/.aternos_session")
).expanduser()
REQUEST_TIMEOUT = 20

_ARROW_SCRIPT = r"\(\(\)\s*=>\s*(.*)\)\(\)\s*;?\s*$"
_REVERSE_ARROW = re.compile(
    r"(?:\(\s*s\s*\)|\bs)\s*=>\s*s\.split\((['\"])\1\)\.reverse\(\)\.join\((['\"])\2\)"
)
_LAST_STATUS_RE = re.compile(r"var lastStatus\s*=\s*(\{.+?\});", re.S)


class AternosError(RuntimeError):
    """Error genérico del cliente de Aternos."""


class AternosLoginError(AternosError):
    """No se pudo iniciar sesión en Aternos."""


class AternosCaptchaError(AternosLoginError):
    """Aternos exige resolver un captcha hCaptcha para iniciar sesión."""


class AternosStartError(AternosError):
    """Aternos rechazó el inicio del servidor."""


def _strip_comments(script: str) -> str:
    return re.sub(r"/\*.+?\*/", "", script, flags=re.S)


def _arrow_to_function(script: str) -> str:
    """Convierte el script de AJAX_TOKEN a sintaxis que entiende Js2Py."""
    code = _strip_comments(script).strip()
    code = _REVERSE_ARROW.sub(
        "function(s){return s.split('').reverse().join('')}", code
    )
    match = re.match(_ARROW_SCRIPT, code, flags=re.S)
    if match is None:
        return code
    body = match.group(1).strip()
    if body.startswith("{"):
        return f"(function() {body})();"
    return f"(function() {{ return {body}; }})();"


def _new_interpreter():
    """Crea un intérprete Js2Py con un DOM mínimo de navegador.

    Ojo: `document.prepend` y `document.append` deben ser funciones
    distintas. Aternos comprueba `prepend !== append` para decidir si el
    cliente es un navegador real o un bot.
    """
    ctx = js2py.EvalJs()
    ctx.execute(
        """
        window.Map = function(_i){ };
        window.setTimeout = function(_f,_t){ };
        window.setInterval = function(_f,_t){ };
        window.encodeURIComponent = window.Map;
        window.document = { };
        document.doctype = { };
        document.currentScript = { };
        document.getElementById = window.Map;
        document.prepend = function(){ };
        document.append = function(){ };
        document.appendChild = window.Map;
        """
    )
    return ctx


def _extract_ajax_token(page_html: str) -> str:
    """Extrae y evalúa el `AJAX_TOKEN` embebido en la página de Aternos."""
    head_match = re.search(r"<head>(.*?)</head>", page_html, re.S | re.I)
    head = head_match.group(1) if head_match else page_html
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", head, re.S | re.I)
    candidates = [
        s.strip() for s in scripts if "AJA" in s and "TOKEN" in s
    ]
    if not candidates:
        raise AternosError("No se encontró AJAX_TOKEN en la página de Aternos")

    for script in candidates:
        try:
            ctx = _new_interpreter()
            ctx.execute(_arrow_to_function(script))
            token = str(ctx["AJAX_TOKEN"])
        except Exception:  # probamos con el siguiente candidato
            continue
        if token and token != "undefined":
            return token

    raise AternosError("No se pudo calcular AJAX_TOKEN de Aternos")


class Account:
    """Acceso a la lista de servidores de la cuenta."""

    def __init__(self, client: "Client") -> None:
        self._client = client

    def list_servers(self) -> List["AternosServer"]:
        resp = self._client._http("GET", f"{BASE_URL}/servers/")
        if "/servers" not in resp.url:
            raise AternosError(
                "La sesión de Aternos no es válida; vuelve a iniciar sesión"
            )
        try:
            self._client._token = _extract_ajax_token(resp.text)
        except AternosError:
            pass
        tree = lxml_html.fromstring(resp.content)
        ids = tree.xpath('//div[@class="server-body"]/@data-id')
        return [AternosServer(self._client, sid) for sid in ids]


class Client:
    """Cliente de Aternos con login, sesión persistente y acciones de servidor."""

    def __init__(self) -> None:
        self.session = CloudScraper()
        self.account = Account(self)
        self._lock = threading.RLock()
        self._token = ""
        self._username: Optional[str] = None
        self._password: Optional[str] = None

    # -- HTTP -----------------------------------------------------------------

    def _http(self, method: str, url: str, **kwargs: Any):
        kwargs.setdefault("timeout", REQUEST_TIMEOUT)
        with self._lock:
            return self.session.request(method, url, **kwargs)

    def _ajax_headers(self, referer: str) -> Dict[str, str]:
        return {
            "X-Ajax-Token": self._ensure_token(),
            "Content-Type": "application/json",
            "Origin": BASE_URL,
            "Referer": referer,
        }

    def _ensure_token(self) -> str:
        if not self._token:
            resp = self._http("GET", f"{BASE_URL}/go/")
            resp.raise_for_status()
            self._token = _extract_ajax_token(resp.text)
        return self._token

    def _ajax_post(
        self,
        endpoint: str,
        payload: Mapping[str, Any],
        *,
        server_id: Optional[str] = None,
        retry_login: bool = True,
    ) -> Dict[str, Any]:
        params = {"SERVER": server_id} if server_id else None
        referer = f"{BASE_URL}/server" if server_id else f"{BASE_URL}/go/"
        headers = self._ajax_headers(referer)
        resp = self._http(
            "POST",
            f"{BASE_URL}/ajax/{endpoint}",
            params=params,
            headers=headers,
            data=json.dumps(payload),
        )
        if resp.status_code in (401, 418) and retry_login and self._username:
            logger.info(
                "Sesión de Aternos caducada (HTTP %s); reintentando login",
                resp.status_code,
            )
            self._do_login(self._username, self._password or "")
            return self._ajax_post(
                endpoint,
                payload,
                server_id=server_id,
                retry_login=False,
            )
        if resp.status_code in (401, 418):
            raise AternosError(
                "Aternos rechazó la petición "
                f"(HTTP {resp.status_code}); inicia sesión de nuevo"
            )
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError as exc:
            raise AternosError(
                "Respuesta no válida de Aternos"
            ) from exc
        if not isinstance(data, dict):
            raise AternosError("Respuesta no válida de Aternos")
        return data

    # -- Sesión ---------------------------------------------------------------

    def login(self, username: str, password: str) -> None:
        self._username = username
        self._password = password

        if self._restore_session() and self._session_is_valid():
            logger.info("Sesión de Aternos restaurada desde %s", SESSION_FILE)
            return

        self._do_login(username, password)

    def _do_login(self, username: str, password: str) -> None:
        self._token = ""
        with self._lock:
            self.session.cookies.clear()
        resp = self._http("GET", f"{BASE_URL}/go/")
        resp.raise_for_status()
        self._token = _extract_ajax_token(resp.text)

        md5 = hashlib.md5(password.encode("utf-8")).hexdigest()
        login_resp = self._http(
            "POST",
            f"{BASE_URL}/ajax/account/login",
            headers=self._ajax_headers(f"{BASE_URL}/go/"),
            data=json.dumps({"username": username, "password": md5}),
        )

        try:
            payload = login_resp.json()
        except ValueError as exc:
            raise AternosLoginError(
                f"Aternos respondió HTTP {login_resp.status_code} al iniciar sesión"
            ) from exc

        if not isinstance(payload, dict):
            raise AternosLoginError("Respuesta de login no válida de Aternos")

        data = payload.get("data") or {}
        if not payload.get("success"):
            error = str(payload.get("error") or data.get("error") or "")
            if data.get("requireCaptcha") or "captcha" in error.lower():
                raise AternosCaptchaError(
                    "Aternos pidió un captcha hCaptcha para iniciar sesión. "
                    "Espera unos minutos e inténtalo de nuevo (o inicia sesión "
                    "en el navegador para renovar la sesión)."
                )
            raise AternosLoginError(
                "No se pudo iniciar sesión en Aternos: "
                + (error or "usuario o contraseña incorrectos")
            )

        if data.get("show2FA"):
            raise AternosLoginError(
                "La cuenta de Aternos tiene verificación en dos pasos (2FA) "
                "activada y este bot no la soporta"
            )

        if not self.session.cookies.get("ATERNOS_SESSION"):
            raise AternosLoginError(
                "Aternos no devolvió la cookie de sesión tras el login"
            )

        self._save_session()
        logger.info("Sesión iniciada en Aternos correctamente")

    def _restore_session(self) -> bool:
        try:
            raw = SESSION_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            return False
        if not raw or not raw.isalnum():
            return False
        with self._lock:
            self.session.cookies["ATERNOS_SESSION"] = raw
        return True

    def _session_is_valid(self) -> bool:
        try:
            resp = self._http("GET", f"{BASE_URL}/servers/")
        except Exception as exc:  # red caída o timeout
            logger.debug("No se pudo validar la sesión guardada: %s", exc)
            return False
        if "/servers" not in resp.url:
            with self._lock:
                self.session.cookies.pop("ATERNOS_SESSION", None)
            return False
        try:
            self._token = _extract_ajax_token(resp.text)
        except AternosError:
            self._token = ""
        return True

    def _save_session(self) -> None:
        session = self.session.cookies.get("ATERNOS_SESSION")
        if not session:
            return
        try:
            fd = os.open(
                SESSION_FILE,
                os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                0o600,
            )
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(session)
            os.chmod(SESSION_FILE, 0o600)
        except OSError as exc:
            logger.warning("No se pudo guardar la sesión de Aternos: %s", exc)


class QueueAutoConfirmer:
    """Sustituye al WebSocket de Aternos.

    Consulta periódicamente el estado del servidor y confirma la cola de
    inicio mediante la API AJAX cuando Aternos lo pide.
    """

    def __init__(
        self,
        server: "AternosServer",
        autoconfirm: bool = False,
        interval: float = 5.0,
    ) -> None:
        self._server = server
        self._autoconfirm = autoconfirm
        self._interval = interval
        self._task: Optional[asyncio.Task] = None

    async def connect(self) -> None:
        if not self._autoconfirm:
            return
        await asyncio.to_thread(self._check_once)
        self._task = asyncio.create_task(self._loop())

    async def _loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self._interval)
                await asyncio.to_thread(self._check_once)
        except asyncio.CancelledError:
            return

    def _check_once(self) -> None:
        try:
            self._server.fetch()
            if self._server.queue_pending:
                logger.info("Confirmando la cola de inicio en Aternos")
                self._server.confirm_queue()
        except Exception as exc:  # el bucle no debe morir por un fallo puntual
            logger.warning("No se pudo comprobar la cola de Aternos: %s", exc)

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None


class AternosServer:
    """Servidor de Aternos con las operaciones que usa el bot."""

    _STATUS_ERRORS = {
        "file": "los archivos del servidor no están disponibles",
        "wrongversion": "la versión del software no está disponible",
        "size": "el mundo supera el tamaño máximo permitido",
        "currently": "la acción no es posible en este momento",
        "credits": "faltan créditos de Aternos",
    }

    def __init__(self, client: Client, servid: str) -> None:
        self._client = client
        self.servid = servid
        self._info: Dict[str, Any] = {}

    def fetch(self) -> Dict[str, Any]:
        resp = self._client._http(
            "GET",
            f"{BASE_URL}/server",
            cookies={"ATERNOS_SERVER": self.servid},
        )
        resp.raise_for_status()
        match = _LAST_STATUS_RE.search(resp.text)
        if match is None:
            raise AternosError(
                "No se pudo leer el estado del servidor de Aternos"
            )
        self._info = json.loads(match.group(1))
        return self._info

    @property
    def domain(self) -> str:
        return self._info["ip"]

    @property
    def port(self) -> int:
        return self._info["port"]

    @property
    def address(self) -> str:
        return f"{self.domain}:{self.port}"

    @property
    def status(self) -> str:
        return self._info.get("lang") or self._info.get("class", "")

    @property
    def is_online(self) -> bool:
        return (
            self._info.get("status") == 1
            or self._info.get("class") == "online"
            or self._info.get("lang") == "online"
        )

    @property
    def queue_pending(self) -> bool:
        queue = self._info.get("queue")
        return isinstance(queue, dict) and queue.get("pending") == "pending"

    def start(
        self,
        headstart: bool = False,
        access_credits: bool = False,
        accepteula: bool = True,
    ) -> None:
        payload = {"access-credits": bool(access_credits)}
        result = self._client._ajax_post(
            "server/start", payload, server_id=self.servid
        )
        data = result.get("data") or {}
        status = data.get("status") if isinstance(data, dict) else None

        if not result.get("success") and status == "eula" and accepteula:
            retry_payload = {**payload, "acceptEula": True}
            result = self._client._ajax_post(
                "server/start", retry_payload, server_id=self.servid
            )
            data = result.get("data") or {}
            status = data.get("status") if isinstance(data, dict) else None

        if status == "already":
            logger.info("El servidor de Aternos ya estaba iniciado o iniciándose")
            return

        if not result.get("success"):
            detail = (
                self._STATUS_ERRORS.get(status or "")
                or result.get("error")
                or status
                or "error desconocido"
            )
            raise AternosStartError(f"No se pudo iniciar el servidor: {detail}")

    def confirm_queue(self) -> None:
        result = self._client._ajax_post(
            "server/confirm-queue", {}, server_id=self.servid
        )
        if not result.get("success"):
            logger.warning(
                "Aternos no confirmó la cola: %s", result.get("error")
            )

    def stop(self) -> None:
        result = self._client._ajax_post(
            "server/stop", {}, server_id=self.servid
        )
        if not result.get("success"):
            raise AternosError(
                "No se pudo detener el servidor: "
                + str(result.get("error") or "error desconocido")
            )

    def restart(self) -> None:
        result = self._client._ajax_post(
            "server/restart", {}, server_id=self.servid
        )
        if not result.get("success"):
            raise AternosError(
                "No se pudo reiniciar el servidor: "
                + str(result.get("error") or "error desconocido")
            )

    def wss(self, autoconfirm: bool = False) -> QueueAutoConfirmer:
        """Devuelve el confirmador de cola (misma interfaz que la antigua API)."""
        return QueueAutoConfirmer(self, autoconfirm=autoconfirm)
