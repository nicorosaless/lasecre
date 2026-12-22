# La secre · app móvil

Reproduce en Expo el prototipo aprobado
[`docs/app-secre/prototipos/propuestas-ui-v7.html`](../docs/app-secre/prototipos/propuestas-ui-v7.html)
con los datos de prueba del miércoles 9 de diciembre de 2026 a las 18:47. El modo real se empareja con la secre por Tailscale.

- Expo SDK 58, React Native 0.88 y React 19.3. Se usa la SDK 58 y no la 57 de T3 Code porque el
  Expo Go de la App Store solo abre proyectos de la SDK actual, que es la 58.
- TypeScript estricto. Comprobación: `pnpm tsc --noEmit`.
- En Expo Go se puede probar la interfaz. Push, compartir, llamadas, dictado local y volver a la app tras dar un permiso requieren el módulo nativo de iOS. La build nativa para TestFlight sale
  de `app.config.ts` (ver «TestFlight»).

## Arrancar Metro

Metro escucha solo en `127.0.0.1` y se publica en la tailnet con `tailscale serve`:

```sh
cd movil
pnpm install
systemd-run --user --unit=naru-metro --collect -p MemoryMax=4G \
  --working-directory="$PWD" -E PATH="$PATH" -E HOME="$HOME" \
  -E REACT_NATIVE_PACKAGER_HOSTNAME="$(tailscale ip -4)" -E EXPO_NO_TELEMETRY=1 \
  "$(command -v pnpm)" exec expo start --localhost --port 8085 --max-workers 4
tailscale serve --bg --tcp 8085 tcp://127.0.0.1:8085
```

Para pararlo:

```sh
systemctl --user stop naru-metro
tailscale serve --tcp=8085 off
```

## Abrirla en el iPhone

1. Instala Expo Go desde la App Store y conecta el iPhone a Tailscale.
2. Abre `exp://<IP de Tailscale del ordenador>:8085` (`tailscale ip -4`) en Safari o en la Cámara y elige «Abrir en Expo Go».

La app sigue el modo claro u oscuro del iPhone. El fondo y el acento se guardan en el dispositivo.

## TestFlight

La secre (`com.nicorosales.naru`, app 6845054142) requiere un iPhone con iOS 18 o posterior.
Incluye notificaciones cifradas, la extensión de compartir y widgets. La app y las
extensiones de notificaciones y compartir usan un grupo de llavero propio.
El Mac compila sin firmar. Ubuntu firma con `rcodesign` y sube con App Store Connect CLI.

```sh
movil/scripts/publicar.sh                 # compila, firma, sube y la da al grupo «La persona»
movil/scripts/publicar.sh --solo-firmar   # sin subir: deja movil/build/Naru-<build>.ipa
python3 movil/scripts/testflight.py estado <build>   # estado en App Store Connect
```

Scripts de `scripts/`:

- `publicar.sh` hace todo el recorrido. El número de build es la fecha y la hora UTC
  (`AAAAMMDDhhmm`). Al acabar, bien o mal, borra los temporales de aquí y `~/build/naru` en el Mac. Con `NARU_CONSERVAR_MAC=1` conserva ese directorio
  para otra compilación; `mac-build.sh limpiar` lo borra después.
- `perfil.py` busca para la app y cada extensión un perfil App Store activo que lleve el certificado de
  distribución del equipo (`dist.cer` en `NARU_CERT`). Si no hay ninguno, lo crea por la
  API.
- `mac-build.sh dispositivo <build> <dir>` copia `movil/` al Mac con rsync, sin `node_modules`.
  En `~/build/naru` ejecuta `pnpm install --frozen-lockfile` (pnpm va por `npx`),
  `expo prebuild --clean`, `pod install` y `xcodebuild archive` sin firmar, con `-jobs 4`. Trae
  `Naru-sin-firmar.ipa`. `mac-build.sh simulador <dir>` compila la Release para el simulador y trae
  la `.app` en un zip. Con `IOS_MAC_TURNO` espera el turno del Mac, así no coincide con otros
  carriles.
- `firmar.sh` firma con `rcodesign` usando el `.p12` del equipo y el perfil. Los entitlements son
  los del perfil, con el grupo de llavero concreto y sin `get-task-allow`. Después pasa
  `rcodesign verify` por cada ejecutable de la app, las extensiones y los frameworks. `rcodesign` solo verifica binarios
  Mach-O, no el `.ipa` ni el bundle.
- `testflight.py <build>` espera hasta 45 minutos a que Apple procese la build. Después crea, si no
  existe, el grupo interno «La persona» con acceso a todas las builds, mete en él al titular de la cuenta
  y comprueba que la build está en el grupo. Los grupos internos no pasan revisión.
  `LASECRE_TF_GRUPO` cambia el nombre del grupo interno.
- `testflight.py preparar-revision <nombre> <apellido> <correo> [teléfono]` guarda la
  descripción beta y el contacto de la revisión. Apple exige el teléfono: sin él se reutiliza
  el guardado y, si no hay ninguno, solo guarda la descripción y sale con 4.
- `testflight.py amigos <build> [qué probar]` pone el «qué probar», mete la build en el grupo
  externo «Amigos» (enlace público) y la manda a la revisión beta. Si falta el contacto, la deja
  en el grupo sin mandarla y sale con 4.
- `icono.py` genera `assets/icono.png`: la cara de la secre sobre un fondo crema liso, de 1024 px, en
  RGB y sin texto.

`app.config.ts` toma el número de build de `NARU_BUILD`; si no lo hay, usa la hora actual. También
declara `ITSAppUsesNonExemptEncryption: false`, así que la build no pide la pregunta de cifrado.
Credenciales: `appstore.env` y `appstore/AuthKey_<id>.p8` en `LASECRE_ASC_CONF` (por defecto
`~/.config/lasecre`) y el certificado en `NARU_CERT`. No se imprimen ni entran en el repo.

## Menú oculto de demo

Abre **Apariencia** desde el cajón y mantén pulsado el título «Apariencia». Desde ahí:

- Puedes ir a los estados del selector de la v7: escribiendo, sin conexión, secreto cancelado o
  inválido, compositor largo, editor del correo, finales de aprobación, error de fuente y los
  cuatro vacíos.
- Puedes abrir la actividad, la previa de la llamada, la llamada y la Live Activity.
- Puedes forzar el modo claro u oscuro y cambiar entre Liquid Glass y el material de Muse.
- En «lasecre» están la bienvenida, el escáner, los fallos al emparejar y el onboarding en cada estado.
  Van contra un servidor falso (`src/datos/onboardingDemo.ts`). Una clave de menos de 12 caracteres se rechaza.
- «Reiniciar la demo» devuelve las tres aprobaciones, el secreto y las listas llenas.

En la tarjeta del secreto, un token de menos de 12 caracteres se rechaza. El valor solo vive en el
campo nativo (`secureTextEntry`) y en una referencia local, y se borra al guardar o al cancelar.

## Qué queda fuera de Expo Go

- **Live Activity y Dynamic Island de verdad.** Necesitan un target de WidgetKit. Aquí hay una
  pantalla de vista previa con la pantalla bloqueada y la isla simuladas. Expo Go no deja esconder
  la barra de estado, así que la isla simulada va justo debajo de ella.
- **Llamada.** En Expo Go y en la demo, el estado es simulado (`simularDemo`). En la build nativa la
  llamada es real: `modules/naru/ios/VozNaru.swift` abre la web de la voz (`Contrato.urlVoz`, `:8502`)
  en un WKWebView sin interfaz detrás de la app y manda su estado (fase, micro, nivel y fallos) por
  el evento `voz`. La pantalla (`src/pantallas/Llamada.tsx`) solo pinta ese estado
  (`src/estado/llamada.ts`). `vozContrato.test.ts` comprueba los ids y funciones de la web que usa.
  No hay altavoz: el audio sale por donde lo ponga WebKit. Si sales de la app o bloqueas el iPhone,
  la llamada se corta, así que la pantalla no se apaga sola mientras dura.
- **`react-native-keyboard-controller`.** No está en Expo Go. El compositor sube con el teclado usando
  los eventos de `Keyboard` de React Native.
- **Hápticos.** Se usa `expo-haptics`, que en el simulador no vibra.
- **Uniwind.** Está instalado y configurado (`metro.config.js` y `global.css`), pero las pantallas
  usan estilos con los tokens de `src/tema/tokens.ts`, porque los colores dependen del modo y del
  acento en tiempo de ejecución.

## Estructura

- `src/tema/`: tokens (modo × acento) y contexto de apariencia.
- `src/estado/`: estado de la demo y del chat (aprobaciones con su `hasta`, secreto y mensajes).
- `src/cromo/`: cabecera, pestañas flotantes y cajón.
- `src/pantallas/`: Chat, Bandeja, Plazos, Ideas, Espacios, Conexiones, Avisos, Apariencia, hojas,
  llamada y Live Activity. `Entrada.tsx` lleva lo de antes de emparejar (bienvenida, escáner y código)
  y `onboarding/`, el modelo y las herramientas. Contrato: `docs/lasecre/onboarding-v2.md`.
- `src/ui/`: piezas comunes, iconos de Tabler (trazo 1,75), menú contextual, avisos y fondos.
- `assets/ilustraciones/`: copia de `docs/app-secre/prototipos/ilustraciones/`, sin las versiones `-raw`.
- `capturas/`: capturas del simulador (iPhone 18 Pro, iOS 27) en oscuro y en claro.

## Control de una consulta web

Pide «Abre https://es.wikipedia.org/wiki/Barcelona en el navegador, dame el control y
resume la página que elija cuando te lo devuelva». En la tarjeta de la tarea, abre el
navegador y toca **Tomar el control**. La apertura espera hasta 90 segundos si se lo
pides. El iPhone solicita identificación local. Puedes ampliar con dos dedos, deslizar,
editar el destino HTTPS, volver atrás, avanzar y recargar. Los enlaces a otro dominio
permitido piden confirmación. El historial solo incluye páginas de consulta de esta
toma de control. Los buscadores GET compatibles abren un campo de búsqueda.
La vista se actualiza tras los gestos y cada 1,5 segundos mientras está activa.

La vista previa de la secre es de escritorio. Al tomar el control, **Móvil** adapta
la misma pestaña a una pantalla táctil. **Escritorio** recupera su tamaño original.
Si el sitio elige el diseño al recibir la petición, pulsa **Recargar** tras cambiar.
**Safari** abre la portada en el iPhone con una sesión independiente. No transfiere
cookies, rutas de acceso ni parámetros de la cuenta.

Al llegar a una pantalla privada, la imagen se oculta. Si hay un formulario de
contraseña en el perfil general y falta una cuenta, **Usar Contraseñas del iPhone**
permite elegir una cuenta del Llavero o de otro gestor desde el teclado de iOS,
o escribirla a mano. Solo se copia a pw cuando confirmas el guardado. Comprueba el dominio antes de pulsar
**Guardar en pw**. No se sobrescriben cuentas. **Iniciar sesión con pw**
pide aprobación para la página y el dominio visibles. El permiso dura hasta
90 segundos y sirve una vez. Si el acceso está en un marco, **Abrir ventana**
lo separa de la página que lo contiene. Al volver, algunos sitios requieren
recargar para reconocer la sesión o bloquean las cookies de terceros.
**Devolver** permite que la secre use web_login. Si pw no tiene TOTP, la petición del código aparece en la tarea y en
el chat. **Verificar acceso** vuelve a abrirla. Los códigos van por el canal de un
solo uso y jamás se deben enviar como mensaje.

### Formularios y ventanas

Durante el control, toca un campo para reemplazar su contenido. Se admiten
texto, notas, correo, teléfono, URL, fecha, hora, número, listas de selección
simple, casillas y botones de opción. Cada botón se revisa antes de pulsarlo.
Para enviar, revisa el sitio y el formulario y confirma en el iPhone. Si cambia
un valor o el control, toca de nuevo. Los permisos de edición duran dos minutos
como máximo y sirven una vez. También se pueden editar campos dentro de marcos
incrustados. La secre muestra el dominio del marco que recibe los datos. Si detecta
un acceso privado o no puede comprobar un marco, oculta la imagen.

Toca un campo de archivo y elige un documento de hasta 25 MB en Archivos.
Comprueba el dominio antes de compartir. La web puede leerlo en cuanto se
adjunta y el envío del formulario requiere otra confirmación. El puente
transfiere el contenido en memoria sin crear un adjunto del chat ni aceptar
rutas de la máquina. Solo se elige un archivo por operación. Quedan fuera
los directorios, pagos, CAPTCHA y controles de autenticación del sistema.

**Abrir ventana** muestra el sitio de destino. **Cerrar ventana** recupera
la pestaña original sin recargar el borrador. Se admite una ventana hija a la vez,
incluidos enlaces en pestaña nueva y ventanas web abiertas con JavaScript.
Los diálogos HTML se usan en la página. Los avisos, confirmaciones y preguntas
breves de JavaScript se resuelven desde la secre durante el gesto. Cancelar descarta
el diálogo al volver a actualizar la pantalla.

La X vuelve al chat y conserva la pausa. Al regresar pulsa **Recuperar control**.
Tras 5 minutos sin gestos o 15 minutos en total hay que identificarse de nuevo.
**Devolver** obliga a la secre a releer la pestaña antes del siguiente gesto. Para
interrumpir el trabajo, usa **Detener** en el menú. Devolver no aprueba acciones.


### Ensayo local de acceso y verificación

Desde la raíz, con las dependencias de la app instaladas, ejecuta
`NARU_CHROMIUM=/ruta/a/chrome python3 scripts/probar-naru-web.py`. Usa un perfil
aislado, dos sitios de prueba locales, el cliente TypeScript y una bóveda efímera
cifrada con SOPS y age. Comprueba el acceso automático y, en un portal distinto,
una invitación protegida por un código de un solo uso. El generador de códigos es ficticio. El teclado y el autocompletado
de iOS requieren otra prueba en el iPhone.
