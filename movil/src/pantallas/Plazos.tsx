import * as Haptics from "expo-haptics";
import * as WebBrowser from "expo-web-browser";
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ActivityIndicator, Linking, Pressable, StyleSheet, Text, View } from "react-native";

import { dia, PLAZOS, type Plazo } from "../datos/demo";
import { useDemo } from "../estado/demo";
import { useModo } from "../estado/modo";
import { useAccionesPestana } from "../estado/pestana";
import type { CategoriaPlazo, PlazoApi } from "../api/tipos";
import { plazoParaRecrear } from "../estado/bandeja";
import { agruparPlazos, asignaturasDe, categoriaPlazo, chipsCategorias, filasOcultas, filtrarPlazos, type FilaPlazo, type GruposPlazos } from "../estado/plazos";
import { useClienteReal, usePlazos } from "../estado/real";
import { CROMO } from "../tema/tokens";
import { useAviso } from "../ui/aviso";
import { destinoEnlace } from "../ui/enlaces";
import { useMenu, type ItemMenu, type VistaRef } from "../ui/menu";
import { useTema } from "../tema/apariencia";
import { R, SOMBRA } from "../tema/tokens";
import { Baldosa, Boton, Enlace, F, Ilus, Plano, Titulo, toque, Vacio } from "../ui/base";
import { Icono } from "../ui/Icono";
import { FilaChips, PaginaPestana, type OpcionChip } from "./comun";

function SeccionPunto({ children, color, suave }: { children: string; color: string; suave: string }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 9, marginTop: 18, marginBottom: 4, marginHorizontal: 4 }}>
      <View style={{ width: 18, height: 18, borderRadius: 9, backgroundColor: suave, alignItems: "center", justifyContent: "center" }}>
        <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: color }} />
      </View>
      <Text accessibilityRole="header" style={[F.cuerpoM, { color }]}>
        {children}
      </Text>
    </View>
  );
}

function Raya() {
  const t = useTema();
  return <View style={{ height: StyleSheet.hairlineWidth * 2, backgroundColor: t.sep, marginTop: 12, marginBottom: 4 }} />;
}

const FilaPlazo = memo(function FilaPlazo({ p, declarada, onDeclarar }: { p: Plazo; declarada?: boolean; onDeclarar?: (v: boolean) => void }) {
  const t = useTema();
  const hot = p.hot && !declarada;
  return (
    <View style={{ flexDirection: "row", gap: 12, paddingVertical: 10, paddingLeft: 4, alignItems: "flex-start" }}>
      <Ilus n={p.ilus} style={{ marginTop: 2 }} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={[F.cuerpoM, { color: p.entregada ? t.t2 : t.t1 }]}>{p.t}</Text>
        <Text style={[F.apoyo, { color: t.t2, marginTop: 1 }]}>{p.d}</Text>
        {p.rem ? (
          <View style={{ flexDirection: "row", gap: 5, alignItems: "center", marginTop: 2 }}>
            {hot ? <Icono n="alert" size={16} color={t.hot} /> : null}
            <Text style={{ fontSize: 14, lineHeight: 20, fontWeight: "500", color: hot ? t.hot : t.t2, flexShrink: 1 }}>{p.rem}</Text>
          </View>
        ) : null}
        {declarada ? (
          <View style={{ flexDirection: "row", gap: 5, alignItems: "center", marginTop: 2 }}>
            <Icono n="hand" size={16} color={t.t2} />
            <Text style={{ fontSize: 14, lineHeight: 20, color: t.t2, flexShrink: 1 }}>
              Declarada a las 18:47 · espero a que {p.fuente} lo confirme
            </Text>
          </View>
        ) : null}
      </View>
      {p.entregada ? (
        <View accessibilityLabel="Entregada" style={{ width: 44, height: 44, alignItems: "center", justifyContent: "center", alignSelf: "center" }}>
          <View style={{ width: 26, height: 26, borderRadius: 13, backgroundColor: t.btn1, alignItems: "center", justifyContent: "center" }}>
            <Icono n="ok" size={14} trazo={2.4} color={t.btn1T} />
          </View>
        </View>
      ) : p.casilla ? (
        <Pressable
          accessibilityRole="checkbox"
          accessibilityLabel={`Ya la entregué: ${p.t}`}
          accessibilityState={{ checked: !!declarada }}
          onPress={() => {
            toque();
            onDeclarar?.(!declarada);
          }}
          style={{ width: 44, height: 44, alignItems: "center", justifyContent: "center", alignSelf: "center" }}
        >
          <View
            style={{
              width: 26,
              height: 26,
              borderRadius: 13,
              borderWidth: 1.75,
              borderColor: declarada ? t.acc : t.t2,
              backgroundColor: declarada ? t.accSoft : "transparent",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            {declarada ? <Icono n="hand" size={14} color={t.acc} /> : null}
          </View>
        </Pressable>
      ) : (
        <View style={{ width: 44, height: 44, alignItems: "center", justifyContent: "center", alignSelf: "center" }}>
          <Icono n="chev" size={16} color={t.t2} />
        </View>
      )}
    </View>
  );
});

/* ---------- modo real: `GET /api/plazos` ---------- */

type AlAcciones = (p: FilaPlazo, ancla: React.RefObject<VistaRef | null>) => void;

/** Google (Calendar, Gmail) con el sistema, que tiene tu sesión; lo demás, en el navegador de dentro. */
const abrirPlazo = (url: string) =>
  void (destinoEnlace(url).tipo === "sistema"
    ? Linking.openURL(url).catch(() => {})
    : WebBrowser.openBrowserAsync(url, { presentationStyle: WebBrowser.WebBrowserPresentationStyle.PAGE_SHEET }).catch(() => Linking.openURL(url)));

/** La fila real: título, sigla · fecha entera, la fuente en pequeño. Con `url`, tocar la abre; mantener pulsado, sus acciones. */
const FilaPlazoReal = memo(function FilaPlazoReal({ p, onAcciones }: { p: FilaPlazo; onAcciones?: AlAcciones }) {
  const t = useTema();
  const ancla = useRef<VistaRef>(null);
  const mantener = onAcciones && p.acciones.some((x) => x !== "abrir") ? () => onAcciones(p, ancla) : undefined;
  const contenido = (
    <>
      <Ilus n={p.ilus} style={{ marginTop: 2 }} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={[F.cuerpoM, { color: t.t1 }]} numberOfLines={2}>
          {p.titulo}
        </Text>
        <Text style={[F.apoyo, { color: t.t2, marginTop: 1 }]}>{p.sub}</Text>
        {p.nota ? (
          <View style={{ flexDirection: "row", gap: 5, alignItems: "center", marginTop: 2 }}>
            {p.urgente ? <Icono n="alert" size={16} color={t.hot} /> : null}
            <Text style={{ fontSize: 14, lineHeight: 20, fontWeight: "500", color: p.urgente ? t.hot : t.t2, flexShrink: 1 }}>{p.nota}</Text>
          </View>
        ) : null}
        {p.cita ? (
          <Text style={[F.apoyo, { color: t.t2, marginTop: 2 }]} numberOfLines={2}>
            {p.cita}
          </Text>
        ) : null}
        {p.fuente ? (
          <View style={{ alignSelf: "flex-start", marginTop: 6, paddingHorizontal: 7, paddingVertical: 2, borderRadius: R.cola, backgroundColor: t.btn2 }}>
            <Text style={{ fontSize: 12, lineHeight: 16, fontWeight: "600", color: t.t2 }}>{p.fuente}</Text>
          </View>
        ) : null}
      </View>
    </>
  );
  const estilo = { flexDirection: "row", gap: 12, paddingVertical: 10, paddingLeft: 4, alignItems: "flex-start" } as const;
  if (!p.url)
    return (
      <Pressable
        ref={ancla}
        disabled={!mantener}
        accessibilityHint={mantener ? "Mantén pulsado para ver qué puedes hacer." : undefined}
        accessibilityActions={mantener ? [{ name: "longpress", label: "Acciones" }] : undefined}
        onAccessibilityAction={() => mantener?.()}
        onLongPress={mantener}
        delayLongPress={350}
        style={estilo}
      >
        {contenido}
      </Pressable>
    );
  return (
    <Pressable
      ref={ancla}
      accessibilityRole="link"
      accessibilityHint={[p.fuente ? `Lo abre en ${p.fuente}.` : "Abre el original.", mantener ? "Mantén pulsado para ver qué puedes hacer." : ""].join(" ").trim()}
      accessibilityActions={mantener ? [{ name: "longpress", label: "Acciones" }] : undefined}
      onAccessibilityAction={() => mantener?.()}
      onLongPress={mantener}
      delayLongPress={350}
      onPress={() => {
        toque();
        abrirPlazo(p.url);
      }}
      style={({ pressed }) => [estilo, { opacity: pressed ? 0.6 : 1 }]}
    >
      {contenido}
      <View style={{ width: 32, height: 44, alignItems: "center", justifyContent: "center", alignSelf: "center" }}>
        <Icono n="chev" size={16} color={t.t2} />
      </View>
    </Pressable>
  );
});

const SECCIONES_REALES: { k: keyof GruposPlazos; titulo: string; tono: "hot" | "acc" | "t2" }[] = [
  { k: "hoy", titulo: "Hoy", tono: "hot" },
  { k: "semana", titulo: "Esta semana", tono: "acc" },
  { k: "despues", titulo: "Más adelante", tono: "acc" },
  { k: "sinFecha", titulo: "Sin fecha confirmada", tono: "t2" },
];

/**
 * Lo vencido no sale (La persona, 2026-12-10). Chips por categoría (de dónde sale el plazo); la asignatura
 * solo como segundo filtro dentro de Universidad. Cada fila con su fecha entera y su fuente.
 */
function PlazosReales() {
  const t = useTema();
  const { datos, cargando, error, recargar } = usePlazos();
  const cliente = useClienteReal();
  const menu = useMenu();
  const [aviso, avisar] = useAviso(CROMO.compositorAbajo);
  // «Ver ocultos», al final: lo que se ocultó y desde donde se vuelve a mostrar
  const [ocultos, setOcultos] = useState<{ abierto: boolean; lista: PlazoApi[] | null; error: boolean }>({ abierto: false, lista: null, error: false });
  const leerOcultos = useCallback(async () => {
    if (!cliente) return;
    try {
      const r = await cliente.plazosOcultos();
      setOcultos((o) => ({ ...o, lista: r.plazos, error: false }));
    } catch {
      setOcultos((o) => ({ ...o, error: true }));
    }
  }, [cliente]);
  useEffect(() => {
    if (ocultos.abierto) void leerOcultos();
  }, [ocultos.abierto, datos, leerOcultos]);
  /** Ocultar lo de otras fuentes (y volver a mostrarlo) o borrar lo tuyo, con «Deshacer» (lo borrado se vuelve a apuntar igual). */
  const acciones = useCallback<AlAcciones>(
    (p, ancla) => {
      const xs = p.acciones.filter((x) => x === "abrir" || x === "ocultar" || x === "mostrar" || x === "borrar");
      const items: ItemMenu[] = xs.map((x) =>
        x === "abrir"
          ? { label: p.fuente ? `Abrir en ${p.fuente}` : "Abrir el original", icono: "globe" }
          : x === "ocultar"
            ? { label: "Ocultar este plazo", icono: "eyeoff" }
            : x === "mostrar"
              ? { label: "Volver a mostrar", icono: "eye" }
              : { label: "Borrar", icono: "trash", peligro: true },
      );
      Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
      menu(ancla, items, (i) => {
        const x = xs[i];
        if (x === "abrir") return abrirPlazo(p.url);
        if (!cliente) return;
        const original = [...(datos ?? []), ...(ocultos.lista ?? [])].find((d) => d.id === p.id);
        if (x === "ocultar" || x === "mostrar") {
          const ocultar = x === "ocultar";
          cliente.ocultarPlazo(p.id, ocultar).then(
            () => {
              Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
              void recargar();
              avisar(ocultar ? "Plazo oculto" : "Plazo visible otra vez", () => {
                cliente
                  .ocultarPlazo(p.id, !ocultar)
                  .then(() => recargar())
                  .catch(() => avisar("No he podido deshacerlo. Revisa la conexión y vuelve a probar."));
              });
            },
            () => avisar(ocultar ? "No he podido ocultarlo. Revisa la conexión y vuelve a probar." : "No he podido mostrarlo. Revisa la conexión y vuelve a probar."),
          );
          return;
        }
        cliente.borrarPlazo(p.id).then(
          (r) => {
            Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
            void recargar();
            const como = r.borrado ?? original;
            avisar(
              "Plazo borrado",
              como
                ? () => {
                    cliente
                      .crearPlazo(plazoParaRecrear(como))
                      .then(() => recargar())
                      .catch(() => avisar("No he podido deshacerlo. Revisa la conexión y vuelve a probar."));
                  }
                : undefined,
            );
          },
          () => avisar("No he podido borrarlo. Revisa la conexión y vuelve a probar."),
        );
      });
    },
    [cliente, menu, datos, ocultos.lista, recargar, avisar],
  );
  const [categoria, setCategoria] = useState<"" | CategoriaPlazo>("");
  const [asignatura, setAsignatura] = useState("");
  const vigentes = useMemo(() => filtrarPlazos(datos ?? [], new Date()), [datos]);
  const categorias = useMemo(() => chipsCategorias(vigentes), [vigentes]);
  // Con una sola categoría no hay chips de categoría: esa cuenta como elegida (y su segundo filtro, si lo tiene).
  const unica = categorias.length === 2 ? categorias[1]!.clave : null;
  const catActiva = unica ?? (categorias.some((c) => c.clave === categoria) ? categoria : "");
  const deUni = useMemo(() => vigentes.filter((p) => categoriaPlazo(p) === "universidad"), [vigentes]);
  const chips = useMemo<OpcionChip<string>[]>(() => [{ clave: "", etiqueta: "Todas", cuenta: deUni.length }, ...asignaturasDe(deUni)], [deUni]);
  const activa = catActiva === "universidad" && chips.some((c) => c.clave === asignatura) ? asignatura : "";
  const grupos = useMemo(() => agruparPlazos(vigentes, new Date(), activa || null, catActiva || null), [vigentes, activa, catActiva]);
  const secciones = SECCIONES_REALES.filter((s) => grupos[s.k].length);
  const color = { hot: [t.hot, t.hotSoft], acc: [t.acc, t.accSoft], t2: [t.t2, t.btn2] } as const;
  return (
    <PaginaPestana alRecargar={recargar} encima={aviso}>
      <Titulo>Plazos</Titulo>
      {error ? (
        <View
          accessibilityLiveRegion="polite"
          style={[{ flexDirection: "row", gap: 12, padding: 16, paddingHorizontal: 16, borderRadius: R.tarjeta, backgroundColor: t.card, marginBottom: 6 }, t.cardShadow ? SOMBRA.e1 : null]}
        >
          <Baldosa n="cloudoff" color={t.hot} />
          <View style={{ flex: 1 }}>
            <Text style={[F.fila, { color: t.t1 }]}>No puedo leer tus plazos</Text>
            <Text style={[F.p14, { color: t.t2, marginTop: 2 }]}>{datos ? `${error}. Lo que ves es lo último que leí.` : error}</Text>
            <Boton pequeno icono="retry" disabled={cargando} style={{ marginTop: 10 }} onPress={() => void recargar()}>
              Reintentar ahora
            </Boton>
          </View>
        </View>
      ) : null}
      {!datos && cargando ? <ActivityIndicator color={t.t2} style={{ marginTop: 24 }} /> : null}
      {datos && !vigentes.length ? (
        <Vacio
          ilus="tumbona"
          titulo="No tienes plazos pendientes"
          texto="Cuando haya una fecha confirmada en la uni, en Todoist, en tu calendario o en un correo, sale aquí con su fuente."
        />
      ) : null}
      {categorias.length > 2 ? <FilaChips etiqueta="Filtrar por categoría" opciones={categorias} activa={catActiva} alElegir={setCategoria} /> : null}
      {catActiva === "universidad" && chips.length > 2 ? <FilaChips etiqueta="Filtrar por asignatura" opciones={chips} activa={activa} alElegir={setAsignatura} /> : null}
      {secciones.map((s, i) => (
        <View key={s.k}>
          {i ? <Raya /> : null}
          <SeccionPunto color={color[s.tono][0]} suave={color[s.tono][1]}>
            {s.titulo}
          </SeccionPunto>
          <Plano>
            {grupos[s.k].map((p) => (
              <FilaPlazoReal key={p.id} p={p} onAcciones={acciones} />
            ))}
          </Plano>
        </View>
      ))}
      {datos ? (
        <View style={{ marginTop: 20, alignItems: "flex-start" }}>
          <Enlace onPress={() => setOcultos((o) => ({ ...o, abierto: !o.abierto }))}>{ocultos.abierto ? "Dejar de ver los ocultos" : "Ver los plazos ocultos"}</Enlace>
        </View>
      ) : null}
      {ocultos.abierto ? (
        <View accessibilityLiveRegion="polite">
          {ocultos.error ? (
            <Text style={[F.apoyo, { color: t.t2, marginTop: 8 }]}>No he podido leer los plazos ocultos. Revisa la conexión y vuelve a probar.</Text>
          ) : !ocultos.lista ? (
            <ActivityIndicator color={t.t2} style={{ marginTop: 12 }} />
          ) : !ocultos.lista.length ? (
            <Text style={[F.apoyo, { color: t.t2, marginTop: 8 }]}>No tienes ningún plazo oculto.</Text>
          ) : (
            <>
              <Text style={[F.apoyo, { color: t.t2, marginTop: 8 }]}>Mantén pulsado uno para volver a mostrarlo.</Text>
              <Plano>
                {filasOcultas(ocultos.lista, new Date()).map((p) => (
                  <FilaPlazoReal key={p.id} p={p} onAcciones={acciones} />
                ))}
              </Plano>
            </>
          )}
        </View>
      ) : null}
    </PaginaPestana>
  );
}

export function PlazosPantalla() {
  if (!useModo().demo) return <PlazosReales />;
  return <PlazosDemo />;
}

function PlazosDemo() {
  const t = useTema();
  const { errorFuente, vacios, lab12Declarada, setLab12Declarada } = useDemo();
  const { setPestana } = useAccionesPestana();
  const [declaradas, setDeclaradas] = useState<Record<string, boolean>>({});
  const [mas, setMas] = useState(false);
  const [reintento, setReintento] = useState<"no" | "cargando" | "hecho">("no");

  if (vacios.has("plazos"))
    return (
      <PaginaPestana>
        <Titulo>Plazos</Titulo>
        <Vacio
          ilus="tumbona"
          titulo="No tienes nada pendiente"
          texto="Miro tus fuentes cada 15 minutos. Si sale algo, aparece aquí con su fecha y su fuente."
        />
      </PaginaPestana>
    );

  const deCampus = (p: Plazo): Plazo => (errorFuente ? { ...p, d: p.d.replace("Fuente: Campus virtual", "Fuente: Campus virtual, a las 18:05") } : p);
  const decl = (k: string) => ({
    declarada: !!declaradas[k],
    onDeclarar: (v: boolean) => setDeclaradas((d) => ({ ...d, [k]: v })),
  });

  return (
    <PaginaPestana>
      <Titulo>Plazos</Titulo>
      {errorFuente ? (
        <View
          accessibilityLiveRegion="polite"
          style={[{ flexDirection: "row", gap: 12, padding: 16, paddingHorizontal: 16, borderRadius: R.tarjeta, backgroundColor: t.card, marginBottom: 6 }, t.cardShadow ? SOMBRA.e1 : null]}
        >
          <Baldosa n="cloudoff" color={t.hot} />
          <View style={{ flex: 1 }}>
            <Text style={[F.fila, { color: t.t1 }]}>No puedo leer el campus</Text>
            <Text style={[F.p14, { color: t.t2, marginTop: 2 }]}>
              {reintento === "cargando"
                ? "Reintentando…"
                : reintento === "hecho"
                  ? "Sigue sin responder a las 18:47. Lo intento otra vez a las 19:00. Lo que ves de él es de las 18:05."
                  : "No responde desde las 18:10. Lo que ves de él es de las 18:05. Lo vuelvo a intentar a las 19:00."}
            </Text>
            <Boton
              pequeno
              icono="retry"
              disabled={reintento === "cargando"}
              style={{ marginTop: 10 }}
              onPress={() => {
                setReintento("cargando");
                setTimeout(() => setReintento("hecho"), 1200);
              }}
            >
              Reintentar ahora
            </Boton>
          </View>
        </View>
      ) : (
        <Pressable
          accessibilityRole="button"
          onPress={() => setPestana("chat")}
          style={{ flexDirection: "row", gap: 8, alignItems: "flex-start", marginTop: -4, marginBottom: 4, marginHorizontal: 4, minHeight: 44, paddingVertical: 4 }}
        >
          <View style={{ marginTop: 2 }}>
            <Icono n="info" size={16} color={t.t2} />
          </View>
          <Text style={[F.p14, { color: t.t2, flex: 1 }]}>
            {`Campus virtual: lo último que leí es de ayer, ${dia(-1)}, a las 22:10. Falta renovar el token.`}{" "}
            <Text style={{ color: t.acc, fontWeight: "600" }}>Renovar</Text>
          </Text>
        </Pressable>
      )}

      <SeccionPunto color={t.hot} suave={t.hotSoft}>
        Hoy
      </SeccionPunto>
      <Plano>
        <FilaPlazo p={PLAZOS.lab12} declarada={lab12Declarada} onDeclarar={setLab12Declarada} />
      </Plano>
      <Raya />
      <SeccionPunto color={t.acc} suave={t.accSoft}>
        Próximos 7 días
      </SeccionPunto>
      <Plano>
        <FilaPlazo p={PLAZOS.tut} />
        <FilaPlazo p={deCampus(PLAZOS.lab9)} {...decl("lab9")} />
        <FilaPlazo p={deCampus(PLAZOS.prop)} {...decl("prop")} />
        {mas ? (
          <>
            <FilaPlazo p={PLAZOS.exam} />
            <FilaPlazo p={PLAZOS.grupo} {...decl("grupo")} />
            <FilaPlazo p={PLAZOS.tfgr} />
          </>
        ) : null}
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ expanded: mas }}
          onPress={() => setMas((m) => !m)}
          style={{ flexDirection: "row", gap: 10, alignItems: "center", minHeight: 44, paddingHorizontal: 4 }}
        >
          <View style={{ transform: [{ rotate: mas ? "180deg" : "0deg" }] }}>
            <Icono n="down" size={16} color={t.t2} />
          </View>
          <Text style={[F.apoyo, { color: t.t2 }]}>{mas ? "Mostrar menos" : "Mostrar 3 más"}</Text>
        </Pressable>
      </Plano>
      <Raya />
      <SeccionPunto color={t.t2} suave={t.btn2}>
        Sin confirmar
      </SeccionPunto>
      <Plano>
        <FilaPlazo p={PLAZOS.tfg} />
      </Plano>
      <Raya />
      <SeccionPunto color={t.t2} suave={t.btn2}>
        Entregadas
      </SeccionPunto>
      <Plano>
        <FilaPlazo p={PLAZOS.lab11} />
      </Plano>
    </PaginaPestana>
  );
}
