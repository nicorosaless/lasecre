import { useState } from "react";
import { ActivityIndicator, Linking, Pressable, Text, View } from "react-native";

import { nombreSitio, type Necesidad } from "../../datos/navegador";
import { useAccionesNavegador, useEstadoNavegador, useTarea } from "../../estado/navegador";
import { useTema } from "../../tema/apariencia";
import { Baldosa, Boton, Enlace, F, Pulsable, Tarjeta, toque } from "../../ui/base";
import { Icono } from "../../ui/Icono";
import { ANCHO_HILO, Burbuja, CuentaAtras, LineaHilo, TarjetaSecreto } from "./piezas";

/**
 * Piezas pequeñas de «te necesito» (§4.4). Cada una vale para el hilo y para el mazo de encima
 * del compositor (`enMazo`), donde van cuando hay varias a la vez.
 */

/** Etiqueta corta de la pieza para la cabecera del mazo («Código · 1 de 2»). */
export const ETIQUETA_NECESIDAD: Record<Necesidad["tipo"], string> = {
  secreto: "Iniciar sesión",
  codigo: "Código",
  app_externa: "Otra app",
  aprobacion: "Aprobación",
  control: "Tomar el control",
  pregunta: "Pregunta",
};

/** Esquemas de las apps que sabemos abrir. Si no hay, «Abrir» no sale. */
const ENLACES_APP: Record<string, string> = { "Microsoft Authenticator": "msauth://" };

export function PiezaNecesidad({ n, enMazo }: { n: Necesidad; enMazo?: boolean }) {
  const nav = useAccionesNavegador();
  // El sitio de la tarea que la pide.
  const { nombre, en } = nombreSitio(useTarea(n.tarea_id)?.sitio ?? "");
  switch (n.tipo) {
    case "secreto":
    case "codigo":
      return (
        <TarjetaSecreto
          key={n.id}
          enMazo={enMazo}
          pieza={{
            tipo: n.tipo,
            titulo: n.texto,
            sitio: en,
            caduca: n.caduca,
            onHecho: () => nav.resolver(n),
            // Sin la contraseña o el código no hay forma de seguir: la tarea se para.
            onCancelar: () => nav.parar(n.tarea_id),
          }}
        />
      );
    case "app_externa":
      return <PiezaApp n={n} enMazo={enMazo} donde={nombre} onHecho={() => nav.resolver(n)} />;
    case "pregunta":
      return <PiezaPregunta n={n} enMazo={enMazo} />;
    case "aprobacion":
    case "control":
      // La aprobación va en el mazo de siempre y el control en la tarjeta del navegador.
      return null;
  }
}

/** «Abre la app y aprueba»: se cierra sola cuando la tarea sigue. */
function PiezaApp({ n, enMazo, donde, onHecho }: { n: Necesidad; enMazo?: boolean; donde: string; onHecho: () => void }) {
  const t = useTema();
  const enlace = n.app ? ENLACES_APP[n.app] : undefined;
  const Caja = enMazo ? View : Tarjeta;
  return (
    <Caja style={enMazo ? undefined : { alignSelf: "flex-start", ...ANCHO_HILO, padding: 12 }}>
      <View style={{ flexDirection: "row", gap: 12, alignItems: "flex-start" }}>
        <Baldosa n="movil" size={32} />
        <View style={{ flex: 1 }}>
          <Text style={[F.apoyoM, { color: t.t1, fontWeight: "600" }]}>{n.texto}</Text>
          <Text style={[F.nota, { color: t.t2 }]}>
            {n.app ? `En ${n.app}, aprueba la entrada en ${donde}.` : `Aprueba la entrada en ${donde} desde la otra app.`}
          </Text>
        </View>
      </View>
      <View style={{ marginTop: 10 }}>
        <CuentaAtras hasta={n.caduca} />
      </View>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 10, marginTop: 12 }}>
        <View accessibilityLiveRegion="polite" style={{ flex: 1, flexDirection: "row", alignItems: "center", gap: 8 }}>
          <ActivityIndicator size="small" color={t.t2} />
          <Text style={[F.apoyo, { color: t.t2 }]}>Esperando…</Text>
        </View>
        {/* demo: el backend detectará solo que la otra app lo aprobó */}
        <Enlace onPress={onHecho}>Ya lo he aprobado</Enlace>
        {enlace ? (
          <Boton tipo="pri" pequeno label={`Abrir ${n.app}`} onPress={() => Linking.openURL(enlace).catch(() => {})}>
            Abrir
          </Boton>
        ) : null}
      </View>
    </Caja>
  );
}

/** Burbuja de Naru con respuestas rápidas; la elegida queda con un check. */
export function PiezaPregunta({ n, enMazo }: { n: Necesidad; enMazo?: boolean }) {
  const t = useTema();
  const nav = useAccionesNavegador();
  const elegida = useEstadoNavegador().respuestas[n.id]?.r;
  const [local, setLocal] = useState<string | undefined>(elegida);
  const sel = elegida ?? local;
  const opciones = (
    <View accessibilityRole="radiogroup" accessibilityLabel={n.texto} style={{ flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: enMazo ? 10 : 6, maxWidth: enMazo ? undefined : "78%" }}>
      {(n.opciones ?? []).map((o) => {
        const on = sel === o;
        const off = !!sel && !on;
        return (
          <Pulsable
            key={o}
            role="radio"
            label={o}
            checked={on}
            disabled={!!sel}
            haptica="no"
            radio={18}
            hitSlop={{ top: 4, bottom: 4 }}
            onPress={() => {
              toque();
              setLocal(o);
              nav.resolver(n, o);
            }}
            style={{
              minHeight: 36,
              paddingHorizontal: 14,
              borderRadius: 18,
              flexDirection: "row",
              alignItems: "center",
              gap: 6,
              backgroundColor: on ? t.bn : t.btn2,
              opacity: off ? 0.45 : 1,
            }}
          >
            {on ? <Icono n="ok" size={16} trazo={2.2} color={t.bnT} /> : null}
            <Text style={[F.apoyoM, { color: on ? t.bnT : t.t1 }]}>{o}</Text>
          </Pulsable>
        );
      })}
    </View>
  );
  if (enMazo)
    return (
      <View>
        <Text style={[F.cuerpo, { color: t.t1 }]}>{n.texto}</Text>
        {opciones}
      </View>
    );
  return (
    <View>
      <Burbuja yo={false} texto={n.texto} cont={false} />
      {opciones}
    </View>
  );
}

/** «Iniciar sesión en Atenea» lanzado desde Conexiones › Cuentas (§4.8). */
export function SesionCampus() {
  const [fase, setFase] = useState<"pide" | "hecho" | "cancelado">("pide");
  const [caduca] = useState(() => Date.now() + 60 * 60_000);
  if (fase === "hecho") return <LineaHilo icono="lock" tono="ok" titulo="He iniciado sesión en el campus" sub="La contraseña no queda en el chat" />;
  if (fase === "cancelado")
    return <LineaHilo icono="key" titulo="Cancelado. Pídemelo cuando quieras" sub="No he guardado nada" derecha={<Enlace onPress={() => setFase("pide")}>Volver a pedir</Enlace>} />;
  return (
    <TarjetaSecreto
      pieza={{ tipo: "secreto", titulo: "Iniciar sesión en el campus", sitio: "en el campus", caduca, onHecho: () => setFase("hecho"), onCancelar: () => setFase("cancelado") }}
    />
  );
}

/** Enlace de la aprobación con su tarea, dentro de la tarjeta del mazo. */
export function EnlaceTarea({ titulo, sitio, caduca }: { titulo: string; sitio: string; caduca: number }) {
  const t = useTema();
  return (
    <View style={{ marginTop: 10, gap: 6 }}>
      <View style={{ flexDirection: "row", gap: 6, alignItems: "center" }}>
        <Icono n="globe" size={16} color={t.t2} />
        <Text style={[F.nota, { color: t.t2, flex: 1 }]}>
          Para tu tarea {nombreSitio(sitio).en}: {titulo.charAt(0).toLowerCase() + titulo.slice(1)}
        </Text>
      </View>
      <CuentaAtras hasta={caduca} />
    </View>
  );
}
