/*
 * Folha: no celular toda janela sobe de baixo e fecha arrastando para baixo, como no iPhone. Aqui fica só o gesto e a
 * saída; o desenho está em estilo-celular.css. Serve ao Modal (componentes/ui.tsx), às janelas do Radix
 * (components/ui/dialog.tsx), ao sino e à Folha (componentes/celular/Folha.tsx).
 */
import { estaNoCelular } from "./celular";

const DISTANCIA_PARA_FECHAR = 110;      // px
const IMPULSO_PARA_FECHAR = 0.5;        // px por ms: um peteleco curto também fecha
const SAIDA_MS = 220;

const semMovimento = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** O que rola para baixo dentro da janela, a partir de onde o dedo tocou. */
function rolavelDe(alvo: HTMLElement, folha: HTMLElement): HTMLElement | null {
  for (let el: HTMLElement | null = alvo; el; el = el === folha ? null : el.parentElement) {
    if (el.scrollHeight > el.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(el).overflowY)) return el;
  }
  return null;
}

/** Quem usa o dedo para outra coisa: controle deslizante, texto grande, mapa, gráfico. */
const SEM_ARRASTE = 'input[type="range"], textarea, canvas, [role="slider"], [contenteditable="true"], [data-sem-arraste]';

/**
 * Liga o arrastar para fechar numa janela (só no celular). Devolve a função que desliga.
 */
export function ligarArraste(folha: HTMLElement, fechar: () => void): () => void {
  if (!estaNoCelular()) return () => undefined;
  let inicioX = 0, inicioY = 0, inicio = 0, desceu = 0;
  let rolavel: HTMLElement | null = null;
  let estado: "parado" | "decidindo" | "arrastando" | "solto" = "parado";
  let volta = 0;

  const tocou = (e: TouchEvent) => {
    if (e.touches.length !== 1 || (e.target as HTMLElement).closest(SEM_ARRASTE)) { estado = "solto"; return; }
    inicioX = e.touches[0].clientX; inicioY = e.touches[0].clientY; inicio = performance.now(); desceu = 0;
    rolavel = rolavelDe(e.target as HTMLElement, folha);
    estado = "decidindo";
  };
  const moveu = (e: TouchEvent) => {
    if (estado === "solto" || estado === "parado") return;
    const dx = e.touches[0].clientX - inicioX, dy = e.touches[0].clientY - inicioY;
    if (estado === "decidindo") {
      // Só puxa a janela quem vai para baixo com o conteúdo já no começo; o resto é rolagem normal.
      if (!dx && !dy) return;
      if (dy <= 0 || Math.abs(dx) > dy || (rolavel && rolavel.scrollTop > 0)) { estado = "solto"; return; }
      if (e.cancelable) e.preventDefault();                  // o Safari só deixa segurar a rolagem desde o primeiro movimento
      if (dy < 6) return;
      estado = "arrastando"; inicioY = e.touches[0].clientY; inicio = performance.now();
      window.clearTimeout(volta);
      folha.style.transition = "none"; folha.style.animation = "none";
      return;
    }
    if (e.cancelable) e.preventDefault();
    desceu = Math.max(0, dy);
    folha.style.transform = `translateY(${desceu}px)`;
  };
  const soltou = () => {
    const arrastava = estado === "arrastando";
    estado = "parado";
    if (!arrastava) return;
    const impulso = desceu / Math.max(1, performance.now() - inicio);
    folha.style.transition = `transform ${SAIDA_MS}ms cubic-bezier(.32, .72, 0, 1)`;
    if (desceu < DISTANCIA_PARA_FECHAR && !(impulso > IMPULSO_PARA_FECHAR && desceu > 24)) { voltar(); return; }
    folha.style.transform = "translateY(100%)";
    volta = window.setTimeout(() => {
      folha.style.visibility = "hidden";
      fechar();
      // Quem abriu não deixou fechar (ex.: ainda salvando): volta a aparecer.
      volta = window.setTimeout(() => {
        if (!folha.isConnected || folha.dataset.state === "closed") return;
        folha.style.visibility = "";
        voltar();
      }, 600);
    }, SAIDA_MS - 40);
  };
  const voltar = () => {
    folha.style.transform = "";
    volta = window.setTimeout(() => { folha.style.transition = ""; }, SAIDA_MS + 40);
  };

  folha.addEventListener("touchstart", tocou, { passive: true });
  folha.addEventListener("touchmove", moveu, { passive: false });
  folha.addEventListener("touchend", soltou);
  folha.addEventListener("touchcancel", soltou);
  // Voltar do Android fecha a janela em vez de sair da tela.
  const Vigia = (window as { CloseWatcher?: new () => { onclose: (() => void) | null; destroy: () => void } }).CloseWatcher;
  let vigia: { onclose: (() => void) | null; destroy: () => void } | null = null;
  try { if (Vigia) { vigia = new Vigia(); vigia.onclose = fechar; } } catch { /* navegador sem isso: o voltar age como antes */ }

  return () => {
    window.clearTimeout(volta);
    folha.removeEventListener("touchstart", tocou);
    folha.removeEventListener("touchmove", moveu);
    folha.removeEventListener("touchend", soltou);
    folha.removeEventListener("touchcancel", soltou);
    vigia?.destroy();
  };
}

/**
 * A janela já saiu da página (quem abriu parou de desenhá-la): põe de volta só para descer e sumir. Sem isto ela
 * desaparecia de uma vez. `fundo` é a janela com o véu por trás.
 */
export function sairComoFolha(fundo: HTMLElement, folha: HTMLElement) {
  if (!estaNoCelular() || semMovimento()) return;
  const rolagens = Array.from(folha.querySelectorAll<HTMLElement>("*")).filter((el) => el.scrollTop > 0).map((el) => [el, el.scrollTop] as const);
  queueMicrotask(() => {
    if (fundo.isConnected) return;
    fundo.inert = true;
    fundo.style.pointerEvents = "none";
    fundo.classList.add("saindo");
    document.body.appendChild(fundo);
    for (const [el, topo] of rolagens) el.scrollTop = topo;
    window.setTimeout(() => fundo.remove(), SAIDA_MS + 20);
  });
}
