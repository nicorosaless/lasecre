/**
 * Lo de las actualizaciones que vive por encima de las pantallas (contratos-app §6):
 *
 * - vigila las versiones nuevas de la app (EAS Update, al estilo de T3: `actualizarAppExpo.ts`);
 * - si la app y el ordenador no encajan (`compat.ts`), lo dice arriba, claro y con un botón:
 *   «Tu ordenador tiene que actualizarse» o actualizar la app (OTA o TestFlight).
 *
 * Solo la lógica y un aviso sencillo: las pantallas de «Actualizar», del canal y del aviso de
 * TestFlight son del frente 3, sobre el contrato §6.
 */
import { useCallback, useEffect, useState } from "react";
import { Linking, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { uuidV4 } from "../api/cola";
import { useClienteReal, useInstancia } from "../estado/real";
import { Boton, Tarjeta, Tx } from "../ui/base";
import { comprobarApp, hayOtaParaEstaApp, vigilarActualizacionesApp } from "./actualizarAppExpo";
import { aviso, compatibilidad, urlTestflight } from "./compat";

const MIRAR_ORDENADOR_MS = 10_000;

export function Actualizaciones() {
  const cliente = useClienteReal();
  const { instancia } = useInstancia();
  const [api, setApi] = useState(instancia?.api);
  const [otaApp, setOtaApp] = useState(false);
  const [enMarcha, setEnMarcha] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const insets = useSafeAreaInsets();

  useEffect(() => {
    vigilarActualizacionesApp();
  }, []);
  useEffect(() => setApi(instancia?.api), [instancia?.api]);

  const c = compatibilidad(api);
  useEffect(() => {
    if (c.estado === "app") void hayOtaParaEstaApp().then(setOtaApp);
  }, [c.estado]);

  /* mientras el ordenador se actualiza, mirar cada 10 s si ya encaja */
  useEffect(() => {
    if (!enMarcha || !cliente) return;
    const t = setInterval(() => {
      cliente
        .instancia()
        .then((i) => {
          setApi(i.api);
          if (compatibilidad(i.api).estado === "ok") setEnMarcha(false);
        })
        .catch(() => {});
    }, MIRAR_ORDENADOR_MS);
    return () => clearInterval(t);
  }, [enMarcha, cliente]);

  const actuar = useCallback(
    async (accion: "actualizar_ordenador" | "actualizar_app" | "testflight") => {
      setError(null);
      if (accion === "testflight") {
        const url = urlTestflight(api);
        if (url) await Linking.openURL(url).catch(() => setError("No he podido abrir TestFlight."));
        return;
      }
      if (accion === "actualizar_app") {
        await comprobarApp({ ya: true, alFallar: setError });
        return;
      }
      if (!cliente) return;
      try {
        await cliente.actualizarOrdenador(uuidV4());
        setEnMarcha(true);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Tu ordenador no ha podido empezar a actualizarse.");
      }
    },
    [cliente, api],
  );

  const a = aviso(c, otaApp, enMarcha);
  if (!a) return null;
  return (
    <View pointerEvents="box-none" style={{ position: "absolute", left: 12, right: 12, top: insets.top + 8 }}>
      <Tarjeta style={{ gap: 8 }}>
        <Tx v="cuerpoM">{a.titulo}</Tx>
        <Tx v="apoyo" c="t2">
          {a.texto}
        </Tx>
        {error ? (
          <Tx v="nota" c="hot">
            {error}
          </Tx>
        ) : null}
        {a.boton && (a.boton.accion !== "testflight" || urlTestflight(api)) ? (
          <View style={{ flexDirection: "row" }}>
            <Boton tipo="pri" onPress={() => void actuar(a.boton!.accion)}>
              {a.boton.etiqueta}
            </Boton>
          </View>
        ) : null}
      </Tarjeta>
    </View>
  );
}
