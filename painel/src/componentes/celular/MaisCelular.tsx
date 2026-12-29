import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { ChevronRight, LogOut, Search, X } from "lucide-react";
import { Folha } from "./Folha";
import { InstalarApp } from "./InstalarApp";
import { NotificacoesCelular } from "./NotificacoesCelular";

export interface LinhaMais { para: string; rotulo: string; icone: ReactNode; aoTocar?: () => void }
export interface GrupoMais { titulo?: string; linhas: LinhaMais[] }

const semAcento = (t: string) => t.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");

/** "Mais": o menu inteiro numa folha, com busca, a conta da pessoa e o Sair. */
export function MaisCelular({ aberto, aoFechar, grupos, pessoa, aoSair }: {
  aberto: boolean; aoFechar: () => void; grupos: GrupoMais[]; aoSair: () => void;
  pessoa: { nome: string; papel: string; email: string | null; foto: ReactNode } | null;
}) {
  const navegar = useNavigate();
  const { pathname } = useLocation();
  const [busca, setBusca] = useState("");
  useEffect(() => { if (!aberto) setBusca(""); }, [aberto]);
  const achados = useMemo(() => {
    const t = semAcento(busca.trim());
    if (!t) return grupos;
    return grupos.map((g) => ({ ...g, linhas: g.linhas.filter((l) => semAcento(`${l.rotulo} ${g.titulo ?? ""}`).includes(t)) })).filter((g) => g.linhas.length > 0);
  }, [grupos, busca]);
  const ir = (l: LinhaMais) => { aoFechar(); if (l.aoTocar) l.aoTocar(); else navegar(l.para); };
  return (
    <Folha aberta={aberto} aoFechar={aoFechar} titulo="Mais" cheia classe="cel-mais">
      <label className="cel-busca">
        <Search aria-hidden />
        <input type="search" value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar tela" aria-label="Buscar tela" enterKeyHint="go"
          onKeyDown={(e) => { if (e.key === "Enter" && achados[0]) ir(achados[0].linhas[0]); }} />
        {busca && <button type="button" onClick={() => setBusca("")} aria-label="Limpar busca"><X aria-hidden /></button>}
      </label>
      {achados.length === 0 && <p className="cel-mais-vazio">Nenhuma tela com esse nome.</p>}
      {achados.map((g, i) => (
        <section key={g.titulo ?? i} className="cel-grupo">
          {g.titulo && <h3>{g.titulo}</h3>}
          <ul>
            {g.linhas.map((l) => {
              const on = pathname === l.para;
              return (
                <li key={l.para + l.rotulo}>
                  <button type="button" className={`cel-linha${on ? " on" : ""}`} aria-current={on ? "page" : undefined} onClick={() => ir(l)}>
                    <span className="cel-linha-ic">{l.icone}</span><span className="cel-linha-t">{l.rotulo}</span><ChevronRight className="cel-linha-seta" aria-hidden />
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
      {!busca && <><NotificacoesCelular /><InstalarApp /></>}
      {pessoa && !busca && (
        <section className="cel-grupo cel-pessoa">
          <div className="cel-pessoa-quem">
            {pessoa.foto}
            <span><b>{pessoa.nome}</b><small>{pessoa.papel}</small>{pessoa.email && <small>{pessoa.email}</small>}</span>
          </div>
          <button type="button" className="cel-linha cel-sair" onClick={aoSair}>
            <span className="cel-linha-ic"><LogOut aria-hidden /></span><span className="cel-linha-t">Sair da conta</span>
          </button>
        </section>
      )}
    </Folha>
  );
}
