import { useState, type ReactNode } from "react";
import { Search, SlidersHorizontal, X } from "lucide-react";
import { useCelular } from "@/lib/celular";
import { Folha } from "./Folha";

/**
 * Filtros de uma tela. No computador ficam como sempre, soltos na página; no celular viram um botão "Filtros" que abre
 * uma folha com os mesmos campos, para o primeiro número da tela não ficar embaixo de cinco caixas.
 * `ativos`: quantos estão diferentes do padrão (aparece no botão). `resumo`: o que está escolhido, em poucas palavras.
 */
export function Filtros({ ativos = 0, resumo, aoLimpar, titulo = "Filtros", soIcone, children }: {
  ativos?: number; resumo?: ReactNode; aoLimpar?: () => void; titulo?: string; soIcone?: boolean; children: ReactNode;
}) {
  const celular = useCelular();
  const [aberta, setAberta] = useState(false);
  if (!celular) return <>{children}</>;
  return (
    <>
      <button type="button" className={`cel-filtros${soIcone ? " so-icone" : ""}${ativos ? " tem" : ""}`} onClick={() => setAberta(true)} aria-haspopup="dialog"
        aria-label={`${titulo}${ativos ? `: ${ativos} ligado${ativos > 1 ? "s" : ""}` : ""}`}>
        <SlidersHorizontal aria-hidden />{!soIcone && <span className="cel-filtros-t">{resumo ?? titulo}</span>}{ativos > 0 && <b>{ativos}</b>}
      </button>
      <Folha aberta={aberta} aoFechar={() => setAberta(false)} titulo={titulo} classe="cel-folha-filtros"
        rodape={<>{aoLimpar && <button type="button" className="btn" disabled={!ativos} onClick={aoLimpar}>Limpar</button>}
          <button type="button" className="btn pri" onClick={() => setAberta(false)}>Ver resultado</button></>}>
        <div className="cel-filtros-campos">{children}</div>
      </Folha>
    </>
  );
}

/** Campo de busca do celular, com o X de limpar. `acao`: um botão ao lado (o de filtros). */
export function BuscaCelular({ valor, aoMudar, dica, acao }: { valor: string; aoMudar: (v: string) => void; dica: string; acao?: ReactNode }) {
  return (
    <div className="cel-busca-linha">
      <label className="cel-busca">
        <Search aria-hidden />
        <input type="search" value={valor} onChange={(e) => aoMudar(e.target.value)} placeholder={dica} aria-label={dica} enterKeyHint="search"
          onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />
        {valor && <button type="button" onClick={() => aoMudar("")} aria-label="Limpar busca"><X aria-hidden /></button>}
      </label>
      {acao}
    </div>
  );
}

/** Escolha curta (2 a 4 opções) em segmentos, como no iPhone. */
export function Segmentos<T extends string>({ opcoes, valor, aoMudar, rotulo }: {
  opcoes: { valor: T; rotulo: string }[]; valor: T; aoMudar: (v: NoInfer<T>) => void; rotulo: string;
}) {
  return (
    <div className="cel-seg" role="group" aria-label={rotulo}>
      {opcoes.map((o) => <button key={o.valor} type="button" className={o.valor === valor ? "on" : ""} aria-pressed={o.valor === valor} onClick={() => aoMudar(o.valor)}>{o.rotulo}</button>)}
    </div>
  );
}
