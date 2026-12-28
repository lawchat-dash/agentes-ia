import { useEffect, useRef, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Ellipsis } from "lucide-react";
import { MANTER_ROLAGEM, telaDoCelular } from "./telas";

export interface AbaCelular { chave: string; rotulo: string; icone: ReactNode; raiz: string; dentro: RegExp }

/**
 * Barra de baixo do celular, no lugar do menu do topo do computador. Cada aba lembra a última tela aberta nela (quem
 * estava em Erros e foi a Contas volta para Erros); tocar na aba acesa volta para a primeira tela ou sobe a página.
 */
export function BarraCelular({ abas, conta, maisAberto, aoAbrirMais }: {
  abas: AbaCelular[]; conta: string; maisAberto: boolean; aoAbrirMais: () => void;
}) {
  const { pathname, search } = useLocation();
  const navegar = useNavigate();
  const ativa = abas.find((a) => a.dentro.test(pathname));
  const ultimas = useRef<{ conta: string; telas: Record<string, string> }>({ conta, telas: {} });
  if (ultimas.current.conta !== conta) ultimas.current = { conta, telas: {} };       // outra conta: começa do zero
  useEffect(() => {
    if (ativa) ultimas.current.telas[ativa.chave] = pathname + (search.includes("lead=") ? "" : search);
  }, [ativa, pathname, search]);

  const tocar = (a: AbaCelular) => {
    if (a !== ativa) { navegar(ultimas.current.telas[a.chave] ?? a.raiz, { state: MANTER_ROLAGEM }); return; }
    if (telaDoCelular(pathname).acima) { navegar(a.raiz, { state: MANTER_ROLAGEM }); return; }
    document.querySelector(".lc-conteudo > .scroll")?.scrollTo({ top: 0, behavior: "smooth" });
  };
  return (
    <nav className="cel-barra" aria-label="Menu">
      {abas.map((a) => (
        <button key={a.chave} type="button" className={`cel-aba${a === ativa ? " on" : ""}`} aria-current={a === ativa ? "page" : undefined} onClick={() => tocar(a)}>
          {a.icone}<span>{a.rotulo}</span>
        </button>
      ))}
      <button type="button" className={`cel-aba${!ativa ? " on" : ""}`} aria-haspopup="dialog" aria-expanded={maisAberto} onClick={aoAbrirMais}>
        <Ellipsis className="i" /><span>Mais</span>
      </button>
    </nav>
  );
}
