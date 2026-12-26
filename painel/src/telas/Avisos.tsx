// Ferramentas › Avisos no WhatsApp. A conta cria o GRUPO DE ALERTA (dono, 17/12: o número da LawChat cria um grupo por
// conta, com o titular dentro e o link de convite para a equipe; todos os avisos saem nele pela LawChat, com canal oficial
// ou não) e liga os avisos que quer, cada um com o texto da mensagem. Só aparecem os avisos que o sistema dispara de verdade.
// Backend: app/gestao/rotas_avisos.py (/avisos, /avisos/grupo, /avisos/ligados, /avisos/item/:chave) e app/grupo_alerta.py.
import BotaoBrilho from "@/components/reactbits/BotaoBrilho";
import BellToggle from "@/components/reactbits/BellToggle";
import { Fragment, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle, ArrowLeft, BadgeCheck, Bell, BookX, BotOff, Building2, Check, ClipboardList, Contact, Copy, EarOff, FileCheck,
  FileSearch, FileSignature, FileX, Hand, Handshake, Image, Link2, MapPinOff, MessageSquareWarning, Mic, PenOff, Pencil,
  PhoneCall, Plus, Printer, RefreshCw, RotateCcw, Scale, Search, Send, ShieldAlert, Shuffle, Trash2, UserPlus, UserRound, UserX, Users, Video, X,
} from "lucide-react";
import { api, enviar, ErroApi } from "../api";
import { Carregando, Modal, useAcao, useAvisar, useCarregar, useConfirmar } from "../componentes/ui";
import { useSessao } from "../sessao";
import "../estilo-automacao.css";

// --------------------------------------------------------------------------- tipos
interface Canal { id: string; numero: string; nome: string | null; tipo: string | null; tipo_helena: string | null; ativo: boolean; agente: string | null; oficial: boolean; pode_enviar: boolean }
interface Pessoa { rotulo: string; numero: string }
interface Item { chave: string; nome: string; descricao: string; icone: string; acoes: string[]; pausa: boolean; etapas: string; emoji: string; ligado: boolean; configurado: boolean; padrao: boolean; nome_interno: string; modelo: string; modelo_padrao: string }
interface Grupo { chave: string; titulo: string; emoji: string; sobre: string; itens: Item[] }
interface GrupoAlerta { nome: string; link: string | null; ativo: boolean; titular: string | null; foto_ok: boolean; descricao_ok: boolean; criado_em: string | null }
interface Dados {
  grupo: GrupoAlerta | null; grupo_nome_sugerido: string; titular_sugerido: string | null;
  numero_envio: Canal | null; numero_escolhido: boolean; canais: Canal[]; destinatarios: Pessoa[]; grupos: Grupo[];
  antigos: { tipo_evento: string; nome: string; habilitada: boolean }[];
  marcadores: { chave: string; rotulo: string }[]; exemplo: Record<string, string>;
  agentes: { total: number; com_avisos: string[]; sem_avisos: string[] };
}

const ICONES: Record<string, typeof Bell> = {
  "user-plus": UserPlus, "badge-check": BadgeCheck, handshake: Handshake, "clipboard-list": ClipboardList, "file-signature": FileSignature,
  "file-check": FileCheck, "user-x": UserX, "user-round": UserRound, scale: Scale, "book-x": BookX, mic: Mic, video: Video,
  contact: Contact, shuffle: Shuffle, image: Image, "map-pin-off": MapPinOff, printer: Printer, "alert-triangle": AlertTriangle,
  "bot-off": BotOff, hand: Hand, "file-search": FileSearch, "phone-call": PhoneCall, building: Building2,
  "message-warning": MessageSquareWarning, "ear-off": EarOff, "pen-off": PenOff, "file-x": FileX, "shield-alert": ShieldAlert,
};
// Uma cor por origem do aviso: funil (verde), o lead (azul), contrato (âmbar) e sistema/IA (vermelho).
const COR_GRUPO: Record<string, string> = { funil: "#00A32C", lead: "#2563EB", contrato: "#D97706", sistema: "#DC2626" };
const corDo = (grupo: string, _item: Item) => COR_GRUPO[grupo] ?? "#00A32C";

// --------------------------------------------------------------------------- prévia do WhatsApp
const MARCADOR = /\{\{\s*([a-z_]+)\s*\}\}/g;
/** Mesma regra do envio (app/notificacoes.renderizar_modelo): linha com dado vazio some. */
function renderizar(modelo: string, valores: Record<string, string>): string {
  const linhas = modelo.replace(/\r\n/g, "\n").split("\n").filter((l) => [...l.matchAll(MARCADOR)].every((m) => (valores[m[1]] ?? "").trim()));
  return linhas.map((l) => l.replace(MARCADOR, (_, c) => valores[c] ?? "")).join("\n").replace(/\n{3,}/g, "\n\n").trim();
}
function emLinha(texto: string): ReactNode[] {
  return texto.split(/(`[^`\n]+`|\*[^*\n]+\*|_[^_\n]+_|~[^~\n]+~)/g).map((p, i) => {
    if (p.length > 2 && p.startsWith("`") && p.endsWith("`")) return <code key={i}>{p.slice(1, -1)}</code>;
    if (p.length > 2 && p.startsWith("*") && p.endsWith("*")) return <b key={i}>{p.slice(1, -1)}</b>;
    if (p.length > 2 && p.startsWith("_") && p.endsWith("_")) return <i key={i}>{p.slice(1, -1)}</i>;
    if (p.length > 2 && p.startsWith("~") && p.endsWith("~")) return <s key={i}>{p.slice(1, -1)}</s>;
    return <Fragment key={i}>{p}</Fragment>;
  });
}
function BalaoWhatsApp({ texto }: { texto: string }) {
  const hora = new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  return (
    <div className="av-zap" aria-live="polite">
      <div className="av-zap-topo"><span style={{ width: 8, height: 8, borderRadius: 9, background: "#25D366" }} />Como chega no WhatsApp</div>
      <div className="av-zap-fundo">
        <div className="av-balao">
          {texto ? texto.split("\n").map((linha, i) => linha.startsWith("> ")
            ? <blockquote key={i}>{emLinha(linha.slice(2))}</blockquote>
            : <Fragment key={i}>{emLinha(linha)}{"\n"}</Fragment>) : <span className="muted">Mensagem vazia.</span>}
          <small>{hora} ✓✓</small>
        </div>
      </div>
    </div>
  );
}

// --------------------------------------------------------------------------- tela
export function TelaAvisos() {
  const { escritorio } = useSessao();
  const { dados, erro, recarregar } = useCarregar<Dados>("/avisos", [escritorio]);
  const { ocupado, executar } = useAcao();
  const [confirmar, janelaConfirmar] = useConfirmar();
  const [janela, setJanela] = useState<null | "grupo" | "membros" | "gerenciar">(null);
  const avisar = useAvisar();
  const [editando, setEditando] = useState<{ item: Item; grupo: string } | null>(null);
  const [ajustar, setAjustar] = useState<boolean | null>(null);
  // Liga/desliga muda na hora na tela (dono, 17/12: "aperto e fica carregando"); o servidor confirma por trás.
  const [marcadoNaTela, setMarcadoNaTela] = useState<Record<string, boolean>>({});

  const itens = useMemo(() => (dados?.grupos ?? []).flatMap((g) => g.itens.map((i) => ({
    ...i, ligado: marcadoNaTela[i.chave] ?? i.ligado, grupo: g.chave }))), [dados, marcadoNaTela]);
  if (!dados) return <><Topo /><Carregando erro={erro} /></>;

  const ligados = itens.filter((i) => i.ligado).length;
  const passos = [Boolean(dados.grupo), ligados > 0];
  const feitos = passos.filter(Boolean).length;
  const aberta = ajustar ?? feitos < 2;
  const copiarLink = async () => {
    if (!dados.grupo?.link) return;
    try { await navigator.clipboard.writeText(dados.grupo.link); avisar("Link de convite copiado."); }
    catch { avisar(dados.grupo.link); }
  };
  const novoLink = async () => {
    if (!(await confirmar({ titulo: "Gerar novo link?", confirmar: "Gerar novo link",
      texto: "O link atual para de funcionar. Quem já está no grupo continua; a descrição do grupo passa a mostrar o link novo." }))) return;
    executar(async () => { await api("/avisos/grupo/novo-link", { metodo: "POST" }); await recarregar(); }, "Novo link gerado.");
  };
  const alternar = async (item: Item, v: boolean) => {
    setMarcadoNaTela((m) => ({ ...m, [item.chave]: v }));
    try {
      await enviar(`/avisos/item/${item.chave}`, { ligado: v }, "PUT");
      avisar(v ? `"${item.nome}" ligado.` : `"${item.nome}" desligado.`);
      void recarregar();                                   // "Enviar teste" e os antigos dependem do que ficou salvo
    } catch (e) {
      setMarcadoNaTela((m) => ({ ...m, [item.chave]: !v }));
      avisar(`Não deu para ${v ? "ligar" : "desligar"} "${item.nome}": ${(e as Error).message}`, "bad");
    }
  };
  // Conjunto padrão da LawChat (dono, 21/12): um clique liga o que todo cliente recebe; o que já estava ligado continua.
  const padroes = itens.filter((i) => i.padrao).map((i) => i.chave);
  const faltaPadrao = itens.some((i) => i.padrao && !i.ligado);
  const ativarPadrao = () => ligarVarios(padroes, `Notificações padrão ativadas (${padroes.length} avisos).`);
  const ligarVarios = (chaves: string[], rotulo: string) => {
    const ligadosAgora = itens.filter((i) => i.ligado).map((i) => i.chave);
    const todos = [...new Set([...ligadosAgora, ...chaves])];
    setMarcadoNaTela((m) => ({ ...m, ...Object.fromEntries(chaves.map((c) => [c, true])) }));
    executar(async () => { await enviar("/avisos/ligados", { ligados: todos }, "PUT"); await recarregar(); setMarcadoNaTela({}); }, rotulo);
  };
  const apagarAntigo = async (a: Dados["antigos"][number]) => {
    if (!(await confirmar({ titulo: "Apagar aviso antigo?", perigo: true, confirmar: "Apagar",
      texto: <><b>{a.nome}</b> está fora da lista de avisos ({a.tipo_evento}). Os avisos da lista já cobrem esse acontecimento.</> }))) return;
    executar(async () => { await api(`/notificacoes/${encodeURIComponent(a.tipo_evento)}`, { metodo: "DELETE" }); await recarregar(); }, "Aviso antigo apagado.");
  };

  return (
    <>
      {janelaConfirmar}
      <Topo />


      {!aberta ? (
        <div className="av-faixa">
          <span className="ok"><Check />Configuração concluída</span>
          <span className="pt">·</span><span><Users size={14} style={{ verticalAlign: -2 }} /> {dados.grupo?.nome}</span>
          {dados.grupo?.link && <button type="button" className="au-link" onClick={copiarLink}><Copy />Copiar convite</button>}
          <span className="pt">·</span><span>{ligados} {ligados === 1 ? "aviso ativo" : "avisos ativos"}</span>
          <span className="sp" />
          <button type="button" className="btn sm" onClick={() => setAjustar(true)}>Ajustar</button>
        </div>
      ) : (
        <section className="av-config" aria-label="Configuração da conta">
          <div className="av-config-cab">
            <div><b>Configuração da conta</b><small>Em 2 passos: crie o grupo de alerta e ligue os avisos.</small></div>
            <span className="sp" />
            <span className={`chip ${feitos === 2 ? "ok" : ""}`}>{feitos} de 2</span>
            {feitos === 2 && <button type="button" className="btn ghost sm" onClick={() => setAjustar(false)}>Recolher</button>}
          </div>
          <div className="av-passos">
            <div className="av-passo" style={{ gridColumn: "span 2" }}>
              <div className="av-passo-cab"><span className={`av-num ${passos[0] ? "feito" : ""}`}>{passos[0] ? <Check /> : 1}</span>
                <div><b>Grupo de alerta</b><small>Um grupo no WhatsApp onde chegam todos os avisos. A LawChat cria e manda; você chama a equipe pelo link.</small></div></div>
              {dados.grupo ? (
                <div className="av-grupo-alerta">
                  <img src="/grupo-alerta.jpg" alt="" width={44} height={44} />
                  <div style={{ minWidth: 0 }}>
                    <b>{dados.grupo.nome}</b>
                    <small className="muted">{dados.grupo.titular ? <>Titular: <span className="mono">{dados.grupo.titular}</span> · </> : null}enviado pelo número da LawChat</small>
                    {dados.grupo.link && <div className="av-link mono" title={dados.grupo.link}><Link2 size={13} />{dados.grupo.link}</div>}
                  </div>
                </div>
              ) : <span className="sec" style={{ fontSize: 13 }}>Nenhum grupo ainda. Crie e todos os avisos passam a chegar nele, para quem você colocar.</span>}
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                {dados.grupo ? <>
                  <button type="button" className="btn sm" disabled={!dados.grupo.link} onClick={copiarLink}><Copy />Copiar link de convite</button>
                  <button type="button" className="btn sm" onClick={() => setJanela("membros")}><UserPlus />Adicionar membro</button>
                  <button type="button" className="btn ghost sm" disabled={ocupado} onClick={novoLink}><RefreshCw />Gerar novo link</button>
                </> : <BotaoBrilho suave size="sm" radius={10} onClick={() => setJanela("grupo")}><Users />Criar grupo de alerta</BotaoBrilho>}
              </div>
            </div>
            <div className="av-passo">
              <div className="av-passo-cab"><span className={`av-num ${passos[1] ? "feito" : ""}`}>{passos[1] ? <Check /> : 2}</span>
                <div><b>Ligar os avisos</b><small>Quais acontecimentos te avisam.</small></div></div>
              <span className="sec" style={{ fontSize: 13 }}><b className="num">{ligados}</b> {ligados === 1 ? "aviso ativo" : "avisos ativos"}</span>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                {faltaPadrao && <BotaoBrilho suave size="sm" radius={10} disabled={ocupado} onClick={ativarPadrao}><Bell />Ativar notificações padrão</BotaoBrilho>}
                <button type="button" className="btn sm" onClick={() => setJanela("gerenciar")}><Pencil />Gerenciar avisos</button>
              </div>
            </div>
          </div>
        </section>
      )}

      <div className="au-titulo-grupo" style={{ marginTop: 6 }}>
        <h3>Seus avisos</h3><span>{ligados} de {itens.length} ligados</span><span className="sp" style={{ flex: 1 }} />
        {faltaPadrao
          ? <button type="button" className="btn sm" disabled={ocupado} onClick={ativarPadrao}
              title="Liga os avisos que a LawChat recomenda para todo escritório. O que já está ligado continua."><Bell />Ativar notificações padrão</button>
          : <span className="chip ok"><Check size={12} /> Padrão ativado</span>}
        <button type="button" className="au-link" onClick={() => setJanela("gerenciar")}>Gerenciar</button>
      </div>
      {dados.grupos.map((g) => g.itens.length > 0 && (
        <section key={g.chave} aria-label={g.titulo} className="av-grupo" style={{ "--au-cor": COR_GRUPO[g.chave] ?? "#00A32C" } as CSSProperties}>
          <div className="av-grupo-cab">
            <span className="av-grupo-emoji" aria-hidden>{g.emoji}</span>
            <div><b>{g.titulo}</b><small>{g.sobre}</small></div>
            <span className="sp" />
            {(() => {
              const doGrupo = itens.filter((i) => i.grupo === g.chave);
              const n = doGrupo.filter((i) => i.ligado).length;
              return <>
                {n < doGrupo.length && <button type="button" className="btn ghost sm" disabled={ocupado}
                  onClick={() => ligarVarios(doGrupo.map((i) => i.chave), `Avisos de "${g.titulo}" ligados.`)}>Ligar todos</button>}
                <span className="chip">{n} de {doGrupo.length} ligados</span>
              </>;
            })()}
          </div>
          <div className="au-grade tres">
            {itens.filter((i) => i.grupo === g.chave).map((item) => {
              const Icone = ICONES[item.icone] ?? Bell;
              return (
                <div key={item.chave} className={`au-cartao av-cartao ${item.ligado ? "" : "desligado"}`} style={{ "--au-cor": corDo(g.chave, item) } as CSSProperties}>
                  <div className="au-cartao-corpo">
                    <div className="au-cartao-cab">
                      <span className="au-icone av-emoji" aria-hidden>{item.emoji || <Icone />}</span>
                      <div><b title={item.nome}>{item.nome}</b></div>
                      {/* Sino que liga/desliga o aviso (BellToggle do React Bits): verde e tocando quando ligado. */}
                      <BellToggle size="sm" pressed={item.ligado} onChange={(v) => alternar(item, v)}
                        offLabel="Desligado" onLabel="Ligado" label={`${item.nome}: ${item.ligado ? "ligado" : "desligado"}`}
                        badge={false} clapper waves className="av-sino" />
                    </div>
                    <p>{item.descricao}</p>
                    {/* O movimento fixo da IA que dispara este aviso (troca de agente, pausa, card, etiqueta, nota). */}
                    {item.acoes.length > 0 && (
                      <div className="av-acoes">
                        <span className="av-acoes-tit">O que acontece{item.pausa && <span className="chip warn">IA pausa</span>}</span>
                        {item.etapas && <span className="av-acoes-etapas">Onde: {item.etapas}</span>}
                        <ul>{item.acoes.map((a) => <li key={a}>{a}</li>)}</ul>
                      </div>
                    )}
                  </div>
                  <div className="au-cartao-rodape">
                    <button type="button" className="au-link" onClick={() => setEditando({ item, grupo: g.chave })}><Pencil />Editar mensagem</button>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      ))}

      {dados.antigos.length > 0 && (
        <section aria-label="Avisos antigos" style={{ marginTop: 22 }}>
          <div className="au-titulo-grupo"><h3 style={{ fontSize: 11 }}>Antigos</h3><span>fora da lista atual (genéricos ou que não existem mais). Salvar em "Gerenciar" desliga; apague para não duplicar.</span></div>
          <div className="lst"><table><tbody>{dados.antigos.map((a) => (
            <tr key={a.tipo_evento}><td className="t">{a.nome}</td><td className="s mono">{a.tipo_evento}</td><td><span className={`chip ${a.habilitada ? "warn" : ""}`}>{a.habilitada ? "ligado" : "desligado"}</span></td>
              <td style={{ textAlign: "right" }}><button type="button" className="btn sm bad" disabled={ocupado} onClick={() => apagarAntigo(a)}><Trash2 />Apagar</button></td></tr>
          ))}</tbody></table></div>
        </section>
      )}

      {janela === "grupo" && <JanelaGrupo dados={dados} aoFechar={() => setJanela(null)} aoSalvar={recarregar} />}
      {janela === "membros" && <JanelaMembros aoFechar={() => setJanela(null)} />}
      {janela === "gerenciar" && <JanelaGerenciar dados={dados} itens={itens} aoFechar={() => setJanela(null)}
        // O que foi salvo aqui vale sobre os cliques de antes nos sinos: sem limpar, o cartão ficava como o sino deixou.
        aoSalvar={async () => { await recarregar(); setMarcadoNaTela({}); }} />}
      {editando && <JanelaMensagem dados={dados} item={editando.item} aoFechar={() => setEditando(null)} aoSalvar={recarregar} />}
    </>
  );
}

function Topo() {
  return (
    <>
      <Link className="btn ghost sm" to="/ferramentas" style={{ marginBottom: 10 }}><ArrowLeft />Ferramentas</Link>
      <div className="av-cab">
        <span className="au-icone" style={{ "--au-cor": "#2563EB" } as CSSProperties}><Bell /></span>
        <div><h1>Avisos no WhatsApp</h1><p>Receba no grupo de alerta do escritório um aviso quando algo importante acontecer com um cliente.</p></div>
      </div>
    </>
  );
}

// --------------------------------------------------------------------------- 1. grupo de alerta
const soDigitos = (v: string) => v.replace(/\D/g, "");
const numeroOk = (v: string) => { const d = soDigitos(v); return d.length >= 10 && d.length <= 15; };

function CampoNumeros({ lista, setLista, rotulo }: { lista: string[]; setLista: (l: string[]) => void; rotulo: ReactNode }) {
  return (
    <div className="field"><span className="lbl">{rotulo}</span>
      {lista.map((n, i) => (
        <div key={i} style={{ display: "flex", gap: 8, marginBottom: 6 }}>
          <input inputMode="tel" placeholder="(31) 99999-0000" value={n} onChange={(e) => setLista(lista.map((x, k) => (k === i ? e.target.value : x)))} />
          {lista.length > 1
            ? <button type="button" className="btn ghost sm" aria-label="Tirar número" onClick={() => setLista(lista.filter((_, k) => k !== i))}><X /></button>
            : null}
        </div>
      ))}
      <button type="button" className="btn ghost sm" style={{ alignSelf: "flex-start" }} disabled={lista.length >= 20} onClick={() => setLista([...lista, ""])}><Plus />Mais um número</button>
    </div>
  );
}

interface GrupoExistente { id: string; nome: string; usado_por: string | null }

function JanelaGrupo({ dados, aoFechar, aoSalvar }: { dados: Dados; aoFechar: () => void; aoSalvar: () => Promise<void> | void }) {
  const { ocupado, executar } = useAcao();
  const { lawchat, escritorio } = useSessao();
  const [titular, setTitular] = useState(dados.titular_sugerido ?? "");
  const [extras, setExtras] = useState<string[]>([""]);
  // Equipe LawChat (dono, 17/12): usar um grupo que o número da LawChat já tem (os grupos de alerta do n8n).
  const [modo, setModo] = useState<"novo" | "existente">("novo");
  const [existentes, setExistentes] = useState<GrupoExistente[] | null>(null);
  const [escolhido, setEscolhido] = useState("");
  const [busca, setBusca] = useState("");
  const extrasValidos = extras.filter((n) => n.trim());
  const pode = modo === "novo" ? numeroOk(titular) && extrasValidos.every(numeroOk) : Boolean(escolhido) && (!titular.trim() || numeroOk(titular));
  const abrirExistentes = () => {
    setModo("existente");
    if (existentes || ocupado) return;
    // A lista demora no WhatsApp: 425 = ainda buscando, pergunta de novo por até uns 4 minutos (26/12).
    executar(async () => {
      for (let vez = 0; ; vez++) {
        try { setExistentes(await api<GrupoExistente[]>("/admin/grupo-alerta/grupos")); return; }
        catch (e) {
          if (!(e instanceof ErroApi) || e.status !== 425 || vez >= 15) throw e;
          await new Promise((r) => setTimeout(r, 3000));
        }
      }
    });
  };
  const criar = () => modo === "novo" ? executar(async () => {
    await enviar("/avisos/grupo", { titular, extras: extrasValidos }, "POST");
    await aoSalvar();
    aoFechar();
  }, "Grupo de alerta criado. Os avisos passam a chegar nele.") : executar(async () => {
    await enviar(`/admin/grupo-alerta/${escritorio}/vincular`, { id_grupo: escolhido, titular: titular.trim() || null }, "POST");
    await aoSalvar();
    aoFechar();
  }, "Grupo vinculado: nome, foto e descrição trocados. Os avisos passam a chegar nele.");
  const termo = busca.trim().toLowerCase();
  const lista = (existentes ?? []).filter((g) => !termo || g.nome.toLowerCase().includes(termo));
  return (
    <Modal titulo="Criar grupo de alerta" largura={620}
      texto="O número da LawChat cria o grupo, coloca você dentro e manda todos os avisos nele. Depois é só chamar a equipe pelo link de convite."
      aoFechar={aoFechar} rodape={<>
        <span className="sp" />
        <button className="btn" onClick={aoFechar}>Cancelar</button>
        <BotaoBrilho size="md" radius={10} disabled={ocupado || !pode} onClick={criar}><Users />{modo === "novo" ? "Criar grupo" : "Usar este grupo"}</BotaoBrilho>
      </>}>
      <div className="form">
        {lawchat && (
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" className={`btn sm ${modo === "novo" ? "pri" : ""}`} onClick={() => setModo("novo")}>Criar grupo novo</button>
            <button type="button" className={`btn sm ${modo === "existente" ? "pri" : ""}`} onClick={abrirExistentes}><Link2 />Usar grupo que já existe</button>
            <span className="chip" style={{ alignSelf: "center" }}>só equipe LawChat</span>
          </div>
        )}
        {modo === "existente" && (
          <div className="field"><span className="lbl">Grupo em que o número da LawChat já está <span className="muted">(o nome, a foto e a descrição serão trocados pelo padrão)</span></span>
            <input placeholder="Buscar grupo…" value={busca} onChange={(e) => setBusca(e.target.value)} />
            <div className="av-opcoes" style={{ maxHeight: 240, overflow: "auto" }}>
              {existentes === null ? <div className="av-opcao muted">Buscando os grupos no WhatsApp… pode levar uns minutos.</div>
                : lista.map((g) => (
                  <label key={g.id} className="av-opcao" style={g.usado_por ? { opacity: .5 } : undefined}>
                    <input type="radio" name="grupo-existente" disabled={Boolean(g.usado_por)} checked={escolhido === g.id} onChange={() => setEscolhido(g.id)} />
                    <span style={{ flex: 1, minWidth: 0 }}>{g.nome}{g.usado_por && <small> • já é de {g.usado_por}</small>}</span>
                  </label>
                ))}
              {existentes !== null && lista.length === 0 && <div className="av-opcao muted">Nenhum grupo com esse nome.</div>}
            </div>
          </div>
        )}
        <div className="av-grupo-alerta" style={{ background: "var(--surface-2)", padding: 12, borderRadius: 12 }}>
          <img src="/grupo-alerta.jpg" alt="" width={52} height={52} />
          <div style={{ minWidth: 0 }}>
            <b>{dados.grupo_nome_sugerido}</b>
            <small className="muted">Criado pelo número da LawChat, que é quem manda os avisos (com o seu número oficial ou não). A descrição do grupo explica para que ele serve e traz o link de convite.</small>
          </div>
        </div>
        <label className="field"><span className="lbl">WhatsApp do titular <span className="muted">({modo === "novo" ? "entra no grupo" : "opcional: entra no grupo se ainda não estiver"})</span></span>
          <input inputMode="tel" placeholder="(31) 99999-0000" value={titular} onChange={(e) => setTitular(e.target.value)} />
          {!dados.titular_sugerido && <span className="ajuda">Não achamos o número no cadastro: digite o WhatsApp do titular.</span>}</label>
        {modo === "novo" && <CampoNumeros lista={extras} setLista={setExtras} rotulo={<>Quem mais entra agora <span className="muted">(opcional: o sócio, a secretária; dá para chamar depois pelo link)</span></>} />}
      </div>
    </Modal>
  );
}

function JanelaMembros({ aoFechar }: { aoFechar: () => void }) {
  const { ocupado, executar } = useAcao();
  const [lista, setLista] = useState<string[]>([""]);
  const validos = lista.filter((n) => n.trim());
  const pode = validos.length > 0 && validos.every(numeroOk);
  const adicionar = () => executar(async () => {
    await enviar("/avisos/grupo/membros", { numeros: validos }, "POST");
    aoFechar();
  }, "Pedido enviado. Quem não puder ser adicionado direto recebe o convite no privado.");
  return (
    <Modal titulo="Adicionar ao grupo de alerta" largura={520}
      texto="A pessoa entra no grupo e passa a receber os avisos. Se o WhatsApp dela não deixar ser adicionada direto, ela recebe o convite no privado."
      aoFechar={aoFechar} rodape={<>
        <span className="sp" />
        <button className="btn" onClick={aoFechar}>Cancelar</button>
        <button className="btn pri" disabled={ocupado || !pode} onClick={adicionar}><UserPlus />Adicionar</button>
      </>}>
      <div className="form"><CampoNumeros lista={lista} setLista={setLista} rotulo="WhatsApp com DDD" /></div>
    </Modal>
  );
}

// --------------------------------------------------------------------------- 3. gerenciar avisos
function JanelaGerenciar({ dados, itens, aoFechar, aoSalvar }: { dados: Dados; itens: (Item & { grupo: string })[]; aoFechar: () => void; aoSalvar: () => Promise<void> | void }) {
  const { ocupado, executar } = useAcao();
  const [marcados, setMarcados] = useState<Set<string>>(() => new Set(itens.filter((i) => i.ligado).map((i) => i.chave)));
  const [busca, setBusca] = useState("");
  const termo = busca.trim().toLowerCase();
  const visiveis = itens.filter((i) => !termo || i.nome.toLowerCase().includes(termo) || i.descricao.toLowerCase().includes(termo));
  const todos = visiveis.length > 0 && visiveis.every((i) => marcados.has(i.chave));
  const marcar = (chave: string) => setMarcados((m) => { const n = new Set(m); if (n.has(chave)) n.delete(chave); else n.add(chave); return n; });
  const salvar = () => executar(async () => {
    await enviar("/avisos/ligados", { ligados: [...marcados] }, "PUT");
    await aoSalvar();
    aoFechar();
  }, "Avisos salvos.");
  return (
    <Modal titulo="Gerenciar avisos" largura={640}
      texto="Marque pra ligar, desmarque pra desligar. Os avisos ligados chegam no grupo de alerta."
      aoFechar={aoFechar} rodape={<>
        <span className="muted" style={{ fontSize: 12.5 }}>{marcados.size} ligado(s){dados.grupo ? "" : " · crie o grupo de alerta para receber"}</span>
        <span className="sp" />
        <button className="btn" onClick={aoFechar}>Cancelar</button>
        <BotaoBrilho size="md" radius={10} disabled={ocupado} onClick={salvar}>Salvar</BotaoBrilho>
      </>}>
      <div className="form">
        <div className="au-barra" style={{ margin: 0 }}>
          <label className="au-busca" style={{ maxWidth: "none" }}><Search /><input className="inp" placeholder="Buscar aviso…" aria-label="Buscar aviso" value={busca} onChange={(e) => setBusca(e.target.value)} /></label>
          <button type="button" className="btn sm" onClick={() => setMarcados((m) => {
            const n = new Set(m); visiveis.forEach((i) => (todos ? n.delete(i.chave) : n.add(i.chave))); return n;
          })}>{todos ? "Desmarcar tudo" : "Marcar tudo"}</button>
        </div>
        <div className="av-opcoes">
          {visiveis.map((i) => {
            const Icone = ICONES[i.icone] ?? Bell;
            return (
              <label key={i.chave} className="av-opcao">
                <input type="checkbox" checked={marcados.has(i.chave)} onChange={() => marcar(i.chave)} />
                <span className="au-icone av-emoji" style={{ "--au-cor": corDo(i.grupo, i) } as CSSProperties}>{i.emoji || <Icone />}</span>
                <span style={{ flex: 1, minWidth: 0 }}>{i.nome} <small>• {i.pausa ? "IA pausa" : "IA segue"}</small></span>
              </label>
            );
          })}
          {visiveis.length === 0 && <div className="av-opcao muted">Nenhum aviso com esse nome.</div>}
        </div>
      </div>
    </Modal>
  );
}

// --------------------------------------------------------------------------- editar mensagem
function JanelaMensagem({ dados, item, aoFechar, aoSalvar }: { dados: Dados; item: Item; aoFechar: () => void; aoSalvar: () => Promise<void> | void }) {
  const { ocupado, executar } = useAcao();
  const avisar = useAvisar();
  const [nome, setNome] = useState(item.nome_interno);
  const [texto, setTexto] = useState(item.modelo);
  const campo = useRef<HTMLTextAreaElement>(null);
  const inserir = (chave: string) => {
    const el = campo.current;
    const marca = `{{${chave}}}`;
    if (!el) { setTexto((t) => t + marca); return; }
    const ini = el.selectionStart ?? texto.length;
    const fim = el.selectionEnd ?? texto.length;
    setTexto(texto.slice(0, ini) + marca + texto.slice(fim));
    requestAnimationFrame(() => { el.focus(); el.setSelectionRange(ini + marca.length, ini + marca.length); });
  };
  const salvar = () => executar(async () => {
    await enviar(`/avisos/item/${item.chave}`, { modelo: texto, nome: nome.trim() || item.nome }, "PUT");
    await aoSalvar();
    aoFechar();
  }, "Mensagem salva.");
  const testar = () => executar(async () => {
    const r = await api<{ enfileirados: number; grupo?: boolean }>(`/avisos/item/${item.chave}/teste`, { metodo: "POST" });
    avisar(r.grupo ? "Teste na fila: chega no grupo de alerta em instantes." : `Teste na fila para ${r.enfileirados} ${r.enfileirados === 1 ? "pessoa" : "pessoas"}.`);
  });
  const alterado = texto !== item.modelo || nome !== item.nome_interno;
  return (
    <Modal titulo={`Editar mensagem — ${item.nome}`} largura={920} aoFechar={aoFechar} rodape={<>
      <button className="btn ghost sm" type="button" onClick={() => setTexto(item.modelo_padrao)} disabled={texto === item.modelo_padrao}><RotateCcw />Texto padrão</button>
      <button className="btn ghost sm" type="button" onClick={testar} disabled={ocupado || alterado || !item.configurado || (!dados.grupo && dados.destinatarios.length === 0)}
        title={alterado ? "Salve antes de testar" : !item.configurado ? "Salve ou ligue o aviso antes de testar" : "Manda com dados de exemplo no grupo de alerta"}><Send />Enviar teste</button>
      <span className="sp" />
      <button className="btn" onClick={aoFechar}>Cancelar</button>
      <button className="btn pri" disabled={ocupado || texto.trim().length < 3} onClick={salvar}>Salvar mensagem</button>
    </>}>
      <div className="form">
        <label className="field"><span className="lbl">Nome do aviso (uso interno)</span><input value={nome} onChange={(e) => setNome(e.target.value)} maxLength={120} /></label>
        <div className="field"><span className="lbl">Toque para inserir um dado do cliente</span>
          <div className="av-chips">{dados.marcadores.map((m) => <button key={m.chave} type="button" onClick={() => inserir(m.chave)}>+ {m.rotulo}</button>)}</div></div>
        <div className="av-editor">
          <label className="field"><span className="lbl">Texto do aviso</span>
            <textarea ref={campo} className="codigo" rows={14} value={texto} onChange={(e) => setTexto(e.target.value)} />
            <span className="ajuda">*negrito*, _itálico_, ~riscado~, `destaque`, "&gt; " no começo da linha vira citação. Linha com dado vazio não aparece.</span></label>
          <BalaoWhatsApp texto={renderizar(texto, dados.exemplo)} />
        </div>
      </div>
    </Modal>
  );
}
