// Superadmin > Configurações > Relatório de atendimento (dono, 27/12): escolher a conta e os dias, gerar, revisar e baixar o PDF.
// Nada sai daqui para o cliente: a equipe baixa o PDF e manda.
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Ban, Building2, Check, ChevronDown, Copy, Download, FileText, MoreHorizontal, RefreshCw, Search, Sparkles, Trash2 } from "lucide-react";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { api, enviar } from "../../api";
import { Alerta, Interruptor, Modal, useAcao, useAvisar, useCarregar, useConfirmar } from "../../componentes/ui";
import { contar, diasEntre, feitoEm, fraseDoClaude, gasto, inteiro, linkDoPdf, mesPassado, periodo, ultimaSemana, ultimosDias, vivo, type Relatorio, type Tela } from "./tipos";
import "../adminRelatorioDiario.css";
import "./relatorios.css";

const A_CADA_MS = 2500;
const normal = (t: string) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const revisao = (id: number) => `/admin/configuracoes/atendimento/${id}`;

/** A conta, com busca pelo nome. */
function SeletorConta({ contas, valor, aoEscolher }: { contas: Tela["contas"]; valor: string | null; aoEscolher: (id: string) => void }) {
  const [aberto, setAberto] = useState(false);
  const [busca, setBusca] = useState("");
  const atual = contas.find((c) => c.id === valor);
  const lista = useMemo(() => { const q = normal(busca.trim()); return contas.filter((c) => !q || normal(c.nome).includes(q)); }, [contas, busca]);
  const escolher = (id: string) => { aoEscolher(id); setAberto(false); };
  return (
    <Popover open={aberto} onOpenChange={(v) => { setAberto(v); if (!v) setBusca(""); }}>
      <PopoverTrigger asChild>
        <button type="button" className={`cfg-gatilho ${aberto ? "aberto" : ""}`} aria-label={`Conta: ${atual?.nome ?? "nenhuma"}`}>
          <Building2 size={15} className="cfg-gatilho-ic" />
          <span className={`cfg-gatilho-txt${atual ? "" : " vazio"}`}>{atual ? atual.nome : "Escolha a conta"}</span>
          <ChevronDown size={16} className="cfg-gatilho-seta" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" sideOffset={6} className="rel-contas">
        <div className="cfg-busca"><Search size={15} />
          <input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder={`Buscar entre ${contas.length} contas…`} aria-label="Buscar conta"
            onKeyDown={(e) => { if (e.key === "Enter" && lista[0]) escolher(lista[0].id); }} /></div>
        <div className="cfg-lista-op">
          {lista.map((c) => (
            <button key={c.id} type="button" className={`cfg-op ${c.id === valor ? "on" : ""}`} aria-pressed={c.id === valor} onClick={() => escolher(c.id)}>
              <span className="cfg-op-av">{(c.nome.trim()[0] ?? "?").toUpperCase()}</span>
              <span className="cfg-op-nome">{c.nome}</span>
              {c.id === valor && <Check size={15} className="cfg-op-ok" />}
            </button>
          ))}
          {!lista.length && <div className="cfg-op-vazio">Nenhuma conta com "{busca}".</div>}
        </div>
      </PopoverContent>
    </Popover>
  );
}

export function BotaoFrase({ id, pri }: { id: number; pri?: boolean }) {
  const avisar = useAvisar();
  const copiar = async () => {
    try { await navigator.clipboard.writeText(fraseDoClaude(id)); avisar("Frase copiada. Cole no Claude Code, na pasta do projeto."); }
    catch { avisar(`Não deu para copiar. A frase é: ${fraseDoClaude(id)}`, "bad"); }
  };
  return <button type="button" className={`btn sm ${pri ? "pri" : ""}`} onClick={() => void copiar()}><Copy />Copiar frase para o Claude Code</button>;
}

type Previa = { pronto: boolean; falhou?: boolean; leads?: number; contratos?: number; conversas?: number };

/** Os números do período antes de gerar, pela base do Placar. */
function usePrevia(conta: string | null, de: string, ate: string, vale: boolean) {
  const [previa, setPrevia] = useState<Previa | null>(null);
  useEffect(() => {
    setPrevia(null);
    if (!conta || !vale) return;
    let vivo = true, espera = 0;
    const ler = () => api<Previa>(`/relatorios-atendimento/previa?conta=${conta}&de=${de}&ate=${ate}`)
      .then((p) => { if (!vivo) return; setPrevia(p); if (!p.pronto) espera = window.setTimeout(ler, 5000); })       // o painel acabou de subir: conta já já
      .catch(() => { if (vivo) setPrevia({ pronto: false, falhou: true }); });
    espera = window.setTimeout(ler, 250);
    return () => { vivo = false; window.clearTimeout(espera); };
  }, [conta, de, ate, vale]);
  return previa;
}

const PERIODOS: { codigo: string; rotulo: string; dias: (hoje: string) => [string, string] }[] = [
  { codigo: "semana", rotulo: "Última semana (sáb a sex)", dias: ultimaSemana },
  { codigo: "7", rotulo: "7 dias", dias: (h) => ultimosDias(h, 7) },
  { codigo: "15", rotulo: "15 dias", dias: (h) => ultimosDias(h, 15) },
  { codigo: "30", rotulo: "30 dias", dias: (h) => ultimosDias(h, 30) },
  { codigo: "mes", rotulo: "Mês passado", dias: mesPassado },
];

function Gerar({ dados, recarregar }: { dados: Tela; recarregar: () => void }) {
  const ir = useNavigate();
  const { ocupado, executar } = useAcao();
  const avisar = useAvisar();
  const [conta, setConta] = useState<string | null>(null);
  const [[de, ate], setDatas] = useState<[string, string]>(() => ultimaSemana(dados.hoje));
  const [ler, setLer] = useState(true);
  const [existe, setExiste] = useState<Relatorio | null>(null);
  const dias = de && ate ? diasEntre(de, ate) : 0;
  const problema = !de || !ate ? "Escolha os dois dias." : dias < 1 ? "A data final vem antes da inicial." : ate > dados.hoje ? "O período não pode passar de hoje."
    : dias > dados.max_dias ? `Escolha até ${dados.max_dias} dias por relatório.` : null;
  const previa = usePrevia(conta, de, ate, !problema);
  const vazio = previa?.pronto === true && !previa.leads && !previa.contratos && !previa.conversas;
  const lendo = dados.leitura.ligada && ler;

  const pedir = async () => {
    const r = await executar(() => enviar<{ novo: boolean; relatorio: Relatorio }>("/relatorios-atendimento", { conta, tipo: "atendimento", de, ate, com_leitura: ler }));
    if (!r) return;
    recarregar();
    if (!r.novo) setExiste(r.relatorio); else avisar("Gerando. Pode sair desta tela, ele continua.");
  };
  const deNovo = async (r: Relatorio) => {
    setExiste(null);
    if (await executar(() => enviar(`/relatorios-atendimento/${r.id}/gerar`, { com_leitura: ler }), "Gerando de novo.")) recarregar();
  };

  return (
    <section className="rel-gerar" aria-label="Gerar relatório">
      <div className="rel-campos">
        <div className="rel-campo rel-campo-conta"><span>Conta</span><SeletorConta contas={dados.contas} valor={conta} aoEscolher={setConta} /></div>
        <label className="rel-campo"><span>De</span><input type="date" className="inp" value={de} max={dados.hoje} onChange={(e) => setDatas([e.target.value, ate])} /></label>
        <label className="rel-campo"><span>Até</span><input type="date" className="inp" value={ate} max={dados.hoje} onChange={(e) => setDatas([de, e.target.value])} /></label>
      </div>
      <div className="rel-atalhos" role="group" aria-label="Períodos prontos">
        {PERIODOS.map((p) => {
          const [a, b] = p.dias(dados.hoje);
          return <button key={p.codigo} type="button" aria-pressed={a === de && b === ate} className={a === de && b === ate ? "on" : ""} onClick={() => setDatas([a, b])}>{p.rotulo}</button>;
        })}
        {!problema && <span>{contar(dias, "dia", "dias")}</span>}
      </div>
      {dados.leitura.ligada && (
        <div className="rel-leitura"><Interruptor ligado={ler} aoMudar={setLer} rotulo="Ler as conversas" />
          <span><b>Ler as conversas</b><small>É a leitura que acha os pontos de melhoria e os bons exemplos. O gasto aparece aqui, só para a LawChat.</small></span></div>
      )}
      <div className="rel-gerar-pe">
        <p className={problema || vazio ? "rel-previa is-erro" : "rel-previa"} role="status">
          {problema ?? (!conta ? "Escolha a conta para ver o que teve no período."
            : !previa ? "Contando…" : previa.falhou ? "Não deu para contar agora. Já dá para gerar." : !previa.pronto ? "O painel está terminando de abrir. Já dá para gerar."
              : vazio ? "Esta conta não teve movimento nesses dias."
                : <><b>{contar(previa.leads ?? 0, "lead", "leads")}</b> · <b>{contar(previa.contratos ?? 0, "contrato", "contratos")}</b> · <b>{contar(previa.conversas ?? 0, "conversa", "conversas")}</b> com movimento no período</>)}
        </p>
        <button type="button" className="btn pri rel-botao" disabled={ocupado || !conta || Boolean(problema) || vazio || !dados.liberado} onClick={() => void pedir()}>
          {lendo ? <Sparkles /> : <FileText />}Gerar relatório</button>
      </div>
      {existe && (
        <Modal titulo="Este relatório já existe" largura={480} aoFechar={() => setExiste(null)}
          texto={<>{existe.conta_nome}, {periodo(existe.de, existe.ate)}. {vivo(existe) ? "Ele está sendo gerado agora." : `${existe.concluido_em ? "Gerado" : "Pedido"} ${feitoEm(existe.concluido_em ?? existe.criado_em)}.`}</>}
          rodape={<><button type="button" className="btn ghost" onClick={() => setExiste(null)}>Fechar</button>
            {!vivo(existe) && <button type="button" className="btn" disabled={ocupado} onClick={() => void deNovo(existe)}><RefreshCw />Gerar de novo</button>}
            {existe.tem_dados && !vivo(existe) && <button type="button" className="btn pri" data-autofocus="" onClick={() => ir(revisao(existe.id))}>Abrir o que existe</button>}</>} />
      )}
    </section>
  );
}

const ROTULO: Record<Relatorio["situacao"], [string, string]> = {
  na_fila: ["Na fila", ""], gerando: ["Gerando", "tipo"], para_revisar: ["Para revisar", "rel-revisar"], pronto: ["Aprovado", "ok"], erro: ["Não saiu", "erro"],
};

export function Pilula({ r }: { r: Relatorio }) {
  const [texto, classe] = ROTULO[r.situacao];
  return <span className={`rd-pill ${classe}`}>{texto}</span>;
}

export function Andamento({ r }: { r: Relatorio }) {
  const a = r.andamento ?? {}, total = a.total ?? 0, feito = Math.min(a.feito ?? 0, total);
  const texto = r.parado ? "O painel reiniciou no meio. Retomando de onde parou…" : r.situacao === "na_fila" ? "Na fila: gera um relatório por vez." : a.etapa ?? "Começando…";
  return (
    <div className="rel-andamento" role="status">
      <span>{texto}{r.situacao === "gerando" && !r.parado && total > 1 ? `: ${inteiro(feito)} de ${inteiro(total)}${a.etapa?.startsWith("Lendo") || a.etapa?.startsWith("Conferindo") ? " partes" : ""}` : ""}</span>
      <div className={`rel-barra${total > 1 && !r.parado ? "" : " is-andando"}`}><i style={total > 1 && !r.parado ? { width: `${Math.max(4, (feito / total) * 100)}%` } : undefined} /></div>
    </div>
  );
}

function resumoDaLinha(r: Relatorio): string {
  const s = r.resumo ?? {}, p = s.pontos;
  if (s.leads === undefined) return "";
  return [contar(s.leads, "lead", "leads"), contar(s.contratos ?? 0, "contrato", "contratos"),
    p && contar(p.equipe + p.supervisao, "ponto do comercial", "pontos do comercial"), p && contar(p.ia, "ponto da IA", "pontos da IA"),
    s.retornos ? `${contar(s.retornos, "lead", "leads")} para chamar` : ""].filter(Boolean).join(" · ");
}

function Linha({ r, tela, recarregar }: { r: Relatorio; tela: Tela; recarregar: () => void }) {
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  const andando = vivo(r), semLeitura = r.resumo?.leitura && r.resumo.leitura.situacao !== "lida";
  const custo = gasto(r.custo, tela.cotacao);
  const fazer = async (acao: () => Promise<unknown>, aviso: string) => { if ((await executar(acao, aviso)) !== undefined) recarregar(); };
  const gerar = async () => {
    if (r.tem_dados && !(await confirmar({ titulo: "Gerar de novo?", confirmar: "Gerar de novo",
      texto: "Os números são refeitos com o que a conta tem agora. As conversas já lidas e o que você mudou na revisão continuam." }))) return;
    await fazer(() => enviar(`/relatorios-atendimento/${r.id}/gerar`, {}), "Gerando de novo.");
  };
  const cancelar = async () => {
    if (!r.concluido_em && !(await confirmar({ titulo: "Cancelar e excluir?", texto: "Este relatório ainda não ficou pronto. O que já foi lido se perde.", confirmar: "Cancelar e excluir", cancelar: "Continuar gerando", perigo: true }))) return;
    await fazer(() => enviar(`/relatorios-atendimento/${r.id}/cancelar`, {}), r.concluido_em ? "Cancelado. A versão anterior continua aqui." : "Geração cancelada.");
  };
  const excluir = async () => {
    if (!(await confirmar({ titulo: "Excluir este relatório?", confirmar: "Excluir", perigo: true,
      texto: <>{r.conta_nome}, {periodo(r.de, r.ate)}. O PDF, a revisão e a leitura das conversas somem daqui e não voltam.</> }))) return;
    await fazer(() => api(`/relatorios-atendimento/${r.id}`, { metodo: "DELETE" }), "Relatório excluído.");
  };
  return (
    <li className="rel-item">
      {janela}
      <span className="rel-item-ic" aria-hidden><FileText size={18} /></span>
      <div className="rel-item-corpo">
        <div className="rel-item-topo">{r.tem_dados && !andando ? <Link to={revisao(r.id)}>{r.conta_nome}</Link> : <b>{r.conta_nome}</b>}<Pilula r={r} />
          {r.situacao !== "erro" && !andando && semLeitura && <span className="rd-pill rel-falta">{r.resumo?.leitura?.situacao === "parcial" ? "Leitura pela metade" : "Sem leitura das conversas"}</span>}</div>
        <p className="rel-item-sub">{r.tipo_nome} · {periodo(r.de, r.ate)} · {andando || !r.concluido_em ? "pedido" : "gerado"} {feitoEm(r.concluido_em && !andando ? r.concluido_em : r.criado_em)}{r.criado_por ? ` por ${r.criado_por}` : ""}{custo ? ` · leitura: ${custo}` : ""}</p>
        {andando ? <Andamento r={r} /> : r.situacao === "erro" ? <p className="rel-item-erro" role="alert">{r.erro ?? "Deu erro ao gerar."}</p> : <><p className="rel-item-num">{resumoDaLinha(r)}</p>{r.erro && <p className="rel-item-erro">A nova geração falhou; esta é a versão anterior. {r.erro}</p>}</>}
      </div>
      <div className="rel-item-acoes">
        {andando ? <button type="button" className="btn sm" disabled={ocupado} onClick={() => void cancelar()}><Ban />Cancelar</button> : <>
          {r.tem_dados && r.situacao !== "erro" && <><Link className="btn sm pri" to={revisao(r.id)}>{r.situacao === "pronto" ? "Abrir" : "Revisar"}</Link>
            <a className="btn sm" href={linkDoPdf(r.id, true)}><Download />Baixar PDF</a></>}
          {r.situacao === "erro" && <button type="button" className="btn sm pri" disabled={ocupado} onClick={() => void fazer(() => enviar(`/relatorios-atendimento/${r.id}/gerar`, {}), "Tentando de novo.")}><RefreshCw />Tentar de novo</button>}
          <DropdownMenu>
            <DropdownMenuTrigger asChild><button type="button" className="btn sm rel-mais" aria-label={`Mais opções de ${r.conta_nome}`}><MoreHorizontal /></button></DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {r.situacao !== "erro" && <DropdownMenuItem onSelect={() => void gerar()}><RefreshCw size={14} className="mr-2" />Gerar de novo</DropdownMenuItem>}
              <DropdownMenuItem onSelect={() => void excluir()}><Trash2 size={14} className="mr-2" />Excluir</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu></>}
      </div>
    </li>
  );
}

export function RelatoriosPdf({ titulo }: { titulo: string }) {
  const { dados, erro, recarregar } = useCarregar<Tela>("/relatorios-atendimento");
  const [busca, setBusca] = useState("");
  const andando = dados?.relatorios.some(vivo) ?? false;
  useEffect(() => {
    if (!andando) return;
    const t = window.setInterval(() => { if (!document.hidden) void recarregar(); }, A_CADA_MS);
    return () => window.clearInterval(t);
  }, [andando, recarregar]);
  useEffect(() => {                                                              // a leitura feita no Claude Code aparece ao voltar para a tela
    const aoVoltar = () => { if (!document.hidden) void recarregar(); };
    window.addEventListener("focus", aoVoltar);
    return () => window.removeEventListener("focus", aoVoltar);
  }, [recarregar]);
  const lista = useMemo(() => { const q = normal(busca.trim()); return (dados?.relatorios ?? []).filter((r) => !q || normal(r.conta_nome).includes(q)); }, [dados, busca]);
  return (
    <div className="rel">
      <div className="cfg-cabeca"><h1 className="cfg-tit">{titulo}</h1></div>
      {!dados ? <div className="cfg-carregando">{erro ?? "Carregando…"}</div> : <>
        {!dados.liberado && <Alerta tipo="warn" titulo="Falta liberar no banco">{dados.aviso}</Alerta>}
        <p className="rel-intro">Escolha a conta e os dias. O relatório mostra o que funcionou, onde a equipe e a IA podem melhorar e quem vale chamar de novo, com a conversa
          que prova cada ponto. Você revisa, baixa o PDF e manda ao cliente: <b>nada sai daqui sozinho</b>.</p>
        <Gerar key={dados.hoje} dados={dados} recarregar={() => void recarregar()} />
        {!dados.leitura.ligada && (
          <details className="rel-ajuda"><summary><Sparkles size={15} />Como ler as conversas (sem custo de API)</summary>
            <p>O botão gera os números do Placar, os contatos que faltaram e os erros da IA já confirmados. Os pontos que só aparecem lendo as conversas entram com a leitura do Claude Code:</p>
            <ol><li>Gere o relatório e clique em <b>Copiar frase para o Claude Code</b>.</li>
              <li>Cole a frase no Claude Code, neste computador, na pasta do projeto.</li>
              <li>Quando ele terminar, volte para cá: o relatório aparece completo, para revisar e baixar.</li></ol>
          </details>
        )}
        <section className="rel-lista-bloco">
          <div className="rel-lista-topo"><h2 className="cfg-bloco-tit">Relatórios gerados</h2>
            {dados.relatorios.length > 6 && <label className="cfg-busca rel-filtro"><Search size={15} /><input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Filtrar pela conta" aria-label="Filtrar pela conta" /></label>}</div>
          {!dados.relatorios.length ? <p className="rel-vazio">Nenhum relatório ainda. O primeiro que você gerar aparece aqui.</p>
            : !lista.length ? <p className="rel-vazio">Nenhum relatório de conta com "{busca}".</p>
              : <ul className="rel-lista">{lista.map((r) => <Linha key={r.id} r={r} tela={dados} recarregar={() => void recarregar()} />)}</ul>}
        </section>
      </>}
    </div>
  );
}
