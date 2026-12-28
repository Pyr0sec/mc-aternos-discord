# Bot de Discord para Aternos

Bot de Discord que inicia, detiene y comprueba un servidor de Minecraft alojado en Aternos desde un canal del servidor, sin tener que entrar a la web de Aternos. Conserva los comandos originales (`?hello`, `?server_start`, `?server_stop`) y la configuración mediante variables de entorno.

## Requisitos

- Python **3.11.9** (fijado en `runtime.txt` y `.python-version`; no uses Python 3.12 o posterior, porque las versiones fijadas de `lxml` y `Js2Py` no instalan en versiones más nuevas).
- Una cuenta de Aternos con un servidor.
- Una aplicación de bot en Discord.

## Configurar el bot en Discord

1. Entra al [Discord Developer Portal](https://discord.com/developers/applications) y crea una aplicación.
2. En la sección **Bot**, copia el token (se usará como `DISCORD_TOKEN`).
3. En **Privileged Gateway Intents**, activa **Message Content Intent**. El bot lo declara en el código, pero debe estar habilitado también en el portal; si no, no recibirá el contenido de los mensajes.
4. Invita el bot a tu servidor desde **OAuth2 > URL Generator**, con el scope `bot` y los permisos necesarios para ver canales, leer historial y enviar mensajes.

## Instalación

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m pip check
python -m unittest discover -s tests -v
```

## Configuración

Copia `.env.example` a `.env` y rellena los valores:

```bash
cp .env.example .env
```

El bot lee las variables del entorno del proceso; no carga `.env` automáticamente. Para ejecutarlo en local puedes exportarlas así:

```bash
set -a
source .env
set +a
python bot.py
```

| Variable | Obligatoria | Valor por defecto | Descripción |
| --- | --- | --- | --- |
| `DISCORD_TOKEN` | Sí | — | Token del bot de Discord. |
| `ATERNOS_USERNAME` | Sí | — | Usuario de Aternos. |
| `ATERNOS_PASSWORD` | Sí | — | Contraseña de Aternos. |
| `ATERNOS_SERVER_NAME` | Sí | — | Dominio del servidor en Aternos (p. ej. `mi-servidor.aternos.me`, no el nombre visible). Se normaliza a minúsculas y se ignoran esquema, puerto y ruta. |
| `CHANNEL_NAME` | No | `bot-cmnds` | Nombre del canal donde el bot escucha los comandos. |
| `START_TIMEOUT_SECONDS` | No | `600` | Segundos máximos de espera a que el servidor responda tras `?server_start`. |
| `STATUS_POLL_INTERVAL_SECONDS` | No | `5` | Segundos entre intentos de ping durante el arranque. |
| `PING_TIMEOUT_SECONDS` | No | `5` | Timeout de cada ping al servidor. |
| `ATERNOS_SESSION_FILE` | No | `~/.aternos_session` | Ruta del archivo donde se guarda la cookie de sesión de Aternos (en hosting conviene usar `./.aternos_session`). |

Si falta una variable obligatoria o un valor numérico no es un número positivo, el bot termina al arrancar con un mensaje de configuración claro.

El bot usa la API actual de Aternos mediante `client.py` (login JSON con cabecera `X-Ajax-Token`). Al iniciar sesión guarda la cookie en `~/.aternos_session` (permisos `600`) para reutilizarla y no repetir el login en cada arranque. Si Aternos muestra un captcha hCaptcha tras varios intentos fallidos, espera unos minutos e inténtalo de nuevo.

## Comandos

El bot solo responde en el canal configurado (`bot-cmnds` por defecto); ignora mensajes directos, mensajes de otros bots y mensajes de otros canales.

- `?hello`: responde con un saludo para comprobar que el bot está conectado.
- `?server_start`: inicia el servidor y espera hasta que responda o venza `START_TIMEOUT_SECONDS`, informando del resultado en el canal.
- `?server_stop`: detiene el servidor.

Solo se atiende una operación de arranque/parada a la vez; si llega otro comando mientras hay una en curso, el bot responde que ya hay una operación en curso. El servidor se selecciona comparando su dominio con `ATERNOS_SERVER_NAME`; si no coincide con ninguno de la cuenta, el error lista los dominios disponibles.

> Nota: Aternos es un servicio gratuito y el arranque puede tardar varios minutos en cola. Tras iniciar, el servidor suele tener una ventana limitada para conectarse antes de detenerse automáticamente.

## Ejecución local

```bash
python bot.py
```

## Despliegue

El `Procfile` define el proceso worker:

```text
worker: python bot.py
```

Configura las variables de entorno en el panel del proveedor (no subas `.env` al repositorio).

- **Railway**: crea un proyecto desde el repositorio, deja que use el `Procfile` y añade las variables en **Variables**. Asegúrate de usar Python 3.11.9 (`runtime.txt` / `.python-version`).
- **Render**: crea un **Background Worker** con build `pip install -r requirements.txt`, start `python bot.py` y define `PYTHON_VERSION=3.11.9` junto con las demás variables.
- **VPS**: clona el repositorio, crea un entorno virtual con Python 3.11.9, instala `requirements.txt`, exporta las variables (o cárgalas desde un archivo de entorno) y ejecuta el proceso con systemd, supervisor o tmux.

## Prueba manual

1. Configura las variables de entorno y arranca el bot; en los logs debe aparecer el usuario con el que se conectó (`Bot conectado como ...`).
2. En el canal configurado envía `?hello` y comprueba que responde.
3. Envía `?server_start`; el bot avisa del inicio y, cuando el servidor responde, indica la dirección para conectarse. Si no llega a estar en línea, avisa tras el timeout.
4. Envía `?server_stop` y comprueba que el servidor se detiene.
