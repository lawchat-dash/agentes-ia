// Um relatório de atendimento (superadmin), em três passos: puxar os dados, o Claude analisar, baixar o PDF (dono, 28/12).
// Quem decide o que entra no relatório é a análise: aqui não tem revisão. Nada sai daqui para o cliente.
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Ban, Check, Copy, Download, ExternalLink, Loader2, RefreshCw } from "lucide-react";
import { enviar } from "../../api";
import { Alerta, useAcao, useAvisar, useCarregar, useConfirmar } from "../../componentes/ui";
import { Andamento } from "./RelatoriosPdf";
import { analisado, contar, feitoEm, fraseDoClaude, linkDoPdf, periodo, vivo, type Completo, type Relatorio } from "./tipos";
import "../adminRelatorioDiario.css";
import "./relatorios.css";

const LISTA = "/admin/configuracoes/atendimento";
type Passo = "feito" | "agora" | "depois";

function Etapa({ n, estado, titulo, children }: { n: number; estado: Passo; titulo: string; children?: React.ReactNode }) {
  return (
    <li className={`rel-etapa is-${estado}`} aria-current={estado === "agora" ? "step" : undefined}>
      <span className="rel-etapa-n" aria-hidden>{estado === "feito" ? <Check size={16} /> : n}</span>
      <div className="rel-etapa-corpo"><h2>{titulo}</h2>{children}</div>
    </li>
  );
}

/** O texto que faz o Claude analisar, com o botão de copiar. */
function TextoParaOClaude({ id }: { id: number }) {
  const avisar = useAvisar();
  const [copiou, setCopiou] = useState(false);
  const copiar = async () => {
    try { await navigator.clipboard.writeText(fraseDoClaude(id)); setCopiou(true); avisar("Texto copiado. Agora cole no Claude Code."); }
    catch { avisar("Não deu para copiar. Selecione o texto e copie.", "bad"); }
  };
  return (
    <div className="rel-frase"><code>{fraseDoClaude(id)}</code>
      <button type="button" className="btn pri" onClick={() => void copiar()}>{copiou ? <Check /> : <Copy />}{copiou ? "Copiado" : "Copiar texto"}</button></div>
  );
}

function numeros(r: Relatorio): string {
  const s = r.resumo ?? {};
  return [contar(s.leads ?? 0, "lead", "leads"), contar(s.contratos ?? 0, "contrato", "contratos"), contar(s.conversas ?? 0, "conversa", "conversas")].join(" · ");
}

export function TelaDoRelatorio() {
  const { id } = useParams();
  const caminho = `/relatorios-atendimento/${id}`;
  const ir = useNavigate();
  const { dados, erro, recarregar } = useCarregar<Completo>(caminho, [], { guardar: false });
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  const r = dados?.relatorio;
  const andando = r ? vivo(r) : false, falhou = r?.situacao === "erro";
  const pronto = Boolean(r && !andando && !falhou && r.tem_dados && analisado(r));
  const esperando = Boolean(r && !andando && !falhou && !pronto);
  const ritmo = andando ? 2500 : esperando ? 10_000 : 0;                         // esperando o Claude, a tela muda sozinha quando ele termina
  useEffect(() => {
    if (!ritmo) return;
    const t = window.setInterval(() => { if (!document.hidden) void recarregar(); }, ritmo);
    const aoVoltar = () => void recarregar();
    window.addEventListener("focus", aoVoltar);
    return () => { window.clearInterval(t); window.removeEventListener("focus", aoVoltar); };
  }, [ritmo, recarregar]);

  const gerar = async () => {
    if (await executar(() => enviar(`${caminho}/gerar`, {}), "Puxando os dados de novo.")) void recarregar();
  };
  const cancelar = async () => {
    if (!r) return;
    if (!r.concluido_em && !(await confirmar({ titulo: "Cancelar e excluir?", texto: "Este relatório ainda não ficou pronto.", confirmar: "Cancelar e excluir", cancelar: "Continuar", perigo: true }))) return;
    const x = await executar(() => enviar<{ apagado: boolean }>(`${caminho}/cancelar`, {}), "Cancelado.");
    if (x?.apagado) ir(LISTA); else void recarregar();
  };
  const l = r?.resumo?.leitura;

  return (
    <div className="cfg rel-rev">
      {janela}
      <main className="cfg-corpo rel">
        <Link to={LISTA} className="rel-voltar"><ArrowLeft size={15} />Relatórios de atendimento</Link>
        {!dados || !r ? <div className="cfg-carregando">{erro ?? "Carregando…"}</div> : <>
          <div className="cfg-cabeca rel-rev-cabeca">
            <div className="min-w-0"><h1 className="cfg-tit">{r.conta_nome}</h1>
              <p className="rel-item-sub">{r.tipo_nome} · {periodo(r.de, r.ate)}{pronto && r.concluido_em ? ` · pronto ${feitoEm(r.concluido_em)}` : ""}</p></div>
          </div>
          {!andando && r.erro && !falhou && <Alerta tipo="warn" titulo="A nova busca dos dados falhou. Esta é a versão anterior.">{r.erro}</Alerta>}
          <ol className="rel-etapas">
            <Etapa n={1} titulo="Puxar os dados" estado={andando || falhou ? "agora" : "feito"}>
              {andando ? <div className="rel-gerando"><Andamento r={r} /><button type="button" className="btn sm" disabled={ocupado} onClick={() => void cancelar()}><Ban />Cancelar</button></div>
                : falhou ? <><p className="rel-item-erro" role="alert">{r.erro ?? "Deu erro ao buscar os dados."}</p>
                  <button type="button" className="btn pri" disabled={ocupado} onClick={() => void gerar()}><RefreshCw />Tentar de novo</button></>
                  : <p>{numeros(r)}</p>}
            </Etapa>
            <Etapa n={2} titulo="Análise do Claude" estado={pronto ? "feito" : esperando ? "agora" : "depois"}>
              {pronto ? <p>{l?.lidas ? contar(l.lidas, "conversa lida", "conversas lidas") : "Sem conversa para ler no período"}</p>
                : !esperando ? <p>Quando os dados chegarem, aparece aqui o texto para colar no Claude.</p> : <>
                  <p>{l?.lidas ? `A análise parou em ${contar(l.lidas, "conversa", "conversas")}. Cole o texto de novo para o Claude continuar.`
                    : "Copie o texto e cole no Claude Code, na pasta do projeto. Ele lê as conversas, escolhe o que entra e monta o relatório."}</p>
                  <TextoParaOClaude id={r.id} />
                  <p className="rel-espera" role="status"><Loader2 size={15} />Esperando a análise. O PDF aparece aqui sozinho quando o Claude terminar.</p></>}
            </Etapa>
            <Etapa n={3} titulo="Baixar o PDF" estado={pronto ? "agora" : "depois"}>
              {pronto ? <div className="rel-baixar"><a className="btn pri" href={linkDoPdf(r.id, true)}><Download />Baixar PDF</a>
                <a className="btn" href={linkDoPdf(r.id)} target="_blank" rel="noreferrer"><ExternalLink />Abrir em outra aba</a></div>
                : <p>O PDF fica liberado depois da análise.</p>}
            </Etapa>
          </ol>
          {pronto && <iframe key={r.concluido_em} className="rel-folha" src={`${linkDoPdf(r.id)}#view=FitH&navpanes=0`} title={`Relatório de ${r.conta_nome}`} />}
        </>}
      </main>
    </div>
  );
}
