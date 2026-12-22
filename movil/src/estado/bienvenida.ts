import type { NombreIcono } from "../ui/Icono";

/** Lo que cuenta la app antes de emparejar y en Configuración › Cómo funciona la secre. Puro. */

/** El del README público («A mano» de `INSTALL.md`); un test comprueba que sigue siendo el mismo. */
export const COMANDO_INSTALAR = "curl -fsSL https://raw.githubusercontent.com/nicorosaless/lasecre/main/scripts/instalar.sh | bash";

/** Saca otro QR y otro código en el servidor (`lasecre/setup.py`). */
export const COMANDO_EMPAREJAR = "secre setup emparejar";

export const COMO_FUNCIONA: { icono: NombreIcono; titulo: string; texto: string }[] = [
  { icono: "srv", titulo: "Vivo en tu servidor", texto: "Este iPhone solo me habla. Tus claves y tus datos se quedan allí." },
  { icono: "chat", titulo: "Me escribes como a una persona", texto: "Arriba del chat ves en qué estoy." },
  { icono: "shield", titulo: "Nada sale sin tu OK", texto: "Te pido aprobación y tienes 10 segundos para deshacer. Nunca entrego, borro ni pago por mi cuenta." },
  { icono: "bell", titulo: "Te aviso de lo que importa", texto: "En Bandeja y Plazos, cada fecha con su fuente." },
];
