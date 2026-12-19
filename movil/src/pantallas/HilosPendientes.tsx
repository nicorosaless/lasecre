import { useCallback, useEffect, useState } from "react";
import { Alert, AppState, Linking, Text, TextInput, View } from "react-native";
import type { HiloPendiente } from "../api/cliente";
import { useClienteReal } from "../estado/real";
import { useTema } from "../tema/apariencia";
import { Boton, F, Lista, SeccionH } from "../ui/base";

function Hilo({ hilo, actualizar }: { hilo: HiloPendiente; actualizar: () => void }) {
  const cliente = useClienteReal();
  const t = useTema();
  const [respuestas, escribir] = useState<Record<string, string | number>>({});
  const [enviando, enviar] = useState(false);
  const completo = hilo.preguntas.every(p => {
    const v = respuestas[p.id];
    return typeof v === "number" || !!v?.trim();
  });
  async function responder() {
    if (!cliente || !completo || enviando) return;
    enviar(true);
    try {
      await cliente.responderHilo(hilo.id, hilo.peticion, respuestas);
      actualizar();
    } catch (e) {
      Alert.alert("Respuesta sin confirmar", e instanceof Error ? e.message : "Comprueba el hilo en T3.");
      enviar(false);
    }
  }
  return <Lista><View style={{ padding: 16, gap: 12 }}>
    <Text style={[F.fila, { color: t.t1 }]}>{hilo.titulo}</Text>
    {hilo.estado === "aprobacion" ? <Text style={[F.apoyo, { color: t.t2 }]}>Este hilo necesita tu permiso en T3.</Text> : null}
    {hilo.preguntas.map(p => <View key={p.id} style={{ gap: 8 }}>
      <Text style={[F.cuerpo, { color: t.t1 }]}>{p.texto}</Text>
      {p.opciones.map((opcion, i) => <Boton key={i} tipo={respuestas[p.id] === i ? "pri" : "sec"}
        onPress={() => escribir(r => ({ ...r, [p.id]: i }))}>{opcion}</Boton>)}
      <TextInput multiline maxLength={2000} placeholder="Tu respuesta" placeholderTextColor={t.t3}
        style={[F.cuerpo, { color: t.t1, backgroundColor: t.bg, borderRadius: 12, padding: 12 }]}
        value={typeof respuestas[p.id] === "string" ? String(respuestas[p.id]) : ""}
        onChangeText={v => escribir(r => ({ ...r, [p.id]: v }))} />
    </View>)}
    {hilo.preguntas.length > 0 ? <Boton tipo="pri" disabled={!completo || enviando} onPress={responder}>
      {enviando ? "Enviando…" : "Enviar respuesta"}
    </Boton> : null}
    {/^(https:\/\/|t3-thread:\/\/)/.test(hilo.enlace) ? <Boton onPress={() =>
      Linking.openURL(hilo.enlace).catch(() => Alert.alert("No se pudo abrir T3"))}>Abrir en T3</Boton> : null}
  </View></Lista>;
}

export function HilosPendientes() {
  const cliente = useClienteReal();
  const t = useTema();
  const [hilos, mostrar] = useState<HiloPendiente[]>();
  const [error, fallo] = useState(false);
  const actualizar = useCallback(() => {
    cliente?.actividad().then(r => { mostrar(r.hilos); fallo(false); }).catch(() => fallo(true));
  }, [cliente]);
  useEffect(() => {
    actualizar();
    const sub = AppState.addEventListener("change", estado => { if (estado === "active") actualizar(); });
    return () => sub.remove();
  }, [actualizar]);
  return <>
    <SeccionH>Hilos de T3</SeccionH>
    {error || !hilos?.length ? <Text style={[F.apoyo, { color: t.t2 }]}>
      {error ? "No se pudieron consultar los hilos." : hilos ? "No tienes preguntas pendientes." : "Consultando…"}
    </Text> : null}
    {hilos?.map(h => <Hilo hilo={h} key={h.id + h.peticion} actualizar={actualizar} />)}
    <Boton tipo="llano" onPress={actualizar}>Actualizar</Boton>
  </>;
}
