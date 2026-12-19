"""Lazos abiertos: el almacén y la detección de correos y PRs sin red."""
from __future__ import annotations

import os
import stat
from datetime import datetime, timedelta, timezone

import pytest

from lasecre import lazos
from lasecre.lazos import Lazos, LazoError

AHORA = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)


@pytest.fixture
def almacen(tmp_path):
    return Lazos(tmp_path / "estado", reloj=lambda: AHORA)


# --- almacén ------------------------------------------------------------------


def test_el_fichero_es_privado_y_el_directorio_tambien(almacen, tmp_path):
    almacen.abrir("manual", "x", "Que conteste Marta")
    ruta = tmp_path / "estado" / lazos.FICHERO
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "estado").stat().st_mode) == 0o700


def test_la_raiz_sale_de_la_variable_de_estado(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "otra"))
    assert Lazos().ruta == tmp_path / "otra" / lazos.FICHERO


def test_abrir_no_duplica_la_misma_clave(almacen):
    primero, nuevo = almacen.abrir("pr", "o/r#1", "PR 1")
    segundo, otra_vez = almacen.abrir("pr", "o/r#1", "PR 1 otra vez")
    assert nuevo and not otra_vez and primero.id == segundo.id
    assert [l.titulo for l in almacen.listar()] == ["PR 1"]


def test_la_misma_clave_en_otro_tipo_es_otro_lazo(almacen):
    almacen.abrir("pr", "k", "a")
    almacen.abrir("manual", "k", "b")
    assert len(almacen.listar()) == 2


def test_un_lazo_cerrado_no_vuelve_por_la_deteccion_pero_si_a_mano(almacen):
    lazo, _ = almacen.abrir("pr", "o/r#2", "PR 2")
    almacen.cerrar(lazo.id, "descartado")
    otra, nuevo = almacen.abrir("pr", "o/r#2", "PR 2")
    assert not nuevo and otra.estado == "descartado"
    reabierto, nuevo = almacen.abrir("pr", "o/r#2", "PR 2", reabrir=True)
    assert nuevo and reabierto.estado == "abierto" and reabierto.ultimo_aviso is None


def test_listar_filtra_por_estado_y_tipo(almacen):
    a, _ = almacen.abrir("manual", "a", "A")
    almacen.abrir("correo", "b", "B")
    almacen.cerrar(a.id)
    assert [l.clave for l in almacen.listar()] == ["b"]
    assert [l.clave for l in almacen.listar("resuelto")] == ["a"]
    assert {l.clave for l in almacen.listar(None)} == {"a", "b"}
    assert [l.clave for l in almacen.listar(None, tipo="manual")] == ["a"]


def test_cerrar_valida_estado_e_id(almacen):
    lazo, _ = almacen.abrir("manual", "a", "A")
    with pytest.raises(LazoError):
        almacen.cerrar(lazo.id, "abierto")
    with pytest.raises(LazoError):
        almacen.cerrar(999)
    cerrado = almacen.cerrar(lazo.id, "resuelto")
    assert cerrado.estado == "resuelto"


def test_tipo_y_estado_validos(almacen):
    with pytest.raises(LazoError):
        almacen.abrir("tweet", "a", "A")
    with pytest.raises(LazoError):
        almacen.abrir("manual", "a", "  ")
    with pytest.raises(LazoError):
        almacen.listar("raro")


def test_contexto_y_fechas_vuelven_tal_cual(almacen):
    vence = AHORA + timedelta(days=3)
    lazo, _ = almacen.abrir("correo", "c", "C", detalle="Para ana@x", vence_en=vence,
                            contexto={"hilo": "h1", "cuenta": "upc"})
    leido = almacen.listar()[0]
    assert leido == lazo
    assert leido.vence_en == vence and leido.creado == AHORA
    assert leido.contexto == {"hilo": "h1", "cuenta": "upc"}


def test_vencidos_y_marcar_avisado(almacen):
    viejo, _ = almacen.abrir("manual", "v", "Vencido", vence_en=AHORA - timedelta(hours=1))
    almacen.abrir("manual", "f", "Futuro", vence_en=AHORA + timedelta(days=1))
    almacen.abrir("manual", "s", "Sin fecha")
    assert [l.id for l in almacen.vencidos(AHORA)] == [viejo.id]
    almacen.marcar_avisado(viejo.id, AHORA)
    assert almacen.vencidos(AHORA) == []
    assert almacen.listar()[0].ultimo_aviso == AHORA


def test_un_vencido_cerrado_no_sale(almacen):
    lazo, _ = almacen.abrir("manual", "v", "V", vence_en=AHORA - timedelta(hours=1))
    almacen.cerrar(lazo.id)
    assert almacen.vencidos(AHORA) == []


def test_mover_la_fecha_despues_del_aviso_vuelve_a_avisar(almacen):
    lazo, _ = almacen.abrir("manual", "v", "V", vence_en=AHORA - timedelta(days=2))
    almacen.marcar_avisado(lazo.id, AHORA - timedelta(days=1))
    almacen.abrir("manual", "v", "V", vence_en=AHORA - timedelta(hours=1), reabrir=True)
    assert [l.id for l in almacen.vencidos(AHORA)] == [lazo.id]


def test_aplicar_un_plan_es_atomico(almacen, monkeypatch):
    plan = lazos.Plan(abrir=[lazos.Deteccion("pr", "o/r#1", "A"),
                             lazos.Deteccion("pr", "o/r#2", "B")])
    hechos = almacen.aplicar(plan)
    assert [l.clave for l in hechos.abiertos] == ["o/r#1", "o/r#2"]
    malo = lazos.Plan(abrir=[lazos.Deteccion("pr", "o/r#3", "C"),
                             lazos.Deteccion("tweet", "x", "D")])
    with pytest.raises(LazoError):
        almacen.aplicar(malo)
    assert [l.clave for l in almacen.listar()] == ["o/r#1", "o/r#2"]


# --- correos ------------------------------------------------------------------


def _msg(hilo, mid, cuando, etiquetas=("SENT",), asunto="¿Quedamos?", texto="", para="ana@x.es",
         de="marta@x.es"):
    return {"threadId": hilo, "messageId": mid, "labelIds": list(etiquetas),
            "messageTimestamp": cuando.isoformat().replace("+00:00", "Z"),
            "subject": asunto, "to": para, "sender": de, "messageText": texto}


class FuenteCorreo:
    def __init__(self, enviados=None, hilos=None, falla=()):
        self._enviados = enviados or {}
        self._hilos = hilos or {}
        self.falla = set(falla)
        self.hilos_pedidos = []

    def enviados(self, cuenta, dias):
        if cuenta in self.falla:
            raise lazos.FuenteError("caída")
        return self._enviados.get(cuenta, [])

    def hilo(self, cuenta, hilo):
        self.hilos_pedidos.append((cuenta, hilo))
        if (cuenta, hilo) in self.falla:
            raise lazos.FuenteError("caída")
        return self._hilos.get((cuenta, hilo), [])


def test_un_correo_enviado_con_pregunta_sin_respuesta_abre_lazo():
    enviado = _msg("h1", "m1", AHORA - timedelta(days=1), texto="¿Me lo confirmas?",
                   asunto="Reunión")
    fuente = FuenteCorreo({"google": [enviado]},
                          {("google", "h1"): [_msg("h1", "m0", AHORA - timedelta(days=2),
                                                   etiquetas=("INBOX",)), enviado]})
    plan = lazos.planificar_correos([], fuente, AHORA, cuentas=("google",))
    [d] = plan.abrir
    assert d.tipo == "correo" and d.clave == "google:h1:m1"
    assert "Reunión" in d.titulo
    assert d.vence_en == AHORA - timedelta(days=1) + lazos.ESPERA_CORREO
    assert d.contexto["hilo"] == "h1" and d.contexto["cuenta"] == "google"
    # Nunca el cuerpo: ni en el detalle ni en el contexto.
    assert "confirmas" not in d.detalle and "confirmas" not in str(d.contexto)


def test_sin_pregunta_ni_estrella_no_abre_nada():
    enviado = _msg("h1", "m1", AHORA - timedelta(days=1), asunto="Te paso el PDF", texto="Adjunto.")
    fuente = FuenteCorreo({"google": [enviado]}, {("google", "h1"): [enviado]})
    assert lazos.planificar_correos([], fuente, AHORA, cuentas=("google",)).abrir == []
    assert fuente.hilos_pedidos == []


def test_con_estrella_abre_aunque_no_pregunte():
    enviado = _msg("h1", "m1", AHORA - timedelta(days=1), asunto="PDF", etiquetas=("SENT", "STARRED"))
    fuente = FuenteCorreo({"upc": [enviado]}, {("upc", "h1"): [enviado]})
    [d] = lazos.planificar_correos([], fuente, AHORA, cuentas=("upc",)).abrir
    assert d.clave == "upc:h1:m1"


def test_si_el_ultimo_del_hilo_ya_es_una_respuesta_no_abre():
    enviado = _msg("h1", "m1", AHORA - timedelta(days=2))
    respuesta = _msg("h1", "m2", AHORA - timedelta(days=1), etiquetas=("INBOX",))
    fuente = FuenteCorreo({"google": [enviado]}, {("google", "h1"): [enviado, respuesta]})
    assert lazos.planificar_correos([], fuente, AHORA, cuentas=("google",)).abrir == []


def test_un_borrador_no_cuenta_como_ultimo_mensaje():
    enviado = _msg("h1", "m1", AHORA - timedelta(days=2))
    borrador = _msg("h1", "m2", AHORA - timedelta(days=1), etiquetas=("DRAFT",))
    fuente = FuenteCorreo({"google": [enviado]}, {("google", "h1"): [enviado, borrador]})
    assert len(lazos.planificar_correos([], fuente, AHORA, cuentas=("google",)).abrir) == 1


def test_dos_enviados_del_mismo_hilo_piden_el_hilo_una_vez():
    a = _msg("h1", "m1", AHORA - timedelta(days=2))
    b = _msg("h1", "m2", AHORA - timedelta(days=1))
    fuente = FuenteCorreo({"google": [b, a]}, {("google", "h1"): [a, b]})
    [d] = lazos.planificar_correos([], fuente, AHORA, cuentas=("google",)).abrir
    assert d.clave == "google:h1:m2" and fuente.hilos_pedidos == [("google", "h1")]


def test_un_hilo_ya_seguido_no_se_vuelve_a_abrir(almacen):
    enviado = _msg("h1", "m1", AHORA - timedelta(days=1))
    almacen.abrir("correo", "google:h1:m0", "x", contexto={"cuenta": "google", "hilo": "h1",
                                                            "enviado": (AHORA - timedelta(days=3)).isoformat()})
    fuente = FuenteCorreo({"google": [enviado]}, {("google", "h1"): [enviado]})
    plan = lazos.planificar_correos(almacen.listar(), fuente, AHORA, cuentas=("google",))
    assert plan.abrir == [] and plan.cerrar == []


def test_la_respuesta_cierra_el_lazo(almacen):
    enviado = _msg("h1", "m1", AHORA - timedelta(days=2))
    lazo, _ = almacen.abrir("correo", "google:h1:m1", "x",
                            contexto={"cuenta": "google", "hilo": "h1",
                                      "enviado": (AHORA - timedelta(days=2)).isoformat()})
    respuesta = _msg("h1", "m2", AHORA - timedelta(hours=3), etiquetas=("INBOX", "UNREAD"))
    fuente = FuenteCorreo({}, {("google", "h1"): [enviado, respuesta]})
    plan = lazos.planificar_correos(almacen.listar(), fuente, AHORA, cuentas=("google",))
    assert [(c.id, c.estado) for c in plan.cerrar] == [(lazo.id, "resuelto")]
    almacen.aplicar(plan)
    assert almacen.listar() == []


@pytest.mark.parametrize("de,asunto", [
    ("Mail Delivery Subsystem <mailer-daemon@googlemail.com>", "Delivery Status Notification (Failure)"),
    ("postmaster@upc.edu", "Undeliverable: ¿Quedamos?"),
    ("ana@x.es", "Respuesta automática: ¿Quedamos?"),
    ("ana@x.es", "Automatic reply: ¿Quedamos?"),
    ("ana@x.es", "Fuera de la oficina"),
])
def test_un_rebote_o_una_respuesta_automatica_no_cierra_el_lazo(almacen, de, asunto):
    enviado = _msg("h1", "m1", AHORA - timedelta(days=2))
    almacen.abrir("correo", "google:h1:m1", "x",
                  contexto={"cuenta": "google", "hilo": "h1",
                            "enviado": (AHORA - timedelta(days=2)).isoformat()})
    rebote = _msg("h1", "m2", AHORA - timedelta(hours=3), etiquetas=("INBOX",), de=de, asunto=asunto)
    fuente = FuenteCorreo({}, {("google", "h1"): [enviado, rebote]})
    assert lazos.planificar_correos(almacen.listar(), fuente, AHORA, cuentas=("google",)).cerrar == []


def test_una_interrogacion_en_una_url_no_es_pregunta():
    enviado = _msg("h1", "m1", AHORA - timedelta(days=1), asunto="Enlace",
                   texto="Mira https://ejemplo.com/a?b=1&c=2 cuando puedas.")
    fuente = FuenteCorreo({"google": [enviado]}, {("google", "h1"): [enviado]})
    assert lazos.planificar_correos([], fuente, AHORA, cuentas=("google",)).abrir == []


def test_si_la_fuente_falla_no_cierra_ni_abre(almacen):
    almacen.abrir("correo", "google:h1:m1", "x",
                  contexto={"cuenta": "google", "hilo": "h1", "enviado": AHORA.isoformat()})
    fuente = FuenteCorreo(falla=("google", ("google", "h1")))
    plan = lazos.planificar_correos(almacen.listar(), fuente, AHORA, cuentas=("google",))
    assert plan.abrir == [] and plan.cerrar == [] and plan.fallos


# --- PRs ----------------------------------------------------------------------


def _pr(numero, creado, revision="", ci="", reviews=0, draft=False, repo="marta/secre"):
    return {"repo": repo, "numero": numero, "titulo": f"PR {numero}", "url": f"https://github.com/{repo}/pull/{numero}",
            "creado": creado, "revision": revision, "ci": ci, "reviews": reviews, "borrador": draft}


class FuentePRs:
    def __init__(self, abiertos, estados=None):
        self._abiertos = abiertos
        self._estados = estados or {}

    def abiertos(self):
        if self._abiertos is None:
            raise lazos.FuenteError("gh no responde")
        return self._abiertos

    def estado(self, repo, numero):
        return self._estados.get((repo, numero))


def test_pr_sin_review_mas_de_un_dia_abre_lazo():
    fuente = FuentePRs([_pr(1, AHORA - timedelta(hours=30)), _pr(2, AHORA - timedelta(hours=3))])
    [d] = lazos.planificar_prs([], fuente, AHORA).abrir
    assert d.tipo == "pr" and d.clave == "marta/secre#1"
    assert d.vence_en == AHORA - timedelta(hours=30) + lazos.ESPERA_PR
    assert d.contexto["url"].endswith("/pull/1")


def test_pr_con_ci_rojo_o_cambios_pedidos_abre_ya():
    fuente = FuentePRs([_pr(3, AHORA - timedelta(hours=1), ci="rojo"),
                        _pr(4, AHORA - timedelta(hours=1), revision="CHANGES_REQUESTED", reviews=1),
                        _pr(5, AHORA - timedelta(days=3), reviews=1, revision="APPROVED"),
                        _pr(6, AHORA - timedelta(days=3), draft=True)])
    plan = lazos.planificar_prs([], fuente, AHORA)
    assert {d.clave: d.vence_en for d in plan.abrir} == {"marta/secre#3": AHORA, "marta/secre#4": AHORA}
    assert "CI" in plan.abrir[0].detalle


def test_pr_parado_hace_semanas_no_abre_lazo():
    """Repos activos: un PR sin actividad desde hace más de MAX_INACTIVO_PR no
    se vigila (el smoke del 2026-12-01 abría PRs de hace 115 días)."""
    viejo = _pr(8, AHORA - timedelta(days=60), ci="rojo")
    viejo["actualizado"] = AHORA - lazos.MAX_INACTIVO_PR - timedelta(hours=1)
    reciente = _pr(9, AHORA - timedelta(days=60), ci="rojo")
    reciente["actualizado"] = AHORA - timedelta(days=2)
    plan = lazos.planificar_prs([], FuentePRs([viejo, reciente]), AHORA)
    assert [d.clave for d in plan.abrir] == ["marta/secre#9"]


def test_pr_que_ya_tiene_review_o_ci_verde_cierra_su_lazo(almacen):
    a, _ = almacen.abrir("pr", "marta/secre#1", "x", contexto={"repo": "marta/secre", "numero": 1})
    b, _ = almacen.abrir("pr", "marta/secre#2", "y", contexto={"repo": "marta/secre", "numero": 2})
    fuente = FuentePRs([_pr(1, AHORA - timedelta(days=2), reviews=1, revision="APPROVED"),
                        _pr(2, AHORA - timedelta(days=2), ci="rojo")])
    plan = lazos.planificar_prs(almacen.listar(), fuente, AHORA)
    assert [(c.id, c.estado) for c in plan.cerrar] == [(a.id, "resuelto")]


def test_pr_mergeado_o_cerrado_cierra_y_si_gh_falla_no(almacen):
    a, _ = almacen.abrir("pr", "marta/secre#1", "x", contexto={"repo": "marta/secre", "numero": 1})
    b, _ = almacen.abrir("pr", "marta/secre#2", "y", contexto={"repo": "marta/secre", "numero": 2})
    c, _ = almacen.abrir("pr", "marta/secre#3", "z", contexto={"repo": "marta/secre", "numero": 3})
    fuente = FuentePRs([], {("marta/secre", 1): "MERGED", ("marta/secre", 2): "CLOSED"})
    plan = lazos.planificar_prs(almacen.listar(), fuente, AHORA)
    assert sorted(c_.id for c_ in plan.cerrar) == [a.id, b.id]
    assert lazos.planificar_prs(almacen.listar(), FuentePRs(None), AHORA).cerrar == []


def test_ci_de_gh_se_resume():
    assert lazos.estado_ci([{"conclusion": "SUCCESS"}, {"conclusion": "FAILURE"}]) == "rojo"
    assert lazos.estado_ci([{"state": "ERROR"}]) == "rojo"
    assert lazos.estado_ci([{"conclusion": "SUCCESS"}, {"status": "IN_PROGRESS", "conclusion": ""}]) == "pendiente"
    assert lazos.estado_ci([{"conclusion": "SUCCESS"}, {"conclusion": "SKIPPED"}]) == "verde"
    assert lazos.estado_ci([]) == ""


def test_fuente_gh_lee_en_solo_lectura_y_degrada(tmp_path):
    llamadas = []

    def lanzar(argv, **kw):
        llamadas.append(argv)
        import subprocess

        if argv[:3] == ["gh", "search", "prs"]:
            salida = '[{"repository": {"nameWithOwner": "marta/secre"}, "number": 7}]'
        elif argv[:3] == ["gh", "pr", "list"]:
            salida = ('[{"number": 7, "title": "T", "url": "https://github.com/marta/secre/pull/7",'
                      ' "createdAt": "2026-11-28T10:00:00Z", "reviewDecision": "", "isDraft": false,'
                      ' "updatedAt": "2026-11-29T10:00:00Z",'
                      ' "latestReviews": [], "statusCheckRollup": [{"conclusion": "FAILURE"}]}]')
        else:
            salida = '{"state": "MERGED"}'
        return subprocess.CompletedProcess(argv, 0, salida, "")

    fuente = lazos.FuenteGitHub(lanzar=lanzar)
    [pr] = fuente.abiertos()
    assert pr["repo"] == "marta/secre" and pr["ci"] == "rojo" and pr["reviews"] == 0
    assert pr["creado"] == datetime(2026, 11, 28, 10, tzinfo=timezone.utc)
    assert pr["actualizado"] == datetime(2026, 11, 29, 10, tzinfo=timezone.utc)
    assert fuente.estado("marta/secre", 7) == "MERGED"
    # Solo verbos de lectura.
    for argv in llamadas:
        assert argv[0] == "gh" and argv[1:3] in (["search", "prs"], ["pr", "list"], ["pr", "view"])

    def roto(argv, **kw):
        raise FileNotFoundError("gh")

    with pytest.raises(lazos.FuenteError):
        lazos.FuenteGitHub(lanzar=roto).abiertos()
    assert lazos.FuenteGitHub(lanzar=roto).estado("marta/secre", 7) is None


def test_fuente_gmail_usa_solo_lecturas_de_composio():
    pedidas = []

    class Composio:
        def ejecutar(self, slug, datos, cuenta=None):
            pedidas.append((slug, cuenta))
            return {"messages": [{"threadId": "h", "messageId": "m"}]}

    fuente = lazos.FuenteGmail(Composio())
    assert fuente.enviados("upc", 7) == [{"threadId": "h", "messageId": "m"}]
    assert fuente.hilo("upc", "h") == [{"threadId": "h", "messageId": "m"}]
    assert [s for s, _ in pedidas] == ["GMAIL_FETCH_EMAILS", "GMAIL_FETCH_MESSAGE_BY_THREAD_ID"]
    assert {c for _, c in pedidas} == {"upc"}


# --- ventana de 30 días y peticiones sin «?» (caso DiR Campus) -------------------------

HOY_DIR = datetime(2026, 12, 5, 8, 0, tzinfo=timezone.utc)
ENVIADO_DIR = datetime(2026, 11, 21, 11, 4, tzinfo=timezone.utc)


def test_la_ventana_de_enviados_es_de_30_dias():
    assert lazos.DIAS_CORREO == 30


def test_dir_campus_sin_interrogacion_abre_lazo_a_los_14_dias():
    """Caso real: el correo a DiR Campus del 21 nov no llevaba «?» ni estrella."""
    enviado = _msg("dir-1", "m-dir", ENVIADO_DIR, asunto="Consulta cuota estudiante",
                   texto="Hola, buenas.\nQuería información sobre la cuota de estudiante y si "
                         "se puede congelar el abono durante enero por exámenes.\n"
                         "Quedo a la espera de vuestra respuesta.\nUn saludo,\nNicolás",
                   para="DiR Campus <campus@dir.cat>")
    fuente = FuenteCorreo({"google": [enviado]}, {("google", "dir-1"): [enviado]})
    pedidos = []
    original = fuente.enviados
    fuente.enviados = lambda cuenta, dias: (pedidos.append(dias), original(cuenta, dias))[1]
    [d] = lazos.planificar_correos([], fuente, HOY_DIR, cuentas=("google",)).abrir
    assert pedidos == [30]
    assert d.clave == "google:dir-1:m-dir" and "Consulta cuota estudiante" in d.titulo
    assert d.contexto["para"] == "DiR Campus <campus@dir.cat>"
    assert d.contexto["enviado"] == ENVIADO_DIR.isoformat()
    assert "congelar" not in str(d.contexto) and "congelar" not in d.detalle


@pytest.mark.parametrize("texto", [
    "Os escribo para solicitar el certificado de notas del primer cuatrimestre.",
    "Me gustaría saber si queda plaza en el grupo de tarde.",
    "Necesito que me confirméis la fecha de la revisión.",
    "Agradecería que me enviaseis la factura de noviembre.",
])
def test_una_peticion_real_sin_interrogacion_abre_lazo(texto):
    enviado = _msg("h1", "m1", HOY_DIR - timedelta(days=4), asunto="Consulta", texto=texto,
                   para="secretaria@fib.upc.edu")
    fuente = FuenteCorreo({"upc": [enviado]}, {("upc", "h1"): [enviado]})
    assert len(lazos.planificar_correos([], fuente, HOY_DIR, cuentas=("upc",)).abrir) == 1


@pytest.mark.parametrize("para, asunto, texto", [
    ("noreply@github.com", "Re: [org/x] PR #3", "Necesito que revises esto."),
    ("notifications@linear.app", "Consulta", "Me gustaría saber el estado."),
    ("ana@x.es", "Aceptado: Reunión del jueves", "Quedo a la espera."),
    ("ana@x.es", "Re: fotos", "Gracias!"),
    ("marta@x.es", "nota para mí", "Necesito acordarme de pagar el gimnasio."),
    ("ana@x.es", "Te paso el PDF", "Adjunto el documento que comentamos."),
    ("ana@x.es", "Apuntes", "Te paso información sobre la práctica; no puede ser más fácil."),
    ("ana@x.es", "Solicitud", "Ya he enviado la solicitud de la beca."),
])
def test_ruido_y_automatismos_no_abren_lazo(para, asunto, texto):
    enviado = _msg("h1", "m1", HOY_DIR - timedelta(days=2), asunto=asunto, texto=texto, para=para)
    fuente = FuenteCorreo({"google": [enviado]}, {("google", "h1"): [enviado]})
    assert lazos.planificar_correos([], fuente, HOY_DIR, cuentas=("google",)).abrir == []
    assert fuente.hilos_pedidos == []


@pytest.mark.parametrize("marca", ["---------- Forwarded message ---------",
                                   "---------- Mensaje reenviado ---------",
                                   "---------- Missatge reenviat ---------"])
def test_lo_reenviado_no_cuenta_como_pregunta_de_dueno(marca):
    """El «Fwd:» de la baja de MediaMarkt a Héctor llevaba debajo el correo
    original (con «solicito» y «?»): sin cortar en el bloque de reenvío, un
    reenvío sin pregunta propia abría lazo por lo que preguntaba otro."""
    original = "De: Tienda <tienda@x.es>\nAsunto: Baja\n\nSolicito la baja. ¿Me lo confirmáis?"
    solo_reenvia = _msg("h1", "m1", AHORA, asunto="Fwd: Baja", para="hector@x.es",
                        texto=f"Para que lo tengas.\n\n{marca}\n{original}")
    assert not lazos._espera_respuesta(solo_reenvia)
    pregunta = _msg("h2", "m2", AHORA, asunto="Fwd: Baja", para="hector@x.es",
                    texto=f"¿Te ha llegado a ti?\n\n{marca}\n{original}")
    assert lazos._espera_respuesta(pregunta)
