// Placar › Supervisor (dono, 20/12): uma IA mais forte relê cada troca importante (SDR/Período de Graça → Closer e →
// Desqualificado) e diz se a IA acertou. Em silêncio nas primeiras 30 trocas; depois passa a decidir sozinho, sempre no
// sentido de seguir conversando. Mostra tudo o que foi julgado, desde o início. Backend: GET /api/admin/placar/supervisor.
import { useState } from "react";
import { Link } from "react-router-dom";
import { ExternalLink, UserCheck } from "lucide-react";
import { Alerta, useCarregar } from "../../componentes/ui";

interface Linha { de: string; para: string; n: number; certa: number; errada: number; duvida: number }
interface Esc { id: string; nome: string; n: number; certa: number; errada: number; duvida: number }
interface Caso {
  veredito: string; de: string; para: string; modo: string; agiu: string; explicacao: string; prova: string; pergunta: string;
  quando: string; id_lead: string; nome: string; escritorio: string;
}
interface Dados {
  modo: string; ativo: boolean; ligar_depois_de: number; julgadas_geral: number; faltam: number; julgadas: number;
  certa: number; errada: number; duvida: number; refez: number; segurou: number; custo_usd: number;
  trocas: Linha[]; escritorios: Esc[]; discordou: Caso[];
}

const NOMES: Record<string, string> = { sdr: "SDR", closer: "Closer", periododegraca: "Período de Graça", desqualificado: "Desqualificado" };
const nome = (e: string) => NOMES[e] ?? e;
const num = (n: number) => n.toLocaleString("pt-BR");
const pct = (a: number, b: number) => (b ? `${Math.round((a / b) * 100)}%` : "—");
const quando = (iso: string) => new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const AGIU: Record<string, string> = { refez: "a IA refez", segurou: "troca segurada", "": "só registrou" };

export function PlacarSupervisor({ escritorio }: { escritorio?: string }) {
  const [todos, setTodos] = useState(false);
  const { dados: d, erro } = useCarregar<Dados>(`/admin/placar/supervisor${escritorio ? `?escritorio=${escritorio}` : ""}`, [escritorio]);
  if (erro) return <Alerta tipo="bad">Não deu para carregar o supervisor: {erro}</Alerta>;
  if (!d) return null;
  const situacao = d.modo === "desligado" ? "Desligado"
    : d.ativo ? "Decidindo: segura a troca quando discorda"
    : d.modo === "silencioso" ? "Em silêncio (fixo): só julga e registra"
    : `Em silêncio: liga sozinho em ${num(d.faltam)} ${d.faltam === 1 ? "troca" : "trocas"}`;
  const casos = todos ? d.discordou : d.discordou.slice(0, 8);
  return (
    <section className="pl-card">
      <div className="pl-card-topo">
        <h3><UserCheck size={17} style={{ color: "#6e56cf" }} /> Supervisor das trocas</h3>
        <span className={`pl-nota ${d.ativo ? "bom" : "medio"}`}>{situacao}</span>
      </div>
      <p className="pl-sub">Uma IA mais forte relê a conversa inteira, com o roteiro do escritório, a cada passagem para o Closer ou
        para o Desqualificado, e diz se a decisão estava certa. Nas primeiras {d.ligar_depois_de} só registra; depois, quando discorda,
        a IA refaz e, se insistir, a troca não acontece e o lead segue na conversa.</p>
      {!d.ativo && d.modo === "auto" && (
        <div className="pl-nr-barra" role="img" aria-label={`${d.julgadas_geral} de ${d.ligar_depois_de} trocas julgadas`}>
          <i className="segue" style={{ flex: Math.min(d.julgadas_geral, d.ligar_depois_de) }} />
          {d.faltam > 0 && <i className="parou" style={{ flex: d.faltam, opacity: 0.25 }} />}
        </div>
      )}
      {d.julgadas === 0 ? <p className="pl-vazio">Nenhuma troca julgada ainda. Elas entram aqui assim que a IA passar um lead para o Closer ou para o Desqualificado.</p> : (
        <>
          <div className="pl-nr-legenda">
            <div><span><i className="segue" />Concordou</span><b>{num(d.certa)}</b><small>{pct(d.certa, d.julgadas)}</small></div>
            <div><span><i className="nunca" />Discordou</span><b>{num(d.errada)}</b><small>{pct(d.errada, d.julgadas)}</small></div>
            <div><span><i className="parou" />Ficou em dúvida</span><b>{num(d.duvida)}</b><small>{pct(d.duvida, d.julgadas)}</small></div>
          </div>
          <p className="pl-sub">{num(d.julgadas)} trocas julgadas{d.ativo || d.refez || d.segurou ? ` · a IA refez ${num(d.refez)} · ${num(d.segurou)} trocas seguradas` : ""} · custo US$ {d.custo_usd.toLocaleString("pt-BR", { maximumFractionDigits: 2 })}</p>
          <div className="pl-tabela-wrap">
            <table className="pl-tabela">
              <thead><tr><th>Troca</th><th>Julgadas</th><th>Concordou</th><th>Discordou</th><th>Dúvida</th></tr></thead>
              <tbody>{d.trocas.map((t) => (
                <tr key={`${t.de}-${t.para}`}><td>{nome(t.de)} → {nome(t.para)}</td><td>{num(t.n)}</td><td>{num(t.certa)}</td>
                  <td><span className={`pl-nota ${t.errada ? "ruim" : "bom"}`}>{num(t.errada)}</span></td><td>{num(t.duvida)}</td></tr>))}</tbody>
            </table>
          </div>
          {!escritorio && d.escritorios.length > 1 && (
            <div className="pl-tabela-wrap">
              <table className="pl-tabela">
                <thead><tr><th>Escritório</th><th>Julgadas</th><th>Discordou</th><th>Dúvida</th></tr></thead>
                <tbody>{d.escritorios.map((e) => (
                  <tr key={e.id}><td>{e.nome}</td><td>{num(e.n)}</td><td>{num(e.errada)} <small>({pct(e.errada, e.n)})</small></td><td>{num(e.duvida)}</td></tr>))}</tbody>
              </table>
            </div>
          )}
          {d.discordou.length > 0 && (
            <>
              <h4>Onde discordou ou ficou em dúvida</h4>
              <ul className="pl-lista" style={{ gap: 12 }}>{casos.map((c) => (
                <li key={`${c.id_lead}-${c.quando}`} style={{ flexDirection: "column", alignItems: "stretch", gap: 4 }}>
                  <span><b>{c.veredito === "errada" ? "Discordou" : "Dúvida"}</b> · {nome(c.de)} → {nome(c.para)} · {c.escritorio}{c.nome ? ` · ${c.nome}` : ""} · {quando(c.quando)} · <i>{AGIU[c.agiu] ?? c.agiu}</i></span>
                  <span>{c.explicacao}</span>
                  {c.prova && <small>O lead disse: "{c.prova}"</small>}
                  {c.pergunta && <small>Pergunta indicada: "{c.pergunta}"</small>}
                  <Link to={`/admin/execucoes?busca=${c.id_lead}`} className="btn sm ghost" style={{ alignSelf: "flex-start" }}><ExternalLink size={14} /> Ver a conversa</Link>
                </li>))}</ul>
              {d.discordou.length > 8 && <button type="button" className="pl-ver-todos" onClick={() => setTodos(!todos)}>{todos ? "Ver menos" : `Ver todos (${d.discordou.length})`}</button>}
            </>
          )}
        </>
      )}
    </section>
  );
}
