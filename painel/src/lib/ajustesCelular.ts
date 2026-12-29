/*
 * Celular: três ajustes que valem para qualquer tela, sem mexer nela.
 *  - tabela (.lst ou .densa) vira cartão: cada célula ganha o nome da coluna em data-rotulo, e o estilo mostra ao lado do valor;
 *  - faixa de abas que corre para o lado: a aba aberta fica à vista;
 *  - os painéis do Atendimento (.aov-pop-lado) fecham arrastando para baixo, como as outras folhas.
 * Devolve a função que desliga.
 */
import { ligarArraste } from "./folha";

const FAIXAS = ".seg, .tabs, .cel-faixa, .aov-trilho, .aov-pop-lado-abas";

export function ajustarConteudo(): () => void {
  const abertas = new WeakMap<Element, { aba: Element; largura: number }>();
  const mexidas = new WeakSet<Element>();                    // a pessoa já correu a faixa com o dedo: só a troca de aba a move
  const paineis = new WeakSet<Element>();
  let quadro = 0;
  const ajustar = () => {
    quadro = 0;
    for (const tabela of document.querySelectorAll<HTMLTableElement>(".lst:not(.tabela-larga) > table, .densa table")) {
      const cabecalho = tabela.tHead?.rows[tabela.tHead.rows.length - 1];
      const nomes = Array.from(cabecalho?.cells ?? []).flatMap((th) => Array<string>(th.colSpan).fill((th.textContent ?? "").trim()));
      if (!nomes.length) continue;
      for (const corpo of tabela.tBodies) for (const linha of corpo.rows) {
        let coluna = 0;
        for (const celula of linha.cells) {
          const nome = celula.colSpan > 1 ? "" : nomes[coluna] ?? "";
          coluna += celula.colSpan;
          if (nome) { if (celula.dataset.rotulo !== nome) celula.dataset.rotulo = nome; }
          else if (celula.dataset.rotulo) delete celula.dataset.rotulo;
        }
      }
    }
    for (const painel of document.querySelectorAll<HTMLElement>("body > .aov-pop-lado")) {
      if (paineis.has(painel)) continue;
      paineis.add(painel);
      ligarArraste(painel, () => painel.querySelector<HTMLElement>("header [aria-label='Fechar']")?.click());
    }
    for (const faixa of document.querySelectorAll<HTMLElement>(FAIXAS)) {
      const aba = faixa.querySelector<HTMLElement>(".on, .active, [aria-selected='true'], [aria-pressed='true']");
      const antes = abertas.get(faixa), largura = faixa.scrollWidth;
      if (!aba || largura <= faixa.clientWidth || (antes?.aba === aba && (antes.largura === largura || mexidas.has(faixa)))) continue;
      const trocou = Boolean(antes && antes.aba !== aba);
      abertas.set(faixa, { aba, largura });
      const f = faixa.getBoundingClientRect(), a = aba.getBoundingClientRect();
      faixa.scrollTo({ left: faixa.scrollLeft + a.left - f.left - (f.width - a.width) / 2, behavior: trocou ? "smooth" : "auto" });
    }
  };
  const pedir = () => { if (!quadro) quadro = requestAnimationFrame(ajustar); };
  const tocou = (e: Event) => { if ((e.target as HTMLElement).closest?.(FAIXAS)) window.setTimeout(pedir, 30); };
  const correu = (e: Event) => { const faixa = (e.target as HTMLElement).closest?.(FAIXAS); if (faixa) mexidas.add(faixa); };
  const mudou = new MutationObserver(pedir);
  mudou.observe(document.body, { childList: true, subtree: true });
  document.addEventListener("click", tocou);
  document.addEventListener("touchmove", correu, { passive: true });
  pedir();
  return () => {
    cancelAnimationFrame(quadro);
    mudou.disconnect();
    document.removeEventListener("click", tocou);
    document.removeEventListener("touchmove", correu);
  };
}
