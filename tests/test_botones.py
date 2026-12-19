"""Botones de acción de las tarjetas: fichas de un solo uso (plan, sección 2.5).

`callback_data` es «s:<acción>:<ficha>», con una ficha aleatoria de 10
caracteres que apunta a una fila de la tabla `acciones`. Solo el dueño la
gasta, una vez y antes de que caduque. Resolver devuelve qué se ha hecho en
el dominio: responder a la pregunta de un hilo de T3 o pararlo.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from lasecre import botones, tarjetas

DUENO = 7
AHORA = datetime(2026, 11, 21, 17, 52, tzinfo=timezone.utc)  # 18:52 en Madrid
HILO = "mcp:aaaa-1111"
DATOS = {"threadId": HILO, "requestId": "req-1", "questionId": "q1",
         "respuesta": "si", "etiqueta": "Sí, bórralos"}


class T3:
    def __init__(self, falla: Exception | None = None):
        self.llamadas: list[tuple[str, dict]] = []
        self.falla = falla

    def llamar(self, herramienta, **args):
        self.llamadas.append((herramienta, args))
        if self.falla:
            raise self.falla
        return {"ok": True}


@pytest.fixture
def libro(tmp_path):
    return botones.Botones(tmp_path)


def test_la_ficha_tiene_10_caracteres_y_cabe_en_64_bytes(libro):
    callback = libro.crear("responder", f"hilo:{HILO}", DATOS, AHORA)
    prefijo, accion, ficha = callback.split(":")
    assert (prefijo, accion) == ("s", "responder")
    assert len(ficha) == 10 and ficha.isalnum()
    assert len(callback.encode()) <= 64


def test_una_accion_demasiado_larga_no_cabe(libro):
    with pytest.raises(ValueError):
        libro.crear("x" * 60, "hilo:1", {}, AHORA)


def test_la_misma_accion_de_la_misma_tarjeta_reutiliza_la_ficha(libro):
    """La tarjeta del hilo se repinta cada pocos minutos: con una ficha nueva
    cada vez, el teclado cambiaría y la tarjeta se editaría sin motivo."""
    uno = libro.crear("parar", f"hilo:{HILO}", {"threadId": HILO}, AHORA)
    dos = libro.crear("parar", f"hilo:{HILO}", {"threadId": HILO}, AHORA + timedelta(minutes=5))
    otra = libro.crear("parar", "hilo:otro", {"threadId": "otro"}, AHORA)
    assert uno == dos and otra != uno


def test_responder_contesta_la_pregunta_en_t3_y_se_gasta(libro):
    callback = libro.crear("responder", f"hilo:{HILO}", DATOS, AHORA)
    t3 = T3()
    resultado = libro.resolver(callback, DUENO, DUENO, AHORA, t3)
    assert resultado.ok and resultado.accion == "responder"
    assert t3.llamadas == [("t3_pending_request", {
        "action": "respond", "threadId": HILO, "requestId": "req-1", "answers": {"q1": "si"}})]
    assert resultado.linea == "Has respondido «Sí, bórralos» a las 18:52"
    assert resultado.tarjeta == f"hilo:{HILO}"

    otra_vez = libro.resolver(callback, DUENO, DUENO, AHORA, T3())
    assert not otra_vez.ok and "ya" in otra_vez.aviso.lower()


def test_parar_interrumpe_el_hilo(libro):
    callback = libro.crear("parar", f"hilo:{HILO}", {"threadId": HILO}, AHORA)
    t3 = T3()
    resultado = libro.resolver(callback, DUENO, DUENO, AHORA, t3)
    assert resultado.ok
    assert t3.llamadas[0][0] == "t3_thread_interrupt"
    assert t3.llamadas[0][1]["threadId"] == HILO
    assert resultado.linea == "Parado a las 18:52"


def test_un_fallo_de_t3_se_dice_en_palabras_y_la_excepcion_queda_en_el_log(libro, caplog):
    """La persona lee «No he podido hablar con T3», sin el nombre de la excepción.
    La excepción entera sigue en el log, para quien tenga que mirarlo."""
    callback = libro.crear("responder", f"hilo:{HILO}", DATOS, AHORA)
    with caplog.at_level("WARNING", logger="lasecre.botones"):
        resultado = libro.resolver(callback, DUENO, DUENO, AHORA, T3(ConnectionError("red caída")))
    assert not resultado.ok
    assert resultado.aviso == "No he podido hablar con T3. Prueba otra vez o contesta allí."
    assert "ConnectionError" not in resultado.aviso
    registro = [r for r in caplog.records if r.name == "lasecre.botones"]
    assert registro and registro[0].exc_info and registro[0].exc_info[0] is ConnectionError
    # El botón sigue valiendo para reintentar.
    assert libro.resolver(callback, DUENO, DUENO, AHORA, T3()).ok


def test_solo_el_dueno_gasta_la_ficha(libro):
    callback = libro.crear("responder", f"hilo:{HILO}", DATOS, AHORA)
    t3 = T3()
    ajeno = libro.resolver(callback, 99, DUENO, AHORA, t3)
    assert not ajeno.ok and t3.llamadas == []
    # Sin dueño configurado no vale nadie.
    assert not libro.resolver(callback, 0, 0, AHORA, t3).ok
    assert libro.resolver(callback, DUENO, DUENO, AHORA, t3).ok


def test_una_ficha_caducada_no_hace_nada(libro):
    callback = libro.crear("responder", f"hilo:{HILO}", DATOS, AHORA, caduca=timedelta(hours=1))
    t3 = T3()
    resultado = libro.resolver(callback, DUENO, DUENO, AHORA + timedelta(hours=2), t3)
    assert not resultado.ok and "caduc" in resultado.aviso.lower() and t3.llamadas == []


def test_una_ficha_caducada_no_se_reutiliza_al_repintar(libro):
    vieja = libro.crear("parar", "hilo:1", {"threadId": "1"}, AHORA, caduca=timedelta(hours=1))
    nueva = libro.crear("parar", "hilo:1", {"threadId": "1"}, AHORA + timedelta(hours=2))
    assert nueva != vieja


def test_una_ficha_desconocida_o_mal_formada_no_hace_nada(libro):
    t3 = T3()
    for callback in ("s:responder:noexiste12", "s:responder", "sv:+:x", "", "s::"):
        assert not libro.resolver(callback, DUENO, DUENO, AHORA, t3).ok
    assert t3.llamadas == []


def test_la_accion_del_callback_ha_de_ser_la_de_la_ficha(libro):
    callback = libro.crear("responder", f"hilo:{HILO}", DATOS, AHORA)
    ficha = callback.rsplit(":", 1)[1]
    t3 = T3()
    assert not libro.resolver(f"s:parar:{ficha}", DUENO, DUENO, AHORA, t3).ok
    assert t3.llamadas == []


def test_si_t3_falla_la_ficha_sigue_valiendo(libro):
    """Un fallo de T3 no puede dejar la pregunta sin contestar y el botón gastado."""
    callback = libro.crear("responder", f"hilo:{HILO}", DATOS, AHORA)
    malo = libro.resolver(callback, DUENO, DUENO, AHORA, T3(falla=RuntimeError("T3 caído")))
    assert not malo.ok and "T3" in malo.aviso
    assert libro.resolver(callback, DUENO, DUENO, AHORA, T3()).ok


def test_una_pregunta_que_ya_no_esta_pendiente_gasta_la_ficha(libro):
    """Contestada en la app de T3: el botón no puede quedarse vivo para siempre."""
    callback = libro.crear("responder", f"hilo:{HILO}", DATOS, AHORA)
    error = RuntimeError("t3_pending_request: Unknown pending request req-1")
    malo = libro.resolver(callback, DUENO, DUENO, AHORA, T3(falla=error))
    assert not malo.ok and "ya no" in malo.aviso.lower()
    assert not libro.resolver(callback, DUENO, DUENO, AHORA, T3()).ok


def test_al_resolver_la_tarjeta_pierde_los_botones_y_dice_que_se_respondio(tmp_path, libro):
    hecha = tarjetas.Libro(tmp_path)
    hecha.poner(f"hilo:{HILO}", "necesito", "telegram:42", "701",
                "Te necesito · migrar tests\nTe pregunta: ¿borro?", AHORA,
                {"inline_keyboard": [[{"text": "Sí", "callback_data": "s:responder:x"}]]},
                estado="pregunta")
    callback = libro.crear("responder", f"hilo:{HILO}", DATOS, AHORA)
    resultado = libro.resolver(callback, DUENO, DUENO, AHORA, T3())
    assert resultado.html == ("Te necesito · migrar tests\nTe pregunta: ¿borro?\n"
                              "Has respondido «Sí, bórralos» a las 18:52")
    fila = hecha.buscar(f"hilo:{HILO}")
    assert fila.estado == "resuelto" and fila.texto == resultado.html


def test_la_tabla_vive_en_el_libro_de_tarjetas(tmp_path, libro):
    libro.crear("parar", "hilo:1", {"threadId": "1"}, AHORA)
    assert (tmp_path / tarjetas.FICHERO_LIBRO).exists()
    assert oct((tmp_path / tarjetas.FICHERO_LIBRO).stat().st_mode & 0o777) == "0o600"


# --- fase 5: aprobaciones con botones (plan 2.2, 2.5 y fase 5) -----------------------
#
# Cada solicitud de aprobación de la secre sale como tarjeta `necesito` con la
# acción exacta. Cada ficha va ligada al id y a la huella (sha256) de la
# solicitud que guarda `Almacen`; al pulsar se comprueba que la solicitud sigue
# siendo esa, que está pendiente y que pulsa su dueño, y se resuelve por el
# mismo dominio de permisos que el «vale» por texto.

import json as _json  # noqa: E402

from lasecre import aprobaciones, render  # noqa: E402
from lasecre.almacen import Almacen, EstadoSolicitud, TipoSolicitud  # noqa: E402
from lasecre.guarda_envios import sesion_vigente  # noqa: E402
from lasecre.permisos import Accion  # noqa: E402

CORREO = ("correo a secretaria@ejemplo.org\n"
          "Asunto: Solicitud de cambio de grupo\n"
          "Hola, quería pedir el cambio al grupo 20. Gracias. <b>no es html</b>\n"
          "Visto en https://ejemplo.org/normativa a las 18:47:33")


@pytest.fixture
def almacen(tmp_path):
    with Almacen(tmp_path / "estado.sqlite3") as a:
        yield a


def pedir(almacen, accion=Accion.ENVIAR, detalle=CORREO, propietario=DUENO, ahora=AHORA,
          timeout_s=120):
    return almacen.crear_solicitud(TipoSolicitud.APROBACION, accion.value, propietario, ahora,
                                   timeout_s=timeout_s, detalle=detalle, accion=accion)


def publicada(tmp_path, libro, solicitud, con_botones=True):
    """La tarjeta pintada y apuntada en el libro, como la deja el plugin."""
    tarjeta = aprobaciones.tarjeta(solicitud, libro, AHORA, con_botones=con_botones)
    html, teclado = render.pintar(tarjeta)
    tarjetas.Libro(tmp_path).poner(tarjeta.clave, "necesito", "telegram:42", "801", html, AHORA,
                                   teclado, estado="aprobacion", contexto=tarjeta.contexto)
    return tarjeta, html, teclado


def textos_de(teclado):
    return [b["text"] for fila in teclado["inline_keyboard"] for b in fila]


# El texto de cada botón cambia con lo que se aprueba («Enviar», «Adelante»…);
# la acción, no. Las pruebas de la lógica van por acción.
_ACCION_DE = {"Enviar": "Aprobar", "Entregar": "Aprobar", "Borrar": "Aprobar",
              "Adelante": "Aprobar", "Sí": "Aprobar", "Sí, esta sesión": "Esta sesión",
              "No enviar": "Rechazar", "No entregar": "Rechazar", "No borrar": "Rechazar",
              "No": "Rechazar"}


def botones_de(teclado):
    return {_ACCION_DE.get(b["text"], b["text"]): b.get("callback_data")
            for fila in teclado["inline_keyboard"] for b in fila}


def resolutor(almacen):
    return aprobaciones.Resolutor(almacen)


def test_la_tarjeta_ensena_la_accion_exacta_con_el_contenido_plegado(tmp_path, libro, almacen):
    solicitud = pedir(almacen)
    tarjeta, html, teclado = publicada(tmp_path, libro, solicitud)
    assert tarjeta.clase == "necesito" and tarjeta.clave == f"aprobacion:{solicitud.id}"
    primera = html.splitlines()[0]
    assert primera == "Tengo listo el correo a secretaria@ejemplo.org. Míralo:"
    # «Asunto:» se dice en una frase, con el valor tal cual.
    assert "\nVa con el asunto «Solicitud de cambio de grupo»." in html
    # El texto del correo va plegado, escapado y sin tocar: ni la URL sale a un
    # botón ni la hora pierde los segundos. Lo aprobado es lo que se lee.
    plegado = html.split("<blockquote expandable>", 1)[1]
    assert "&lt;b&gt;no es html&lt;/b&gt;" in plegado
    assert "https://ejemplo.org/normativa a las 18:47:33" in plegado
    visible = render.a_texto(html)
    for linea in CORREO.splitlines()[2:]:
        assert linea in visible
    assert "secretaria@ejemplo.org" in visible and "Solicitud de cambio de grupo" in visible
    assert "«envíalo» o «no»" in visible  # el camino por texto se dice en la tarjeta
    assert textos_de(teclado) == ["Enviar", "No enviar"]


def test_algo_irreversible_solo_tiene_aprobar_y_rechazar(tmp_path, libro, almacen):
    for accion, textos in ((Accion.ENVIAR, ["Enviar", "No enviar"]),
                           (Accion.ENTREGAR, ["Entregar", "No entregar"]),
                           (Accion.BORRAR, ["Borrar", "No borrar"]),
                           (Accion.IRREVERSIBLE, ["Adelante", "No"])):
        _, _, teclado = publicada(tmp_path, libro, pedir(almacen, accion, detalle="x"))
        assert list(botones_de(teclado)) == ["Aprobar", "Rechazar"]
        assert textos_de(teclado) == textos


def test_un_comando_reversible_tiene_ademas_esta_sesion(tmp_path, libro, almacen):
    _, html, teclado = publicada(tmp_path, libro, pedir(almacen, Accion.COMANDO,
                                                        detalle="el hilo «migrar tests» quiere ejecutar `uv sync`"))
    assert list(botones_de(teclado)) == ["Aprobar", "Esta sesión", "Rechazar"]
    assert textos_de(teclado) == ["Adelante", "Sí, esta sesión", "No"]
    assert html.splitlines()[0] == "El hilo «migrar tests» quiere ejecutar `uv sync`."


def test_la_ficha_va_ligada_al_id_y_a_la_huella_de_la_solicitud(tmp_path, libro, almacen):
    solicitud = pedir(almacen)
    assert len(solicitud.huella) == 64 and solicitud.huella == almacen.solicitud(solicitud.id).huella
    _, _, teclado = publicada(tmp_path, libro, solicitud)
    for callback in botones_de(teclado).values():
        accion = libro.leer(callback)
        assert accion.tarjeta == f"aprobacion:{solicitud.id}"
        assert accion.datos == {"solicitud": solicitud.id, "huella": solicitud.huella}
        assert accion.caduca == solicitud.expira_en


def test_aprobar_aprueba_exactamente_la_solicitud_de_la_tarjeta(tmp_path, libro, almacen):
    una = pedir(almacen, detalle="correo a uno@ejemplo.org")
    otra = pedir(almacen, detalle="correo a otra@ejemplo.org")
    _, _, teclado_una = publicada(tmp_path, libro, una)
    publicada(tmp_path, libro, otra)
    resultado = libro.resolver(botones_de(teclado_una)["Aprobar"], DUENO, DUENO, AHORA, T3(),
                               aprobar=resolutor(almacen))
    assert resultado.ok and resultado.accion == "aprobar"
    assert resultado.linea == "Aprobado a las 18:52"
    assert resultado.html.endswith("\nAprobado a las 18:52")
    assert almacen.solicitud(una.id).estado is EstadoSolicitud.CONCEDIDA
    assert almacen.solicitud(otra.id).estado is EstadoSolicitud.PENDIENTE
    assert tarjetas.Libro(tmp_path).buscar(f"aprobacion:{una.id}").estado == "resuelto"


def test_al_aprobar_se_gastan_tambien_los_demas_botones_de_la_tarjeta(tmp_path, libro, almacen):
    solicitud = pedir(almacen)
    _, _, teclado = publicada(tmp_path, libro, solicitud)
    cb = botones_de(teclado)
    assert libro.resolver(cb["Aprobar"], DUENO, DUENO, AHORA, T3(), aprobar=resolutor(almacen)).ok
    tarde = libro.resolver(cb["Rechazar"], DUENO, DUENO, AHORA, T3(), aprobar=resolutor(almacen))
    assert not tarde.ok and almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA


def test_rechazar_rechaza(tmp_path, libro, almacen):
    solicitud = pedir(almacen)
    _, _, teclado = publicada(tmp_path, libro, solicitud)
    resultado = libro.resolver(botones_de(teclado)["Rechazar"], DUENO, DUENO, AHORA, T3(),
                               aprobar=resolutor(almacen))
    assert resultado.ok and resultado.linea == "Rechazado"
    assert almacen.solicitud(solicitud.id).estado is EstadoSolicitud.RECHAZADA


def test_un_boton_es_de_un_solo_uso(tmp_path, libro, almacen):
    solicitud = pedir(almacen)
    _, _, teclado = publicada(tmp_path, libro, solicitud)
    cb = botones_de(teclado)["Aprobar"]
    assert libro.resolver(cb, DUENO, DUENO, AHORA, T3(), aprobar=resolutor(almacen)).ok
    otra_vez = libro.resolver(cb, DUENO, DUENO, AHORA, T3(), aprobar=resolutor(almacen))
    assert not otra_vez.ok and "ya" in otra_vez.aviso.lower()


def test_solo_el_dueno_aprueba(tmp_path, libro, almacen):
    solicitud = pedir(almacen)
    _, _, teclado = publicada(tmp_path, libro, solicitud)
    cb = botones_de(teclado)["Aprobar"]
    assert not libro.resolver(cb, 99, DUENO, AHORA, T3(), aprobar=resolutor(almacen)).ok
    assert not libro.resolver(cb, 0, 0, AHORA, T3(), aprobar=resolutor(almacen)).ok
    assert almacen.solicitud(solicitud.id).estado is EstadoSolicitud.PENDIENTE
    assert libro.resolver(cb, DUENO, DUENO, AHORA, T3(), aprobar=resolutor(almacen)).ok


def test_una_solicitud_de_otro_propietario_no_se_aprueba(tmp_path, libro, almacen):
    """El dominio de permisos vuelve a mirar al propietario de la solicitud."""
    solicitud = pedir(almacen, propietario=DUENO + 1)
    _, _, teclado = publicada(tmp_path, libro, solicitud)
    resultado = libro.resolver(botones_de(teclado)["Aprobar"], DUENO, DUENO, AHORA, T3(),
                               aprobar=resolutor(almacen))
    assert not resultado.ok
    assert almacen.solicitud(solicitud.id).estado is EstadoSolicitud.PENDIENTE


def test_si_la_accion_cambia_despues_de_ensenarla_el_boton_no_aprueba(tmp_path, libro, almacen):
    """Lo que se aprueba ha de ser lo que enseña la tarjeta."""
    solicitud = pedir(almacen)
    _, _, teclado = publicada(tmp_path, libro, solicitud)
    almacen.conexion.execute("UPDATE solicitudes SET detalle = ? WHERE id = ?",
                             ("correo a otra-persona@ejemplo.org", solicitud.id))
    resultado = libro.resolver(botones_de(teclado)["Aprobar"], DUENO, DUENO, AHORA, T3(),
                               aprobar=resolutor(almacen))
    assert not resultado.ok and "no coincide" in resultado.aviso.lower()
    assert resultado.quitar  # la tarjeta pierde los botones
    assert almacen.solicitud(solicitud.id).estado is EstadoSolicitud.PENDIENTE


def test_una_huella_recalculada_a_mano_tampoco_cuela(tmp_path, libro, almacen):
    """Cambiar el detalle y su huella guardada no basta: la ficha lleva la de
    lo que se enseñó."""
    from lasecre.almacen import huella_accion

    solicitud = pedir(almacen)
    _, _, teclado = publicada(tmp_path, libro, solicitud)
    nuevo = "correo a otra-persona@ejemplo.org"
    almacen.conexion.execute("UPDATE solicitudes SET detalle = ?, huella = ? WHERE id = ?", (
        nuevo, huella_accion(solicitud.id, solicitud.tipo, solicitud.asunto, solicitud.propietario,
                             solicitud.creada_en, nuevo, solicitud.accion), solicitud.id))
    resultado = libro.resolver(botones_de(teclado)["Aprobar"], DUENO, DUENO, AHORA, T3(),
                               aprobar=resolutor(almacen))
    assert not resultado.ok
    assert almacen.solicitud(solicitud.id).estado is EstadoSolicitud.PENDIENTE


def test_una_ficha_fabricada_con_la_solicitud_de_otra_tarjeta_no_vale(tmp_path, libro, almacen):
    una, otra = pedir(almacen), pedir(almacen, detalle="borrar todo")
    publicada(tmp_path, libro, una)
    callback = libro.crear("aprobar", f"aprobacion:{una.id}",
                           {"solicitud": otra.id, "huella": otra.huella}, AHORA)
    resultado = libro.resolver(callback, DUENO, DUENO, AHORA, T3(), aprobar=resolutor(almacen))
    assert not resultado.ok
    assert almacen.solicitud(otra.id).estado is EstadoSolicitud.PENDIENTE


def test_una_solicitud_ya_resuelta_por_texto_deja_gastados_sus_botones(tmp_path, libro, almacen):
    solicitud = pedir(almacen)
    _, html, teclado = publicada(tmp_path, libro, solicitud)
    almacen.resolver(solicitud.id, EstadoSolicitud.CONCEDIDA, AHORA)  # el «vale»
    canal = CanalApuntado()
    aprobaciones.cerrar(tmp_path, almacen.solicitud(solicitud.id), AHORA, canal)
    assert canal.ediciones == [("telegram:42", "801", html + "\nAprobado a las 18:52", None)]
    for callback in botones_de(teclado).values():
        assert libro.leer(callback).usada_en is not None
        assert not libro.resolver(callback, DUENO, DUENO, AHORA, T3(), aprobar=resolutor(almacen)).ok
    # Cerrar otra vez no edita dos veces.
    aprobaciones.cerrar(tmp_path, almacen.solicitud(solicitud.id), AHORA, canal)
    assert len(canal.ediciones) == 1


def test_aunque_la_ficha_siga_viva_una_solicitud_resuelta_no_se_reaprueba(tmp_path, libro, almacen):
    """Sin `cerrar` (el plugin no pudo editar): el botón tampoco hace nada."""
    solicitud = pedir(almacen)
    _, _, teclado = publicada(tmp_path, libro, solicitud)
    almacen.resolver(solicitud.id, EstadoSolicitud.RECHAZADA, AHORA)
    resultado = libro.resolver(botones_de(teclado)["Aprobar"], DUENO, DUENO, AHORA, T3(),
                               aprobar=resolutor(almacen))
    assert not resultado.ok and resultado.quitar
    assert almacen.solicitud(solicitud.id).estado is EstadoSolicitud.RECHAZADA


def test_una_solicitud_caducada_no_se_aprueba(tmp_path, libro, almacen):
    solicitud = pedir(almacen, timeout_s=120)
    _, _, teclado = publicada(tmp_path, libro, solicitud)
    tarde = AHORA + timedelta(seconds=121)
    resultado = libro.resolver(botones_de(teclado)["Aprobar"], DUENO, DUENO, tarde, T3(),
                               aprobar=resolutor(almacen))
    assert not resultado.ok
    assert almacen.solicitud(solicitud.id).estado is not EstadoSolicitud.CONCEDIDA


def test_un_callback_de_sesion_fabricado_para_algo_irreversible_se_rechaza(tmp_path, libro,
                                                                            almacen):
    """Aunque la ficha exista con la huella buena (alguien la metió en la
    tabla), «Esta sesión» no aprueba un envío ni deja sesión abierta."""
    solicitud = pedir(almacen)
    publicada(tmp_path, libro, solicitud)
    with libro.libro.conexion() as conexion:
        conexion.execute(
            "INSERT INTO acciones (ficha, accion, tarjeta, datos, creada, caduca)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            ("Fabricad01", "sesion", f"aprobacion:{solicitud.id}",
             _json.dumps({"solicitud": solicitud.id, "huella": solicitud.huella}, sort_keys=True),
             AHORA.isoformat(), (AHORA + timedelta(hours=1)).isoformat()))
    resultado = libro.resolver("s:sesion:Fabricad01", DUENO, DUENO, AHORA, T3(),
                               aprobar=resolutor(almacen))
    assert not resultado.ok and "uno por uno" in resultado.aviso.lower()
    assert almacen.solicitud(solicitud.id).estado is EstadoSolicitud.PENDIENTE
    assert sesion_vigente(almacen, Accion.ENVIAR, DUENO, None, AHORA) is None


def test_crear_un_boton_de_sesion_para_algo_irreversible_no_se_puede(libro, almacen):
    solicitud = pedir(almacen)
    with pytest.raises(ValueError):
        aprobaciones.boton(libro, solicitud, "sesion", AHORA)


def test_esta_sesion_aprueba_el_comando_y_abre_la_sesion(tmp_path, libro, almacen):
    solicitud = pedir(almacen, Accion.COMANDO, detalle="ejecutar `uv sync`")
    _, _, teclado = publicada(tmp_path, libro, solicitud)
    resultado = libro.resolver(botones_de(teclado)["Esta sesión"], DUENO, DUENO, AHORA, T3(),
                               aprobar=resolutor(almacen))
    assert resultado.ok and resultado.linea == "Aprobado para esta sesión, hasta las 19:22"
    assert almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA
    assert sesion_vigente(almacen, Accion.COMANDO, DUENO, None, AHORA) == solicitud.id


def proactivo(almacen):
    """La tarjeta de un hilo que la secre lanza por su cuenta y escribe."""
    from lasecre.almacen import ASUNTO_SIN_SESION

    return almacen.crear_solicitud(TipoSolicitud.APROBACION, ASUNTO_SIN_SESION, DUENO, AHORA,
                                   timeout_s=120, accion=Accion.COMANDO,
                                   detalle="lanzar un hilo de T3 que cambia cosas en secre: x")


def test_un_hilo_proactivo_que_escribe_solo_tiene_aprobar_y_rechazar(tmp_path, libro, almacen):
    """«Esta sesión» es para lo que la persona tiene delante: un sí a un hilo que
    decide la secre no abre media hora de `comando` para todo lo demás."""
    solicitud = proactivo(almacen)
    _, _, teclado = publicada(tmp_path, libro, solicitud)
    assert list(botones_de(teclado)) == ["Aprobar", "Rechazar"]
    with pytest.raises(ValueError):
        aprobaciones.boton(libro, solicitud, "sesion", AHORA)


def test_un_callback_de_sesion_viejo_en_un_hilo_proactivo_no_abre_sesion(tmp_path, libro,
                                                                         almacen):
    """Una ficha de «Esta sesión» que llega igual (de antes del arreglo, o
    metida a mano) no aprueba ni abre sesión; las otras dos barreras, tampoco."""
    from lasecre.almacen import SesionNoAdmitida
    from lasecre.guarda_envios import conceder_sesion

    solicitud = proactivo(almacen)
    publicada(tmp_path, libro, solicitud)
    with libro.libro.conexion() as conexion:
        conexion.execute(
            "INSERT INTO acciones (ficha, accion, tarjeta, datos, creada, caduca)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            ("Viejaaa001", "sesion", f"aprobacion:{solicitud.id}",
             _json.dumps({"solicitud": solicitud.id, "huella": solicitud.huella}, sort_keys=True),
             AHORA.isoformat(), (AHORA + timedelta(hours=1)).isoformat()))
    resultado = libro.resolver("s:sesion:Viejaaa001", DUENO, DUENO, AHORA, T3(),
                               aprobar=resolutor(almacen))
    assert not resultado.ok
    assert almacen.solicitud(solicitud.id).estado is EstadoSolicitud.PENDIENTE
    assert sesion_vigente(almacen, Accion.COMANDO, DUENO, None, AHORA) is None
    with pytest.raises(SesionNoAdmitida):
        conceder_sesion(almacen, solicitud, AHORA)
    with pytest.raises(SesionNoAdmitida):
        almacen.conceder_sesion(solicitud.id, Accion.COMANDO, DUENO, None, AHORA,
                                AHORA + timedelta(minutes=30))
    assert sesion_vigente(almacen, Accion.COMANDO, DUENO, None, AHORA) is None


def test_sin_resolutor_un_boton_de_aprobar_no_hace_nada(tmp_path, libro, almacen):
    solicitud = pedir(almacen)
    _, _, teclado = publicada(tmp_path, libro, solicitud)
    cb = botones_de(teclado)["Aprobar"]
    assert not libro.resolver(cb, DUENO, DUENO, AHORA, T3()).ok
    assert almacen.solicitud(solicitud.id).estado is EstadoSolicitud.PENDIENTE
    assert libro.leer(cb).usada_en is None  # el botón sigue valiendo


def test_sin_botones_la_tarjeta_solo_dice_como_contestar(tmp_path, libro, almacen):
    _, html, teclado = publicada(tmp_path, libro, pedir(almacen), con_botones=False)
    assert teclado is None and "Contéstame «envíalo» o «no»." in render.a_texto(html)


def test_una_accion_que_no_cabe_entera_no_lleva_botones(tmp_path, libro, almacen):
    """Si la tarjeta tuviera que recortar el detalle, el botón aprobaría algo
    que no se ve entero: solo por texto."""
    largo = "correo a alguien@ejemplo.org\n" + "palabra " * 600
    _, html, teclado = publicada(tmp_path, libro, pedir(almacen, detalle=largo))
    assert teclado is None


class CanalApuntado:
    tarjetas = True

    def __init__(self):
        self.ediciones = []

    def editar(self, destino, message_id, texto, teclado=None, html=False):
        self.ediciones.append((destino, message_id, texto, teclado))


def test_un_boton_de_propuesta_viejo_ya_no_sirve(libro):
    """Las propuestas a las fichas salieron al laboratorio (plan de reducción,
    paso 3): un «aplicar» que quedara en Telegram no hace nada."""
    callback = libro.crear("aplicar", "propuesta:2026-11-23-x", {"propuesta": "x", "huella": "y"}, AHORA)
    salida = libro.resolver(callback, DUENO, DUENO, AHORA, T3())
    assert salida.ok is False and salida.aviso == "Este botón ya no sirve"
