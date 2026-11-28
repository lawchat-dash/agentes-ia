import { useEffect, useState, type CSSProperties } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, BellRing, Check, Coins, FileSignature, FileText, Gauge, History, Library, PenLine, RotateCcw, Save, Search, Sparkles } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { enviar, quando } from "../api";
import { Alerta, Cabecalho, Carregando, Interruptor, Vazio, useAcao, useCarregar } from "../componentes/ui";
import { IconeProduto, type ProdutoVisual } from "../componentes/IconeProduto";
import "../estilo-automacao.css";
import "./resumoContrato.css";

// --------------------------------------------------------------------------- tipos
interface ConfigResumo { ligado: boolean; prompt: string; modelo: string; no_aviso: boolean; id_equipe_assinado: string | null }
interface Consumo {
  por_agente: boolean; chamadas: number; feitos: number; tokens_entrada: number; tokens_saida: number; tokens: number;
  media_tokens: number; custo_usd: number; custo_brl: number; chamadas_30d: number; tokens_30d: number; custo_brl_30d: number;
}
interface Visao {
  agente: { id: string; nome: string; produto: string | null; caso: string };
  config: ConfigResumo;
  vale: { origem: "agente" | "escritorio" | "padrao" };
  prompt_padrao: string;
  roteiro?: string;
  sugerido?: string;
  modelos: string[];
  consumo?: Consumo;
  ultimos?: { id: string; versao: number; nome: string; assinado_em: string | null; resumo: string | null }[];
}
interface ItemAgente {
  id: string; nome: string; caso: string; situacao: string; ligado: boolean; prompt_proprio: boolean;
  roteiro?: string; config?: ConfigResumo; produto_visual?: ProdutoVisual | null;
  assinados?: number; feitos?: number; ultimo?: string | null;
}

interface Roteiro { id: string; nome: string; emoji: string; descricao: string; texto: string }

const numero = (n: number) => n.toLocaleString("pt-BR");
const reais = (n: number) => n.toLocaleString("pt-BR", { style: "currency", currency: "BRL", minimumFractionDigits: 2, maximumFractionDigits: 4 });
const d = (i: number) => ({ "--d": i } as CSSProperties);
const inicial = (nome: string) => (nome || "A").trim().slice(0, 1).toUpperCase();

// --------------------------------------------------------------------------- lista de agentes
// Mesmo formato da tela Ferramentas › Follow-up: números no topo, busca e filtro, um cartão por agente com a logo do produto.
export function TelaResumosContrato() {
  const { dados, erro, recarregar } = useCarregar<ItemAgente[]>("/resumo-contrato/agentes");
  const { ocupado, executar } = useAcao();
  const [mexendo, setMexendo] = useState<string | null>(null);
  const [texto, setTexto] = useState("");
  const [filtro, setFiltro] = useState<"todos" | "ligados" | "desligados">("todos");

  const alternar = async (a: ItemAgente, ligado: boolean) => {
    setMexendo(a.id);
    const base = a.config ?? { ligado, prompt: "", modelo: "", no_aviso: true, id_equipe_assinado: null };
    const r = await executar(() => enviar(`/agentes/${a.id}/contrato/resumo`, {
      ...base, ligado, prompt: a.prompt_proprio ? base.prompt : "", modelo: base.modelo || null,
    }, "PUT"), ligado ? `Resumo ligado em ${a.nome}` : `Resumo desligado em ${a.nome}`);
    setMexendo(null);
    if (r) recarregar();
  };

  const lista = dados ?? [];
  const ligados = lista.filter((a) => a.ligado).length;
  const feitos = lista.reduce((t, a) => t + (a.feitos ?? 0), 0);
  const editados = lista.filter((a) => a.prompt_proprio).length;
  const termo = texto.trim().toLowerCase();
  const visiveis = lista.filter((a) => (filtro === "todos" || (filtro === "ligados") === a.ligado)
    && (!termo || a.nome.toLowerCase().includes(termo) || a.caso.toLowerCase().includes(termo)));

  return (
    <>
      <Cabecalho eyebrow="Automação" titulo="Resumo de contrato"
        texto="Quando o contrato é assinado, a IA lê a conversa e escreve o resumo do caso para a equipe: vai na nota do atendimento, no card do CRM e no aviso de contrato assinado. Cada agente já vem com o roteiro do seu produto."
        acoes={<Link to="/ferramentas" className="btn ghost"><ArrowLeft /> Ferramentas</Link>} />
      <div className="kpis">
        <div className="kpi"><span>Agentes</span><b>{dados ? lista.length : "…"}</b><small>da conta</small></div>
        <div className="kpi ok"><span>Com resumo ligado</span><b>{dados ? ligados : "…"}</b><small>{dados ? `${lista.length - ligados} desligado${lista.length - ligados === 1 ? "" : "s"}` : " "}</small></div>
        <div className="kpi"><span>Resumos feitos</span><b>{dados ? feitos : "…"}</b><small>contratos assinados</small></div>
        <div className="kpi"><span>Roteiros editados</span><b>{dados ? editados : "…"}</b><small>{dados ? `${lista.length - editados} no roteiro do produto` : " "}</small></div>
      </div>
      {!dados ? <Carregando erro={erro} /> : lista.length === 0 ? (
        <div className="panel"><Vazio icone={<FileText />}>Nenhum agente ainda. Ative um produto na <Link to="/biblioteca">Biblioteca</Link>.</Vazio></div>
      ) : (
        <>
          <div className="au-barra">
            <label className="au-busca"><Search /><input className="inp" placeholder="Buscar agente ou produto" aria-label="Buscar agente" value={texto} onChange={(e) => setTexto(e.target.value)} /></label>
            <div className="seg" role="radiogroup" aria-label="Filtrar">
              {([["todos", "Todos", lista.length], ["ligados", "Ligados", ligados], ["desligados", "Desligados", lista.length - ligados]] as const).map(([chave, rotulo, n]) => (
                <button key={chave} type="button" role="radio" aria-checked={filtro === chave} className={filtro === chave ? "on" : ""} onClick={() => setFiltro(chave)}>{rotulo} <span className="muted">{n}</span></button>
              ))}
            </div>
          </div>
          {visiveis.length === 0 ? <div className="panel"><Vazio icone={<Search />}>Nada com esse filtro.</Vazio></div> : (
            <div className="au-grade tres">
              {visiveis.map((a) => (
                <div key={a.id} className="au-cartao">
                  <div className="au-cartao-corpo">
                    <div className="au-cartao-cab">
                      <IconeProduto visual={a.produto_visual} apagado={!a.ligado} />
                      <div><b title={a.nome}>{a.nome}</b><small title={a.caso}>{a.caso}</small></div>
                      <span className={`chip ${a.ligado ? "ok" : ""}`}><span className="d" />{a.ligado ? "Ligado" : "Desligado"}</span>
                    </div>
                    <div className="rc-roteiro">
                      <span className="fu2-chip rc-roteiro-ic"><FileSignature size={16} /></span>
                      <div>
                        <small>{a.prompt_proprio ? "Roteiro do resumo" : "Roteiro do produto"}</small>
                        <b>{a.prompt_proprio ? "Editado pelo escritório" : (a.roteiro ?? "Do produto")}</b>
                      </div>
                      <span className={`rc-tag${a.prompt_proprio ? " editado" : ""}`}>{a.prompt_proprio ? "editado" : "sugerido"}</span>
                    </div>
                    <div className="fu-numeros">
                      <div><b>{a.assinados ?? 0}</b><span>assinados</span></div>
                      <div><b>{a.feitos ?? 0}</b><span>resumos</span></div>
                      <div><b>{a.ultimo ? quando(a.ultimo) : "—"}</b><span>último</span></div>
                    </div>
                  </div>
                  <div className="au-cartao-rodape">
                    <Link className="au-link" to={`/ferramentas/resumo-contrato/${a.id}`}><PenLine />Editar roteiro</Link>
                    <span className="sp" />
                    <span className="muted">{a.ligado ? "Ligado" : "Desligado"}</span>
                    <Interruptor rotulo={`Resumo de contrato de ${a.nome}`} ligado={a.ligado} desligado={ocupado && mexendo === a.id} aoMudar={(v) => alternar(a, v)} />
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </>
  );
}

// --------------------------------------------------------------------------- um agente
export function TelaResumoContrato() {
  const { id = "" } = useParams();
  const { dados, erro, recarregar, fresco } = useCarregar<Visao>(`/agentes/${id}/contrato/resumo`, [id], { guardar: false });
  const [form, setForm] = useState<ConfigResumo | null>(null);
  const [biblioteca, setBiblioteca] = useState(false);
  const { ocupado, executar } = useAcao();

  useEffect(() => {
    if (dados && fresco) setForm({ ...dados.config, prompt: dados.config.prompt || dados.prompt_padrao });
  }, [dados, fresco]);

  if (!dados || !form) return <Carregando erro={erro} />;
  const mudar = (parte: Partial<ConfigResumo>) => setForm({ ...form, ...parte });
  const ehPadrao = form.prompt.trim() === dados.prompt_padrao.trim();
  const salvar = async () => {
    // Modelo de IA e departamento não aparecem mais aqui: seguem como estão salvos.
    const r = await executar(() => enviar<Visao>(`/agentes/${id}/contrato/resumo`, {
      ...form, prompt: ehPadrao ? "" : form.prompt, id_equipe_assinado: form.id_equipe_assinado || null,
    }, "PUT"), "Resumo de contrato salvo");
    if (r) recarregar();
  };
  const c = dados.consumo;

  return (
    <div className="fu2 rc">
      <Cabecalho eyebrow="Ferramentas · Resumo de contrato" titulo={`Resumo de contrato · ${dados.agente.nome}`}
        texto={`Produto: ${dados.agente.caso}. Quando o lead assina, a IA lê a conversa com este roteiro e escreve o resumo do caso. Se a IA falhar, o contrato assinado segue normal, só sem o resumo.`}
        acoes={<>
          <Link to="/ferramentas/resumo-contrato" className="btn ghost"><ArrowLeft /> Agentes</Link>
          <button type="button" className="btn pri" disabled={ocupado} onClick={salvar}><Save /> Salvar</button>
        </>} />

      <div className="fu2-regras rc-regras">
        <div className="fu2-regra fu2-card" style={d(0)}>
          <span className="fu2-chip"><Sparkles size={16} /></span>
          <div className="fu2-regra-corpo"><b>Fazer o resumo do caso</b>
            <span className="aj">Quando o contrato for assinado, a IA escreve o resumo e coloca na nota do atendimento e no card do CRM.</span></div>
          <Interruptor ligado={form.ligado} aoMudar={(v) => mudar({ ligado: v })} rotulo="Fazer o resumo do contrato assinado" />
        </div>
        <div className="fu2-regra fu2-card" style={d(1)}>
          <span className="fu2-chip"><BellRing size={16} /></span>
          <div className="fu2-regra-corpo"><b>Levar no aviso de contrato assinado</b>
            <span className="aj">O aviso para a equipe espera o resumo ficar pronto e vai junto com ele.</span></div>
          <Interruptor ligado={form.no_aviso} aoMudar={(v) => mudar({ no_aviso: v })} rotulo="Levar o resumo no aviso à equipe" />
        </div>
      </div>

      <section className="fu2-card fu2-painel rc-bloco" style={d(2)}>
        <div className="fu2-ph">
          <h3><FileSignature size={16} className="c-verde" />Roteiro do resumo</h3>
          <div className="rc-ph-acoes">
            {ehPadrao
              ? <span className="rc-tag">sugerido para {dados.agente.caso}</span>
              : <span className="rc-tag editado">editado</span>}
            {!ehPadrao && <button type="button" className="fu2-btn-borda" onClick={() => mudar({ prompt: dados.prompt_padrao })}><RotateCcw size={14} />Voltar ao sugerido</button>}
            <button type="button" className="fu2-btn-borda rc-bib-btn" onClick={() => setBiblioteca(true)}><Library size={14} />Biblioteca de roteiros</button>
          </div>
        </div>
        <p className="fu2-sub">
          {ehPadrao
            ? <>Este é o roteiro <b>{dados.roteiro ? `modelo ${dados.roteiro}` : "do produto"}</b>, escolhido pelo produto do agente. Edite à vontade: o que você mudar vale só para este agente.</>
            : <>Você editou o roteiro deste agente. Para voltar ao modelo do produto, use <b>Voltar ao sugerido</b>.</>}
        </p>
        <textarea className="rc-texto" rows={18} value={form.prompt}
          onChange={(e) => mudar({ prompt: e.target.value })} aria-label="Roteiro do resumo do contrato" />
        <BibliotecaRoteiros aberta={biblioteca} aoFechar={() => setBiblioteca(false)} sugerido={dados.sugerido} atual={form.prompt}
          aoEscolher={(texto) => { mudar({ prompt: texto }); setBiblioteca(false); }} />
        {dados.vale.origem === "escritorio" && ehPadrao && (
          <div style={{ marginTop: 10 }}><Alerta tipo="info">O escritório tem um roteiro próprio em Integrações › ZapSign, e ele vale enquanto este agente usar o sugerido.</Alerta></div>
        )}
      </section>

      {c && (
        <section className="fu2-card fu2-painel rc-bloco" style={d(3)}>
          <div className="fu2-ph"><h3><Gauge size={16} className="c-azul" />Consumo do resumo</h3>
            <span className="fu2-tot">{c.por_agente ? "deste agente" : "do escritório inteiro"}</span></div>
          <div className="rc-nums">
            <Numero icone={<FileText size={16} />} rotulo="Resumos feitos" valor={numero(c.feitos)} />
            <Numero icone={<Sparkles size={16} />} rotulo="Média por resumo" valor={`${numero(c.media_tokens)}`} detalhe="tokens" />
            <Numero icone={<Coins size={16} />} rotulo="Custo total" valor={reais(c.custo_brl)} detalhe={`${numero(c.tokens)} tokens`} />
            <Numero icone={<History size={16} />} rotulo="Últimos 30 dias" valor={reais(c.custo_brl_30d)} detalhe={`${numero(c.chamadas_30d)} resumo(s)`} />
          </div>
          <span className="fu2-ajuda">O custo entra em Créditos como as outras chamadas da IA.</span>
        </section>
      )}

      <section className="fu2-card fu2-painel rc-bloco" style={d(4)}>
        <div className="fu2-ph"><h3><History size={16} className="c-verde" />Últimos resumos</h3>
          <span className="fu2-tot">{dados.ultimos?.length ?? 0}</span></div>
        {!dados.ultimos?.length ? <Vazio icone={<FileText />}>Nenhum contrato assinado neste agente ainda.</Vazio> : (
          <div className="rc-ultimos">
            {dados.ultimos.map((u) => (
              <div key={u.id} className="rc-ult">
                <div className="rc-ult-topo">
                  <span className="rc-av sm" aria-hidden>{inicial(u.nome || "L")}</span>
                  <b>{u.nome || "Lead"}</b>
                  <span className="hr">versão {u.versao} · assinado {quando(u.assinado_em)}</span>
                </div>
                <div className="rc-ult-txt">{u.resumo || <span className="muted">Sem resumo (desligado ou a IA não conseguiu).</span>}</div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

function Numero({ icone, rotulo, valor, detalhe }: { icone: React.ReactNode; rotulo: string; valor: string; detalhe?: string }) {
  return (
    <div className="rc-num">
      <span className="fu2-chip">{icone}</span>
      <div><small>{rotulo}</small><b>{valor}</b>{detalhe && <em>{detalhe}</em>}</div>
    </div>
  );
}

/** Pop-up com os roteiros prontos, um por produto: escolhe à esquerda, vê o texto à direita e usa no editor. */
function BibliotecaRoteiros({ aberta, aoFechar, aoEscolher, sugerido, atual }: {
  aberta: boolean; aoFechar: () => void; aoEscolher: (texto: string) => void; sugerido?: string; atual: string;
}) {
  const { dados, erro } = useCarregar<Roteiro[]>("/resumo-contrato/modelos");
  const [sel, setSel] = useState<string | null>(null);
  useEffect(() => { if (aberta) setSel(sugerido ?? null); }, [aberta, sugerido]);
  const lista = dados ?? [];
  const escolhido = lista.find((m) => m.id === sel) ?? lista[0];
  const emUso = (m: Roteiro) => m.texto.trim() === atual.trim();
  return (
    <Dialog open={aberta} onOpenChange={(v) => { if (!v) aoFechar(); }}>
      <DialogContent className="max-w-5xl max-h-[88vh] flex flex-col gap-0 p-0 overflow-hidden">
        <DialogHeader className="p-6 pb-3 text-left space-y-1">
          <DialogTitle className="flex items-center gap-2"><Library className="size-5 text-emerald-600" />Biblioteca de roteiros</DialogTitle>
          <DialogDescription>Escolha o produto e use o roteiro pronto. Ele entra no editor e você pode ajustar antes de salvar.</DialogDescription>
        </DialogHeader>
        {!dados ? <div className="px-6 pb-6"><Carregando erro={erro} /></div> : (
          <div className="rc-bib">
            <div className="rc-bib-lista" role="listbox" aria-label="Produtos">
              {lista.map((m) => (
                <button key={m.id} type="button" role="option" aria-selected={escolhido?.id === m.id}
                  className={`rc-bib-item${escolhido?.id === m.id ? " on" : ""}`} onClick={() => setSel(m.id)}>
                  <span className="rc-bib-em" aria-hidden>{m.emoji}</span>
                  <span className="rc-bib-txt"><b>{m.nome}</b><small>{m.descricao}</small></span>
                  {m.id === sugerido && <span className="rc-tag">sugerido</span>}
                  {emUso(m) && m.id !== sugerido && <span className="rc-tag">em uso</span>}
                </button>
              ))}
            </div>
            {escolhido && (
              <div className="rc-bib-ver">
                <div className="rc-bib-ver-topo">
                  <b>{escolhido.emoji} {escolhido.nome}</b>
                  {emUso(escolhido)
                    ? <span className="rc-bib-uso"><Check size={14} />Em uso neste agente</span>
                    : <button type="button" className="btn pri sm" onClick={() => aoEscolher(escolhido.texto)}><Check />Usar este roteiro</button>}
                </div>
                <pre className="rc-bib-texto">{escolhido.texto}</pre>
              </div>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
