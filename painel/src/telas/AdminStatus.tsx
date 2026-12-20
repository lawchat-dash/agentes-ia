// Superadmin > Status da plataforma (dono, 13/12): servidor, banco, IA e integrações numa tela só, para saber de relance
// que está tudo de pé. Dados: GET /api/admin/status (app/gestao/rotas_status.py), guardado 20 s no servidor;
// "Verificar agora" pede com ?fresco=1 e "Auto (30s)" relê sozinho.
import { useEffect, useState, type ReactNode } from "react";
import { Activity, AlertTriangle, CheckCircle2, Cpu, Database, HelpCircle, PlugZap, RefreshCw, Server, Sparkles, XCircle } from "lucide-react";
import { api } from "../api";
import { Cabecalho, Carregando, useCarregar } from "../componentes/ui";
import "./adminStatus.css";

type Situacao = "ok" | "atencao" | "erro" | "desconhecido";
type Check = { codigo: string; nome: string; descricao: string; situacao: Situacao; detalhe: string; ms: number | null };
type Tabela = { nome: string; linhas: number; tamanho: number; tamanho_texto: string };
type Secao = { codigo: string; nome: string; situacao: Situacao; checks: Check[]; tabelas?: Tabela[] };
type Resposta = {
  geral: { situacao: Situacao; ok: number; total: number; atencao: number; erro: number; desconhecido: number; memoria_pct: number | null };
  secoes: Secao[]; verificado_em: string;
};

const ROTULO: Record<Situacao, string> = { ok: "Operacional", atencao: "Atenção", erro: "Erro", desconhecido: "Sem leitura" };
const ICONE_SECAO: Record<string, ReactNode> = {
  servidor: <Server size={18} />, banco: <Database size={18} />, ia: <Sparkles size={18} />, integracoes: <PlugZap size={18} />,
};

function IconeSituacao({ s, tamanho = 20 }: { s: Situacao; tamanho?: number }) {
  if (s === "ok") return <CheckCircle2 size={tamanho} className="st-ic ok" />;
  if (s === "atencao") return <AlertTriangle size={tamanho} className="st-ic atencao" />;
  if (s === "erro") return <XCircle size={tamanho} className="st-ic erro" />;
  return <HelpCircle size={tamanho} className="st-ic desconhecido" />;
}

const hora = (iso: string) => new Date(iso).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const num = (n: number) => n.toLocaleString("pt-BR");
const nomeTabela = (n: string) => n.replace(/^agentesia_/, "");

export function TelaAdminStatus() {
  const { dados, erro, carregando, setDados } = useCarregar<Resposta>("/admin/status", [], { guardar: true });
  const [auto, setAuto] = useState(true);
  const [verificando, setVerificando] = useState(false);
  const [falha, setFalha] = useState<string | null>(null);

  const verificar = async (fresco: boolean) => {
    setVerificando(true);
    try {
      setDados(await api<Resposta>(`/admin/status${fresco ? "?fresco=1" : ""}`));
      setFalha(null);
    } catch (e) {
      setFalha(e instanceof Error ? e.message : "Não foi possível verificar agora.");
    } finally { setVerificando(false); }
  };

  useEffect(() => {
    if (!auto) return;
    const id = window.setInterval(() => { if (document.visibilityState === "visible") void verificar(false); }, 30000);
    return () => window.clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auto]);

  const acoes = (
    <div className="st-acoes">
      <label className="st-auto">
        <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> Auto (30s)
      </label>
      <button className="btn sm" onClick={() => void verificar(true)} disabled={verificando}>
        <RefreshCw size={14} className={verificando ? "st-gira" : undefined} /> Verificar agora
      </button>
    </div>
  );

  if (!dados) {
    return (
      <div className="st">
        <Cabecalho eyebrow="Superadmin" titulo="Status da plataforma" acoes={acoes} />
        <Carregando erro={carregando ? null : erro} />
      </div>
    );
  }

  const g = dados.geral;
  const comProblema = g.atencao + g.erro;
  const banner = g.situacao === "ok"
    ? { cls: "ok", titulo: "Todos os sistemas operacionais", texto: "Servidor, banco, IA e integrações respondendo normalmente." }
    : g.situacao === "atencao"
      ? { cls: "atencao", titulo: `Atenção em ${comProblema} item(ns)`, texto: "A plataforma está no ar; vale olhar os itens em amarelo abaixo." }
      : { cls: "erro", titulo: `${g.erro} item(ns) com erro`, texto: "Algo não está respondendo como deveria; veja os itens em vermelho abaixo." };
  const memoria = g.memoria_pct;

  return (
    <div className="st">
      <Cabecalho eyebrow="Superadmin" titulo="Status da plataforma"
        texto="Saúde do servidor, do banco de dados, da IA e das integrações, num lugar só." acoes={acoes} />

      {falha && <div className="st-falha">Não foi possível atualizar agora ({falha}). Mostrando a última verificação.</div>}

      <div className={`st-banner ${banner.cls}`}>
        <IconeSituacao s={g.situacao} tamanho={30} />
        <div className="st-banner-txt">
          <strong>{banner.titulo}</strong>
          <span>{banner.texto}</span>
        </div>
        <div className="st-banner-hora">Verificado às {hora(dados.verificado_em)}</div>
      </div>

      <div className="st-kpis">
        <div className="st-kpi">
          <span className="st-kpi-rot"><CheckCircle2 size={14} /> Operacionais</span>
          <span className="st-kpi-val">{g.ok}<small>/{g.total}</small></span>
        </div>
        <div className="st-kpi">
          <span className="st-kpi-rot"><AlertTriangle size={14} /> Com atenção</span>
          <span className={`st-kpi-val${g.atencao ? " atencao" : ""}`}>{g.atencao}</span>
        </div>
        <div className="st-kpi">
          <span className="st-kpi-rot"><XCircle size={14} /> Com erro</span>
          <span className={`st-kpi-val${g.erro ? " erro" : ""}`}>{g.erro}</span>
        </div>
        <div className="st-kpi">
          <span className="st-kpi-rot"><Cpu size={14} /> Memória do servidor</span>
          <span className={`st-kpi-val${memoria != null && memoria > 80 ? " atencao" : ""}`}>
            {memoria == null ? "—" : `${Math.round(memoria)}%`}
          </span>
          {memoria != null && (
            <div className="st-barra"><i style={{ width: `${Math.min(100, memoria)}%` }} className={memoria > 80 ? "atencao" : ""} /></div>
          )}
        </div>
      </div>

      {dados.secoes.map((s) => (
        <section key={s.codigo} className="st-secao">
          <header className="st-secao-topo">
            <span className="st-secao-ic">{ICONE_SECAO[s.codigo] ?? <Activity size={18} />}</span>
            <h2>{s.nome}</h2>
            <span className={`st-pill ${s.situacao}`}>{ROTULO[s.situacao]}</span>
          </header>
          <ul className="st-lista">
            {s.checks.map((c) => (
              <li key={c.codigo} className="st-item">
                <IconeSituacao s={c.situacao} />
                <div className="st-item-txt">
                  <strong>{c.nome}</strong>
                  <span>{c.descricao}</span>
                </div>
                <div className="st-item-dir">
                  <span className="st-detalhe">{c.detalhe}</span>
                  {c.ms != null && c.ms >= 1 && <span className="st-ms">{num(Math.round(c.ms))} ms</span>}
                  <span className={`st-pill ${c.situacao}`}>{ROTULO[c.situacao]}</span>
                </div>
              </li>
            ))}
          </ul>
          {s.tabelas && s.tabelas.length > 0 && (
            <div className="st-tabelas">
              <div className="st-tabelas-tit">Maiores tabelas</div>
              <table>
                <thead><tr><th>Tabela</th><th>Linhas (aprox.)</th><th>Tamanho</th></tr></thead>
                <tbody>
                  {s.tabelas.map((t) => (
                    <tr key={t.nome}><td>{nomeTabela(t.nome)}</td><td>{num(t.linhas)}</td><td>{t.tamanho_texto}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ))}
    </div>
  );
}
