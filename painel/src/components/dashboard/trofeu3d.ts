// Troféu 3D das placas de mérito (dono, 11/12: "vidro de verdade, parecendo um troféu, interativo, não uma imagem").
// Cena em WebGL (three.js), carregada só quando a vitrine abre: bloco de vidro com refração e reflexo do ambiente, painel
// fosco por dentro, gravação nítida na frente e no verso, medalha e parafusos em metal, base laqueada com a marca, pódio,
// faíscas e um brilho que varre o vidro. Arrasta para girar (com inércia); parado, balança de leve virado para a frente.
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import iconeUrl from "@/assets/lawchat-icone.svg";
import type { NivelPlaca } from "./PlacaMerito";

const L = 2.5, A = 3.2, P = 0.3;            // vidro: largura, altura, profundidade
const PL = 2.06, PA = 2.76;                 // painel fosco / gravação
const FONTE = "Inter, system-ui, -apple-system, 'Segoe UI', sans-serif";
const fmt = (n: number) => n.toLocaleString("pt-BR");

const ICONES: Record<NivelPlaca["icone"], string[]> = {
  estrela: ["M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"],
  diamante: ["M6 4h12l3 5-9 11L3 9z", "M3 9h18M9 4l3 16 3-16"],
  coroa: ["M4 8l4 4 4-7 4 7 4-4-2 10H6z", "M6 21h12"],
  trofeu: ["M8 4h8v5a4 4 0 0 1-8 0V4z", "M8 6H5a2 2 0 0 0 2 4h1", "M16 6h3a2 2 0 0 1-2 4h-1", "M12 13v4", "M8.5 20h7", "M9.5 17h5v3h-5z"],
};

export interface EstadoPlaca { nivel: NivelPlaca; bloqueada: boolean; faltam: number }
export interface Trofeu { definir: (e: EstadoPlaca) => void; destruir: () => void }

function tela(l: number, a: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const c = document.createElement("canvas");
  c.width = l; c.height = a;
  return [c, c.getContext("2d")!];
}
function espacado(ctx: CanvasRenderingContext2D, px: number) { (ctx as unknown as { letterSpacing: string }).letterSpacing = `${px}px`; }
function arredondado(ctx: CanvasRenderingContext2D, x: number, y: number, l: number, a: number, r: number) {
  ctx.beginPath();
  ctx.moveTo(x + r, y); ctx.arcTo(x + l, y, x + l, y + a, r); ctx.arcTo(x + l, y + a, x, y + a, r);
  ctx.arcTo(x, y + a, x, y, r); ctx.arcTo(x, y, x + l, y, r); ctx.closePath();
}
function textura(c: HTMLCanvasElement, aniso: number): THREE.CanvasTexture {
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = aniso; t.generateMipmaps = true;
  t.minFilter = THREE.LinearMipmapLinearFilter;
  return t;
}
const cinza = (hex: string, quanto: number) => { const c = new THREE.Color(hex); const hsl = { h: 0, s: 0, l: 0 }; c.getHSL(hsl); return c.setHSL(hsl.h, hsl.s * (1 - quanto), hsl.l); };

// ---------------------------------------------------------------------------------------------------- desenhos (canvas)
/** Gravação da frente (fundo transparente), num espaço de 1000 × 1312. */
function desenharFrente(ctx: CanvasRenderingContext2D, e: EstadoPlaca) {
  const { nivel, bloqueada } = e;
  const k = ctx.canvas.width / 1000;
  ctx.setTransform(k, 0, 0, k, 0, 0);
  ctx.clearRect(0, 0, 1000, 1312);
  ctx.filter = bloqueada ? "saturate(0.2)" : "none";
  ctx.globalAlpha = bloqueada ? 0.6 : 1;
  ctx.textAlign = "center"; ctx.textBaseline = "middle";
  const lenda = nivel.chave === "lenda";
  const numero = lenda ? `+${fmt(nivel.marca)}` : nivel.marca === 1 ? "1º" : fmt(nivel.marca);

  // título com os fios
  ctx.font = `700 33px ${FONTE}`; espacado(ctx, 9); ctx.fillStyle = nivel.cor[2];
  ctx.fillText("PLACA DE MÉRITO", 500 + 4, 330);
  const lt = ctx.measureText("PLACA DE MÉRITO").width / 2 + 26;
  ctx.fillRect(500 - lt - 70, 328, 70, 4); ctx.fillRect(500 + lt, 328, 70, 4);

  // selo do nível
  ctx.font = `800 27px ${FONTE}`; espacado(ctx, 4);
  const selo = `NÍVEL ${nivel.nome.toUpperCase()}`;
  const ls = ctx.measureText(selo).width + 64;
  const g = ctx.createLinearGradient(0, 372, 0, 432);
  g.addColorStop(0, nivel.cor[1]); g.addColorStop(1, nivel.cor[2]);
  ctx.shadowColor = "rgba(0,0,0,.22)"; ctx.shadowBlur = 14; ctx.shadowOffsetY = 6;
  arredondado(ctx, 500 - ls / 2, 372, ls, 60, 30); ctx.fillStyle = g; ctx.fill();
  ctx.shadowColor = "transparent"; ctx.shadowBlur = 0; ctx.shadowOffsetY = 0;
  const gb = ctx.createLinearGradient(0, 374, 0, 400);
  gb.addColorStop(0, "rgba(255,255,255,.5)"); gb.addColorStop(1, "rgba(255,255,255,0)");
  arredondado(ctx, 500 - ls / 2 + 3, 375, ls - 6, 26, 14); ctx.fillStyle = gb; ctx.fill();
  ctx.fillStyle = "#fff"; ctx.fillText(selo, 500 + 2, 403);

  // frase
  espacado(ctx, 0); ctx.font = `500 45px ${FONTE}`; ctx.fillStyle = "#3b4a42";
  ctx.fillText(lenda ? "ultrapassou a marca de" : nivel.marca === 1 ? "conquistou seu" : "bateu a marca de", 500, 540);

  // número: sombra, degradê e fio de luz em cima
  const tam = numero.length <= 2 ? 410 : numero.length === 3 ? 340 : numero.length <= 5 ? 262 : 222;
  ctx.font = `900 ${tam}px ${FONTE}`; espacado(ctx, -tam * 0.03);
  const cy = 770;
  ctx.shadowColor = "rgba(0,0,0,.28)"; ctx.shadowBlur = 26; ctx.shadowOffsetY = 16;
  const gn = ctx.createLinearGradient(0, cy - tam * 0.42, 0, cy + tam * 0.4);
  gn.addColorStop(0, nivel.numero[0]); gn.addColorStop(0.55, nivel.cor[2]); gn.addColorStop(1, nivel.numero[1]);
  ctx.fillStyle = gn; ctx.fillText(numero, 500, cy);
  ctx.shadowColor = "transparent"; ctx.shadowBlur = 0; ctx.shadowOffsetY = 0;
  ctx.save();
  ctx.globalCompositeOperation = "source-atop";
  const gl = ctx.createLinearGradient(0, cy - tam * 0.42, 0, cy - tam * 0.05);
  gl.addColorStop(0, "rgba(255,255,255,.42)"); gl.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = gl; ctx.fillRect(0, cy - tam * 0.5, 1000, tam * 0.5);
  ctx.restore();

  // louros
  if (nivel.louros) {
    const meia = ctx.measureText(numero).width / 2;
    ctx.fillStyle = nivel.cor[1];
    for (const lado of [-1, 1]) for (let i = 0; i < 6; i++) {
      ctx.save();
      ctx.translate(500 + lado * (meia + 60 + i * 5), cy + 130 - i * 48);
      ctx.rotate(lado * (-0.55 - i * 0.05));
      ctx.beginPath(); ctx.ellipse(0, 0, 15, 34, 0, 0, Math.PI * 2); ctx.fill();
      ctx.restore();
    }
  }

  // rodapé
  espacado(ctx, -0.5); ctx.font = `800 60px ${FONTE}`; ctx.fillStyle = "#0f1f16";
  ctx.fillText(nivel.marca === 1 ? "contrato assinado" : "contratos assinados", 500, 1030);

  ctx.filter = "none"; ctx.globalAlpha = 1;
  if (bloqueada) {
    ctx.font = `700 30px ${FONTE}`; espacado(ctx, 1);
    const t = `Faltam ${fmt(e.faltam)} ${e.faltam === 1 ? "contrato" : "contratos"}`;
    const l = ctx.measureText(t).width + 110;
    arredondado(ctx, 500 - l / 2, 1140, l, 64, 32); ctx.fillStyle = "rgba(16,24,20,.86)"; ctx.fill();
    ctx.fillStyle = "#fff"; ctx.fillText(t, 500 + 22, 1173);
    // cadeado
    ctx.strokeStyle = "#fff"; ctx.lineWidth = 4; ctx.lineCap = "round";
    const x = 500 - l / 2 + 40;
    arredondado(ctx, x - 11, 1168, 22, 18, 4); ctx.fillStyle = "#fff"; ctx.fill();
    ctx.beginPath(); ctx.arc(x, 1168, 8, Math.PI, 0); ctx.stroke();
  } else {
    ctx.font = `800 24px ${FONTE}`; espacado(ctx, 7); ctx.fillStyle = nivel.cor[2];
    ctx.fillText("★  CONQUISTADA  ★", 500 + 3, 1175);
  }
}

/** Gravação do verso: a marca e o nível. */
function desenharVerso(ctx: CanvasRenderingContext2D, e: EstadoPlaca, icone: HTMLImageElement | null) {
  const { nivel } = e;
  const k = ctx.canvas.width / 1000;
  ctx.setTransform(k, 0, 0, k, 0, 0);
  ctx.clearRect(0, 0, 1000, 1312);
  ctx.filter = e.bloqueada ? "saturate(0.2)" : "none";
  ctx.globalAlpha = e.bloqueada ? 0.6 : 1;
  ctx.textAlign = "center"; ctx.textBaseline = "middle";
  if (icone) ctx.drawImage(icone, 500 - 120, 300, 240, 240 * (407 / 395));
  ctx.font = `800 120px ${FONTE}`; espacado(ctx, -3);
  const l1 = ctx.measureText("law").width;
  ctx.font = `400 120px ${FONTE}`;
  const l2 = ctx.measureText("chat").width;
  const x0 = 500 - (l1 + l2) / 2;
  ctx.textAlign = "left"; ctx.fillStyle = "#0f1f16";
  ctx.font = `800 120px ${FONTE}`; ctx.fillText("law", x0, 660);
  ctx.font = `400 120px ${FONTE}`; ctx.fillText("chat", x0 + l1, 660);
  ctx.textAlign = "center";
  ctx.fillStyle = nivel.cor[1]; ctx.fillRect(380, 760, 240, 5);
  ctx.font = `700 30px ${FONTE}`; espacado(ctx, 8); ctx.fillStyle = nivel.cor[2];
  ctx.fillText("PLACA DE MÉRITO", 504, 830);
  ctx.font = `800 54px ${FONTE}`; espacado(ctx, 0); ctx.fillStyle = "#0f1f16";
  ctx.fillText(`Nível ${nivel.nome}`, 500, 910);
  ctx.font = `500 36px ${FONTE}`; ctx.fillStyle = "#3b4a42";
  const marca = nivel.chave === "lenda" ? `+${fmt(nivel.marca)}` : fmt(nivel.marca);
  ctx.fillText(nivel.marca === 1 ? "1º contrato assinado" : `${marca} contratos assinados`, 500, 980);
  ctx.filter = "none"; ctx.globalAlpha = 1;
}

/** Painel fosco de dentro do vidro (opaco): degradê do nível, brilho atrás do número e pontilhado. */
function desenharFosco(ctx: CanvasRenderingContext2D, e: EstadoPlaca) {
  const { nivel } = e;
  const l = ctx.canvas.width, a = ctx.canvas.height;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.filter = e.bloqueada ? "saturate(0.15)" : "none";
  const g = ctx.createLinearGradient(0, 0, l * 0.35, a);
  g.addColorStop(0, nivel.fundo[0]); g.addColorStop(0.45, nivel.fundo[1]); g.addColorStop(1, nivel.cor[0]);
  ctx.fillStyle = g; ctx.fillRect(0, 0, l, a);
  const r = ctx.createRadialGradient(l / 2, a * 0.58, 0, l / 2, a * 0.58, l * 0.62);
  r.addColorStop(0, nivel.cor[0] + "aa"); r.addColorStop(1, nivel.cor[0] + "00");
  ctx.fillStyle = r; ctx.fillRect(0, 0, l, a);
  ctx.fillStyle = nivel.cor[2] + "14";
  for (let y = 10; y < a; y += 20) for (let x = 10; x < l; x += 20) { ctx.beginPath(); ctx.arc(x, y, 1.6, 0, 6.3); ctx.fill(); }
  // faixas de luz em diagonal, como reflexo no acrílico
  ctx.save(); ctx.translate(l * 0.2, 0); ctx.rotate(0.42);
  const f = ctx.createLinearGradient(0, 0, 120, 0);
  f.addColorStop(0, "rgba(255,255,255,0)"); f.addColorStop(0.5, "rgba(255,255,255,.55)"); f.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = f; ctx.fillRect(0, -a, 120, a * 3);
  ctx.translate(210, 0); ctx.globalAlpha = 0.5; ctx.fillRect(0, -a, 46, a * 3);
  ctx.restore();
  ctx.filter = "none";
}

function desenharMedalha(ctx: CanvasRenderingContext2D, tipo: NivelPlaca["icone"]) {
  const t = ctx.canvas.width;
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, t, t);
  ctx.setTransform(t / 34, 0, 0, t / 34, 0, 0); ctx.translate(5, 5);
  ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.9; ctx.lineCap = "round"; ctx.lineJoin = "round";
  ctx.shadowColor = "rgba(0,0,0,.35)"; ctx.shadowBlur = 1.2; ctx.shadowOffsetY = 0.5;
  for (const d of ICONES[tipo]) ctx.stroke(new Path2D(d));
}

function desenharBase(ctx: CanvasRenderingContext2D, icone: HTMLImageElement | null, fio: string) {
  const l = ctx.canvas.width, a = ctx.canvas.height;
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, l, a);
  ctx.textBaseline = "middle"; ctx.textAlign = "left";
  const tam = a * 0.52;
  ctx.font = `800 ${tam}px ${FONTE}`; const l1 = ctx.measureText("law").width;
  ctx.font = `400 ${tam}px ${FONTE}`; const l2 = ctx.measureText("chat").width;
  const ic = a * 0.62, total = ic + 22 + l1 + 8 + l2, x0 = (l - total) / 2;
  if (icone) ctx.drawImage(icone, x0, (a - ic * (407 / 395)) / 2, ic, ic * (407 / 395));
  ctx.fillStyle = "#fff";
  ctx.font = `800 ${tam}px ${FONTE}`; ctx.fillText("law", x0 + ic + 22, a / 2 + 3);
  ctx.font = `400 ${tam}px ${FONTE}`; ctx.fillText("chat", x0 + ic + 22 + l1 + 8, a / 2 + 3);
  for (const [xa, xb] of [[x0 - 250, x0 - 40], [x0 + total + 40, x0 + total + 250]]) {
    const g = ctx.createLinearGradient(xa, 0, xb, 0);
    g.addColorStop(0, fio + "00"); g.addColorStop(0.5, fio); g.addColorStop(1, fio + "00");
    ctx.fillStyle = g; ctx.fillRect(xa, a / 2 - 2, xb - xa, 4);
  }
}

function desenharFundo(ctx: CanvasRenderingContext2D, e: EstadoPlaca) {
  const t = ctx.canvas.width;
  const base = new THREE.Color(e.bloqueada ? "#39413d" : e.nivel.cor[2]).multiplyScalar(0.55);
  const g = ctx.createRadialGradient(t / 2, t * 0.4, 0, t / 2, t * 0.4, t * 0.75);
  g.addColorStop(0, `#${base.getHexString()}`);
  g.addColorStop(0.45, `#${base.clone().multiplyScalar(0.32).getHexString()}`);
  g.addColorStop(1, "#040705");
  ctx.fillStyle = g; ctx.fillRect(0, 0, t, t);
}

// ---------------------------------------------------------------------------------------------------- cena
export async function criarTrofeu(canvas: HTMLCanvasElement, inicial: EstadoPlaca): Promise<Trofeu> {
  const calmo = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false, powerPreference: "high-performance" });
  let nitidez = Math.min(window.devicePixelRatio || 1, 1.75);
  renderer.setPixelRatio(nitidez);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.15;
  const aniso = renderer.capabilities.getMaxAnisotropy();

  // fontes e a marca prontas antes de gravar as texturas
  await Promise.all([400, 500, 700, 800, 900].map((p) => document.fonts?.load(`${p} 60px Inter`).catch(() => null)));
  const icone = await new Promise<HTMLImageElement | null>((ok) => {
    const im = new Image(); im.onload = () => ok(im); im.onerror = () => ok(null); im.src = iconeUrl;
  });

  const cena = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  const ambiente = pmrem.fromScene(new RoomEnvironment(), 0.03).texture;
  cena.environment = ambiente;
  const [cFundo, xFundo] = tela(512, 512);
  const tFundo = new THREE.CanvasTexture(cFundo); tFundo.colorSpace = THREE.SRGBColorSpace;
  cena.background = tFundo;

  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 100);
  const CENTRO_Y = 0.2, RODAPE_PX = 185;
  let livre = 0.75;

  // luzes: chave branca, contraluz na cor do nível e um ponto que passeia (faísca nos metais)
  const chave = new THREE.DirectionalLight(0xffffff, 2.2); chave.position.set(3.5, 5, 6); cena.add(chave);
  const contra = new THREE.PointLight(0xffffff, 60, 30); contra.position.set(-4, 2.5, -4); cena.add(contra);
  const borda = new THREE.PointLight(0xffffff, 26, 30); borda.position.set(4.5, 1, -3); cena.add(borda);
  const passeio = new THREE.PointLight(0xffffff, 14, 12); cena.add(passeio);

  // pódio (não gira)
  const podio = new THREE.Mesh(new THREE.CylinderGeometry(2.25, 2.4, 0.14, 96),
    new THREE.MeshPhysicalMaterial({ color: 0x050806, metalness: 0.2, roughness: 0.55, envMapIntensity: 0.12 }));
  podio.position.y = -1.67; cena.add(podio);
  const matAnel = new THREE.MeshBasicMaterial({ color: 0xffffff, toneMapped: false });
  const anel = new THREE.Mesh(new THREE.TorusGeometry(2.26, 0.013, 12, 160), matAnel);
  anel.rotation.x = Math.PI / 2; anel.position.y = -1.6; cena.add(anel);
  const [cSombra, xSombra] = tela(256, 256);
  const gs = xSombra.createRadialGradient(128, 128, 10, 128, 128, 128);
  gs.addColorStop(0, "rgba(0,0,0,.75)"); gs.addColorStop(1, "rgba(0,0,0,0)");
  xSombra.fillStyle = gs; xSombra.fillRect(0, 0, 256, 256);
  const sombra = new THREE.Mesh(new THREE.PlaneGeometry(4.4, 2.3),
    new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(cSombra), transparent: true, depthWrite: false }));
  sombra.rotation.x = -Math.PI / 2; sombra.position.y = -1.598; cena.add(sombra);

  // o troféu (gira)
  const trofeu = new THREE.Group(); cena.add(trofeu);

  const matVidro = new THREE.MeshPhysicalMaterial({
    color: 0xffffff, metalness: 0, roughness: 0.03, transmission: 1, thickness: 0.9, ior: 1.52,
    attenuationDistance: 2.4, clearcoat: 1, clearcoatRoughness: 0.02, envMapIntensity: 2.3, specularIntensity: 1,
  });
  const vidro = new THREE.Mesh(new RoundedBoxGeometry(L, A, P, 8, 0.11), matVidro);
  vidro.position.y = 0.55; trofeu.add(vidro);

  // painel fosco por dentro (opaco: aparece através do vidro, com a refração nas bordas)
  const forma = new THREE.Shape();
  const r = 0.13, x = -PL / 2, y = -PA / 2;
  forma.moveTo(x + r, y); forma.lineTo(x + PL - r, y); forma.quadraticCurveTo(x + PL, y, x + PL, y + r);
  forma.lineTo(x + PL, y + PA - r); forma.quadraticCurveTo(x + PL, y + PA, x + PL - r, y + PA);
  forma.lineTo(x + r, y + PA); forma.quadraticCurveTo(x, y + PA, x, y + PA - r);
  forma.lineTo(x, y + r); forma.quadraticCurveTo(x, y, x + r, y);
  const geoFosco = new THREE.ShapeGeometry(forma, 12);
  const pos = geoFosco.attributes.position, uv = geoFosco.attributes.uv;
  for (let i = 0; i < pos.count; i++) uv.setXY(i, (pos.getX(i) + PL / 2) / PL, (pos.getY(i) + PA / 2) / PA);
  const [cFosco, xFosco] = tela(560, 735);
  const tFosco = textura(cFosco, aniso);
  const matFosco = new THREE.MeshStandardMaterial({ map: tFosco, roughness: 0.5, metalness: 0, side: THREE.DoubleSide,
    emissive: 0xffffff, emissiveMap: tFosco, emissiveIntensity: 0.3 });
  const fosco = new THREE.Mesh(geoFosco, matFosco); fosco.position.y = 0.55; trofeu.add(fosco);

  // gravação na frente e no verso (nítida: direto na face do vidro)
  const [cFrente, xFrente] = tela(1400, 1837);
  const [cVerso, xVerso] = tela(1000, 1312);
  const tFrente = textura(cFrente, aniso), tVerso = textura(cVerso, aniso);
  const matFrente = new THREE.MeshBasicMaterial({ map: tFrente, transparent: true, depthWrite: false, toneMapped: false });
  const matVerso = new THREE.MeshBasicMaterial({ map: tVerso, transparent: true, depthWrite: false, toneMapped: false });
  const frente = new THREE.Mesh(new THREE.PlaneGeometry(PL, PA), matFrente);
  frente.position.set(0, 0.55, P / 2 + 0.004); frente.renderOrder = 2; trofeu.add(frente);
  const verso = new THREE.Mesh(new THREE.PlaneGeometry(PL, PA), matVerso);
  verso.position.set(0, 0.55, -P / 2 - 0.004); verso.rotation.y = Math.PI; verso.renderOrder = 2; trofeu.add(verso);

  // brilho que varre o vidro
  const [cBrilho, xBrilho] = tela(256, 8);
  const gbr = xBrilho.createLinearGradient(0, 0, 256, 0);
  gbr.addColorStop(0.38, "rgba(255,255,255,0)"); gbr.addColorStop(0.5, "rgba(255,255,255,.9)"); gbr.addColorStop(0.62, "rgba(255,255,255,0)");
  xBrilho.fillStyle = gbr; xBrilho.fillRect(0, 0, 256, 8);
  const tBrilho = new THREE.CanvasTexture(cBrilho);
  tBrilho.center.set(0.5, 0.5); tBrilho.rotation = 0.45; tBrilho.repeat.set(0.5, 1);
  const matBrilho = new THREE.MeshBasicMaterial({ map: tBrilho, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, opacity: 0.26, toneMapped: false });
  const brilho = new THREE.Mesh(new THREE.PlaneGeometry(L - 0.2, A - 0.2), matBrilho);
  brilho.position.set(0, 0.55, P / 2 + 0.008); brilho.renderOrder = 3; trofeu.add(brilho);

  // medalha em relevo
  const matMetal = new THREE.MeshPhysicalMaterial({ color: 0xffffff, metalness: 1, roughness: 0.22, clearcoat: 1, clearcoatRoughness: 0.1, transparent: true });
  const matAro = new THREE.MeshPhysicalMaterial({ color: 0xffffff, metalness: 1, roughness: 0.15, transparent: true });
  const medalha = new THREE.Group();
  const moeda = new THREE.Mesh(new THREE.CylinderGeometry(0.3, 0.3, 0.09, 72), matMetal); moeda.rotation.x = Math.PI / 2; medalha.add(moeda);
  const aro = new THREE.Mesh(new THREE.TorusGeometry(0.3, 0.028, 16, 72), matAro); aro.position.z = 0.03; medalha.add(aro);
  const [cMedalha, xMedalha] = tela(256, 256);
  const tMedalha = textura(cMedalha, aniso);
  const face = new THREE.Mesh(new THREE.CircleGeometry(0.21, 48), new THREE.MeshBasicMaterial({ map: tMedalha, transparent: true, depthWrite: false, toneMapped: false }));
  face.position.z = 0.047; face.renderOrder = 4; medalha.add(face);
  medalha.position.set(0, 0.55 + PA / 2 - (165 / 1312) * PA, P / 2 + 0.03); trofeu.add(medalha);

  // parafusos nos quatro cantos, dos dois lados
  const matParafuso = new THREE.MeshStandardMaterial({ color: 0xdfe5e2, metalness: 1, roughness: 0.2, transparent: true });
  const geoParafuso = new THREE.SphereGeometry(0.05, 24, 16);
  for (const sx of [-1, 1]) for (const sy of [-1, 1]) for (const sz of [-1, 1]) {
    const p = new THREE.Mesh(geoParafuso, matParafuso);
    p.position.set(sx * (L / 2 - 0.17), 0.55 + sy * (A / 2 - 0.17), sz * (P / 2 - 0.005)); p.scale.z = 0.55; trofeu.add(p);
  }

  // base laqueada, friso de metal e a marca na frente e atrás
  const matBase = new THREE.MeshPhysicalMaterial({ color: 0x17402a, metalness: 0.1, roughness: 0.3, clearcoat: 1, clearcoatRoughness: 0.06, envMapIntensity: 0.55 });
  const base = new THREE.Mesh(new RoundedBoxGeometry(3.25, 0.5, 1.05, 6, 0.07), matBase); base.position.y = -1.32; trofeu.add(base);
  const friso = new THREE.Mesh(new RoundedBoxGeometry(3.29, 0.075, 1.09, 4, 0.03), matAro); friso.position.y = -1.045; trofeu.add(friso);
  const [cBase, xBase] = tela(1536, 200);
  const tBase = textura(cBase, aniso);
  const matMarca = new THREE.MeshBasicMaterial({ map: tBase, transparent: true, depthWrite: false, toneMapped: false });
  for (const s of [1, -1]) {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(2.7, 2.7 * (200 / 1536)), matMarca);
    m.position.set(0, -1.33, s * (0.525 + 0.003)); if (s < 0) m.rotation.y = Math.PI; m.renderOrder = 2; trofeu.add(m);
  }

  // faíscas
  const N = 70;
  const geoFaiscas = new THREE.BufferGeometry();
  const pf = new Float32Array(N * 3), fase = new Float32Array(N);
  for (let i = 0; i < N; i++) {
    const ang = Math.random() * Math.PI * 2, raio = 1.9 + Math.random() * 1.6;
    pf[i * 3] = Math.cos(ang) * raio; pf[i * 3 + 1] = -1.5 + Math.random() * 4.2; pf[i * 3 + 2] = Math.sin(ang) * raio; fase[i] = Math.random() * 10;
  }
  geoFaiscas.setAttribute("position", new THREE.BufferAttribute(pf, 3));
  const [cPonto, xPonto] = tela(64, 64);
  const gp = xPonto.createRadialGradient(32, 32, 0, 32, 32, 32);
  gp.addColorStop(0, "rgba(255,255,255,1)"); gp.addColorStop(0.25, "rgba(255,255,255,.7)"); gp.addColorStop(1, "rgba(255,255,255,0)");
  xPonto.fillStyle = gp; xPonto.fillRect(0, 0, 64, 64);
  const matFaiscas = new THREE.PointsMaterial({ map: new THREE.CanvasTexture(cPonto), size: 0.11, transparent: true, depthWrite: false,
    blending: THREE.AdditiveBlending, opacity: 0.9, toneMapped: false });
  const faiscas = new THREE.Points(geoFaiscas, matFaiscas); cena.add(faiscas);

  // ------------------------------------------------------------------------------------------------ nível
  let atual = inicial, pendente: EstadoPlaca | null = null;
  const aplicar = (e: EstadoPlaca) => {
    atual = e;
    const { nivel, bloqueada } = e;
    const c1 = bloqueada ? cinza(nivel.cor[1], 0.85) : new THREE.Color(nivel.cor[1]);
    const c0 = bloqueada ? cinza(nivel.cor[0], 0.85) : new THREE.Color(nivel.cor[0]);
    desenharFundo(xFundo, e); tFundo.needsUpdate = true;
    desenharFosco(xFosco, e); tFosco.needsUpdate = true;
    desenharFrente(xFrente, e); tFrente.needsUpdate = true;
    desenharVerso(xVerso, e, icone); tVerso.needsUpdate = true;
    desenharMedalha(xMedalha, nivel.icone); tMedalha.needsUpdate = true;
    desenharBase(xBase, icone, bloqueada ? "#9aa5a0" : nivel.cor[1] === "#AEB6C2" ? "#d6dbe2" : "#e2b33c"); tBase.needsUpdate = true;
    matVidro.attenuationColor = c0.clone().lerp(new THREE.Color(0xffffff), 0.35);
    matMetal.color = c1; matAro.color = c0.clone().lerp(c1, 0.4);
    matBase.color = bloqueada ? new THREE.Color(0x2a302d) : new THREE.Color(nivel.base[0]).lerp(new THREE.Color(nivel.base[1]), 0.55);
    matAnel.color = c1; contra.color = c1; borda.color = c0; passeio.color = c0;
    matFaiscas.color = c0; faiscas.visible = !bloqueada; brilho.visible = !bloqueada;
    matFosco.emissiveIntensity = bloqueada ? 0.2 : 0.3;
  };
  aplicar(inicial);

  // ------------------------------------------------------------------------------------------------ interação
  let giro = -0.5, velGiro = 0, elev = 0.14, arrastando = false, ultimoToque = -10, ux = 0, uy = 0;
  let troca = -1;                       // 0..1 enquanto vira para mostrar outra placa
  let entrada = 0;
  const descer = (ev: PointerEvent) => { arrastando = true; ux = ev.clientX; uy = ev.clientY; velGiro = 0; canvas.setPointerCapture(ev.pointerId); canvas.style.cursor = "grabbing"; };
  const mover = (ev: PointerEvent) => {
    if (!arrastando) return;
    const dx = ev.clientX - ux, dy = ev.clientY - uy; ux = ev.clientX; uy = ev.clientY;
    giro += dx * 0.009; velGiro = dx * 0.009 * 60;
    elev = Math.max(-0.12, Math.min(0.65, elev + dy * 0.004));
  };
  const soltar = () => { if (!arrastando) return; arrastando = false; ultimoToque = relogio.getElapsedTime(); canvas.style.cursor = "grab"; };
  canvas.style.cursor = "grab"; canvas.style.touchAction = "none";
  canvas.addEventListener("pointerdown", descer); canvas.addEventListener("pointermove", mover);
  canvas.addEventListener("pointerup", soltar); canvas.addEventListener("pointercancel", soltar);

  const ajustar = () => {
    const l = canvas.clientWidth || 1, a = canvas.clientHeight || 1;
    renderer.setSize(l, a, false);
    camera.aspect = l / a;
    // embaixo fica o texto da vitrine (~185 px): a cena sobe metade disso e encolhe para caber no que sobra
    livre = Math.max(0.5, 1 - RODAPE_PX / a);
    camera.setViewOffset(l, a, 0, Math.round(RODAPE_PX / 2), l, a);
    camera.updateProjectionMatrix();
  };
  const obs = new ResizeObserver(ajustar); obs.observe(canvas); ajustar();

  const relogio = new THREE.Clock();
  let quadro = 0, vivo = true, lento = 0;
  const passo = () => {
    if (!vivo) return;
    quadro = requestAnimationFrame(passo);
    const bruto = relogio.getDelta(), dt = Math.min(bruto, 0.1), t = relogio.getElapsedTime();
    // placa de vídeo fraca: se os quadros demoram (aba visível), baixa a nitidez uma vez para o giro ficar liso
    if (t > 1.5 && t < 12 && nitidez > 1 && !document.hidden) {
      lento = bruto > 0.045 && bruto < 0.5 ? lento + 1 : 0;
      if (lento > 25) { nitidez = 1; renderer.setPixelRatio(1); ajustar(); }
    }
    entrada = Math.min(1, entrada + dt / 1.1);
    const e3 = 1 - Math.pow(1 - entrada, 3);

    if (!arrastando) {
      giro += velGiro * dt;
      velGiro *= Math.pow(0.04, dt);                                    // inércia
      if (t - ultimoToque > 2.6 && Math.abs(velGiro) < 0.3) {           // parado: volta para a frente e balança de leve
        const frenteMaisPerto = Math.round(giro / (Math.PI * 2)) * Math.PI * 2;
        const alvo = frenteMaisPerto + (calmo ? -0.3 : Math.sin(t * 0.55) * 0.5);
        giro += (alvo - giro) * Math.min(1, dt * 1.6);
        elev += (0.14 - elev) * Math.min(1, dt * 1.2);
      }
    }
    let extra = (1 - e3) * -2.4, escala = 0.72 + 0.28 * e3;
    if (troca >= 0) {
      troca += dt / 0.85;
      if (troca >= 0.5 && pendente) { aplicar(pendente); pendente = null; }
      const k = Math.min(1, troca), s = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
      extra += s * Math.PI * 2; escala *= 1 - Math.sin(k * Math.PI) * 0.1;
      if (troca >= 1) troca = -1;
    }
    trofeu.rotation.y = giro + extra;
    trofeu.scale.setScalar(escala);
    trofeu.position.y = calmo ? 0 : Math.sin(t * 1.3) * 0.035;

    // câmera: enquadra pelo lado mais apertado da tela e sobe/desce com o arrasto
    const meio = THREE.MathUtils.degToRad(15);
    const d = Math.max(2.3 / (Math.tan(meio) * livre), 2.2 / (Math.tan(meio) * camera.aspect));
    camera.position.set(0, CENTRO_Y + Math.sin(elev) * d, Math.cos(elev) * d);
    camera.lookAt(0, CENTRO_Y, 0);

    passeio.position.set(Math.cos(t * 0.9) * 3.2, 1 + Math.sin(t * 0.7) * 1.4, 3 + Math.sin(t * 0.9) * 1.2);
    // brilho: atravessa a placa a cada ~5 s
    const ciclo = (t % 5) / 1.5;
    tBrilho.offset.x = ciclo < 1 && !calmo ? 0.95 - ciclo * 1.4 : 2;
    if (faiscas.visible && !calmo) {
      const p = geoFaiscas.attributes.position as THREE.BufferAttribute;
      for (let i = 0; i < N; i++) { let yy = p.getY(i) + dt * (0.1 + (i % 5) * 0.03); if (yy > 2.8) yy = -1.5; p.setY(i, yy); }
      p.needsUpdate = true;
      faiscas.rotation.y = t * 0.06;
      matFaiscas.opacity = 0.65 + Math.sin(t * 2.2) * 0.25;
    }
    renderer.render(cena, camera);
  };
  passo();

  return {
    definir: (e) => {
      if (e.nivel.chave === atual.nivel.chave && e.bloqueada === atual.bloqueada && e.faltam === atual.faltam && !pendente) return;
      pendente = e; if (troca < 0 || troca >= 0.5) troca = 0;
    },
    destruir: () => {
      vivo = false; cancelAnimationFrame(quadro); obs.disconnect();
      canvas.removeEventListener("pointerdown", descer); canvas.removeEventListener("pointermove", mover);
      canvas.removeEventListener("pointerup", soltar); canvas.removeEventListener("pointercancel", soltar);
      cena.traverse((o) => {
        const m = o as THREE.Mesh;
        m.geometry?.dispose?.();
        for (const mat of (Array.isArray(m.material) ? m.material : m.material ? [m.material] : []) as THREE.Material[]) {
          for (const v of Object.values(mat)) if (v instanceof THREE.Texture) v.dispose();
          mat.dispose();
        }
      });
      tFundo.dispose(); ambiente.dispose(); pmrem.dispose(); renderer.dispose();
    },
  };
}
