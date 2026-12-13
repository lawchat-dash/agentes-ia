// 13/12 (dono): telas do superadmin que andam juntas viram um item só no menu, com abas dentro.
// Monitoramento = Status, Erros da IA, Execuções e Logs. Produtos = Catálogo e Modelos de agente.
import type { ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import "../telas/financeiro.css";

export type Aba = { para: string; rotulo: string };

export const ABAS_MONITORAMENTO: Aba[] = [
  { para: "/admin/status", rotulo: "Status" },
  { para: "/admin/erros", rotulo: "Erros da IA" },
  { para: "/admin/execucoes", rotulo: "Execuções" },
  { para: "/admin/logs", rotulo: "Logs" },
];

export const ABAS_PRODUTOS: Aba[] = [
  { para: "/admin/produtos", rotulo: "Catálogo de produtos" },
  { para: "/admin/modelos", rotulo: "Modelos de agente" },
];

/** A tela com a faixa de abas do grupo por cima. A aba acesa é a do endereço (também nas subpáginas, ex.: /admin/execucoes/:id). */
export function ComAbas({ abas, children }: { abas: Aba[]; children: ReactNode }) {
  const { pathname } = useLocation();
  return (
    <>
      <div className="seg abas-grupo" role="tablist" style={{ marginBottom: 16 }}>
        {abas.map((a) => {
          const on = pathname === a.para || pathname.startsWith(a.para + "/");
          return <NavLink key={a.para} to={a.para} role="tab" aria-selected={on} className={on ? "on" : ""}>{a.rotulo}</NavLink>;
        })}
      </div>
      {children}
    </>
  );
}
