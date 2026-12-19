/**
 * El ordenador de la demo para el onboarding: publica los nodos del núcleo y los de un módulo
 * inventado («Campus virtual»), como haría `GET /api/onboarding` con un módulo instalado. Es la
 * demo la que decide qué recomienda según el perfil, igual que el ordenador de verdad.
 */
import { nodosIniciales, type Nodo, type NodoId, type Perfil } from "../estado/onboarding";

/** Lo que pone cada nodo al encenderse en la demo. */
export const DETALLE_DEMO: Record<NodoId, string> = {
  ordenador: "Emparejado",
  modelo: "ChatGPT",
  correo: "Gmail",
  calendario: "Google Calendar",
  github: "Conectado",
  campus: "Entregas y notas",
};

const CAMPUS: Nodo = {
  id: "campus",
  nombre: "Campus virtual",
  modulo: "campus",
  icono: "uni",
  estado: "apagado",
  requerido: false,
  conectar: { tipo: "web" },
  espera: "Esperando a que entres en el campus virtual…",
  ficha: {
    resumen: "Leo tus asignaturas y tus entregas para avisarte antes de cada plazo.",
    lee: "Asignaturas, entregas y notas del campus de tu centro.",
    pie: "Te abro el acceso del campus. Cuando entres, la pieza se enciende sola.",
  },
};

/** Los nodos que publica el ordenador de la demo; el del campus, recomendado si estudias. */
export function nodosDemo(p: Perfil = {}): Nodo[] {
  const estudia = p.dedicacion === "estudio" || p.dedicacion === "las_dos";
  const [ordenador, modelo, correo, calendario, github] = nodosIniciales();
  return [ordenador!, modelo!, correo!, calendario!, { ...CAMPUS, recomendado: estudia }, github!];
}
