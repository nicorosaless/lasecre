import { Image } from "expo-image";
import { memo } from "react";
import { Text, View } from "react-native";

import {
  DIRECTO_MS,
  fuenteFotograma,
  nombreSitio,
  tareaCerrada,
  tareaViva,
  type Conexion,
  type Fotograma,
  type Tarea,
} from "../../datos/navegador";
import { useAhora, useEstadoNavegador } from "../../estado/navegador";
import { estadoWeb, frescuraReal } from "../../estado/navegadorReal";
import { useNav } from "../../navegacion";
import { useTema } from "../../tema/apariencia";
import { SOMBRA } from "../../tema/tokens";
import { Baldosa, Boton, F, Ilus } from "../../ui/base";
import { Icono, type NombreIcono } from "../../ui/Icono";
import { ANCHO_HILO } from "./piezas";

/** Primera letra en mayúscula: «En el Racó». */
function may(s: string) {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Cabecera de la tarjeta según el estado (§4.3). Cada estado lleva texto, no solo color. */
export function estadoTarjeta(tarea: Tarea, tras?: string): { icono: NombreIcono; titulo: string; sub: string | null; tono: "acc" | "hot" | null } {
  const { en } = nombreSitio(tarea.sitio);
  switch (tarea.estado) {
    case "en_cola":
      return { icono: "clock", titulo: "En cola", sub: tras ? `Empieza cuando acabe ${tras}` : tarea.titulo, tono: null };
    case "hecha":
      return { icono: "ok", titulo: `Completada · ${tarea.titulo}`, sub: null, tono: "acc" };
    case "parada":
      return { icono: "hand", titulo: "Parada", sub: tarea.titulo, tono: null };
    case "no_aprobada":
      return { icono: "slash", titulo: "No aprobada", sub: tarea.titulo, tono: null };
    case "fallida":
      return { icono: "alert", titulo: `Falló · ${tarea.motivo ?? "No hubo resultado"}`, sub: tarea.titulo, tono: "hot" };
    case "esperandote":
      return { icono: "globe", titulo: "Te necesito", sub: tarea.necesidad?.texto ?? tarea.titulo, tono: "acc" };
    case "trabajando":
      if (tarea.control === "tu") return { icono: "globe", titulo: "Tienes el control", sub: tarea.titulo, tono: null };
      if (tarea.control === "nadie") return { icono: "globe", titulo: "Nadie tiene el control", sub: tarea.titulo, tono: null };
      return { icono: "globe", titulo: `Navegador · ${may(en)}`, sub: tarea.titulo, tono: null };
  }
}

/** «En directo» o «Hace 12 s» del último fotograma. */
export function frescura(f: Fotograma, ahora: number): { directo: boolean; texto: string } {
  const edad = Math.max(0, ahora - f.tomado);
  if (edad < DIRECTO_MS) return { directo: true, texto: "En directo" };
  const s = Math.round(edad / 1000);
  return { directo: false, texto: s < 60 ? `Hace ${s} s` : `Hace ${Math.round(s / 60)} min` };
}

/**
 * Tarjeta de navegador en el chat (§4.3): ancho de burbuja, una por tarea, se actualiza en su sitio.
 * La miniatura no se guarda: sin fotograma o con la tarea cerrada, sale la ilustración del ordenador.
 * Memorizada y sin reloj: con cada segundo solo se repinta la pastilla (I7).
 */
export const TarjetaNavegador = memo(function TarjetaNavegador({
  tarea,
  fotograma,
  conexion,
  tras,
  enPantalla = true,
}: {
  /** la miniatura solo se pinta mientras la tarjeta está en pantalla (§4.3) */
  enPantalla?: boolean;
  tarea: Tarea;
  fotograma: Fotograma | null;
  conexion: Conexion;
  /** «la del Racó»: de quién espera turno si está en cola */
  tras?: string;
}) {
  const t = useTema();
  const nav = useNav();
  const enVivo = useEstadoNavegador().capacidades.navegador_en_vivo;
  const e0 = estadoTarjeta(tarea, tras);
  // Sin navegador en vivo (v1): el último paso, sin «En directo».
  const e = tarea.faseWeb
    ? { ...e0, titulo: estadoWeb(tarea), sub: [tarea.sitio, tarea.titulo].filter(Boolean).join(" · ") }
    : !enVivo && tareaViva(tarea) && tarea.paso_actual ? { ...e0, sub: `Último paso: ${tarea.paso_actual.frase}` } : e0;
  const viva = tareaViva(tarea);
  const conFoto = viva && !!fotograma && !tareaCerrada(tarea) && enPantalla && tarea.control === "naru";
  const sinConexion = conexion.estado === "sin_conexion" && viva;
  const conPastilla = conFoto && !!fotograma && tarea.control === "naru";
  const tomar = enVivo && tarea.necesidad?.tipo === "control";
  const paso = tarea.paso_actual?.frase.replace(/…$/, "").toLowerCase();
  const fuente = conFoto && fotograma && !fotograma.sensible ? fuenteFotograma(fotograma.url, fotograma.cabeceras) : null;
  const colorTitulo = e.tono === "acc" ? t.acc : e.tono === "hot" ? t.hot : t.t1;

  return (
    <View
      style={[
        { ...ANCHO_HILO, alignSelf: "flex-start", borderRadius: 20, borderCurve: "continuous", backgroundColor: t.card, padding: 12 },
        t.cardShadow ? SOMBRA.e1 : null,
      ]}
    >
      <View accessible accessibilityLabel={`Navegador. ${e.titulo}${e.sub ? `. ${e.sub}` : ""}`} style={{ flexDirection: "row", gap: 10, alignItems: "center" }}>
        <Baldosa n={e.icono} size={32} fondo={t.btn2} color={e.tono === "acc" ? t.acc : e.tono === "hot" ? t.hot : t.t1} />
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text accessibilityLiveRegion="polite" numberOfLines={2} style={[F.apoyoM, { color: colorTitulo, fontWeight: "600" }]}>
            {e.titulo}
          </Text>
          {e.sub ? (
            <Text numberOfLines={2} style={[F.nota, { color: t.t2 }]}>
              {e.sub}
            </Text>
          ) : null}
        </View>
      </View>

      {tarea.estado === "en_cola" || (!enVivo && !conFoto) ? null : (
        <View
          accessible
          accessibilityRole="image"
          accessibilityLabel={
            conFoto && fotograma?.sensible
              ? "Pantalla oculta"
              : fuente
                ? `${tarea.control === "tu" ? "Tú" : "La secre"} en ${tarea.sitio}${paso ? `: ${paso}` : ""}`
                : "Tu ordenador"
          }
          style={{ marginTop: 10, aspectRatio: 16 / 10, borderRadius: 12, overflow: "hidden", backgroundColor: t.quote }}
        >
          {fuente ? (
            <Image source={fuente} style={{ width: "100%", height: "100%" }} contentFit="cover" cachePolicy="none" />
          ) : conFoto && fotograma?.sensible ? (
            <View style={{ flex: 1, alignItems: "center", justifyContent: "center", gap: 6 }}>
              <Icono n="lock" size={24} color={t.t2} />
              <Text style={[F.nota, { color: t.t2 }]}>Pantalla oculta</Text>
            </View>
          ) : (
            <View style={{ flex: 1, alignItems: "center", justifyContent: "center" }}>
              <Ilus n="portatil" size={96} />
            </View>
          )}
          {sinConexion ? (
            <Pastilla icono="cloudoff" texto="Sin conexión" />
          ) : conPastilla && fotograma ? (
            <PastillaFrescura f={fotograma} enVivo={enVivo} />
          ) : null}
        </View>
      )}

      {viva || (tarea.estado === "trabajando" && tarea.control !== "naru") ? (
        <View style={{ flexDirection: "row", marginTop: 10 }}>
          <Boton compacto tipo={tomar ? "pri" : "sec"} onPress={() => nav.navigate("Navegador", { tarea: tarea.id })}>
            {tomar ? "Tomar el control" : tarea.cajitaId ? "Verificar acceso" : "Abrir navegador"}
          </Boton>
        </View>
      ) : null}
    </View>
  );
});

/** «En directo» o «Hace 12 s»: la única parte de la tarjeta que lee el reloj. */
function PastillaFrescura({ f, enVivo }: { f: Fotograma; enVivo: boolean }) {
  const fr = frescuraReal(f, useAhora(), enVivo);
  return <Pastilla punto={fr.directo} icono={fr.directo ? undefined : "clock"} texto={fr.texto} />;
}

/** Pastilla sobre la miniatura: «En directo» con su punto de acento, «Hace 12 s» o «Sin conexión». */
function Pastilla({ texto, punto, icono }: { texto: string; punto?: boolean; icono?: NombreIcono }) {
  const t = useTema();
  return (
    <View
      style={{
        position: "absolute",
        top: 8,
        left: 8,
        flexDirection: "row",
        alignItems: "center",
        gap: 5,
        paddingHorizontal: 8,
        paddingVertical: 3,
        borderRadius: 999,
        backgroundColor: t.veil,
      }}
    >
      {punto ? <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: t.acc }} /> : null}
      {icono ? <Icono n={icono} size={14} color={t.t2} /> : null}
      <Text style={[F.hora, { color: t.t1, fontWeight: "500" }]}>{texto}</Text>
    </View>
  );
}
