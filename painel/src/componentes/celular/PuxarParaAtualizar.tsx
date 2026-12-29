import { useEffect, useRef, useState, type RefObject } from "react";
import { RefreshCw } from "lucide-react";
import { atualizarTela } from "@/lib/atualizar";

const PUXAR_ATE = 60;                         // px da bolinha: daqui para baixo, soltar atualiza
const PARADA_DEMAIS_MS = 3 * 60_000;
/** Quem usa o dedo para outra coisa: mapa do Tempo real, controle deslizante, texto grande. */
const SEM_PUXAR = 'input[type="range"], textarea, canvas, .tr, [contenteditable="true"], [data-sem-arraste]';
const espera = (ms: number) => new Promise((r) => window.setTimeout(r, ms));

/**
 * Celular: puxar a tela para baixo busca os dados de novo, e voltar ao aplicativo depois de alguns minutos também.
 * Depois que a pessoa mexeu num campo, nada disso roda: buscar de novo apagaria o que ela ainda não salvou.
 */
export function PuxarParaAtualizar({ rolagem, tela }: { rolagem: RefObject<HTMLElement>; tela: string }) {
  const bola = useRef<HTMLDivElement>(null);
  const [buscando, setBuscando] = useState(false);
  const mexeu = useRef(false);
  useEffect(() => { mexeu.current = false; }, [tela]);

  useEffect(() => {
    const area = rolagem.current, el = bola.current;
    if (!area || !el) return;
    let x0 = 0, y0 = 0, puxou = 0, ocupado = false, saiuEm = 0;
    let estado: "parado" | "decidindo" | "puxando" = "parado";
    const mostrar = (px: number, solto = false) => {
      el.style.transition = solto ? "transform .28s cubic-bezier(.32, .72, 0, 1), opacity .28s" : "none";
      el.style.transform = `translate(-50%, ${px}px)`;
      el.style.opacity = String(Math.min(1, px / 36));
      el.style.setProperty("--giro", `${px * 3.6}deg`);
    };
    const atualizar = async () => {
      ocupado = true; setBuscando(true); mostrar(PUXAR_ATE, true);
      await Promise.all([Promise.race([atualizarTela(), espera(12_000)]), espera(600)]);
      ocupado = false; setBuscando(false); mostrar(0, true);
    };

    const tocou = (e: TouchEvent) => {
      estado = "parado";
      if (ocupado || mexeu.current || e.touches.length !== 1 || area.scrollTop > 0) return;
      const alvo = e.target as HTMLElement;
      if (alvo.closest(SEM_PUXAR)) return;
      for (let p: HTMLElement | null = alvo; p && p !== area; p = p.parentElement) if (p.scrollTop > 0) return;      // lista rolando dentro da tela
      x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; puxou = 0; estado = "decidindo";
    };
    const moveu = (e: TouchEvent) => {
      if (estado === "parado") return;
      const dx = e.touches[0].clientX - x0, dy = e.touches[0].clientY - y0;
      if (estado === "decidindo") {
        if (!dx && !dy) return;
        if (dy <= 0 || Math.abs(dx) > dy) { estado = "parado"; return; }
        if (e.cancelable) e.preventDefault();                // o Safari só deixa segurar a rolagem desde o primeiro movimento
        if (dy < 8) return;
        estado = "puxando";
      }
      if (e.cancelable) e.preventDefault();
      const antes = puxou;
      puxou = 110 * (1 - Math.exp(-Math.max(0, dy - 8) / 150));      // vai ficando pesado
      if (antes < PUXAR_ATE && puxou >= PUXAR_ATE) navigator.vibrate?.(8);
      mostrar(puxou);
    };
    const soltou = () => {
      if (estado !== "puxando") { estado = "parado"; return; }
      estado = "parado";
      if (puxou >= PUXAR_ATE) void atualizar(); else mostrar(0, true);
    };
    const digitou = (e: Event) => { if (!(e.target as HTMLElement).closest?.('[type="search"], .cel-busca')) mexeu.current = true; };
    const mudou = () => {
      if (document.hidden) { saiuEm = Date.now(); return; }
      const parada = saiuEm > 0 && Date.now() - saiuEm > PARADA_DEMAIS_MS;
      saiuEm = 0;
      if (parada && !ocupado && !mexeu.current) void atualizarTela();
    };

    area.addEventListener("touchstart", tocou, { passive: true });
    area.addEventListener("touchmove", moveu, { passive: false });
    area.addEventListener("touchend", soltou);
    area.addEventListener("touchcancel", soltou);
    area.addEventListener("input", digitou);
    document.addEventListener("visibilitychange", mudou);
    return () => {
      area.removeEventListener("touchstart", tocou);
      area.removeEventListener("touchmove", moveu);
      area.removeEventListener("touchend", soltou);
      area.removeEventListener("touchcancel", soltou);
      area.removeEventListener("input", digitou);
      document.removeEventListener("visibilitychange", mudou);
    };
  }, [rolagem]);

  return (
    <div className="cel-puxar"><div ref={bola} className={`cel-puxar-bola${buscando ? " buscando" : ""}`} role="status">
      <RefreshCw aria-hidden />{buscando && <span className="cel-so-leitor">Atualizando</span>}
    </div></div>
  );
}
