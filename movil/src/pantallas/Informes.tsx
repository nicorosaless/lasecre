/**
 * «Informar de un fallo» (contratos-app §7): los borradores de issue que prepara tu ordenador cuando
 * algo falla (también con cada «Esto falló» del chat). Van sin datos personales. «Abrir en GitHub»
 * abre `issues/new` ya relleno para mandarlo con tu cuenta; «Publicar con mi cuenta» lo hace tu
 * ordenador con `gh`, después de pedirte el sí con el texto exacto. Sin repo, solo se puede copiar.
 */
import * as Clipboard from "expo-clipboard";
import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Alert, Linking, Text, View } from "react-native";

import { Servidor } from "../api/errores";
import { VERSION_ORDENADOR_DEMO } from "../datos/versionDemo";
import { leerInformes, sePuedePublicar, urlAbrirEnGithub, type BorradorIssue, type Informes } from "../estado/informes";
import { useModo } from "../estado/modo";
import { textoDeError, useClienteReal } from "../estado/real";
import { useTema } from "../tema/apariencia";
import { Boton, F, Tarjeta, Titulo, Vacio } from "../ui/base";
import { PaginaEmpujada } from "./comun";

const DEMO: Informes = {
  repo: "lasecre/lasecre",
  gh: false,
  tecnico: true,
  borradores: [
    {
      id: "demo00000001",
      titulo: "[auto] Algo que falla, según quien la usa: «Esto falló» en una respuesta del chat",
      cuerpo: "**Qué ha pasado:** Algo que falla, según quien la usa. «Esto falló» en una respuesta del chat\n\n- Versión: `" + VERSION_ORDENADOR_DEMO.actual + "`\n\n**Lo que cuenta quien la usa:**\n\n> la bandeja sale vacía",
      version: VERSION_ORDENADOR_DEMO.actual,
      creado: new Date().toISOString(),
      estado: "borrador",
      repo: "lasecre/lasecre",
      url: "",
      comentar_en: null,
      abrir_en_github: null,
    },
  ],
};

type Estado = { datos: Informes | null; cargando: boolean; error: string | null; existe: boolean };

function useInformes(demo: boolean) {
  const cliente = useClienteReal();
  const [e, setE] = useState<Estado>(() => (demo ? { datos: DEMO, cargando: false, error: null, existe: true } : { datos: null, cargando: true, error: null, existe: true }));
  const recargar = useCallback(async () => {
    if (demo || !cliente) return;
    setE((p) => ({ ...p, cargando: true, error: null }));
    try {
      setE({ datos: leerInformes(await cliente.informes()), cargando: false, error: null, existe: true });
    } catch (err) {
      if (err instanceof Servidor && err.estado === 404) setE({ datos: null, cargando: false, error: null, existe: false });
      else setE((p) => ({ ...p, cargando: false, error: textoDeError(err) }));
    }
  }, [demo, cliente]);
  useEffect(() => {
    void recargar();
  }, [recargar]);
  return { ...e, recargar, cliente };
}

function TarjetaInforme({ b, informes, demo, alCambiar }: { b: BorradorIssue; informes: Informes; demo: boolean; alCambiar: () => void }) {
  const t = useTema();
  const cliente = useClienteReal();
  const [entero, setEntero] = useState(false);
  const [trabajando, setTrabajando] = useState(false);
  const [nota, setNota] = useState<string | null>(null);
  const url = urlAbrirEnGithub(b);
  const publicar = sePuedePublicar(informes, b);

  const copiar = () =>
    Clipboard.setStringAsync(`${b.titulo}\n\n${b.cuerpo}`)
      .then(() => setNota("Copiado. Pégalo en un issue nuevo de GitHub."))
      .catch(() => setNota("No he podido copiarlo."));
  const abrir = () => {
    if (url) void Linking.openURL(url).catch(() => setNota("No he podido abrir GitHub."));
  };
  const pedirPublicar = async () => {
    if (demo || !cliente) return;
    setTrabajando(true);
    setNota(null);
    try {
      const r = await cliente.publicarInforme(b.id);
      setNota(r.detalle ?? "Te pido el sí en el iPhone antes de publicarlo.");
      alCambiar();
    } catch (err) {
      setNota(textoDeError(err));
    } finally {
      setTrabajando(false);
    }
  };
  const descartar = () =>
    Alert.alert("¿Descartar este informe?", "No se manda a GitHub y deja de salir aquí.", [
      { text: "Cancelar", style: "cancel" },
      {
        text: "Descartar",
        style: "destructive",
        onPress: () => {
          if (demo || !cliente) return;
          cliente.descartarInforme(b.id).then(alCambiar).catch((err) => setNota(textoDeError(err)));
        },
      },
    ]);

  return (
    <Tarjeta style={{ padding: 16, gap: 8 }}>
      <Text accessibilityRole="header" style={[F.cuerpoM, { color: t.t1 }]}>
        {b.titulo}
      </Text>
      <Text style={[F.nota, { color: t.t2 }]}>
        {b.estado === "esperando" ? "Esperando tu sí en el iPhone" : b.estado === "publicado" ? "Publicado" : b.comentar_en ? `Ya hay un issue igual (#${b.comentar_en}): se añade como comentario` : `Versión ${b.version || "?"}`}
      </Text>
      <Text selectable numberOfLines={entero ? undefined : 6} style={[F.p14, { color: t.t2 }]} onPress={() => setEntero((v) => !v)}>
        {b.cuerpo}
      </Text>
      {nota ? <Text style={[F.p14, { color: t.t1 }]}>{nota}</Text> : null}
      {b.estado === "publicado" && b.url ? (
        <Boton pequeno tipo="sec" icono="github" onPress={() => void Linking.openURL(b.url).catch(() => {})}>
          Ver en GitHub
        </Boton>
      ) : (
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 4 }}>
          {url ? (
            <Boton pequeno tipo={publicar ? "sec" : "pri"} icono="github" onPress={abrir}>
              Abrir en GitHub
            </Boton>
          ) : (
            <Boton pequeno tipo="pri" onPress={() => void copiar()}>
              Copiar el informe
            </Boton>
          )}
          {publicar ? (
            <Boton pequeno tipo="pri" disabled={trabajando} onPress={() => void pedirPublicar()}>
              {trabajando ? "Pidiendo…" : "Publicar con mi cuenta"}
            </Boton>
          ) : null}
          {b.estado === "borrador" ? (
            <Boton pequeno tipo="llano" onPress={descartar}>
              Descartar
            </Boton>
          ) : null}
        </View>
      )}
    </Tarjeta>
  );
}

export function InformesPantalla() {
  const t = useTema();
  const { demo } = useModo();
  const i = useInformes(demo);

  let cuerpo;
  if (!i.existe)
    cuerpo = <Vacio ilus="portatil" titulo="Tu ordenador aún no prepara informes" texto="Es de una versión anterior. Cuando se actualice, aquí verás los informes de fallos para GitHub." />;
  else if (!i.datos)
    cuerpo = i.cargando ? <ActivityIndicator color={t.t2} style={{ marginTop: 24 }} /> : <Vacio ilus="desconectado" titulo="No he podido verlos" texto={i.error ?? "Vuelve a intentarlo en un momento."} />;
  else if (!i.datos.borradores.length)
    cuerpo = <Vacio ilus="al-dia" titulo="No hay nada que informar" texto="Cuando marques «Esto falló» en una respuesta, o algo falle en tu ordenador, te preparo aquí el informe para GitHub, sin datos personales." />;
  else
    cuerpo = (
      <View style={{ gap: 10 }}>
        <Text style={[F.p14, { color: t.t2, marginHorizontal: 4 }]}>
          {i.datos.repo ? "Van sin datos personales. Léelo antes de mandarlo: lo publicas tú, con tu cuenta." : "Aún no hay un repositorio público al que mandarlos: puedes copiar el texto."}
        </Text>
        {i.datos.borradores.map((b) => (
          <TarjetaInforme key={b.id} b={b} informes={i.datos!} demo={demo} alCambiar={() => void i.recargar()} />
        ))}
      </View>
    );

  return (
    <PaginaEmpujada>
      <Titulo>Informar de un fallo</Titulo>
      {cuerpo}
    </PaginaEmpujada>
  );
}
