"""Plugin de Hermes: la mitad de la secretaria que vive dentro del gateway.

La otra mitad es el servidor MCP, que corre dentro de `codex app-server` y no
puede ver Telegram. Este plugin hace tres cosas y ninguna más:

1. **Intercepta la entrada.** El hook `pre_gateway_dispatch` corre antes de la
   autorización, de la sesión y del log de `run.py:16282`, así que devolver
   `{"action": "skip"}` deja el mensaje fuera del LLM, de `state.db` y de
   `gateway.log` (notas §5). Una foto sin texto se reescribe con
   `{"action": "rewrite"}`: si no, Hermes le pone «What do you see in this
   image?» y el modelo la describe aunque la persona la mandara para editarla
   (`lasecre/adjuntos.py`).
2. **Vigila y pregunta.** Un hilo arrancado en `register(ctx)` ve las esperas
   nuevas del servidor MCP, le escribe a la persona y registra un *clarify*. El
   clarify es lo que hace que el siguiente mensaje entre por `_handle_message`
   aunque el agente esté ocupado —el agujero B2 de las notas— y por tanto lo
   que hace que el hook llegue a dispararse a mitad de turno.
3. **Comandos**: `/estado`, `/parar` y `/cuotas`. Además envuelve el `/usage`
   de Hermes para que enseñe las cuotas de todas las cuentas (`ampliar_usage`).
4. **Los avisos de cron, repartidos** (plan-secre-bark, 2026-11-24). El hook
   `transform_llm_output` recoge la respuesta final de un cron que entrega en
   Telegram: el buenos días sale corto por Telegram
   (`Repartidor.buenos_dias`) y sus «PLAZO:» van a Bark `agenda`; el correo
   marca línea a línea qué es (`lasecre.productores`) y cada línea es un
   evento a Bark; un recordatorio que la persona pidió es un evento `agenda`, y lo
   demás de los crons, `equnovo` en `baja`. Devuelve `[SILENT]` para que el
   cron no lo entregue otra vez; si el reparto falla, None y el cron entrega
   como siempre.
5. **Los pasos los enseña la secre** (fase E, 2026-12-07): `Narracion` edita
   el «en ello…» del acuse con cada paso (frase con datos, tiempo y fallo) y,
   al acabar, lo deja como cita plegable encima de la respuesta, con la
   línea del modelo (modelo · tiempo · tokens · reintentos). Va por la Bot
   API en HTML (`lasecre/narracion.py`); la burbuja nativa de Hermes va
   apagada (`tool_progress: off`) porque sale en MarkdownV2 y duplicaría.
6. **Un cron que falla no escribe.** El scheduler de Hermes entrega siempre
   los fallos de cron (`cron/scheduler.py`, «Failed jobs always deliver») y no
   tiene opción para callarlos. `contar_fallos` envuelve su resumen: el fallo
   es un evento `ci` (un cron roto, `avisos.anotar_fallo`) y no entrega nada.
7. **Fuera el ruido del gateway** (`callar_ruido`): ni «Operation
   interrupted», ni «◐ Session automatically reset», ni el «sesión
   restablecida» con que el modelo contesta al turno que Hermes inventa tras
   un reinicio (`Reanudaciones`).
8. **Volver a la secre con contexto** (plan-secre-bark, punto 5): «Hablar con
   la secre» en un aviso de Bark abre `https://t.me/<bot>?start=ev_<id>`;
   `al_entrar` reescribe ese `/start ev_<id>` con el evento (resumen,
   detalle, contexto; `eventos.bloque_para_turno`) y la secre contesta
   sabiendo de qué habla. Antes mira cómo está el origen ahora mismo
   (`lasecre.estado_vivo`, tope de 6 s): «Estado comprobado ahora: …», y
   si ya está resuelto, cierra el aviso. Si la persona escribe sin tocar el enlace,
   `EventosHooks` añade al turno una línea con los 3-5 avisos activos más
   recientes (≤ 400 caracteres).
9. **La respuesta al resumen de jobs se apunta** sola en el `feedback.md` de
   agente de ofertas (`lasecre.feedback_trabajo`), y la secre contesta igual.

10. **Lo proactivo suena** (2026-11-18): la entrega de un cron por el adapter
    vivo (`metadata["job_id"]`) se marca `notify`; Telegram está en modo
    `important` y si no, llegaría en silencio. La burbuja de pasos y el
    streaming siguen callados.
11. **Sin 👍/👎** desde el 2026-11-19: la persona no pulsó ninguno. Un botón `sv:`
    de los que ya salieron se contesta y se quita sin anotar nada
    (`botones_viejos_en_callbacks`). `/avisos` enseña los avisos activos más
    recientes (ya no hay tope diario).
12. **Acuse inmediato** (`lasecre.acuse`): «En ello…» en cuanto llega un
    mensaje de la persona; la primera burbuja de pasos lo edita en vez de crear otro
    mensaje, y la respuesta lo sustituye.
13. **Notas de voz dudosas** (`lasecre.transcripcion`): si la transcripción
    parece mala, el turno lleva la orden de repetir lo entendido y confirmar
    antes de actuar.
14. **Ningún envío por terminal sin el sí de la persona** (`lasecre.guarda_envios`,
    2026-11-18): el `pre_tool_call` bloquea un `composio execute` que envía,
    borra o invita desde `terminal`, `process` o `execute_code`, salvo que
    gaste una aprobación concedida en los últimos diez minutos que nombre a
    todos sus destinatarios (o su hilo, o el id de lo que borra). Desde el
    2026-11-30 también `gh` que escribe, `git push` y `curl`/`wget` que
    mandan datos fuera de la caja; y en un turno que ha leído algo de fuera
    (correo, WhatsApp, web, pantalla de cua; un cron, siempre), lanzar o
    escribir a un hilo de T3 y cualquier composio que no lee piden un sí que
    nombre su objetivo (`post_tool_call` marca, `pre_llm_call` limpia).
15. **Capturas de computer use, solo cuando tocan** (`lasecre.progreso`;
    regla de la persona del 2026-12-05: «cuando la tarea lo pida, haya algún
    bloqueo o se necesite la evidencia»). Nada rutinario: ni al empezar ni en
    cada gesto. Tras cada herramienta de `cua` o `web_*`, un atasco (fallos
    seguidos) o un CAPTCHA mandan una captura que suena; antes de la tarjeta
    de una aprobación irreversible sale una callada como evidencia
    (`pre_tool_call`, en el hilo del turno para que llegue antes), y si se
    aprobó algo irreversible por cua, la prueba al acabar. Lo que pide la
    tarea lo manda `web_captura`. Nunca un login, un
    código ni un QR. La web se captura de la pestaña propia por CDP.
16. **Un dato pedido no se queda en el chat** (`lasecre.datos`): el mensaje
    de la persona con un código, un teléfono u otro dato se borra al recogerlo.
17. **Ningún pago ni envío por computer use sin el sí de la persona**
    (`lasecre.guarda_cua`, 2026-11-19): el `post_tool_call` guarda el árbol
    AT-SPI de cada `get_window_state` y el `pre_tool_call` mira qué elemento
    hay detrás de cada clic, tecla o texto de `cua`; pagar, confirmar, enviar
    o borrar se bloquea salvo aprobación reciente, y sin árbol en una página
    de pago, también.
18. **Un solo chat.** Desde el 2026-11-21 no hay temas en el privado (ni
    `/temas`, ni el traslado a 💬 Charla): todo es la misma conversación.
20. **Botones de las tarjetas y respuestas citándolas** (2026-11-21, fase 4):
    `callbacks_de_la_secre` (el envoltorio de `_handle_callback_query` que
    antes solo quitaba los 👍/👎 viejos) atiende los `s:<acción>:<ficha>`
    (`lasecre.botones`): comprueba él mismo que pulsa el dueño, resuelve en
    un hilo aparte (contestar la pregunta de un hilo de T3, con la
    credencial de T3 del perfil), contesta la consulta y edita la tarjeta sin
    botones. Lo demás sigue a Hermes. Si Hermes pierde el símbolo, el parche
    se apaga con un aviso y queda el camino por texto. Si la persona responde
    citando una tarjeta, `al_entrar` la busca en el libro por `message_id` y
    añade al mensaje su contexto (clase, threadId, petición pendiente) con
    `rewrite`: «la segunda» llega a ese hilo.
21. **Aprobaciones con botones** (2026-11-21, fase 5): con
    `aprobar_con_botones` (por defecto, lo que `canal = "bot"`) cada
    solicitud de aprobación sale como tarjeta con la acción exacta, dicha
    en una frase, y los botones con su verbo («Enviar» / «No enviar»; «Sí,
    esta sesión» solo en un comando reversible, `aprobaciones.etiquetas`), al chat donde la persona habla (`lasecre.aprobaciones`). Cada
    botón va ligado al id y a la huella de la solicitud. El clarify se
    registra igual y el «vale» por texto aprueba siempre, también con el
    parche de callbacks apagado (entonces la tarjeta sale sin botones). Al
    resolverse por botón, por texto o al caducar, la tarjeta pierde los
    botones y dice cómo acabó. Si la tarjeta no sale, se avisa con el texto
    de siempre.
22. **Botones de siguiente paso** (2026-11-21, fase 6): si la respuesta de la
    secre acaba en «SIGUIENTE: A | B», el `send` envuelto quita la línea (y
    `send_draft` y `edit_message`, mientras se escribe) y pone hasta tres
    botones al mensaje final con `editMessageReplyMarkup`; si Telegram no
    deja, en un mensaje aparte mínimo. Pulsar uno (`s:siguiente:<ficha>`,
    un solo uso, solo el dueño, solo en su chat privado) mete el texto con
    `adapter.handle_message` como si la persona lo hubiera escrito; la opción
    pulsada se queda con un tick («✓ …») y las demás se van. Con
    `siguientes = false` en `avisos.toml`, la línea se quita y no hay botones.
24. (Los casos parecidos en el turno, `/casos` y `/caso` salieron al
    laboratorio en el paso 3 del plan de reducción; `casos_buscar` sigue.)
25. **Un subagente solo lee** (fase 9, `lasecre.guarda_subagentes`): el
    primer `pre_tool_call` reconoce a un hijo de `delegate_task` (la variable
    de contexto de Hermes o la sesión que anunció `subagent_start`) y bloquea
    todo lo que no esté en `LECTURAS`: ni terminal, ni cua, ni hilos, ni
    escrituras. Fuera de un hijo no hace nada.
26. **Respuestas en ráfaga** (2026-12-04, estilo Instinct): el `send`
    envuelto parte la respuesta final de un turno en el chat privado de la persona
    en 1 a 3 burbujas (`lasecre.rafagas`), con `rafaga_pausa` segundos y
    «escribiendo…» entre ellas. Solo lo que lleva `notify` y no se va a
    editar: ni crons (`job_id`), ni borradores, ni ediciones, ni voz. La
    sesión de Hermes guarda el mensaje entero. La marca `[[burbuja]]`, si el
    modelo la escribe, no se ve nunca. `rafaga = false` en `avisos.toml`: un
    solo mensaje.

Se llama `/parar` y no `/stop` porque `/stop` ya existe en `COMMAND_REGISTRY`
y `register_command` rechaza las colisiones (`plugins.py:584-595`). Con el
agente ocupado, además, un comando de plugin **no** salta la guarda:
`should_bypass_active_session` solo resuelve los built-in
(`commands.py:363-368, 476-496`). Así que a mitad de turno el que funciona es
el `/stop` de Hermes, y el hook lo aprovecha: cuando lo ve pasar corta también
las tareas y las esperas de la secretaria, y deja seguir el `/stop` de verdad
para que interrumpa el turno.
"""

from __future__ import annotations

import asyncio
import inspect
import hashlib
import json
import logging
import os
import pwd
import re
import subprocess
import sys
import threading
import time
import types
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from lasecre.instancia import zona_local

logger = logging.getLogger(__name__)

# Textos de los comandos (/estado, /parar, /avisos): como los diría la persona, sin ids ni claves.
_ESTADO_TAREA = {"esperando": "en cola", "trabajando": "en marcha", "esperando_2fa": "espera un código",
                 "esperando_aprobacion": "espera tu sí", "terminada": "terminada", "fallida": "ha fallado"}
_ESPERA = {"aprobacion": "tu sí", "dosfa": "un código"}


def _cuantos(n: int, palabra: str) -> str:
    """«1 tarea», «2 tareas», «2 códigos», «0 esperas»."""
    return f"{n} {palabra}" if n == 1 else f"{n} {palabra}s"


def _linea_aviso(f) -> str:
    """Un aviso de /avisos: título, repeticiones y si está resuelto (sin el id interno)."""
    veces = f" ({f.veces} veces)" if f.veces > 1 else ""
    return f"{f.titulo}{veces}" + (", resuelto" if f.estado == "resuelto" else "")

_RAIZ_REPO = Path(__file__).resolve().parents[2]


def _asegurar_ruta_del_repo() -> None:
    """El gateway no tiene el paquete `secretaria` en su venv: se añade aquí.

    `Path(__file__).resolve()` atraviesa el symlink de
    `<perfil>/plugins/lasecre`, así que la raíz que sale es la del
    repositorio, no la del perfil.
    """
    raiz = os.environ.get("SECRETARIA_REPO") or str(_RAIZ_REPO)
    if raiz not in sys.path:
        sys.path.insert(0, raiz)


_asegurar_ruta_del_repo()

from lasecre import avisos  # noqa: E402
from lasecre import calculo  # noqa: E402
from lasecre import compartido  # noqa: E402
from lasecre.cache_prompt import instrucciones_al_principio, volatil_al_usuario  # noqa: E402
from lasecre.guarda_aclaraciones import TopeAclaraciones  # noqa: E402
from lasecre import transcripcion  # noqa: E402
from lasecre.acuse import TEXTO as TEXTO_ACUSE, Acuses, Envio  # noqa: E402
from lasecre.adjuntos import texto_de_foto_sin_pie  # noqa: E402
from lasecre.almacen import Almacen, TipoSolicitud  # noqa: E402
from lasecre.auditoria import auditar, resumen_texto  # noqa: E402
from lasecre.buzon import Buzon  # noqa: E402
try:  # privado del autor (sus cuentas de modelos): no sale al repo público
    from lasecre import cuotas  # noqa: E402
except ImportError:  # pragma: no cover - árbol público
    cuotas = None
from lasecre.datos import parece_codigo  # noqa: E402
try:  # privado del autor (sus avisos de jobs): no sale al repo público
    from lasecre import feedback_trabajo  # noqa: E402
except ImportError:  # pragma: no cover - árbol público
    feedback_trabajo = None
from lasecre.guarda_cua import GuardaCua  # noqa: E402
from lasecre.guarda_envios import GuardaEnvios, MarcaContaminacion  # noqa: E402
from lasecre.guarda_subagentes import GuardaSubagentes  # noqa: E402
from lasecre.intercepta import PASA, Interceptor  # noqa: E402
from lasecre import modelo as modelos  # noqa: E402
from lasecre.narracion import Narrador, frase_o_nombre  # noqa: E402
from lasecre.nombre_exacto import Pedidos  # noqa: E402
from lasecre.peticiones import Peticiones  # noqa: E402
from lasecre import progreso as progresos  # noqa: E402
from lasecre.escritorio import Escritorio, ReservaDelTurno  # noqa: E402
from lasecre import entrega_cua  # noqa: E402
from lasecre.rutas import Rutas  # noqa: E402
try:  # privado del autor (la salud de su caja, con sudo): no sale al repo público
    from lasecre.salud import RUTA_TELEGRAM_NOTIFY, corre_subprocess, revisar_unidades  # noqa: E402
except ImportError:  # pragma: no cover - árbol público
    RUTA_TELEGRAM_NOTIFY = corre_subprocess = revisar_unidades = None
from lasecre.servicio import ahora_utc  # noqa: E402
from lasecre.telegram import Telegram, TelegramError, leer_env  # noqa: E402
from lasecre.vigilante import (  # noqa: E402
    Vigilante,
    texto_de_aviso,
    texto_de_fin,
)


class Secretaria:
    """El plugin montado: estado, intercept, vigilante y comandos."""

    def __init__(self, propietario: int, rutas: Rutas | None = None, *,
                 sin_telegram: bool = False) -> None:
        self.rutas = (rutas or _rutas()).preparar()
        # Una instancia nueva sin Telegram: el dueño es la app
        # (`instancia.PROPIETARIO_APP`) y cada solicitud va solo a la app.
        self.sin_telegram = sin_telegram
        self._paso_pendiente = None
        self.almacen = Almacen(self.rutas.db_estado)
        self.interceptor = Interceptor(
            self.almacen, Buzon(self.rutas.buzon), propietario=propietario
        )
        self.vigilante = Vigilante(
            self.interceptor,
            self._avisar,
            cerrar=self._cerrar,
            avisar_fin=self._avisar_fin,
            # Sin «👁 vigilando»: quien lo pide ya ve la confirmación en su
            # terminal, y la persona solo quiere el final (Q24).
            avisar_salud=self._avisar_salud,
        )
        if sin_telegram:
            # La salud de la caja y el fin de una vigilancia de T3 son de la
            # caja de la persona (su bot, su canal): aquí no avisan.
            self.vigilante.avisar_salud = None
            self.vigilante.avisar_fin = None
        self._gateway = None
        self.lanzar = lambda tarea: threading.Thread(
            target=tarea, name="secretaria-temas", daemon=True).start()
        # Instante (monotonic) de la última nota de voz de la persona, para
        # `voz_dudosa`: solo se mira el transcrito de una nota de verdad.
        self._voz_desde: float | None = None
        # Sesiones con un clarify nuestro registrado. Con los temas de Telegram
        # cada tema es una sesión, y la persona puede contestar el código desde otro:
        # hay que cerrar la del aviso, no solo la desde la que contesta.
        self._sesiones_clarify: set[str] = set()
        # El bucle del gateway, para mandar desde el hilo del vigilante: el
        # `send` del adapter es una corrutina y sin esperarla no sale nada.
        self._lazo: asyncio.AbstractEventLoop | None = None
        self._tareas: set = set()
        # Ids de la bandeja de compartir que se están metiendo ahora.
        self._compartidos_en_vuelo: set[str] = set()
        # Fase 4: los botones de las tarjetas (`callbacks_de_la_secre`). El
        # cliente de T3 se crea solo cuando una ficha lo necesita.
        self.botones_activos = False
        self.cliente_t3 = _cliente_t3
        # Fase 5: el canal y los ajustes de los avisos (las tarjetas de
        # aprobación). Una función para poder cambiarlo en las pruebas.
        self.repartidor = lambda: _repartidor(self.rutas.raiz_estado)
        # El chat de la app (Ola 1): el canal (lo pone `register`), los uid
        # de la app ya metidos o en vuelo y cómo se programa la caída a
        # Telegram de una petición que nadie contesta en la app.
        self.app: CanalApp | None = None
        self._chat_vistos: dict[str, None] = {}
        self.programar = _programar

    # --- botones y respuestas a una tarjeta (fase 4) ------------------------------

    async def pulsar(self, consulta, datos: str, adaptador=None) -> None:
        """Una pulsación «s:…» de una tarjeta: dueño, ficha, T3 y la tarjeta editada.

        `adaptador` es el de Telegram que recibió la pulsación: un botón de
        siguiente paso (`s:siguiente:…`) mete con él el texto de la opción en
        la conversación, como si la persona lo hubiera escrito.
        """
        quien = _entero(getattr(getattr(consulta, "from_user", None), "id", None))
        dueno = self.interceptor.propietario
        if not dueno or quien != dueno:
            await _contestar(consulta, "Solo puede contestar el dueño de la secre")
            return
        if _es_boton_de_lanzamiento(datos):
            await self._pulsar_lanzamiento(consulta, datos, quien)
            return
        siguiente = datos.startswith(f"{PREFIJO_BOTON}siguiente:")
        if siguiente and not callable(getattr(adaptador, "handle_message", None)):
            # Sin adapter no se puede meter el texto: la ficha sigue valiendo.
            await _contestar(consulta, "Ahora no puedo con este botón: escríbemelo")
            return
        try:
            resultado = await asyncio.to_thread(self.resolver_boton, datos, quien)
        except Exception:  # noqa: BLE001 — el botón no tumba el gateway
            logger.warning("secretaria: no pude resolver un botón", exc_info=True)
            await _contestar(consulta, "No he podido hacerlo: dímelo por texto")
            return
        await _contestar(consulta, resultado.aviso)
        if resultado.ok and resultado.accion == "siguiente":
            await _marcar_pulsado(consulta, resultado.texto, datos)
            await self._meter_como_del_dueno(adaptador, consulta, resultado, quien)
            return
        if not resultado.ok:
            if getattr(resultado, "quitar", False):
                try:  # la solicitud ya está cerrada: fuera los botones
                    await consulta.edit_message_reply_markup(reply_markup=None)
                except Exception:  # noqa: BLE001
                    logger.debug("secretaria: no pude quitar los botones", exc_info=True)
            return
        if resultado.accion in _APROBACIONES:
            # Resuelta por botón: el clarify también se cierra, o el gateway
            # se tragaría el siguiente mensaje de la persona.
            self._cerrar_clarifies(self.almacen.sesion())
        try:
            if resultado.html:
                await consulta.edit_message_text(text=resultado.html, parse_mode="HTML",
                                                 reply_markup=None)
            else:
                await consulta.edit_message_reply_markup(reply_markup=None)
        except Exception:  # noqa: BLE001 — ya está hecho; al menos fuera los botones
            logger.debug("secretaria: no pude editar la tarjeta", exc_info=True)
            try:
                await consulta.edit_message_reply_markup(reply_markup=None)
            except Exception:  # noqa: BLE001
                pass

    # --- lanzamiento diferido de un hilo (2026-12-07) -------------------------------

    async def _pulsar_lanzamiento(self, consulta, datos: str, quien: int) -> None:
        """«✅ Sí, lanzar» o «❌ No» de la tarjeta que mandó `lanzar_hilo`
        (`Servicio.diferir_lanzamiento`). Decidir lee y escribe SQLite: va en
        un hilo aparte. El lanzamiento confirma que el hilo arranca (tarda):
        va en segundo plano y la pulsación se contesta ya."""
        try:
            decision = await asyncio.to_thread(self.decidir_lanzamiento, datos, quien)
        except Exception:  # noqa: BLE001 — el botón no tumba el gateway
            logger.warning("secretaria: no pude resolver un botón de lanzamiento", exc_info=True)
            await _contestar(consulta, "No he podido: vuelve a pulsar o dímelo por texto")
            return
        await _contestar(consulta, decision.aviso)
        if decision.linea:
            await _editar_texto_plano(consulta, decision.linea)
        elif decision.quitar:
            await _quitar_botones(consulta)
        if decision.fila is not None:
            tarea = asyncio.get_running_loop().create_task(
                self._lanzar_en_fondo(consulta, decision.fila))
            self._tareas.add(tarea)
            tarea.add_done_callback(self._tareas.discard)

    def decidir_lanzamiento(self, datos: str, quien: int) -> "_DecisionLanzamiento":
        """Lo que hace una pulsación. Solo el dueño, solo con la ficha de esa
        tarjeta y su huella; tomar el lanzamiento es un UPDATE que gana uno
        solo, así que un doble clic (o Sí y No a la vez) no lanza dos hilos."""
        from lasecre import botones

        t3 = _t3()
        if t3 is None:
            return _DecisionLanzamiento("Esta secre no tiene T3", quitar=True)
        hilos = t3.hilos
        ahora = ahora_utc()
        dueno = self.interceptor.propietario
        if not dueno or quien != dueno:
            return _DecisionLanzamiento("Solo puede contestar el dueño de la secre")
        fichas = botones.Botones(self.rutas.raiz_estado)
        accion = fichas.leer(datos)
        if accion is None or accion.accion not in hilos.BOTONES_LANZAMIENTO:
            return _DecisionLanzamiento("Este botón ya no sirve", quitar=True)
        ident = accion.datos.get("lanzamiento")
        huella = accion.datos.get("huella")
        if (not isinstance(ident, str) or not isinstance(huella, str) or not huella
                or accion.tarjeta != f"{hilos.PREFIJO_TARJETA_LANZAMIENTO}{ident}"):
            return _DecisionLanzamiento("Este botón no es de esta tarjeta: no lanzo nada",
                                        quitar=True)
        if accion.accion == hilos.BOTON_NO_LANZAR:
            cancelado = self.almacen.cancelar_lanzamiento(ident, quien, ahora)
            fichas.gastar_tarjeta(accion.tarjeta, ahora)
            if cancelado:
                return _DecisionLanzamiento("No lo lanzo",
                                            f"❌ Cancelado a las {_hora_madrid(ahora)}: no se lanza.")
            return _DecisionLanzamiento(_ya_resuelto(self.almacen.lanzamiento(ident)), quitar=True)
        if ahora >= accion.caduca:
            self.almacen.caducar_lanzamientos(ahora)
            fichas.gastar_tarjeta(accion.tarjeta, ahora)
            return _DecisionLanzamiento("Ha caducado: pídemelo otra vez",
                                        "⌛ Caducado: no se ha lanzado.")
        fila, motivo = self.almacen.tomar_lanzamiento(ident, quien, huella, ahora,
                                                      hilos.huella_lanzamiento)
        if fila is None:
            if motivo == "caducado" or motivo == "huella":
                fichas.gastar_tarjeta(accion.tarjeta, ahora)
            linea = {"caducado": "⌛ Caducado: no se ha lanzado.",
                     "huella": "⚠️ Lo guardado no coincide con la tarjeta: no lo lanzo."}.get(motivo, "")
            aviso = {"caducado": "Ha caducado: pídemelo otra vez",
                     "huella": "No coincide con la tarjeta: no lanzo nada",
                     "ajeno": "Solo puede contestar el dueño de la secre",
                     "no_existe": "Ese lanzamiento ya no existe"}.get(
                         motivo, _ya_resuelto(self.almacen.lanzamiento(ident)))
            return _DecisionLanzamiento(aviso, linea, quitar=not linea)
        fichas.gastar_tarjeta(accion.tarjeta, ahora)
        logger.info("secretaria: lanzamiento %s aprobado por botón", ident)
        return _DecisionLanzamiento("Lanzando el hilo…",
                                    f"⏳ Aprobado a las {_hora_madrid(ahora)}: lanzando…", fila=fila)

    def lanzar_tomado(self, fila) -> dict:
        """El hilo, con los argumentos exactos guardados. Con el cliente de T3
        del perfil. No lanza excepciones."""
        from lasecre.servicio import Servicio

        try:
            t3 = _t3()
            if t3 is None:
                raise RuntimeError("esta secre no tiene el módulo t3")
            with Servicio(self.rutas, propietario=self.interceptor.propietario) as servicio:
                servicio.cliente_t3_propio = lambda crudo=False: self.cliente_t3()
                return t3.acciones.lanzar_tomado(servicio, fila)
        except Exception as exc:  # noqa: BLE001 — se le dice a la persona
            logger.warning("secretaria: el lanzamiento %s falló (%s)", fila.id, type(exc).__name__)
            try:
                self.almacen.terminar_lanzamiento(fila.id, False, type(exc).__name__, ahora_utc())
            except Exception:  # noqa: BLE001
                pass
            return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}

    async def _lanzar_en_fondo(self, consulta, fila) -> None:
        resultado = await asyncio.to_thread(self.lanzar_tomado, fila)
        titulo = str(fila.argumentos.get("titulo") or "el hilo")
        if resultado.get("ok"):
            enlace = str(resultado.get("enlace") or "")
            linea = f"✅ Lanzado: «{titulo}»" + (f"\n{enlace}" if enlace else "")
            aviso = f"✅ He lanzado «{titulo}»." + (f"\n{enlace}" if enlace else "")
        else:
            motivo = str(resultado.get("error") or "no arrancó")[:300]
            linea = f"⚠️ No arrancó: {motivo}"
            aviso = f"⚠️ No he podido lanzar «{titulo}»: {motivo}"
        await _editar_texto_plano(consulta, linea)
        try:
            await consulta.message.reply_text(aviso, disable_web_page_preview=True)
        except Exception:  # noqa: BLE001 — la tarjeta ya lo dice
            logger.warning("secretaria: no pude mandar el resultado del lanzamiento")

    async def _meter_como_del_dueno(self, adaptador, consulta, resultado, quien: int) -> None:
        """El texto de un botón de siguiente paso entra como un mensaje del
        dueño en su chat privado (`adapter.handle_message`, API interna de
        Hermes). Solo en el chat privado del dueño, y solo en el de la ficha."""
        chat = str(getattr(resultado, "chat", "") or "")
        mensaje = getattr(consulta, "message", None)
        del_mensaje = str(getattr(mensaje, "chat_id", "") or "")
        if not chat or chat != str(quien) or (del_mensaje and del_mensaje != chat):
            logger.warning("secretaria: un botón de siguiente fuera del chat privado del dueño")
            return
        try:
            from gateway.platforms.base import MessageEvent, MessageType

            usuario = getattr(consulta, "from_user", None)
            nombre = getattr(usuario, "full_name", None) or getattr(usuario, "first_name", None)
            fuente = adaptador.build_source(chat_id=chat, chat_type="dm", user_id=str(quien),
                                            user_name=nombre)
            await adaptador.handle_message(MessageEvent(text=resultado.texto,
                                                        message_type=MessageType.TEXT,
                                                        source=fuente))
        except Exception:  # noqa: BLE001 — se le pide por texto
            logger.warning("secretaria: no pude meter el siguiente paso", exc_info=True)
            try:
                await consulta.message.reply_text("No he podido seguir con ese botón: escríbemelo.")
            except Exception:  # noqa: BLE001
                pass

    def resolver_boton(self, datos: str, quien: int):
        """`botones.Resultado` de una pulsación. Corre fuera del bucle del gateway."""
        from lasecre import aprobaciones, botones

        return botones.Botones(self.rutas.raiz_estado).resolver(
            datos, quien, self.interceptor.propietario, ahora_utc(), _Perezoso(self.cliente_t3),
            aprobar=aprobaciones.Resolutor(self.almacen))

    def contexto_de_tarjeta(self, event, fuente) -> str:
        """Si la persona responde citando una tarjeta, lo que la secre necesita saber
        de ella (clase, hilo de T3, petición pendiente). Vacío si no."""
        respondido = getattr(event, "reply_to_message_id", None)
        if not respondido:
            return ""
        try:
            from lasecre import tarjetas

            fila = tarjetas.Libro(self.rutas.raiz_estado).por_mensaje(
                str(respondido), chat=str(getattr(fuente, "chat_id", "") or ""))
        except Exception:  # noqa: BLE001 — sin libro, solo la cita de Hermes
            logger.debug("secretaria: no pude leer el libro de tarjetas", exc_info=True)
            return ""
        return _bloque_de_tarjeta(fila) if fila is not None else ""

    def vuelta_de_aviso(self, texto: str) -> str:
        """`/start ev_<id>` (el «Hablar con la secre» de un aviso de Bark): el
        mensaje con el evento dentro. Vacío si no es eso."""
        encontrado = _START_EVENTO.match((texto or "").strip())
        if not encontrado:
            return ""
        try:
            from lasecre import eventos

            fila = eventos.Libro(self.rutas.raiz_estado).buscar(encontrado.group(1))
        except Exception:  # noqa: BLE001 — sin libro, el /start sigue como estaba
            logger.warning("secretaria: no pude leer el evento de /start", exc_info=True)
            return ""
        if fila is None:
            return ("Vengo de un aviso que ya no tienes apuntado. Pregúntame de qué "
                    "era si no lo ves claro.")
        return ("Vengo de este aviso: cuéntame qué pasa y qué hago.\n\n"
                + eventos.bloque_para_turno(fila, ahora_utc(), estado=self._estado_ahora(fila)))

    def _estado_ahora(self, fila) -> str:
        """Cómo está ahora el origen del aviso (`lasecre.estado_vivo`,
        plan-avisos-app, fase 0), con un tope de `TOPE_ESTADO_VIVO` segundos.
        Si ya está resuelto (el CI en verde, el correo contestado o
        archivado), lo cierra. Vacío si tarda, falla o no sabe."""
        hecho: dict = {}

        def mirar() -> None:
            try:
                hecho["comprobacion"] = _comprobar_en_vivo(fila)
            except Exception:  # noqa: BLE001 — sin estado, el bloque de siempre
                logger.debug("secretaria: no pude comprobar el aviso", exc_info=True)

        hilo = threading.Thread(target=mirar, name="secre-estado-vivo", daemon=True)
        hilo.start()
        hilo.join(TOPE_ESTADO_VIVO)
        comprobacion = hecho.get("comprobacion")
        if comprobacion is None or not getattr(comprobacion, "linea", ""):
            return ""
        if comprobacion.resuelto and fila.estado != "resuelto":
            try:
                from lasecre import cierre_correo

                cierre_correo.resolver(_repartidor(self.rutas.raiz_estado), fila,
                                       comprobacion.motivo)
            except Exception:  # noqa: BLE001 — la línea vale igual; lo cierra el sondeo
                logger.warning("secretaria: no pude cerrar el aviso resuelto", exc_info=True)
        return comprobacion.linea

    # --- hook -------------------------------------------------------------

    def al_entrar(self, event=None, gateway=None, session_store=None, **_resto):
        """`pre_gateway_dispatch`. Devuelve `skip`, `rewrite` o nada."""
        if gateway is not None:
            self._gateway = gateway
        try:
            self._lazo = asyncio.get_running_loop()
        except RuntimeError:
            pass
        if gateway is not None:
            adaptador = (getattr(gateway, "adapters", None) or {}).get("telegram")
            if adaptador is not None:
                try:
                    callar_ruido_en(adaptador)
                except Exception:  # noqa: BLE001 — sin filtro, el mensaje pasa igual
                    logger.warning("secretaria: no pude poner el filtro de ruido")
        fuente_ = getattr(event, "source", None)
        if compartido.id_del_webhook(str(getattr(fuente_, "user_id", "") or ""),
                                     getattr(event, "raw_message", None)) is not None:
            # Lo compartido desde el iPhone no es un turno suelto del webhook:
            # entra en el chat de la persona como un mensaje suyo.
            self.meter_compartidos(gateway)
            return {"action": "skip", "reason": "compartido desde el iPhone"}
        parada_app = _parada_del_webhook_chat_app(str(getattr(fuente_, "user_id", "") or ""),
                                                  getattr(event, "raw_message", None))
        if parada_app is not None:
            # «Parar» en la app: ni un turno del webhook ni un mensaje del chat.
            if parada_app:
                self.parar_desde_app(gateway, parada_app)
            return {"action": "skip", "reason": "parada desde la app"}
        del_chat_app = _del_webhook_chat_app(str(getattr(fuente_, "user_id", "") or ""),
                                             getattr(event, "raw_message", None))
        if del_chat_app is not None:
            # Lo escrito en la app no es un turno suelto del webhook: entra en
            # la sesión DM de Telegram de la persona como un mensaje suyo.
            self.meter_chat_app(gateway, *del_chat_app)
            return {"action": "skip", "reason": "mensaje del chat de la app"}
        desde_app = getattr(event, CHAT_APP_MARCA, None)
        if gateway is not None and _entero(getattr(fuente_, "user_id", None)) == \
                self.interceptor.propietario:
            # Lo que quedó en cola sin gateway entra cuando la persona escribe.
            self.meter_compartidos(gateway)
        texto = getattr(event, "text", "") or ""
        # Lo compartido desde el iPhone: solo la nota es de la persona. Ni el
        # intercept de 2FA ni el /parar miran el resto (unos dígitos de una URL
        # no pueden acabar como código de un login, revisión del 02-12).
        nota_compartida = getattr(event, COMPARTIDO_NOTA, None)
        try:
            fuente = getattr(event, "source", None)
            remitente = _entero(getattr(fuente, "user_id", None))
            ahora = ahora_utc()
            es_dueno = bool(remitente) and remitente == self.interceptor.propietario
            privado = getattr(fuente, "chat_type", "dm") == "dm"
            if es_dueno and privado:
                vuelta = self.vuelta_de_aviso(texto)
                if vuelta:
                    # Telegram pone el «/start ev_…» en boca de la persona: fuera del
                    # chat, sin pedirle que lo borre si no se puede.
                    chat = str(getattr(fuente, "chat_id", "") or "")
                    mid = str(getattr(event, "message_id", "") or "")
                    if chat and mid:
                        try:
                            self._borrar_mensajes(chat, [mid], "", avisar=False)
                        except Exception:  # noqa: BLE001 — queda el /start, nada más
                            logger.debug("secretaria: no pude borrar el /start", exc_info=True)
                    return {"action": "rewrite", "text": vuelta}
            if es_dueno and privado and desde_app is None and nota_compartida is None \
                    and self.app is not None:
                # La persona escribe por Telegram: lo siguiente le contesta allí.
                self.app.marcar(str(getattr(fuente, "chat_id", "") or ""), "telegram")
            if es_dueno:
                self._anotar_voz(event, privado)
                # Aparte, y solo un log si falla: es una escritura en SQLite, y
                # un "database is locked" aquí tumbaba el intercept entero
                # antes de mirar el mensaje. Anotar dónde escribe la persona es útil,
                # no imprescindible; consumir el código sí lo es. Solo el
                # privado: los 2FA y aprobaciones no deben acabar en el grupo.
                if privado:
                    self._recordar(fuente, gateway, remitente, ahora)
                if nota_compartida is None and _es_parada(texto):
                    if self._paso_pendiente is not None:
                        self._paso_pendiente.cancel()
                    self._parar(ahora)
                    # `allow`: el /stop de Hermes tiene que seguir su camino
                    # para interrumpir el turno. Lo nuestro ya está cortado.
                    return {"action": "allow"}
            veredicto = (PASA if nota_compartida is not None
                         else self.interceptor.procesar(texto, remitente, ahora))
        except Exception as exc:  # noqa: BLE001 — el hook de Hermes falla abierto
            if nota_compartida is None and parece_codigo(texto):
                # No se puede demostrar que no haya ventana abierta, y dejar
                # pasar un código lo mete en el LLM, en state.db y en el log.
                # Se traga el mensaje y se pierde texto; es el lado barato.
                logger.warning("secretaria: el intercept falló con un posible código")
                self._tras_dato(True, None, event, getattr(event, "source", None))
                return {"action": "skip", "reason": f"fallo del intercept: {type(exc).__name__}"}
            logger.warning("secretaria: el intercept falló; se deja pasar")
            return None
        if not veredicto.consumido:
            if es_dueno and privado and not _reenviado(event):
                # De lo compartido solo es de la persona su nota: el texto de la web
                # no puede valer de petición explícita para borrar nada.
                self._anotar_peticion(texto if nota_compartida is None else nota_compartida,
                                      ahora)
            if (es_dueno and privado and desde_app is None and nota_compartida is None
                    and not _reenviado(event) and self._paso(event, gateway, fuente, texto, ahora)):
                return {"action": "skip", "reason": "paso: lectura aprendida"}
            if es_dueno and privado and desde_app is None and not texto.lstrip().startswith("/"):
                self._acusar(gateway, event, fuente)
            # Después del intercept: un código citando el resumen ya se tragó.
            if es_dueno and self._apuntar_feedback_trabajo(event, texto, ahora):
                return _reescribir_foto_sin_pie(event, texto) or {"action": "allow"}
            reescrito = _reescribir_foto_sin_pie(event, texto)
            bloque = self.contexto_de_tarjeta(event, fuente) if es_dueno and privado else ""
            if bloque:
                base = reescrito["text"] if reescrito else texto
                return {"action": "rewrite", "text": f"{base}\n\n{bloque}"}
            return reescrito
        try:
            # Solo se cierra el clarify si la espera se resolvió: ni un dato
            # ambiguo ni un fallo del almacén cierran la ventana.
            if veredicto.solicitud_id and veredicto.razon != "dato ambiguo":
                self._resolver_clarify(veredicto)
            if veredicto.solicitud_id and veredicto.razon.startswith("aprobacion"):
                # El «vale»: la tarjeta pierde los botones (red: en un hilo).
                solicitud_id = veredicto.solicitud_id
                self.lanzar(lambda: self._cerrar_tarjeta(solicitud_id))
            self._tras_dato(veredicto.borrar, veredicto.aviso, event, fuente)
        except Exception:  # noqa: BLE001 — el veredicto ya es skip y no se abre
            logger.warning("secretaria: falló el cierre tras tragar un mensaje", exc_info=True)
        return {"action": "skip", "reason": veredicto.razon}

    def _paso(self, event, gateway, fuente, texto, ahora):
        """El hook corre antes de la autorización de Hermes y en el bucle del gateway."""
        modo = os.environ.get("SECRETARIA_PASO_ROUTER")
        if modo not in ("observar", "activo") or getattr(event, "_paso_omitido", False):
            return False
        try:
            from lasecre import paso_router
            dueno = self.interceptor.propietario
            plataforma = getattr(fuente, "platform", None)
            tipo = getattr(event, "message_type", None)
            if (getattr(plataforma, "value", plataforma) != "telegram"
                    or getattr(tipo, "value", tipo) != "text"
                    or str(getattr(fuente, "chat_id", "")) != str(dueno)
                    or getattr(fuente, "chat_type", None) != "dm"
                    or getattr(fuente, "thread_id", None)
                    or any(getattr(event, k, None) for k in ("media_urls", "media_types",
                           "reply_to_message_id", "reply_to_text", "reply_to_id"))
                    or _clave_de_sesion(fuente, gateway) in (getattr(gateway, "_running_agents", None) or {})
                    or not gateway._is_user_authorized(fuente)
                    or self.almacen.pendientes(ahora)):
                return False
            q = paso_router.analizar(texto)
            if not q:
                return False
            from lasecre.modulo import herramientas_publicadas
            publicadas = herramientas_publicadas(self.rutas.raiz_estado)
            if publicadas is not None and "paso_ejecutar" not in publicadas:
                return False
            aprendida = paso_router.conocida(self.rutas.raiz_estado, dueno, q)
            logger.info("paso modo=%s operacion=%s aprendida=%s", modo, q.operacion, aprendida)
            if modo != "activo" or not aprendida or self._paso_pendiente is not None:
                return False
            adapter = _adaptador_telegram(gateway)
            if not callable(getattr(adapter, "handle_message", None)) or not callable(getattr(adapter, "send", None)):
                return False
            loop = asyncio.get_running_loop()
            event._paso_omitido = True

            async def resolver():
                try:
                    respuesta = await asyncio.to_thread(paso_router.turno, self.rutas, dueno, texto)
                except Exception:  # noqa: BLE001 - nada de la pantalla en el log
                    respuesta = None
                if respuesta is None:
                    # Reencolar una vez sin volver a activar el atajo.
                    await adapter.handle_message(event)
                    return
                envio = await adapter.send(str(dueno), respuesta, reply_to=getattr(event, "message_id", None))
                if not getattr(envio, "success", False):
                    logger.warning("paso: entrega sin confirmar")

            def terminado(tarea):
                self._paso_pendiente = None
                if not tarea.cancelled() and tarea.exception() is not None:
                    logger.warning("paso: error al devolver el resultado")

            self._paso_pendiente = loop.create_task(resolver())
            self._paso_pendiente.add_done_callback(terminado)
            return True
        except Exception:  # noqa: BLE001 - seguir por Hermes
            logger.warning("paso: no se pudo evaluar la ruta")
            return False

    def meter_compartidos(self, gateway) -> int:
        """Lo pendiente de la bandeja de compartir, al chat privado de la persona.

        Los que están en vuelo se apuntan en memoria (los hooks corren en el
        bucle del gateway, uno detrás de otro: no entra dos veces) y se marcan
        entregados solo cuando `handle_message` los aceptó; si falla, siguen
        pendientes y entran con el siguiente mensaje. Devuelve cuántos se
        programaron. Sin bucle o sin adapter no toca la bandeja.
        """
        adaptador = _adaptador_telegram(gateway)
        dueno = self.interceptor.propietario
        if adaptador is None or not dueno or not callable(getattr(adaptador, "handle_message", None)):
            return 0
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return 0
        bandeja = compartido.Bandeja(self.rutas.raiz_estado)
        ahora = ahora_utc()
        metidos = 0
        try:
            for c in bandeja.pendientes(ahora=ahora):
                if c.id in self._compartidos_en_vuelo:
                    continue
                self._compartidos_en_vuelo.add(c.id)
                tarea = loop.create_task(self._meter_y_marcar(adaptador, str(dueno), c, bandeja))
                self._tareas.add(tarea)
                tarea.add_done_callback(self._tareas.discard)
                metidos += 1
        except Exception:  # noqa: BLE001 — la bandeja no tumba el gateway
            logger.warning("secretaria: no pude leer la bandeja de compartir", exc_info=True)
        return metidos

    async def _meter_y_marcar(self, adaptador, chat: str, c, bandeja) -> None:
        try:
            if await _meter_compartido(adaptador, chat, c):
                bandeja.marcar_entregado(c.id, ahora_utc())
        finally:
            self._compartidos_en_vuelo.discard(c.id)

    # --- el chat de la app (Ola 1) ------------------------------------------------

    def al_entrar_sin_dueno(self, event=None, gateway=None, **_resto):
        """`pre_gateway_dispatch` de una instancia sin propietario de Telegram:
        solo el chat de la app (`meter_chat_app`); lo demás pasa sin tocar."""
        fuente_ = getattr(event, "source", None)
        parada_app = _parada_del_webhook_chat_app(str(getattr(fuente_, "user_id", "") or ""),
                                                  getattr(event, "raw_message", None))
        if parada_app is not None:
            if parada_app:
                self.parar_desde_app(gateway, parada_app)
            return {"action": "skip", "reason": "parada desde la app"}
        del_chat_app = _del_webhook_chat_app(str(getattr(fuente_, "user_id", "") or ""),
                                             getattr(event, "raw_message", None))
        if del_chat_app is None:
            return None
        self.meter_chat_app(gateway, *del_chat_app)
        return {"action": "skip", "reason": "mensaje del chat de la app"}

    def _donde_meter_la_app(self, gateway):
        """`(adapter, chat)`: la sesión DM de Telegram de la persona; sin Telegram o
        sin propietario (una instancia nueva), el chat fijo del webhook, con
        los envoltorios de la app puestos en su clase."""
        dueno = self.interceptor.propietario
        adaptador = _adaptador_de(gateway, "telegram")
        if adaptador is not None and dueno and not self.sin_telegram and getattr(adaptador, "_message_handler", True) is not None:
            return adaptador, str(dueno)
        adaptador = _adaptador_de(gateway, "webhook")
        if adaptador is None:
            return None, ""
        _envolver_hacia_app(type(adaptador))
        return adaptador, CHAT_APP_SIN_TELEGRAM

    def meter_chat_app(self, gateway, seq: int, uid: str) -> bool:
        """El mensaje `seq` de `chat.sqlite3`, a la sesión DM de Telegram de
        la persona (o al chat del webhook si no hay Telegram), con `ultimo_canal =
        "app"`. Solo si su `uid` casa y no se metió ya. Se confirma
        (`marcar_entregado`) cuando `handle_message` lo acepta. False si no se
        programó."""
        adaptador, dueno = self._donde_meter_la_app(gateway)
        if adaptador is None or not dueno or not callable(getattr(adaptador, "handle_message", None)):
            return False
        if uid in self._chat_vistos:
            return False
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        from lasecre.chat_app import DiarioChat

        diario = DiarioChat(self.rutas.raiz_estado)
        try:
            filas = diario.desde(seq - 1, limite=1)
        except Exception:  # noqa: BLE001 — el diario no tumba el gateway
            logger.warning("secretaria: no pude leer el chat de la app", exc_info=True)
            return False
        registro = filas[0] if filas else None
        if registro is None or registro["seq"] != seq or registro["uid"] != uid \
                or registro["tipo"] != "entrada":
            logger.warning("secretaria: el webhook chat-app no casa con el diario")
            return False
        self._chat_vistos[uid] = None
        while len(self._chat_vistos) > 500:
            self._chat_vistos.pop(next(iter(self._chat_vistos)))
        tarea = loop.create_task(self._meter_chat_y_marcar(adaptador, str(dueno), registro,
                                                           diario))
        self._tareas.add(tarea)
        tarea.add_done_callback(self._tareas.discard)
        return True

    def parar_desde_app(self, gateway, tarea_id: str = "actual") -> bool:
        """«Parar» en la app: la tarea del navegador queda `parada`, se cortan
        las esperas y aprobaciones de la secre (como `/parar`) y, si hay un
        turno en marcha en la sesión de la persona, entra un `/stop` suyo para que
        Hermes lo interrumpa. Si el gateway ya no conoce la tarea `tarea_id`
        (se reinició), la da por `parada` igual, para que la tarjeta no quede
        viva. False si no se pudo mandar el `/stop`."""
        try:
            parada = _tareas_navegador().parar(tarea_id)
            if parada is None and tarea_id and tarea_id != "actual" and _APP is not None:
                _APP._publicar("tarea", {"id": tarea_id, "estado": "parada"})
                return True  # Una petición tardía nunca interrumpe otro turno.
        except Exception:  # noqa: BLE001 — la parada sigue aunque la app no se entere
            logger.warning("secretaria: no pude marcar la tarea parada", exc_info=True)
        self._parar(ahora_utc())
        adaptador, chat = self._donde_meter_la_app(gateway)
        if adaptador is None or not chat or not callable(getattr(adaptador, "handle_message", None)):
            return False
        try:
            fuente = adaptador.build_source(chat_id=chat, chat_type="dm", user_id=chat)
            if _clave_de_sesion(fuente, gateway) not in (
                    getattr(gateway, "_running_agents", None) or {}):
                return True  # nada en marcha: no hay turno que cortar
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        tarea = loop.create_task(self._meter_parada(adaptador, fuente, chat))
        self._tareas.add(tarea)
        tarea.add_done_callback(self._tareas.discard)
        return True

    async def _meter_parada(self, adaptador, fuente, chat: str) -> None:
        try:
            from gateway.platforms.base import MessageEvent, MessageType

            evento = MessageEvent(text="/stop", message_type=MessageType.TEXT, source=fuente)
            setattr(evento, CHAT_APP_MARCA, 0)
            if self.app is not None:
                self.app.marcar(chat, "app")
            await adaptador.handle_message(evento)
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no pude parar el turno desde la app", exc_info=True)

    async def _meter_chat_y_marcar(self, adaptador, chat: str, registro: dict, diario) -> None:
        uid = registro["uid"]
        if getattr(adaptador, "_message_handler", True) is None:
            self._chat_vistos.pop(uid, None)  # sin handler: con el siguiente intento
            return
        try:
            from gateway.platforms.base import MessageEvent, MessageType

            fuente = adaptador.build_source(chat_id=chat, chat_type="dm", user_id=chat)
            medios = _medios_de_entrada(registro, diario.raiz)
            if medios:
                # Como lo que manda por Telegram: fotos a visión, audio a STT, lo demás
                # como documento con su ruta (`gateway/run.py`, por el tipo de cada uno).
                evento = MessageEvent(text=_texto_de_entrada(registro),
                                      message_type=getattr(MessageType, _tipo_de_medios(medios)),
                                      source=fuente, media_urls=[r for r, _ in medios],
                                      media_types=[t for _, t in medios])
            else:
                evento = MessageEvent(text=_texto_de_entrada(registro),
                                      message_type=MessageType.TEXT, source=fuente)
            setattr(evento, CHAT_APP_MARCA, registro["seq"])
            if self.app is not None:
                self.app.marcar(chat, "app")
            if chat == CHAT_APP_SIN_TELEGRAM:
                self._recordar(fuente, None, self.interceptor.propietario, ahora_utc())
            await adaptador.handle_message(evento)
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no pude meter el mensaje de la app", exc_info=True)
            self._chat_vistos.pop(uid, None)
            return
        try:
            await asyncio.to_thread(diario.marcar_entregado, uid)
        except Exception:  # noqa: BLE001 — ya está dentro; el enlace lo reintenta
            logger.warning("secretaria: no pude confirmar el mensaje de la app")

    def _tras_dato(self, borrar: bool, aviso: str | None, event, fuente) -> None:
        """El mensaje con el dato fuera del chat y, si hace falta, la repregunta.

        Nunca rompe el hook: el dato ya está a salvo en el buzón (o tragado).
        """
        chat = str(getattr(fuente, "chat_id", "") or "")
        tema = str(getattr(fuente, "thread_id", "") or "")
        # Hermes junta mensajes seguidos en el primero (`ids_del_lote`).
        ids = [str(i) for i in (getattr(event, "_secre_ids", None)
                                or [getattr(event, "message_id", None)]) if i]
        if borrar and chat and ids:
            try:
                self._borrar_mensajes(chat, ids, tema)
            except Exception:  # noqa: BLE001
                logger.warning("secretaria: no pude borrar del chat el mensaje con el dato")
        if aviso and chat:
            try:
                self._enviar(chat, aviso, tema=tema)
            except Exception:  # noqa: BLE001
                logger.warning("secretaria: no pude repreguntar el dato")

    NO_BORRADO = ("No he podido borrar tu mensaje con el dato del chat: bórralo tú, "
                  "por favor.")

    def _borrar_mensajes(self, chat: str, ids: list[str], tema: str, *,
                         avisar: bool = True) -> None:
        """`deleteMessage` por el adapter vivo y, si falla, por la Bot API.

        Si aun así queda alguno, se le pide a la persona que lo borre: que el código
        se quede en el chat sin que nadie lo sepa es lo que se quiere evitar.
        Dentro del bucle del gateway va en una tarea (con referencia, para que
        no la recoja el recolector); fuera, en el momento.
        """
        adaptador = _adaptador_telegram(self._gateway)
        try:
            bucle = asyncio.get_running_loop()
        except RuntimeError:
            bucle = None
        if bucle is not None and getattr(adaptador, "delete_message", None) is not None:
            tarea = bucle.create_task(self._borrar_en_bucle(adaptador, chat, ids, tema,
                                                            avisar=avisar))
            self._tareas.add(tarea)
            tarea.add_done_callback(self._tareas.discard)
            return
        fallidos = [m for m in ids if not self._borrar_por_bot(chat, m)]
        if fallidos and avisar:
            self._enviar(chat, self.NO_BORRADO, tema=tema)

    async def _borrar_en_bucle(self, adaptador, chat: str, ids: list[str], tema: str, *,
                               avisar: bool = True) -> None:
        fallidos = []
        for mid in ids:
            try:
                ok = bool(await adaptador.delete_message(chat, mid))
            except Exception:  # noqa: BLE001
                ok = False
            if not ok:
                ok = await asyncio.to_thread(self._borrar_por_bot, chat, mid)
            if not ok:
                fallidos.append(mid)
        if fallidos and avisar:
            logger.warning("secretaria: %d mensajes con un dato siguen en el chat", len(fallidos))
            await asyncio.to_thread(self._enviar, chat, self.NO_BORRADO, tema)

    @staticmethod
    def _borrar_por_bot(chat: str, message_id: str) -> bool:
        bot = _bot_de_estado(chat)
        if bot is None:
            return False
        try:
            bot.borrar_estado(int(message_id))
        except Exception:  # noqa: BLE001
            return False
        return True

    def _despachar(self, resultado) -> bool:
        """Lleva una corrutina del adapter a su bucle. False si no hay bucle.

        Desde el hook (dentro del bucle) se encola; desde otro hilo (el
        vigilante) se espera su resultado.
        """
        if not inspect.iscoroutine(resultado):
            return getattr(resultado, "success", True) is not False
        try:
            actual = asyncio.get_running_loop()
        except RuntimeError:
            actual = None
        if actual is not None:
            actual.create_task(resultado)
            return True
        lazo = self._lazo
        if lazo is None or lazo.is_closed() or not lazo.is_running():
            resultado.close()
            return False
        futuro = asyncio.run_coroutine_threadsafe(resultado, lazo)
        try:
            hecho = futuro.result(timeout=20)
        except Exception:  # noqa: BLE001 — timeout o fallo: que no salga dos veces
            futuro.cancel()
            return False
        return getattr(hecho, "success", True) is not False

    def _anotar_peticion(self, texto: str, ahora) -> None:
        """Lo que la persona dice, para que `peticion_explicita` pueda citarlo."""
        if not texto.strip() or texto.lstrip().startswith("/"):
            return
        try:
            Peticiones(self.rutas.raiz_estado).anotar(texto, ahora)
        except Exception:  # noqa: BLE001 — sin anotar, las herramientas piden el sí
            logger.warning("secretaria: no pude anotar el mensaje de la persona")

    def _anotar_voz(self, event, privado: bool) -> None:
        tipo = getattr(event, "message_type", None)
        tipo = str(getattr(tipo, "value", tipo) or "")
        self._voz_desde = time.monotonic() if privado and tipo in ("voice", "audio") else None

    def voz_dudosa(self, user_message: str = "", platform: str = "",
                   parent_session_id: str = "", **_otros):
        """`pre_llm_call`: una nota de voz que parece mal transcrita pide confirmar."""
        # Solo el turno de la persona consume la marca: un cron que entre en medio no
        # debe apagar el detector (revisión 2026-11-18).
        if platform != "telegram" or parent_session_id:
            return None
        desde, self._voz_desde = self._voz_desde, None
        if desde is None:
            return None
        if time.monotonic() - desde > VOZ_VALIDA_S:
            return None
        # La transcripción no pasa por pre_gateway_dispatch: se anota aquí.
        self._anotar_peticion(transcripcion.transcrito(user_message or "") or "", ahora_utc())
        try:
            contexto = transcripcion.contexto(user_message or "")
        except Exception:  # noqa: BLE001
            return None
        if contexto:
            logger.info("secretaria: nota de voz dudosa; se pide confirmar antes de actuar")
            return {"context": contexto}
        return None

    def _acusar(self, gateway, event, fuente) -> None:
        """«En ello…» al momento, en el mismo tema. Nunca rompe el mensaje."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # fuera del bucle del gateway (tests, CLI): sin acuse
        try:
            adaptador = _adaptador_telegram(gateway)
            if adaptador is None:
                return
            if _clave_de_sesion(fuente, gateway) in (getattr(gateway, "_running_agents", None) or {}):
                return  # ocupada: el mensaje reorienta el turno en marcha
            chat = str(getattr(fuente, "chat_id", "") or "")
            tema = str(getattr(fuente, "thread_id", "") or "")
            if not chat or _ACUSES.abierto(chat, tema):
                return
            metadata = None
            hilo = getattr(gateway, "_thread_metadata_for_source", None)
            ancla = getattr(gateway, "_reply_anchor_for_event", None)
            if callable(hilo):
                metadata = hilo(fuente, ancla(event) if callable(ancla) else None)
            _ACUSES.abrir(chat, tema)
            _LAZO["loop"], _LAZO["adaptador"] = loop, adaptador
            loop.create_task(_mandar_acuse(adaptador, chat, tema, metadata))
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no pude mandar el acuse", exc_info=True)

    def al_acabar_turno(self, platform: str = "", **_otros) -> None:
        """`on_session_end`: un acuse que nadie adoptó ni sustituyó, fuera."""
        if platform != "telegram":
            return
        try:
            chat = _variable_de_sesion("HERMES_SESSION_CHAT_ID")
            tema = _variable_de_sesion("HERMES_SESSION_THREAD_ID")
            if not chat:
                # En un privado de Telegram el chat es el id de la persona.
                chat, tema = str(self.interceptor.propietario), ""
            mensaje = _ACUSES.al_acabar(chat, tema)
            loop, adaptador = _LAZO.get("loop"), _LAZO.get("adaptador")
            if mensaje and loop is not None and adaptador is not None:
                # Con un poco de margen: si la respuesta final aún está saliendo,
                # que el acuse no desaparezca antes de que ella aparezca.
                asyncio.run_coroutine_threadsafe(
                    _borrar_luego(adaptador, chat, mensaje, BORRAR_TRAS_S), loop)
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no pude cerrar el acuse")

    def _apuntar_feedback_trabajo(self, event, texto: str, ahora) -> bool:
        """Si la persona responde al resumen de jobs, lo apunta para el agente de ofertas.

        True si era una respuesta al resumen, se haya podido apuntar o no. La
        secre contesta igual («Apuntado», ver el alma); falla abierto.
        """
        if feedback_trabajo is None:
            return False
        semana = feedback_trabajo.es_respuesta_trabajo(getattr(event, "reply_to_text", None))
        if semana is None or not texto.strip():
            return False
        try:
            feedback_trabajo.apuntar(_ruta_feedback_trabajo(), semana, texto, ahora)
        except Exception:  # noqa: BLE001 — perder un apunte no para el mensaje
            logger.warning("secretaria: no pude apuntar el feedback de jobs de %s", semana)
        return True

    def _recordar(self, fuente, gateway, remitente: int, ahora) -> None:
        try:
            self.interceptor.recordar(
                _clave_de_sesion(fuente, gateway),
                str(getattr(fuente, "chat_id", "") or ""),
                remitente,
                ahora,
            )
        except Exception:  # noqa: BLE001 — ver la nota de `al_entrar`
            logger.warning("secretaria: no se pudo anotar la sesión del propietario")

    # --- comandos ---------------------------------------------------------

    def comando_estado(self, _args: str = "") -> str:
        ahora = ahora_utc()
        lineas = [
            f"• {t.descripcion[:1].upper()}{t.descripcion[1:]} ({_ESTADO_TAREA.get(t.estado.value, t.estado.value.replace('_', ' '))})"
            for t in self.almacen.activas()
        ]
        esperas = [
            f"• {s.asunto[:1].upper()}{s.asunto[1:]} (espero {_ESPERA.get(s.tipo.value, 'tu respuesta')})"
            for s in self.almacen.pendientes(ahora)
        ]
        if not lineas and not esperas:
            return "Ahora mismo no tengo nada entre manos."
        return "\n".join(["Ahora mismo:", *lineas, *esperas])

    def comando_parar(self, _args: str = "") -> str:
        parada = self._parar(ahora_utc())
        partes = [_cuantos(len(parada.tareas), "tarea"), _cuantos(len(parada.solicitudes), "espera")]
        if parada.vigilancias:
            partes.append(_cuantos(len(parada.vigilancias), "vigilancia"))
        if parada.codigos:
            partes.append(_cuantos(parada.codigos, "código") + " sin recoger")
        return "Todo parado: " + ", ".join(partes[:-1]) + " y " + partes[-1] + "."

    def comando_avisos(self, _args: str = "") -> str:
        """/avisos: los avisos activos más recientes (`eventos.sqlite3`)."""
        from lasecre import eventos

        filas = eventos.Libro(self.rutas.raiz_estado).recientes(8)
        if not filas:
            return "No hay avisos activos."
        return "\n".join(["Avisos activos:", *(f"· {_linea_aviso(f)}" for f in filas)])

    def comando_modelo(self, args: str = "") -> str:
        """/modelo [nombre]: ver o cambiar modelo y razonamiento (lasecre.modelo).

        Cambia config.yaml, que el gateway relee en cada turno: vale desde el
        siguiente mensaje. Un /model de Hermes en la conversación manda sobre
        esto hasta que se quite.
        """
        config = Path(os.environ.get("HERMES_HOME", "")) / "config.yaml"
        pedido = args.strip().lower()
        if pedido in modelos.PRESETS:
            eleccion = modelos.cambiar(config, self.rutas.raiz_estado, pedido)
            # Los crons de agente llevan el modelo fijado; si no siguieran a
            # /modelo, Hermes los saltaría por «deriva» del modelo global.
            try:
                fijados = modelos.fijar_crons(config.parent / "cron" / "jobs.json", eleccion,
                                              _editar_cron)
                crons = (f"\nTambién he pasado {_cuantos(len(fijados), 'cron')} a este modelo."
                         if fijados else "")
            except Exception as exc:  # noqa: BLE001 — el cambio de modelo ya está hecho
                logger.warning("secretaria-upc: no pude fijar el modelo en los crons: %s", exc)
                crons = ("\nOjo, no he podido pasar los crons a este modelo. Relanza el instalador.")
            return (f"Hecho. Desde el próximo mensaje trabajo con {modelos.DESCRIPCION[pedido]}.\n"
                    "Si has usado /model en este chat, manda ese. Con /new empiezas de cero."
                    + crons)
        actual = modelos.actual(config.read_text(encoding="utf-8"))
        nombre = modelos.nombre_de(actual) or f"{actual.model} ({actual.effort})"
        lineas = [] if not pedido else [f"no conozco «{pedido}».", ""]
        lineas.append(f"ahora: {nombre}" + (f" — {modelos.DESCRIPCION[nombre]}" if nombre in modelos.DESCRIPCION else ""))
        if restante := _restante_suscripcion(actual):
            lineas.append(restante)
        lineas.append("")
        lineas.extend(f"/modelo {n} — {d}" for n, d in modelos.DESCRIPCION.items() if n != nombre)
        return "\n".join(lineas)

    def comando_sesiones(self, _args: str = "") -> str:
        ahora = ahora_utc()
        informe = auditar(
            ahora,
            corre=corre_subprocess,
            vigilancias=self.almacen.vigilancias_vivas(ahora),
        )
        return resumen_texto(informe, ahora)

    def comando_box(self, _args: str = "") -> str:
        """Salud del acceso bajo demanda; los restarts los hace el vigilante."""
        if revisar_unidades is None:
            return "Esta instancia no revisa la caja."
        informe = revisar_unidades()
        lineas = [f"{u}: {e}" for u, e in informe.estados.items()]
        lineas.extend(informe.acciones)
        return "\n".join(lineas) or "todo activo"

    # --- interno ----------------------------------------------------------

    def _avisar_fin(self, vigilancia, _sesion) -> bool:
        """El «✅ terminó» de una vigilancia que la persona pidió: un evento `t3`."""
        try:
            from lasecre import eventos

            texto = texto_de_fin(vigilancia)
            primera, _, resto = texto.strip().partition("\n")
            _repartidor(self.rutas.raiz_estado).emitir(eventos.Evento.desde_dict({
                "clave": f"vigilancia:{getattr(vigilancia, 'id', '') or primera[:60]}",
                "origen": "vigilancia", "grupo": "t3", "titulo": primera.replace("**", "")[:200],
                "resumen": resto.strip()[:600]}))
        except Exception:  # noqa: BLE001 — la vigilancia ya está cerrada
            logger.warning("secretaria: no salió el aviso de fin de una vigilancia")
            return False
        return True

    def _avisar_salud(self, texto: str, reparada: bool) -> bool:
        """La caja ya no es cosa de la secre (Q24): lo reparado va al canal
        `ubuntuavisos`; lo que no se levanta, a la persona por el bot de la caja, y de
        noche espera (False: el vigilante lo reintenta y a las 8 sale si sigue)."""
        if reparada:
            notificar_caja(texto, canal=True)
            return True
        if avisos.Ajustes.leer().en_silencio(ahora_utc()):
            return False
        from lasecre import apns
        if apns.activo_naru(self.rutas.raiz_estado):
            from lasecre import eventos
            try:
                estado = self.repartidor().emitir(eventos.Evento(
                    clave="salud:" + hashlib.sha256(texto.encode()).hexdigest()[:20],
                    origen="salud", grupo="caja", titulo="Problema en la caja",
                    detalle_md=avisos.sin_codigos(texto), urgencia="alta"))
                if estado in ("enviado", "editado", "telegram", "silenciado", "solo-app"):
                    return True
            except Exception:
                logger.warning("secretaria: no se pudo entregar el aviso de salud en Naru")
        return notificar_caja(texto, canal=False)

    def _parar(self, ahora):
        parada = self.interceptor.parar(ahora)
        self._limpiar_clarifies()
        return parada

    def _avisar(self, solicitud, sesion):
        """Escribe a la persona y registra el clarify. Devuelve su id, o None."""
        if self.sin_telegram or getattr(sesion, "chat_id", None) == CHAT_APP_SIN_TELEGRAM:
            # Solo la app, y sin clarify: aquí no hay intercept que lo
            # consuma y se tragaría el mensaje siguiente del chat de la app.
            if not self._avisar_en_app(solicitud, sesion, texto_de_aviso(solicitud)):
                return None
            return f"secretaria-app-{uuid.uuid4().hex[:12]}"
        if sesion is None and self.app is not None:
            from lasecre import apns
            if apns.activo_naru(self.rutas.raiz_estado) and self._avisar_en_app(solicitud, None, texto_de_aviso(solicitud)):
                return f"secretaria-app-{uuid.uuid4().hex[:12]}"
        if sesion is None:
            logger.info("secretaria: espera sin sesión conocida; no hay a quién avisar")
            return None
        texto = texto_de_aviso(solicitud)
        if not self._avisar_en_app(solicitud, sesion, texto) \
                and not self._avisar_en_telegram(solicitud, sesion, texto):
            return None
        clarify_id = f"secretaria-{uuid.uuid4().hex[:12]}"
        clarify = _clarify()
        if clarify is None:
            # Sin clarify el mensaje del propietario cae al camino busy y el
            # hook no se dispara (B2). Se avisa igual, pero solo funcionará si
            # el agente está ocioso cuando llegue la respuesta.
            logger.warning("secretaria: sin clarify_gateway; el intercept solo vale ocioso")
            return clarify_id
        clarify.register(
            clarify_id,
            sesion.session_key,
            question=texto,
            choices=None,
        )
        self._sesiones_clarify.add(sesion.session_key)
        return clarify_id

    def _avisar_en_telegram(self, solicitud, sesion, texto: str) -> bool:
        con_tarjeta = ((solicitud.tipo is TipoSolicitud.APROBACION
                        and self._avisar_con_tarjeta(solicitud, sesion))
                       or (solicitud.tipo is TipoSolicitud.DOSFA
                           and self._avisar_con_cajita(solicitud, sesion, texto)))
        return bool(con_tarjeta) or self._enviar(sesion.chat_id, texto)

    def _avisar_en_app(self, solicitud, sesion, texto: str) -> bool:
        """Publica la tarjeta y despierta a Naru aunque quede un SSE suspendido.
        Sin Telegram, el diario y la recuperación de cajitas permiten volver
        con la app cerrada. Con respaldo, solo avisamos si sigue pendiente.
        """
        app = self.app
        chat = CHAT_APP_SIN_TELEGRAM if self.sin_telegram \
            else str(getattr(sesion, "chat_id", "") or "")
        from lasecre import apns
        propietario = str(self.interceptor.propietario)
        naru = (solicitud.propietario == self.interceptor.propietario and
                apns.activo_naru(self.rutas.raiz_estado))
        if naru and not chat:
            chat = propietario
        if app is None or not chat or (not self.sin_telegram and app.destino(chat) != "app"
                                       and not (naru and chat == propietario)):
            return False
        ficha = None
        try:
            payload = {"clase": "necesito", "solicitud_id": solicitud.id, "texto": texto}
            if solicitud.tipo is TipoSolicitud.APROBACION and solicitud.accion is not None:
                from lasecre import aprobaciones
                from lasecre.permisos import es_irreversible

                payload.update(clase="aprobacion", texto=aprobaciones.texto_app(solicitud),
                               irreversible=bool(es_irreversible(solicitud.accion)),
                               acciones=["aprobar", "rechazar"])
            secreto = None
            if solicitud.tipo is TipoSolicitud.DOSFA:
                from lasecre import cajita

                cajitas = cajita.Cajitas(cajita.raiz_de(self.rutas.raiz_estado))
                clave_naru = secreto_chat_app()
                ficha, token = cajita.para_solicitud(cajitas, solicitud, ahora_utc(), clave_naru=clave_naru)
                payload["cajita_id"] = ficha.id
                if solicitud.detalle == "chrome":
                    _tareas_navegador().pedir_verificacion(ficha.id, solicitud.asunto)
                secreto = {"cajita_id": ficha.id, "token": token, "solicitud_id": solicitud.id,
                           "etiqueta": str(getattr(ficha, "etiqueta", "") or "")[:80],
                           "caduca_en": ficha.caduca_en.isoformat(), "host": ficha.host,
                           "campos": cajita.campos_publicos(ficha)}
                del token
            respuesta = app.tarjeta(chat, payload, uid=f"tarjeta-{solicitud.id}")
            if secreto is not None and respuesta is not None:
                respuesta = app.secreto(chat, secreto) and respuesta
            secreto = None
        except Exception as fallo:  # noqa: BLE001 — sin app, Telegram
            logger.warning("secretaria: la tarjeta de la app no salió (%s)", type(fallo).__name__)
            return False
        recuperable = ficha is None or bool(clave_naru)
        push = bool(respuesta and naru and recuperable and apns.avisar_naru(
            self.rutas.raiz_estado, "chat", "La secre necesita tu respuesta", "tarjeta-" + solicitud.id))
        conectado = bool(respuesta and respuesta.get("conectados"))
        if self.sin_telegram or sesion is None or chat == CHAT_APP_SIN_TELEGRAM:
            if respuesta is not None and (ficha is None or conectado or push):
                return True
            if ficha is not None:
                cajitas.cerrar_por_id(ficha.id, "sin_aviso", ahora_utc())
            return False
        if not (push if naru else conectado):
            return False
        ident = solicitud.id
        restante = (solicitud.expira_en - ahora_utc()).total_seconds()
        if restante > 0:
            self.programar(min(RESPALDO_TELEGRAM_S, restante / 3),
                           lambda: self._respaldo_en_telegram(ident, sesion))
        return True

    def _respaldo_en_telegram(self, solicitud_id: str, sesion) -> None:
        """La petición sigue sin contestar en la app: también a Telegram."""
        try:
            solicitud = self.almacen.solicitud(solicitud_id)
            if solicitud is None or not solicitud.pendiente(ahora_utc()):
                return
            self._avisar_en_telegram(solicitud, sesion, texto_de_aviso(solicitud))
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no pude pasar la petición a Telegram", exc_info=True)

    def _con_clarify(self, sesion) -> list[str]:
        """La sesión actual y todas las que tienen un clarify nuestro, una vez."""
        claves = list(dict.fromkeys([*([sesion.session_key] if sesion else []),
                                     *sorted(self._sesiones_clarify)]))
        self._sesiones_clarify.clear()
        return claves

    def _resolver_clarify(self, veredicto) -> None:
        clarify = _clarify()
        sesion = self.almacen.sesion()
        if clarify is None or (sesion is None and not self._sesiones_clarify):
            return
        for clave in self._con_clarify(sesion):
            self._resolver_en(clarify, clave)

    def _resolver_en(self, clarify, clave: str) -> None:
        try:
            # "OK" y no el texto del usuario: lo que se resuelve viaja al
            # agente, y ahí es justo donde no puede ir el código.
            clarify.resolve_text_response_for_session(clave, "OK")
            # Y acto seguido se limpia. `resolve_gateway_clarify`
            # (clarify_gateway.py:164-176) solo pone la respuesta y despierta
            # el evento: la entrada sigue en el índice de la sesión. Quien la
            # saca es `wait_for_response` —que aquí no corre, porque el clarify
            # lo registramos nosotros y no hay nadie bloqueado en él— o
            # `clear_session`. Sin esta línea, a partir del primer 2FA el
            # gateway absorbe todos los mensajes siguientes de la persona
            # (run.py:14596-14640 devuelve "").
            clarify.clear_session(clave)
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no se pudo resolver el clarify")

    def _avisar_con_tarjeta(self, solicitud, sesion) -> bool:
        """La solicitud como tarjeta con botones (fase 5). False si no
        toca (`aprobar_con_botones`, canal sin tarjetas) o si no ha salido: se
        avisa entonces con el texto de siempre.

        Va al chat donde la persona habla, como el texto; suena a cualquier hora:
        la secre está esperando la respuesta.
        """
        try:
            repartidor = self.repartidor()
            canal = repartidor.canal
            if not repartidor.ajustes.aprobar_con_botones:
                return False
            from lasecre import aprobaciones, botones, render, tarjetas

            ahora = ahora_utc()
            fichas = botones.Botones(repartidor.raiz) if self.botones_activos else None
            tarjeta = aprobaciones.tarjeta(solicitud, fichas, ahora)
            destino = f"telegram:{sesion.chat_id}"
            html, teclado = render.pintar(tarjeta)
            mensaje = render.entregar(tarjeta, lambda texto, botones_, es_html: canal.enviar(
                destino, texto, botones_, False, es_html))
            if mensaje in (None, ""):
                return False
            tarjetas.Libro(repartidor.raiz).poner(
                tarjeta.clave, tarjeta.clase, destino, str(mensaje), html, ahora, teclado,
                estado="aprobacion", contexto=tarjeta.contexto)
            return True
        except Exception:  # noqa: BLE001 — sin tarjeta, el texto de siempre
            logger.warning("secretaria: la tarjeta de aprobación no salió; va por texto",
                           exc_info=True)
            return False

    def _avisar_con_cajita(self, solicitud, sesion, texto: str) -> bool:
        """El 🔐 de `pedir_dato` con el botón «Abrir cajita segura»
        (`lasecre.cajita`): la persona puede escribir el dato en una página
        privada del tailnet en vez de en el chat. Las dos vías siguen vivas; la
        primera que llega gana. False (y el texto de siempre) si la cajita está
        apagada, no hay bot o el envío falla. El enlace no va a ningún log.
        """
        try:
            from lasecre import cajita

            base = cajita.url_base(self.rutas.raiz_estado)
            bot = _bot_de_estado(sesion.chat_id) if base else None
            if bot is None:
                return False
            ahora = ahora_utc()
            cajitas = cajita.Cajitas(cajita.raiz_de(self.rutas.raiz_estado))
            ficha, token = cajita.para_solicitud(cajitas, solicitud, ahora)
            teclado = {"inline_keyboard": [[{"text": "🔐 Abrir cajita segura",
                                             "url": cajita.enlace(token, base)}]]}
            del token
            try:
                enviado = bot.enviar_tarjeta(
                    texto + "\nO escríbelo en la cajita segura: no pasa por el chat.", teclado,
                    html=False)
            except Exception:  # noqa: BLE001 — el error de la Bot API podría citar el enlace
                enviado = None
            if not enviado:
                cajitas.cerrar_por_id(ficha.id, "sin_aviso", ahora)
                return False
            return True
        except Exception as fallo:  # noqa: BLE001 — sin cajita, el texto de siempre
            logger.warning("secretaria: la cajita no salió (%s); va por texto", type(fallo).__name__)
            return False

    def _cerrar_tarjeta(self, solicitud_id: str) -> None:
        """La aprobación ya no está viva: su tarjeta, sin botones y con cómo
        acabó. No lanza."""
        try:
            from lasecre import aprobaciones

            solicitud = self.almacen.solicitud(solicitud_id)
            if solicitud is None or solicitud.tipo is not TipoSolicitud.APROBACION:
                return
            repartidor = self.repartidor()
            if not getattr(repartidor.canal, "tarjetas", False):
                return
            aprobaciones.cerrar(repartidor.raiz, solicitud, ahora_utc(), repartidor.canal)
        except Exception:  # noqa: BLE001 — la solicitud ya está resuelta; es cosmético
            logger.warning("secretaria: no pude cerrar la tarjeta de aprobación", exc_info=True)

    def _cerrar(self, solicitud, sesion) -> None:
        """Una espera dejó de estar viva: se cierra en el clarify y, si era
        una aprobación con tarjeta, la tarjeta pierde los botones. Sin
        Telegram no hay ni clarify ni tarjeta de Telegram que cerrar."""
        if self.sin_telegram:
            return
        self._cerrar_clarifies(sesion)
        if solicitud is not None and solicitud.tipo is TipoSolicitud.APROBACION:
            self._cerrar_tarjeta(solicitud.id)

    def _cerrar_clarifies(self, sesion) -> None:
        clarify = _clarify()
        if clarify is None or (sesion is None and not self._sesiones_clarify):
            return
        for clave in self._con_clarify(sesion):
            try:
                clarify.clear_session(clave)
            except Exception:  # noqa: BLE001
                logger.warning("secretaria: no se pudo cerrar el clarify de la espera")

    def _limpiar_clarifies(self) -> None:
        clarify = _clarify()
        sesion = self.almacen.sesion()
        if clarify is None or (sesion is None and not self._sesiones_clarify):
            return
        for clave in self._con_clarify(sesion):
            try:
                clarify.clear_session(clave)
            except Exception:  # noqa: BLE001
                logger.warning("secretaria: no se pudo limpiar los clarify")

    def _enviar(self, chat_id: str, texto: str, tema: str = "") -> bool:
        """Un mensaje que suena, en el tema `tema` del chat si lo hay."""
        if self._enviar_por_gateway(chat_id, texto, tema):
            return True
        bot = _bot_de_estado(chat_id, tema) or Telegram.desde_entorno(env_perfil=_env_del_perfil())
        if bot is None:
            logger.warning("secretaria: sin bot de Telegram configurado")
            return False
        try:
            return bot.enviar(texto)
        except Exception:  # noqa: BLE001 — el mensaje ya viene sin token
            logger.warning("secretaria: el envío por Bot API falló")
            return False

    def _enviar_por_gateway(self, chat_id: str, texto: str, tema: str = "") -> bool:
        """El adapter vivo del gateway, si lo hay (notas §6, camino 2).

        Hasta el 2026-11-19 se llamaba a `send` sin esperarlo: es una corrutina,
        así que el aviso de un 2FA no salía nunca y aquí se daba por enviado.
        """
        adaptador = _adaptador_telegram(self._gateway)
        enviar = getattr(adaptador, "send", None)
        if enviar is None:
            return False
        # Lo que manda el plugin aquí ya decidió ir a Telegram: sin el desvío a la app.
        interior = getattr(getattr(type(adaptador), "send", None), "_interior", None)
        if interior is not None:
            enviar = lambda *a, **k: interior(adaptador, *a, **k)  # noqa: E731
        metadata = {"notify": True, **({"thread_id": tema} if tema else {})}
        try:
            return self._despachar(enviar(chat_id, texto, metadata=metadata))
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: el adapter no pudo mandar el aviso", exc_info=True)
            return False


_SESION_CRON = re.compile(r"cron_([0-9a-f]+)_\d{8}_\d{6}$")
_START_EVENTO = re.compile(r"^/start(?:@\w+)?\s+ev_([a-z0-9]{8})\s*$", re.I)
_PERFIL = "secretaria-upc"

# Los crons que marcan línea a línea qué es (config/cron/<nombre>.md).
CRONES_POR_LINEAS = {"correo-importante", "whatsapp-importante"}
BUENOS_DIAS = {"buenos-dias", "buenos-dias-finde"}
# Lo de los crons con agente que no es buenos días ni correo: informativo.
INFORMATIVOS = {"eventos-semana", "estudio-semana"}


def entregar_aviso_de_cron(response_text: str = "", session_id: str = "",
                           platform: str = "", **_otros) -> str | None:
    """Hook `transform_llm_output`: el aviso de un cron, repartido (plan-secre-bark).

    El buenos días va corto a Telegram (y sus «PLAZO:», a Bark `agenda`); las
    líneas del correo son eventos; un recordatorio que pidió la persona, un evento
    `agenda`; lo informativo (`INFORMATIVOS`), `equnovo` en `baja`. Solo toca
    crons que entregan en Telegram; el resto, y cualquier turno que no sea de
    cron, sigue igual.
    """
    if platform != "cron" or not (response_text or "").strip():
        return None
    encontrado = _SESION_CRON.match(session_id or "")
    job = _job_de_cron(encontrado.group(1)) if encontrado else None
    if not job or not _entrega_en_telegram(job):
        return None
    nombre = job.get("name") or ""
    if nombre == "whatsapp-importante":
        response_text = _etiquetar_whatsapp(response_text)
    callado = _es_silencio(response_text)
    try:
        from lasecre import eventos, productores

        repartidor = _repartidor(_rutas().raiz_estado)
        if callado:
            return "[SILENT]" if nombre == "whatsapp-importante" else None
        if nombre in CRONES_POR_LINEAS:
            ahora = ahora_utc()
            hilos = productores.leer_hilos(_rutas().raiz_estado) \
                if nombre == "correo-importante" else {}
            disparo = ""
            for evento in productores.eventos_de_respuesta(
                response_text, nombre, hilos, ahora=ahora
            ):
                repartidor.emitir(evento)
                if not disparo and productores.requiere_repaso_inmediato(
                    evento, ahora=ahora
                ):
                    disparo = evento.clave
            if disparo:
                _lanzar_repaso(disparo)
            return "[SILENT]"
        texto, plazos = avisos.extraer_plazos(response_text)
        if nombre in BUENOS_DIAS:
            repartidor.buenos_dias(texto)
        elif texto.strip():
            primera, _, resto = texto.strip().partition("\n")
            informativo = nombre in INFORMATIVOS
            repartidor.emitir(eventos.Evento.desde_dict({
                "clave": f"cron:{nombre}:{ahora_utc().astimezone(avisos.ZONA):%Y-%m-%d}",
                "origen": nombre or "cron", "grupo": "equnovo" if informativo else "agenda",
                "urgencia": "baja" if informativo else "normal",
                "titulo": primera.replace("**", "")[:200], "resumen": "",
                "detalle_md": resto.strip()[:4000],
                # Lo informativo se cierra solo a las 24 h (plan-avisos-app, fase 0).
                "contexto": {"informativo": True} if informativo else {}}))
        for plazo in plazos:
            repartidor.emitir(productores.evento_de_plazo(plazo, nombre or "cron"))
    except Exception:  # noqa: BLE001 — sin reparto: lo entrega el cron
        logger.warning("secretaria: el aviso del cron %s no salió repartido; "
                       "lo entrega el cron", nombre)
        return None
    return "[SILENT]"


def _entrega_en_telegram(job: dict) -> bool:
    destino = str(job.get("deliver", "")).strip().lower()
    if destino == "telegram":
        return True
    origen = job.get("origin") or {}
    return destino == "origin" and str(origen.get("platform", "")).lower() == "telegram"


def _programar(segundos: float, tarea) -> None:
    """`tarea` dentro de `segundos`, en un hilo daemon (la caída a Telegram)."""
    temporizador = threading.Timer(segundos, tarea)
    temporizador.daemon = True
    temporizador.start()


def _repartidor(raiz) -> avisos.Repartidor:
    return avisos.Repartidor(raiz, reloj=ahora_utc)


def _lanzar_repaso(clave: str) -> None:
    """Dispara el repaso cruzado en segundo plano cuando entra un evento
    urgente por el camino del cron con agente. `SECRE_REPASO_INMEDIATO=0` lo
    apaga; el propio script se frena si ya hay uno corriendo o hubo uno hace poco."""
    if os.environ.get("SECRE_REPASO_INMEDIATO", "1") == "0":
        return
    script = Path(__file__).resolve().parents[2] / "scripts" / "secre-repaso.py"
    if not script.is_file():
        return
    try:
        subprocess.Popen(
            [sys.executable, str(script), "--disparo", clave],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True,
            env={**os.environ,
                 "SECRETARIA_RAIZ_ESTADO": str(_rutas().raiz_estado)},
        )
    except OSError:
        logger.debug("secretaria: no se pudo lanzar secre-repaso para %s", clave)


# Lo más que espera la vuelta de un aviso (`/start ev_…`) a saber cómo está su origen.
TOPE_ESTADO_VIVO = 6.0


def _comprobar_en_vivo(fila):
    """`estado_vivo.revisar` con `gh` y Gmail (composio) de verdad."""
    from lasecre import ci, cierre_correo, estado_vivo

    # El hilo se mira en su cuenta (su alias de `lasecre.cuentas`), la del contexto del aviso.
    return estado_vivo.revisar(fila, gh=ci.gh, gmail=cierre_correo.lector_de(fila),
                               ahora=ahora_utc())


def notificar_caja(texto: str, canal: bool) -> bool:
    """El `telegram-notify.sh` de la caja (`SECRETARIA_TELEGRAM_NOTIFY`), con su bot.

    `canal=True` va a `ubuntuavisos` (`--avisos`), a cualquier hora: es el
    registro de la caja, no un aviso de la secre. Si el script aún no conoce
    ese flag, no se manda nada (llegaría a la persona, que es justo lo que se quita)
    y queda en el log. `canal=False` es el privado de la persona.
    """
    propio = os.environ.get("SECRETARIA_TELEGRAM_NOTIFY")
    if not propio and RUTA_TELEGRAM_NOTIFY is None:
        logger.info("secretaria: sin script de avisos de la caja; solo al log: %s", texto)
        return False
    script = Path(propio or Path.home() / RUTA_TELEGRAM_NOTIFY)
    try:
        # La variable que lee el flag, no el flag: un comentario con
        # «--avisos» no basta para saber que el script lo entiende.
        conoce_avisos = "TELEGRAM_AVISOS_CHANNEL" in script.read_text(encoding="utf-8")
    except OSError:
        logger.warning("secretaria: no existe %s; aviso de la caja sin enviar: %s", script, texto)
        return False
    if canal and not conoce_avisos:
        logger.info("secretaria: telegram-notify.sh sin --avisos; solo al log: %s", texto)
        return True
    argumentos = [str(script), *(["--avisos"] if canal else []), f"secre: {texto}"]
    try:
        proceso = subprocess.run(argumentos, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return proceso.returncode == 0


def _t3():
    """La fachada del módulo T3 (`modulo.api("t3")`), o None si esta secre no lo tiene."""
    from lasecre import modulo

    return modulo.api("t3")


def _cliente_t3():
    """El cliente de T3 con la credencial del perfil (`HERMES_HOME`)."""
    t3 = _t3()
    if t3 is None:
        raise RuntimeError("esta secre no tiene el módulo t3")
    casa = os.environ.get("HERMES_HOME")
    return t3.t3.T3Mcp(t3.t3.token(Path(casa)) if casa else t3.t3.token())


class _Perezoso:
    """Un cliente de T3 que no se conecta hasta la primera llamada: una ficha
    caducada o ajena no debe abrir una sesión con T3."""

    def __init__(self, fabrica) -> None:
        self._fabrica, self._cliente = fabrica, None

    def llamar(self, herramienta: str, **argumentos):
        if self._cliente is None:
            self._cliente = self._fabrica()
        return self._cliente.llamar(herramienta, **argumentos)


class _DecisionLanzamiento:
    """Lo que sale de pulsar un botón de lanzamiento: el globo (`aviso`), la
    línea que se añade a la tarjeta, si pierde los botones y, si hay que
    lanzar, la fila ya tomada. (Sin dataclass: el plugin se carga por ruta.)"""

    __slots__ = ("aviso", "linea", "quitar", "fila")

    def __init__(self, aviso: str, linea: str = "", quitar: bool = False, fila=None) -> None:
        self.aviso, self.linea, self.quitar, self.fila = aviso, linea, quitar, fila


def _es_boton_de_lanzamiento(datos: str) -> bool:
    from lasecre import botones

    t3 = _t3()
    partes = botones.partir(datos)
    return t3 is not None and bool(partes) and partes[0] in t3.hilos.BOTONES_LANZAMIENTO


def _hora_madrid(instante) -> str:
    from zoneinfo import ZoneInfo

    return f"{instante.astimezone(zona_local()):%H:%M}"


def _ya_resuelto(fila) -> str:
    estado = getattr(getattr(fila, "estado", None), "value", "")
    return {"lanzando": "Ya se está lanzando", "lanzado": "Ya estaba lanzado",
            "fallido": "Ya se intentó y no arrancó", "cancelado": "Ya estaba cancelado",
            "caducado": "Ha caducado: pídemelo otra vez",
            "invalido": "No coincide con la tarjeta: no lanzo nada"}.get(estado, "Ya estaba hecho")


async def _editar_texto_plano(consulta, linea: str) -> None:
    """La tarjeta (texto plano, como salió) con `linea` al final y sin botones."""
    base = str(getattr(getattr(consulta, "message", None), "text", "") or "")
    texto = f"{base}\n\n{linea}" if base else linea
    try:
        await consulta.edit_message_text(text=texto[:4096], reply_markup=None,
                                          disable_web_page_preview=True)
    except Exception:  # noqa: BLE001 — al menos fuera los botones
        logger.debug("secretaria: no pude editar la tarjeta de lanzamiento", exc_info=True)
        await _quitar_botones(consulta)


async def _quitar_botones(consulta) -> None:
    try:
        await consulta.edit_message_reply_markup(reply_markup=None)
    except Exception:  # noqa: BLE001
        logger.debug("secretaria: no pude quitar los botones", exc_info=True)


# Marca del evento que mete `_meter_compartido`: lleva la nota de la persona, lo único
# suyo del mensaje (`al_entrar` solo anota eso como petición).
COMPARTIDO_NOTA = "_secre_compartido_nota"


async def _meter_compartido(adaptador, chat: str, c) -> bool:
    """El eco (sin sonar) y el mensaje de lo compartido, como si lo escribiera la persona.

    Mismo camino que un botón de siguiente paso (`_meter_como_del_dueno`):
    `adapter.handle_message` con una fuente de su chat privado. Las imágenes van
    como fotos (`media_urls`), igual que las que manda por Telegram."""
    if getattr(adaptador, "_message_handler", True) is None:
        # Hermes descarta el mensaje en silencio sin handler: que espere.
        return False
    try:
        await adaptador.send(chat, compartido.eco(c), metadata={"notify": False})
    except Exception:  # noqa: BLE001 — sin eco, el mensaje entra igual
        logger.debug("secretaria: no pude mandar el eco de lo compartido", exc_info=True)
    try:
        from gateway.platforms.base import MessageEvent, MessageType

        fuente = adaptador.build_source(chat_id=chat, chat_type="dm", user_id=chat)
        fotos = compartido.imagenes(c)
        tipos = [a.tipo for a in c.adjuntos if a.tipo.startswith("image/")]
        evento = MessageEvent(
            text=compartido.mensaje(c),
            message_type=MessageType.PHOTO if fotos else MessageType.TEXT,
            source=fuente, media_urls=fotos, media_types=tipos)
        setattr(evento, COMPARTIDO_NOTA, c.nota)
        await adaptador.handle_message(evento)
        return True
    except Exception:  # noqa: BLE001
        logger.warning("secretaria: no pude meter lo compartido", exc_info=True)
        try:
            await adaptador.send(chat, "No he podido abrir lo que me has compartido. Lo "
                                       "vuelvo a intentar con tu próximo mensaje.",
                                 metadata={"notify": True})
        except Exception:  # noqa: BLE001
            pass
        return False


async def _marcar_pulsado(consulta, opcion: str, callback: str) -> None:
    """La opción pulsada se queda con su tick y las demás se van
    (`siguientes.pulsado`). Si Telegram no deja, al menos fuera los botones."""
    from lasecre import siguientes

    teclado = siguientes.pulsado(opcion, callback)
    try:
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup

        teclado = InlineKeyboardMarkup([[InlineKeyboardButton(**b) for b in fila]
                                        for fila in teclado["inline_keyboard"]])
    except ImportError:  # sin python-telegram-bot (tests): el dict de la Bot API
        pass
    try:
        await consulta.edit_message_reply_markup(reply_markup=teclado)
        return
    except Exception:  # noqa: BLE001
        logger.debug("secretaria: no pude marcar la opción pulsada", exc_info=True)
    try:
        await consulta.edit_message_reply_markup(reply_markup=None)
    except Exception:  # noqa: BLE001
        logger.debug("secretaria: no pude quitar los botones de siguiente", exc_info=True)


async def _contestar(consulta, texto: str) -> None:
    try:
        await consulta.answer(text=(texto or "")[:190])
    except Exception:  # noqa: BLE001 — la consulta caduca a los segundos
        logger.debug("secretaria: no pude contestar la pulsación", exc_info=True)


def _bloque_de_tarjeta(fila) -> str:
    """El contexto estructurado de una tarjeta, para el turno de la secre."""
    datos = fila.contexto or {}
    partes = [f"[La persona responde a una tarjeta de la secre: clase {fila.clase}"]
    if datos.get("threadId"):
        partes.append(f"hilo de T3 «{datos.get('titulo') or ''}», threadId {datos['threadId']}"
                      f", estado {datos.get('estado') or '?'}")
    peticion = datos.get("peticion") or {}
    if peticion.get("requestId"):
        for pregunta in peticion.get("preguntas") or []:
            opciones = "; ".join(
                f"{i}) «{o.get('etiqueta')}» (valor {json.dumps(o.get('valor'), ensure_ascii=False)})"
                for i, o in enumerate(pregunta.get("opciones") or [], 1))
            partes.append(f"pregunta pendiente (requestId {peticion['requestId']}, id "
                          f"{pregunta.get('id')}): «{pregunta.get('pregunta')}»"
                          + (f", opciones: {opciones}" if opciones else ""))
        partes.append("si la persona elige o contesta, respóndela con t3_pending_request(action: "
                      "respond, threadId, requestId, answers: {<id>: <valor o su texto>})")
    elif peticion.get("aprobaciones"):
        partes.append("el hilo espera una aprobación en T3")
    if datos.get("solicitud"):
        partes.append(f"solicitud de aprobación {datos['solicitud']} ({datos.get('accion') or '?'})"
                      "; se aprueba con su botón o con un «vale» suyo, nunca por tu cuenta")
    if not datos:
        cabecera = (fila.texto or "").splitlines()[0] if fila.texto else ""
        partes.append(f"«{re.sub(r'<[^>]+>', '', cabecera)}»")
    return ". ".join(partes) + ".]"


def _reenviado(event) -> bool:
    """Un reenvío no son palabras de la persona (`peticiones`)."""
    crudo = getattr(event, "raw_message", None)
    return any(getattr(crudo, a, None) for a in ("forward_origin", "forward_date"))


def _reescribir_foto_sin_pie(event, texto: str) -> dict | None:
    """Una foto sin texto no debe llegar como «What do you see in this image?»."""
    tipo = getattr(event, "message_type", None)
    nuevo = texto_de_foto_sin_pie(
        texto,
        str(getattr(tipo, "value", tipo) or ""),
        getattr(event, "media_types", None) or [],
    )
    return None if nuevo is None else {"action": "rewrite", "text": nuevo}


def _etiquetar_whatsapp(respuesta: str) -> str:
    """Guarda qué mensajes juzgó importantes el LLM y quita la línea
    IMPORTANTES del aviso (lasecre.whatsapp_etiquetas.registrar)."""
    from lasecre import whatsapp_etiquetas

    try:
        return whatsapp_etiquetas.registrar(_rutas().raiz_estado, respuesta)
    except Exception:  # noqa: BLE001 — sin registro, el aviso sale igual
        logger.warning("secretaria: no se pudieron guardar las decisiones de WhatsApp")
        texto, _ = whatsapp_etiquetas.separar(respuesta)
        return texto or "[SILENT]"


def _job_de_cron(job_id: str) -> dict | None:
    try:
        from cron.jobs import get_job
        return get_job(job_id)
    except Exception:  # noqa: BLE001 — sin job no se toca nada
        return None


def _es_silencio(texto: str) -> bool:
    try:
        from gateway.response_filters import is_autonomous_silence_response
        return bool(is_autonomous_silence_response(texto))
    except Exception:  # noqa: BLE001
        limpio = texto.strip().upper()
        return limpio in {"[SILENT]", "SILENT", "NO_REPLY", "NO REPLY"}


class PapeleoHooks:
    """La tarea de cada turno sin el modelo (lasecre/papeleo.py).

    Se abre solo en los turnos del chat privado de la persona, con la misma
    comprobación que la narración. Hacer papeleo nunca rompe un turno.
    """

    def __init__(self, propietario: int, papeleo, leer_sesion=None) -> None:
        self.propietario = propietario
        self.papeleo = papeleo
        self._leer_sesion = leer_sesion or _variable_de_sesion

    def al_empezar_turno(self, turn_id: str = "", session_id: str = "", platform: str = "",
                         parent_session_id: str = "", user_message: str = "", **_otros) -> None:
        try:
            if platform != "telegram" or parent_session_id:
                return
            chat = self._leer_sesion("HERMES_SESSION_CHAT_ID")
            tipo = self._leer_sesion("HERMES_SESSION_CHAT_TYPE")
            if tipo != "dm" or not self.propietario or chat != str(self.propietario):
                return
            self.papeleo.empezar_turno(turn_id or session_id, user_message or "")
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no se pudo abrir la tarea del turno", exc_info=True)

    def al_acabar_turno(self, turn_id: str = "", session_id: str = "", failed: bool = False,
                        interrupted: bool = False, **_otros) -> None:
        try:
            self.papeleo.acabar_turno(turn_id or session_id, fallo=bool(failed),
                                      interrumpido=bool(interrupted))
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no se pudo cerrar la tarea del turno")


class MensajeroBot:
    """El `Mensajero` de `lasecre.progreso` sobre la Bot API, desde memoria."""

    def nueva_foto(self, destino, png, pie, sonar):
        bot = self._bot(destino)
        return int(bot.enviar_foto(png, pie, silenciosa=not sonar))

    @staticmethod
    def _bot(destino):
        bot = _bot_de_estado(destino.chat, destino.tema)
        if bot is None:
            raise RuntimeError("sin token de Telegram")
        return bot


class ProgresoHooks:
    """Capturas de computer use (`lasecre.progreso`): bloqueo y evidencia.

    `pre_llm_call` anota a qué chat y tema va cada sesión (solo el privado de
    la persona); `post_tool_call` pasa cada herramienta a `progreso.tras_herramienta`;
    `pre_tool_call` manda la evidencia antes de una aprobación irreversible;
    `on_session_end` cierra el encargo. Capturar y subir la foto tarda ~1 s:
    lo de `post_tool_call` va a un hilo propio; la evidencia, en el del turno.
    """

    def __init__(self, propietario: int, secretaria, mensajero=None, capturar=None,
                 leer_sesion=None, en_hilo: bool = True, capturar_web=None) -> None:
        self.propietario = propietario
        self.secretaria = secretaria
        self._leer_sesion = leer_sesion or _variable_de_sesion
        self._destinos: dict[str, progresos.Destino] = {}
        if capturar is None:
            from lasecre.cua import CuaDriver
            capturar = progresos.capturador_cua(CuaDriver())
        if capturar_web is None:
            from lasecre.web import captura_pestana_propia
            raiz = secretaria.rutas.raiz_estado
            capturar_web = progresos.capturador_cdp(lambda: captura_pestana_propia(raiz))
        self.progreso = progresos.Progreso(mensajero or MensajeroBot(), capturar,
                                           bloqueo=self._bloqueo, capturar_web=capturar_web)
        # La evidencia corre en el hilo del turno y el resto en el del progreso.
        self._cerrojo = threading.Lock()
        self._escritorio = Escritorio(secretaria.rutas.raiz_estado / "escritorio.json",
                                      os.environ.get("SECRETARIA_DUENO_ESCRITORIO") or "secre",
                                      ahora_utc)
        self._cola = None
        if en_hilo:
            import queue
            self._cola = queue.Queue()
            threading.Thread(target=self._trabajar, name="secretaria-progreso", daemon=True).start()

    # --- hooks ----------------------------------------------------------------

    def al_empezar_turno(self, session_id: str = "", platform: str = "",
                         parent_session_id: str = "", **_otros) -> None:
        try:
            if platform != "telegram" or parent_session_id or not session_id:
                return
            chat = self._leer_sesion("HERMES_SESSION_CHAT_ID")
            tipo = self._leer_sesion("HERMES_SESSION_CHAT_TYPE")
            if tipo != "dm" or not self.propietario or chat != str(self.propietario):
                return
            self._destinos[session_id] = progresos.Destino(
                chat, str(self._leer_sesion("HERMES_SESSION_THREAD_ID") or ""))
        except Exception:  # noqa: BLE001 — el progreso nunca rompe un turno
            logger.warning("secretaria: no pude anotar el destino del progreso", exc_info=True)

    _SUYAS = ("mcp__secretaria__paso_ejecutar", "mcp__secretaria__cua_", "mcp__cua__", "mcp__secretaria__escritorio_", progresos.PREFIJO_WEB,
              progresos.SOLICITAR_APROBACION)

    def tras_herramienta(self, tool_name: str = "", args=None, result=None, session_id: str = "",
                         status: str | None = None, **_otros) -> None:
        if not (tool_name or "").startswith(self._SUYAS):
            return None
        ok = status != "error" if status else _parece_ok(result)
        destino = self._destinos.get(session_id)  # ahora: el fin del turno lo quita
        self._encolar(lambda: progresos.tras_herramienta(
            self.progreso, session_id, destino, tool_name,
            args if isinstance(args, dict) else {}, ok, self._estado_escritorio, result))
        return None

    def antes_de_herramienta(self, tool_name: str = "", args=None, session_id: str = "",
                             **_otros) -> None:
        """`pre_tool_call`: la evidencia, antes de que salga la tarjeta. Nunca bloquea."""
        if tool_name != progresos.SOLICITAR_APROBACION:
            return None
        self._ejecutar(lambda: progresos.antes_de_herramienta(
            self.progreso, session_id, tool_name, args if isinstance(args, dict) else {}))
        return None

    def al_acabar_turno(self, session_id: str = "", interrupted: bool = False, **_otros) -> None:
        self._destinos.pop(session_id, None)
        self._encolar(lambda: self.progreso.acabar(session_id, ok=not interrupted))

    def tapar_resultado(self, tool_name: str = "", result=None, **_otros):
        """`transform_tool_result`: lo que ve el modelo de cua tras dar un dato.

        Mientras hay un dato pedido o en los 20 s tras entregarlo, una captura
        de `cua` puede llevar el código en el campo. Hermes la guarda en su
        caché de imágenes y se la enseña al modelo (`MEDIA:<ruta>`): aquí se
        quita la línea, se borra el fichero y se tapan las cifras del árbol.
        """
        if not (tool_name or "").startswith("mcp__cua__") or not isinstance(result, str):
            return None
        motivo = self._bloqueo()
        if not motivo:
            return None
        from lasecre.datos import tapar as tapar_todo, tapar_valores

        # Si el intercept sabe qué se entregó, se tapa eso y nada más: tapar
        # todas las cifras escondía el plazo de la página siguiente.
        entregados = []
        if motivo == "dato recién entregado":
            try:
                entregados = self.secretaria.interceptor.entregados(ahora_utc())
            except Exception:  # noqa: BLE001 — sin saberlo, se tapa todo
                entregados = []

        def tapar(texto: str) -> str:
            return tapar_valores(texto, entregados) if entregados else tapar_todo(texto)

        def sin_media(texto: str) -> str:
            for ruta in re.findall(r"MEDIA:(\S+?\.(?:png|jpe?g|webp|gif))", texto):
                try:
                    Path(ruta).unlink()
                except OSError:
                    pass
            return re.sub(r"MEDIA:\S+", "(captura retirada: acabas de entregar un dato)", texto)

        def limpiar(valor, clave=""):
            if isinstance(valor, dict):
                return {k: limpiar(v, k) for k, v in valor.items()}
            if isinstance(valor, list):
                return [limpiar(v, clave) for v in valor]
            if isinstance(valor, str) and clave in _CLAVES_DE_TEXTO:
                return tapar(sin_media(valor))
            return valor

        logger.info("secretaria: resultado de %s tapado tras entregar un dato", tool_name)
        try:
            datos = json.loads(result)
        except ValueError:
            return tapar(sin_media(result))
        return json.dumps(limpiar(datos, "result"), ensure_ascii=False)

    # --- interno --------------------------------------------------------------

    GRACIA_S = 20

    def _bloqueo(self) -> str | None:
        """Un dato pedido a la persona en marcha, o entregado hace menos de 20 s.

        Mientras se espera, la pantalla es el login; justo después de teclear,
        el código puede seguir en el campo. Si no se puede saber, se bloquea.
        """
        try:
            ahora = ahora_utc()
            almacen = self.secretaria.almacen
            if almacen.pendientes(ahora, TipoSolicitud.DOSFA):
                return "dato pedido"
            if almacen.resuelta_desde(TipoSolicitud.DOSFA, ahora - timedelta(seconds=self.GRACIA_S)):
                return "dato recién entregado"
        except Exception:  # noqa: BLE001
            return "estado ilegible"
        return None

    def _estado_escritorio(self) -> str:
        try:
            return str(self._escritorio.estado().get("estado") or "")
        except Exception:  # noqa: BLE001 — sin saberlo, no se mira la pantalla de nadie
            return "ocupado"

    def _encolar(self, tarea) -> None:
        if self._cola is None:
            self._ejecutar(tarea)
        else:
            self._cola.put(tarea)

    def _ejecutar(self, tarea) -> None:
        try:
            with self._cerrojo:
                tarea()
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: el progreso falló", exc_info=True)

    def _trabajar(self) -> None:
        while True:
            self._ejecutar(self._cola.get())



class OrigenMemoria:
    """El puntero al mensaje del usuario del que sale cada propuesta de memoria (M33.2).

    En `pre_llm_call` guarda, por sesión, el mensaje del usuario y la hora; en `post_tool_call`
    marca el turno si leyó algo de fuera (`guarda_envios.es_lectura_no_confiable`) y, cuando
    `memoria_proponer` o `memoria_guardar` dejan una entrada en el diario (su `id` sale en el
    resultado), anota su origen (`Diario.anotar_origen`): sesión, hora del mensaje, la frase con
    las redacciones de la memoria y si el turno estaba limpio. La revisión de fondo de Hermes
    (`parent_session_id`) no es un turno de la secre. Un fallo nunca rompe el turno."""

    _ID = re.compile(r"\bd-[0-9a-f]{12}\b")

    def __init__(self, memoria: Path, reloj=None) -> None:
        self.memoria = Path(memoria)
        self.reloj = reloj or ahora_utc
        self._turnos: dict[str, dict] = {}

    def al_empezar_turno(self, session_id: str = "", parent_session_id: str = "", user_message: str = "",
                         **_otros) -> None:
        if not session_id or parent_session_id:
            return
        self._turnos[session_id] = {"frase": user_message or "", "ts": self.reloj().isoformat(), "fuera": False}
        while len(self._turnos) > 256:
            self._turnos.pop(next(iter(self._turnos)))

    def tras_herramienta(self, tool_name: str = "", args=None, result=None, session_id: str = "",
                         **_otros) -> None:
        turno = self._turnos.get(session_id)
        if turno is None:
            return
        try:
            from lasecre.guarda_envios import es_lectura_no_confiable

            if es_lectura_no_confiable(tool_name or "", args):
                turno["fuera"] = True
            corto = (tool_name or "").removeprefix("mcp__secretaria__")
            if corto not in ("memoria_proponer", "memoria_guardar"):
                return
            encontrado = self._ID.search(str(result or ""))
            if encontrado is None:
                return  # guardado directo en una nota (cita literal suya): no hace falta origen
            from lasecre.diario_memoria import Diario
            from lasecre.memoria import MemoriaRepo

            Diario(MemoriaRepo(self.memoria), reloj=self.reloj).anotar_origen(
                encontrado.group(0), session_id, turno["ts"], turno["frase"], not turno["fuera"])
        except Exception:  # noqa: BLE001 — anotar nunca rompe un turno
            logger.warning("secretaria: no pude anotar el origen de una propuesta de memoria", exc_info=True)


class EscritorioHooks:
    """Toma el escritorio en la primera `mcp__cua__*` del turno y lo suelta al acabar.

    Lo decide `lasecre.escritorio.ReservaDelTurno`; aquí solo se engancha a
    `pre_llm_call`, `pre_tool_call`, `post_tool_call` y `on_session_end`. Si
    el escritorio es de otro, bloquea el gesto con quién lo tiene. Un fallo
    nunca rompe el turno: en el peor caso la reserva caduca sola a los 15 min.
    """

    def __init__(self, ruta: Path, dueno: str, en_subagente=None) -> None:
        self.turno = ReservaDelTurno(Escritorio(ruta, dueno, ahora_utc), ahora_utc)
        self._en_subagente = en_subagente or (lambda: False)

    def al_empezar_turno(self, session_id: str = "", parent_session_id: str = "",
                         **_otros) -> None:
        # La revisión de fondo de Hermes comparte `session_id` y trae
        # `parent_session_id`: no es un turno de la secre.
        if session_id and not parent_session_id:
            self.turno.empezar(session_id)

    def antes_de_herramienta(self, tool_name: str = "", session_id: str = "", **_otros):
        # Al hijo le corta cua `GuardaSubagentes`, pero este gancho corre
        # igual: su reserva no la soltaría nadie.
        try:
            if self._en_subagente():
                return None
        except Exception:  # noqa: BLE001 — fuera de Hermes no hay contexto de hijo
            pass
        try:
            motivo = self.turno.antes_de_herramienta(session_id, tool_name)
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no pude tomar el escritorio", exc_info=True)
            return {"action": "block", "message": "No pude verificar la reserva del escritorio. No uses cua ahora."}
        return None if motivo is None else {"action": "block", "message": motivo}

    def tras_herramienta(self, tool_name: str = "", result=None, session_id: str = "",
                         **_otros) -> None:
        try:
            self.turno.anotar(session_id, tool_name, result)
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no pude anotar la reserva del escritorio", exc_info=True)

    def al_acabar_turno(self, session_id: str = "", parent_session_id: str = "",
                        **_otros) -> None:
        if parent_session_id:
            return
        try:
            if self.turno.acabar(session_id):
                logger.info("secretaria: escritorio suelto al acabar el turno %s", session_id)
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no pude soltar el escritorio", exc_info=True)


# Lo que se tapa en un resultado de cua: el texto. pid, window_id, frame y
# element_token se quedan, que el modelo los necesita para el siguiente gesto.
_CLAVES_DE_TEXTO = frozenset({"result", "label", "value", "text", "name", "description",
                              "tree_markdown", "title", "placeholder", "content"})


def _parece_ok(resultado) -> bool:
    from lasecre.papeleo import es_fallo

    try:
        return not es_fallo(resultado)
    except Exception:  # noqa: BLE001
        return True


class Narracion:
    """Los hooks del rastro de pasos. Solo el chat privado de la persona en Telegram.

    `pre_llm_call` es el que decide: trae `platform` y `parent_session_id`
    (la revisión de memoria de fondo y los subagentes lo traen relleno), y
    corre en el hilo del turno, donde el gateway dejó el chat en las
    variables de contexto de la sesión. Los demás solo hablan de turnos que
    ya se abrieron aquí:

    - `pre_tool_call` abre el paso con su frase (`frase_o_nombre`);
    - `post_tool_call` lo cierra con `duration_ms` y, si `status` no es
      `ok`, con `error_message`;
    - `post_api_request` suma `model`, `usage.total_tokens` y `api_duration`;
    - `api_request_error` cuenta un reintento;
    - `on_session_end` pliega el rastro.
    """

    def __init__(self, propietario: int, fabrica_api=None, leer_sesion=None,
                 arrancar: bool = True, **ajustes) -> None:
        self.propietario = propietario
        self._fabrica_api = fabrica_api or _bot_de_estado
        self._leer_sesion = leer_sesion or _variable_de_sesion
        self._arrancar = arrancar
        self._ajustes = ajustes
        self.narrador: Narrador | None = None
        self._sin_bot = False
        # El chat de la app: fija el canal del turno y manda el paso en curso.
        self.chat_app = ChatAppHooks(propietario, None, leer_sesion=self._leer_sesion)

    def al_empezar_turno(self, turn_id: str = "", session_id: str = "", platform: str = "",
                         parent_session_id: str = "", user_message: str = "",
                         **_otros) -> dict | None:
        """Abre la narración (o, en un turno de la app, nada) y devuelve el
        contexto del turno: el canal al final del mensaje (`ChatAppHooks`)."""
        try:
            if platform == "webhook" and not parent_session_id:
                return self.chat_app.contexto_del_turno(turn_id=turn_id, session_id=session_id,
                                                        platform=platform, user_message=user_message)
            if platform != "telegram" or parent_session_id:
                return None
            chat = self._leer_sesion("HERMES_SESSION_CHAT_ID")
            tipo = self._leer_sesion("HERMES_SESSION_CHAT_TYPE")
            if tipo != "dm" or not self.propietario or chat != str(self.propietario):
                return None
            destino = self.chat_app.al_empezar_turno(turn_id=turn_id, session_id=session_id,
                                                     platform=platform,
                                                     user_message=user_message or ""
                                                     ) or "telegram"
        except Exception:  # noqa: BLE001 — narrar nunca rompe un turno
            logger.warning("secretaria: no se pudo abrir la narración", exc_info=True)
            return None
        if destino != "app":  # en la app, el paso va por `ChatAppHooks`
            try:
                narrador = self._narrador(chat)
                if narrador is not None:
                    narrador.abrir(turn_id or session_id)
            except Exception:  # noqa: BLE001
                logger.warning("secretaria: no se pudo abrir la narración", exc_info=True)
        return self.chat_app.contexto(destino, user_message)

    def antes_de_herramienta(self, tool_name: str = "", args=None, turn_id: str = "",
                             session_id: str = "", tool_call_id: str = "", **_otros) -> None:
        if self.chat_app.es_de_la_app(turn_id or session_id):
            return self.chat_app.antes_de_herramienta(tool_name=tool_name, args=args,
                                                      turn_id=turn_id, session_id=session_id)
        if self.narrador is None:
            return None
        try:
            self.narrador.empezar(turn_id or session_id, tool_call_id,
                                  self._frase(tool_name, args))
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no se pudo narrar %s", tool_name)
        return None

    def tras_herramienta(self, tool_name: str = "", args=None, turn_id: str = "",
                         session_id: str = "", tool_call_id: str = "", duration_ms=None,
                         status: str = "ok", error_message=None, **_otros) -> None:
        if self.chat_app.es_de_la_app(turn_id or session_id):
            self.chat_app.tras_herramienta(tool_name=tool_name, turn_id=turn_id,
                                           session_id=session_id, status=status,
                                           args=args, result=_otros.get("result"))
            return
        if self.narrador is None:
            return
        try:
            error = (error_message or "falló sin decir por qué") if status not in ("ok", None) \
                else ""
            self.narrador.acabar(turn_id or session_id, tool_call_id,
                                 self._frase(tool_name, args), duration_ms, error)
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no se pudo cerrar el paso %s", tool_name)

    def tras_llamada_al_modelo(self, turn_id: str = "", session_id: str = "", model: str = "",
                               usage=None, api_duration=None, **_otros) -> None:
        if self.narrador is None:
            return
        try:
            self.narrador.modelo(turn_id or session_id, model, usage, api_duration)
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no se pudo apuntar la llamada al modelo")

    def error_del_modelo(self, turn_id: str = "", session_id: str = "", **_otros) -> None:
        if self.narrador is None:
            return
        try:
            self.narrador.reintento(turn_id or session_id)
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no se pudo apuntar el reintento")

    def al_acabar_turno(self, turn_id: str = "", session_id: str = "", **_otros) -> None:
        if self.chat_app.es_de_la_app(turn_id or session_id):
            self.chat_app.al_acabar_turno(turn_id=turn_id, session_id=session_id,
                                          interrupted=_otros.get("interrupted", False))
        if self.narrador is None:
            return
        try:
            self.narrador.cerrar(turn_id or session_id)
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no se pudo cerrar la narración")

    @staticmethod
    def _frase(tool_name, args):
        return frase_o_nombre(tool_name or "", args)

    def _narrador(self, chat: str) -> Narrador | None:
        if self.narrador is not None or self._sin_bot:
            return self.narrador
        api = self._fabrica_api(chat)
        if api is None:
            self._sin_bot = True
            logger.warning("secretaria: sin token de Telegram; no se narra")
            return None

        def adoptar():
            mensaje = _ACUSES.adoptar(chat, "")
            return int(mensaje) if mensaje and str(mensaje).isdigit() else None

        self.narrador = Narrador(api, adoptar=adoptar, **self._ajustes)
        if self._arrancar:
            self.narrador.arrancar()
        return self.narrador


class PasadasHooks:
    """Apunta cada pasada de cron (fase E): qué cron, qué pasos, cómo acabó
    y si le llegó algo a la persona (`lasecre.pasadas`). El buenos días cuenta
    luego las que no avisaron. Solo observa: nunca cambia la respuesta ni
    rompe el cron.

    Avisó si el job entrega en Telegram y la respuesta no es un silencio; lo
    que va a `local` o acaba en `[SILENT]` no le llegó."""

    def __init__(self, raiz, job_de=None, reloj=None) -> None:
        self.raiz = raiz
        self._job_de = job_de or _job_de_cron
        self._reloj = reloj or ahora_utc
        self._abiertas: dict[str, dict] = {}
        self._cerrojo = threading.Lock()

    def al_empezar(self, session_id: str = "", platform: str = "",
                   parent_session_id: str = "", **_otros) -> None:
        if platform != "cron" or parent_session_id or not session_id:
            return
        try:
            encontrado = _SESION_CRON.match(session_id)
            job = self._job_de(encontrado.group(1)) if encontrado else None
            with self._cerrojo:
                self._abiertas.setdefault(session_id, {
                    "cron": (job or {}).get("name") or (job or {}).get("id") or "un cron",
                    "job": job or {}, "inicio": self._reloj(), "pasos": [], "fallos": 0,
                    "aviso": False})
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no pude abrir la pasada del cron", exc_info=True)

    def tras_herramienta(self, session_id: str = "", tool_name: str = "", args=None,
                         status: str = "ok", **_otros) -> None:
        pasada = self._abiertas.get(session_id)
        if pasada is None:
            return
        try:
            pasada["pasos"].append(frase_o_nombre(tool_name or "", args))
            if status not in ("ok", None):
                pasada["fallos"] += 1
        except Exception:  # noqa: BLE001
            logger.warning("secretaria: no pude apuntar el paso del cron")

    def al_responder(self, response_text: str = "", session_id: str = "", **_otros) -> None:
        """`transform_llm_output`: solo mira; devuelve None siempre."""
        pasada = self._abiertas.get(session_id)
        if pasada is None:
            return None
        try:
            pasada["aviso"] = _entrega_en_telegram(pasada["job"]) and bool(
                (response_text or "").strip()) and not _es_silencio(response_text)
        except Exception:  # noqa: BLE001
            pass
        return None

    def al_acabar(self, session_id: str = "", failed: bool = False, interrupted: bool = False,
                  **_otros) -> None:
        with self._cerrojo:
            pasada = self._abiertas.pop(session_id, None)
        if pasada is None:
            return
        resultado = ("fallado" if failed else "interrumpido" if interrupted
                     else "avisado" if pasada["aviso"] else "callado")
        try:
            from lasecre import pasadas

            pasadas.apuntar(self.raiz, cron=pasada["cron"], inicio=pasada["inicio"],
                            fin=self._reloj(), pasos=pasada["pasos"],
                            fallos=pasada["fallos"], resultado=resultado,
                            aviso=pasada["aviso"])
        except Exception:  # noqa: BLE001 — sin apunte, el cron sigue igual
            logger.warning("secretaria: no pude apuntar la pasada de %s", pasada["cron"],
                           exc_info=True)


class DosFallosHooks:
    """La regla dura de M7 (`lasecre.contrato_modelo.DetectorDosFallos`): a los
    dos fallos seguidos de una tool sobre lo mismo, el resultado que ve el
    modelo lleva el aviso de escalar (`consultar_experto` o el usuario). Solo
    añade texto: nunca cambia ni tapa lo que devolvió la tool. Va la última en
    `transform_tool_result`, porque Hermes se queda con el primer texto y las
    que tapan códigos (`progreso.tapar_resultado`) tienen que ganar."""

    def __init__(self) -> None:
        from lasecre.contrato_modelo import DetectorDosFallos

        self.detector = DetectorDosFallos()

    def al_empezar_turno(self, session_id: str = "", **_otros) -> None:
        self.detector.reiniciar(session_id)

    def tras_herramienta(self, tool_name: str = "", args=None, result=None, session_id: str = "",
                         status: str | None = None, **_otros):
        try:
            escalado = self.detector.anotar(session_id, tool_name, args, result, status)
            if escalado is None or not isinstance(result, str):
                return None
            return result.rstrip() + "\n\n" + escalado.aviso()
        except Exception:  # noqa: BLE001 — avisar nunca rompe una herramienta
            logger.warning("secretaria: no pude anotar el fallo de %s", tool_name)
            return None


def _bot_de_estado(chat: str, tema: str = "") -> Telegram | None:
    """El bot del perfil hacia `chat` (y su tema). El token, del entorno o del `.env`."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not token:
        env = _env_del_perfil()
        token = leer_env(env).get("TELEGRAM_BOT_TOKEN", "") if env else ""
    if not token or not chat:
        return None
    return Telegram(token, chat, timeout_s=8, hilo=int(tema) if str(tema).isdigit() else None)


def _variable_de_sesion(nombre: str) -> str:
    try:
        from gateway.session_context import get_session_env
        return get_session_env(nombre, "") or ""
    except Exception:  # noqa: BLE001 — fuera del gateway no hay sesión
        return os.environ.get(nombre, "")


def contar_fallos(resumir):
    """Envuelve el resumen de fallos de cron de Hermes: anota y no entrega nada.

    Desde plan-secre-bark cada fallo es un evento `ci` con clave del cron: sale
    una vez a Bark y los repetidos editan «×N» en `passive`. Nunca al chat.
    """
    if getattr(resumir, "_cuenta_fallos", False):
        return resumir

    def resumen(job, error):
        nombre = (job or {}).get("name") or (job or {}).get("id") or "?"
        try:
            avisos.anotar_fallo(_rutas().raiz_estado, nombre, str(error or ""), ahora_utc())
        except Exception:  # noqa: BLE001 — sin anotar, al menos el log
            logger.warning("secretaria: no se pudo anotar el fallo del cron %s", nombre)
        logger.info("secretaria: cron %s falló; va al recuento diario", nombre)
        return ""

    resumen._cuenta_fallos = True
    return resumen


def _contar_fallos_de_cron() -> None:
    try:
        from cron import scheduler
    except Exception:  # noqa: BLE001 — fuera del gateway no hay scheduler
        return
    scheduler._summarize_cron_failure_for_delivery = contar_fallos(
        scheduler._summarize_cron_failure_for_delivery)


# --- ruido del gateway ---------------------------------------------------------

_RUIDO = (
    # También con el «⚠️ » que el gateway pone delante si la respuesta queda
    # vacía y el resultado trae el error (gateway/run.py, respuesta vacía).
    re.compile(r"^\s*(⚠️?\s*)?Operation interrupted\b"),
    re.compile(r"^\s*◐ Session automatically reset\b"),
    # Acuses de un mensaje que llega con la secre trabajando (gateway/run.py,
    # `busy_input_mode`) y la pista «First-time tip» que Hermes les pega la
    # primera vez (agent/onboarding.py). El mensaje de la persona entra igual; esto
    # solo es la confirmación. La config ya los apaga (`busy_ack_enabled`);
    # aquí queda la red por si una reinstalación o Hermes los vuelve a sacar.
    re.compile(r"^\s*⏩ Steered into current run\b"),
    re.compile(r"^\s*↪ Redirected current run\b"),
    re.compile(r"^\s*⏳ (Subagent working|Compressing context)\b.*\byour message is queued\b"),
    re.compile(r"^\s*⏳ Queued for the next turn\b"),
    re.compile(r"^\s*⚡ Interrupting current task\b"),
    re.compile(r"^\s*💡 First-time tip — I (queued|steered|redirected|just interrupted)\b"),
)


def es_ruido(texto) -> bool:
    return isinstance(texto, str) and any(r.match(texto) for r in _RUIDO)


def callar_ruido(enviar):
    """Envuelve `TelegramAdapter.send`: el ruido no sale, y Hermes cree que sí.

    De paso (2026-11-18): una entrega de cron (`metadata["job_id"]`) se marca
    `notify` para que suene, y los envíos de un turno con acuse abierto pasan
    por `_ACUSES`: la primera burbuja de pasos edita el acuse; la respuesta
    final lo borra después de salir.
    """
    if getattr(enviar, "_calla_ruido", False):
        return enviar

    async def send(self, chat_id, content, reply_to=None, metadata=None, **kwargs):
        if es_ruido(content):
            logger.info("secretaria: callado en Telegram: %s", str(content)[:60])
            from gateway.platforms.base import SendResult
            return SendResult(success=True)
        final = _es_final(metadata)
        content, opciones = _quitar_siguiente(content, final)
        if opciones:
            resultado = await send(self, chat_id, content, reply_to=reply_to, metadata=metadata,
                                   **kwargs)
            if getattr(resultado, "success", False) and getattr(resultado, "message_id", None):
                await _botones_de_siguiente(str(chat_id), str(resultado.message_id), opciones)
            return resultado
        meta = dict(metadata) if isinstance(metadata, dict) else None
        if meta and meta.pop("secre_acuse", False):
            return await enviar(self, chat_id, content, reply_to=reply_to,
                                metadata=meta or None, **kwargs)
        burbujas, pausa = _burbujas(str(chat_id), content, meta)
        content = burbujas[0]
        accion = None
        try:
            # La clase antes de marcar `notify`: una entrega de cron no es la
            # respuesta del turno en marcha y no debe borrar su acuse.
            clase = Acuses.clase(meta)
            tema = str((meta or {}).get("thread_id") or (meta or {}).get("message_thread_id") or "")
            accion = _ACUSES.al_enviar(str(chat_id), tema, clase)
        except Exception:  # noqa: BLE001 — el acuse nunca para un envío
            logger.warning("secretaria: acuse ilegible", exc_info=True)
        if meta and meta.get("job_id") and not meta.get("notify"):
            meta["notify"] = True
        resultado = None
        if accion and accion[0] == "editar":
            try:
                editado = await self.edit_message(chat_id, accion[1], content)
                if getattr(editado, "success", False):
                    from gateway.platforms.base import SendResult
                    resultado = SendResult(success=True, message_id=accion[1])
            except Exception:  # noqa: BLE001 — si no se puede editar, mensaje nuevo
                logger.debug("secretaria: no pude convertir el acuse en la burbuja", exc_info=True)
            if resultado is None:
                # Sin editar, la burbuja sale como mensaje nuevo: el acuse sobra.
                accion = ("borrar", accion[1])
        if resultado is None:
            resultado = await enviar(self, chat_id, content, reply_to=reply_to,
                                     metadata=meta if isinstance(metadata, dict) else metadata,
                                     **kwargs)
        if len(burbujas) > 1:
            resultado = await _soltar_resto(enviar, self, chat_id, burbujas[1:], meta, pausa,
                                            resultado, kwargs)
        if accion and accion[0] == "borrar":
            try:
                await self.delete_message(chat_id, accion[1])
            except Exception:  # noqa: BLE001
                pass
        return resultado

    send._calla_ruido = True
    return send


# --- respuestas en ráfaga (2026-12-04) ----------------------------------------------------
#
# Con el streaming `draft`, la respuesta final sale con un `send` marcado
# `notify` y sin `expect_edits` (`gateway/stream_consumer.py`); sin streaming,
# también con `notify` (`_mark_notify_metadata`). Eso es lo único que se
# parte: lo que se va a editar no puede ser varias burbujas, y una entrega de
# cron es un aviso, no conversación. La sesión de Hermes guarda el
# `final_response` entero, así que los evals y el historial no cambian.

# Lo que ata un mensaje al de la persona: solo la primera burbuja le responde.
_RESPUESTA_A = ("reply_to_message_id", "telegram_reply_to_message_id")
# En un tema de un chat privado el ancla elige el tema: sin ella, el adapter
# de Telegram se niega a mandar. Ahí todas las burbujas la conservan.
_TEMA_PRIVADO = ("direct_messages_topic_id", "telegram_dm_topic_reply_fallback")


def _es_respuesta_del_turno(chat: str, meta) -> bool:
    """¿Es la respuesta final de un turno en el chat privado de la persona?"""
    if not isinstance(meta, dict) or not meta.get("notify"):
        return False
    if meta.get("expect_edits") or meta.get("job_id"):
        return False
    dueno = _propietario()
    return bool(dueno) and str(chat) == str(dueno)


def _burbujas(chat: str, content, meta) -> tuple[list, float]:
    """`(burbujas, pausa)`: la respuesta en 1 a 3 burbujas si toca, o entera
    y sin la marca. Nunca rompe un envío."""
    from lasecre import rafagas

    if not isinstance(content, str):
        return [content], 0.0
    try:
        if not _es_respuesta_del_turno(chat, meta):
            return [rafagas.limpiar(content)], 0.0
        ajustes = avisos.Ajustes.leer()
        return rafagas.partir(content, activo=ajustes.rafaga), ajustes.rafaga_pausa
    except Exception:  # noqa: BLE001 — ante la duda, un solo mensaje
        logger.warning("secretaria: no pude partir la respuesta; sale entera", exc_info=True)
        return [content], 0.0


async def _soltar_resto(enviar, adaptador, chat_id, resto: list[str], meta, pausa: float,
                        primero, kwargs: dict):
    """Manda las burbujas 2.ª y 3.ª tras la primera. Si una falla, lo que
    queda sale junto en un último intento. Devuelve el resultado del último
    mensaje que salió (Hermes lo adopta como la respuesta)."""
    if not getattr(primero, "success", False):
        return primero
    meta = meta or {}
    if any(meta.get(k) for k in _TEMA_PRIVADO):
        meta_resto = dict(meta) or None
    else:
        meta_resto = {k: v for k, v in meta.items() if k not in _RESPUESTA_A} or None
    ultimo = primero
    pendientes = list(resto)
    while pendientes:
        parte = pendientes.pop(0)
        if pausa > 0:
            escribiendo = getattr(adaptador, "send_typing", None)
            if escribiendo is not None:
                try:
                    await escribiendo(chat_id, metadata=meta_resto)
                except Exception:  # noqa: BLE001 — sin «escribiendo…», igual
                    pass
            await asyncio.sleep(pausa)
        resultado = await enviar(adaptador, chat_id, parte, reply_to=None,
                                 metadata=dict(meta_resto) if meta_resto else None, **kwargs)
        if getattr(resultado, "success", False):
            ultimo = resultado
            continue
        junto = "\n\n".join([parte, *pendientes])
        resultado = await enviar(adaptador, chat_id, junto, reply_to=None,
                                 metadata=dict(meta_resto) if meta_resto else None, **kwargs)
        if getattr(resultado, "success", False):
            ultimo = resultado
        else:
            logger.warning("secretaria: parte de la respuesta en ráfaga no salió")
        break
    return ultimo


# --- siguientes pasos (fase 6) ----------------------------------------------------------
#
# La secre cierra a veces su respuesta con «SIGUIENTE: A | B»
# (`lasecre.siguientes`). Con el streaming `draft` de Telegram, la
# respuesta se escribe en un borrador animado (`send_draft`) y al acabar sale
# con un `send` normal marcado `notify` (`gateway/stream_consumer.py`); con
# el streaming por edición, la última `edit_message` lleva `finalize`. En los
# tres sitios la línea se quita del texto. En el envío final (o la edición
# final) se le ponen los botones a ese mismo mensaje con
# `editMessageReplyMarkup` por la Bot API; si Telegram no deja, salen en un
# mensaje aparte mínimo, en silencio. El texto que guarda la sesión de Hermes
# conserva la línea: así la secre sabe qué opciones dio. Con `siguientes =
# false` en `avisos.toml` la línea se quita igual y no hay botones.


def _es_final(metadata) -> bool:
    """¿Es el envío definitivo de una respuesta? (`notify` del stream, o un
    envío que nadie va a editar)."""
    meta = metadata if isinstance(metadata, dict) else {}
    return bool(meta.get("notify")) or not meta.get("expect_edits")


def _quitar_siguiente(content, final: bool):
    """`(texto, opciones)`: sin la línea `SIGUIENTE:` y, si es el final, sus
    opciones. Un texto que se queda vacío no se toca."""
    if isinstance(content, str) and not final:
        # La marca de las ráfagas no se ve ni a medias (borrador, edición).
        from lasecre import rafagas

        content = rafagas.limpiar(content)
    if not isinstance(content, str) or "sig" not in content[-400:].lower():
        return content, []
    from lasecre import siguientes

    if not final:
        limpio = siguientes.en_borrador(content)
        return (limpio if limpio.strip() else content), []
    limpio, opciones = siguientes.partir(content)
    if not limpio.strip():
        return content, []
    return limpio, opciones


def _siguientes_activos() -> bool:
    try:
        return bool(avisos.Ajustes.leer().siguientes)
    except Exception:  # noqa: BLE001 — ante la duda, sin botones
        return False


def poner_siguientes(chat: str, mensaje: str, opciones: list[str]) -> str:
    """Pone los botones de siguiente paso al mensaje `mensaje` de `chat`.

    `puestos`, `aparte` (Telegram no dejó editarlo: van en un mensaje mínimo)
    o vacío (apagado, otro chat, sin bot). Solo en el chat privado del dueño.
    Corre fuera del bucle del gateway: lee SQLite y llama a la Bot API.
    """
    from lasecre import botones, siguientes

    dueno = _propietario()
    if not opciones or not dueno or str(chat) != str(dueno) or not _siguientes_activos():
        return ""
    bot = _bot_de_estado(str(chat))
    if bot is None:
        return ""
    fichas = botones.Botones(_rutas().raiz_estado)
    ahora = ahora_utc()
    tarjeta = f"respuesta:{chat}:{mensaje}"
    teclado = siguientes.teclado(opciones, lambda texto: fichas.crear(
        botones.SIGUIENTE, tarjeta, {"texto": texto, "chat": str(chat)}, ahora))
    if teclado is None:
        return ""
    try:
        bot.poner_teclado(int(mensaje), teclado)
        return "puestos"
    except Exception:  # noqa: BLE001 — un mensaje que no se deja editar
        logger.info("secretaria: no pude poner los botones en la respuesta; van aparte")
    try:
        bot.enviar_tarjeta("¿Seguimos con algo de esto?", teclado, silencioso=True, html=False)
        return "aparte"
    except Exception:  # noqa: BLE001 — sin botones, la respuesta ya ha salido
        logger.warning("secretaria: no pude mandar los botones de siguiente", exc_info=True)
        return ""


async def _botones_de_siguiente(chat: str, mensaje: str, opciones: list[str]) -> None:
    try:
        await asyncio.to_thread(poner_siguientes, chat, mensaje, opciones)
    except Exception:  # noqa: BLE001 — la respuesta ya ha salido
        logger.warning("secretaria: los botones de siguiente fallaron", exc_info=True)


def siguientes_en_edicion(editar):
    """Envuelve `TelegramAdapter.edit_message` (el streaming por edición)."""
    if getattr(editar, "_con_siguientes", False):
        return editar

    async def edit_message(self, chat_id, message_id, content, *args, finalize=False, **kwargs):
        from lasecre import rafagas

        # Un mensaje que se edita no se parte: la marca de las ráfagas, fuera.
        content, opciones = _quitar_siguiente(rafagas.limpiar(content), bool(finalize))
        resultado = await editar(self, chat_id, message_id, content, *args, finalize=finalize,
                                 **kwargs)
        if opciones and getattr(resultado, "success", False):
            await _botones_de_siguiente(str(chat_id), str(message_id), opciones)
        return resultado

    edit_message._con_siguientes = True
    return edit_message


def siguientes_en_borrador(borrador):
    """Envuelve `TelegramAdapter.send_draft`: la línea, ni a medias."""
    if getattr(borrador, "_con_siguientes", False):
        return borrador

    async def send_draft(self, chat_id, draft_id, content, *args, **kwargs):
        content, _ = _quitar_siguiente(content, False)
        return await borrador(self, chat_id, draft_id, content, *args, **kwargs)

    send_draft._con_siguientes = True
    return send_draft


def _envolver_clase(clase) -> None:
    """Los envoltorios del adapter, una sola vez cada uno. Los de la app
    (`hacia_app_*`) van por fuera: en un turno de la app, nada llega a los
    de Telegram (ni ráfagas, ni acuses, ni botones)."""
    enviar = getattr(clase, "send", None)
    if inspect.iscoroutinefunction(enviar) and not getattr(enviar, "_calla_ruido", False):
        clase.send = callar_ruido(enviar)
    editar = getattr(clase, "edit_message", None)
    if inspect.iscoroutinefunction(editar) and not getattr(editar, "_con_siguientes", False):
        clase.edit_message = siguientes_en_edicion(editar)
    borrador = getattr(clase, "send_draft", None)
    if inspect.iscoroutinefunction(borrador) and not getattr(borrador, "_con_siguientes", False):
        clase.send_draft = siguientes_en_borrador(borrador)
    _envolver_hacia_app(clase)


def _envolver_hacia_app(clase) -> None:
    """Solo los envoltorios de la app (`hacia_app_*`), una vez cada uno. Sin
    Telegram, van en la clase del adapter del webhook."""
    for nombre, envoltorio in _HACIA_APP.items():
        original = getattr(clase, nombre, None)
        if inspect.iscoroutinefunction(original) and not getattr(original, "_hacia_app", False):
            setattr(clase, nombre, envoltorio(original))


# --- el chat de la app Secre (Ola 1) -----------------------------------------------------
#
# La app escribe en `chat.sqlite3` (`lasecre.chat_app`) por `secre-enlace-t3`,
# que despierta al gateway por la ruta `chat-app` del webhook con `{seq, uid}`.
# El plugin lee el mensaje y lo mete en la sesión DM de Telegram de la persona (la
# misma conversación, la misma memoria), con `ultimo_canal = "app"`.
#
# El canal se fija al empezar cada turno (`ChatAppHooks`, `pre_llm_call`): un
# mensaje que llega a medias por el otro lado no parte la respuesta. En un
# turno de la app, los envoltorios del adapter mandan lo que Hermes iba a
# escribir en Telegram a `POST /interno/chat/evento` del enlace (firmado con el
# secreto de la ruta `chat-app`), y a Telegram no va nada. Lo que no puede
# perderse cae también a Telegram: una petición bloqueante si la app no está
# conectada, si el puente falla o si en 10 min sigue sin contestar; un final
# si el puente falla. Un final sin la app conectada dispara un push corto.
#
# `final` y `tarjeta` se guardan aquí en `chat.sqlite3` (el enlace los lee por
# sondeo aunque el puente se caiga); `delta`, `estado` y `secreto` solo viajan
# por el bus en memoria del enlace. El token de una cajita va solo en `secreto`.

RUTA_CHAT_APP = "chat-app"
URL_PUENTE_APP = os.environ.get("SECRETARIA_PUENTE_APP",
                                "http://127.0.0.1:8649") + "/interno/chat/evento"
# Cuánto espera una petición bloqueante en la app antes de caer también a Telegram.
RESPALDO_TELEGRAM_S = 45
# Marca del evento que mete `_meter_chat_app`: el `seq` del mensaje de la app.
CHAT_APP_MARCA = "_secre_chat_app_seq"
# El chat del adapter del webhook donde entra la app en una instancia sin
# Telegram (`Secretaria._donde_meter_la_app`).
CHAT_APP_SIN_TELEGRAM = "app"
TEXTO_PUSH_CHAT = "La secre te ha contestado"
_UID_CHAT = re.compile(r"[0-9A-Za-z-]{8,64}")
_APP: "CanalApp | None" = None
# La tarea del navegador que ve la app (`lasecre.tareas_navegador`): una por gateway.
_TAREAS_NAV = None
# El motor de los triggers v1 (`lasecre.triggers.Motor`), uno por gateway.
_MOTOR = None


def _al_publicar_tarea(datos) -> None:
    """Una tarea del navegador cambió: el motor lo anota (trigger `tarea`) y, si
    pasa de dos minutos, la secre propone avisar al acabar. Nunca lanza."""
    try:
        if _MOTOR is not None:
            _MOTOR.anotar_tarea(datos)
        app = _APP
        if app is not None:
            from lasecre import propuestas

            propuestas.tarea_en_curso(app.raiz, datos)
    except Exception:  # noqa: BLE001 — una propuesta nunca rompe la tarea
        logger.debug("secretaria: no pude anotar la tarea para los triggers", exc_info=True)


class SaludModeloHooks:
    """Cómo fue la última llamada del turno al modelo (`caidas.anotar_modelo`):
    `bien`, `respaldo` (contestó otro que el de `model.default`: el
    `fallback_model` de Hermes) o `mal`. Lo enseña la app en «Tu ordenador»."""

    def __init__(self, raiz, principal: str = "") -> None:
        self.raiz = raiz
        self.principal = principal

    def _anotar(self, estado: str, detalle: str = "") -> None:
        try:
            from lasecre import caidas

            caidas.anotar_modelo(self.raiz, estado, detalle)
        except Exception:  # noqa: BLE001 — nunca rompe un turno
            logger.debug("secretaria: no pude anotar la salud del modelo", exc_info=True)

    def tras_llamada(self, model: str = "", **_otros) -> None:
        respaldo = bool(self.principal and model and model != self.principal)
        self._anotar("respaldo" if respaldo else "bien",
                     "Va con el modelo de respaldo" if respaldo else "")

    def tras_error(self, **_otros) -> None:
        self._anotar("mal")


def _modelo_principal() -> str:
    """`model.default` del config.yaml del perfil, o "" si no se puede leer."""
    casa = os.environ.get("HERMES_HOME")
    if not casa:
        return ""
    try:
        texto = (Path(casa) / "config.yaml").read_text(encoding="utf-8")
    except OSError:
        return ""
    hallado = re.search(r"^model:\s*\n(?:[ \t]+.*\n)*?[ \t]+default:\s*[\"']?([^\"'\n#]+)", texto, re.M)
    return hallado.group(1).strip() if hallado else ""


class PropuestasHooks:
    """`post_tool_call`: un correo que espera respuesta, un plazo o un evento nuevo
    traen su propuesta de vigilar (`lasecre.propuestas`). Sin modelo; nunca lanza."""

    def __init__(self, raiz) -> None:
        self.raiz = raiz

    def tras_herramienta(self, tool_name: str = "", args=None, result=None,
                         status: str | None = None, **_otros) -> None:
        try:
            from lasecre import propuestas

            propuestas.tras_herramienta(self.raiz, tool_name, args, result, status)
        except Exception:  # noqa: BLE001
            logger.debug("secretaria: no pude proponer tras %s", tool_name, exc_info=True)
_PARAR_APP = re.compile(r"nav-[0-9A-Za-z-]{1,40}|actual")


def _tareas_navegador():
    """El registro de la tarea del navegador: publica por el `_APP` de ese
    momento y fotografía la pestaña en su `raiz`."""
    global _TAREAS_NAV
    if _TAREAS_NAV is None:
        from lasecre.tareas_navegador import TareasNavegador, capturar_pestana

        def publicar(tipo, datos):
            app = _APP
            if tipo == "tarea":
                _al_publicar_tarea(datos)
            if (app and tipo == "tarea" and datos.get("estado") == "trabajando"
                    and datos.get("fase_web") in ("consulta", "acceso") and (datos.get("paso_actual") or {}).get("resultado") == "ok"):
                from lasecre.control_web import Pestana, Rechazo, huella
                try:
                    p = Pestana(app.raiz)
                    if p.tab and datos.get("origen"):
                        datos = {**datos, "pestana": huella(p.tab),
                                 "capacidades": {**datos["capacidades"], "tomar_control": True}}
                except (OSError, Rechazo):
                    pass
            return app._publicar(tipo, datos) if app is not None else None

        def capturar(pestana):
            app = _APP
            return capturar_pestana(app.raiz, pestana) if app is not None else None

        _TAREAS_NAV = TareasNavegador(publicar, capturar=capturar)
    return _TAREAS_NAV


def _montar_triggers(ctx, secretaria) -> None:
    """Los triggers v1: el motor en el vigilante y las propuestas tras cada
    herramienta. Si algo falla al montarlos, la secre arranca sin ellos."""
    global _MOTOR
    try:
        from lasecre import triggers

        raiz = secretaria.rutas.raiz_estado
        _MOTOR = triggers.Motor(raiz, secretaria.almacen,
                                emitir=lambda evento: secretaria.repartidor().emitir(evento),
                                fuentes=triggers.Fuentes.reales(raiz), reloj=ahora_utc)
        secretaria.vigilante.motor = _MOTOR
        ctx.register_hook("post_tool_call", PropuestasHooks(raiz).tras_herramienta)
        salud = SaludModeloHooks(raiz, _modelo_principal())
        ctx.register_hook("post_api_request", salud.tras_llamada)
        ctx.register_hook("api_request_error", salud.tras_error)
    except Exception:  # noqa: BLE001
        logger.warning("secretaria: los triggers no se han montado", exc_info=True)


def _parada_del_webhook_chat_app(usuario: str, payload) -> str | None:
    """El id de `{parar}` si el evento es una parada de la ruta `chat-app`; `""`
    si lo es pero viene mal; None si no es una parada."""
    if usuario != f"webhook:{RUTA_CHAT_APP}" or not isinstance(payload, dict) \
            or "parar" not in payload:
        return None
    ident = payload.get("parar")
    return ident if isinstance(ident, str) and _PARAR_APP.fullmatch(ident) else ""


def secreto_chat_app() -> bytes | None:
    """El secreto de la ruta `chat-app` del webhook del perfil (el mismo que
    usa el enlace para despertar al gateway). None si no está."""
    try:
        ruta = Path(os.environ.get("HERMES_HOME", "")) / "webhook_subscriptions.json"
        valor = json.loads(ruta.read_text(encoding="utf-8"))[RUTA_CHAT_APP]["secret"]
        return valor.encode() if isinstance(valor, str) and valor else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def publicar_en_app(tipo: str, datos: dict, *, url: str | None = None,
                    secreto: bytes | None = None, timeout: float = 3.0) -> dict | None:
    """`POST /interno/chat/evento` del enlace, firmado. La respuesta
    (`{"ok", "conectados"}`) o None si no hay secreto, no responde o lo
    rechaza. Nunca escribe en el log lo que manda."""
    import hashlib
    import hmac

    secreto = secreto if secreto is not None else secreto_chat_app()
    if not secreto:
        logger.warning("secretaria: sin secreto de la ruta chat-app; la app no se entera")
        return None
    cuerpo = json.dumps({"tipo": tipo, "datos": datos}, ensure_ascii=False).encode()
    marca = str(int(time.time()))
    firma = hmac.new(secreto, marca.encode() + b"." + cuerpo, hashlib.sha256).hexdigest()
    peticion = urllib.request.Request(
        url or URL_PUENTE_APP, data=cuerpo, method="POST",
        headers={"Content-Type": "application/json", "X-Secre-Marca": marca,
                 "X-Secre-Firma": firma})
    try:
        with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
            datos_ = json.loads(respuesta.read() or b"{}")
        return datos_ if isinstance(datos_, dict) and datos_.get("ok") else None
    except Exception as fallo:  # noqa: BLE001 — el error podría citar el cuerpo
        logger.info("secretaria: el puente de la app no respondió (%s)", type(fallo).__name__)
        return None


def push_de_respuesta(seq: int) -> dict:
    """El push corto de «ya te he contestado»: sin nada de la respuesta."""
    return {"title": "La secre", "body": TEXTO_PUSH_CHAT, "markdown": TEXTO_PUSH_CHAT,
            "group": "chat", "level": "active", "id": f"chat-{int(seq)}",
            "aviso": f"chat:{int(seq)}"}


def _push_contestada(seq: int) -> bool:
    """El push por APNs a la app emparejada. False si no hay app o falla."""
    try:
        from lasecre import canales

        canal = canales.CanalApns(_rutas().raiz_estado)
        if not canal.disponible:
            return False
        canal.enviar(push_de_respuesta(seq))
        return True
    except Exception as fallo:  # noqa: BLE001 — la respuesta ya está en el diario
        logger.warning("secretaria: el push de la respuesta no salió (%s)", type(fallo).__name__)
        return False


# El cursor que Hermes pone al final de un mensaje en curso con `transport:
# edit` (`gateway/stream_consumer.py`). En la app no se pinta: va fuera.
CURSOR_STREAMING = "▉"


def _texto_en_curso(content: str) -> str:
    from lasecre import rafagas, siguientes

    texto = rafagas.limpiar(content)
    if texto.rstrip().endswith(CURSOR_STREAMING):
        texto = texto.rstrip()[:-len(CURSOR_STREAMING)].rstrip()
    if "sig" in texto[-400:].lower():
        limpio = siguientes.en_borrador(texto)
        texto = limpio if limpio.strip() else texto
    return _sin_lineas_en_blanco_delante(texto)


def _sin_lineas_en_blanco_delante(texto: str) -> str:
    """Tras una herramienta, Hermes empieza el texto nuevo con «\n\n». En la
    app sobra; la sangría de la primera línea con texto se queda."""
    return _BLANCAS_DELANTE.sub("", texto)


_BLANCAS_DELANTE = re.compile(r"\A(?:[ \t]*\n)+")


def _texto_final(content: str) -> tuple[str, list[str]]:
    from lasecre import rafagas, siguientes

    texto = _sin_lineas_en_blanco_delante(rafagas.limpiar(content))
    if "sig" in texto[-400:].lower():
        limpio, opciones = siguientes.partir(texto)
        if limpio.strip():
            return limpio, opciones
    return texto, []


class CanalApp:
    """Por dónde habla la persona (`ultimo_canal`) y el destino fijado de cada turno.

    `publicar(tipo, datos) -> {"ok", "conectados"} | None` es el puente al
    enlace; `push(seq)`, el aviso de «te he contestado»; `lanzar(tarea)`, cómo
    se lanza el push sin frenar el envío.
    """

    def __init__(self, raiz, *, publicar=None, push=None, lanzar=None) -> None:
        self.raiz = Path(raiz)
        self._publicar = publicar or publicar_en_app
        self._push = push or _push_contestada
        self._lanzar = lanzar or (lambda tarea: threading.Thread(
            target=tarea, name="secre-app-push", daemon=True).start())
        self._cerrojo = threading.Lock()
        self._ultimo: dict[str, str] = {}
        self._turnos: dict[str, dict] = {}
        self._mensajes = 0

    # canal y turno ---------------------------------------------------------------

    def marcar(self, chat, canal: str) -> None:
        with self._cerrojo:
            self._ultimo[str(chat)] = "app" if canal == "app" else "telegram"

    def canal(self, chat) -> str:
        with self._cerrojo:
            return self._ultimo.get(str(chat), "telegram")

    def empezar_turno(self, chat, turno: str) -> str:
        """Fija el destino del turno con el último canal. Idempotente por turno."""
        chat = str(chat)
        with self._cerrojo:
            actual = self._turnos.get(chat)
            if actual is not None and turno and actual["turno"] == turno:
                return actual["destino"]
            destino = self._ultimo.get(chat, "telegram")
            self._turnos[chat] = _turno_nuevo(turno or uuid.uuid4().hex[:12], destino)
            return destino

    def destino(self, chat) -> str:
        """El del turno fijado; sin turno todavía, el último canal."""
        chat = str(chat)
        with self._cerrojo:
            actual = self._turnos.get(chat)
            return actual["destino"] if actual else self._ultimo.get(chat, "telegram")

    def _turno(self, chat: str) -> dict:
        actual = self._turnos.get(chat)
        if actual is None:
            actual = self._turnos[chat] = _turno_nuevo(uuid.uuid4().hex[:12],
                                                       self._ultimo.get(chat, "telegram"))
        return actual

    def id_mensaje(self) -> str:
        with self._cerrojo:
            self._mensajes += 1
            return f"app-{self._mensajes}"

    # lo que sale --------------------------------------------------------------------

    def delta(self, chat, content: str) -> None:
        """Texto acumulado de un borrador o una edición, a la app.

        El segmento (`turno` + `n`: lo que va entre dos `final` del turno) va
        entero en `completo`, para que la app lo sustituya y no se
        desincronice si Hermes reescribe el borrador. `texto` es solo lo nuevo
        (vacío si se reescribió): lo que suma la build que no lee `completo`."""
        from lasecre.chat_app import tapar_tokens

        texto = _texto_en_curso(content)
        with self._cerrojo:
            turno = self._turno(str(chat))
            previo = turno["texto"]
            cerrado = turno["cerrado"]
            if not texto.strip() or texto == previo:
                return
            if not turno["abierto"] and cerrado is not None and texto == cerrado["texto"]:
                return  # el eco del segmento recién cerrado (Hermes quita el cursor)
            turno["texto"], turno["abierto"] = texto, True
            ident, n = turno["turno"], turno["n"] + 1
        nuevo = texto[len(previo):] if texto.startswith(previo) else ""
        self._publicar("delta", {"turno": ident, "n": n, "segmento": f"{ident}:{n}",
                                 "texto": tapar_tokens(nuevo), "completo": tapar_tokens(texto)})

    def estado(self, chat, herramienta: str, args=None) -> None:
        """El paso en curso: la etiqueta cerrada de la app («Buscando en
        internet: «…»»), nunca el nombre crudo ni los argumentos enteros."""
        from lasecre.narracion import etiqueta_app

        with self._cerrojo:
            ident = self._turno(str(chat))["turno"]
        self._publicar("estado", {"turno": ident, "herramienta": str(herramienta or "")[:80],
                                  "paso": etiqueta_app(herramienta, args)[:160]})

    def final(self, chat, content: str, mensaje: str | None = None) -> bool:
        """La respuesta, al diario y a la app. False si Telegram tiene que
        llevarla también (el diario o el puente fallaron).

        Idempotente por segmento: con `transport: draft`, Hermes cierra con
        `send(expect_edits, notify)` y luego otra vez con
        `edit_message(<ese mensaje>, finalize=True)` y el mismo texto
        (`gateway/stream_consumer.py`). Sin un delta entre medias, un cierre
        con el mismo texto o sobre el mismo `mensaje` ya está entregado: True
        y nada más (tampoco a Telegram si el primero cayó allí)."""
        from lasecre.chat_app import DiarioChat

        texto, opciones = _texto_final(content)
        with self._cerrojo:
            turno = self._turno(str(chat))
            cerrado = turno["cerrado"]
            if cerrado is not None and not turno["abierto"] and (
                    texto == cerrado["texto"] or (mensaje and mensaje in cerrado["mensajes"])):
                if mensaje:
                    cerrado["mensajes"].add(mensaje)
                return True
            turno["n"] += 1
            turno["texto"], turno["abierto"] = "", False
            turno["cerrado"] = {"texto": texto, "mensajes": {mensaje} if mensaje else set()}
            ident, n = turno["turno"], turno["n"]
        segmento = f"{ident}:{n}"
        try:
            diario = DiarioChat(self.raiz)
            registro = diario.registrar_salida("final", {"texto": texto, "turno": ident, "n": n},
                                               uid=f"final-{ident}-{n}")
            siguiente = None
            if opciones:
                siguiente = diario.registrar_salida(
                    "tarjeta", {"clase": "siguiente", "opciones": opciones, "turno": ident,
                                "n": n},
                    uid=f"siguiente-{ident}-{n}")
        except Exception as fallo:  # noqa: BLE001 — sin diario, por Telegram
            logger.warning("secretaria: no pude guardar la respuesta de la app (%s)",
                           type(fallo).__name__)
            return False
        respuesta = self._publicar("final", {**registro, "turno": ident, "segmento": segmento})
        if siguiente is not None:
            self._publicar("tarjeta", {**siguiente, "turno": ident, "segmento": segmento})
        if respuesta is None:
            return False
        from lasecre import apns
        if not respuesta.get("conectados") or apns.activo_naru(self.raiz):
            seq = registro["seq"]
            self._lanzar(lambda: self._push(seq))
        return True

    def tarjeta(self, chat, payload: dict, uid: str) -> dict | None:
        """Una tarjeta (necesito, aprobación) al diario y a la app. La
        respuesta del puente, o None si falló algo."""
        from lasecre.chat_app import DiarioChat

        with self._cerrojo:
            ident = self._turno(str(chat))["turno"]
        try:
            registro = DiarioChat(self.raiz).registrar_salida(
                "tarjeta", {**payload, "turno": ident}, uid=uid)
        except Exception as fallo:  # noqa: BLE001
            logger.warning("secretaria: no pude guardar la tarjeta de la app (%s)",
                           type(fallo).__name__)
            return None
        return self._publicar("tarjeta", {**registro, "turno": ident})

    def secreto(self, chat, datos: dict) -> dict | None:
        """El canal lateral de una cajita: solo por el bus, nunca al diario."""
        with self._cerrojo:
            ident = self._turno(str(chat))["turno"]
        return self._publicar("secreto", {**datos, "turno": ident})


def _turno_nuevo(turno: str, destino: str) -> dict:
    """`texto`: el del segmento en curso; `n`: segmentos cerrados; `abierto`:
    llegó texto desde el último `final`; `cerrado`: ese último `final`."""
    return {"turno": turno, "destino": destino, "texto": "", "n": 0, "abierto": False,
            "cerrado": None}


def _resultado_app(mensaje: str | None = None):
    try:
        from gateway.platforms.base import SendResult
        return SendResult(success=True, message_id=mensaje)
    except Exception:  # noqa: BLE001 — fuera del gateway
        return types.SimpleNamespace(success=True, message_id=mensaje)


def _al_app(chat_id, metadata=None) -> "CanalApp | None":
    """El canal de la app si este envío es de un turno de la app."""
    app = _APP
    meta = metadata if isinstance(metadata, dict) else {}
    if app is None or meta.get("job_id") or meta.get("secre_acuse"):
        return None
    return app if app.destino(str(chat_id)) == "app" else None


def hacia_app_en_envio(enviar):
    """`send`: en un turno de la app, borrador → `delta`, respuesta → `final`.
    Un envío marcado `notify: False` (el eco de lo compartido) sigue a Telegram."""
    if getattr(enviar, "_hacia_app", False):
        return enviar

    async def send(self, chat_id, content, reply_to=None, metadata=None, **kwargs):
        app = _al_app(chat_id, metadata)
        meta = metadata if isinstance(metadata, dict) else {}
        if app is None or not isinstance(content, str) or meta.get("notify") is False:
            return await enviar(self, chat_id, content, reply_to=reply_to, metadata=metadata,
                                **kwargs)
        if meta.get("expect_edits") and not meta.get("notify"):
            await asyncio.to_thread(app.delta, chat_id, content)
            return _resultado_app(app.id_mensaje())
        mensaje = app.id_mensaje()
        if await asyncio.to_thread(app.final, chat_id, content, mensaje):
            return _resultado_app(mensaje)
        return await enviar(self, chat_id, content, reply_to=reply_to, metadata=metadata,
                            **kwargs)

    send._hacia_app = True
    send._calla_ruido = getattr(enviar, "_calla_ruido", False)
    send._interior = enviar
    return send


def hacia_app_en_edicion(editar):
    """`edit_message`: el streaming por edición de un turno de la app."""
    if getattr(editar, "_hacia_app", False):
        return editar

    async def edit_message(self, chat_id, message_id, content, *args, finalize=False, **kwargs):
        de_app = str(message_id).startswith("app-")
        app = _al_app(chat_id) or (_APP if de_app else None)
        if app is None or not isinstance(content, str):
            if de_app:
                return _resultado_app(str(message_id))
            return await editar(self, chat_id, message_id, content, *args, finalize=finalize,
                                **kwargs)
        if not finalize:
            await asyncio.to_thread(app.delta, chat_id, content)
            return _resultado_app(str(message_id))
        if await asyncio.to_thread(app.final, chat_id, content, str(message_id)):
            return _resultado_app(str(message_id))
        interior = getattr(type(self).send, "_interior", None)
        if de_app and interior is not None:
            return await interior(self, chat_id, content, metadata={"notify": True})
        return await editar(self, chat_id, message_id, content, *args, finalize=finalize,
                            **kwargs)

    edit_message._hacia_app = True
    edit_message._con_siguientes = getattr(editar, "_con_siguientes", False)
    return edit_message


def hacia_app_en_borrador(borrador):
    """`send_draft`: en un turno de la app, `delta`."""
    if getattr(borrador, "_hacia_app", False):
        return borrador

    async def send_draft(self, chat_id, draft_id, content, *args, **kwargs):
        app = _al_app(chat_id)
        if app is None or not isinstance(content, str):
            return await borrador(self, chat_id, draft_id, content, *args, **kwargs)
        await asyncio.to_thread(app.delta, chat_id, content)
        return _resultado_app()

    send_draft._hacia_app = True
    send_draft._con_siguientes = getattr(borrador, "_con_siguientes", False)
    return send_draft


def hacia_app_en_escribiendo(escribiendo):
    """`send_typing`: el «escribiendo…» no sale en un turno de la app."""
    if getattr(escribiendo, "_hacia_app", False):
        return escribiendo

    async def send_typing(self, chat_id, *args, **kwargs):
        if _al_app(chat_id) is not None:
            return None
        return await escribiendo(self, chat_id, *args, **kwargs)

    send_typing._hacia_app = True
    return send_typing


def hacia_app_en_borrado(borrar):
    """`delete_message`: un mensaje de la app (`app-…`) no existe en Telegram."""
    if getattr(borrar, "_hacia_app", False):
        return borrar

    async def delete_message(self, chat_id, message_id, *args, **kwargs):
        if str(message_id).startswith("app-"):
            return True
        return await borrar(self, chat_id, message_id, *args, **kwargs)

    delete_message._hacia_app = True
    return delete_message


def sin_cerrar_la_sesion_de_la_app(completar):
    """`on_processing_complete` del webhook: no cierra la sesión del chat de
    la app (`CHAT_APP_SIN_TELEGRAM`).

    Hermes cierra la sesión de cada entrega del webhook al acabar su ejecución
    (`gateway/platforms/webhook.py`, `_end_webhook_session`: cada entrega
    lleva su `delivery_id` en la clave). El chat de la app es uno fijo, como
    el DM de Telegram en la caja de la persona: cerrada, el mensaje siguiente abría
    una sesión nueva y el modelo no recordaba el anterior. Abierta, la
    reutiliza `SessionStore.get_or_create_session` con su política de reinicio
    de siempre. Las demás rutas del webhook se cierran como antes."""
    if getattr(completar, "_hacia_app", False):
        return completar

    async def on_processing_complete(self, event, outcome, *args, **kwargs):
        fuente_ = getattr(event, "source", None)
        if str(getattr(fuente_, "chat_id", "") or "") == CHAT_APP_SIN_TELEGRAM:
            return None
        return await completar(self, event, outcome, *args, **kwargs)

    on_processing_complete._hacia_app = True
    return on_processing_complete


_HACIA_APP = {"send": hacia_app_en_envio, "edit_message": hacia_app_en_edicion,
              "send_draft": hacia_app_en_borrador, "send_typing": hacia_app_en_escribiendo,
              "delete_message": hacia_app_en_borrado,
              "on_processing_complete": sin_cerrar_la_sesion_de_la_app}


def _del_webhook_chat_app(usuario: str, payload) -> tuple[int, str] | None:
    """`(seq, uid)` si el evento es de la ruta `chat-app` del webhook."""
    if usuario != f"webhook:{RUTA_CHAT_APP}" or not isinstance(payload, dict):
        return None
    seq, uid = payload.get("seq"), payload.get("uid")
    if isinstance(seq, bool) or not isinstance(seq, int) or seq <= 0:
        return None
    if not isinstance(uid, str) or not _UID_CHAT.fullmatch(uid):
        return None
    return seq, uid


def _medios_de_entrada(registro: dict, raiz) -> list[tuple[str, str]]:
    """`(ruta, tipo)` de los adjuntos de una entrada de la app que siguen en disco.
    La ruta la resuelve `chat_adjuntos` por el `id`: el diario no guarda rutas."""
    from lasecre import chat_adjuntos

    almacen, medios = chat_adjuntos.Adjuntos(raiz), []
    for a in registro.get("adjuntos") or []:
        ficha = almacen.resolver(a.get("id")) if isinstance(a, dict) else None
        if ficha is not None:
            medios.append((str(ficha["ruta"]), ficha["tipo"]))
    return medios


def _tipo_de_medios(medios: list[tuple[str, str]]) -> str:
    """El `MessageType` del mensaje: imágenes → PHOTO, una nota de audio → VOICE,
    lo demás → DOCUMENT (Hermes mira además el tipo de cada adjunto)."""
    from lasecre import chat_adjuntos

    clases = {chat_adjuntos.clase_de(t) for _, t in medios}
    if "imagen" in clases:
        return "PHOTO"
    if clases == {"audio"}:
        return "VOICE"
    return "DOCUMENT"


def _texto_de_entrada(registro: dict) -> str:
    texto = str(registro.get("texto") or "")
    nombres = [str(a.get("nombre")) for a in registro.get("adjuntos") or []
               if isinstance(a, dict) and a.get("nombre")]
    if nombres:
        texto += "\n\n[Adjuntos desde la app: " + ", ".join(nombres)[:300] + "]"
    return texto


def _leer_conexiones() -> dict:
    from lasecre import conexiones

    return conexiones.leer()


class ChatAppHooks:
    """Fija el destino de cada turno del chat de la persona y manda el paso en
    curso a la app (su etiqueta cerrada, `narracion.etiqueta_app`).

    Con Telegram lo llama `Narracion` desde sus `pre_llm_call` y
    `pre_tool_call`: así el canal se fija antes de que salga nada del turno.
    Sin Telegram (`sin_telegram`, una instancia nueva) se registra solo y su
    chat es el fijo de la app. `app=None`: el `_APP` del plugin."""

    def __init__(self, propietario: int, app: "CanalApp | None" = None, leer_sesion=None,
                 sin_telegram: bool = False, leer_conexiones=None, reloj=None) -> None:
        from lasecre.contexto_turno import ContextoDelTurno

        self.propietario = propietario
        self._app = app
        self._leer_sesion = leer_sesion or _variable_de_sesion
        self.sin_telegram = sin_telegram
        self._turnos_app: dict[str, str] = {}
        self._leer_conexiones = leer_conexiones or _leer_conexiones
        self._reloj = reloj or ahora_utc
        self._contexto = ContextoDelTurno()

    @property
    def app(self) -> "CanalApp | None":
        return self._app if self._app is not None else _APP

    def es_de_la_app(self, turno: str) -> bool:
        return bool(turno) and turno in self._turnos_app

    def _chat(self) -> str:
        chat = self._leer_sesion("HERMES_SESSION_CHAT_ID")
        tipo = self._leer_sesion("HERMES_SESSION_CHAT_TYPE")
        if self.sin_telegram:
            return chat if chat == CHAT_APP_SIN_TELEGRAM else ""
        if tipo != "dm" or not self.propietario or chat != str(self.propietario):
            return ""
        return chat

    def al_empezar_turno(self, turn_id: str = "", session_id: str = "", platform: str = "",
                         parent_session_id: str = "", user_message: str = "",
                         **_otros) -> str:
        """El destino fijado (`app` o `telegram`), o vacío si no es un turno
        del chat privado de la persona."""
        try:
            app = self.app
            if app is None or parent_session_id:
                return ""
            if platform == "webhook":
                chat = self._leer_sesion("HERMES_SESSION_CHAT_ID")
                if chat != CHAT_APP_SIN_TELEGRAM or app.canal(chat) != "app":
                    return ""
            elif platform == "telegram" or self.sin_telegram:
                chat = self._chat()
            else:
                return ""
            if not chat:
                return ""
            turno = turn_id or session_id
            destino = app.empezar_turno(chat, turno)
            if destino == "app" and turno:
                self._turnos_app[turno] = chat
                while len(self._turnos_app) > 50:
                    self._turnos_app.pop(next(iter(self._turnos_app)))
                self._navegador("abrir_turno", turno, user_message or "")
            else:
                self._turnos_app.pop(turno, None)
            return destino
        except Exception:  # noqa: BLE001 — sin destino, Telegram como siempre
            logger.warning("secretaria: no pude fijar el canal del turno", exc_info=True)
            return ""

    def contexto(self, destino: str, user_message: str = "") -> dict | None:
        """El contexto del turno (`lasecre.contexto_turno`): el canal al
        final y, si se pregunta o cambió lo que falla, las conexiones. Va en el
        mensaje, nunca en el system: el prefijo fijo no cambia entre turnos."""
        from lasecre.contexto_turno import ContextoDelTurno, linea_canal

        try:
            filas = self._leer_conexiones()
        except Exception:  # noqa: BLE001 — sin inventario, el canal llega igual
            logger.warning("secretaria: no pude leer las conexiones para el turno")
            linea = linea_canal(destino)
            return {"context": linea} if linea else None
        try:
            texto = self._contexto.contexto(destino, user_message if isinstance(
                user_message, str) else "", filas, self._reloj())
        except Exception:  # noqa: BLE001 — nunca rompe un turno
            logger.warning("secretaria: no pude montar el contexto del turno", exc_info=True)
            self._contexto = ContextoDelTurno()
            texto = linea_canal(destino)
        from lasecre.control_web import pide_control
        if destino == "app" and isinstance(user_message, str) and pide_control(user_message):
            texto = (texto or "") + ("\nNico quiere controlar la web en Naru. Usa web_abrir y espera el traspaso. "
                                     "Al volver, llama a web_estado para leer la página elegida antes de responder. "
                                     "Si requiere acceso utiliza web_login y sigue la petición segura de 2FA. "
                                     "Devolver el control no aprueba ninguna acción.")
        return {"context": texto} if texto else None

    def contexto_del_turno(self, user_message: str = "", **turno) -> dict | None:
        """`pre_llm_call` de una instancia sin Telegram: fija el destino y
        devuelve el contexto (registrar `al_empezar_turno` tal cual pegaba su
        «app» al mensaje: Hermes toma un `str` como contexto)."""
        return self.contexto(self.al_empezar_turno(user_message=user_message, **turno), user_message)

    def antes_de_herramienta(self, tool_name: str = "", args=None, turn_id: str = "",
                             session_id: str = "", **_otros) -> None:
        try:
            chat = self._turnos_app.get(turn_id or session_id)
            app = self.app
            if chat and app is not None and app.destino(chat) == "app":
                from lasecre.control_web import esperar_devolucion
                from lasecre.tareas_navegador import navegador_de
                nombre = args.get("name") if tool_name == "tool_call" and isinstance(args, dict) else tool_name
                if (navegador_de(tool_name, args) is not None or str(nombre).startswith("mcp__cua__")
                        or str(nombre).endswith(("pedir_dato", "pedir_secreto", "paso_ejecutar", "cua_actuar", "cua_secuencia"))):
                    bloqueo = esperar_devolucion(app.raiz, _tareas_navegador().activa())
                    if bloqueo:
                        return bloqueo
                app.estado(chat, tool_name, args)
                self._navegador("empezar_paso", turn_id or session_id, tool_name, args)
        except Exception:  # noqa: BLE001 — un observador nunca bloquea
            logger.debug("secretaria: no pude mandar el paso a la app", exc_info=True)
        return None

    def tras_herramienta(self, tool_name: str = "", turn_id: str = "", session_id: str = "",
                         status: str = "ok", **_otros) -> None:
        if self.es_de_la_app(turn_id or session_id):
            args = _otros.get("args")
            if tool_name == "tool_call" and isinstance(args, dict):
                tool_name = args.get("name", "")
            self._navegador("acabar_paso", turn_id or session_id, str(tool_name or ""),
                            ok=status in ("ok", None), resultado=_otros.get("result"))
            if tool_name == "mcp__secretaria__web_abrir" and self.app is not None:
                from lasecre.control_web import ofrecer_control
                ofrecer_control(self.app.raiz, _tareas_navegador())

    def al_acabar_turno(self, turn_id: str = "", session_id: str = "", interrupted=False,
                        **_otros) -> None:
        if self.es_de_la_app(turn_id or session_id):
            if not interrupted and self.app is not None:
                from lasecre.control_web import abandonada, esperar_devolucion
                registro = _tareas_navegador()
                tarea = registro.activa()
                esperar_devolucion(self.app.raiz, tarea)
                if tarea and abandonada(self.app.raiz, tarea["id"]):
                    registro.parar(tarea["id"])
            self._navegador("cerrar_turno", turn_id or session_id,
                            interrumpido=bool(interrupted))

    @staticmethod
    def _navegador(que: str, *args, **kwargs) -> None:
        """La tarea del navegador (`tareas_navegador`); nunca rompe un turno."""
        try:
            getattr(_tareas_navegador(), que)(*args, **kwargs)
        except Exception:  # noqa: BLE001
            logger.debug("secretaria: el navegador de la app falló en %s", que, exc_info=True)


# --- los avisos activos en el turno (plan-secre-bark, punto 5) --------------------------


class EventosHooks:
    """`pre_llm_call`: si la persona escribe sin tocar «Hablar con la secre», una
    línea con los 3-5 avisos activos más recientes (≤ 400 caracteres), por si
    habla de uno. Solo en su chat privado, sin subagentes, crons ni comandos,
    y solo de las últimas 24 horas. Nunca rompe un turno."""

    MAXIMO = 5
    VENTANA = timedelta(hours=24)

    def __init__(self, propietario: int, raiz_estado: Path, leer_sesion=None, reloj=None) -> None:
        self.propietario = propietario
        self.raiz = Path(raiz_estado)
        self._leer_sesion = leer_sesion or _variable_de_sesion
        self._reloj = reloj or ahora_utc

    def al_empezar_turno(self, platform: str = "", parent_session_id: str = "",
                         user_message: str = "", **_otros):
        try:
            if platform != "telegram" or parent_session_id or not self.propietario:
                return None
            if self._leer_sesion("HERMES_SESSION_CHAT_TYPE") != "dm" or \
                    self._leer_sesion("HERMES_SESSION_CHAT_ID") != str(self.propietario):
                return None
            texto = (user_message or "").strip()
            if not texto or texto.startswith("/") or "[La persona viene del aviso ev_" in texto:
                return None
            from lasecre import eventos

            filas = eventos.Libro(self.raiz).recientes(
                self.MAXIMO, desde=self._reloj() - self.VENTANA)
            linea = eventos.linea_activos(filas)
            return {"context": linea} if linea else None
        except Exception:  # noqa: BLE001 — nunca rompe un turno
            logger.warning("secretaria: no pude leer los avisos activos", exc_info=True)
            return None


class HilosDelTurno:
    """`pre_llm_call`: «Esperan / Trabajando / Fallaron» de T3 (≤ 600
    caracteres, `panorama-t3.json` de hace menos de 5 minutos) solo si el
    mensaje nombra un proyecto o alias del índice o habla de hilos, T3, repos,
    PR, código, ramas, deploy o «cómo va». Va en el turno, nunca en el system
    (no rompe la caché), y con el mismo filtro que `EventosHooks`: solo el
    chat privado de la persona, sin subagentes ni comandos. Nunca rompe un turno."""

    def __init__(self, propietario: int, raiz_estado: Path, leer_sesion=None, reloj=None,
                 fichas=None) -> None:
        self.propietario = propietario
        self.raiz = Path(raiz_estado)
        self._leer_sesion = leer_sesion or _variable_de_sesion
        self._reloj = reloj or ahora_utc
        self._fichas = fichas

    def _nombres_del_indice(self) -> list[str]:
        t3 = _t3()
        if self._fichas is None and t3 is None:
            return []
        fichas = self._fichas if self._fichas is not None else \
            t3.mapa_proyectos.leer(t3.preferencias.ruta())
        return [n for f in fichas if f.estado in ("activo", "parado") for n in (f.clave, *f.alias)]

    def al_empezar_turno(self, platform: str = "", parent_session_id: str = "",
                         user_message: str = "", **_otros):
        try:
            if platform != "telegram" or parent_session_id or not self.propietario:
                return None
            if self._leer_sesion("HERMES_SESSION_CHAT_TYPE") != "dm" or \
                    self._leer_sesion("HERMES_SESSION_CHAT_ID") != str(self.propietario):
                return None
            texto = (user_message or "").strip()
            if not texto or texto.startswith("/"):
                return None
            t3 = _t3()
            if t3 is None:
                return None
            panorama_t3 = t3.panorama_t3
            datos = panorama_t3.vigente(self.raiz, self._reloj())
            if datos is None:
                return None
            if not panorama_t3.toca_desarrollo(
                    texto, [*self._nombres_del_indice(), *panorama_t3.nombres(datos)]):
                return None
            return {"context": panorama_t3.contexto_del_turno(datos)}
        except Exception:  # noqa: BLE001 — nunca rompe un turno
            logger.warning("secretaria: no pude poner el estado de T3 en el turno", exc_info=True)
            return None


def limpiar_respuesta(sanear):
    """Envuelve el saneado de la respuesta final del gateway: el ruido, vacío."""
    if getattr(sanear, "_calla_ruido", False):
        return sanear

    def saneado(platform, text):
        texto = sanear(platform, text)
        return "" if es_ruido(texto) else texto

    saneado._calla_ruido = True
    return saneado


def callar_ruido_en(adaptador) -> None:
    """Envuelve el `send` de la clase de un adapter vivo, una sola vez.

    Hermes carga Telegram como plugin con otro nombre de módulo
    (`hermes_plugins.telegram_platform.adapter`), así que importar
    `plugins.platforms.telegram.adapter` daría otra clase que nadie usa. La
    buena es la del adapter que el gateway tiene en marcha.
    """
    _envolver_clase(type(adaptador))


def _callar_ruido_del_gateway() -> None:
    try:
        from gateway.platform_registry import platform_registry
        fabrica = platform_registry.get("telegram").adapter_factory
        modulo = sys.modules.get(getattr(fabrica, "__module__", ""))
        clase = getattr(modulo, "TelegramAdapter", None)
        if clase is not None:
            _envolver_clase(clase)
    except Exception:  # noqa: BLE001 — el hook de entrada lo vuelve a intentar
        pass
    try:
        from gateway import run
        run._sanitize_gateway_final_response = limpiar_respuesta(run._sanitize_gateway_final_response)
    except Exception:  # noqa: BLE001
        pass


# --- acuse inmediato ----------------------------------------------------------------

_ACUSES = Acuses()
# El bucle y el adapter del gateway, para borrar un acuse desde el hilo del agente.
_LAZO: dict = {}
BORRAR_TRAS_S = 3.0
VOZ_VALIDA_S = 300.0


async def _mandar_acuse(adaptador, chat: str, tema: str, metadata) -> None:
    try:
        resultado = await adaptador.send(chat, TEXTO_ACUSE,
                                         metadata={**(metadata or {}), "secre_acuse": True})
    except Exception:  # noqa: BLE001
        _ACUSES.fallido(chat, tema)
        return
    if not getattr(resultado, "success", False) or not getattr(resultado, "message_id", None):
        _ACUSES.fallido(chat, tema)
        return
    if _ACUSES.enviado(chat, tema, str(resultado.message_id)) == "borrar":
        try:
            await adaptador.delete_message(chat, str(resultado.message_id))
        except Exception:  # noqa: BLE001
            pass


async def _borrar_luego(adaptador, chat: str, mensaje: str, segundos: float) -> None:
    await asyncio.sleep(segundos)
    try:
        await adaptador.delete_message(chat, mensaje)
    except Exception:  # noqa: BLE001
        pass


def _adaptador_de(gateway, plataforma: str):
    """El adapter `plataforma` del gateway. Las claves son `Platform` (un Enum)."""
    for clave, adaptador in (getattr(gateway, "adapters", None) or {}).items():
        if clave == plataforma or getattr(clave, "value", None) == plataforma:
            return adaptador
    return None


def _adaptador_telegram(gateway):
    """El adapter de Telegram del gateway."""
    return _adaptador_de(gateway, "telegram")


# --- botones de las tarjetas ----------------------------------------------------------

# Hasta el 2026-11-19 cada aviso llevaba 👍/👎 con `callback_data` «sv:+:<tipo>».
# Ya no se ponen, pero los que salieron siguen en el chat.
PREFIJO_BOTON_VIEJO = "sv:"
# Fase 4 (`docs/plan-secre-una/plan.md`, 2.5): «s:<acción>:<ficha>»
# (`lasecre.botones`).
PREFIJO_BOTON = "s:"
# Fase 5: los de una solicitud de aprobación (`lasecre.aprobaciones`).
_APROBACIONES = ("aprobar", "sesion", "rechazar")


def callbacks_de_la_secre(original, secretaria):
    """Envuelve `TelegramAdapter._handle_callback_query` para los botones de la secre.

    Hermes ignora los prefijos que no conoce y el botón se quedaría girando.
    Este va delante:

    - `sv:` (un 👍/👎 viejo): contesta, quita los botones y no anota nada.
    - `s:` (una tarjeta): comprueba aquí mismo que pulsa el dueño (no se fía
      de ningún método privado de Hermes), resuelve la ficha en un hilo aparte
      (`asyncio.to_thread`: lee SQLite y llama a T3), contesta la consulta y
      edita la tarjeta: sin botones y con «Has respondido «<opción>» a las
      HH:MM».
    - Lo demás sigue a Hermes.
    """
    if getattr(original, "_de_la_secre", False):
        return original

    async def manejar(self, update, context):
        consulta = getattr(update, "callback_query", None)
        datos = str(getattr(consulta, "data", "") or "") if consulta else ""
        if datos.startswith(PREFIJO_BOTON_VIEJO):
            try:
                await consulta.answer(text="Ya no hace falta valorar los avisos")
                await consulta.edit_message_reply_markup(reply_markup=None)
            except Exception:  # noqa: BLE001 — un botón viejo no merece más
                logger.debug("secretaria: no pude quitar un botón viejo", exc_info=True)
            return None
        if not datos.startswith(PREFIJO_BOTON):
            return await original(self, update, context)
        await secretaria.pulsar(consulta, datos, adaptador=self)
        return None

    manejar._de_la_secre = True
    manejar._con_botones_viejos = True
    return manejar


# El nombre de antes de la fase 4.
botones_viejos_en_callbacks = callbacks_de_la_secre


def ids_del_lote(original):
    """Envuelve `TelegramAdapter._enqueue_text_event`: guarda los ids del lote.

    Telegram parte o Hermes junta mensajes seguidos en un solo evento con el
    `message_id` del primero (`adapter.py`, `_enqueue_text_event`). Si la persona
    manda «el código es» y luego «54321», borrar solo el primero dejaría el
    código en el chat. Aquí cada evento que se suma deja su id en
    `_secre_ids` del evento que se despacha.
    """
    if getattr(original, "_con_ids", False):
        return original

    def encolar(self, event):
        try:
            existente = self._pending_text_batches.get(self._text_batch_key(event))
            if existente is not None and existente is not event and getattr(event, "message_id", None):
                ids = list(getattr(existente, "_secre_ids", None)
                           or ([existente.message_id] if getattr(existente, "message_id", None) else []))
                ids.append(event.message_id)
                existente._secre_ids = [str(i) for i in ids]
        except Exception:  # noqa: BLE001 — sin ids, se borra al menos el primero
            logger.debug("secretaria: no pude anotar los ids del lote", exc_info=True)
        return original(self, event)

    encolar._con_ids = True
    return encolar


def ids_del_lote_en(clase) -> None:
    original = getattr(clase, "_enqueue_text_event", None)
    if original is not None and not getattr(original, "_con_ids", False):
        clase._enqueue_text_event = ids_del_lote(original)


def _clase_telegram():
    try:
        from gateway.platform_registry import platform_registry
        fabrica = platform_registry.get("telegram").adapter_factory
        modulo = sys.modules.get(getattr(fabrica, "__module__", ""))
        return getattr(modulo, "TelegramAdapter", None)
    except Exception:  # noqa: BLE001
        return None


def _callbacks_del_gateway(secretaria, clase=None) -> bool:
    """Antes de que el adapter conecte: `CallbackQueryHandler` liga el método al conectar.

    Si Hermes ya no tiene `TelegramAdapter._handle_callback_query`, el parche
    se apaga con un aviso en el log: los botones de las tarjetas no hacen
    nada, pero nada queda bloqueado, porque todo se puede contestar por
    texto («dile al hilo que sí»).
    """
    clase = clase or _clase_telegram()
    original = getattr(clase, "_handle_callback_query", None) if clase is not None else None
    if original is None:
        logger.warning("secretaria: Hermes no tiene TelegramAdapter._handle_callback_query; "
                       "los botones de las tarjetas quedan apagados (queda el camino por texto)")
        secretaria.botones_activos = False
        return False
    if not getattr(original, "_de_la_secre", False):
        clase._handle_callback_query = callbacks_de_la_secre(original, secretaria)
    secretaria.botones_activos = True
    return True


_botones_viejos_del_gateway = _callbacks_del_gateway


class Reanudaciones:
    """El turno que Hermes inventa tras un reinicio no le dice nada a la persona.

    Tras reiniciar el gateway con un turno a medias, Hermes lanza uno sin
    mensaje nuevo con la nota «Report to the user that the session was
    restored» (`build_resume_recovery_note`), y la secre contestaba «la sesión
    se ha restablecido». `pre_llm_call` lo reconoce —la nota va en el último
    mensaje del historial; `user_message` llega vacío— y le añade al turno la
    orden de contestar `[SILENT]`, que el gateway no entrega.

    Es una orden al modelo y no un `[SILENT]` forzado a la salida: con
    `busy_input_mode: steer` un mensaje de la persona puede entrar en ese mismo
    turno, y forzar el silencio se tragaría la respuesta.
    """

    NOTA = "[System note: The previous turn was interrupted by"
    SIN_MENSAJE = "Report to the user that the session was restored"
    ORDEN = ("Este turno lo ha abierto el gateway al reiniciarse; la persona no ha escrito nada nuevo "
             "y no hay que contarle que la sesión se ha restablecido. Si en este turno no hay "
             "un mensaje nuevo de la persona, responde exactamente [SILENT] y nada más.")

    def al_empezar(self, user_message: str = "", conversation_history=None, **_otros):
        if isinstance(user_message, str) and user_message.strip() \
                and not user_message.lstrip().startswith(self.NOTA):
            return None
        ultimo = (conversation_history or [{}])[-1] if conversation_history else {}
        texto = user_message if isinstance(user_message, str) and user_message.strip() else (
            ultimo.get("content") if isinstance(ultimo, dict) else "")
        if isinstance(texto, str) and texto.lstrip().startswith(self.NOTA) and self.SIN_MENSAJE in texto:
            logger.info("secretaria: turno de reanudación tras reinicio; se le pide silencio")
            return {"context": self.ORDEN}
        return None


_REANUDACIONES = Reanudaciones()


class HoraDelTurno:
    """`pre_llm_call`: la fecha y la hora de Madrid, y los días de las dos
    próximas semanas (`lasecre.hora_del_turno`). Sin ella, la secre gastaba
    una ronda en `date` (35 veces en 30 días). La voz ya la trae en el mensaje.
    """

    def __init__(self, reloj=None) -> None:
        self._reloj = reloj or ahora_utc

    def al_empezar_turno(self, user_message: str = "", **_otros):
        try:
            if isinstance(user_message, str) and user_message.lstrip().startswith("[Ahora:"):
                return None
            from lasecre.hora_del_turno import linea_ahora

            return {"context": linea_ahora(self._reloj())}
        except Exception:  # noqa: BLE001 — nunca rompe un turno
            logger.warning("secretaria: no pude poner la hora en el turno", exc_info=True)
            return None


# --- /usage con todas las cuentas --------------------------------------------

URL_RESPALDO = os.environ.get("SECRETARIA_RESPALDO_URL", "http://127.0.0.1:8521")


def cuota_respaldo() -> tuple[list, list[str]]:
    with urllib.request.urlopen(URL_RESPALDO + "/cuota", timeout=20) as r:
        datos = json.load(r)
    cuentas = cuotas.cuentas_de_json(datos)
    if datos.get("error") and not cuentas:
        cuentas = [cuotas.Cuenta("Antigravity", nota=f"no se pudo leer su cuota ({datos['error']})")]
    return cuentas, list(datos.get("disponibles") or [])


def foto_cuotas(ahora: datetime | None = None):
    """(foto, ahora): la de ensayo si la hay; si no, la que guarda el timer de
    hilos cada 10 minutos o, si tiene más de 15, una nueva (fase 7). Con lo
    que dejaron agotado los hilos muertos por límite (fase 8)."""
    t3 = _t3()
    ahora = ahora or datetime.now(timezone.utc)
    return cuotas.foto_actual(_rutas().raiz_estado, ahora, t3.ensayo_t3.foto() if t3 else None), ahora


def bloque_cuotas(ahora: datetime | None = None) -> str:
    """`/cuotas` y el añadido de `/usage`: Codex, Claude, Antigravity, Cursor y
    OpenCode con sus cuentas, ventanas y reinicios, y quién responde ahora."""
    if cuotas is None:
        return "Esta instancia no sigue cuotas de modelos."
    try:
        foto, ahora = foto_cuotas(ahora)
    except Exception as exc:  # noqa: BLE001
        logger.warning("secretaria-upc: no pude tomar la foto de cuotas", exc_info=True)
        return "No he podido leer las cuotas ahora. Prueba otra vez en un rato."
    disponibles: list[str] = []
    codex = foto.suscripcion("codex")
    if not codex or all(c.agotada_en(ahora) for c in codex.cuentas):
        # Solo entonces importa qué modelos del respaldo quedan.
        try:
            disponibles = cuota_respaldo()[1]
        except Exception:  # noqa: BLE001
            pass
    return (cuotas.informe_foto(foto, ahora, cuotas.responde_foto(foto, ahora, disponibles))
            + _advertencias_proyectos())


def _advertencias_proyectos() -> str:
    """Lo de `proyectos.toml` que se ignora (fase 8, pregunta 5 del plan)."""
    t3 = _t3()
    if t3 is None:
        return ""
    try:
        return t3.router.texto_advertencias(t3.preferencias.leer())
    except Exception:  # noqa: BLE001 — /cuotas no cae por las preferencias
        return ""


def ampliar_usage(original):
    """Envuelve el `/usage` de Hermes, que solo mira la cuenta en uso, para
    añadir las cuotas de todas las que pueden responder por la secre."""
    if getattr(original, "_con_cuotas", False):
        return original

    async def usage(self, event):
        texto = await original(self, event)
        if event.get_command_args().strip():  # `/usage reset`: no se toca
            return texto
        try:
            extra = await asyncio.to_thread(bloque_cuotas)
        except Exception:  # noqa: BLE001 — /usage no se rompe por esto
            logger.warning("secretaria: no pude añadir las cuotas a /usage", exc_info=True)
            return texto
        return f"{texto}\n\n{extra}" if texto else extra

    usage._con_cuotas = True
    return usage


def _ampliar_usage() -> None:
    try:
        from gateway.slash_commands import GatewaySlashCommandsMixin
    except Exception:  # noqa: BLE001 — fuera del gateway no hay /usage
        return
    GatewaySlashCommandsMixin._handle_usage_command = ampliar_usage(
        GatewaySlashCommandsMixin._handle_usage_command)


def _fijar_herramientas_visibles(cfg: dict | None = None) -> str:
    """Deja a la vista las `tools.tool_search.fijas` del perfil y esconde las
    de Hermes de `tools.tool_search.diferir`.

    Hermes esconde tras tool_search todas las MCP y no tiene lista de fijas:
    solo respeta su núcleo, `toolsets._HERMES_CORE_TOOLS`, que relee en cada
    montaje (tools/tool_search.py, `_core_tool_names`). Se suman ahí. Si ese
    núcleo no está o no es una lista (otra versión de Hermes), tool_search se
    apaga en esta carga: mejor el catálogo entero que herramientas escondidas tras el
    puente (docs/autenticador-secre.md). Devuelve qué hizo, para las pruebas.
    """
    if cfg is None:
        try:
            from hermes_cli.config import load_config

            cfg = load_config() or {}
        except Exception as exc:  # noqa: BLE001 — fuera de Hermes no hay config
            logger.debug("secretaria-upc: sin config para tool_search: %s", exc)
            return "sin config"
    ts = (cfg.get("tools") or {}).get("tool_search")
    fijas = list(ts.get("fijas") or []) if isinstance(ts, dict) else []
    if not fijas or str(ts.get("enabled", "auto")).strip().lower() in ("off", "false", "0", "no"):
        return "nada que fijar"
    try:
        import toolsets

        nucleo = getattr(toolsets, "_HERMES_CORE_TOOLS", None)
    except Exception as exc:  # noqa: BLE001
        nucleo, motivo = None, f"no se pudo importar toolsets ({exc})"
    else:
        motivo = "toolsets._HERMES_CORE_TOOLS no existe o no es una lista"
    if isinstance(nucleo, list):
        nucleo.extend(n for n in fijas if n not in nucleo)
        # `diferir`: herramientas de Hermes que casi no se usan, detrás de
        # tool_search. Lista nueva en el módulo (tool_search la relee ahí); los
        # toolsets de Hermes (cron, cli…) siguen con la vieja y no pierden nada.
        diferir = set(ts.get("diferir") or [])
        if diferir:
            toolsets._HERMES_CORE_TOOLS = [n for n in nucleo if n not in diferir]
        logger.info("secretaria-upc: %d herramientas fijas fuera de tool_search y %d de Hermes "
                    "detrás", len(fijas), len(diferir))
        return "fijadas"
    try:
        from tools import tool_search

        apagado = tool_search.ToolSearchConfig.from_raw(False)
        # model_tools la importa en cada montaje: vale desde la próxima llamada.
        tool_search.load_config = lambda: apagado
    except Exception as exc:  # noqa: BLE001
        logger.critical(
            "secretaria-upc: %s y no se pudo apagar tool_search (%s): las herramientas de "
            "los módulos quedan detrás del puente. Pon tools.tool_search.enabled: off.", motivo, exc)
        return "sin fijar"
    logger.error(
        "secretaria-upc: %s; tool_search APAGADO en esta carga para no esconder herramientas. "
        "Revisa el pin de fijas con esta versión de Hermes.", motivo)
    return "apagado"


BUSQUEDA_WEB = "secre-openai"
# Solo web_extract, sin clave: lo que usa una instancia sin proxy de OpenAI
# (config/nucleo/config.yaml.in, `web.extract_backend`).
DESCARGA_WEB = "secre-directo"
# Buscar y leer sin la nube (M10b, lasecre/busqueda_local.py): SearXNG o
# DuckDuckGo, páginas en trozos por BM25 y presupuesto de evidencia.
BUSQUEDA_LOCAL = "secre-local"
_LIMITES_WEB = None  # lasecre.busqueda_local.LimitesWeb, lo crea `register`
_DDGS_WEB = None     # caché, backoff y tope de DuckDuckGo compartidos por todas las llamadas


def _solo_local() -> bool:
    """«No sacar nada de mi equipo» (M10). Sin `instancia.toml`, apagado."""
    from lasecre import instancia

    return instancia.solo_local(_rutas().raiz_estado)


def _config_web():
    """`[busqueda]` de `instancia.toml` y, si no, `SEARXNG_URL` como la lee Hermes
    (entorno o `.env` del perfil)."""
    from lasecre import busqueda_local

    env = dict(os.environ)
    try:
        from agent.web_search_provider import get_provider_env

        env["SEARXNG_URL"] = get_provider_env("SEARXNG_URL")
    except Exception:  # noqa: BLE001 — fuera de Hermes, el entorno
        pass
    return busqueda_local.config_de(_rutas().raiz_estado, env=env)


def _motor_local():
    from lasecre import busqueda_local

    global _DDGS_WEB
    if _DDGS_WEB is None:
        _DDGS_WEB = busqueda_local.Ddgs()
    return busqueda_local.BusquedaLocal(_config_web(), ddgs=_DDGS_WEB)


def _buscar_local(query: str, limit: int) -> dict:
    from lasecre import busqueda_local

    cupo = _LIMITES_WEB.tomar("web_search", query) if _LIMITES_WEB is not None else None
    logger.info("secretaria-upc: web_search local %r", query)
    return _motor_local().buscar(query, limit, cupo=cupo,
                                 privados=busqueda_local.privados_de(_rutas().raiz_estado))


def _extraer_local(urls) -> list:
    urls = [str(u) for u in urls]
    cupo = _LIMITES_WEB.tomar("web_extract", urls) if _LIMITES_WEB is not None else None
    return _motor_local().extraer(urls, cupo=cupo)


def _web_es_local(capacidad: str) -> bool:
    """¿`web_search` (`search`) o `web_extract` (`extract`) van por `secre-local`?
    Lo mismo que decide Hermes (`tools/web_tools.py:_get_capability_backend`):
    el específico si está disponible y, si no, `web.backend`. Con `solo_local`,
    siempre: `secre-openai` y `secre-directo` pasan al camino local."""
    if _solo_local():
        return True
    try:
        from hermes_cli.config import load_config

        web = (load_config() or {}).get("web") or {}
    except Exception:  # noqa: BLE001 — sin config, Hermes tampoco elige el local
        return False
    especifico = str(web.get(f"{capacidad}_backend") or "").strip().lower()
    general = str(web.get("backend") or "").strip().lower()
    if especifico == BUSQUEDA_WEB:
        try:
            from agent.web_search_provider import get_provider_env

            disponible = bool(get_provider_env("CLIPROXY_API_KEY"))
        except Exception:  # noqa: BLE001
            disponible = False
        elegido = especifico if disponible else general
    else:
        elegido = especifico or general
    return elegido == BUSQUEDA_LOCAL


def _config_busqueda() -> tuple[str, str, str]:
    """(base del proxy, modelo, esfuerzo) desde config.yaml del perfil."""
    base, modelo, esfuerzo = "http://127.0.0.1:8317/v1", "", ""
    try:
        from hermes_cli.config import load_config

        cfg = load_config() or {}
        base = ((cfg.get("providers") or {}).get("cliproxy") or {}).get("api") or base
        propia = ((cfg.get("web") or {}).get(BUSQUEDA_WEB.replace("-", "_")) or {})
        modelo, esfuerzo = propia.get("model") or "", propia.get("effort") or ""
    except Exception as exc:  # noqa: BLE001
        logger.debug("secretaria-upc: config de búsqueda web ilegible: %s", exc)
    from lasecre import busqueda_web

    return base, modelo or busqueda_web.MODELO, esfuerzo or busqueda_web.ESFUERZO


def _proveedor_busqueda_web():
    """`web_search` y `web_extract` de Hermes con la búsqueda nativa del proxy."""
    from agent.web_search_provider import WebSearchProvider, get_provider_env
    from lasecre import busqueda_web

    class BusquedaSecre(WebSearchProvider):
        @property
        def name(self) -> str:
            return BUSQUEDA_WEB

        @property
        def display_name(self) -> str:
            return "Búsqueda de OpenAI por CLIProxyAPI"

        def is_available(self) -> bool:
            return bool(get_provider_env("CLIPROXY_API_KEY"))

        def supports_extract(self) -> bool:
            return True

        def search(self, query: str, limit: int = 5) -> dict:
            # Con «No sacar nada de mi equipo» la consulta no va a un modelo de
            # la nube nunca, aunque la config siga eligiendo este proveedor.
            if _solo_local():
                return _buscar_local(query, limit)
            base, modelo, esfuerzo = _config_busqueda()
            logger.info("secretaria-upc: web_search %r por %s (%s)", query, base, modelo)
            return busqueda_web.buscar(
                query, limit, base=base, clave=get_provider_env("CLIPROXY_API_KEY"),
                modelo=modelo, esfuerzo=esfuerzo,
            )

        def extract(self, urls, **kwargs) -> dict:
            if _solo_local():
                return _extraer_local(urls)
            return busqueda_web.extraer(list(urls))

    return BusquedaSecre()


def _proveedor_descarga_web():
    """`web_extract` por descarga directa (`busqueda_web.extraer`): sin clave ni modelo."""
    from agent.web_search_provider import WebSearchProvider
    from lasecre import busqueda_web

    class DescargaSecre(WebSearchProvider):
        @property
        def name(self) -> str:
            return DESCARGA_WEB

        @property
        def display_name(self) -> str:
            return "Descarga directa de la página"

        def is_available(self) -> bool:
            return True

        def supports_search(self) -> bool:
            return False

        def supports_extract(self) -> bool:
            return True

        def search(self, query: str, limit: int = 5) -> dict:
            return {"success": False, "error": f"{DESCARGA_WEB} solo lee páginas"}

        def extract(self, urls, **kwargs) -> list:
            if _solo_local():
                return _extraer_local(urls)
            return busqueda_web.extraer(list(urls))

    return DescargaSecre()


def _proveedor_busqueda_local():
    """`web_search` y `web_extract` sin la nube (`lasecre.busqueda_local`)."""
    from agent.web_search_provider import WebSearchProvider

    class BusquedaLocalSecre(WebSearchProvider):
        @property
        def name(self) -> str:
            return BUSQUEDA_LOCAL

        @property
        def display_name(self) -> str:
            return "Búsqueda local (SearXNG o DuckDuckGo)"

        def is_available(self) -> bool:
            # Siempre: sin SearXNG ni `ddgs`, `web_search` lo dice con el arreglo.
            return True

        def supports_extract(self) -> bool:
            return True

        def search(self, query: str, limit: int = 5) -> dict:
            return _buscar_local(query, limit)

        def extract(self, urls, **kwargs) -> list:
            return _extraer_local(urls)

    return BusquedaLocalSecre()


def _compactar_tools_hermes(ctx) -> list[str]:
    """Pone los esquemas cortos de `lasecre.tools_hermes` encima de los de Hermes
    (`memory`, `session_search`, `clarify`, `web_search`, `web_extract`; M24 del
    plan de modelos). Mismos parámetros, handler, toolset y comprobaciones: solo
    cambian los textos que paga cada llamada en el prefijo (~2 800 tokens menos).

    Hermes pide `plugins.entries.lasecre.allow_tool_override: true` en el perfil
    para sustituir una tool suya; sin eso, se quedan las de Hermes y se avisa.
    Devuelve las que sustituyó, para las pruebas."""
    from lasecre import tools_hermes

    try:
        from tools.registry import registry
    except Exception as exc:  # noqa: BLE001 — fuera de Hermes no hay registro
        logger.debug("secretaria-upc: sin registro de tools de Hermes: %s", exc)
        return []
    hechas = []
    # Lo que el perfil deja fuera (`tools_hermes_fuera`; el núcleo, `memory`, M31) no se toca:
    # registrarla encima la volvería una toolset de plugin, y Hermes la monta aunque el perfil
    # no la liste (miércoles 16 de diciembre de 2026).
    fuera = _de_la_config(_config_actual(), "tools_hermes_fuera")
    for nombre in sorted(tools_hermes.NOMBRES - fuera):
        vieja = registry.get_entry(nombre)
        if vieja is None:
            continue
        esquema = tools_hermes.compactar_esquema({**vieja.schema, "name": nombre})
        if tools_hermes.diferencias_de_contrato({**vieja.schema, "name": nombre}, esquema):
            logger.warning("secretaria-upc: %s no se compacta: cambiaría sus parámetros", nombre)
            continue
        try:
            ctx.register_tool(name=nombre, toolset=vieja.toolset, schema=esquema, handler=vieja.handler,
                              check_fn=vieja.check_fn, requires_env=list(vieja.requires_env or []),
                              is_async=vieja.is_async, description=esquema["description"],
                              emoji=vieja.emoji, override=True)
        except Exception as exc:  # noqa: BLE001 — sin permiso, las de Hermes tal cual
            logger.warning("secretaria-upc: %s se queda con el esquema largo de Hermes (%s); "
                           "falta plugins.entries.lasecre.allow_tool_override: true en el perfil",
                           nombre, exc)
            continue
        nueva = registry.get_entry(nombre)
        if nueva is not None and nueva is not vieja:
            # `register_tool` no los recibe: se copian para no cambiar el comportamiento.
            nueva.max_result_size_chars = vieja.max_result_size_chars
            nueva.dynamic_schema_overrides = vieja.dynamic_schema_overrides
        hechas.append(nombre)
    return hechas


def _registrar_busqueda_web(ctx) -> None:
    if not hasattr(ctx, "register_web_search_provider"):
        logger.warning("secretaria-upc: este Hermes no admite proveedores de búsqueda web")
        return
    for crear in (_proveedor_busqueda_web, _proveedor_descarga_web, _proveedor_busqueda_local):
        try:
            ctx.register_web_search_provider(crear())
        except Exception:  # noqa: BLE001 — sin búsqueda, pero el resto del plugin sigue
            logger.exception("secretaria-upc: no se pudo registrar %s", crear.__name__)


def _enganchar_limites_web(ctx) -> None:
    from lasecre import busqueda_local

    global _LIMITES_WEB
    _LIMITES_WEB = busqueda_local.LimitesWeb(
        _config_web,
        activo=lambda: _web_es_local("search"), activo_extraer=lambda: _web_es_local("extract"))
    ctx.register_hook("pre_llm_call", _LIMITES_WEB.empezar_turno)
    ctx.register_hook("pre_tool_call", _LIMITES_WEB.revisar)


def _registrar_imagenes(ctx) -> None:
    """`image_gen` por CLIProxyAPI (lasecre.imagenes), proveedor `secre-proxy`.

    El pool `openai-codex` de Hermes tenía el token caducado desde el 6-11; el
    proxy genera con la cuenta que responde y cambia de cuenta solo.
    """
    registrar = getattr(ctx, "register_image_gen_provider", None)
    if registrar is None:
        return
    try:
        from agent.image_gen_provider import (DEFAULT_ASPECT_RATIO, ImageGenProvider,
                                              error_response, resolve_aspect_ratio,
                                              save_b64_image, success_response)
    except ImportError:  # Hermes sin registro de imágenes: nada que registrar
        return
    from lasecre import imagenes

    calidades = {"gpt-image-2-medium": "medium", "gpt-image-2-high": "high"}

    class ImagenesPorProxy(ImageGenProvider):
        @property
        def name(self) -> str:
            return "secre-proxy"

        @property
        def display_name(self) -> str:
            return "gpt-image-2 por CLIProxyAPI"

        def is_available(self) -> bool:
            return bool(os.environ.get("CLIPROXY_API_KEY"))

        def list_models(self) -> list:
            return [{"id": m, "display": m, "speed": "~40s", "strengths": "", "price": "suscripción"}
                    for m in calidades]

        def default_model(self) -> str:
            return "gpt-image-2-medium"

        def generate(self, prompt: str, aspect_ratio: str = DEFAULT_ASPECT_RATIO, *,
                     image_url=None, reference_image_urls=None, **kwargs):
            aspecto = resolve_aspect_ratio(aspect_ratio)
            modelo = kwargs.get("model") or _config_imagen_modelo() or self.default_model()
            comun = {"provider": self.name, "model": modelo, "prompt": prompt or "",
                     "aspect_ratio": aspecto}
            if not (prompt or "").strip():
                return error_response(error="falta el prompt", error_type="invalid_argument", **comun)
            fuentes = [u for u in [image_url, *(reference_image_urls or [])]
                       if isinstance(u, str) and u.strip()]
            calidad = calidades.get(modelo, "medium")
            clave = os.environ.get("CLIPROXY_API_KEY", "")
            try:
                if fuentes:
                    fotos = [imagenes.leer_foto(u.strip()) for u in fuentes]
                    imagen = imagenes.editar(prompt.strip(), fotos, aspecto, calidad, clave=clave)
                else:
                    imagen = imagenes.generar(prompt.strip(), aspecto, calidad, clave=clave)
                ruta = save_b64_image(imagen["b64"], prefix="secre_gpt-image-2")
            except Exception as exc:  # noqa: BLE001
                return error_response(error=str(exc), error_type="api_error", **comun)
            extra = {"revised_prompt": imagen["revised_prompt"]} if imagen.get("revised_prompt") else None
            return success_response(image=str(ruta), modality="image" if fuentes else "text",
                                    extra=extra, **comun)

    registrar(ImagenesPorProxy())


def _config_imagen_modelo() -> str:
    try:
        from hermes_cli.config import load_config
        return str((load_config().get("image_gen") or {}).get("model") or "")
    except Exception:  # noqa: BLE001
        return ""


def _titulo_vivo(pid, window_id) -> str | None:
    """El título de una ventana que la guarda de cua no ha visto, preguntándole al driver."""
    from lasecre.cua import CuaDriver

    for ventana in CuaDriver(timeout_s=10).ventanas():
        if (window_id and ventana.window_id == window_id) or (not window_id and ventana.pid == pid):
            return ventana.titulo
    return None


def _primer_plano_en_chrome(tool_name: str = "", args=None, **_otros):
    """Middleware `tool_request`: ver `lasecre.entrega_cua`."""
    nuevos = entrega_cua.con_primer_plano(tool_name, args, entrega_cua.es_chrome)
    return None if nuevos is None else {"args": nuevos}


def _cache_del_prompt(request=None, api_mode: str = "", **_otros):
    """Middleware `llm_request` para la caché del prompt (ver `lasecre.cache_prompt`):

    - CLIProxyAPI (`codex_responses`): el SOUL como primer mensaje `developer`
      (por `extra_body`), para que la caché cubra herramientas + SOUL + historial
      y no solo las herramientas;
    - `chat_completions` (llama-server, M23): el entorno, la memoria (M30) y la
      fecha del system, delante del primer mensaje del usuario, para que el
      system sea igual en todas las sesiones y llama-server reutilice tools +
      system aunque cambie una nota."""
    nueva = instrucciones_al_principio(request, api_mode) or volatil_al_usuario(request, api_mode)
    return None if nueva is None else {"request": nueva}


def _en_subagente() -> bool:
    """¿Corre esto dentro de un hijo de `delegate_task`? (`agent/delegation_context.py`).

    Hermes marca con una variable de contexto todo lo que ejecuta un hijo y la
    copia a los hilos de sus herramientas (`tools/thread_context.py`). Si en
    otra versión desaparece, `GuardaSubagentes` sigue reconociendo al hijo
    por la sesión que anunció `subagent_start`.
    """
    from agent.delegation_context import is_delegated_child_context

    return bool(is_delegated_child_context())


class GuardaNombreExacto:
    """Que se ejecute la herramienta que pidió el modelo y no otra parecida
    (`lasecre/nombre_exacto.py`). `post_api_request` llega antes de que Hermes
    «repare» el nombre y apunta el original; `pre_tool_call` bloquea si el que
    se va a ejecutar no es idéntico."""

    def __init__(self, pedidos: Pedidos | None = None) -> None:
        self.pedidos = pedidos or Pedidos()

    def tras_llamada_al_modelo(self, session_id: str = "", assistant_message=None, **_otros):
        try:
            self.pedidos.apuntar(session_id, getattr(assistant_message, "tool_calls", None) or [])
        except Exception as exc:  # noqa: BLE001 — un hook nunca tumba el turno
            logger.warning("secretaria-upc: no se pudo apuntar el nombre pedido: %s", exc)

    def revisar(self, tool_name: str = "", session_id: str = "", tool_call_id: str = "", **_otros):
        motivo = self.pedidos.revisar(session_id, tool_call_id, tool_name)
        if motivo is None:
            return None
        logger.warning("secretaria-upc: bloqueada %s en lugar de la herramienta que pidió el modelo",
                       tool_name)
        return {"action": "block", "message": motivo}


class GuardaFechas:
    """`pre_tool_call`: ver `lasecre.calculo.revisar_args`."""

    def revisar(self, tool_name: str = "", args=None, **_otros):
        motivo = calculo.revisar_args(tool_name, args)
        return None if motivo is None else {"action": "block", "message": motivo}


class GestoQueNoEntra:
    """`pre_tool_call`: ver `lasecre.entrega_cua.consejo`."""

    def __init__(self, guarda_cua) -> None:
        self.guarda_cua = guarda_cua

    def revisar(self, tool_name: str = "", args=None, **_otros):
        if not (tool_name or "").startswith("mcp__cua__"):
            return None
        motivo = entrega_cua.consejo(tool_name, args, self.guarda_cua.elemento_de(args),
                                     entrega_cua.es_chrome)
        return None if motivo is None else {"action": "block", "message": motivo}


# --- lo irreversible de cualquier MCP (lasecre/irreversible.py) ---------------------------


def _info_tool(nombre: str) -> tuple[str, dict | None]:
    """(descripción, anotaciones MCP) de una tool de Hermes. Hermes no guarda las anotaciones
    en su registro; el servidor MCP sí conserva las tools tal como llegaron (solo lectura)."""
    descripcion, anotaciones = "", None
    try:
        from tools.registry import registry

        entrada = registry.get_entry(nombre)
        if entrada is not None:
            descripcion = str((entrada.schema or {}).get("description") or "")
    except Exception:  # noqa: BLE001 — fuera de Hermes, sin descripción
        pass
    try:
        from tools import mcp_tool

        _, servidor, _ = nombre.split("__", 2)
        for t in getattr(mcp_tool._servers.get(servidor), "_tools", None) or []:
            if mcp_tool.mcp_prefixed_tool_name(servidor, t.name) == nombre:
                a = getattr(t, "annotations", None)
                if a is not None:
                    datos = a.model_dump(exclude_none=True) if hasattr(a, "model_dump") else dict(a)
                    anotaciones = {k: v for k, v in datos.items() if v is not None}
                break
    except Exception:  # noqa: BLE001 — sin anotaciones, deciden el nombre y la descripción
        pass
    return descripcion, anotaciones


def _de_la_config(cfg: dict | None, clave: str) -> set[str]:
    entrada = (((cfg or {}).get("plugins") or {}).get("entries") or {}).get("lasecre") or {}
    valor = entrada.get(clave) or []
    return {str(x) for x in valor} if isinstance(valor, (list, tuple)) else set()


def _config_actual() -> dict:
    try:
        from hermes_cli.config import load_config

        return load_config() or {}
    except Exception:  # noqa: BLE001 — fuera de Hermes no hay config
        return {}


# --- el puente del transporte diferido (lasecre/puente.py) -------------------------------

HOOKS_DE_TOOL = frozenset({"pre_tool_call", "post_tool_call", "transform_tool_result"})


def _con_nombre_real(callback):
    """El callback de un hook de tool viendo siempre la tool real: si la llamada va por el
    puente `mcp__secretaria__usar_herramienta`, recibe la de dentro (`mcp__secretaria__…`)
    con sus argumentos. Así cada guarda (nombre exacto, envíos, fechas, aprobaciones,
    límites de la web…) decide sobre lo que de verdad se ejecuta."""
    if getattr(callback, "_nombre_real", False):
        return callback
    from lasecre import puente

    def envuelto(*args, **kwargs):
        if puente.es_puente(kwargs.get("tool_name")):
            kwargs["tool_name"], kwargs["args"] = puente.real(kwargs["tool_name"], kwargs.get("args"))
        return callback(*args, **kwargs)
    import functools

    functools.update_wrapper(envuelto, callback)
    # Quien busca el dueño de un hook (`h.__self__`, el banco y las pruebas) lo sigue encontrando.
    for atributo in ("__self__", "__func__"):
        if hasattr(callback, atributo):
            setattr(envuelto, atributo, getattr(callback, atributo))
    envuelto._nombre_real = True
    return envuelto


class _CtxConNombreReal:
    """El `ctx` de Hermes con `register_hook` envolviendo los hooks de tool
    (`_con_nombre_real`); lo demás pasa tal cual."""

    def __init__(self, ctx) -> None:
        self._ctx = ctx

    def register_hook(self, nombre, callback, *args, **kwargs):
        if nombre in HOOKS_DE_TOOL:
            callback = _con_nombre_real(callback)
        return self._ctx.register_hook(nombre, callback, *args, **kwargs)

    def __getattr__(self, nombre):
        return getattr(self._ctx, nombre)


def register(ctx) -> None:
    """Punto de entrada del plugin."""
    # Antes que nada: cada hook de tool ve la tool real aunque vaya por el puente.
    ctx = _CtxConNombreReal(ctx)
    # Antes de que Hermes monte el array de herramientas (tool_search, 2026-11-30).
    _fijar_herramientas_visibles()
    # Textos cortos para las tools de Hermes del núcleo (M24: prefijo de 8K).
    _compactar_tools_hermes(ctx)
    _registrar_busqueda_web(ctx)
    _registrar_imagenes(ctx)
    propietario = _propietario()
    _contar_fallos_de_cron()
    _callar_ruido_del_gateway()
    _ampliar_usage()
    # Una instancia nueva (`instancia.toml`) sin Telegram: el dueño de las
    # solicitudes es la app y el vigilante las lleva allí como tarjetas.
    sin_telegram = not propietario and _es_instancia(_rutas().raiz_estado)
    from lasecre.instancia import PROPIETARIO_APP

    secretaria = Secretaria(propietario or (PROPIETARIO_APP if sin_telegram else 0),
                            sin_telegram=sin_telegram)
    dueno = secretaria.interceptor.propietario
    global _APP
    _APP = secretaria.app = CanalApp(secretaria.rutas.raiz_estado)
    ctx.register_hook("transform_llm_output", entregar_aviso_de_cron)
    # Lo que hace sola sin avisar (fase E): una línea por pasada de cron.
    pasadas_de_cron = PasadasHooks(_rutas().raiz_estado)
    ctx.register_hook("pre_llm_call", pasadas_de_cron.al_empezar)
    ctx.register_hook("post_tool_call", pasadas_de_cron.tras_herramienta)
    ctx.register_hook("transform_llm_output", pasadas_de_cron.al_responder)
    ctx.register_hook("on_session_end", pasadas_de_cron.al_acabar)
    # Lo primero, con o sin propietario: dentro de un subagente solo se lee
    # (fase 9). Hermes no deja estrechar las herramientas del hijo desde la
    # config; esta guarda corta lo demás antes que las otras.
    guarda_hijos = GuardaSubagentes(en_subagente=_en_subagente)
    ctx.register_hook("pre_tool_call", guarda_hijos.revisar)
    # Justo detrás de la de subagentes (bench, el martes 15 de diciembre de 2026): Hermes
    # cambia una herramienta que no está a la vista por la más parecida
    # (`todoist_borrar` -> `todoist_crear`). Si el nombre no es el que pidió
    # el modelo, no se ejecuta nada (lasecre/nombre_exacto.py).
    nombre_exacto = GuardaNombreExacto()
    ctx.register_hook("post_api_request", nombre_exacto.tras_llamada_al_modelo)
    ctx.register_hook("pre_tool_call", nombre_exacto.revisar)
    # Lo irreversible de cualquier MCP de fuera (cierra D49): la tarjeta, obligatoria y
    # ligada al objetivo (lasecre/irreversible.py). Aprobadores y exentos, de la config.
    # Lo de fuera sin anotar ni clasificar se apunta la primera vez, para revisar los verbos.
    from lasecre.irreversible import GuardaIrreversible, RegistroSinClasificar

    irreversible = GuardaIrreversible(
        info=_info_tool, aprobadores=lambda: _de_la_config(_config_actual(), "aprobadores"),
        exentos=lambda: _de_la_config(_config_actual(), "irreversible_exentos"),
        registro=RegistroSinClasificar(_rutas().raiz_estado / "herramientas-sin-clasificar.jsonl"))
    ctx.register_hook("pre_tool_call", irreversible.revisar)
    ctx.register_hook("post_tool_call", irreversible.tras_herramienta)
    # El origen de cada propuesta de memoria (M33.2): la frase del usuario y si el turno leyó
    # algo de fuera, en el diario, para la tarjeta de la noche (lasecre/consolidacion.py).
    origen_memoria = OrigenMemoria(_rutas().raiz_estado / "memoria")
    ctx.register_hook("pre_llm_call", origen_memoria.al_empezar_turno)
    ctx.register_hook("post_tool_call", origen_memoria.tras_herramienta)
    # Deterministas (2026-11-28): ni una tarea o un evento con una fecha que
    # no existe, ni preguntas en bucle (lasecre/calculo.py,
    # lasecre/guarda_aclaraciones.py).
    ctx.register_hook("pre_tool_call", GuardaFechas().revisar)
    ctx.register_hook("pre_tool_call", TopeAclaraciones().revisar)
    ctx.register_hook("subagent_start", guarda_hijos.al_empezar_hijo)
    ctx.register_hook("subagent_stop", guarda_hijos.al_acabar_hijo)
    # Siempre, con o sin propietario: sin él no hay sí que valga y bloquea todo.
    # También gh/git push/curl que escriben fuera, y el turno contaminado: tras
    # leer correo, WhatsApp, una web o la pantalla, lanzar o escribir a un hilo
    # de T3 pide el sí (lasecre/guarda_envios.py, 2026-11-30).
    # La marca compartida (`turno-contaminado.json`, 2026-12-07): con ella el
    # MCP no lanza un hilo pedido en un turno contaminado, le manda a la persona su
    # tarjeta. Se limpia al acabar el turno de cada sesión.
    guarda_envios = GuardaEnvios(secretaria.almacen, dueno, ahora_utc,
                                 marca=MarcaContaminacion(secretaria.rutas.raiz_estado, ahora_utc))
    ctx.register_hook("pre_tool_call", guarda_envios.revisar)
    ctx.register_hook("pre_llm_call", guarda_envios.al_empezar_turno)
    ctx.register_hook("post_tool_call", guarda_envios.tras_herramienta)
    ctx.register_hook("on_session_end", guarda_envios.al_acabar_turno)
    # Ni pagos ni envíos por cua sin el sí: lee los árboles tras cada
    # get_window_state y mira el elemento antes de cada gesto.
    guarda_cua = GuardaCua(secretaria.almacen, dueno, ahora_utc, titulo_vivo=_titulo_vivo)
    # Antes que la guarda: lo que en Chrome no entra (type_text, clic en un
    # radio) se para con la forma que sí funciona (lasecre/entrega_cua.py).
    ctx.register_hook("pre_tool_call", GestoQueNoEntra(guarda_cua).revisar)
    ctx.register_hook("pre_tool_call", guarda_cua.revisar)
    ctx.register_hook("post_tool_call", guarda_cua.anotar)
    # Detrás de las guardas. Búsqueda local (M10b): como mucho 3 búsquedas, una ronda de páginas (y
    # otra si la primera no trajo nada) y el presupuesto de evidencia, por
    # petición. Solo cuando `web_*` van por `secre-local`; la de la nube, igual.
    _enganchar_limites_web(ctx)
    # Gestos de cua en Chrome, en primer plano desde el primer intento
    # (lasecre/entrega_cua.py). Hermes sin middleware: se queda como antes.
    if hasattr(ctx, "register_middleware"):
        ctx.register_middleware("tool_request", _primer_plano_en_chrome)
        # Prompt cache (2026-11-30): de 11.776 tokens en caché (33 %) al ~99 %
        # en la 2.ª llamada y siguientes (lasecre/cache_prompt.py).
        # Con llama-server (2026-12-16): de 0 a ~24 000 tokens en caché en la
        # primera llamada de cada sesión nueva.
        ctx.register_middleware("llm_request", _cache_del_prompt)
    ctx.register_command(
        "avisos",
        secretaria.comando_avisos,
        description="Los avisos activos más recientes",
    )
    ctx.register_hook("pre_llm_call", _REANUDACIONES.al_empezar)
    ctx.register_hook("pre_llm_call", HoraDelTurno().al_empezar_turno)
    if propietario:
        ctx.register_hook("pre_gateway_dispatch", secretaria.al_entrar)
        ctx.register_hook("pre_llm_call", secretaria.voz_dudosa)
        ctx.register_hook("on_session_end", secretaria.al_acabar_turno)
        _callbacks_del_gateway(secretaria)
        clase = _clase_telegram()
        if clase is not None:
            ids_del_lote_en(clase)
        from lasecre.papeleo import Papeleo
        papeleo = PapeleoHooks(propietario, Papeleo(secretaria.almacen, ahora_utc))
        ctx.register_hook("pre_llm_call", papeleo.al_empezar_turno)
        ctx.register_hook("on_session_end", papeleo.al_acabar_turno)
        progreso = ProgresoHooks(propietario, secretaria)
        ctx.register_hook("pre_llm_call", progreso.al_empezar_turno)
        ctx.register_hook("post_tool_call", progreso.tras_herramienta)
        ctx.register_hook("pre_tool_call", progreso.antes_de_herramienta)
        ctx.register_hook("on_session_end", progreso.al_acabar_turno)
        ctx.register_hook("transform_tool_result", progreso.tapar_resultado)
        escritorio = EscritorioHooks(secretaria.rutas.raiz_estado / "escritorio.json",
                                     os.environ.get("SECRETARIA_DUENO_ESCRITORIO") or "secre",
                                     en_subagente=lambda: _en_subagente())
        ctx.register_hook("pre_llm_call", escritorio.al_empezar_turno)
        # Detrás de las guardas: si una bloquea el gesto, su motivo va primero.
        ctx.register_hook("pre_tool_call", escritorio.antes_de_herramienta)
        ctx.register_hook("post_tool_call", escritorio.tras_herramienta)
        ctx.register_hook("on_session_end", escritorio.al_acabar_turno)
        ctx.register_hook("pre_llm_call",
                          EventosHooks(propietario, secretaria.rutas.raiz_estado).al_empezar_turno)
        ctx.register_hook("pre_llm_call",
                          HilosDelTurno(propietario, secretaria.rutas.raiz_estado).al_empezar_turno)
        # El rastro de pasos (fase E), detrás de las guardas: un paso que
        # bloquean no llega a contarse como empezado.
        # La narración también fija el canal del turno y, en un turno de la
        # app, le manda el paso en curso (`ChatAppHooks`) en vez de narrar.
        narracion = Narracion(propietario)
        ctx.register_hook("pre_llm_call", narracion.al_empezar_turno)
        ctx.register_hook("pre_tool_call", narracion.antes_de_herramienta)
        ctx.register_hook("post_tool_call", narracion.tras_herramienta)
        ctx.register_hook("post_api_request", narracion.tras_llamada_al_modelo)
        ctx.register_hook("api_request_error", narracion.error_del_modelo)
        ctx.register_hook("on_session_end", narracion.al_acabar_turno)
    else:
        # Una instancia nueva, sin Telegram: el chat de la app sí entra (por
        # el webhook), y nada más pasa por el intercept.
        ctx.register_hook("pre_gateway_dispatch", secretaria.al_entrar_sin_dueno)
        # Sin propietario, `_entero(None)` es 0 y cualquier remitente anónimo
        # coincidiría con él: podría cerrar la ventana 2FA de la persona o aprobar
        # una entrega. Mejor sin intercept y ruidoso que con intercept y
        # abierto a cualquiera.
        # Con `instancia.toml` (una instancia nueva) no tener Telegram es lo
        # normal; sin él (la caja de la persona), es un perfil roto.
        if sin_telegram:
            # El paso en curso también llega a la app (sin Narracion, que es de Telegram).
            hooks_app = ChatAppHooks(PROPIETARIO_APP, None, sin_telegram=True)
            ctx.register_hook("pre_llm_call", hooks_app.contexto_del_turno)
            ctx.register_hook("pre_tool_call", hooks_app.antes_de_herramienta)
            ctx.register_hook("post_tool_call", hooks_app.tras_herramienta)
            ctx.register_hook("on_session_end", hooks_app.al_acabar_turno)
            logger.info("secretaria-upc: instancia sin Telegram; la app entra por el webhook "
                        "y las aprobaciones van a la app")
        else:
            logger.error(
                "secretaria-upc: no hay propietario (TELEGRAM_ALLOWED_USERS o "
                "SECRETARIA_PROPIETARIO en el .env del perfil). El intercept de "
                "2FA y de aprobaciones queda DESACTIVADO."
            )
    # Dos fallos seguidos → escalar (M7). La última en transform_tool_result.
    dos_fallos = DosFallosHooks()
    ctx.register_hook("pre_llm_call", dos_fallos.al_empezar_turno)
    ctx.register_hook("transform_tool_result", dos_fallos.tras_herramienta)
    ctx.register_command(
        "cuotas",
        lambda _args="": bloque_cuotas(),
        description="Cuota de las dos cuentas de Codex y de Antigravity",
    )
    ctx.register_command(
        "estado",
        secretaria.comando_estado,
        description="Tareas activas de la secretaria y esperas abiertas",
    )
    ctx.register_command(
        "parar",
        secretaria.comando_parar,
        description="Cancela las tareas de la secretaria y cierra las esperas",
    )
    ctx.register_command(
        "modelo",
        secretaria.comando_modelo,
        description="Ver o cambiar el modelo de la secretaria (sol, luna, luna-medium)",
        args_hint="[sol|luna|luna-medium]",
    )
    ctx.register_command(
        "sesiones",
        secretaria.comando_sesiones,
        description="Estado del runtime T3 y pings pendientes",
    )
    ctx.register_command(
        "box",
        secretaria.comando_box,
        description="Salud del acceso al devbox (ssh, tailscaled, docker)",
    )
    _montar_triggers(ctx, secretaria)
    if propietario or sin_telegram:
        secretaria.vigilante.arrancar()
    logger.info("secretaria-upc lista (propietario=%s)", propietario or "SIN DEFINIR")
    return None


# --- ayudas de entorno ----------------------------------------------------


def _editar_cron(id_: str, proveedor: str, modelo: str) -> None:
    """Fija proveedor y modelo de un cron con la API de Hermes (toma el cerrojo de jobs.json)."""
    from cron.jobs import update_job

    if update_job(id_, {"provider": proveedor, "model": modelo}) is None:
        raise RuntimeError(f"el cron {id_} ya no existe")


def _restante_suscripcion(eleccion) -> str:
    """«queda un 88 % de la sesión…» con el /usage de Hermes, o vacío si no se sabe."""
    try:
        from agent.account_usage import fetch_account_usage
        from hermes_cli.runtime_provider import resolve_runtime_provider

        runtime = resolve_runtime_provider(requested=eleccion.provider, target_model=eleccion.model)
        foto = fetch_account_usage(eleccion.provider, base_url=runtime.get("base_url"),
                                   api_key=runtime.get("api_key"))
    except Exception:  # noqa: BLE001 — sin datos de uso, /modelo sigue funcionando
        return ""
    if foto is None or foto.unavailable_reason:
        return ""
    partes = [f"{v.label.lower()} {max(0, round(100 - v.used_percent))} %"
              for v in foto.windows if v.used_percent is not None]
    return f"te queda de la suscripción: {', '.join(partes)}" if partes else ""


def _ruta_feedback_trabajo() -> Path:
    # El home de la cuenta, no el del perfil de Hermes.
    casa = Path(pwd.getpwuid(os.getuid()).pw_dir)
    return Path(os.environ.get("SECRE_FEEDBACK_TRABAJO")
                or casa / feedback_trabajo.RUTA)


def _rutas() -> Rutas:
    campos = {}
    for variable, campo in (
        ("SECRETARIA_RAIZ_ESTADO", "raiz_estado"),
    ):
        valor = os.environ.get(variable)
        if valor:
            campos[campo] = Path(valor)
    return Rutas(**campos)


def _es_instancia(raiz: Path) -> bool:
    """¿Hay `instancia.toml` (aunque esté roto)? Sin él, la caja de la persona."""
    from lasecre import instancia

    try:
        return instancia.leer(raiz) is not None
    except instancia.InstanciaRota:
        return True


def _propietario() -> int:
    """El primer id de `TELEGRAM_ALLOWED_USERS`, o `SECRETARIA_PROPIETARIO`."""
    crudo = os.environ.get("SECRETARIA_PROPIETARIO") or os.environ.get(
        "TELEGRAM_ALLOWED_USERS", ""
    )
    return _entero(crudo.split(",")[0].strip() if crudo else None)


def _env_del_perfil():
    perfil = os.environ.get("SECRETARIA_ENV_PERFIL")
    if perfil:
        return perfil
    casa = os.environ.get("HERMES_HOME")
    return str(Path(casa) / ".env") if casa else None


def _clarify():
    """`tools.clarify_gateway`, o None fuera del gateway (tests incluidos)."""
    try:
        from tools import clarify_gateway
    except Exception:  # noqa: BLE001 — importar Hermes no es obligatorio
        return None
    return clarify_gateway


def _clave_de_sesion(fuente, gateway) -> str:
    """La misma clave que calcula el adapter, o una equivalente si no se puede."""
    try:
        from gateway.session import build_session_key

        extra = getattr(getattr(gateway, "config", None), "extra", None) or {}
        return build_session_key(
            fuente,
            group_sessions_per_user=extra.get("group_sessions_per_user", True),
            thread_sessions_per_user=extra.get("thread_sessions_per_user", False),
        )
    except Exception:  # noqa: BLE001
        plataforma = getattr(getattr(fuente, "platform", None), "value", "telegram")
        tipo = getattr(fuente, "chat_type", "dm")
        return f"agent:main:{plataforma}:{tipo}:{getattr(fuente, 'chat_id', '')}"


def _es_parada(texto: str) -> bool:
    primera = texto.strip().split()[0].lower() if texto.strip() else ""
    return primera.split("@")[0] in {"/stop", "/parar"}


def _entero(valor) -> int:
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return 0
