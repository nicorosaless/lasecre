/**
 * Un aviso entero (la hoja que se abre al tocarlo) y lo que se puede hacer con él: hecho, archivar
 * y silenciar en tu ordenador con «Deshacer»; responder y abrir el original, aquí. Sale de la
 * Bandeja v2 tal cual; la Bandeja v3 lo reutiliza.
 */
import * as Haptics from "expo-haptics";
import * as WebBrowser from "expo-web-browser";
import { useCallback, useState } from "react";
import { ActivityIndicator, Linking, Modal, Pressable, ScrollView, Text, View } from "react-native";

import type { AccionAviso, AvisoApi, OcurrenciasApi } from "../api/tipos";
import { NOMBRE } from "../datos/demo";
import { avisoAEntrada, mensajeParaNaru, textoPlano } from "../estado/adaptar";
import { accionesAviso, caeALaRutaVieja, enlacesFuente, enlaceWebFuente, etiquetaAccion, textoHecho, tituloCompleto, vistaOcurrencias } from "../estado/bandeja";
import { useAccionesPestana } from "../estado/pestana";
import { useAccionesChatReal, useAvisos, useCargarOcurrencias, useClienteReal, useResolverAviso } from "../estado/real";
import { useTema } from "../tema/apariencia";
import { Boton, F, Ilus, toque } from "../ui/base";
import { destinoEnlace } from "../ui/enlaces";
import { Icono } from "../ui/Icono";
import type { ItemMenu } from "../ui/menu";

type FuenteAviso = Parameters<typeof enlacesFuente>[0];
export const fuenteAviso = (a: AvisoApi): FuenteAviso => (a.fuente && typeof a.fuente === "object" ? (a.fuente as FuenteAviso) : null);

/** Un enlace donde le toca: Google y las apps de correo con el sistema (Safari tiene tu sesión), lo demás dentro. */
async function abrirEnlace(url: string): Promise<void> {
  const d = destinoEnlace(url);
  if (d.tipo === "web") await WebBrowser.openBrowserAsync(d.url, { presentationStyle: WebBrowser.WebBrowserPresentationStyle.PAGE_SHEET });
  else if (d.tipo === "sistema") await Linking.openURL(d.url);
  else throw new Error("enlace que no se abre");
}

/**
 * Abre el original: un correo, en Apple Mail si se sabe el mensaje, en la app de Gmail y, si no
 * está, la web de Gmail en Safari. Lo demás, en el navegador dentro de la app.
 */
export async function abrirFuente(a: AvisoApi): Promise<boolean> {
  for (const url of enlacesFuente(fuenteAviso(a))) {
    try {
      await abrirEnlace(url);
      return true;
    } catch {
      // sin esa app: la siguiente forma
    }
  }
  return false;
}

/** «Abrir en Safari»: la web del correo, por si la app de Gmail se abre sin el hilo. */
async function abrirFuenteWeb(a: AvisoApi): Promise<boolean> {
  const web = enlaceWebFuente(fuenteAviso(a));
  if (!web) return false;
  try {
    await Linking.openURL(web);
    return true;
  } catch {
    return false;
  }
}

export const ICONO_ACCION: Record<AccionAviso, ItemMenu["icono"]> = { hecho: "ok", archivar: "eyeoff", silenciar: "slash", responder: "edit", abrir: "globe" };

/** Hecho, archivar y silenciar en la caja, con «Deshacer»; responder y abrir, aquí. */
export function useAccionesAviso(avisar: (texto: string, deshacer?: () => void) => void) {
  const cliente = useClienteReal();
  const resolverViejo = useResolverAviso();
  const { recargar } = useAvisos();
  const { enviar } = useAccionesChatReal();
  const { setPestana } = useAccionesPestana();
  return useCallback(
    async (a: AvisoApi, x: AccionAviso | "naru" | "web") => {
      if (x === "abrir" || x === "web") {
        if (!(await (x === "web" ? abrirFuenteWeb(a) : abrirFuente(a)))) avisar("No he podido abrir el original.");
        return;
      }
      if (x === "naru" || x === "responder") {
        void enviar(x === "naru" ? mensajeParaNaru(a) : `Ayúdame a responder a este correo (ev_${a.id}): «${tituloCompleto(a)}». Prepárame un borrador.`);
        setPestana("chat");
        return;
      }
      const uid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
      try {
        if (!cliente) throw new Error("sin sesión");
        try {
          await cliente.actuarAviso(a.id, x, uid());
        } catch (e) {
          // Un enlace de antes no tiene `/accion`: «Hecho» y «Archivar» van por la respuesta de siempre.
          if (x === "silenciar" || !caeALaRutaVieja(e)) throw e;
          await resolverViejo(a.id);
        }
        Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
        void recargar();
        avisar(textoHecho(x), () => {
          toque();
          void cliente
            .deshacerAviso(a.id, uid())
            .then(() => recargar())
            .catch(() => avisar("No he podido deshacerlo. Revisa la conexión y vuelve a probar."));
        });
      } catch {
        Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error).catch(() => {});
        avisar(x === "silenciar" ? "No he podido silenciarlo. Revisa la conexión y vuelve a probar." : "No he podido hacerlo. Revisa la conexión y vuelve a probar.");
      }
    },
    [cliente, resolverViejo, recargar, avisar, enviar, setPestana],
  );
}

/** «6 veces hoy», desplegable: cada vez con su hora y, si cambia, su texto. */
function Ocurrencias({ a, resumen }: { a: AvisoApi; resumen: string }) {
  const t = useTema();
  const cargar = useCargarOcurrencias();
  const [abierto, setAbierto] = useState(false);
  const [vista, setVista] = useState<OcurrenciasApi | null>(null);
  const [estado, setEstado] = useState<"" | "cargando" | "error">("");
  const pedir = () => {
    setEstado("cargando");
    cargar(a.id).then(
      (v) => {
        setVista(v);
        setEstado("");
      },
      () => setEstado("error"),
    );
  };
  const hecho = vista ? vistaOcurrencias(vista, a, new Date()) : null;
  return (
    <View>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded: abierto }}
        accessibilityHint="Enseña cada vez que llegó"
        onPress={() => {
          toque();
          setAbierto((x) => !x);
          if (!abierto && !vista && estado !== "cargando") pedir();
        }}
        style={{ flexDirection: "row", gap: 8, alignItems: "center", minHeight: 44 }}
      >
        <Icono n="clock" size={18} color={t.t2} />
        <Text style={[F.cuerpoM, { color: t.t1, flex: 1 }]}>{resumen}</Text>
        <View style={{ transform: [{ rotate: abierto ? "180deg" : "0deg" }] }}>
          <Icono n="down" size={16} color={t.t2} />
        </View>
      </Pressable>
      {abierto ? (
        <View style={{ paddingLeft: 26, gap: 8, paddingBottom: 4 }}>
          {estado === "cargando" ? <ActivityIndicator color={t.t2} style={{ alignSelf: "flex-start" }} /> : null}
          {estado === "error" ? (
            <Text accessibilityLiveRegion="polite" style={[F.apoyo, { color: t.t2 }]}>
              No he podido traer cada vez. Si tu máquina tiene el enlace de antes, actualízalo.{" "}
              <Text onPress={pedir} style={{ color: t.acc, fontWeight: "600" }}>
                Reintentar
              </Text>
            </Text>
          ) : null}
          {hecho?.filas.map((f, i) => (
            <View key={`${f.cuando}-${i}`}>
              <Text style={[F.apoyo, { color: t.t1, fontVariant: ["tabular-nums"] }]}>{f.cuando}</Text>
              {f.texto ? <Text style={[F.apoyo, { color: t.t2 }]}>{f.texto}</Text> : null}
            </View>
          ))}
          {hecho?.nota ? <Text style={[F.apoyo, { color: t.t2 }]}>{hecho.nota}</Text> : null}
        </View>
      ) : null}
    </View>
  );
}

/** El aviso entero: título completo, texto, cada ocurrencia, «Pídele a Naru», «Hecho» u «Ocultar» y «Abrir en…». */
export function HojaAviso({ a, alCerrar, actuar }: { a: AvisoApi | null; alCerrar: () => void; actuar: (a: AvisoApi, x: AccionAviso | "naru" | "web") => Promise<void> }) {
  const t = useTema();
  const [estado, setEstado] = useState<"" | "enviando">("");
  if (!a) return null;
  const e = avisoAEntrada(a, new Date());
  const acciones = accionesAviso(a);
  const nota = a.resuelto ? "" : a.cierre === "solo" ? "Se cierra solo cuando se arregle." : a.cierre === "info" ? "Es para que lo sepas; no tienes que hacer nada." : "";
  const detalle = (a.detalle ?? "")
    .split("\n")
    .map((l) => textoPlano(l))
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  return (
    <Modal visible animationType="slide" presentationStyle="pageSheet" onRequestClose={alCerrar}>
      <View style={{ flex: 1, backgroundColor: t.bg }}>
        <View style={{ flexDirection: "row", justifyContent: "flex-end", padding: 8 }}>
          <Pressable accessibilityRole="button" onPress={alCerrar} style={{ minHeight: 44, paddingHorizontal: 12, justifyContent: "center" }}>
            <Text style={{ color: t.acc, fontWeight: "600", fontSize: 17 }}>Cerrar</Text>
          </Pressable>
        </View>
        <ScrollView contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 40, gap: 14 }}>
          <View style={{ flexDirection: "row", gap: 12, alignItems: "center" }}>
            <Ilus n={e.ilus} />
            <Text style={[F.apoyo, { color: t.t2, flex: 1 }]}>
              {[a.grupo_nombre || null, e.hora, a.resuelto ? "Resuelto" : null].filter(Boolean).join(" · ")}
            </Text>
          </View>
          {e.urgente && !a.resuelto ? (
            <Text style={[F.apoyo, { color: t.hot, fontWeight: "600", marginBottom: -8 }]}>● Urgente</Text>
          ) : null}
          <Text accessibilityRole="header" selectable style={{ fontSize: 22, lineHeight: 28, fontWeight: "700", color: t.t1 }}>
            {tituloCompleto(a)}
          </Text>
          {e.cuerpo ? <Text selectable style={[F.p14, { color: t.t1, fontSize: 16, lineHeight: 22 }]}>{e.cuerpo}</Text> : null}
          {detalle && detalle !== e.cuerpo ? (
            <Text selectable style={[F.p14, { color: t.t2 }]}>
              {detalle}
            </Text>
          ) : null}
          {e.veces ? <Ocurrencias a={a} resumen={e.veces} /> : null}
          <View style={{ gap: 10, marginTop: 8 }}>
            <Boton
              icono="chat"
              onPress={() => {
                alCerrar();
                void actuar(a, "naru");
              }}
            >
              {`Pídele a ${NOMBRE} que lo mire`}
            </Boton>
            {nota ? (
              <View style={{ flexDirection: "row", gap: 8, alignItems: "center", marginTop: 4 }}>
                <Icono n="info" size={16} color={t.t2} />
                <Text style={[F.apoyo, { color: t.t2, flex: 1 }]}>{nota}</Text>
              </View>
            ) : null}
            {acciones.map((x) => (
              <Boton
                key={x}
                tipo="sec"
                icono={ICONO_ACCION[x]}
                disabled={estado === "enviando"}
                onPress={() => {
                  if (x === "abrir") return void actuar(a, x);
                  setEstado("enviando");
                  alCerrar();
                  void actuar(a, x);
                }}
              >
                {etiquetaAccion(x, a)}
              </Boton>
            ))}
            {acciones.includes("abrir") && enlaceWebFuente(fuenteAviso(a)) ? (
              <Boton tipo="sec" icono="globe" disabled={estado === "enviando"} onPress={() => void actuar(a, "web")}>
                Abrir en Safari
              </Boton>
            ) : null}
          </View>
        </ScrollView>
      </View>
    </Modal>
  );
}

