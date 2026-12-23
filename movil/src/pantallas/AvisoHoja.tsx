/**
 * Un aviso entero (la hoja que se abre al tocarlo) y lo que se puede hacer con él: hecho, archivar
 * y silenciar en tu ordenador con «Deshacer»; responder y abrir el original, aquí.
 */
import * as Haptics from "expo-haptics";
import * as WebBrowser from "expo-web-browser";
import { useCallback, useRef, useState } from "react";
import { ActivityIndicator, Linking, Pressable, Text, View } from "react-native";

import type { AccionAviso, AvisoApi, OcurrenciasApi } from "../api/tipos";
import { avisoAEntrada, etiquetaDia, mensajeParaNaru, textoPlano } from "../estado/adaptar";
import { accionesAviso, enlacesFuente, enlaceWebFuente, etiquetaAccion, principalAviso, textoHecho, textoVarios, tituloCompleto, vistaOcurrencias } from "../estado/bandeja";
import { elementoDeAviso, marcaDeElemento } from "../estado/bandejaVista";
import { useAccionesPestana } from "../estado/pestana";
import { useAccionesChatReal, useAvisos, useCargarOcurrencias, useClienteReal } from "../estado/real";
import { useTema } from "../tema/apariencia";
import { Boton, F, Pulsable, toque } from "../ui/base";
import { destinoEnlace } from "../ui/enlaces";
import { Hoja } from "../ui/Hoja";
import { Icono, type NombreIcono } from "../ui/Icono";
import { Markdown } from "../ui/Markdown";
import { analizar } from "../ui/markdown";
import { MarcaFila } from "./bandeja/piezas";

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

export const ICONO_ACCION: Record<AccionAviso, NombreIcono> = { hecho: "ok", archivar: "eyeoff", silenciar: "slash", responder: "edit", abrir: "globe" };

/** Hecho, archivar y silenciar en la caja, con «Deshacer»; responder y abrir, aquí. */
export function useAccionesAviso(avisar: (texto: string, deshacer?: () => void) => void) {
  const cliente = useClienteReal();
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
        await cliente.actuarAviso(a.id, x, uid());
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
    [cliente, recargar, avisar, enviar, setPestana],
  );
}

/** Cierra varios de una vez, uno detrás de otro, con un solo «Deshacer» para los que se han cerrado. */
export function useCerrarVarios(avisar: (texto: string, deshacer?: () => void) => void) {
  const cliente = useClienteReal();
  const { recargar } = useAvisos();
  return useCallback(
    async (as: AvisoApi[]) => {
      const uid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
      const cerrados: string[] = [];
      try {
        if (!cliente) throw new Error("sin sesión");
        for (const a of as) {
          await cliente.actuarAviso(a.id, principalAviso(a) ?? "archivar", uid());
          cerrados.push(a.id);
        }
        Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
      } catch {
        Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error).catch(() => {});
      }
      void recargar();
      if (!cerrados.length) return avisar("No he podido archivarlos. Revisa la conexión y vuelve a probar.");
      const falta = as.length - cerrados.length;
      avisar(falta ? `${textoVarios(cerrados.length)}; faltan ${falta}` : textoVarios(cerrados.length), () => {
        toque();
        void (async () => {
          for (const id of cerrados) await cliente!.deshacerAviso(id, uid());
        })()
          .catch(() => avisar("No he podido deshacerlo del todo. Revisa la conexión y vuelve a probar."))
          .finally(() => void recargar());
      });
    },
    [cliente, recargar, avisar],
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

/** Un botón de la fila de abajo: icono y nombre corto. */
function Accion({ icono, nombre, onPress }: { icono: NombreIcono; nombre: string; onPress: () => void }) {
  const t = useTema();
  return (
    <Pulsable onPress={onPress} radio={18} label={nombre} style={{ flex: 1, minHeight: 64, borderRadius: 18, backgroundColor: t.btn2, alignItems: "center", justifyContent: "center", gap: 4, paddingHorizontal: 4 }}>
      <Icono n={icono} size={21} color={t.t1} />
      <Text numberOfLines={1} style={{ fontSize: 13, lineHeight: 17, fontWeight: "500", color: t.t1 }}>
        {nombre}
      </Text>
    </Pulsable>
  );
}

const CORTO: Record<AccionAviso, string> = { hecho: "Hecho", archivar: "Archivar", silenciar: "Silenciar", responder: "Responder", abrir: "Abrir" };

/**
 * El aviso entero: quién y cuándo, por qué te toca, de qué va y el texto. Abajo, lo más útil en
 * grande (preparar la respuesta, abrir el correo o pasárselo a la secre) y lo demás en una fila.
 */
export function HojaAviso({ a, alCerrar, actuar }: { a: AvisoApi | null; alCerrar: () => void; actuar: (a: AvisoApi, x: AccionAviso | "naru" | "web") => Promise<void> }) {
  const t = useTema();
  // al cerrarse se sigue viendo mientras baja
  const ultimo = useRef(a);
  if (a) ultimo.current = a;
  const v = ultimo.current;
  if (!v) return null;
  const ahora = new Date();
  const e = elementoDeAviso(v, ahora);
  const { cuerpo, veces } = avisoAEntrada(v, ahora);
  const acciones = accionesAviso(v);
  const pronto = !!e.vence && e.vence.getTime() - ahora.getTime() < 24 * 3_600_000;
  const nota = v.resuelto ? "Ya está resuelto." : v.cierre === "solo" ? "Se cierra solo cuando se arregle." : "";
  const detalle = (v.detalle ?? "").trim();
  const repetido = !detalle || textoPlano(detalle) === cuerpo || textoPlano(detalle) === e.asunto;
  const hacer = (x: AccionAviso | "naru" | "web") => {
    if (x !== "abrir" && x !== "web") alCerrar();
    void actuar(v, x);
  };
  const principal: AccionAviso | "naru" = e.pideRespuesta && acciones.includes("responder") ? "responder" : e.origen === "correo" && acciones.includes("abrir") ? "abrir" : "naru";
  const nombrePrincipal = principal === "responder" ? "Prepárame la respuesta" : principal === "abrir" ? etiquetaAccion("abrir", v) : "Pásaselo a la secre";
  const resto = acciones.filter((x) => x !== principal);
  return (
    <Hoja
      visible={!!a}
      alCerrar={alCerrar}
      cabecera={
        <View style={{ flexDirection: "row", gap: 12, alignItems: "center" }}>
          <MarcaFila marca={marcaDeElemento(e)} size={44} />
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text numberOfLines={1} style={{ fontSize: 16, lineHeight: 21, fontWeight: "600", color: t.t1 }}>
              {e.quien}
            </Text>
            <Text style={{ fontSize: 14, lineHeight: 19, color: t.t2 }}>{e.cuando ? etiquetaDia(e.cuando.getTime(), ahora) : ""}</Text>
          </View>
          <Pressable accessibilityRole="button" accessibilityLabel="Cerrar" hitSlop={8} onPress={alCerrar} style={{ width: 34, height: 34, borderRadius: 17, backgroundColor: t.btn2, alignItems: "center", justifyContent: "center" }}>
            <Icono n="close" size={17} color={t.t1} />
          </Pressable>
        </View>
      }
      pie={
        <View style={{ gap: 10 }}>
          <Boton tipo="pri" icono={principal === "naru" ? "chat" : principal === "responder" ? "chispa" : "env"} style={{ flex: 0, minHeight: 50, borderRadius: 25 }} onPress={() => hacer(principal)}>
            {nombrePrincipal}
          </Boton>
          <View style={{ flexDirection: "row", gap: 8 }}>
            {resto.map((x) => (
              <Accion key={x} icono={ICONO_ACCION[x]} nombre={CORTO[x]} onPress={() => hacer(x)} />
            ))}
            {principal === "naru" ? null : <Accion icono="chat" nombre="La secre" onPress={() => hacer("naru")} />}
          </View>
        </View>
      }
    >
      <View key={v.id} style={{ gap: 12, paddingTop: 4 }}>
        {e.motivo && !v.resuelto ? <Text style={{ fontSize: 15, lineHeight: 20, fontWeight: "500", color: pronto ? t.hot : t.t2, marginBottom: -6 }}>{e.motivo}</Text> : null}
        <Text accessibilityRole="header" selectable style={{ fontSize: 22, lineHeight: 28, fontWeight: "600", color: t.t1 }}>
          {e.asunto}
        </Text>
        {cuerpo && cuerpo !== e.asunto ? (
          <Text selectable style={{ fontSize: 17, lineHeight: 24, color: t.t1 }}>
            {cuerpo}
          </Text>
        ) : null}
        {repetido ? null : <Markdown bloques={analizar(detalle)} color={t.t2} />}
        {veces ? <Ocurrencias a={v} resumen={veces} /> : null}
        {nota ? <Text style={{ fontSize: 14, lineHeight: 19, color: t.t2 }}>{nota}</Text> : null}
        {acciones.includes("abrir") && enlaceWebFuente(fuenteAviso(v)) ? (
          <Pressable accessibilityRole="link" onPress={() => hacer("web")} style={{ minHeight: 44, justifyContent: "center", alignSelf: "flex-start" }}>
            <Text style={{ fontSize: 15, lineHeight: 20, fontWeight: "500", color: t.t2, textDecorationLine: "underline" }}>Abrirlo en Safari</Text>
          </Pressable>
        ) : null}
      </View>
    </Hoja>
  );
}
