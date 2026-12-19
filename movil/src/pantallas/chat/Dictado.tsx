import { telefono } from "../../api/telefono";
/**
 * El micro del chat (modo real): graba m4a/AAC con `expo-audio`, lo sube a tu ordenador
 * (`POST /api/transcribir`, Cohere Nano) y deja el texto en el compositor para revisarlo.
 * Los estados viven en `estado/dictado` (puros, con tests); aquí solo el micro y la UI.
 */
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { ActivityIndicator, Pressable, Text, View } from "react-native";
import {
  getRecordingPermissionsAsync,
  RecordingPresets,
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
  useAudioRecorder,
  useAudioRecorderState,
} from "expo-audio";

import type { Cliente } from "../../api/cliente";
import { Servidor, SinRed } from "../../api/errores";
import { MINIMO_MS, mensajeDeFallo, nivelDeMetering, onda, reducirDictado, reposo, TEXTO, tiempoGrabado, TOPE_GRABACION_MS, type PermisoMicro } from "../../estado/dictado";
import { useTema } from "../../tema/apariencia";
import { alSoltar, Boton, F } from "../../ui/base";
import { CAMPO } from "../../ui/compositor";
import { Icono } from "../../ui/Icono";

const BARRAS = 28;
const GRABACION = { ...RecordingPresets.HIGH_QUALITY, isMeteringEnabled: true };

function permisoDe(p: { granted: boolean; status: string }): PermisoMicro {
  return p.granted ? "concedido" : p.status === "undetermined" ? "sin_preguntar" : "denegado";
}

export function useDictado(cliente: Cliente | null, alTexto: (texto: string) => void) {
  const [estado, dispatch] = useReducer(reducirDictado, reposo);
  const grabadora = useAudioRecorder(GRABACION);
  const vivo = useAudioRecorderState(grabadora, 80);
  const [niveles, setNiveles] = useState<number[]>([]);
  const fase = useRef(estado.fase);
  fase.current = estado.fase;

  useEffect(() => {
    if (estado.fase === "grabando" && vivo.isRecording) setNiveles((n) => [...n.slice(-(BARRAS - 1)), nivelDeMetering(vivo.metering)]);
  }, [estado.fase, vivo.isRecording, vivo.metering, vivo.durationMillis]);

  const empezar = useCallback(async () => {
    try {
      setNiveles([]);
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
      await grabadora.prepareToRecordAsync();
      grabadora.record();
      alSoltar("firme");
    } catch {
      dispatch({ tipo: "fallo", mensaje: "No he podido abrir el micro" });
    }
  }, [grabadora]);

  const soltarMicro = useCallback(async () => {
    try {
      if (grabadora.isRecording) await grabadora.stop();
    } catch {
      /* ya estaba parado */
    }
    await setAudioModeAsync({ allowsRecording: false }).catch(() => {});
  }, [grabadora]);

  const micro = useCallback(async () => {
    if (fase.current === "grabando" || fase.current === "transcribiendo") return;
    const permiso = permisoDe(await getRecordingPermissionsAsync());
    dispatch({ tipo: "micro", permiso, ahora: Date.now() });
    if (permiso === "concedido") await empezar();
  }, [empezar]);

  const aceptar = useCallback(async () => {
    const r = await requestRecordingPermissionsAsync();
    dispatch({ tipo: "permiso", concedido: r.granted, ahora: Date.now() });
    if (r.granted) await empezar();
  }, [empezar]);

  const cancelar = useCallback(async () => {
    dispatch({ tipo: "cancelar" });
    await soltarMicro();
  }, [soltarMicro]);

  const enviar = useCallback(async () => {
    if (fase.current !== "grabando") return;
    const ms = grabadora.currentTime * 1000;
    dispatch({ tipo: "parar", ahora: Date.now() });
    await soltarMicro();
    const uri = grabadora.uri;
    if (ms < MINIMO_MS || !uri) return;
    if (!cliente) {
      dispatch({ tipo: "fallo", mensaje: TEXTO.sinRed });
      return;
    }
    try {
      const audio = await (await fetch(uri)).blob();
      const r = await cliente.transcribir(audio, "audio/m4a");
      alTexto(r.texto);
      dispatch({ tipo: "transcrito" });
    } catch (e) {
      if (telefono && (e instanceof SinRed || (e instanceof Servidor && e.estado >= 500))) {
        const local = await telefono.dictar(uri).catch(() => null);
        if (local?.trim()) {
          alTexto(local);
          dispatch({ tipo: "transcrito" });
          return;
        }
      }
      dispatch({ tipo: "fallo", mensaje: mensajeDeFallo(e instanceof Servidor ? e.estado : e instanceof SinRed ? 0 : 503) });
    }
  }, [cliente, alTexto, grabadora, soltarMicro]);

  /* a los 5 minutos se manda solo: el enlace no acepta más */
  useEffect(() => {
    if (estado.fase === "grabando" && vivo.durationMillis >= TOPE_GRABACION_MS) void enviar();
  }, [estado.fase, vivo.durationMillis, enviar]);

  /* el error se va solo */
  useEffect(() => {
    if (estado.fase !== "error") return;
    const t = setTimeout(() => dispatch({ tipo: "cerrar" }), 4000);
    return () => clearTimeout(t);
  }, [estado]);

  return {
    estado,
    ms: vivo.durationMillis,
    niveles,
    micro,
    aceptar,
    cancelar,
    enviar,
    cerrar: () => dispatch({ tipo: "cerrar" }),
  };
}

export type Dictado = ReturnType<typeof useDictado>;

/** Lo que sustituye al campo de texto mientras se graba: cancelar, onda y tiempo, enviar. */
export function BarraGrabacion({ d }: { d: Dictado }) {
  const t = useTema();
  return (
    <View style={{ flex: 1, flexDirection: "row", alignItems: "center", height: CAMPO.min, gap: 8 }}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Cancelar el dictado"
        onPress={() => void d.cancelar()}
        hitSlop={4}
        style={{ width: 36, height: 36, alignItems: "center", justifyContent: "center" }}
      >
        <Icono n="close" size={20} color={t.t2} />
      </Pressable>
      <View accessibilityLabel="Nivel del micro" style={{ flex: 1, height: 24, flexDirection: "row", alignItems: "center", gap: 2 }}>
        {onda(d.niveles, BARRAS).map((n, i) => (
          <View key={i} style={{ flex: 1, height: Math.max(2, Math.round(n * 24)), borderRadius: 1, backgroundColor: t.t2 }} />
        ))}
      </View>
      <Text accessibilityLabel={`Grabando, ${tiempoGrabado(d.ms)}`} style={[F.nota, { color: t.t2, fontVariant: ["tabular-nums"], minWidth: 34 }]}>
        {tiempoGrabado(d.ms)}
      </Text>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Transcribir"
        onPress={() => {
          alSoltar("enviar");
          void d.enviar();
        }}
        hitSlop={4}
        style={{ width: 36, height: 36, alignItems: "center", justifyContent: "center" }}
      >
        <View style={{ width: 30, height: 30, borderRadius: 15, backgroundColor: t.btn1, alignItems: "center", justifyContent: "center" }}>
          <Icono n="up" size={18} trazo={2} color={t.btn1T} />
        </View>
      </Pressable>
    </View>
  );
}

/** Encima del compositor: la explicación antes del permiso, «Transcribiendo…» o el error. */
export function LineaDictado({ d }: { d: Dictado }) {
  const t = useTema();
  const e = d.estado;
  if (e.fase === "explicar")
    return (
      <View style={{ paddingHorizontal: 12, paddingTop: 10, gap: 8 }}>
        <Text style={[F.nota, { color: t.t2 }]}>{TEXTO.explicar}</Text>
        <View style={{ flexDirection: "row", gap: 8, justifyContent: "flex-end" }}>
          <Boton compacto onPress={() => void d.cancelar()}>
            Ahora no
          </Boton>
          <Boton compacto tipo="pri" onPress={() => void d.aceptar()}>
            Seguir
          </Boton>
        </View>
      </View>
    );
  if (e.fase === "transcribiendo")
    return (
      <View accessibilityLiveRegion="polite" style={{ flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 14, paddingTop: 10 }}>
        <ActivityIndicator size="small" color={t.t2} />
        <Text style={[F.nota, { color: t.t2 }]}>{TEXTO.transcribiendo}</Text>
      </View>
    );
  if (e.fase === "error")
    return (
      <Pressable
        accessibilityRole="button"
        accessibilityLiveRegion="polite"
        accessibilityLabel={`${e.mensaje}. Cerrar`}
        onPress={d.cerrar}
        style={{ flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 14, paddingTop: 10 }}
      >
        <Icono n="micoff" size={16} color={t.t2} />
        <Text style={[F.nota, { color: t.t2, flex: 1 }]}>{e.mensaje}</Text>
      </Pressable>
    );
  return null;
}
