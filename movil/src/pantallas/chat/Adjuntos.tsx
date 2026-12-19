/**
 * Adjuntos del chat (modo real): la hoja del «+» (Fotos, Cámara, Archivos), las fichas
 * encima del compositor mientras suben y las de la burbuja. Los estados viven en
 * `estado/adjuntos` (puros, con tests); aquí solo los selectores de iOS, la subida y la UI.
 */
import * as DocumentPicker from "expo-document-picker";
import { Image } from "expo-image";
import * as ImagePicker from "expo-image-picker";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { ActivityIndicator, Modal, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import Animated, { SlideInDown } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import type { Cliente } from "../../api/cliente";
import { Servidor, SinRed } from "../../api/errores";
import type { AdjuntoMensaje } from "../../api/tipos";
import {
  claseDeAdjunto,
  FICHA_CLASE,
  lineaFicha,
  MAX_ADJUNTOS,
  mensajeDeFalloSubida,
  nombreConExtension,
  nombreCorto,
  nombrePorDefecto,
  puedeReintentar,
  reducirAdjuntos,
  resumenEnvio,
  siguienteASubir,
  TEXTO_ADJUNTOS,
  type AdjuntoLocal,
  type Elegido,
} from "../../estado/adjuntos";
import { useTema } from "../../tema/apariencia";
import { R, SOMBRA } from "../../tema/tokens";
import { alSoltar, Baldosa, F } from "../../ui/base";
import { Icono } from "../../ui/Icono";

export type OrigenAdjunto = "fotos" | "camara" | "archivos";

let contador = 0;
const nuevaClave = () => `adj-${Date.now().toString(36)}-${++contador}`;

/** La lista del compositor y su subida, de una en una, a tu ordenador. */
export function useAdjuntos(cliente: Cliente | null) {
  const [lista, dispatch] = useReducer(reducirAdjuntos, []);
  const [aviso, setAviso] = useState<string | null>(null);
  const [vuelta, setVuelta] = useState(0);
  const enCurso = useRef<string | null>(null);

  useEffect(() => {
    const x = siguienteASubir(lista, enCurso.current);
    if (!x || !cliente) return;
    enCurso.current = x.clave;
    (async () => {
      try {
        const datos = await (await fetch(x.uri)).blob();
        const r = await cliente.subirAdjunto(x.nombre, datos, x.tipo || datos.type || "application/octet-stream");
        dispatch({ tipo: "subido", clave: x.clave, ficha: r });
      } catch (e) {
        dispatch({ tipo: "fallo", clave: x.clave, mensaje: mensajeDeFalloSubida(e instanceof Servidor ? e.estado : e instanceof SinRed ? 0 : 500) });
      } finally {
        if (enCurso.current === x.clave) enCurso.current = null;
        setVuelta((n) => n + 1);
      }
    })();
  }, [lista, cliente, vuelta]);

  /* el aviso (sin cámara, demasiados) se va solo */
  useEffect(() => {
    if (!aviso) return;
    const t = setTimeout(() => setAviso(null), 4000);
    return () => clearTimeout(t);
  }, [aviso]);

  const anadir = useCallback(
    (elegidos: Elegido[]) => {
      if (!elegidos.length) return;
      if (lista.length + elegidos.length > MAX_ADJUNTOS) setAviso(TEXTO_ADJUNTOS.demasiados);
      dispatch({ tipo: "anadir", elegidos, claves: elegidos.map(nuevaClave) });
    },
    [lista.length],
  );

  const elegir = useCallback(
    async (origen: OrigenAdjunto) => {
      const hueco = MAX_ADJUNTOS - lista.length;
      if (hueco <= 0) {
        setAviso(TEXTO_ADJUNTOS.demasiados);
        return;
      }
      try {
        if (origen === "archivos") {
          const r = await DocumentPicker.getDocumentAsync({ type: "*/*", multiple: true, copyToCacheDirectory: true });
          if (r.canceled) return;
          anadir(r.assets.map((a) => ({ nombre: a.name, tipo: a.mimeType ?? "", bytes: a.size ?? null, uri: a.uri })));
          return;
        }
        if (origen === "camara") {
          const p = await ImagePicker.requestCameraPermissionsAsync();
          if (!p.granted) {
            setAviso(TEXTO_ADJUNTOS.sinCamara);
            return;
          }
        }
        const opciones: ImagePicker.ImagePickerOptions = {
          quality: 0.85,
          // HEIC → JPEG: lo que entienden tu ordenador y los modelos.
          preferredAssetRepresentationMode: ImagePicker.UIImagePickerPreferredAssetRepresentationMode.Compatible,
        };
        const r =
          origen === "camara"
            ? await ImagePicker.launchCameraAsync({ ...opciones, mediaTypes: ["images"] })
            : await ImagePicker.launchImageLibraryAsync({ ...opciones, mediaTypes: ["images", "videos"], allowsMultipleSelection: true, selectionLimit: hueco, orderedSelection: true });
        if (r.canceled) return;
        const ahora = new Date();
        anadir(
          r.assets.map((a) => ({
            nombre: nombreConExtension(a.fileName || nombrePorDefecto("Foto", ahora), a.uri),
            tipo: a.mimeType ?? (a.type === "video" ? "video/quicktime" : "image/jpeg"),
            bytes: a.fileSize ?? null,
            uri: a.uri,
          })),
        );
      } catch {
        setAviso(TEXTO_ADJUNTOS.noAbre);
      }
    },
    [lista.length, anadir],
  );

  return {
    lista,
    resumen: resumenEnvio(lista),
    aviso,
    elegir,
    anadir,
    reintentar: (clave: string) => dispatch({ tipo: "reintentar", clave }),
    quitar: (clave: string) => dispatch({ tipo: "quitar", clave }),
    vaciar: () => dispatch({ tipo: "vaciar" }),
  };
}

export type Adjuntos = ReturnType<typeof useAdjuntos>;

/* ---------- la hoja del «+» ---------- */

const ORIGENES: { origen: OrigenAdjunto; icono: "photo" | "cam" | "file"; titulo: string; sub: string }[] = [
  { origen: "fotos", icono: "photo", titulo: "Fotos", sub: "Elige varias a la vez" },
  { origen: "camara", icono: "cam", titulo: "Cámara", sub: "Haz una foto ahora" },
  { origen: "archivos", icono: "file", titulo: "Archivos", sub: "PDF, audio o lo que sea, hasta 25 MB" },
];

/**
 * Hoja corta desde abajo. El selector de iOS se abre cuando la hoja ya se ha ido
 * (`onDismiss`): dos presentaciones a la vez no salen.
 */
export function HojaAdjuntar({ visible, onCerrar, onElegir }: { visible: boolean; onCerrar: () => void; onElegir: (o: OrigenAdjunto) => void }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const elegido = useRef<OrigenAdjunto | null>(null);
  const alIrse = () => {
    const o = elegido.current;
    elegido.current = null;
    if (o) onElegir(o);
  };
  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onCerrar} onDismiss={alIrse}>
      <Pressable style={[StyleSheet.absoluteFill, { backgroundColor: "rgba(0,0,0,0.32)" }]} onPress={onCerrar} accessibilityRole="button" accessibilityLabel="Cerrar" />
      <Animated.View
        entering={SlideInDown.duration(220)}
        accessibilityViewIsModal
        onAccessibilityEscape={onCerrar}
        style={[
          { position: "absolute", left: 8, right: 8, bottom: ins.bottom + 8, borderRadius: R.hoja, borderCurve: "continuous", backgroundColor: t.sheet, paddingVertical: 8, paddingHorizontal: 8 },
          SOMBRA.e3,
        ]}
      >
        <View style={{ alignSelf: "center", width: 36, height: 5, borderRadius: 3, backgroundColor: t.sep, marginBottom: 6 }} />
        <Text accessibilityRole="header" style={[F.apoyoM, { color: t.t2, paddingHorizontal: 12, paddingBottom: 4 }]}>
          Adjuntar
        </Text>
        {ORIGENES.map((o) => (
          <Pressable
            key={o.origen}
            accessibilityRole="button"
            accessibilityLabel={o.titulo}
            accessibilityHint={o.sub}
            onPress={() => {
              alSoltar("suave");
              elegido.current = o.origen;
              onCerrar();
            }}
            style={({ pressed }) => ({
              flexDirection: "row",
              alignItems: "center",
              gap: 12,
              minHeight: 56,
              paddingVertical: 8,
              paddingHorizontal: 12,
              borderRadius: 16,
              backgroundColor: pressed ? t.sep : "transparent",
            })}
          >
            <Baldosa n={o.icono} color={t.t1} />
            <View style={{ flex: 1 }}>
              <Text style={[F.fila, { color: t.t1 }]}>{o.titulo}</Text>
              <Text style={[F.nota, { color: t.t2 }]}>{o.sub}</Text>
            </View>
          </Pressable>
        ))}
      </Animated.View>
    </Modal>
  );
}

/* ---------- encima del compositor: lo que sube ---------- */

function Miniatura({ uri, clase, size, radio }: { uri?: string; clase: ReturnType<typeof claseDeAdjunto>; size: number; radio: number }) {
  const t = useTema();
  const [rota, setRota] = useState(false);
  if (clase === "imagen" && uri && !rota)
    return <Image source={{ uri }} contentFit="cover" onError={() => setRota(true)} style={{ width: size, height: size, borderRadius: radio }} accessibilityIgnoresInvertColors />;
  return (
    <View style={{ width: size, height: size, borderRadius: radio, alignItems: "center", justifyContent: "center", backgroundColor: t.sep }}>
      <Icono n={FICHA_CLASE[clase].icono} size={Math.round(size * 0.5)} color={t.t1} />
    </View>
  );
}

function ChipAdjunto({ a, adj }: { a: AdjuntoLocal; adj: Adjuntos }) {
  const t = useTema();
  const clase = claseDeAdjunto(a.tipo, a.nombre);
  const reintentable = puedeReintentar(a);
  const linea = a.st === "subiendo" ? TEXTO_ADJUNTOS.subiendo : a.st === "error" ? a.error ?? TEXTO_ADJUNTOS.noSube : lineaFicha(a);
  return (
    <View style={{ flexDirection: "row", alignItems: "center", height: 52, maxWidth: 230, borderRadius: 14, borderCurve: "continuous", backgroundColor: t.bs, paddingLeft: 6, paddingRight: 4 }}>
      <Pressable
        disabled={!reintentable}
        onPress={() => adj.reintentar(a.clave)}
        accessibilityRole={reintentable ? "button" : undefined}
        accessibilityLabel={`${a.nombre}. ${linea}${reintentable ? `. ${TEXTO_ADJUNTOS.reintentar}` : ""}`}
        style={{ flexDirection: "row", alignItems: "center", gap: 8, flexShrink: 1 }}
      >
        <View>
          <Miniatura uri={a.uri} clase={clase} size={40} radio={R.baldosa} />
          {a.st !== "listo" ? (
            <View style={[StyleSheet.absoluteFill, { borderRadius: R.baldosa, alignItems: "center", justifyContent: "center", backgroundColor: "rgba(0,0,0,0.38)" }]}>
              {a.st === "subiendo" ? <ActivityIndicator size="small" color="#FFFFFF" /> : <Icono n="alert" size={18} color="#FFFFFF" />}
            </View>
          ) : null}
        </View>
        <View style={{ flexShrink: 1 }}>
          <Text numberOfLines={1} style={[F.nota, { color: t.t1, fontWeight: "500" }]}>
            {nombreCorto(a.nombre, 20)}
          </Text>
          <Text numberOfLines={1} style={[F.hora, { color: a.st === "error" ? t.hot : t.t2 }]}>
            {linea}
            {reintentable ? <Text style={{ color: t.acc, fontWeight: "600" }}>{` · ${TEXTO_ADJUNTOS.reintentar}`}</Text> : null}
          </Text>
        </View>
      </Pressable>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`Quitar ${a.nombre}`}
        onPress={() => adj.quitar(a.clave)}
        hitSlop={10}
        style={{ width: 28, height: 44, alignItems: "center", justifyContent: "center" }}
      >
        <View style={{ width: 20, height: 20, borderRadius: 10, backgroundColor: t.sep, alignItems: "center", justifyContent: "center" }}>
          <Icono n="close" size={12} trazo={2.2} color={t.t2} />
        </View>
      </Pressable>
    </View>
  );
}

/** Las fichas de lo que sube y, si algo no se pudo elegir, por qué. */
export function FilaAdjuntos({ adj }: { adj: Adjuntos }) {
  const t = useTema();
  if (!adj.lista.length && !adj.aviso) return null;
  return (
    <View style={{ paddingTop: 8, gap: 6 }}>
      {adj.lista.length ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} keyboardShouldPersistTaps="always" contentContainerStyle={{ paddingHorizontal: 8, gap: 6 }}>
          {adj.lista.map((a) => (
            <ChipAdjunto key={a.clave} a={a} adj={adj} />
          ))}
        </ScrollView>
      ) : null}
      {adj.aviso ? (
        <Text accessibilityLiveRegion="polite" style={[F.nota, { color: t.t2, paddingHorizontal: 14 }]}>
          {adj.aviso}
        </Text>
      ) : null}
    </View>
  );
}

/* ---------- en el hilo ---------- */

/**
 * Lo adjunto de un mensaje, encima de su burbuja. Imagen elegida en este iPhone: miniatura.
 * Del historial, ficha: el enlace aún no sirve los ficheros (no hay `GET` de adjuntos).
 */
export function AdjuntosMensaje({ adj, yo }: { adj: AdjuntoMensaje[]; yo: boolean }) {
  const t = useTema();
  const imagenes = adj.filter((a) => a.uri && claseDeAdjunto(a.tipo, a.nombre) === "imagen");
  const fichas = adj.filter((a) => !imagenes.includes(a));
  const lado = yo ? ("flex-end" as const) : ("flex-start" as const);
  return (
    <View style={{ alignItems: lado, gap: 4, marginBottom: 4 }}>
      {imagenes.length ? (
        <View style={{ flexDirection: "row", flexWrap: "wrap", justifyContent: lado, gap: 4, maxWidth: "78%" }}>
          {imagenes.map((a) => (
            <View key={a.id} accessible accessibilityRole="image" accessibilityLabel={`Imagen ${a.nombre}`}>
              <Miniatura uri={a.uri} clase="imagen" size={imagenes.length === 1 ? 180 : 116} radio={18} />
            </View>
          ))}
        </View>
      ) : null}
      {fichas.map((a) => (
        <View
          key={a.id}
          accessible
          accessibilityLabel={`${a.nombre}. ${lineaFicha(a)}`}
          style={{ flexDirection: "row", alignItems: "center", gap: 10, maxWidth: "78%", minWidth: 180, paddingVertical: 8, paddingLeft: 8, paddingRight: 14, borderRadius: 18, borderCurve: "continuous", backgroundColor: t.bs }}
        >
          <Miniatura clase={claseDeAdjunto(a.tipo, a.nombre)} size={36} radio={R.baldosa} />
          <View style={{ flexShrink: 1 }}>
            <Text numberOfLines={1} ellipsizeMode="middle" style={[F.p14, { color: t.t1, fontWeight: "500" }]}>
              {a.nombre}
            </Text>
            <Text numberOfLines={1} style={[F.hora, { color: t.t2 }]}>
              {lineaFicha(a)}
            </Text>
          </View>
        </View>
      ))}
    </View>
  );
}
