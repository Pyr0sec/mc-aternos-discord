# Diseño: simplificar el registro de comandos de Discord

## Intención

Facilitar agregar y quitar comandos sin mantener una cadena de comparaciones
manuales en `on_message`.

## Objetivos y límites

- Declarar `?hello`, `?server_start` y `?server_stop` mediante
  `discord.ext.commands`.
- Conservar el prefijo `?`, los nombres, las respuestas, el canal configurado
  y la exclusión de mensajes de bots y mensajes directos.
- No cambiar la lógica de Aternos, credenciales ni configuración externa.
- No introducir dependencias: `discord.py` ya está instalado.
- Evitar que mensajes ajenos a un comando válido provoquen operaciones.

## Enfoques considerados

- **Registro explícito en el bot**: cambio menor y mantiene `discord.Client`,
  pero conserva despacho manual.
- **`discord.ext.commands` (elegido)**: declara cada comando como función y
  delega el despacho al framework existente; requiere adaptar el cliente,
  los filtros del canal y las pruebas, pero simplifica agregar/quitar comandos.

## Diseño acordado

Usar `commands.Bot` con prefijo `?` y registrar los tres comandos actuales
como funciones decoradas. Mantener el filtro de canal y el comportamiento
actual para autores bot, mensajes directos y texto que no sea un comando
exacto; conservar la lógica actual de inicio, parada, bloqueo de operaciones
y mensajes de respuesta. Actualizar las pruebas y la documentación si cambia
la forma de probar o explicar el despacho.

## Pendiente para implementación

El implementador decidirá cómo expresar el filtro común del canal y los
mensajes exactos con las comprobaciones del framework, manteniendo el
comportamiento descrito y sin cambios visibles para quienes usan el bot.
