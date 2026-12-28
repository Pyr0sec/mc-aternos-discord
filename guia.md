# Guía de inicio

## 1. Crear el bot en Discord

1. Entra al [Discord Developer Portal](https://discord.com/developers/applications) → **New Application**.
2. En **Bot**, copia el token (será `DISCORD_TOKEN`) y activa **Message Content Intent** en *Privileged Gateway Intents*.
3. En **OAuth2 → URL Generator**, marca el scope `bot` y los permisos:
   - View Channels
   - Read Message History
   - Send Messages
4. Abre la URL generada e invita el bot a tu servidor.
5. Crea un canal de texto llamado **`bot-cmnds`** (o luego cambia `CHANNEL_NAME`).

## 2. Preparar el entorno

Necesitas **Python 3.11** (no 3.12+, por `lxml 4.9.2` y `Js2Py 0.74`):

```bash
cd /home/mteo/Documentos/01-proyectos_personales/Py/Discord
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

> En esta máquina no hay `python3.11` en el PATH; puedes instalar Python 3.11 o usar el que se descargó para pruebas en `/tmp/opencode/python311/bin/python3` (es temporal, fuera del repo).

## 3. Configurar credenciales

```bash
cp .env.example .env
chmod 600 .env
```

Edita `.env` con:

```dotenv
DISCORD_TOKEN=tu-token
ATERNOS_USERNAME=tu-usuario-aternos
ATERNOS_PASSWORD=tu-contrasena
ATERNOS_SERVER_NAME=mi-servidor.aternos.me
```

`ATERNOS_SERVER_NAME` es el **dominio** del servidor (el que aparece en el panel de Aternos), no el nombre visible. Las opcionales ya tienen sus valores por defecto.

> Si la contraseña tiene espacios, `#` o `$`, entrecomíllala en `.env` para que `source` no la interprete mal.

## 4. Arrancar

El bot no lee `.env` por sí solo, así que expórtalo antes de ejecutarlo:

```bash
set -a
source .env
set +a
python bot.py
```

Deberías ver en los logs algo como `Bot conectado como ...`.

## 5. Probarlo en Discord

En el canal `#bot-cmnds`:

1. `?hello` → debe responder `Hello <tu-usuario>!`
2. `?server_start` → inicia el servidor y avisa cuando responde o si vence el timeout (Aternos puede tardar varios minutos en cola).
3. `?server_stop` → detiene el servidor.

Solo responde en ese canal y a una operación de arranque/parada a la vez; si mandas otro comando mientras hay una en curso, avisa de que ya hay una operación en curso.

# Servicios recomendados para hostear

- Bot-Hosting.net
- Wispbyte
