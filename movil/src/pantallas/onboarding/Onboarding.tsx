/**
 * Onboarding v2 (docs/lasecre/onboarding-v2.md): elegir el modelo, conectar las herramientas y al
 * chat. Qué pantalla toca lo dice el servidor, así que retoma donde se quedó.
 */
import { StackActions, useNavigation } from "@react-navigation/native";
import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, View } from "react-native";

import type { EscenaOnboarding } from "../../datos/onboardingDemo";
import { A_MANO, pantallaDe, SIN_RED, textoGuardando } from "../../estado/onboarding";
import { useAccionesPestana } from "../../estado/pestana";
import { TemaLocal, useTema, useTemaPantalla } from "../../tema/apariencia";
import { Boton, Tarjeta } from "../../ui/base";
import { abrirTailscale } from "../../ui/tailscale";
import { Cerebro } from "./Cerebro";
import { Herramientas } from "./Herramientas";
import { HojaClave } from "./HojaClave";
import { HojaCodigo } from "./HojaCodigo";
import { Linea, Pagina } from "./piezas";
import { useOnboarding, type EstadoOnboarding } from "./useOnboarding";

export function OnboardingPantalla({ escena }: { escena?: EscenaOnboarding }) {
  return (
    <TemaLocal tema={useTemaPantalla("configuracion")}>
      <Pasos escena={escena} />
    </TemaLocal>
  );
}

function Pasos({ escena }: { escena?: EscenaOnboarding }) {
  const nav = useNavigation();
  const { setPestana, setCajon } = useAccionesPestana();
  const alChat = useCallback(() => {
    setPestana("chat");
    setCajon(false);
    if (nav.canGoBack()) nav.dispatch(StackActions.popToTop());
  }, [nav, setPestana, setCajon]);
  const e = useOnboarding(escena, alChat);
  /** ha vuelto a mirar el modelo con uno ya puesto */
  const [atras, setAtras] = useState(false);
  // ha elegido otro (ChatGPT, a la espera del código): cuando se encienda, se pasa solo
  const paso = e.datos?.paso;
  useEffect(() => {
    if (paso === "cerebro") setAtras(false);
  }, [paso]);
  const alCerrar = e.demo ? () => nav.goBack() : undefined;

  if (!e.datos) return <SinDatos e={e} alCerrar={alCerrar} />;

  const o = e.datos;
  const aviso = e.fallo ? (
    <Tarjeta style={{ marginBottom: 12, gap: 12 }}>
      <Linea tipo="error">{e.fallo}</Linea>
      <BotonesRed e={e} />
    </Tarjeta>
  ) : null;
  return (
    <>
      {pantallaDe(o, atras) === "cerebro" ? (
        <Cerebro
          o={o}
          ocupada={e.ocupada}
          fallos={e.fallos}
          aviso={aviso}
          alElegir={e.elegir}
          alSeguir={o.paso === "cerebro" ? undefined : () => setAtras(false)}
          alCerrar={alCerrar}
        />
      ) : (
        <Herramientas
          o={o}
          ocupada={e.ocupada}
          fallos={e.fallos}
          aviso={aviso}
          acabando={e.acabando}
          alConectar={(id) => void e.conectar(id)}
          alAMano={(h) => e.ponerHoja({ tipo: "aMano", id: h.id, nombre: h.nombre })}
          alEmpezar={() => void e.empezar()}
          alReintentar={() => void e.refrescar()}
          alVolver={() => setAtras(true)}
          alCerrar={alCerrar}
        />
      )}
      <Hojas e={e} alElegido={() => setAtras(false)} />
    </>
  );
}

function BotonesRed({ e }: { e: EstadoOnboarding }) {
  const [mirando, setMirando] = useState(false);
  return (
    <View style={{ gap: 10 }}>
      {e.fallo === SIN_RED ? (
        <View style={{ flexDirection: "row" }}>
          <Boton tipo="pri" onPress={abrirTailscale}>
            Abrir Tailscale
          </Boton>
        </View>
      ) : null}
      <View style={{ flexDirection: "row" }}>
        <Boton
          icono="retry"
          disabled={mirando}
          onPress={() => {
            setMirando(true);
            void e.refrescar().finally(() => setMirando(false));
          }}
        >
          {mirando ? "Probando…" : "Reintentar"}
        </Boton>
      </View>
    </View>
  );
}

function SinDatos({ e, alCerrar }: { e: EstadoOnboarding; alCerrar?: () => void }) {
  const t = useTema();
  if (e.fallo) return <Pagina gesto="sinConexion" titulo={e.fallo === SIN_RED ? "Se ha cortado" : "Algo no encaja"} texto={e.fallo} alCerrar={alCerrar} pie={<BotonesRed e={e} />} />;
  return (
    <Pagina gesto="buscando" titulo="Un momento" texto="Miro qué hay en tu servidor." alCerrar={alCerrar}>
      <ActivityIndicator color={t.t2} />
    </Pagina>
  );
}

const NOTA_CLAVE = "Se guarda en tu servidor. Este iPhone no se la queda.";
const comprobando = () => "Compruebo la clave…";

function Hojas({ e, alElegido }: { e: EstadoOnboarding; alElegido: () => void }) {
  const { hoja: h } = e;
  if (!h) return null;
  const cerrar = () => e.ponerHoja(null);
  if (h.tipo === "codigo")
    return (
      <HojaCodigo
        nombre={h.nombre}
        codigo={h.codigo}
        estado={e.estadoCodigo}
        alAbrir={() => void e.abrirCodigo(h)}
        alPedirOtro={() => {
          cerrar();
          const op = h.de.que === "cerebro" ? e.datos?.cerebro.opciones.find((x) => x.id === h.de.id) : undefined;
          if (op) e.elegir(op);
          else void e.conectar(h.de.id);
        }}
        alCerrar={cerrar}
      />
    );
  if (h.tipo === "composio")
    return (
      <HojaClave
        titulo="Antes, tu clave de Composio"
        texto="Composio guarda el permiso de tus cuentas, en una cuenta que es tuya. Se hace una sola vez."
        pasos={["Abre Composio y entra o crea tu cuenta.", "Pulsa «Create API Key», marca «Write All» y créala.", "Cópiala y pégala aquí."]}
        web={{ texto: "Abrir Composio", url: h.url }}
        campo="Clave de Composio"
        ejemplo="Tu API key"
        oculto
        nota={NOTA_CLAVE}
        progreso={comprobando}
        alGuardar={(v) => e.guardar(h, v)}
        alCerrar={cerrar}
      />
    );
  if (h.tipo === "aMano")
    return (
      <HojaClave
        titulo={`La clave de ${h.nombre}`}
        texto={`Sirve si la página de ${h.nombre} no sabe volver a la app.`}
        pasos={[`Abre ${h.nombre} y entra con tu cuenta.`, "Copia la clave del servicio móvil.", "Vuelve aquí y pégala."]}
        web={{ texto: `Abrir ${h.nombre}`, url: A_MANO[h.id] ?? "" }}
        campo={`Clave de ${h.nombre}`}
        ejemplo="Tu clave"
        oculto
        nota={NOTA_CLAVE}
        progreso={comprobando}
        alGuardar={(v) => e.guardar(h, v)}
        alCerrar={cerrar}
      />
    );
  const { opcion } = h;
  const guardar = async (v: string) => {
    const fallo = await e.guardar(h, v);
    if (!fallo) alElegido();
    return fallo;
  };
  if (opcion.tipo === "url")
    return (
      <HojaClave
        titulo={opcion.nombre}
        texto="Escribe la dirección del modelo, vista desde tu servidor."
        campo="Dirección del modelo"
        ejemplo="http://127.0.0.1:11434/v1"
        oculto={false}
        nota="La del ejemplo es la de Ollama. LM Studio usa el puerto 1234 y vLLM, el 8000."
        progreso={textoGuardando}
        alGuardar={guardar}
        alCerrar={cerrar}
      />
    );
  return (
    <HojaClave
      titulo={`Tu API key de ${opcion.nombre}`}
      web={opcion.donde ? { texto: "Consigue tu clave", url: opcion.donde } : undefined}
      campo={`API key de ${opcion.nombre}`}
      ejemplo="Pega tu API key"
      oculto
      nota={NOTA_CLAVE}
      progreso={textoGuardando}
      alGuardar={guardar}
      alCerrar={cerrar}
    />
  );
}
