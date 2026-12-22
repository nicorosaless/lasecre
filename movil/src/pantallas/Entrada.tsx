/**
 * Sin emparejar: bienvenida, escáner y código, y encima lo que pasa al emparejar (en marcha o por
 * qué no se ha podido). El enlace `secre://emparejar?…` lo recibe `App` y llega como `oferta`.
 */
import { StackActions, useNavigation } from "@react-navigation/native";
import Constants from "expo-constants";
import * as Haptics from "expo-haptics";
import { useCallback, useEffect, useRef, useState } from "react";
import { ActivityIndicator, AppState, ScrollView, StyleSheet, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { ErrorEmparejar, type MotivoEmparejar } from "../api/cliente";
import type { Oferta } from "../api/enlace";
import { falloEmparejar, MEMORIA_QR, trasFallo } from "../estado/emparejar";
import { useModo } from "../estado/modo";
import { useSesion } from "../estado/real";
import type { EscenaEntrada } from "../navegacion";
import { useApariencia, useTema } from "../tema/apariencia";
import { Atenta } from "../ui/Atenta";
import { Boton, Tx } from "../ui/base";
import { Comando } from "../ui/Comando";
import { Fondo } from "../ui/fondo";
import { abrirTailscale } from "../ui/tailscale";
import { Bienvenida } from "./Bienvenida";
import { Emparejar } from "./Emparejar";
import { Escaner } from "./Escaner";

type Vista = "bienvenida" | "escaner" | "codigo";
type Intento = { oferta: Oferta; motivo: MotivoEmparejar | null };

function Flujo({
  emparejar,
  revocada = false,
  oferta,
  alUsarOferta,
  alMantener,
  demo,
}: {
  emparejar: (o: Oferta) => Promise<unknown>;
  revocada?: boolean;
  oferta?: Oferta | null;
  alUsarOferta?: () => void;
  alMantener?: () => void;
  demo?: EscenaEntrada;
}) {
  const [vista, setVista] = useState<Vista>(demo === "escaner" || demo === "sin_permiso" ? "escaner" : demo === "codigo" ? "codigo" : "bienvenida");
  const [intento, setIntento] = useState<Intento | null>(null);
  const memoria = useRef(MEMORIA_QR);
  const vivo = useRef(true);
  useEffect(() => {
    vivo.current = true;
    return () => {
      vivo.current = false;
    };
  }, []);

  const intentar = useCallback(
    async (o: Oferta) => {
      setIntento({ oferta: o, motivo: null });
      try {
        await emparejar(o);
      } catch (e) {
        if (!vivo.current) return;
        Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error).catch(() => {});
        setIntento({ oferta: o, motivo: e instanceof ErrorEmparejar ? e.motivo : "servidor" });
      }
    },
    [emparejar],
  );
  useEffect(() => {
    if (!oferta) return;
    alUsarOferta?.();
    void intentar(oferta);
  }, [oferta, alUsarOferta, intentar]);

  const cerrarFallo = (a?: Vista) => {
    if (intento?.motivo) memoria.current = trasFallo(memoria.current, intento.motivo);
    setIntento(null);
    if (a) setVista(a);
  };
  const leerDemo = () => void intentar({ url: "https://servidor.ts.net", codigo: "demo" });

  return (
    <View style={{ flex: 1 }}>
      <View style={{ flex: 1 }} accessibilityElementsHidden={!!intento}>
        {vista === "bienvenida" ? <Bienvenida revocada={revocada} alEscanear={() => setVista("escaner")} alCodigo={() => setVista("codigo")} alMantener={alMantener} /> : null}
        {vista === "escaner" ? (
          <Escaner
            pausado={!!intento}
            memoria={memoria}
            alLeer={(o) => void intentar(o)}
            alCodigo={() => setVista("codigo")}
            alCerrar={() => setVista("bienvenida")}
            demo={demo ? { escena: demo === "sin_permiso" ? "sin_permiso" : "camara", leer: leerDemo } : undefined}
          />
        ) : null}
        {vista === "codigo" ? <Emparejar ocupado={!!intento} alEmparejar={(o) => void intentar(o)} alCerrar={() => setVista("bienvenida")} /> : null}
      </View>
      {intento ? <EstadoIntento intento={intento} alReintentar={() => void intentar(intento.oferta)} alEscanear={() => cerrarFallo("escaner")} alCerrar={() => cerrarFallo()} /> : null}
    </View>
  );
}

function EstadoIntento({ intento, alReintentar, alEscanear, alCerrar }: { intento: Intento; alReintentar: () => void; alEscanear: () => void; alCerrar: () => void }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const { cuerpo, cara } = useApariencia().colorSecre;
  const f = intento.motivo ? falloEmparejar(intento.motivo) : null;

  /* de vuelta de Tailscale se prueba solo: quien lo acaba de encender no tiene que tocar nada más */
  const fueATailscale = useRef(false);
  const reintentar = useRef(alReintentar);
  reintentar.current = alReintentar;
  useEffect(() => {
    const sub = AppState.addEventListener("change", (s) => {
      if (s !== "active" || !fueATailscale.current) return;
      fueATailscale.current = false;
      reintentar.current();
    });
    return () => sub.remove();
  }, []);

  return (
    <View accessibilityViewIsModal style={[StyleSheet.absoluteFill, { backgroundColor: t.bg }]}>
      <Fondo />
      <ScrollView contentContainerStyle={{ flexGrow: 1, justifyContent: "center", paddingTop: ins.top + 24, paddingHorizontal: 24, paddingBottom: 24 }}>
        <View style={{ alignItems: "center" }}>
          <Atenta gesto={!f ? "buscando" : f.tailscale ? "sinConexion" : "noHaPodido"} size={96} cuerpo={cuerpo} cara={cara} />
          <Tx accessibilityRole="header" style={{ fontSize: 24, lineHeight: 30, fontWeight: "600", textAlign: "center", marginTop: 18 }}>
            {f ? f.titulo : "Emparejando…"}
          </Tx>
          <Tx c="t2" style={{ textAlign: "center", marginTop: 8, maxWidth: 330 }}>
            {f ? f.texto : "Busco tu servidor por Tailscale."}
          </Tx>
          {f ? null : <ActivityIndicator color={t.t2} style={{ marginTop: 18 }} />}
        </View>
        {f?.comando ? (
          <View style={{ marginTop: 18 }}>
            <Comando texto={f.comando} />
          </View>
        ) : null}
      </ScrollView>
      {f ? (
        <View style={{ paddingHorizontal: 16, paddingBottom: Math.max(ins.bottom, 12), gap: 10 }}>
          {f.tailscale ? (
            <View style={{ flexDirection: "row" }}>
              <Boton
                tipo="pri"
                onPress={() => {
                  fueATailscale.current = true;
                  abrirTailscale();
                }}
              >
                Abrir Tailscale
              </Boton>
            </View>
          ) : null}
          <View style={{ flexDirection: "row" }}>
            <Boton tipo={f.tailscale ? "sec" : "pri"} icono={f.reintentar ? "retry" : "cam"} onPress={f.reintentar ? alReintentar : alEscanear}>
              {f.reintentar ? "Reintentar" : "Escanear otro QR"}
            </Boton>
          </View>
          <View style={{ flexDirection: "row" }}>
            <Boton tipo="llano" onPress={alCerrar}>
              Volver
            </Boton>
          </View>
        </View>
      ) : null}
    </View>
  );
}

/** En real: en lugar de la app mientras no hay sesión. Al emparejar, `App` pasa a la app sola. */
export function Entrada({ oferta, alUsarOferta }: { oferta: Oferta | null; alUsarOferta: () => void }) {
  const { emparejar, revocada } = useSesion();
  const { setDemo } = useModo();
  const conNombre = useCallback((o: Oferta) => emparejar({ ...o, nombre: Constants.deviceName ?? "iPhone" }), [emparejar]);
  return <Flujo emparejar={conNombre} revocada={revocada} oferta={oferta} alUsarOferta={alUsarOferta} alMantener={() => setDemo(true)} />;
}

/** Los mismos pasos con datos de demostración (menú de demo): empareja de mentira y sigue al onboarding. */
export function EntradaPantalla({ escena }: { escena: EscenaEntrada }) {
  const nav = useNavigation();
  const emparejar = useCallback(async () => {
    await new Promise((r) => setTimeout(r, 1400));
    if (escena === "sin_red" || escena === "caducado") throw new ErrorEmparejar(escena);
    nav.dispatch(StackActions.replace("Onboarding"));
  }, [escena, nav]);
  const [oferta, setOferta] = useState<Oferta | null>(escena === "sin_red" || escena === "caducado" ? { url: "https://servidor.ts.net", codigo: "demo" } : null);
  const usar = useCallback(() => setOferta(null), []);
  return <Flujo emparejar={emparejar} oferta={oferta} alUsarOferta={usar} demo={escena} />;
}
