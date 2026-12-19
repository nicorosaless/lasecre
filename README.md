# La secre

La secre es una asistente personal que vive en tu ordenador, no en la nube.
Lee tu correo y tu calendario, te avisa de lo que importa y hace recados por
ti. Le hablas desde una app en el iPhone.

Nada sale sin tu permiso: antes de enviar, entregar, borrar o pagar algo, te
pide aprobación en el iPhone. Cada fecha que te da lleva su fuente.

Está hecha sobre [Hermes Agent](https://github.com/NousResearch/hermes-agent).

## Qué necesitas

- Un ordenador con Linux (con systemd) o macOS que esté siempre encendido. Ahí vive la secre.
- [Tailscale](https://tailscale.com), para que el iPhone llegue al ordenador
  sin abrirlo a internet. En Linux, el instalador lo pone si falta. En un Mac,
  instala antes [la app de Tailscale](https://tailscale.com/download/mac) y
  entra con tu cuenta.
- Un iPhone con la app La secre: instálala desde
  [TestFlight](https://testflight.apple.com/join/sJ5nQHCr).
- El modelo: tu cuenta de ChatGPT, o una clave de API de un proveedor
  (Anthropic, Gemini, OpenRouter, OpenAI, DeepSeek…).
- Para el correo y el calendario, una cuenta propia en
  [Composio](https://platform.composio.dev) y su clave de API. La secre se
  conecta a Gmail y a Google Calendar a través de tu proyecto de Composio; sin
  esa clave, todo lo demás funciona, pero no lee tu correo ni tu agenda.

## Instalarla

En el ordenador, ejecuta:

```
curl -fsSL https://raw.githubusercontent.com/nicorosaless/lasecre/main/scripts/instalar.sh | bash
```

1. Si Tailscale no tiene sesión, el instalador te da un enlace para entrar.
2. Al acabar, imprime la dirección de la web de bienvenida
   (`https://<tu-ordenador>.<tu-tailnet>.ts.net:8469`) y un QR con ella.
   Ábrela desde el iPhone o desde el ordenador, con Tailscale encendido.
3. En la web eliges el modelo. Con ChatGPT te da un código para entrar con tu
   cuenta. Con una clave de API, la web la comprueba y te sugiere los modelos
   que da ese proveedor.
4. Pega la clave de Composio y conecta Gmail y Calendar.
5. Al final, la web enseña otro QR y un código corto. Escanea el QR con la
   cámara del iPhone (o escribe el código en la app) y quedáis emparejados.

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
   lo hago yo en la web de bienvenida. No lo arregles tú ni me pidas esas
   claves. Explícame solo lo que salga mal en «servicios», «salud»,
   «permisos», «tailscale», «serve» y «apns», y arregla lo que no necesite
   sudo y no salga de ~/.local/share/lasecre, ~/.hermes/profiles/lasecre y
   ~/.config/lasecre.
7. Dame la URL de la web de bienvenida que imprime el instalador. Ahí elijo
   el modelo, pongo mis claves y emparejo el iPhone. Cuando me la des, has
   terminado: no sigas con `secre setup …`.

No me pidas claves de API ni contraseñas en el chat y no las escribas en
ningún fichero. No abras puertos a internet ni toques el cortafuegos: todo va
por Tailscale. No cambies el código de la secre para que algo funcione;
cuéntame el error.
```

Puedes volver a lanzar el instalador cuando quieras; lo que ya está bien no lo
toca. Para cambiar de modelo o de clave más tarde, vuelve a abrir la web de
bienvenida: el paso del modelo tiene «Cambiar de modelo o de clave».

Después, `secre doctor` te dice si todo está en orden.

### En un Mac

- Si falta git, el instalador te pide las herramientas de línea de órdenes de
  Xcode (`xcode-select --install`). El instalador no usa Homebrew ni `sudo`.
- La secre corre como servicios de tu usuario (en `~/Library/LaunchAgents`),
  así que funciona mientras tu sesión está iniciada. Activa el inicio de sesión
  automático y, en Ajustes del Sistema › Energía, evita que el Mac entre en
  reposo.
- Sus registros están en `~/Library/Logs/lasecre/`.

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
