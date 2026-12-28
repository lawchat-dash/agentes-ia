// Revisão de um relatório de atendimento (superadmin): à esquerda o que entra e os textos, à direita o PDF como está salvo.
// Tirar um ponto, mudar um texto e salvar redesenha o PDF. Aprovar só marca que está pronto: quem manda ao cliente é a equipe.
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Ban, CheckCircle2, Download, ExternalLink, RefreshCw, Save, Sparkles, Undo2 } from "lucide-react";
import { enviar } from "../../api";
import { RecuperarRascunhoBanner } from "@/components/common/RecuperarRascunhoBanner";
import { Alerta, useAcao, useCarregar, useConfirmar } from "../../componentes/ui";
import { ConversaDoRelatorio, type ConversaAberta } from "./ConversaDoRelatorio";
import { Conferir, enxugar, Exemplos, igual, Pontos, Rascunho, Retornos, TextosDoRelatorio } from "./PartesDaRevisao";
import { Andamento, BotaoFrase, Pilula } from "./RelatoriosPdf";
import { contar, feitoEm, gasto, inteiro, linkDoPdf, periodo, vivo, type Completo, type Edicoes, type Relatorio } from "./tipos";
import "../adminRelatorioDiario.css";
import "./relatorios.css";

const LISTA = "/admin/configuracoes/atendimento";
const A_CADA_MS = 2500;
type Guardado = { salvoEm: number; dados: Edicoes };
type Aba = "pontos" | "retornos" | "bons" | "textos" | "conferir" | "pdf";

const PAROU: Record<string, string> = {
  teto_de_gasto: "o relatório chegou ao teto de gasto",
};

const chaveLocal = (id?: string) => `lc-rascunho:relatorio-atendimento-${id}`;
function lerLocal(id?: string): Guardado | null {
  try { const g = JSON.parse(localStorage.getItem(chaveLocal(id)) ?? "null") as Guardado | null; return g && typeof g.salvoEm === "number" && g.dados ? g : null; } catch { return null; }
}
function guardarLocal(id: string | undefined, dados: Edicoes | null) {
  try { if (dados) localStorage.setItem(chaveLocal(id), JSON.stringify({ salvoEm: Date.now(), dados })); else localStorage.removeItem(chaveLocal(id)); } catch { /* navegador sem espaço: segue sem a cópia */ }
}

/** O que falta ler e como ler: pelo Claude Code. */
function AvisoDaLeitura({ d, ocupado, ler }: { d: Completo; ocupado: boolean; ler: () => void }) {
  const l = d.revisao?.leitura;
  if (!l || l.situacao === "lida") return null;
  const metade = l.situacao === "parcial" || l.lidas > 0;
  const motivo = PAROU[l.motivo];
  return (
    <Alerta tipo="warn" titulo={metade ? `Foram lidas ${inteiro(l.lidas)} de ${contar(l.escolhidas, "conversa", "conversas")}` : "As conversas ainda não foram lidas"}>
      {motivo ? `A leitura parou: ${motivo}. ` : ""}{metade ? "O que já foi lido está guardado e não é lido de novo. " : "O que está aqui veio dos números, dos horários das mensagens e das auditorias. "}
      A leitura traz os pontos que só aparecem na conversa e os bons exemplos. Feita pelo Claude Code, ela aparece aqui quando você volta para esta tela.
      <span className="rel-aviso-acoes">
        {d.leitura.ligada && <button type="button" className="btn sm pri" disabled={ocupado} onClick={ler}><Sparkles />{metade ? "Continuar a leitura" : "Ler agora"}</button>}
        <BotaoFrase id={d.relatorio.id} pri={!d.leitura.ligada} />
      </span>
    </Alerta>
  );
}

function PreviaDoPdf({ r, versao, mudou, aoAbrir }: { r: Relatorio; versao: number; mudou: boolean; aoAbrir: () => void }) {
  const [abriu, setAbriu] = useState(0);
  return (
    <aside className="rel-pdf" aria-label="Prévia do PDF">
      <div className="rel-pdf-topo"><b>{mudou ? "PDF como está salvo" : "Prévia do PDF"}</b><span>{abriu !== versao ? "Atualizando…" : r.paginas ? contar(r.paginas, "página", "páginas") : ""}</span>
        <a href={linkDoPdf(r.id)} target="_blank" rel="noreferrer">Abrir em outra aba<ExternalLink size={13} /></a></div>
      <a className="btn pri rel-pdf-abrir" href={linkDoPdf(r.id)} target="_blank" rel="noreferrer"><ExternalLink />Abrir o PDF</a>
      <iframe key={versao} onLoad={() => { setAbriu(versao); aoAbrir(); }} src={`${linkDoPdf(r.id)}?v=${versao}#view=FitH&navpanes=0`} title={`Relatório de ${r.conta_nome}`} />
    </aside>
  );
}

export function TelaRevisarRelatorio() {
  const { id } = useParams();
  const caminho = `/relatorios-atendimento/${id}`;
  const ir = useNavigate();
  const { dados, erro, recarregar, setDados } = useCarregar<Completo>(caminho, [], { guardar: false });
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  const [edicoes, setEdicoes] = useState<Edicoes>({});
  const [aba, setAba] = useState<Aba>("pontos");
  const abasRef = useRef<HTMLDivElement>(null);
  const trocarAba = (nova: Aba) => {
    setAba(nova);
    const topo = abasRef.current?.getBoundingClientRect().top ?? 0;
    if (topo < 0) window.requestAnimationFrame(() => abasRef.current?.scrollIntoView({ block: "start" }));      // estava lá embaixo: a aba nova começa do começo
  };
  const andarNasAbas = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const todas = [...(abasRef.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]') ?? [])], i = todas.indexOf(document.activeElement as HTMLButtonElement);
    if (i < 0) return;
    e.preventDefault();
    const nova = todas[(i + (e.key === "ArrowRight" ? 1 : todas.length - 1)) % todas.length];
    nova.focus(); nova.click();
  };
  const [conversa, setConversa] = useState<ConversaAberta | null>(null);
  const [versao, setVersao] = useState(() => Date.now());
  const [aberto, setAberto] = useState(false);                                  // a revisão já veio do servidor
  const [pendente, setPendente] = useState<Guardado | null>(null);              // o que ficou sem salvar da última vez
  const salvas = useRef<Edicoes>({}), enviada = useRef<Edicoes | null>(null);
  useEffect(() => {
    if (!dados) return;
    // O que foi escrito enquanto salvava ou recarregava fica: só troca o rascunho que não tinha mudança.
    const antes = enxugar(salvas.current), mandei = enviada.current;
    salvas.current = dados.edicoes; enviada.current = null;
    setEdicoes((atuais) => { const x = enxugar(atuais); return igual(x, antes) || (mandei && igual(x, mandei)) ? dados.edicoes : atuais; });
    if (aberto || !dados.revisao) return;
    const g = lerLocal(id);
    setPendente(g && !igual(enxugar(g.dados), enxugar(dados.edicoes)) ? g : null);
    setAberto(true);
  }, [dados, aberto, id]);
  const r = dados?.relatorio, revisao = dados?.revisao ?? null;
  const andando = r ? vivo(r) : false;
  useEffect(() => {
    if (!andando) return;
    const t = window.setInterval(() => { if (!document.hidden) void recarregar(); }, A_CADA_MS);
    return () => window.clearInterval(t);
  }, [andando, recarregar]);
  useEffect(() => { setVersao(Date.now()); }, [r?.concluido_em]);                // terminou de gerar ou de ler: o PDF é outro
  useEffect(() => {
    let ultima = Date.now();
    const aoVoltar = () => { if (!document.hidden && Date.now() - ultima > 3000) { ultima = Date.now(); void recarregar(); } };
    document.addEventListener("visibilitychange", aoVoltar); window.addEventListener("focus", aoVoltar);
    return () => { document.removeEventListener("visibilitychange", aoVoltar); window.removeEventListener("focus", aoVoltar); };
  }, [recarregar]);
  const mudou = useMemo(() => Boolean(dados) && !igual(enxugar(edicoes), enxugar(dados!.edicoes)), [edicoes, dados]);
  useEffect(() => {
    if (!mudou) return;
    const segurar = (e: BeforeUnloadEvent) => { e.preventDefault(); };
    window.addEventListener("beforeunload", segurar);
    return () => window.removeEventListener("beforeunload", segurar);
  }, [mudou]);
  useEffect(() => { if (aberto && !pendente) guardarLocal(id, mudou ? enxugar(edicoes) : null); }, [aberto, pendente, mudou, edicoes, id]);
  const rasc = useMemo(() => new Rascunho(edicoes, dados?.edicoes ?? {}, setEdicoes), [edicoes, dados]);

  const salvar = async (): Promise<boolean> => {
    const corpo = enxugar(edicoes), estava = r?.situacao === "pronto";
    enviada.current = corpo;
    const novo = await executar(() => enviar<Completo>(`${caminho}/edicoes`, { ...corpo, antes: salvas.current }, "PUT"), estava ? "Revisão salva. Aprove de novo." : "Revisão salva.");
    if (!novo) return false;
    setDados(novo); setVersao(Date.now());
    return true;
  };
  const baixar = async () => {
    if (mudou && !(await salvar())) return;
    const a = document.createElement("a");
    a.href = linkDoPdf(Number(id), true); a.download = "";
    document.body.appendChild(a); a.click(); a.remove();
  };
  const aprovar = async (aprovado: boolean) => {
    if (mudou && !(await salvar())) return;
    const x = await executar(() => enviar<{ relatorio: Relatorio }>(`${caminho}/aprovar`, { aprovado }), aprovado ? "Relatório aprovado. Agora é baixar e mandar ao cliente." : "Voltou para revisão.");
    if (x) setDados((d) => d && { ...d, relatorio: x.relatorio });
  };
  const gerar = async (com_leitura?: boolean) => {
    if (mudou && !(await salvar())) return;
    if (await executar(() => enviar(`${caminho}/gerar`, com_leitura === undefined ? {} : { com_leitura }), "Gerando de novo.")) void recarregar();
  };
  const cancelar = async () => {
    if (!r) return;
    if (!r.concluido_em && !(await confirmar({ titulo: "Cancelar e excluir?", texto: "Este relatório ainda não ficou pronto. O que já foi lido se perde.", confirmar: "Cancelar e excluir", cancelar: "Continuar gerando", perigo: true }))) return;
    const x = await executar(() => enviar<{ apagado: boolean }>(`${caminho}/cancelar`, {}), r.concluido_em ? "Cancelado. A versão anterior continua aqui." : "Geração cancelada.");
    if (x?.apagado) ir(LISTA); else void recarregar();
  };
  const descartar = async () => {
    if (await confirmar({ titulo: "Descartar o que você mudou?", texto: "A revisão volta para como estava da última vez que foi salva.", confirmar: "Descartar", cancelar: "Continuar revisando", perigo: true })) setEdicoes(salvas.current);
  };
  const voltar = async (e: React.MouseEvent) => {
    if (!mudou) return;
    e.preventDefault();
    if (await confirmar({ titulo: "Sair sem salvar?", texto: "O que você mudou nesta revisão se perde.", confirmar: "Sair sem salvar", cancelar: "Continuar revisando", perigo: true })) { setEdicoes(salvas.current); guardarLocal(id, null); ir(LISTA); }
  };

  const custo = r ? gasto(r.custo, dados?.cotacao ?? null) : null;
  const marcados = revisao ? revisao.grupos.flatMap((g) => g.pontos).filter((p) => rasc.ler("pontos", p.id, "incluir", p.incluir)).length : 0;
  const chamar = revisao ? revisao.retornos.filter((x) => rasc.ler("retornos", x.lead, "incluir", x.incluir)).length : 0;
  const conferir = revisao ? revisao.conferir.length + revisao.descartados.length : 0;
  const abas: [Aba, string, number | null][] = [["pontos", "Pontos de melhoria", marcados], ["retornos", "Chamar de novo", chamar], ["bons", "O que funcionou", null],
    ["textos", "Textos", null], ["conferir", "Conferir", conferir]];

  return (
    <div className="cfg rel-rev">
      {janela}
      <main className="cfg-corpo rel">
        <Link to={LISTA} className="rel-voltar" onClick={(e) => void voltar(e)}><ArrowLeft size={15} />Relatórios de atendimento</Link>
        {!dados || !r ? <div className="cfg-carregando">{erro ?? "Carregando…"}</div> : <>
          <div className="cfg-cabeca rel-rev-cabeca">
            <div className="min-w-0"><h1 className="cfg-tit">{r.conta_nome}</h1>
              <p className="rel-item-sub"><Pilula r={r} />{r.tipo_nome} · {periodo(r.de, r.ate)}{r.concluido_em ? ` · gerado ${feitoEm(r.concluido_em)}` : ""}
                {revisao?.leitura.situacao === "lida" ? ` · ${contar(revisao.leitura.lidas, "conversa lida", "conversas lidas")}` : ""}{custo ? ` · leitura: ${custo}` : ""}</p></div>
            {!andando && r.tem_dados && <div className="cfg-botoes">
              <button type="button" className="btn" disabled={ocupado} onClick={() => void gerar()} title="Refaz os números. A leitura e a revisão continuam."><RefreshCw />Gerar de novo</button>
              <button type="button" className={`btn${r.situacao === "pronto" ? " pri" : ""}`} disabled={ocupado} onClick={() => void baixar()}><Download />{mudou ? "Salvar e baixar PDF" : "Baixar PDF"}</button>
              {r.situacao === "pronto" ? <button type="button" className="btn" disabled={ocupado} onClick={() => void aprovar(false)}><Undo2 />Voltar para revisão</button>
                : <button type="button" className="btn pri rel-aprovar" disabled={ocupado} onClick={() => void aprovar(true)}><CheckCircle2 />Aprovar</button>}</div>}
          </div>
          {erro && <Alerta tipo="bad" titulo="Não deu para atualizar">{erro}</Alerta>}
          {pendente && <RecuperarRascunhoBanner className="mb-4" salvoEm={pendente.salvoEm} onDescartar={() => setPendente(null)}
            onRecuperar={() => { setEdicoes(pendente.dados); setPendente(null); }} />}
          {!andando && r.erro && r.situacao !== "erro" && <Alerta tipo="warn" titulo="A nova geração falhou. Esta é a versão anterior.">{r.erro}</Alerta>}
          {andando ? <div className="rel-gerando"><Andamento r={r} /><button type="button" className="btn sm" disabled={ocupado} onClick={() => void cancelar()}><Ban />Cancelar</button></div> : r.situacao === "erro" ? (
            <Alerta tipo="bad" titulo="O relatório não saiu">{r.erro ?? "Deu erro ao gerar."}
              <span className="rel-aviso-acoes"><button type="button" className="btn sm" disabled={ocupado} onClick={() => void gerar()}><RefreshCw />Tentar de novo</button></span></Alerta>
          ) : <AvisoDaLeitura d={dados} ocupado={ocupado} ler={() => void gerar(true)} />}
          {!andando && r.tem_dados && (
            <div className={`rel-dupla${revisao ? "" : " is-so-pdf"} is-aba-${aba}`}>
              {revisao && <div className="rel-parte">
                <div ref={abasRef} className="rel-abas" role="tablist" aria-label="Partes do relatório" onKeyDown={andarNasAbas}>
                  {abas.filter(([k, , n]) => k !== "conferir" || n || revisao.leitura.recusados?.length || revisao.textos_recusados.length).map(([k, nome, n]) => (
                    <button key={k} type="button" role="tab" aria-selected={aba === k} className={aba === k ? "on" : ""} onClick={() => trocarAba(k)}>{nome}{n ? <i>{n}</i> : null}</button>))}
                  <button type="button" role="tab" aria-selected={aba === "pdf"} className={`rel-aba-pdf${aba === "pdf" ? " on" : ""}`} onClick={() => trocarAba("pdf")}>PDF</button>
                </div>
                {aba === "pontos" && <Pontos r={revisao} rasc={rasc} abrir={setConversa} />}
                {aba === "retornos" && <Retornos r={revisao} rasc={rasc} abrir={setConversa} />}
                {aba === "bons" && <Exemplos r={revisao} rasc={rasc} abrir={setConversa} />}
                {aba === "textos" && <TextosDoRelatorio r={revisao} rasc={rasc} />}
                {aba === "conferir" && <Conferir r={revisao} abrir={setConversa} />}
              </div>}
              <PreviaDoPdf r={r} versao={versao} mudou={mudou} aoAbrir={() => { if (!r.paginas) void recarregar(); }} />
            </div>
          )}
          {/* no body: a página tem transform, que prenderia o position: fixed ao fim do conteúdo */}
          {mudou && createPortal(<div className="rel-salvar" role="region" aria-label="Alterações não salvas"><span>Alterações não salvas</span>
            <button type="button" className="btn sm ghost" disabled={ocupado} onClick={() => void descartar()}>Descartar</button>
            <button type="button" className="btn sm pri" disabled={ocupado} onClick={() => void salvar()}><Save />Salvar e atualizar o PDF</button></div>, document.body)}
        </>}
      </main>
      {conversa && r && <ConversaDoRelatorio relatorio={r} aberta={conversa} aoFechar={() => setConversa(null)} />}
    </div>
  );
}
