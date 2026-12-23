<div align="center">

<picture><source media="(prefers-color-scheme: dark)" srcset="movil/assets/readme/bienvenida-oscuro.svg"><img src="movil/assets/readme/bienvenida-claro.svg" width="220" alt="La secre saluda con la mano"></picture>

# La secre

Una asistente personal que vive en tu ordenador, no en la nube.

</div>

Lee tu correo y tu calendario, te avisa de lo que importa y hace recados por
ti. Le hablas desde una app en el iPhone.

Nada sale sin tu permiso: antes de enviar, entregar, borrar o pagar algo, te
pide aprobación en el iPhone. Cada fecha que te da lleva su fuente.

| <picture><source media="(prefers-color-scheme: dark)" srcset="movil/assets/readme/buscando-oscuro.svg"><img src="movil/assets/readme/buscando-claro.svg" width="150" alt="La secre busca con una lupa"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="movil/assets/readme/conduce-oscuro.svg"><img src="movil/assets/readme/conduce-claro.svg" width="150" alt="La secre trabaja con cascos y un portátil"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="movil/assets/readme/esperando-oscuro.svg"><img src="movil/assets/readme/esperando-claro.svg" width="150" alt="La secre te enseña un papel para que lo firmes"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="movil/assets/readme/hecho-oscuro.svg"><img src="movil/assets/readme/hecho-claro.svg" width="150" alt="La secre levanta los brazos"></picture> |
|:---:|:---:|:---:|:---:|
| **Busca**<br>En tu correo, tu calendario y la web | **Trabaja**<br>Hace el recado en tu ordenador | **Te espera**<br>Te enseña lo que va a enviar y no sigue sin tu sí | **Hecho**<br>Te dice qué ha hecho |

Está hecha sobre [Hermes Agent](https://github.com/NousResearch/hermes-agent).

## Qué necesitas

- Un ordenador con Linux y systemd (Ubuntu, Debian, Fedora, Arch u Omarchy) que
  esté siempre encendido. Vale un VPS, y puedes entrar como `root`. También
  funciona en un Mac. Si es un portátil, cerrado o suspendido no contesta.
- Un iPhone con dos apps: [Tailscale](https://apps.apple.com/app/tailscale/id1470499037)
  y La secre, desde [TestFlight](https://testflight.apple.com/join/sJ5nQHCr).
  Tailscale conecta el iPhone con tu servidor sin abrirlo a internet. Entra con
  una cuenta personal: con la de la uni compartirías red con toda su gente.
- Con qué piensa: tu cuenta de ChatGPT, una API key (Claude, Gemini u
  OpenRouter) o un modelo local. La suscripción de Claude no sirve: Anthropic
  no permite usarla en otras apps.
- Para que lea tu correo y tu calendario, una cuenta tuya en
  [Composio](https://composio.dev). Es gratis para este uso. Al crear la
  clave, marca «Write All»: sin eso solo deja leer y no podrás conectar nada.

## Instalarla

1. En ese ordenador, ejecuta:

   ```
   curl -fsSL https://raw.githubusercontent.com/nicorosaless/lasecre/main/scripts/instalar.sh | bash
   ```

2. Escanea con el iPhone el QR de Tailscale y entra con tu cuenta. Usa la misma
   en la app de Tailscale. Si te da otro enlace para activar HTTPS, acéptalo.
3. Pega tu API key de Composio, o pulsa Intro y ponla luego en la app.
4. Abre La secre, toca «Escanear el QR» y apunta al último QR de la terminal.
   Vale 10 minutos; `secre emparejar` te da otro.
5. En la app, elige con qué piensa y conecta Google, el Racó o Atenea. Google pregunta dos
   veces: una por el correo y otra por el calendario.

Al acabar, la secre se presenta en el chat. En unos minutos te cuenta qué plazos
y qué correos ha encontrado. Después te manda un resumen a las 8:00 y te avisa
24 horas antes de cada plazo.

Si algo no va, `secre doctor` dice qué falla y cómo se arregla.

Tailscale pide volver a entrar cada 180 días. Para que tu servidor no se
desconecte entonces, en la [lista de máquinas](https://login.tailscale.com/admin/machines)
abre el menú «…» de la suya y elige «Disable key expiry».

### Con tu agente

Si usas un agente de código en el ordenador (Claude Code, Codex, Cursor…),
pégale esto y él hace la instalación contigo:

```
Instala La secre (https://github.com/nicorosaless/lasecre) en este ordenador.
Es una asistente personal que corre aquí como servicios de mi usuario; yo le
hablo desde la app La secre del iPhone, por Tailscale.

1. Comprueba que esto es Linux con systemd de usuario o macOS, y que hay git,
   curl y tar. En un Mac, mira si la app de Tailscale está instalada y con
   sesión; si no, para y dime que la instale de
   https://tailscale.com/download/mac y entre con mi cuenta.
2. Lee el instalador antes de ejecutarlo y cuéntame en tres líneas qué va a
   hacer: https://raw.githubusercontent.com/nicorosaless/lasecre/main/scripts/instalar.sh
3. Pregúntame si tengo el fichero AuthKey_XXXXXXXXXX.p8 que venía con la
   invitación. Si lo tengo, pídeme solo su ruta (nunca su contenido) y pásala
   como LASECRE_APNS_P8. Ejecuta:
   curl -fsSL https://raw.githubusercontent.com/nicorosaless/lasecre/main/scripts/instalar.sh | LASECRE_APNS_P8=<ruta> bash
   (sin la variable si no tengo el fichero).
4. En Linux, el instalador pide sudo para instalar Tailscale y para activar
   «linger». No uses sudo por tu cuenta. Sin terminal, el instalador no lo
   pide: imprime la orden (`sudo loginctl enable-linger <usuario>`) y sigue.
   Si ves ese aviso o falla por sudo, dame la orden exacta para que la lance
   yo en mi terminal y luego vuelve a ejecutar el instalador (se puede repetir
   sin riesgo).
5. Si Tailscale pide iniciar sesión, enséñame el enlace y espera a que te diga
   que he entrado. Si el comando no termina, no lo repitas en bucle: dime qué
   ves y espera.
6. Al acabar, ejecuta `~/.local/bin/secre doctor` (o `~/.local/bin/lasecre
   doctor`, si el instalador avisó de que se llama así). Imprime JSON:
   resúmemelo en una lista corta, no me lo pegues. Es normal que salgan en
   rojo «modelo», «composio», «gmail», «googlecalendar» y «dispositivos»: eso
   lo hago yo en la app. No lo arregles tú ni me pidas esas claves. Explícame
   solo lo que salga mal en «servicios», «salud», «permisos», «tailscale»,
   «serve» y «apns», y arregla lo que no necesite sudo y no salga de
   ~/.local/share/lasecre, ~/.hermes/profiles/lasecre y ~/.config/lasecre.
7. Dime que ejecute yo `secre emparejar` en mi terminal y que escanee el QR con
   la app La secre. No lo ejecutes tú: el código vale 10 minutos y da acceso a
   mi secre. Con eso has terminado.

No me pidas claves de API ni contraseñas en el chat y no las escribas en
ningún fichero. No abras puertos a internet ni toques el cortafuegos: todo va
por Tailscale. No cambies el código de la secre para que algo funcione;
cuéntame el error.
```

Puedes volver a lanzar el instalador cuando quieras: lo que ya está bien no lo
toca.

### En un Mac

- Si falta git, el instalador te pide las herramientas de línea de órdenes de
  Xcode (`xcode-select --install`). El instalador no usa Homebrew ni `sudo`.
- La secre corre como servicios de tu usuario (en `~/Library/LaunchAgents`),
  así que funciona mientras tu sesión está iniciada. Activa el inicio de sesión
  automático y, en Ajustes del Sistema › Energía, evita que el Mac entre en
  reposo.
- Sus registros están en `~/Library/Logs/lasecre/`.

## Ponle color

<img src="movil/assets/readme/colores.svg" width="560" alt="La secre en ocho colores">

En la app, Apariencia tiene 16 colores para ella y un selector libre. Si la
tocas te dice en qué está, y si la tocas demasiado se queja.

## Qué hay en este repo

- `lasecre/`: la secre.
- `plugin/lasecre/`: cómo se engancha a Hermes Agent.
- `modulos/`: conexiones opcionales.
- `movil/`: la app del iPhone.
- `scripts/instalar.sh`: el instalador.

## Licencia

AGPL-3.0. Puedes usarla, cambiarla y compartirla. Si ofreces una versión
cambiada a otras personas, también por red, tienes que darles su código.
El texto completo está en [`LICENSE`](LICENSE).
