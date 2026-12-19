"""Tests del presupuesto diario de avisos prioritarios (Ola 2, W8)."""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from lasecre import avisos, eventos, presupuesto
from lasecre.reglas_avisos import Regla

MAD = ZoneInfo("Europe/Madrid")

# Títulos distintos entre sí para que la dedup difusa de `eventos.Libro` no los
# agrupe como repeticiones del mismo incidente.
_TITULOS = (
    "Factura pendiente con proveedor",
    "Revision atrasada en backend",
    "Propuesta abierta sin respuesta",
    "Contrato pendiente de firma",
    "Beca pendiente de documentacion",
    "Reserva de vuelo por confirmar",
)


class _BarkFalso:
    disponible = True

    def __init__(self, *, fallar: bool = False) -> None:
        self.enviados: list[dict] = []
        self.fallar = fallar

    def enviar(self, push: dict) -> None:
        if self.fallar:
            from lasecre.bark import BarkError
            raise BarkError("caido")
        self.enviados.append(push)

    def borrar(self, bark_id: str) -> None:
        pass


def _ev(clave: str, *, grupo: str = "equnovo", origen: str = "repaso",
        urgencia: str = "alta", contexto: dict | None = None,
        titulo: str = "Asunto pendiente", resumen: str = "Conviene mirarlo hoy.") -> eventos.Evento:
    return eventos.Evento(
        clave=clave, origen=origen, grupo=grupo, urgencia=urgencia,
        titulo=titulo, resumen=resumen, contexto=contexto or {},
    )


def _rep(tmp_path, reloj, bark=None):
    return avisos.Repartidor(
        tmp_path, reloj=reloj, bark=bark or _BarkFalso(),
        bot="secre_bot", reglas=[], ajustes=avisos.Ajustes(),
    )


def test_presupuesto_degrada_a_pasivo_a_partir_del_tope_diario(tmp_path):
    ahora = datetime(2026, 12, 7, 11, 0, tzinfo=MAD)
    bark = _BarkFalso()
    rep = _rep(tmp_path, lambda: ahora, bark)

    for i in range(3):
        assert rep.emitir(_ev(f"repaso:r{i}", titulo=_TITULOS[i])) == "enviado"
    assert [p["level"] for p in bark.enviados] == [avisos.URGENTE] * 3

    # El 4.º aviso proactivo del día se degrada a passive pero sí entra al libro.
    assert rep.emitir(_ev("repaso:r3", titulo=_TITULOS[3])) == "enviado"
    assert bark.enviados[3]["level"] == avisos.PASIVO


def test_plazo_confirmado_y_recordatorio_estan_exentos_del_presupuesto(tmp_path):
    ahora = datetime(2026, 12, 7, 12, 0, tzinfo=MAD)
    bark = _BarkFalso()
    rep = _rep(tmp_path, lambda: ahora, bark)

    # Agotar los 3 huecos del día.
    for i in range(3):
        rep.emitir(_ev(f"repaso:fill{i}", titulo=_TITULOS[i]))

    # Entrega UPC con plazo confirmado: NO se degrada aunque el presupuesto esté lleno.
    rep.emitir(_ev(
        "raco:IDI:entrega1", grupo="agenda", origen="raco", urgencia="alta",
        titulo="Entrega IDI vence en 6 h",
        contexto={"plazo_confirmado": True, "fuente": "raco"},
    ))
    assert bark.enviados[-1]["level"] == avisos.URGENTE

    # Recordatorio de fecha firme de lazos: tampoco se degrada.
    rep.emitir(_ev(
        "lazos:rec:42", grupo="agenda", origen="lazos", urgencia="alta",
        titulo="Recordatorio: firmar convenio",
        contexto={"recordatorio": True, "plazo_confirmado": True},
    ))
    assert bark.enviados[-1]["level"] == avisos.URGENTE

    # Y no han consumido presupuesto antes de llenarlo: comprobar en un día limpio.
    tmp2 = tmp_path / "limpio"
    tmp2.mkdir()
    bark2 = _BarkFalso()
    rep2 = _rep(tmp2, lambda: ahora, bark2)
    rep2.emitir(_ev(
        "raco:IDI:entrega2", grupo="agenda", origen="raco", urgencia="alta",
        titulo="Entrega PROP vence mañana",
        contexto={"plazo_confirmado": True},
    ))
    for i in range(3):
        rep2.emitir(_ev(f"repaso:nuevo{i}", titulo=_TITULOS[i]))
    assert [p["level"] for p in bark2.enviados] == [avisos.URGENTE] * 4


def test_critica_correo_alta_cuentas_alta_y_regla_subir_estan_exentos(tmp_path):
    ahora = datetime(2026, 12, 7, 13, 0, tzinfo=MAD)
    bark = _BarkFalso()
    rep = avisos.Repartidor(
        tmp_path, reloj=lambda: ahora, bark=bark, bot="secre_bot",
        reglas=[Regla(accion="subir", palabras=("profesor-vip",))],
        ajustes=avisos.Ajustes(),
    )

    for i in range(3):
        rep.emitir(_ev(f"repaso:x{i}", titulo=_TITULOS[i]))

    # Crítica siempre suena.
    rep.emitir(_ev("caja:disco", grupo="caja", origen="salud", urgencia="critica",
                   titulo="Disco al 98 %"))
    assert bark.enviados[-1]["level"] == avisos.URGENTE

    # Correo de urgencia alta siempre suena.
    rep.emitir(_ev("gmail:urg1", grupo="correo", origen="correo", urgencia="alta",
                   titulo="Factura devuelta"))
    assert bark.enviados[-1]["level"] == avisos.URGENTE

    # Cuenta de urgencia alta siempre suena.
    rep.emitir(_ev("gmail:cta1", grupo="cuentas", origen="correo", urgencia="alta",
                   titulo="Cambio de contraseña en banco"))
    assert bark.enviados[-1]["level"] == avisos.URGENTE

    # Regla explícita `subir` de la persona siempre suena.
    rep.emitir(_ev("t3:vip", grupo="t3", origen="t3", urgencia="normal",
                   titulo="Mensaje de profesor-vip"))
    assert bark.enviados[-1]["level"] == avisos.URGENTE


def test_cambio_de_dia_en_madrid_reinicia_el_presupuesto(tmp_path):
    momento = [datetime(2026, 12, 7, 20, 0, tzinfo=MAD)]
    bark = _BarkFalso()
    rep = _rep(tmp_path, lambda: momento[0], bark)

    for i in range(3):
        rep.emitir(_ev(f"repaso:d1-{i}", titulo=_TITULOS[i]))
    rep.emitir(_ev("repaso:d1-extra", titulo=_TITULOS[3]))
    assert bark.enviados[-1]["level"] == avisos.PASIVO

    # Al día siguiente (10:00 Madrid) vuelve a haber 3 huecos.
    momento[0] = datetime(2026, 12, 8, 10, 0, tzinfo=MAD)
    rep.emitir(_ev("repaso:d2-1", titulo=_TITULOS[4]))
    assert bark.enviados[-1]["level"] == avisos.URGENTE


def test_fallo_de_bark_y_pasivos_no_gastan_presupuesto(tmp_path):
    ahora = datetime(2026, 12, 7, 14, 0, tzinfo=MAD)
    bark = _BarkFalso()
    rep = _rep(tmp_path, lambda: ahora, bark)

    # Un aviso ya pasivo (baja urgencia) no consume hueco.
    for i in range(4):
        rep.emitir(_ev(f"ci:bajo{i}", grupo="ci", urgencia="baja", titulo=_TITULOS[i]))
    assert all(p["level"] == avisos.PASIVO for p in bark.enviados)

    # Un fallo de Bark tampoco consume hueco.
    bark.fallar = True
    assert rep.emitir(_ev("repaso:caido", grupo="ci", urgencia="alta",
                          titulo="Caida temporal de build")) == "pendiente"
    bark.fallar = False

    # Siguen disponibles los 3 huecos completos.
    enviados_antes = len(bark.enviados)
    for i in range(3):
        rep.emitir(_ev(f"repaso:ok{i}", titulo=_TITULOS[i]))
    assert [p["level"] for p in bark.enviados[enviados_antes:]] == [avisos.URGENTE] * 3


def test_fichero_corrupto_no_rompe_emision_y_tope_configurable(tmp_path, monkeypatch):
    (tmp_path / presupuesto.NOMBRE_ESTADO).write_text("{corrupto", encoding="utf-8")
    monkeypatch.setenv("SECRE_PRESUPUESTO_AVISOS", "2")
    ahora = datetime(2026, 12, 7, 15, 0, tzinfo=MAD)
    bark = _BarkFalso()
    rep = _rep(tmp_path, lambda: ahora, bark)

    for i in range(3):
        rep.emitir(_ev(f"repaso:c{i}", titulo=_TITULOS[i]))
    assert [p["level"] for p in bark.enviados] == [avisos.URGENTE, avisos.URGENTE, avisos.PASIVO]

    datos = json.loads((tmp_path / presupuesto.NOMBRE_ESTADO).read_text(encoding="utf-8"))
    assert datos["dia"] == "2026-12-07" and len(datos["claves"]) == 2


def test_reserva_atomica_impide_superar_el_tope_en_concurrencia(tmp_path):
    """Regresión real (2026-12-08): dos avisos concurrentes con 2/3 usados no
    deben colar un 4.º aviso sonoro (TOCTOU entre agotado y registrar)."""
    import threading

    ahora = datetime(2026, 12, 8, 12, 0, tzinfo=MAD)
    assert presupuesto.reservar(tmp_path, ahora, "k1") == "nuevo"
    assert presupuesto.reservar(tmp_path, ahora, "k2") == "nuevo"

    barrera = threading.Barrier(4)
    resultados: list[str] = []
    lock = threading.Lock()

    def worker(idx: int) -> None:
        barrera.wait()
        r = presupuesto.reservar(tmp_path, ahora, f"carrera:{idx}")
        with lock:
            resultados.append(r)

    hilos = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    assert resultados.count("nuevo") == 1
    assert resultados.count("lleno") == 3
    datos = json.loads((tmp_path / presupuesto.NOMBRE_ESTADO).read_text(encoding="utf-8"))
    assert len(datos["claves"]) == 3

    # Liberar una clave nueva devuelve el hueco; una ya existente sigue contando.
    ganadora = next(c for c in datos["claves"] if c.startswith("carrera:"))
    presupuesto.liberar(tmp_path, ahora, ganadora)
    assert presupuesto.reservar(tmp_path, ahora, "k1") == "ya"
    assert presupuesto.reservar(tmp_path, ahora, "reemplazo") == "nuevo"
