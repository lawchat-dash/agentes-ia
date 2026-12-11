// Painel inicial: "Continue a ativação" para quem deixou uma ativação guiada pela metade (pedido do dono, 07/12).
// Visual do desenho design-novo/jornada/guia-ativacao.html (TELAS[12], "guia pausado"): faixa branca com borda laranja à
// esquerda, a trilha dos 6 passos e o botão verde à direita. Leva a /guia/ativar/{slug}, que abre no passo onde parou.
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, Bot, Check, Pause } from "lucide-react";
import { api } from "@/api";
import { emojiDoProduto, resolveGradient } from "@/data/categories";
import "./continuarAtivacao.css";

// Os mesmos nomes de AtivacaoGuiada.PASSOS_GUIA (copiados aqui para o Painel inicial não carregar as telas do guia).
export const PASSOS = ["Identidade", "Áudios", "Conteúdo", "Contrato", "Follow-up", "Ligar"] as const;

export interface Pendente {
  id: string;
  slug: string;
  produto: string;
  agente: string;
  icone: string | null;
  cores: [string, string];
  passo: number;          // 1 a 6 (6 = agente criado em modo teste: falta ligar)
}

const limparNome = (n: string) => n.replace(/\s*·\s*v\d.*$/i, "").replace(/\s*\(novo\)\s*$/i, "").trim() || n;

/** Ativações guiadas pela metade (rascunho do guia ou agente em modo teste), da mais nova para a mais velha. */
export function useAtivacoesPendentes(): Pendente[] {
  const [pendentes, setPendentes] = useState<Pendente[]>([]);

  useEffect(() => {
    let vivo = true;
    void (async () => {
      let meus: any[] = [];
      try { meus = (await api<any[]>("/produtos-ativados?lixeira=0")) ?? []; } catch { return; }
      const comAgente = meus.some((p) => p?.id_agente);
      // Modo de cada agente (teste ou produção): uma leitura só da lista de agentes.
      let modos = new Map<string, { modo?: string; situacao?: string; nome?: string }>();
      if (comAgente) {
        try {
          const ags = (await api<any[]>("/agentes")) ?? [];
          modos = new Map(ags.map((a) => [String(a.id), { modo: a.modo, situacao: a.situacao, nome: a.nome }]));
        } catch { /* sem a lista: mostra só os rascunhos */ }
      }
      const lista: Pendente[] = [];
      for (const p of meus) {
        const b = p?.biblioteca;
        if (!b?.slug) continue;
        const base = {
          id: String(p.id), slug: String(b.slug), produto: limparNome(String(b.nome ?? p.nome ?? "Produto")),
          icone: emojiDoProduto(b.icone), cores: resolveGradient(b.capa_gradiente, b.categoria ?? null),
        };
        const r = p.rascunho && typeof p.rascunho === "object" ? p.rascunho : null;
        if (p.status === "rascunho" && r && (r.guia === true || "charsMsg" in r)) {
          const passo = typeof r.step === "number" ? Math.min(4, Math.max(1, r.step)) : 1;
          lista.push({ ...base, agente: String(r.name ?? "").trim(), passo });
          continue;
        }
        if (p.id_agente && !p.arquivado) {
          const ag = modos.get(String(p.id_agente));
          if (ag?.modo === "teste" && ag.situacao !== "arquivado") lista.push({ ...base, agente: String(ag.nome ?? p.nome ?? "").trim(), passo: 6 });
        }
      }
      if (vivo) setPendentes(lista);
    })();
    return () => { vivo = false; };
  }, []);

  return pendentes;
}

/** estreito: na tela B-1 (sem agente no ar) o cartão fica da mesma largura do conteúdo de baixo. */
export function ContinuarAtivacao({ estreito = false }: { estreito?: boolean }) {
  const navegar = useNavigate();
  const pendentes = useAtivacoesPendentes();
  if (!pendentes.length) return null;
  return (
    <div className={`lc-continuar-lista ${estreito ? "estreito" : ""}`} aria-label="Ativações pela metade">
      {pendentes.map((p) => {
        const emTeste = p.passo === 6;
        const nomePasso = PASSOS[p.passo - 1];
        return (
          <section key={p.id} className="lc-cativ">
            <span className="lc-continuar-ico" style={{ backgroundImage: `linear-gradient(135deg, ${p.cores[0]}, ${p.cores[1]})` }}>
              {p.icone ?? <Bot size={16} />}
            </span>
            <div className="lc-cativ-txt">
              <span className="lc-continuar-olho"><Pause size={9} fill="currentColor" />Continue a ativação</span>
              <h2>{p.produto}{p.agente && p.agente !== p.produto ? <span> · {p.agente}</span> : null}</h2>
              <p>{emTeste ? <>Agente criado em modo teste. <b>Falta ligar.</b></> : <>Parou no <b>Passo {p.passo} · {nomePasso}</b>. Está tudo guardado.</>}</p>
            </div>
            <ol className="lc-cativ-trilha" aria-label={`Passo ${p.passo} de 6`}>
              {PASSOS.map((nome, i) => {
                const n = i + 1;
                const cls = n < p.passo ? "feito" : n === p.passo ? "agora" : "";
                return <li key={nome} className={cls} title={nome}><span>{n < p.passo ? <Check size={10} strokeWidth={3.5} /> : n}</span></li>;
              })}
            </ol>
            <button type="button" className="lc-continuar-btn" onClick={() => navegar(`/guia/ativar/${p.slug}`)}>
              {emTeste ? "Ir para ligar" : "Continuar de onde parei"} <ArrowRight size={15} />
            </button>
          </section>
        );
      })}
    </div>
  );
}

export default ContinuarAtivacao;
