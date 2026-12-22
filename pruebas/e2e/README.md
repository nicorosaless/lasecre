# pruebas/e2e: la pasada de punta a punta y la demo para el simulador

Dos usos de la misma imagen Docker (`naru-e2e:latest`): Ubuntu 24.04 con Hermes
fijado, este worktree y un modelo, Composio, Tailscale y `systemctl` falsos. No
lleva la capa de instancia del autor (`config/instancia`), igual que el árbol
público que instala `pruebas/limpia/escaner.sh`.

| Fichero | Qué hace |
|---|---|
| `correr.sh` | Pasada e2e sin red: `secre setup …`, `secre doctor` y `cliente_app.py` (chat, aprobación con deshacer y secreto). Sale con 0 si todo está en verde. |
| `demo.sh` | Una instancia de prueba que se queda en marcha para la app iOS en el simulador. |
| `falso_modelo.py` | Modelo OpenAI-compatible con streaming. Las respuestas, en su docstring. |
| `precargar_historial.py` | Mete un historial de chat largo en `chat.sqlite3` para probar el scroll. |
| `demo-dentro.sh` | Lo que `demo.sh codigo` y `demo.sh historial` ejecutan dentro del contenedor. |

## La pasada

```
pruebas/e2e/correr.sh
```

Tarda unos 2 minutos con la imagen en caché. Construye la imagen, corre la
pasada con `--network none` y borra el contenedor.

## La demo para el simulador

### Arrancarla

```
NARU_DEMO_DUENO=<login de Tailscale del dueño> NARU_DEMO_HISTORIAL=400 pruebas/e2e/demo.sh
```

- `NARU_DEMO_DUENO` es el login de Tailscale de quien empareja (el del Mac del
  simulador; `tailscale status --json` → `User`). El enlace solo atiende
  peticiones que lleguen por `tailscale serve` con ese login; con otro, 403.
- `NARU_DEMO_HISTORIAL` (opcional) precarga ese número de mensajes al arrancar.
- `NARU_DEMO_URL` (opcional) es la URL de la oferta. Por defecto,
  `https://<DNS de esta máquina en el tailnet>:18649`.
- `NARU_DEMO_PUERTO` (opcional) es el puerto del host. Por defecto, 18649.

El script termina con `salud: 200`, un enlace `secre://emparejar?…`, un código
corto `XXXX-XXXX` y un QR. El contenedor (`naru-e2e-demo`, 4 GB y 4 CPU como
máximo) se queda en marcha hasta `pruebas/e2e/demo.sh parar`.

### Publicarla en el tailnet

`demo.sh` solo abre `127.0.0.1:18649` en el host. Para que llegue el
simulador:

```
tailscale serve --bg --https=18649 http://127.0.0.1:18649
curl -s -o /dev/null -w '%{http_code}\n' https://<DNS de la máquina>:18649/salud   # 200
```

La publicación sobrevive a `demo.sh parar` y a otro arranque; `demo.sh` la deja
pasar al comprobar si el puerto está libre. Para quitarla:
`tailscale serve --https=18649 off`.

### Emparejar el simulador

Cada oferta vale **10 minutos y un solo uso**. Para pedir otra:

```
pruebas/e2e/demo.sh codigo ["nombre del dispositivo"]
```

En el Mac, con el simulador abierto y la app La secre instalada, hay tres
maneras:

1. Abrir el enlace en el simulador:
   `xcrun simctl openurl booted 'secre://emparejar?u=…&c=…'`
   (las comillas simples hacen falta por el `&`).
2. Pegar el enlace en la pantalla «Emparejar» de la app.
3. Escribir la dirección (`https://<DNS>:18649`) y el código corto en esa misma
   pantalla.

El Mac tiene que estar en el tailnet con el login de `NARU_DEMO_DUENO`. El
simulador usa la red del Mac.

### Qué contesta el modelo falso

Va en streaming, con un trozo cada 30–50 ms:

| Escribes | Respuesta |
|---|---|
| cualquier cosa | Va rotando corta → media → larga según cuántos mensajes lleve la conversación. |
| «medio» / «media» | Dos párrafos, unos 2 s. |
| «largo» / «larga» | Siete párrafos con Markdown (título, lista, negrita y código), unos 6 s. |
| «muy largo» / «enorme» | Catorce párrafos, unos 11 s. |
| «lento» / «lenta» | Como «largo», con 2 s de espera y a unos 60 caracteres por segundo (unos 25 s). Sirve para mandar mensajes mientras contesta. |
| «¿Qué tengo hoy?» | Usa la herramienta del calendario: «Dentista, Cena con Ana». |
| «crea un evento mañana a las 10» | Tarjeta de aprobación irreversible, con 10 s para deshacer. |
| «guarda la contraseña de la biblioteca» | Pide un secreto con la cajita. |

Un mensaje que mandas mientras contesta queda en cola y se responde al acabar
la respuesta en curso.

### Historial largo

```
pruebas/e2e/demo.sh historial --mensajes 400 [--dias 20]
pruebas/e2e/demo.sh historial --borrar
```

Escribe turnos de pregunta y respuesta de longitudes variadas (una línea, un
párrafo, varios con Markdown), repartidos en los últimos días y terminando hace
5 minutos. Es idempotente: con el mismo número no duplica nada. Las filas van al
final del diario (`seq` más alto), así que precárgalo antes de chatear o arranca
con `NARU_DEMO_HISTORIAL`. La app los ve al volver a abrir el chat o al
reconectar.

### Si algo falla

```
pruebas/e2e/demo.sh logs            # cola de los logs del gateway, el enlace, el modelo y Composio
docker logs naru-e2e-demo           # el arranque: setup, doctor y oferta
```
