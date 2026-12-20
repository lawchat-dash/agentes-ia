import { useEffect } from "react";
import { Link } from "react-router-dom";
import { useCarregar } from "./ui";

/** Estado da carteira para o topo (aviso de IA pausada e pílula do saldo). O topo não desmonta ao trocar de tela: sem
 *  atualizar sozinho, o aviso não aparecia quando o saldo acabava durante o dia e não sumia depois da recarga. Confere a
 *  cada minuto com a aba visível, ao voltar para ela e quando uma recarga entra ("agentesia:saldo"). */
export function useEstadoCarteira<T>(escritorio: string) {
  const estado = useCarregar<T>("/carteira/estado", [escritorio]);
  const { recarregar } = estado;
  useEffect(() => {
    const conferir = () => { if (document.visibilityState === "visible") void recarregar(); };
    const t = window.setInterval(conferir, 60_000);
    document.addEventListener("visibilitychange", conferir);
    window.addEventListener("agentesia:saldo", conferir);
    return () => { window.clearInterval(t); document.removeEventListener("visibilitychange", conferir); window.removeEventListener("agentesia:saldo", conferir); };
  }, [recarregar]);
  return estado;
}

/** Faixa no topo de todas as telas quando a IA do escritório está pausada por falta de saldo (todos os papéis veem). */
export function AvisoSaldo({ escritorio, podeGerir }: { escritorio: string; podeGerir: boolean }) {
  const { dados } = useEstadoCarteira<{ bloqueado: boolean; pode_pedir_recarga?: boolean }>(escritorio);
  if (!dados?.bloqueado) return null;
  return (
    <div role="alert" style={{ background: "var(--bad-bg, #fdecea)", color: "var(--bad, #a61b1b)", padding: "10px 16px", fontSize: 14,
      display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", borderBottom: "1px solid var(--line, #f3c2bd)" }}>
      <b>A IA está pausada: o saldo acabou.</b>
      <span>As mensagens novas ficam com a equipe na LawChat. Ela volta sozinha quando entrar crédito.</span>
      {podeGerir && dados.pode_pedir_recarga && <Link to="/consumo" className="btn pri" style={{ marginLeft: "auto" }}>Recarregar</Link>}
    </div>
  );
}
