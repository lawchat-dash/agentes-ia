import type { ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";

export interface SecaoCelular { para: string; rotulo: string; icone?: ReactNode }

/** As telas irmãs de uma aba (CRM, Relatórios, Monitoramento), numa faixa parada embaixo do topo. A mesma cara da faixa do Atendimento. */
export function FaixaCelular({ secoes, rotulo }: { secoes: SecaoCelular[]; rotulo: string }) {
  const { pathname } = useLocation();
  return (
    <nav className="cel-faixa" aria-label={rotulo}>
      {secoes.map((s) => {
        const on = pathname === s.para || pathname.startsWith(`${s.para}/`);
        return <Link key={s.para} to={s.para} className={on ? "on" : ""} aria-current={on ? "page" : undefined}>{s.icone}{s.rotulo}</Link>;
      })}
    </nav>
  );
}
