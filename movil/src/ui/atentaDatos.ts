// Geometría y objetivos de movil/assets/marca-3/index.html. Las pistas se preparan
// al importar el módulo. El muestreo y la serialización también son worklets.
export type GestoAtenta =
  | "reposo" | "escuchando" | "pensando" | "conduce" | "buscando" | "esperando"
  | "hecho" | "noHaPodido" | "sinConexion" | "bienvenida" | "toque" | "arrastre";

export type ColorAtenta = "cuerpo" | "cara" | "acento";
type Acabado = { fill?: ColorAtenta; stroke?: ColorAtenta; strokeWidth?: number };
export type FiguraAtenta = Acabado & (
  | { tipo: "g"; canal?: string; hijos: readonly FiguraAtenta[] }
  | { tipo: "path"; canal?: string; d: string }
  | { tipo: "circle"; cx: number; cy: number; r: number }
  | { tipo: "rect"; canal?: string; x: number; y: number; width: number; height: number; rx: number }
  | { tipo: "ellipse"; canal: "lenseye"; cx: number; cy: number; rx: number; ry: number }
);

export const bodies = {
  base: [17,53, 15,36,26,19,42,17, 50,16,57,18,64,20, 79,23,87,30,87,44, 87,64,74,80,57,83, 37,87,20,73,17,53],
  breathe: [16,54, 14,35,26,16,42,14, 50,13,57,15,64,17, 80,20,89,29,89,43, 89,65,75,82,57,84, 36,87,19,75,16,54],
  listenA: [18,55, 16,37,23,24,39,22, 46,21,52,21,58,22, 73,23,78,32,78,46, 79,65,68,82,52,85, 35,90,20,76,18,55],
  listenB: [22,52, 18,34,25,15,39,12, 46,9,53,9,59,12, 73,16,77,31,76,45, 80,64,68,82,52,85, 35,90,22,75,22,52],
  thinkA: [14,61, 11,45,23,29,38,26, 46,25,55,25,63,29, 76,33,81,42,80,53, 79,69,67,81,52,83, 32,86,16,78,14,61],
  thinkB: [13,63, 12,48,25,36,41,31, 48,28,55,24,64,26, 77,27,83,35,83,48, 82,66,71,79,53,83, 34,87,15,81,13,63],
  workA: [21,52, 19,36,29,23,43,21, 50,19,56,19,63,22, 77,25,84,32,85,46, 86,64,75,78,59,81, 41,85,24,72,21,52],
  workB: [21,55, 21,41,32,27,47,25, 55,24,62,24,68,26, 80,28,87,35,87,48, 87,65,75,77,59,82, 40,87,23,73,21,55],
  searchA: [12,54, 12,35,24,22,39,21, 47,19,54,19,60,21, 73,24,79,32,80,46, 81,65,70,78,52,83, 34,89,15,78,12,54],
  searchB: [12,59, 9,46,24,29,41,24, 50,21,57,19,65,20, 80,20,84,31,82,46, 80,63,68,78,50,82, 33,87,15,77,12,59],
  askA: [16,56, 14,39,21,23,36,20, 44,18,52,18,59,20, 75,24,81,32,81,44, 82,62,71,77,54,81, 35,86,19,76,16,56],
  askB: [14,51, 12,34,21,19,37,16, 44,13,52,13,59,16, 74,21,80,30,80,43, 82,63,68,77,50,83, 33,88,16,75,14,51],
  squat: [13,67, 13,51,27,47,42,45, 50,44,58,44,67,45, 81,47,89,54,88,65, 87,78,74,84,55,86, 35,88,14,82,13,67],
  jump: [24,53, 22,33,33,14,45,12, 53,10,57,12,63,14, 74,18,78,30,78,44, 78,62,70,78,56,82, 41,87,27,75,24,53],
  joy: [18,56, 16,40,25,24,41,21, 48,18,54,20,62,22, 77,26,83,34,83,46, 84,64,73,78,56,83, 38,88,21,75,18,56],
  failA: [20,57, 19,37,34,23,46,24, 54,24,58,27,65,31, 76,37,80,46,78,58, 75,72,62,84,49,85, 32,85,20,76,20,57],
  failB: [12,67, 12,51,28,43,43,44, 51,43,59,46,67,49, 79,54,84,61,83,71, 81,82,67,87,50,87, 30,87,13,84,12,67],
  sleepA: [13,67, 11,49,27,36,43,36, 51,35,59,37,67,39, 81,43,90,52,90,64, 90,77,72,83,53,84, 31,85,14,82,13,67],
  sleepB: [9,70, 8,55,22,47,39,46, 50,43,57,46,66,48, 83,50,93,56,93,67, 94,78,73,85,53,85, 30,88,11,85,9,70],
  helloA: [21,59, 20,43,30,27,45,24, 53,22,60,24,68,25, 82,28,89,37,89,49, 89,66,76,81,59,84, 40,88,23,77,21,59],
  helloB: [25,57, 23,39,33,19,48,17, 57,15,63,17,70,21, 83,26,89,34,89,48, 89,67,78,81,61,84, 43,88,27,76,25,57],
  tapA: [16,60, 16,40,28,24,43,23, 51,21,59,23,67,25, 82,28,88,41,88,52, 88,68,75,82,57,85, 36,88,18,80,16,60],
  tapB: [10,65, 10,52,22,47,41,47, 51,46,56,47,66,46, 85,46,92,54,92,62, 92,75,77,84,57,86, 35,87,10,82,10,65],
  dragA: [16,58, 15,40,27,24,42,22, 50,21,57,22,64,23, 80,24,88,33,88,47, 88,65,72,81,56,83, 36,88,18,78,16,58],
  dragB: [10,63, 15,48,33,41,49,35, 57,31,65,23,73,22, 84,21,89,31,87,42, 84,56,66,74,52,81, 33,93,5,85,10,63]
};

// Dos ojos M Q M Q y una boca M Q Q. Un punto usa una cuadrática casi nula y extremo redondo.
export const faces = {
  base: [[35,51,40,45,45,50,57,47,63,40,69,46], [51,58,54,61,57,58,54,61,51,58],4.6,0],
  blink: [[35,51,40,50,45,51,57,48,63,47,69,48], [51,58,54,61,57,58,54,61,51,58],4.6,0],
  listenA: [[34,49,34,49,35,49,53,47,53,47,54,47], [41,58,45,53,49,58,45,64,41,58],6.1,1],
  listenB: [[34,45,34,45,35,45,53,43,53,43,54,43], [40,56,45,49,50,56,45,66,40,56],7,1],
  thinkA: [[39,51,39,51,40,51,59,44,59,44,60,44], [45,63,49,62,53,62,49,62,45,63],6.6,1],
  thinkB: [[42,51,42,51,43,51,63,42,63,42,64,42], [47,64,50,61,53,61,50,61,47,64],6,1],
  workA: [[36,44,40,47,44,44,55,44,59,47,63,44], [46,53,50,54,54,53,50,54,46,53],4.5,1],
  workB: [[41,48,45,51,49,48,61,47,65,50,69,47], [52,56,56,57,60,56,56,57,52,56],4.3,1],
  searchA: [[36,51,36,51,37,51,52,48,52,48,53,48], [42,60,47,64,52,58,47,64,42,60],5.4,1],
  searchB: [[39,52,39,52,40,52,55,46,55,46,56,46], [44,61,48,65,53,59,48,65,44,61],6.1,1],
  askA: [[33,45,33,45,34,45,52,44,52,44,53,44], [39,54,43,58,48,53,43,58,39,54],7,1],
  askB: [[32,40,32,40,33,40,51,38,51,38,52,38], [38,48,43,54,48,47,43,54,38,48],8,1],
  squat: [[32,63,39,66,46,62,56,62,63,64,70,61], [47,71,52,75,58,71,52,75,47,71],4.6,1],
  jump: [[35,47,41,35,47,46,56,45,62,32,68,43], [44,54,51,59,60,52,54,73,44,54],4.8,1],
  joy: [[32,51,39,42,46,50,56,47,63,38,70,46], [43,58,51,65,61,56,54,71,43,58],4.8,1],
  failA: [[30,48,35,52,40,48,49,48,54,52,59,49], [40,62,46,56,52,63,46,56,40,62],4.6,1],
  failB: [[27,62,32,57,39,57,47,58,53,62,57,64], [34,74,42,66,50,73,42,66,34,74],4.8,1],
  sleepA: [[28,60,34,68,40,61,50,61,57,68,63,60], [42,70,45,65,48,70,45,75,42,70],4.7,1],
  sleepB: [[27,65,33,72,39,65,50,65,56,72,62,65], [40,74,44,70,48,74,44,79,40,74],4.7,1],
  helloA: [[40,54,45,48,50,53,61,49,66,43,71,48], [52,62,57,68,64,60,57,68,52,62],4.6,1],
  helloB: [[42,49,47,49,48,49,64,44,64,44,65,44], [51,57,57,61,65,54,60,70,51,57],5.6,1],
  tapA: [[36,51,36,51,37,51,57,49,57,49,58,49], [46,60,51,52,56,60,51,69,46,60],6,1],
  tapB: [[29,63,37,57,44,64,57,63,65,56,72,62], [44,68,51,61,58,68,51,81,44,68],4.8,1],
  dragA: [[34,53,34,53,35,53,55,48,55,48,56,48], [44,60,48,55,52,60,48,66,44,60],6,1],
  dragB: [[47,53,47,53,48,53,68,40,68,40,69,40], [55,56,61,46,65,53,62,63,55,56],7,1]
} satisfies Record<string, [number[], number[], number, number]>;

export const armPairs: Partial<Record<GestoAtenta, readonly (readonly [string, string])[]>> = {
  escuchando: [
    ['M64 60Q74 62 79 53Q82 50 80 46', 'M62 56Q74 58 79 49Q82 46 79 42'],
  ],
  pensando: [
    ['M19 66Q26 77 37 73Q43 70 45 68', 'M19 67Q28 78 39 73Q45 70 48 69'],
  ],
  conduce: [
    ['M79 53Q83 57 80 64Q78 69 70 69', 'M80 56Q85 63 78 67Q73 68 67 66'],
  ],
  buscando: [
    ['M53 69Q61 75 69 70Q74 66 77 65', 'M54 68Q60 76 72 71Q77 68 80 64'],
  ],
  esperando: [
    ['M48 66Q54 73 60 69Q63 67 64 64', 'M47 61Q52 72 59 66Q62 63 63 60'],
    ['M79 58Q88 58 89 65Q88 69 82 71', 'M78 52Q87 53 89 61Q89 66 83 68'],
  ],
  hecho: [
    ['M20 61Q14 61 12 52Q11 46 12 42', 'M30 56Q21 49 14 39Q11 34 12 27'],
    ['M81 57Q88 54 89 47Q91 41 90 38', 'M75 51Q84 46 89 35Q91 29 90 23'],
  ],
  sinConexion: [
    ['M30 75Q35 79 42 79Q45 79 48 78', 'M27 79Q35 82 42 82Q46 82 50 80'],
  ],
  bienvenida: [
    ['M29 57Q16 57 14 48Q13 43 15 39', 'M30 56Q16 46 16 33Q17 27 21 24'],
    ['M82 61Q85 68 84 73Q83 78 80 80', 'M82 58Q87 64 86 71Q85 76 82 79'],
  ],
};

// Elementos en coordenadas del avatar. Los prefijos data- indican el canal que mueve cada grupo.

export const extras: Record<GestoAtenta, { front?: readonly FiguraAtenta[]; back?: readonly FiguraAtenta[] }> = {
  reposo: {
  },
  escuchando: {
    front: [
      {tipo: "g", canal: "prop", stroke: "acento", strokeWidth: 4.3, hijos: [
        {tipo: "path", canal: "wave0", d: "M81 34v9"},
        {tipo: "path", canal: "wave1", d: "M88 28v21"},
        {tipo: "path", canal: "wave2", d: "M95 34v9"}
      ]}
    ],
  },
  pensando: {
    front: [
      {tipo: "path", canal: "chin", d: "M30 69q4 7 11 4q4-1 8-5", stroke: "cara", strokeWidth: 3.4},
      {tipo: "g", canal: "prop", fill: "acento", hijos: [
        {tipo: "circle", cx: 73, cy: 21, r: 2.1},
        {tipo: "circle", cx: 81, cy: 14, r: 3.3},
        {tipo: "circle", cx: 91, cy: 10, r: 4.6}
      ]}
    ],
  },
  conduce: {
    front: [
      {tipo: "g", canal: "headset", hijos: [
        {tipo: "path", d: "M22 43C22 23 37 15 53 15c17 0 28 11 31 25", stroke: "cuerpo", strokeWidth: 4.5},
        {tipo: "path", d: "M25 39c0-15 10-21 20-23", stroke: "acento", strokeWidth: 3},
        {tipo: "rect", canal: "cupleft", x: 17, y: 36, width: 10, height: 19, rx: 4, fill: "acento"},
        {tipo: "rect", canal: "cupright", x: 79, y: 35, width: 10, height: 19, rx: 4, fill: "acento"}
      ]},
      {tipo: "g", canal: "prop", hijos: [
        {tipo: "path", d: "M15 61h49l9 23H25Z", fill: "cara", stroke: "cuerpo", strokeWidth: 4.5},
        {tipo: "path", d: "M26 84h56", stroke: "cuerpo", strokeWidth: 5},
        {tipo: "path", d: "M43 69h6", stroke: "acento", strokeWidth: 3.2}
      ]}
    ],
  },
  buscando: {
    front: [
      {tipo: "g", canal: "prop", hijos: [
        {tipo: "path", d: "m81 63 13 14", stroke: "cuerpo", strokeWidth: 7},
        {tipo: "circle", cx: 73, cy: 51, r: 17, fill: "cara", stroke: "cuerpo", strokeWidth: 4.6},
        {tipo: "path", d: "M63 47q2-6 7-6", stroke: "acento", strokeWidth: 3.6},
        {tipo: "ellipse", canal: "lenseye", cx: 76, cy: 52, rx: 4.8, ry: 6.8, fill: "cuerpo"},
        {tipo: "path", d: "m84 66 8 8", stroke: "acento", strokeWidth: 2.8}
      ]}
    ],
  },
  esperando: {
    front: [
      {tipo: "g", canal: "prop", hijos: [
        {tipo: "path", d: "M55 49h22l10 10v27H55z", fill: "cara", stroke: "cuerpo", strokeWidth: 4.5},
        {tipo: "path", d: "M77 50v10h9", stroke: "cuerpo", strokeWidth: 3.4},
        {tipo: "path", canal: "draw", d: "M62 74q4-8 7-5l-1 5 5-2h6", stroke: "acento", strokeWidth: 3.6}
      ]}
    ],
  },
  hecho: {
    back: [
      {tipo: "g", canal: "prop", stroke: "acento", strokeWidth: 4.4, hijos: [
        {tipo: "path", d: "M30 20l-5-7M70 16l5-8"},
        {tipo: "path", d: "M49 10v-6"}
      ]}
    ],
    front: [
      {tipo: "g", fill: "acento", hijos: [
        {tipo: "circle", cx: 34, cy: 58, r: 2.5},
        {tipo: "circle", cx: 67, cy: 54, r: 2.5}
      ]}
    ],
  },
  noHaPodido: {
    front: [
      {tipo: "g", canal: "prop", stroke: "acento", strokeWidth: 4.6, hijos: [
        {tipo: "path", d: "m80 26 5-6c2.6-2.8 7-2.6 9.5.2 2.5 2.5 2 6.7-.4 9.2l-5 5"},
        {tipo: "path", d: "m73 34-5 5c-2.8 2.6-2.6 7 .1 9.5 2.5 2.6 6.6 2.2 9.2-.4l5-5"},
        {tipo: "path", canal: "draw", d: "m76 29 1-7m8 16 7-1", strokeWidth: 3.2}
      ]}
    ],
  },
  sinConexion: {
    back: [
      {tipo: "path", d: "M16 83q33 7 68 0", stroke: "cuerpo", strokeWidth: 4.4}
    ],
    front: [
      {tipo: "g", canal: "prop", stroke: "acento", strokeWidth: 4, hijos: [
        {tipo: "path", d: "M67 28h10l-9 10h10"},
        {tipo: "path", d: "M81 13h13L82 26h13"}
      ]}
    ],
  },
  bienvenida: {
    back: [
      {tipo: "g", canal: "prop", stroke: "acento", strokeWidth: 4.1, hijos: [
        {tipo: "path", d: "M8 32q-1-8 4-14M16 16l4-5"}
      ]}
    ],
  },
  toque: {
    front: [
      {tipo: "g", canal: "prop", stroke: "acento", strokeWidth: 4.2, hijos: [
        {tipo: "path", d: "M37 33l-4-7M51 31v-9M65 32l4-7"}
      ]}
    ],
  },
  arrastre: {
    back: [
      {tipo: "g", canal: "prop", stroke: "acento", strokeWidth: 4.2, hijos: [
        {tipo: "path", d: "M6 57l11-5M8 47l16-7"}
      ]}
    ],
    front: [
      {tipo: "g", canal: "pointer", stroke: "cuerpo", strokeWidth: 3.3, hijos: [
        {tipo: "path", d: "M77 15l4 24 6-8 9-2Z", fill: "cara"}
      ]}
    ],
  },
};

type Fotograma = {
  ms: number; body: keyof typeof bodies; face: keyof typeof faces; x: number; y: number; r: number;
  prop: number; arm: number; gaze: number; opacity: number; sy: number;
};
type Estado = {
  label: string; loop?: true;
  frames: readonly [Omit<Fotograma, "sy">, ...Omit<Fotograma, "sy">[]];
};
type Paso = readonly [ms: number, indice: number, ajuste?: Partial<Fotograma>];
type Movimiento = { sample: [number, number, number]; delay: [number, number, number]; steps: readonly [Paso, ...Paso[]] };

const frame = (ms: number, body: keyof typeof bodies, {face = body === "breathe" ? "base" : body, x = 0, y = 0, r = 0, prop = 1, arm = 0, gaze = 0, opacity = 1}: Partial<Omit<Fotograma, "ms" | "body" | "sy">> = {}): Omit<Fotograma, "sy"> =>
  ({ms, body, face, x, y, r, prop, arm, gaze, opacity});

const states: Record<GestoAtenta, Estado> = {
  reposo:{label:'Reposo', loop:true, frames:[
    frame(0,'base'), frame(1300,'breathe',{face:'base'}), frame(2900,'base'),
    frame(3210,'base',{face:'blink'}), frame(3320,'base'), frame(4100,'base')]},
  escuchando:{label:'Escuchando', loop:true, frames:[
    frame(0,'listenA',{prop:.23}), frame(115,'listenA',{y:3,prop:.19}),
    frame(290,'listenB',{y:-3,arm:1,prop:.93}), frame(425,'listenB',{y:-1,arm:1,prop:.74}),
    frame(620,'listenA',{arm:.45,prop:.32}), frame(790,'listenB',{arm:.85,prop:1}),
    frame(1080,'listenA',{arm:.37,prop:.23}), frame(1530,'listenA',{prop:.23})]},
  pensando:{label:'Pensando', loop:true, frames:[
    frame(0,'thinkA',{prop:.45}), frame(125,'thinkA',{x:-2,r:-5,gaze:-.65,prop:.37}),
    frame(345,'thinkB',{r:9,arm:1,gaze:1,prop:1}), frame(560,'thinkB',{r:5,arm:1,gaze:.9,prop:.86}),
    frame(1210,'thinkB',{r:5,arm:1,gaze:.9,prop:.86}),
    frame(1470,'thinkA',{r:-3,arm:.3,gaze:-.48,prop:.53}),
    frame(2400,'thinkA',{prop:.45})]},
  conduce:{label:'La secre conduce', loop:true, frames:[
    frame(0,'workA',{gaze:-.18,prop:.35}), frame(125,'workA',{r:-5,x:-2,gaze:-.8,prop:.1}),
    frame(305,'workB',{r:4,arm:1,gaze:.89,prop:.96}), frame(430,'workA',{r:1,arm:.35,gaze:.65,prop:.58}),
    frame(580,'workB',{r:3,arm:1,gaze:.85,prop:1}), frame(850,'workB',{r:1,arm:.65,gaze:.68,prop:.6}),
    frame(1080,'workA',{r:-3,arm:.1,gaze:-.8,prop:.3}), frame(1580,'workA',{gaze:-.18,prop:.35})]},
  buscando:{label:'Buscando', loop:true, frames:[
    frame(0,'searchA',{gaze:-.3,prop:.25,arm:.3}), frame(130,'searchA',{x:1,r:-6,gaze:-.8,prop:.12}),
    frame(400,'searchB',{x:-2,r:5,gaze:.92,arm:1,prop:1}),
    frame(490,'searchB',{x:-2,r:3,gaze:.75,arm:1,prop:.83}),
    frame(830,'searchB',{x:-2,r:1,gaze:.36,arm:.72,prop:.51}),
    frame(1090,'searchA',{x:-1,r:-4,gaze:-.7,arm:.2,prop:.09}),
    frame(1810,'searchA',{gaze:-.3,prop:.25,arm:.3})]},
  esperando:{label:'Espera tu aprobación', loop:true, frames:[
    frame(0,'askA',{prop:.34}), frame(155,'askA',{y:3,r:-4,prop:.22}),
    frame(370,'askB',{y:-3,r:2,arm:1,prop:.26}),
    frame(700,'askB',{y:0,arm:.8,prop:1}), frame(2350,'askB',{arm:.8,prop:1}),
    frame(2660,'askA',{prop:.34}), frame(3200,'askA',{prop:.34})]},
  hecho:{label:'Hecho', frames:[
    frame(0,'joy',{opacity:0,prop:0}), frame(155,'squat',{arm:0,prop:0,opacity:.08}),
    frame(350,'jump',{y:-3,r:-3,arm:1,prop:1}),
    frame(500,'squat',{y:0,r:3,arm:.7,prop:.55}),
    frame(790,'joy',{y:-1,arm:.78,prop:.84}), frame(1030,'joy',{arm:.78,prop:.84})]},
  noHaPodido:{label:'No ha podido', frames:[
    frame(0,'failA',{prop:.3,opacity:0}), frame(145,'failA',{y:-3,r:-9,prop:.4,opacity:1}),
    frame(380,'failB',{r:4,y:3,prop:1}),
    frame(740,'failB',{r:-3,y:0,prop:1})]},
  sinConexion:{label:'Sin conexión', loop:true, frames:[
    frame(0,'sleepA',{prop:.5,arm:.1}), frame(215,'sleepA',{y:-3,r:2,prop:.47}),
    frame(730,'sleepB',{arm:1,prop:.83}), frame(1600,'sleepB',{arm:1,prop:1}),
    frame(2600,'sleepA',{arm:.1,prop:.5})]},
  bienvenida:{label:'Bienvenida', frames:[
    frame(0,'helloA',{y:5,r:2,arm:.06,prop:.02}), frame(125,'helloA',{y:8,r:6,arm:.03,prop:0}),
    frame(340,'helloB',{x:1,y:-2,r:-4,arm:.91,prop:1}),
    frame(480,'helloB',{x:1,r:4,arm:1,prop:.94}),
    frame(620,'helloB',{r:-3,arm:.7,prop:.66}), frame(750,'helloB',{r:3,arm:1,prop:1}),
    frame(1080,'helloA',{r:0,arm:.79,prop:.65})]},
  toque:{label:'Toque', frames:[
    frame(0,'tapA',{prop:0}), frame(150,'tapB',{y:0,prop:1}),
    frame(365,'tapA',{y:-3,r:3,prop:.45}), frame(690,'tapA',{prop:0})]},
  arrastre:{label:'Arrastre', frames:[
    frame(0,'dragA',{prop:0}), frame(100,'dragA',{x:-2,y:3,r:2,prop:.38}),
    frame(360,'dragB',{x:6,y:-4,r:-4,prop:1}),
    frame(500,'dragB',{x:6,y:-4,r:-4,prop:1}),
    frame(950,'dragA',{prop:0})]},
};

/**
 * Muelles de Atenta. Vuelta de fluidez (2026-12-15: «muy snappy, poco fluida»): masa 1 y
 * rigidez más baja (frecuencia ~25 % menor) con algo más de amortiguación (ζ 0,7–0,9 en vez de
 * 0,5–0,6). Más peso, más continuidad y menos golpe; sigue rebotando un poco al aterrizar.
 */
export const motionSprings = {
  mass: {damping:22,stiffness:210,mass:1},
  rise: {damping:21,stiffness:230,mass:1},
  face: {damping:24,stiffness:260,mass:1},
  arms: {damping:19,stiffness:190,mass:1},
  props:{damping:21,stiffness:170,mass:1},
  landing:{damping:20,stiffness:200,mass:1},
  bridge:{damping:28,stiffness:230,mass:1},
  fade:{damping:26,stiffness:220,mass:1},
  gesture:{damping:20,stiffness:200,mass:1},
};

// [inicio del objetivo en ms, índice del fotograma de marca-2, ajuste de movimiento].
export const movement: Record<GestoAtenta, Movimiento> = {
  reposo:{sample:[260,1050,1560],delay:[56,65,84],steps:[
    [0,0], [55,0,{sy:.985}], [230,1,{sy:1.043}], [950,1,{face:'blink',sy:1.025}],
    [1028,1,{sy:1.025}], [1450,0], [2240,1,{sy:1.028}], [3210,0],
  ]},
  escuchando:{sample:[135,410,660],delay:[57,72,105],steps:[
    [0,0], [47,1,{x:-1,sy:.94}], [180,2,{x:1.6,sy:1.085}], [338,3,{x:.4,sy:1.02}],
    [522,4,{x:-.7,sy:.975}], [663,5,{x:1.5,sy:1.062}], [805,4], [1127,0],
  ]},
  pensando:{sample:[145,416,780],delay:[72,91,112],steps:[
    [0,0], [65,1,{y:2,sy:.97}], [229,2,{x:2,y:-1.5,sy:1.04}], [419,3],
    [1200,4], [1375,5,{x:-1}], [1891,0],
  ]},
  conduce:{sample:[171,433,807],delay:[52,79,103],steps:[
    [0,0], [64,1,{y:1.8,sy:.975}], [205,2,{x:1.4,y:-1.2,sy:1.033}], [321,3],
    [418,4,{x:1,y:1,sy:.978}], [604,5], [872,6,{x:-.9,y:.55}], [1173,0],
  ]},
  buscando:{sample:[165,455,868],delay:[63,86,114],steps:[
    [0,0], [58,1,{y:1.4,sy:.98}], [219,2,{x:-2.8,y:-1.1,sy:1.036}], [380,3],
    [627,4,{x:-.6,y:1}], [811,5], [1211,0],
  ]},
  esperando:{sample:[160,439,823],delay:[61,85,119],steps:[
    [0,0], [61,1,{x:-1.1,sy:.948}], [237,2,{x:1.3,sy:1.07}], [515,3],
    [2290,5], [2790,0],
  ]},
  hecho:{sample:[165,340,691],delay:[51,83,115],steps:[
    [0,0], [39,1,{x:-2.6,y:2,sy:.894}], [183,2,{x:3.1,y:-1.6,sy:1.041}],
    [359,3,{x:1.4,y:3,sy:.911}], [519,4,{sy:1.025}], [675,5],
  ]},
  noHaPodido:{sample:[120,318,740],delay:[58,73,109],steps:[
    [0,0], [53,0,{x:-.8,y:2,r:3,sy:.967}], [169,1,{x:1.2,sy:1.044}],
    [310,2,{x:-1.2,sy:.907}], [542,3],
  ]},
  sinConexion:{sample:[170,527,1035],delay:[74,96,118],steps:[
    [0,0], [66,1,{x:1.1,sy:1.034}], [300,2,{x:-.9,sy:.946}], [535,2],
    [1060,3,{sy:1.018}], [1990,0],
  ]},
  bienvenida:{sample:[134,474,817],delay:[56,82,108],steps:[
    [0,0], [55,1,{x:-1.9,sy:.95}], [210,2,{x:1.5,sy:1.047}], [394,3],
    [544,4], [660,5], [815,6],
  ]},
  toque:{sample:[118,228,495],delay:[44,64,87],steps:[
    [0,0], [36,0,{y:-1,sy:1.032}], [104,1,{y:2,sy:.91}], [265,2,{sy:1.056}], [462,3],
  ]},
  arrastre:{sample:[130,342,675],delay:[61,84,108],steps:[
    [0,0], [48,1,{sy:.96}], [161,2,{x:6.5,y:-4.8,sy:1.047}], [334,3],
    [472,4,{x:-1.3,y:1.2,sy:.98}], [635,4],
  ]},
};

export type VectorAtenta = readonly number[];
export type MuelleAtenta = { damping: number; stiffness: number; mass: number };
type Objetivo = readonly [inicio: number, valor: VectorAtenta];
type Tramo = {
  inicio: number; objetivo: VectorAtenta; valor: VectorAtenta; velocidad: VectorAtenta;
};
type Pista = { periodo: number; muelle: MuelleAtenta; tramos: readonly [Tramo, ...Tramo[]] };

export function limitar(n: number, min = 0, max = 1): number {
  "worklet";
  return Math.min(max, Math.max(min, n));
}

export function interpolarVector(a: VectorAtenta, b: VectorAtenta, paso: number): number[] {
  "worklet";
  if (a.length !== b.length) throw new RangeError("Los vectores de Atenta deben tener la misma longitud");
  return a.map((n, i) => n + (b[i]! - n) * paso);
}

function coordenadas(vector: VectorAtenta, desde: number, hasta: number): string {
  "worklet";
  return vector.slice(desde, hasta).map((n) => Math.round(n * 100) / 100).join(" ");
}

export function dCuerpo(vector: VectorAtenta): string {
  "worklet";
  let d = "M" + coordenadas(vector, 0, 2);
  for (let i = 2; i < 32; i += 6) d += "C" + coordenadas(vector, i, i + 6);
  return d + "Z";
}

export function dOjos(vector: VectorAtenta): string {
  "worklet";
  return "M" + coordenadas(vector, 0, 2) + "Q" + coordenadas(vector, 2, 6)
    + "M" + coordenadas(vector, 6, 8) + "Q" + coordenadas(vector, 8, 12);
}

export function dDosCurvas(vector: VectorAtenta): string {
  "worklet";
  return "M" + coordenadas(vector, 0, 2) + "Q" + coordenadas(vector, 2, 6) + "Q" + coordenadas(vector, 6, 10);
}

function numerosBrazo(path: string): number[] {
  return (path.match(/-?\d+(?:\.\d+)?/g) ?? []).map(Number);
}

const brazos = Object.fromEntries(Object.entries(armPairs).map(([id, pares]) =>
  [id, pares.map(([a, b]) => ({ a: numerosBrazo(a), b: numerosBrazo(b) }))]));

export function dBrazo(gesto: GestoAtenta, lado: number, progreso: number): string {
  "worklet";
  const par = brazos[gesto]?.[lado];
  return par ? dDosCurvas(interpolarVector(par.a, par.b, limitar(progreso, -.12, 1.13))) : "";
}

export function matrizMuelle(ms: number, { damping, stiffness, mass }: MuelleAtenta): [number, number, number, number] {
  "worklet";
  const t = ms / 1000;
  const decay = damping / (2 * mass);
  const omega = Math.sqrt(stiffness / mass - decay ** 2);
  const e = Math.exp(-decay * t);
  const c = Math.cos(omega * t);
  const s = Math.sin(omega * t) / omega;
  return [e * (c + decay * s), e * s, -stiffness / mass * e * s, e * (c - decay * s)];
}

function compilarPista(claves: readonly [Objetivo, ...Objetivo[]], muelle: MuelleAtenta, periodo: number, retraso: number): Pista {
  const inicial = claves[0][1];
  const eventos = claves.map(([ms, valor]): Objetivo => [periodo ? (ms + retraso) % periodo : ms + retraso, valor])
    .sort(([a], [b]) => a - b);
  const primero = eventos[0]!;
  if (primero[0] > 0) eventos.unshift([0, periodo ? eventos[eventos.length - 1]![1] : inicial]);

  function avanzar(tramo: Tramo, hasta: number) {
    const [a, b, c, d] = matrizMuelle(hasta - tramo.inicio, muelle);
    return {
      valor: tramo.valor.map((n, i) => tramo.objetivo[i]! + a * (n - tramo.objetivo[i]!) + b * tramo.velocidad[i]!),
      velocidad: tramo.velocidad.map((v, i) => c * (tramo.valor[i]! - tramo.objetivo[i]!) + d * v),
    };
  }

  const cero = inicial.map(() => 0);
  let semilla = { valor: inicial, velocidad: cero };
  if (periodo) {
    let residual: { valor: VectorAtenta; velocidad: VectorAtenta } = { valor: cero, velocidad: cero };
    for (const [i, [inicio, objetivo]] of eventos.entries()) {
      residual = avanzar({ inicio, objetivo, ...residual }, eventos[i + 1]?.[0] ?? periodo);
    }
    // Condición inicial periódica, también para la velocidad.
    const [a, b, c, d] = matrizMuelle(periodo, muelle);
    const det = (1 - a) * (1 - d) - b * c;
    semilla = {
      valor: residual.valor.map((x, i) => ((1 - d) * x + b * residual.velocidad[i]!) / det),
      velocidad: residual.velocidad.map((v, i) => (c * residual.valor[i]! + (1 - a) * v) / det),
    };
  }

  const tramos: [Tramo, ...Tramo[]] = [{ inicio: 0, objetivo: eventos[0]![1], ...semilla }];
  for (const [inicio, objetivo] of eventos.slice(1)) {
    const previo = tramos[tramos.length - 1]!;
    tramos.push({ inicio, objetivo, ...avanzar(previo, inicio) });
  }
  return { periodo, muelle, tramos };
}

function leerPista({ periodo, muelle, tramos }: Pista, ms: number): number[] {
  "worklet";
  const t = periodo ? ((ms % periodo) + periodo) % periodo : Math.max(0, ms);
  let tramo = tramos[0];
  for (let i = tramos.length - 1; i > 0; i--) {
    const siguiente = tramos[i]!;
    if (siguiente.inicio <= t) {
      tramo = siguiente;
      break;
    }
  }
  const [a, b] = matrizMuelle(t - tramo.inicio, muelle);
  return tramo.valor.map((n, i) => tramo.objetivo[i]! + a * (n - tramo.objetivo[i]!) + b * tramo.velocidad[i]!);
}

function limites(puntos: VectorAtenta): [number, number, number, number] {
  "worklet";
  let izq = 100, der = 0, arriba = 100, abajo = 0;
  for (let i = 0; i < puntos.length; i += 2) {
    const x = puntos[i]!, y = puntos[i + 1]!;
    izq = Math.min(izq, x);
    der = Math.max(der, x);
    arriba = Math.min(arriba, y);
    abajo = Math.max(abajo, y);
  }
  return [(izq + der) / 2, (arriba + abajo) / 2, der - izq, abajo - arriba];
}

function compilarGesto(gesto: GestoAtenta) {
  const { frames, loop, label } = states[gesto];
  const { steps, delay: [cara, brazo, objeto], sample } = movement[gesto];
  const periodo = loop ? frames[frames.length - 1]!.ms : 0;
  const objetivo = ([ms, indice, ajuste]: Paso): Fotograma => {
    const fotograma = frames[indice];
    if (!fotograma) throw new RangeError("Fotograma de Atenta inexistente");
    return { ...fotograma, sy: 1, ...ajuste, ms };
  };
  const [primero, ...resto] = steps;
  function pista(map: (f: Fotograma) => VectorAtenta, muelle: keyof typeof motionSprings, retraso: number): Pista {
    const clave = (paso: Paso): Objetivo => [paso[0], map(objetivo(paso))];
    return compilarPista([clave(primero), ...resto.map(clave)], motionSprings[muelle], periodo, retraso);
  }
  return {
    periodo, duracion: periodo || steps[steps.length - 1]![0] + objeto + 500, fotograma: sample[1], label,
    cuerpo: pista((f) => bodies[f.body], loop ? "mass" : "rise", 0),
    avance: pista((f) => [f.x, f.sy], loop ? "mass" : "rise", 0),
    giro: pista((f) => [f.y, f.r], loop ? "landing" : "rise", 18),
    cara: pista((f) => [...faces[f.face].flat(), f.gaze, ...limites(bodies[f.body])], "face", cara),
    brazo: pista((f) => [f.arm, f.opacity, f.r], "arms", brazo),
    objeto: pista((f) => [f.prop, f.opacity, f.arm, f.x, f.y, f.r], "props", objeto),
  };
}

const pistas = {
  reposo: compilarGesto("reposo"),
  escuchando: compilarGesto("escuchando"),
  pensando: compilarGesto("pensando"),
  conduce: compilarGesto("conduce"),
  buscando: compilarGesto("buscando"),
  esperando: compilarGesto("esperando"),
  hecho: compilarGesto("hecho"),
  noHaPodido: compilarGesto("noHaPodido"),
  sinConexion: compilarGesto("sinConexion"),
  bienvenida: compilarGesto("bienvenida"),
  toque: compilarGesto("toque"),
  arrastre: compilarGesto("arrastre"),
} satisfies Record<GestoAtenta, ReturnType<typeof compilarGesto>>;

export function planAtenta(gesto: GestoAtenta) {
  const { periodo, duracion, fotograma, label } = pistas[gesto];
  return { periodo, duracion, fotograma, label };
}

export type PoseAtenta = {
  body: VectorAtenta; eyes: VectorAtenta; mouth: VectorAtenta;
  width: number; visible: number; gaze: number; x: number; y: number; r: number; sy: number;
  prop: number; arm: number; paper: number; opacity: number; armOpacity: number;
  dragX: number; dragY: number; dragR: number; armR: number;
};

export function poseEn(gesto: GestoAtenta, tMs: number): PoseAtenta {
  "worklet";
  const t = Number.isFinite(tMs) ? tMs : 0;
  const pista = pistas[gesto];
  const body = leerPista(pista.cuerpo, t);
  const [x = 0, sy = 1] = leerPista(pista.avance, t);
  const [y = 0, r = 0] = leerPista(pista.giro, t);
  const [arm = 0, armOpacity = 1, armAngle = 0] = leerPista(pista.brazo, t);
  const [prop = 0, opacity = 1, paper = 0, oldX = 0, oldY = 0, oldR = 0] = leerPista(pista.objeto, t);
  const facial = leerPista(pista.cara, t);
  const [cx, cy, w, h] = limites(body);
  const [oldCx = cx, oldCy = cy, oldW = w, oldH = h] = facial.slice(25);
  const fx = 1 + .8 * (w / oldW - 1), fy = 1 + .8 * (h / oldH - 1);
  // Conserva la expresión dentro del cuerpo mientras su pista va por detrás.
  const reanclar = (puntos: number[]) => puntos.map((n, i) => i % 2
    ? oldCy + .8 * (cy - oldCy) + (n - oldCy) * fy
    : oldCx + .8 * (cx - oldCx) + (n - oldCx) * fx);
  return {
    body, eyes: reanclar(facial.slice(0, 12)), mouth: reanclar(facial.slice(12, 22)),
    width: facial[22]!, visible: facial[23]!, gaze: limitar(facial[24]!, -1.13, 1.13),
    x, y, r, sy, prop, arm, paper, opacity, armOpacity,
    dragX: limitar(.65 * (oldX - x), -3, 3), dragY: limitar(.52 * (oldY - y), -3, 3),
    dragR: limitar(.51 * (oldR - r), -8, 8), armR: limitar(.63 * (armAngle - r), -8, 8),
  };
}

type Llegada = {
  inicio: number; contacto: number; desde: VectorAtenta; control: VectorAtenta;
  impacto: VectorAtenta; reposo: VectorAtenta;
};
const cascos: Llegada = {
  inicio: 54, contacto: 352, desde: [18, -79, -68, .66], control: [24, -87, -91, .72],
  impacto: [-1, 2.1, 7, 1.035], reposo: [0, 0, 0, 1],
};

export const nacimiento = {
  caida: {
    inicio: 0, contacto: 235, desde: [6, -114, -18, 1.12, 1.48, 0], control: [9, -101, -19, 1.18, 1.33, .12],
    impacto: [0, 13, 5, .72, 1, .85], reposo: [0, 0, 0, 1, 1, 0],
  },
  empiezaTrazo: 525,
  fin: 925,
  cara: "M34 52 Q39 44 44 48 Q47 50 50 54 Q53 56 56 50 Q62 39 69 46",
  presion: "M36 49 Q40 44 44 48",
} satisfies { caida: Llegada; empiezaTrazo: number; fin: number; cara: string; presion: string };

function llegadaEn(ms: number, curva: Llegada): number[] {
  "worklet";
  const { inicio, contacto, desde, control, impacto, reposo } = curva;
  const duracion = contacto - inicio;
  const t = limitar((ms - inicio) / duracion);
  const u = t * t * (2.55 - 1.55 * t);
  if (t < 1) return desde.map((n, i) => (1 - u) ** 2 * n + 2 * (1 - u) * u * control[i]! + u * u * impacto[i]!);
  const [a, b] = matrizMuelle(ms - contacto, motionSprings.landing);
  return impacto.map((n, i) => reposo[i]! + a * (n - reposo[i]!) + b * 2 * (n - control[i]!) * 450 / duracion);
}

export function cascosEn(tMs: number) {
  "worklet";
  const [x = 0, y = 0, r = 0, s = 1] = llegadaEn(tMs, cascos);
  return { x, y, r, s };
}

export function nacimientoEn(tMs: number) {
  "worklet";
  const [x = 0, y = 0, r = 0, estira = 1, size = 1, forma = 0] = llegadaEn(tMs, nacimiento.caida);
  const sy = limitar(estira, .65, 1.35);
  return { x, y, r, sx: size / sy, sy: size * sy, body: interpolarVector(bodies.base, bodies.tapB, limitar(forma)) };
}
