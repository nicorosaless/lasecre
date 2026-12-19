"""El buzón es el único sitio por el que pasa un código 2FA, y dura un instante."""
from __future__ import annotations

import os
import stat
from datetime import datetime, timezone

import pytest

from lasecre.buzon import Buzon, CodigoNoEntregado
from lasecre.dosfa import Codigo


@pytest.fixture
def buzon(tmp_path):
    return Buzon(tmp_path / "buzon")


def test_depositar_y_recoger_devuelve_un_codigo(buzon):
    buzon.depositar("r1", "314159")
    codigo = buzon.recoger("r1")
    assert isinstance(codigo, Codigo)
    assert codigo.revelar() == "314159"


def test_recoger_borra_el_fichero_en_el_acto(buzon):
    buzon.depositar("r1", "314159")
    ruta = buzon.ruta("r1")
    assert ruta.exists()
    buzon.recoger("r1")
    assert not ruta.exists()


def test_recoger_dos_veces_no_devuelve_nada(buzon):
    buzon.depositar("r1", "314159")
    assert buzon.recoger("r1") is not None
    assert buzon.recoger("r1") is None


def test_recoger_lo_que_no_hay_devuelve_none(buzon):
    assert buzon.recoger("nunca-existio") is None


def test_el_directorio_es_0700_y_el_fichero_0600(buzon):
    buzon.depositar("r1", "314159")
    assert stat.S_IMODE(os.stat(buzon.raiz).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(buzon.ruta("r1")).st_mode) == 0o600


def test_depositar_dos_veces_el_mismo_id_es_un_error(buzon):
    buzon.depositar("r1", "314159")
    with pytest.raises(CodigoNoEntregado):
        buzon.depositar("r1", "271828")


def test_un_deposito_que_no_es_un_codigo_se_rechaza(buzon):
    with pytest.raises(CodigoNoEntregado):
        buzon.depositar("r1", "314")
    assert not buzon.ruta("r1").exists()


def test_el_id_de_solicitud_no_puede_salir_del_buzon(buzon):
    with pytest.raises(CodigoNoEntregado):
        buzon.depositar("../fuera", "314159")
    with pytest.raises(CodigoNoEntregado):
        buzon.recoger("../fuera")


def test_el_error_de_deposito_no_repite_el_texto_recibido(buzon):
    with pytest.raises(CodigoNoEntregado) as exc:
        buzon.depositar("r1", "314159265")
    assert "314159265" not in str(exc.value)


def test_barrer_se_lleva_los_ficheros_viejos(buzon):
    # El mtime lo pone el kernel, así que este es el único sitio del dominio
    # que compara contra el reloj de verdad y no contra el inyectado.
    buzon.depositar("viejo", "314159")
    buzon.depositar("nuevo", "271828")
    os.utime(buzon.ruta("viejo"), (0, 0))
    barridos = buzon.barrer(datetime.now(timezone.utc))
    assert barridos == ("viejo",)
    assert buzon.recoger("viejo") is None
    assert buzon.recoger("nuevo") is not None


def test_vaciar_se_lleva_todo(buzon):
    buzon.depositar("a", "314159")
    buzon.depositar("b", "271828")
    assert sorted(buzon.vaciar()) == ["a", "b"]
    assert buzon.pendientes() == ()


def test_pendientes_lista_los_ids_depositados(buzon):
    buzon.depositar("a", "314159")
    assert buzon.pendientes() == ("a",)


def test_hay_mira_sin_leer(buzon):
    assert buzon.hay("r1") is False
    buzon.depositar("r1", "314159")
    assert buzon.hay("r1") is True
    assert buzon.hay("r1") is True  # mirar no consume
    assert buzon.recoger("r1").revelar() == "314159"
    assert buzon.hay("r1") is False


# --- el depósito tiene que ser atómico -------------------------------------


def test_el_deposito_no_crea_el_nombre_final_a_medias(buzon, monkeypatch):
    """`depositar` abría el fichero final y escribía después.

    Entre `os.open` y el `write` el fichero existe y está vacío. El lector
    —otro proceso: el plugin deposita, el servidor MCP recoge— ve `hay()` a
    True, llama a `recoger`, lee "" y devuelve None... **después de haber
    borrado el fichero**. El código se pierde y el 2FA falla con «el codigo ya
    no estaba en el buzon». Aquí se comprueba que el nombre final nunca se
    crea vacío: aparece completo o no aparece.
    """
    from lasecre import buzon as modulo

    abiertos: list[str] = []
    real = modulo.os.open

    def espia(ruta, *args, **kwargs):
        abiertos.append(str(ruta))
        return real(ruta, *args, **kwargs)

    monkeypatch.setattr(modulo.os, "open", espia)
    buzon.depositar("r1", "314159")
    assert str(buzon.ruta("r1")) not in abiertos
    assert buzon.recoger("r1").revelar() == "314159"


def test_un_lector_que_ve_el_fichero_siempre_saca_el_codigo(buzon):
    """El invariante, martilleado: si `hay()` dice que sí, `recoger` da algo."""
    import threading

    fallos: list[str] = []
    vueltas = 300

    def escritor():
        for i in range(vueltas):
            buzon.depositar(f"r{i}", "314159")

    def lector():
        for i in range(vueltas):
            ident = f"r{i}"
            while not buzon.hay(ident):
                pass
            if buzon.recoger(ident) is None:
                fallos.append(ident)

    hilos = [threading.Thread(target=escritor), threading.Thread(target=lector)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(60)
    assert fallos == [], f"{len(fallos)} de {vueltas} lecturas vieron un fichero a medias"


def test_dos_depositos_para_la_misma_solicitud_siguen_chocando(buzon):
    """La escritura atómica no puede aflojar la exclusión mutua."""
    buzon.depositar("r1", "314159")
    with pytest.raises(CodigoNoEntregado):
        buzon.depositar("r1", "271828")
    assert buzon.recoger("r1").revelar() == "314159"


def test_barrer_se_lleva_los_temporales_abandonados(buzon):
    """Si el proceso muere entre escribir y publicar, el temporal se queda."""
    buzon.depositar("vivo", "314159")
    huerfano = buzon.raiz / ".tmp-abandonado"
    huerfano.write_text("314159", encoding="ascii")
    os.utime(huerfano, (0, 0))
    buzon.barrer(datetime.now(timezone.utc))
    assert not huerfano.exists()
    assert buzon.hay("vivo")


def test_el_codigo_de_cinco_cifras_de_telegram_cabe(buzon):
    buzon.depositar("r1", "54321")
    assert buzon.recoger("r1").revelar() == "54321"


def test_cada_formato_se_valida_al_depositar_y_al_recoger(buzon):
    from lasecre.datos import Formato

    buzon.depositar("r1", "+34600112233", Formato.TELEFONO)
    assert buzon.recoger("r1", Formato.TELEFONO).revelar() == "+34600112233"
    buzon.depositar("r2", "Calle Mayor 3", Formato.TEXTO)
    # Recoger con el formato equivocado no entrega nada (y borra igual).
    assert buzon.recoger("r2", Formato.CODIGO) is None
    assert not buzon.ruta("r2").exists()
    with pytest.raises(CodigoNoEntregado):
        buzon.depositar("r3", "Calle Mayor 3", Formato.CODIGO)


def test_un_texto_con_acentos_viaja_en_utf8(buzon):
    from lasecre.datos import Formato

    buzon.depositar("r1", "Pça. Catalunya, 2º", Formato.TEXTO)
    assert buzon.recoger("r1", Formato.TEXTO).revelar() == "Pça. Catalunya, 2º"


def test_parar_y_barrer_se_llevan_las_tuberias_sin_leer(buzon):
    """Revisión 2026-11-19: /parar no alcanzaba la tubería de pedir_dato."""
    from datetime import datetime, timedelta, timezone

    from lasecre.buzon import publicar_en_tuberia

    ruta = publicar_en_tuberia(buzon.raiz, "54321", ttl_s=30)
    assert ruta.parent == buzon.raiz and ruta.exists()
    buzon.vaciar()
    assert not ruta.exists()
    otra = publicar_en_tuberia(buzon.raiz, "54321", ttl_s=30)
    buzon.barrer(datetime.now(timezone.utc) + timedelta(hours=1))
    assert not otra.exists()
