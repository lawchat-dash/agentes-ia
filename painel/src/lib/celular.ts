/*
 * Celular (27/12, pedido do dono): uma definição só de "estou no celular" para o painel inteiro.
 *  - vale em pé (até 820 px) e deitado: o iPhone deitado tem de 844 a 956 px de largura e menos de 500 de altura, e só
 *    pela largura ele caía no menu do computador;
 *  - a classe "celular" no <html> liga o estilo de celular (estilo-celular.css). Lá tudo começa com html.celular, então
 *    o computador continua igual;
 *  - com o teclado aberto entram a classe "teclado-aberto" e a variável --teclado (quanto dele cobre o rodapé da página).
 */
import { useSyncExternalStore } from "react";

export const CONSULTA_CELULAR = "(max-width: 820px), (max-width: 1024px) and (max-height: 500px) and (pointer: coarse)";
/** Deitado. Pela altura e não por "orientation": em pé, com o teclado aberto, o Android também diz que está deitado. */
const CONSULTA_DEITADO = "(min-width: 560px) and (max-height: 500px)";

const consulta = window.matchMedia(CONSULTA_CELULAR);
const deitado = window.matchMedia(CONSULTA_DEITADO);

export const estaNoCelular = (): boolean => consulta.matches;

function assinar(avisar: () => void) {
  consulta.addEventListener("change", avisar);
  return () => consulta.removeEventListener("change", avisar);
}
export const useCelular = (): boolean => useSyncExternalStore(assinar, estaNoCelular);

/** Aberto pelo ícone da tela inicial (tela cheia), e não numa aba do navegador. */
export const noAplicativo = (): boolean =>
  window.matchMedia("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true;

export const eIPhone = (): boolean => /iPhone|iPod/.test(navigator.userAgent);

const TECLADO_MINIMO = { emPe: 150, deitado: 110 };       // menos que isso é a barra do navegador indo e vindo

/** Chamada uma vez, antes de desenhar (entrada.tsx). */
export function prepararCelular() {
  const raiz = document.documentElement;
  const marcar = () => {
    raiz.classList.toggle("celular", consulta.matches);
    raiz.classList.toggle("deitado", consulta.matches && deitado.matches);
  };
  marcar();
  consulta.addEventListener("change", marcar);
  deitado.addEventListener("change", marcar);
  raiz.classList.toggle("no-app", noAplicativo());

  if (eIPhone()) {
    raiz.classList.add("iphone");
    // O iPhone dá zoom sozinho ao tocar num campo com letra menor que 16 px (a Helena tem um de 14, dentro da página
    // dela). Só no iPhone: lá a pessoa continua podendo ampliar com os dedos; no Android isto tiraria o zoom.
    const meta = document.querySelector<HTMLMetaElement>('meta[name="viewport"]');
    if (meta && !meta.content.includes("maximum-scale")) meta.content += ", maximum-scale=1";
  }
  // Sem um ouvinte de toque o Safari não aplica :active, e o botão não responde ao dedo.
  document.addEventListener("touchstart", () => undefined, { passive: true });

  acompanharTeclado(raiz);
}

function acompanharTeclado(raiz: HTMLElement) {
  const vista = window.visualViewport;
  if (!vista) return;
  let maior = 0;
  let larguraDoMaior = 0;
  const medir = () => {
    if (vista.scale > 1.05) return;                        // ampliado com os dedos: a conta não vale
    if (Math.abs(vista.width - larguraDoMaior) > 1) { larguraDoMaior = vista.width; maior = 0; }      // girou o aparelho
    maior = Math.max(maior, vista.height);
    // Sem um campo em foco (ou a conversa da Helena, que é outra página) não é teclado: é a janela que mudou de tamanho.
    const foco = document.activeElement;
    const escrevendo = Boolean(foco?.matches("input, textarea, select, iframe, [contenteditable]:not([contenteditable=false])"));
    const aberto = consulta.matches && escrevendo && maior - vista.height > (deitado.matches ? TECLADO_MINIMO.deitado : TECLADO_MINIMO.emPe);
    // No Android a página já encolhe sozinha (interactive-widget no index.html) e isto dá 0.
    const coberto = aberto ? Math.max(0, Math.round(window.innerHeight - vista.height)) : 0;
    raiz.style.setProperty("--teclado", `${coberto}px`);
    raiz.classList.toggle("teclado-aberto", aberto);
    if (!coberto) return;
    // O iPhone empurra a página para cima para mostrar o campo. Como ela acabou de encolher, volta ao lugar, e o campo
    // que ficou de fora rola para dentro da parte visível.
    if (vista.offsetTop > 0) window.scrollTo(0, 0);
    requestAnimationFrame(() => {
      const campo = document.activeElement as HTMLElement | null;
      if (!campo || campo === document.body || campo.tagName === "IFRAME") return;
      const r = campo.getBoundingClientRect();
      if (r.bottom > vista.height - 12 || r.top < 60) campo.scrollIntoView({ block: "center" });
    });
  };
  medir();
  vista.addEventListener("resize", medir);
}
