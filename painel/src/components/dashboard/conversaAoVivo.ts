// Conversa do lead que se atualiza sozinha enquanto a janela está aberta (dono, 11/12: "sempre pegar o contexto mais
// recente"). Usada na conferência da Equipe × IA e no popup dos defeitos do Placar.
import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { api } from "../../api";

export const CONVERSA_A_CADA_MS = 10_000;

export interface MensagemDaConversa { autor: string; tipo: string; texto: string | null; url_midia: string | null; enviada_em: string | null }

/** Busca `/equipe-ia/conversa/:id` na abertura e a cada 10 s (só com a aba visível; volta a buscar ao voltar para ela). */
export function useConversaAoVivo(idLead: string) {
  const [mensagens, setMensagens] = useState<MensagemDaConversa[] | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  useEffect(() => {
    let vivo = true;
    setMensagens(null);
    setErro(null);
    const ler = async () => {
      try {
        const r = await api<{ mensagens: MensagemDaConversa[] }>(`/equipe-ia/conversa/${idLead}`);
        if (!vivo) return;
        // Nada mudou: mantém a mesma lista (sem redesenhar nem mexer na rolagem).
        setMensagens((antes) => (antes && mesmaConversa(antes, r.mensagens) ? antes : r.mensagens));
        setErro(null);
      } catch (e) {
        if (vivo) setErro(e instanceof Error ? e.message : "Não deu para abrir a conversa.");
      }
    };
    void ler();
    const t = window.setInterval(() => { if (!document.hidden) void ler(); }, CONVERSA_A_CADA_MS);
    const aoVoltar = () => { if (!document.hidden) void ler(); };
    document.addEventListener("visibilitychange", aoVoltar);
    return () => { vivo = false; window.clearInterval(t); document.removeEventListener("visibilitychange", aoVoltar); };
  }, [idLead]);
  return { mensagens, erro };
}

function mesmaConversa(a: MensagemDaConversa[], b: MensagemDaConversa[]): boolean {
  if (a.length !== b.length) return false;
  const ua = a[a.length - 1], ub = b[b.length - 1];
  return !ua || (ua.enviada_em === ub.enviada_em && ua.texto === ub.texto && ua.url_midia === ub.url_midia);
}

/**
 * Rolagem da caixa da conversa: na 1ª carga vai até `alvo()` (o elemento a mostrar; sem alvo, o fim). Nas atualizações
 * só acompanha as mensagens novas se quem lê já estava no fim; senão não mexe (não tira a pessoa de onde está lendo).
 */
export function useRolagemDaConversa(caixa: RefObject<HTMLDivElement | null>, mensagens: unknown[] | null,
                                     alvo: () => HTMLElement | null) {
  const rolou = useRef(false);
  const noFim = useRef(true);
  const alvoAgora = useRef(alvo);
  alvoAgora.current = alvo;
  const aoRolar = useCallback(() => {
    const el = caixa.current;
    if (el) noFim.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
  }, [caixa]);
  useEffect(() => {
    if (mensagens == null) { rolou.current = false; noFim.current = true; return; }   // outro lead: rola de novo
    const el = caixa.current;
    if (!el || !mensagens.length) return;
    if (!rolou.current) {
      rolou.current = true;
      const no = alvoAgora.current();
      el.scrollTop = no ? Math.max(0, no.offsetTop - el.clientHeight / 3) : el.scrollHeight;
    } else if (noFim.current) {
      el.scrollTop = el.scrollHeight;
    }
    aoRolar();
  }, [caixa, mensagens, aoRolar]);
  return aoRolar;
}
