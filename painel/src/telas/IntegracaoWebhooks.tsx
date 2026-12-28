import { useCallback, useContext, useEffect, useRef, useState } from "react";
import { ArrowRight, Bell, BookOpen, Bot, Building2, CheckCircle2, Download, EyeOff, Eye, History, KeyRound, Pencil, Plus, Send, Trash2, Webhook } from "lucide-react";
import { api, enviar, quando } from "../api";
import { Alerta, Carregando, Interruptor, Modal, useAcao, useConfirmar } from "../componentes/ui";
import { ContextoMoldura, Copiar, Quadro, RespostaDoSistema, Rodape } from "./webhooks/pecas";
import { Editor } from "./webhooks/Editor";
import { IconeEvento } from "./webhooks/icones";
import { Historico } from "./webhooks/Historico";
import { formaDe, hostDe, nomeDoEvento, paraApi, type Acesso, type DadosWebhooks, type Resultado, type TelaWebhooks, type Tipo, type WebhookSalvo } from "./webhooks/tipos";
import logo from "../assets/webhook-logo.svg";
import "./webhooks.css";

type Tela = { qual: "lista" } | { qual: "editar"; tipo: Tipo; webhook: WebhookSalvo | null } | { qual: "chave"; webhook: WebhookSalvo; chave: string; novo: boolean }
  | { qual: "historico"; id: string } | { qual: "guia"; volta: Tela };

/** O resumo para a caixa de Integrações. */
export function resumoWebhooks(d: DadosWebhooks | null): { estado: "ok" | "atencao" | "erro" | "pendente"; linhas: [string, boolean][] } {
  const lista = d?.liberada ? d.webhooks : [];
  const escondido: [string, boolean] = [d?.liberada && d.acesso && !d.acesso.cliente_ve ? "Escondido: só a LawChat vê" : "", false];
  if (!lista.length) return { estado: "pendente", linhas: [["Nenhum webhook ainda", false], escondido] };
  const ligados = lista.filter((w) => w.ativo).length;
  const caiu = lista.filter((w) => w.motivo_desligado && w.motivo_desligado !== "pessoa");
  const falhando = lista.filter((w) => w.situacao === "falhando");
  const enviados = lista.reduce((n, w) => n + w.numeros.enviados, 0);
  return {
    estado: caiu.length ? "erro" : falhando.length || !ligados ? "atencao" : "ok",
    linhas: [[`${ligados} de ${lista.length} ${lista.length === 1 ? "ligado" : "ligados"}`, ligados > 0],
      [caiu.length ? `“${caiu[0].nome}” foi desligado: o sistema parou de receber` : falhando.length ? `“${falhando[0].nome}” não está conseguindo entregar` : "", false],
      [enviados ? `${enviados} ${enviados === 1 ? "envio" : "envios"} em ${d?.liberada ? d.dias_do_resumo : 7} dias` : "", true], escondido],
  };
}

/** Integrações › Webhooks (dono, 27/12): o que acontece na IA vai sozinho para o sistema do escritório. Um popup só, com
 *  a lista, o cadastro, o histórico e o guia para o técnico. */
export function WebhooksPopup({ dados, recarregar, aoFechar }: { dados: TelaWebhooks; recarregar: () => Promise<void>; aoFechar: () => void }) {
  const [tela, setTela] = useState<Tela>({ qual: "lista" });
  const [rodape, setRodape] = useState<HTMLElement | null>(null);
  const podeSair = useRef<(() => Promise<boolean>) | null>(null);
  const ir = async (para: Tela) => { if (!podeSair.current || (await podeSair.current())) setTela(para); };
  const fechar = async () => { if (!podeSair.current || (await podeSair.current())) aoFechar(); };
  const lista = () => void ir({ qual: "lista" });
  const doHistorico = tela.qual === "historico" ? dados.webhooks.find((w) => w.id === tela.id) : undefined;
  const titulo = tela.qual === "editar" ? tela.webhook?.nome ?? (tela.tipo === "http" ? "Requisição HTTP" : "Ativar webhook")
    : tela.qual === "chave" ? (!tela.novo ? "Chave nova" : tela.webhook.tipo === "http" ? "Requisição ativada" : "Webhook ativado") : tela.qual === "historico" ? `Histórico: ${doHistorico?.nome ?? ""}` : tela.qual === "guia" ? "Guia para o técnico" : "Webhooks";
  const sub = tela.qual === "editar" ? `${tela.webhook ? "Mude o que precisar, teste e salve" : "Preencha, teste e ative"}. O teste vai com um cliente de exemplo.`
    : tela.qual === "historico" ? "Cada envio, com o que foi e o que o sistema respondeu." : tela.qual === "guia" ? "Tudo o que quem cuida do sistema de vocês precisa saber."
      : tela.qual === "chave" ? "Guarde a chave agora: ela não aparece de novo." : "O que acontece na IA vai sozinho para o sistema do escritório.";

  return (
    <Modal titulo={titulo} largura={1120} aoFechar={() => void fechar()} texto={<span className="ig-popup-sub"><img src={logo} alt="" />{sub}</span>}
      rodape={<div className="wh-rodape" ref={setRodape} />}>
      <ContextoMoldura.Provider value={{ rodape, podeSair }}>
        {tela.qual === "lista" && <Inicio dados={dados} recarregar={recarregar} ir={(t) => void ir(t)} aoFechar={() => void fechar()} />}
        {tela.qual === "editar" && <Editor key={tela.webhook?.id ?? "novo"} dados={dados} webhook={tela.webhook} tipo={tela.tipo} aoVoltar={lista} aoMudarModo={(tipo) => setTela({ ...tela, tipo })}
          aoSalvar={async (w, chave) => { await recarregar(); setTela(chave ? { qual: "chave", webhook: w, chave, novo: true } : { qual: "lista" }); }}
          aoTrocarChave={async (w, chave) => { await recarregar(); setTela({ qual: "chave", webhook: w, chave, novo: false }); }} />}
        {tela.qual === "chave" && <Chave webhook={tela.webhook} chave={tela.chave} novo={tela.novo} aoGuia={() => { podeSair.current = null; setTela({ qual: "guia", volta: tela }); }} aoConcluir={() => setTela({ qual: "lista" })} />}
        {tela.qual === "historico" && doHistorico && <Historico dados={dados} webhook={doHistorico} aoVoltar={() => { void recarregar(); lista(); }} />}
        {tela.qual === "historico" && !doHistorico && <Quadro><p className="muted">Este webhook foi excluído.</p><Rodape><button type="button" className="btn ghost" onClick={lista}>Voltar</button></Rodape></Quadro>}
        {tela.qual === "guia" && <Guia aoVoltar={() => void ir(tela.volta)} />}
      </ContextoMoldura.Provider>
    </Modal>
  );
}

// --------------------------------------------------------------------------- começo: as duas portas e os webhooks da conta
function Inicio({ dados, recarregar, ir, aoFechar }: { dados: TelaWebhooks; recarregar: () => Promise<void>; ir: (t: Tela) => void; aoFechar: () => void }) {
  const vazio = dados.webhooks.length === 0;
  const cheio = dados.webhooks.length >= dados.limite;
  const novo = (tipo: Tipo) => ir({ qual: "editar", tipo, webhook: null });
  return (
    <Quadro>
      {dados.acesso && <QuemVe acesso={dados.acesso} ligados={dados.webhooks.some((w) => w.ativo)} recarregar={recarregar} />}
      {!vazio && (
        <div className="wh-cartoes">
          {dados.webhooks.map((w) => <Cartao key={w.id} dados={dados} w={w} recarregar={recarregar} ir={ir} />)}
        </div>
      )}
      {vazio && (
        <div className="wh-abre">
          <div><b>Ligue a IA ao sistema de vocês</b>
            <p>Contrato assinado? O cliente já entra cadastrado lá. Mudou de departamento, pediu uma pessoa, parou de responder? O sistema de vocês fica sabendo na hora, com o resumo do caso.</p></div>
          <div className="wh-caminho" aria-hidden>
            <span className="wh-ponta"><i><Bot /></i>IA atende</span><s />
            <ul>{dados.principais.slice(0, 3).map((e) => <li key={e}><IconeEvento dados={dados} evento={e} pequeno />{nomeDoEvento(dados, e)}</li>)}</ul><s />
            <span className="wh-ponta"><i><Building2 /></i>Seu sistema</span>
          </div>
        </div>
      )}
      {cheio ? <p className="muted">Limite de {dados.limite} webhooks nesta conta. Exclua um que não usa mais para criar outro.</p> : (
        <div className="wh-portas">
          <button type="button" className="wh-porta" onClick={() => novo("webhook")}>
            <span className="wh-porta-ic">{vazio ? <Webhook /> : <Plus />}</span>
            <span><b>Ativar webhook</b><small>Cole o endereço que o sistema deu, escolha os eventos e pronto. Serve para a maioria.</small></span><ArrowRight size={16} aria-hidden /></button>
          <button type="button" className="wh-porta" onClick={() => novo("http")}>
            <span className="wh-porta-ic"><Send /></span>
            <span><b>Requisição HTTP</b><small>Para o técnico: método, chave de acesso, cabeçalhos e só os campos que o sistema pede.</small></span><ArrowRight size={16} aria-hidden /></button>
        </div>
      )}
      <Rodape>
        <button type="button" className="btn ghost" onClick={() => ir({ qual: "guia", volta: { qual: "lista" } })}><BookOpen />Guia para o técnico</button>
        <span className="sp" /><button type="button" className="btn" onClick={aoFechar}>Fechar</button>
      </Rodape>
    </Quadro>
  );
}

const MOSTRA = 5;
const SITUACAO = { ligado: ["Ligado", "ok"], falhando: ["Falhando", "warn"], desligado: ["Desligado", ""] } as const;

function Cartao({ dados, w, recarregar, ir }: { dados: TelaWebhooks; w: WebhookSalvo; recarregar: () => Promise<void>; ir: (t: Tela) => void }) {
  const { ocupado, executar } = useAcao();
  const [resultado, setResultado] = useState<Resultado | null>(null);
  const [confirmar, janela] = useConfirmar();
  const [rotulo, tom] = SITUACAO[w.situacao];
  const caiu = w.motivo_desligado === "falhas" || w.motivo_desligado === "endereco_desativado";
  const ligar = async (ligado: boolean) => {
    if (!ligado && w.numeros.na_fila && !(await confirmar({ titulo: `Desligar “${w.nome}”?`, confirmar: "Desligar", perigo: true,
      texto: `${w.numeros.na_fila === 1 ? "O envio que está na fila não vai sair" : `Os ${w.numeros.na_fila} envios que estão na fila não vão sair`}. Ao ligar de novo, só vai o que acontecer depois.` }))) return;
    const r = await executar(async () => { const d = await enviar<{ a_reenviar: number }>(`/integracoes/webhooks/${w.id}/ligar`, { ligado }); await recarregar(); return d; }, ligado ? "Webhook ligado." : "Webhook desligado.");
    if (!ligado || !caiu || !r?.a_reenviar || !(await confirmar({ titulo: "Reenviar o que não chegou?", confirmar: "Reenviar", cancelar: "Agora não",
      texto: `${r.a_reenviar === 1 ? "1 envio não chegou" : `${r.a_reenviar} envios não chegaram`} enquanto o sistema de vocês estava fora. Se preferir, reenvie depois pelo histórico.` }))) return;
    await executar(async () => { await api(`/integracoes/webhooks/${w.id}/reenviar-falhas`, { metodo: "POST" }); await recarregar(); }, "Reenviando.");
  };
  const testar = () => executar(async () => {
    const evento = w.todos || w.eventos.includes("contrato_assinado") ? "contrato_assinado" : w.eventos[0];
    setResultado(null);
    setResultado(await enviar<Resultado>("/integracoes/webhooks/testar", { webhook: paraApi(formaDe(w, w.tipo, dados)), evento, id: w.id }));
  });
  const excluir = async () => {
    if (!(await confirmar({ titulo: `Excluir “${w.nome}”?`, texto: "O sistema de vocês para de receber e o histórico deste webhook é apagado.", confirmar: "Excluir", perigo: true }))) return;
    await executar(async () => { await api(`/integracoes/webhooks/${w.id}`, { metodo: "DELETE" }); await recarregar(); }, "Webhook excluído.");
  };
  return (
    <article className={`wh-cartao ${w.situacao}`}>
      <div className="wh-cartao-topo">
        <span className="wh-porta-ic">{w.tipo === "http" ? <Send /> : <Webhook />}</span>
        <div className="wh-cartao-t"><b>{w.nome}</b><span className="mono" title={w.url}>{hostDe(w.url)}</span></div>
        <span className={`chip ${caiu ? "bad" : tom}`}>{rotulo}</span>
        <Interruptor ligado={w.ativo} desligado={ocupado} rotulo={`Ligar ou desligar ${w.nome}`} aoMudar={(v) => void ligar(v)} />
      </div>
      <ul className="wh-pilulas" aria-label="Avisa quando">
        {w.todos ? <li><span className="wh-ic p" aria-hidden><Bell /></span>Todas as notificações</li>
          : w.eventos.slice(0, MOSTRA).map((e) => <li key={e}><IconeEvento dados={dados} evento={e} pequeno />{nomeDoEvento(dados, e)}</li>)}
        {!w.todos && w.eventos.length > MOSTRA && <li className="mais" title={w.eventos.slice(MOSTRA).map((e) => nomeDoEvento(dados, e)).join(", ")}>+{w.eventos.length - MOSTRA}</li>}
      </ul>
      {w.situacao === "falhando" && <Alerta tipo="warn" titulo="O sistema não está aceitando os envios">{w.ultimo_erro} Falhando desde {quando(w.falhando_desde)}: continuamos tentando e nada se perde.</Alerta>}
      {caiu && <Alerta tipo="bad" titulo={`Desligado em ${quando(w.desligado_em)}: o sistema parou de receber`}>{w.ultimo_erro} Corrija do lado de vocês e ligue de novo: continuamos anotando o que acontece, e você escolhe se reenvia tudo.</Alerta>}
      {w.ativo && w.aviso && <Alerta tipo="warn">{w.aviso}</Alerta>}
      {resultado && <RespostaDoSistema resultado={resultado} host={hostDe(w.url)} />}
      <div className="wh-cartao-pe">
        <div className="wh-numeros" title={`Últimos ${dados.dias_do_resumo} dias`}>
          <span className="ok"><b>{w.numeros.enviados}</b>enviados</span>
          {w.numeros.falharam > 0 && <span className="bad"><b>{w.numeros.falharam}</b>falharam</span>}
          {w.numeros.na_fila > 0 && <span><b>{w.numeros.na_fila}</b>na fila</span>}
          {w.ultimo_ok_em && <span>último {quando(w.ultimo_ok_em)}</span>}
        </div>
        <div className="wh-acoes">
          <button type="button" className="btn sm" disabled={ocupado} onClick={() => void testar()}><Send />Testar</button>
          <button type="button" className="btn sm" onClick={() => ir({ qual: "historico", id: w.id })}><History />Histórico</button>
          <button type="button" className="btn sm" onClick={() => ir({ qual: "editar", tipo: w.tipo, webhook: w })}><Pencil />Editar</button>
          <button type="button" className="btn sm" aria-label={`Excluir ${w.nome}`} title="Excluir" disabled={ocupado} onClick={() => void excluir()}><Trash2 /></button>
        </div>
      </div>
      {janela}
    </article>
  );
}

/** Só a equipe LawChat vê: quem enxerga esta caixa. Nasce escondida dos clientes até o dono aprovar. */
function QuemVe({ acesso, ligados, recarregar }: { acesso: Acesso; ligados: boolean; recarregar: () => Promise<void> }) {
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  const conta = async () => {
    if (!acesso.conta_liberada && !(await confirmar({ titulo: "Liberar para esta conta?", confirmar: "Liberar", texto: "Os gestores deste escritório passam a ver a caixa Webhooks em Integrações." }))) return;
    await executar(async () => { await enviar("/integracoes/webhooks/acesso/conta", { liberar: !acesso.conta_liberada }, "PUT"); await recarregar(); },
    acesso.conta_liberada ? "Escondido desta conta." : "Liberado para esta conta.");
  };
  const todos = async (alcance: string) => {
    if (alcance === "ninguem" && !(await confirmar({ titulo: "Esconder de todas as contas?", confirmar: "Esconder", perigo: true, texto: "Só ficam vendo as contas liberadas à parte. Os webhooks ligados continuam enviando." }))) return;
    if (alcance !== "ninguem" && !(await confirmar({ titulo: `Mostrar para: ${acesso.alcances[alcance]}?`, confirmar: "Mostrar", texto: "A caixa Webhooks aparece em Integrações para os gestores dessas contas. Dá para esconder de novo a qualquer hora." }))) return;
    await executar(async () => { await enviar("/integracoes/webhooks/acesso", { alcance }, "PUT"); await recarregar(); }, "Salvo.");
  };
  return (
    <div className={`wh-quem ${acesso.cliente_ve ? "ve" : ""}`}>
      {acesso.cliente_ve ? <Eye size={17} /> : <EyeOff size={17} />}
      <span><b>{acesso.cliente_ve ? "O cliente desta conta vê os webhooks" : "Escondido do cliente"}</b>
        <small>Só a equipe LawChat vê esta faixa.{!acesso.cliente_ve && ligados ? " Os webhooks ligados enviam mesmo assim." : ""}{acesso.contas_liberadas ? ` ${acesso.contas_liberadas} ${acesso.contas_liberadas === 1 ? "conta liberada" : "contas liberadas"} à parte.` : ""}</small></span>
      {(!acesso.cliente_ve || acesso.conta_liberada) && <button type="button" className="btn sm" disabled={ocupado} onClick={() => void conta()}>{acesso.conta_liberada ? "Esconder desta conta" : "Liberar só esta conta"}</button>}
      {acesso.pode_mudar_todos && <label><span>Quem vê</span><select value={acesso.alcance} disabled={ocupado} onChange={(e) => void todos(e.target.value)}>
        {Object.entries(acesso.alcances).map(([c, t]) => <option key={c} value={c}>{t}</option>)}</select></label>}
      {janela}
    </div>
  );
}

// --------------------------------------------------------------------------- chave de assinatura (aparece uma vez)
function Chave({ webhook, chave, novo, aoGuia, aoConcluir }: { webhook: WebhookSalvo; chave: string; novo: boolean; aoGuia: () => void; aoConcluir: () => void }) {
  const { podeSair } = useContext(ContextoMoldura);
  const [confirmar, janela] = useConfirmar();
  const copiou = useRef(false);
  useEffect(() => {
    podeSair.current = async () => copiou.current || confirmar({ titulo: "Já guardou a chave?", texto: "Ela não aparece de novo. Se perder, dá para gerar outra.", confirmar: "Pode fechar", cancelar: "Voltar para copiar" });
    return () => { podeSair.current = null; };
  }, [confirmar, podeSair]);
  return (
    <Quadro classe="wh-pronto">
      <span className="wh-pronto-ic"><CheckCircle2 /></span>
      <b>{novo ? `“${webhook.nome}” está ligado` : "A chave foi trocada"}</b>
      <p>{novo ? "A partir de agora, cada evento escolhido vai para o sistema de vocês." : "A chave antiga continua valendo por 24 horas, para dar tempo de trocar."}</p>
      <div className="wh-chave">
        <span className="lbl"><KeyRound size={14} />Chave de assinatura</span>
        <div><code>{chave}</code><Copiar texto={chave} classe="btn pri" aoCopiar={() => { copiou.current = true; }} /></div>
        <small>Entregue ao técnico: com ela o sistema de vocês confere que o envio veio mesmo da LawChat. <b>Ela não aparece de novo</b>; se perder, dá para gerar outra. Usa Make, n8n ou Zapier? Pode seguir sem ela.</small>
      </div>
      <Rodape><button type="button" className="btn ghost" onClick={aoGuia}><BookOpen />Guia para o técnico</button><span className="sp" /><button type="button" className="btn pri" onClick={aoConcluir}>Concluir</button></Rodape>
      {janela}
    </Quadro>
  );
}

// --------------------------------------------------------------------------- guia
function Guia({ aoVoltar }: { aoVoltar: () => void }) {
  const [html, setHtml] = useState<string | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const carregar = useCallback(() => { api<string>("/integracoes/webhooks/guia").then(setHtml, (e) => setErro((e as Error).message)); }, []);
  useEffect(carregar, [carregar]);
  const baixar = () => {
    const endereco = URL.createObjectURL(new Blob([html ?? ""], { type: "text/html;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = endereco; a.download = "guia-webhooks-lawchat.html"; a.click();
    window.setTimeout(() => URL.revokeObjectURL(endereco), 10_000);
  };
  return (
    <Quadro>
      {html ? <iframe className="wh-guia" title="Guia para o técnico" sandbox="allow-popups allow-popups-to-escape-sandbox" srcDoc={html.replace("<head>", '<head><base href="about:srcdoc">')} /> : <Carregando erro={erro} />}
      <Rodape><button type="button" className="btn ghost" onClick={aoVoltar}>Voltar</button><span className="sp" /><button type="button" className="btn pri" disabled={!html} onClick={baixar}><Download />Baixar o guia</button></Rodape>
    </Quadro>
  );
}
