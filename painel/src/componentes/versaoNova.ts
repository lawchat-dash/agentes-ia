// Painel aberto o dia todo: como saber que saiu uma versão nova e trocar para ela sem atrapalhar.
import { useEffect, useState } from "react";

const ARQUIVO_DO_PAINEL = /\/assets\/index-[\w-]+\.js/;

/** true quando saiu uma versão nova. Confere a cada minuto qual é o arquivo principal do index.html. */
export function useTemVersaoNova(): boolean {
  const [nova, setNova] = useState(false);
  useEffect(() => {
    const atual = [...document.scripts].map((x) => x.src.match(ARQUIVO_DO_PAINEL)?.[0]).find(Boolean);
    if (!atual) return;                                      // desenvolvimento: não há arquivo com versão no nome
    const t = window.setInterval(async () => {
      try {
        const publicada = (await (await fetch("/", { cache: "no-store" })).text()).match(ARQUIVO_DO_PAINEL)?.[0];
        if (publicada && publicada !== atual) setNova(true);
      } catch { /* sem conexão ou servidor reiniciando: tenta no próximo minuto */ }
    }, 60_000);
    return () => window.clearInterval(t);
  }, []);
  return nova;
}

/** Tempo real: recarrega sozinho quando sai uma versão nova (nunca com a conversa aberta, para não cortar um áudio). */
export function useVersaoNova(ocupado: boolean) {
  const nova = useTemVersaoNova();
  useEffect(() => { if (nova && !ocupado) window.location.reload(); }, [nova, ocupado]);
}

const LONGE_MS = 10 * 60_000;

/** Atendimento: a pessoa pode estar escrevendo para um lead. Só recarrega sozinho com a aba escondida há 10 minutos; antes
 *  disso, devolve true e a tela mostra o botão "Atualizar". */
export function useAtualizarSemAtrapalhar(): boolean {
  const nova = useTemVersaoNova();
  useEffect(() => {
    if (!nova) return;
    let t = 0;
    const conferir = () => {
      window.clearTimeout(t);
      if (document.hidden) t = window.setTimeout(() => window.location.reload(), LONGE_MS);
    };
    conferir();
    document.addEventListener("visibilitychange", conferir);
    return () => { window.clearTimeout(t); document.removeEventListener("visibilitychange", conferir); };
  }, [nova]);
  return nova;
}
