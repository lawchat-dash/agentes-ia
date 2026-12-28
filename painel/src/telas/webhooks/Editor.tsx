import { useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AlertTriangle, ArrowRight, ChevronDown, KeyRound, Lock, Plus, Save, Send, Sparkles, Trash2, Webhook } from "lucide-react";
import { api, enviar, quando } from "../../api";
import { Alerta, Interruptor, useAcao, useAvisar, useConfirmar } from "../../componentes/ui";
import { ContextoMoldura, Copiar, Json, Quadro, RespostaDoSistema, Rodape } from "./pecas";
import { IconeBloco, IconeEvento, IconeGrupo } from "./icones";
import { campoNovo, camposDePartida, camposParaApi, formaDe, hostDe, mesmoServidor, nomeDa, nomeDoEvento, novaChave, paraApi, problemaDa, totalDeEventos, valorFixo,
  type Autenticacao, type Forma, type LinhaCampo, type Metodo, type Problema, type Resultado, type TelaWebhooks, type Tipo, type WebhookSalvo } from "./tipos";

/** Diz o que falta e leva a pessoa até o campo (o formulário é comprido e o botão fica fixo no rodapé). */
function irAte(p: Problema) {
  const campo = document.getElementById(p.onde);
  campo?.scrollIntoView({ block: "center", behavior: "smooth" });
  campo?.focus({ preventScroll: true });
}

/** Cadastrar ou editar um webhook. À esquerda, o que a pessoa escolhe; à direita, o exemplo do que vai e o teste, que usa
 *  o que está na tela mesmo antes de salvar. "Ativar webhook" pede só o endereço e os eventos; "Requisição HTTP" tem o resto. */
export function Editor({ dados, webhook, tipo, aoVoltar, aoMudarModo, aoSalvar, aoTrocarChave }: {
  dados: TelaWebhooks; webhook: WebhookSalvo | null; tipo: Tipo; aoVoltar: () => void; aoMudarModo: (t: Tipo) => void;
  aoSalvar: (w: WebhookSalvo, chave?: string) => Promise<void>; aoTrocarChave: (w: WebhookSalvo, chave: string) => Promise<void>;
}) {
  const { podeSair } = useContext(ContextoMoldura);
  const avisar = useAvisar();
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  const [f, setF] = useState<Forma>(() => formaDe(webhook, tipo, dados));
  const [resultado, setResultado] = useState<Resultado | null>(null);
  const [testando, setTestando] = useState(false);
  const [erroUrl, setErroUrl] = useState<string | null>(null);
  const inicial = useRef(JSON.stringify({ ...paraApi(f), tipo: "" }));
  const lado = useRef<HTMLDivElement>(null);
  const mudar = (parte: Partial<Forma>) => setF((antes) => ({ ...antes, ...parte }));
  const http = f.tipo === "http";
  const pedido = JSON.stringify(paraApi(f));
  // Num cadastro novo, só trocar de modo não é "algo sem salvar".
  const sujo = JSON.stringify({ ...paraApi(f), tipo: "" }) !== inicial.current || Boolean(webhook && f.tipo !== webhook.tipo);
  // O resultado do teste vale para o que estava na tela: mudou alguma coisa, some.
  useEffect(() => { setResultado(null); }, [pedido]);
  useEffect(() => { setErroUrl(null); }, [f.url]);
  /** Problema no endereço fica escrito embaixo do campo; o aviso some em segundos. */
  const mandar = async <T,>(fn: () => Promise<T>): Promise<T> => {
    try { setErroUrl(null); return await fn(); } catch (e) {
      const texto = (e as Error).message;
      if (/endereço/i.test(texto) && !/outro servidor/.test(texto)) { setErroUrl(texto); irAte({ texto, onde: "wh-url" }); }
      throw e;
    }
  };

  const estado = useRef({ sujo });
  estado.current.sujo = sujo;
  useEffect(() => {
    podeSair.current = async () => !estado.current.sujo || confirmar({
      titulo: "Sair sem salvar?", texto: "O que você mudou aqui ainda não foi salvo.", confirmar: "Sair sem salvar", cancelar: "Continuar aqui", perigo: true });
    return () => { podeSair.current = null; };
  }, [confirmar, podeSair]);

  // ---- exemplo
  const escolhidos = useMemo(() => dados.grupos.flatMap((g) => g.eventos).filter((e) => f.todos || f.eventos.includes(e.chave)), [dados.grupos, f.todos, f.eventos]);
  const [doExemplo, setDoExemplo] = useState("contrato_assinado");
  const exemplo = escolhidos.some((e) => e.chave === doExemplo) ? doExemplo : escolhidos[0]?.chave ?? "contrato_assinado";

  const testar = async () => {
    const problema = problemaDa(f, true);
    if (problema) { avisar(problema.texto, "bad"); irAte(problema); return; }
    setTestando(true); setResultado(null);
    const r = await executar(() => mandar(() => enviar<Resultado>("/integracoes/webhooks/testar", { webhook: { ...paraApi(f), nome: nomeDa(f) || "Teste" }, evento: exemplo, id: webhook?.id ?? null })));
    setTestando(false);
    if (r) setResultado(r);
  };
  // Numa coluna só, o resultado fica depois do formulário: leva até ele, ao enviar e de novo quando a resposta chega.
  useEffect(() => {
    if ((testando || resultado) && lado.current && getComputedStyle(lado.current).position !== "sticky") lado.current.scrollIntoView({ block: "start" });
  }, [testando, resultado]);
  const salvar = async () => {
    const problema = problemaDa(f);
    if (problema) { avisar(problema.texto, "bad"); irAte(problema); return; }
    if (webhook?.tipo === "http" && !http && !(await confirmar({ titulo: "Salvar no modo simples?", confirmar: "Salvar assim", perigo: true,
      texto: "O método, a chave de acesso, os cabeçalhos e os campos escolhidos deste webhook serão apagados." }))) return;
    if (resultado && !resultado.ok && !(await confirmar({ titulo: webhook ? "Salvar assim mesmo?" : "Ativar assim mesmo?", confirmar: webhook ? "Salvar" : "Ativar",
      texto: "O último teste não deu certo. Os envios de verdade devem falhar do mesmo jeito." }))) return;
    const corpo = { ...paraApi(f), nome: nomeDa(f) };
    await executar(async () => {
      const r = await mandar(() => webhook ? enviar<{ webhook: WebhookSalvo }>(`/integracoes/webhooks/${webhook.id}`, corpo, "PUT")
        : enviar<{ webhook: WebhookSalvo; chave_assinatura: string }>("/integracoes/webhooks", { ...corpo, ativo: true }));
      podeSair.current = null;
      await aoSalvar(r.webhook, "chave_assinatura" in r ? r.chave_assinatura as string : undefined);
    }, webhook ? "Webhook salvo." : undefined);
  };
  const trocarChave = async () => {
    if (!webhook || !(await confirmar({ titulo: "Trocar a chave de assinatura?", confirmar: "Gerar chave nova",
      texto: "A chave nova aparece uma vez. A antiga continua valendo por 24 horas, para o técnico trocar sem perder nenhum envio." }))) return;
    if (podeSair.current && !(await podeSair.current())) return;
    await executar(async () => {
      const r = await api<{ webhook: WebhookSalvo; chave_assinatura: string }>(`/integracoes/webhooks/${webhook.id}/chave`, { metodo: "POST" });
      podeSair.current = null;
      await aoTrocarChave(r.webhook, r.chave_assinatura);
    });
  };

  let n = 0;
  return (
    <Quadro>
      <div className="wh-editor">
        <div className="wh-form">
          <Parte n={++n} titulo="Para onde vai">
            <div className="field">
              <label htmlFor="wh-nome">Nome (opcional)</label>
              <input id="wh-nome" value={f.nome} maxLength={80} placeholder="Ex.: Sistema do escritório" onChange={(e) => mudar({ nome: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="wh-url">Endereço (URL) do sistema que vai receber</label>
              <div className="wh-url">
                {http && <select aria-label="Método" value={f.metodo} onChange={(e) => mudar({ metodo: e.target.value as Metodo })}>
                  {["POST", "PUT", "PATCH"].map((m) => <option key={m}>{m}</option>)}</select>}
                <input id="wh-url" type="url" inputMode="url" autoComplete="off" spellCheck={false} value={f.url} maxLength={2000}
                  aria-invalid={Boolean(erroUrl)} aria-describedby={erroUrl ? "wh-url-erro" : undefined}
                  placeholder="https://sistema.do.escritorio.com.br/webhook" onChange={(e) => mudar({ url: e.target.value })} />
              </div>
              {erroUrl && <span id="wh-url-erro" role="alert" className="wh-erro">{erroUrl}</span>}
              <Onde />
            </div>
          </Parte>

          {http && <Parte n={++n} titulo="Acesso" sub="Se o sistema pede chave ou senha para receber."><Acesso f={f} mudar={mudar} webhook={webhook} maxCabecalhos={dados.max_cabecalhos} /></Parte>}

          <Parte n={++n} titulo="Quando avisar"><Eventos dados={dados} f={f} mudar={mudar} /></Parte>

          <Parte n={++n} titulo="O que vai junto" sub="São dados dos seus clientes e saem da LawChat para o sistema que você cadastrou. Envie só o que ele usa.">
            {http && (
              <div className="wh-opcoes" role="radiogroup" aria-label="Formato dos dados">
                <Opcao ligada={!f.escolherCampos} aoEscolher={() => mudar({ escolherCampos: false })} titulo="Formato padrão" texto="Os blocos ligados abaixo, sempre com os mesmos nomes." />
                <Opcao ligada={f.escolherCampos} aoEscolher={() => mudar({ escolherCampos: true, campos: f.campos.length ? f.campos : camposDePartida() })}
                  titulo="Escolher os campos" texto="Só os campos que o sistema pede, com o nome que ele usa." />
              </div>
            )}
            {http && f.escolherCampos ? <Campos dados={dados} campos={f.campos} aoMudar={(campos) => mudar({ campos })} /> : <Blocos dados={dados} f={f} mudar={mudar} />}
          </Parte>

          {webhook && (
            <Parte titulo="Chave de assinatura" sub="Com ela o sistema de vocês confere que o envio veio mesmo da LawChat.">
              <div className="wh-linha">
                <span className="wh-chave-final"><KeyRound size={15} />Termina em <b className="mono">{webhook.final_assinatura}</b></span>
                <button type="button" className="btn sm" disabled={ocupado} onClick={() => void trocarChave()}>Trocar a chave</button>
              </div>
              {webhook.chave_antiga_ate && <span className="ajuda">A chave anterior ainda vale até {quando(webhook.chave_antiga_ate)}.</span>}
            </Parte>
          )}

          {!webhook && f.url.trim() && <p className="wh-sempre"><Lock size={13} />Ao ativar, estes dados passam a ir para {hostDe(f.url.trim())}. O escritório responde pelo uso deles lá.</p>}
          <button type="button" className="wh-mudar-modo" onClick={() => { const novo = http ? "webhook" : "http"; mudar({ tipo: novo }); aoMudarModo(novo); }}>
            {http ? <><Webhook size={15} />Voltar ao modo simples (sem método, chave de acesso, cabeçalhos e campos próprios)</>
              : <><Send size={15} />O sistema pede método, chave de acesso ou campos com outro nome? Mudar para Requisição HTTP</>}
          </button>
        </div>

        <aside className="wh-lado" ref={lado}>
          {testando && <div className="wh-resposta" role="status"><div className="wh-resposta-t"><span className="wh-gira" aria-hidden /><b>Enviando o exemplo…</b><span>até 10 s</span></div></div>}
          {resultado && !testando && <RespostaDoSistema resultado={resultado} host={hostDe(f.url)} />}
          <Exemplo dados={dados} f={f} evento={exemplo} opcoes={escolhidos} aoTrocar={setDoExemplo} />
        </aside>
      </div>
      <Rodape>
        <button type="button" className="btn ghost" onClick={aoVoltar}>Voltar</button>
        <span className="sp" />
        <button type="button" className="btn" disabled={ocupado} onClick={() => void testar()}><Send />{testando ? "Enviando…" : "Testar"}</button>
        <button type="button" className="btn pri" disabled={ocupado || (Boolean(webhook) && !sujo)} onClick={() => void salvar()}>
          {webhook ? <><Save />Salvar</> : http ? <><Send />Ativar requisição</> : <><Webhook />Ativar webhook</>}</button>
      </Rodape>
      {janela}
    </Quadro>
  );
}

function Parte({ n, titulo, sub, children }: { n?: number; titulo: string; sub?: string; children: ReactNode }) {
  return (
    <section className="wh-parte">
      <header>{n ? <i aria-hidden>{n}</i> : <i aria-hidden><KeyRound size={13} /></i>}<div><h3>{titulo}</h3>{sub && <p>{sub}</p>}</div></header>
      <div className="wh-parte-b">{children}</div>
    </section>
  );
}

function Opcao({ ligada, aoEscolher, titulo, texto }: { ligada: boolean; aoEscolher: () => void; titulo: string; texto: string }) {
  return (
    <button type="button" role="radio" aria-checked={ligada} className={`wh-opcao${ligada ? " on" : ""}`} onClick={aoEscolher}>
      <i aria-hidden /><span><b>{titulo}</b><small>{texto}</small></span></button>
  );
}

function Onde() {
  return (
    <details className="wh-onde">
      <summary><ChevronDown size={14} />Onde consigo esse endereço?</summary>
      <ul>
        <li><b>Sistema próprio:</b> peça ao técnico “o endereço do webhook” e mande o guia para ele.</li>
        <li><b>Make:</b> módulo Webhooks › Custom webhook › Copy address.</li>
        <li><b>n8n:</b> nó Webhook › Production URL, com o fluxo ativo.</li>
        <li><b>Zapier:</b> Webhooks by Zapier › Catch Hook.</li>
      </ul>
    </details>
  );
}

// --------------------------------------------------------------------------- quando avisar
function Eventos({ dados, f, mudar }: { dados: TelaWebhooks; f: Forma; mudar: (p: Partial<Forma>) => void }) {
  const total = totalDeEventos(dados);
  const marcar = (chaves: string[], ligar: boolean) =>
    mudar({ eventos: ligar ? [...new Set([...f.eventos, ...chaves])] : f.eventos.filter((e) => !chaves.includes(e)) });
  const todosEventos = dados.grupos.flatMap((g) => g.eventos);
  const principais = dados.principais.map((c) => todosEventos.find((e) => e.chave === c)).filter(Boolean) as typeof todosEventos;
  const linha = (e: { chave: string; nome: string; descricao: string }) => {
    const on = f.eventos.includes(e.chave);
    return (
      <label key={e.chave} className={`wh-ev${on ? " on" : ""}`}>
        <IconeEvento dados={dados} evento={e.chave} />
        <span><b>{e.nome}</b><small>{e.descricao}</small></span>
        <input type="checkbox" checked={on} onChange={() => marcar([e.chave], !on)} />
      </label>
    );
  };
  return (
    <>
      <div id="wh-eventos" tabIndex={-1} className="wh-opcoes outline-none" role="radiogroup" aria-label="Quais eventos">
        <Opcao ligada={!f.todos} aoEscolher={() => mudar({ todos: false })} titulo="Escolher os eventos" texto={f.eventos.length > 1 ? `${f.eventos.length} marcados` : f.eventos.length ? "1 marcado" : "Nenhum marcado"} />
        <Opcao ligada={f.todos} aoEscolher={() => mudar({ todos: true })} titulo="Todas as notificações" texto={`Os ${total} de hoje e os que vierem. O sistema precisa saber separar um do outro.`} />
      </div>
      {!f.todos && (
        <>
          <div className="wh-evs">{principais.map(linha)}</div>
          {dados.grupos.map((g) => {
            const outros = g.eventos.filter((e) => !dados.principais.includes(e.chave));
            const marcados = outros.filter((e) => f.eventos.includes(e.chave)).length;
            if (!outros.length) return null;
            return (
              <details key={g.chave} className="wh-grupo">
                <summary><IconeGrupo grupo={g.chave} /><b>{g.titulo}</b><span className={marcados ? "tem" : ""}>{marcados ? `${marcados} de ${outros.length}` : outros.length}</span><ChevronDown size={15} /></summary>
                <button type="button" className="wh-todos" onClick={() => marcar(outros.map((e) => e.chave), marcados < outros.length)}>
                  {marcados < outros.length ? "Marcar todos" : "Desmarcar todos"}</button>
                <div className="wh-evs">{outros.map(linha)}</div>
              </details>
            );
          })}
        </>
      )}
    </>
  );
}

// --------------------------------------------------------------------------- o que vai junto
function Blocos({ dados, f, mudar }: { dados: TelaWebhooks; f: Forma; mudar: (p: Partial<Forma>) => void }) {
  const trocar = (chave: string, ligar: boolean) => mudar({ blocos: ligar ? [...f.blocos, chave] : f.blocos.filter((b) => b !== chave) });
  const temContrato = f.todos || f.eventos.includes("contrato_assinado");
  return (
    <>
      <p className="wh-sempre"><Lock size={13} />Sempre vai: nome e telefone do cliente, o evento, a data e um código que não se repete.</p>
      <div className="wh-blocos">
        {dados.blocos.map((b) => {
          const on = f.blocos.includes(b.chave);
          return (
            <div key={b.chave} className={`wh-bloco${on ? " on" : ""}`}>
              <IconeBloco bloco={b.chave} /><div><b>{b.nome}{b.selo && <span className="chip warn">{b.selo}</span>}</b><small>{b.descricao}</small></div>
              <Interruptor ligado={on} rotulo={b.nome} aoMudar={(v) => trocar(b.chave, v)} />
            </div>
          );
        })}
      </div>
      {temContrato && !f.blocos.includes("dados_contrato") && (
        <div className="wh-dica"><Sparkles size={15} />
          <span>Quer cadastrar o cliente completo quando o contrato é assinado, com CPF e endereço?</span>
          <button type="button" className="btn sm" onClick={() => trocar("dados_contrato", true)}>Ligar dados do contrato</button></div>
      )}
    </>
  );
}

function Campos({ dados, campos, aoMudar }: { dados: TelaWebhooks; campos: LinhaCampo[]; aoMudar: (c: LinhaCampo[]) => void }) {
  const trocar = (chave: number, parte: Partial<LinhaCampo>) => aoMudar(campos.map((c) => (c.chave === chave ? { ...c, ...parte } : c)));
  const seloDe = (de: string) => /^caso\.(id|beneficio)$/.test(de) ? null : dados.blocos.find((b) => b.campos.some((c) => c.de === de))?.selo;
  const cheio = campos.length >= dados.max_campos;
  return (
    <div id="wh-campos" tabIndex={-1} className="wh-campos outline-none">
      <div className="wh-campos-cab" aria-hidden><span>Dado da LawChat</span><span /><span>Nome no seu sistema</span></div>
      {campos.map((c, i) => (
        <div key={c.chave} className="wh-campo">
          {c.de ? (
            <div className="wh-campo-de">
              <select aria-label={`Dado do campo ${i + 1}`} value={c.de} onChange={(e) => trocar(c.chave, { de: e.target.value })}>
                <optgroup label="Sempre disponíveis">{dados.sempre.map((s) => <option key={s.de} value={s.de}>{s.nome}</option>)}</optgroup>
                {dados.blocos.map((b) => <optgroup key={b.chave} label={b.nome}>{b.campos.map((s) => <option key={s.de} value={s.de}>{s.nome}</option>)}</optgroup>)}
              </select>
              {seloDe(c.de) && <span className="chip warn">{seloDe(c.de)}</span>}
            </div>
          ) : (
            <div className="wh-campo-fixo">
              <select aria-label={`Tipo do valor fixo do campo ${i + 1}`} value={c.tipoValor}
                onChange={(e) => trocar(c.chave, { tipoValor: e.target.value as LinhaCampo["tipoValor"], valor: e.target.value === "logico" ? "true" : "" })}>
                <option value="texto">Texto fixo</option><option value="numero">Número fixo</option><option value="logico">Sim ou não</option></select>
              {c.tipoValor === "logico"
                ? <select aria-label={`Valor do campo ${i + 1}`} value={c.valor} onChange={(e) => trocar(c.chave, { valor: e.target.value })}><option value="true">Sim (true)</option><option value="false">Não (false)</option></select>
                : <input id={`wh-valor-${c.chave}`} aria-label={`Valor do campo ${i + 1}`} value={c.valor} maxLength={500} inputMode={c.tipoValor === "numero" ? "decimal" : undefined} placeholder="Valor" onChange={(e) => trocar(c.chave, { valor: e.target.value })} />}
            </div>
          )}
          <ArrowRight size={15} className="wh-seta" aria-hidden />
          <input id={`wh-para-${c.chave}`} className="mono" aria-label={`Nome do campo ${i + 1} no seu sistema`} value={c.para} maxLength={200} placeholder="ex.: cliente.nome" spellCheck={false} autoComplete="off"
            onChange={(e) => trocar(c.chave, { para: e.target.value })} />
          <button type="button" className="btn sm ghost" aria-label={`Tirar o campo ${i + 1}`} onClick={() => aoMudar(campos.filter((x) => x.chave !== c.chave))}><Trash2 /></button>
        </div>
      ))}
      <div className="wh-linha">
        <button type="button" className="btn sm" disabled={cheio} onClick={() => aoMudar([...campos, campoNovo()])}><Plus />Campo</button>
        <button type="button" className="btn sm" disabled={cheio} onClick={() => aoMudar([...campos, valorFixo()])}><Plus />Valor fixo</button>
      </div>
      <span className="ajuda">Ponto separa níveis: “cliente.nome” vira um “nome” dentro de “cliente”.</span>
    </div>
  );
}

// --------------------------------------------------------------------------- acesso (Requisição HTTP)
const ACESSOS: Record<Autenticacao, string> = { nenhuma: "Sem chave", bearer: "Token (Bearer)", basic: "Usuário e senha", cabecalho: "Chave em um cabeçalho" };

function Acesso({ f, mudar, webhook, maxCabecalhos }: { f: Forma; mudar: (p: Partial<Forma>) => void; webhook: WebhookSalvo | null; maxCabecalhos: number }) {
  const guardada = webhook && webhook.autenticacao === f.autenticacao && f.autenticacao !== "nenhuma";
  const final = webhook?.acesso.final;
  const mesmo = mesmoServidor(f, webhook);
  const mantem = (fim?: string) => mesmo ? `${fim ? `••••${fim}` : "Guardada"} · em branco, não muda` : "Digite de novo";
  const cabs = f.cabecalhos;
  const trocar = (chave: number, parte: Partial<(typeof cabs)[number]>) => mudar({ cabecalhos: cabs.map((c) => (c.chave === chave ? { ...c, ...parte } : c)) });
  return (
    <>
      <div className="field">
        <label htmlFor="wh-aut">Chave de acesso</label>
        <select id="wh-aut" value={f.autenticacao} onChange={(e) => mudar({ autenticacao: e.target.value as Autenticacao, chaveAcesso: "" })}>
          {(Object.keys(ACESSOS) as Autenticacao[]).map((a) => <option key={a} value={a}>{ACESSOS[a]}</option>)}
        </select>
      </div>
      {f.autenticacao !== "nenhuma" && (
        <div className={f.autenticacao === "bearer" ? undefined : "grid2"}>
          {f.autenticacao === "basic" && <div className="field"><label htmlFor="wh-usuario">Usuário</label>
            <input id="wh-usuario" value={f.usuario} maxLength={200} autoComplete="off" onChange={(e) => mudar({ usuario: e.target.value })} /></div>}
          {f.autenticacao === "cabecalho" && <div className="field"><label htmlFor="wh-cab">Nome do cabeçalho</label>
            <input id="wh-cab" className="mono" value={f.cabecalho} maxLength={80} placeholder="X-Api-Key" autoComplete="off" spellCheck={false} onChange={(e) => mudar({ cabecalho: e.target.value })} /></div>}
          <div className="field"><label htmlFor="wh-chave">{f.autenticacao === "basic" ? "Senha" : f.autenticacao === "bearer" ? "Token" : "Chave"}</label>
            <input id="wh-chave" type="password" value={f.chaveAcesso} maxLength={4000} autoComplete="new-password" placeholder={guardada ? mantem(final) : "Cole aqui"} onChange={(e) => mudar({ chaveAcesso: e.target.value })} /></div>
        </div>
      )}
      <div className="field">
        <span className="lbl">Cabeçalhos (opcional)</span>
        {cabs.map((c, i) => (
          <div key={c.chave} className="wh-cab">
            <input className="mono" aria-label={`Nome do cabeçalho ${i + 1}`} value={c.nome} maxLength={80} placeholder="Nome" spellCheck={false} autoComplete="off" onChange={(e) => trocar(c.chave, { nome: e.target.value, guardado: webhook?.cabecalhos.some((x) => x.nome.toLowerCase() === e.target.value.trim().toLowerCase()) })} />
            <input aria-label={`Valor do cabeçalho ${i + 1}`} value={c.valor} maxLength={2000} autoComplete="off"
              placeholder={c.guardado ? mantem(c.final) : "Valor"} onChange={(e) => trocar(c.chave, { valor: e.target.value })} />
            <button type="button" className="btn sm ghost" aria-label={`Tirar o cabeçalho ${i + 1}`} onClick={() => mudar({ cabecalhos: cabs.filter((x) => x.chave !== c.chave) })}><Trash2 /></button>
          </div>
        ))}
        <button type="button" className="btn sm" style={{ alignSelf: "flex-start" }} disabled={cabs.length >= maxCabecalhos}
          onClick={() => mudar({ cabecalhos: [...cabs, { chave: novaChave(), nome: "", valor: "" }] })}><Plus />Cabeçalho</button>
      </div>
      {webhook && !mesmo && (guardada || cabs.some((c) => c.guardado)) && <span className="wh-erro">O endereço mudou para outro servidor. Por segurança, digite as chaves de novo.</span>}
      <span className="ajuda"><Lock size={12} style={{ display: "inline", verticalAlign: "-1px" }} /> As chaves ficam guardadas com segurança e não aparecem inteiras de novo.</span>
    </>
  );
}

// --------------------------------------------------------------------------- exemplo
function Exemplo({ dados, f, evento, opcoes, aoTrocar }: {
  dados: TelaWebhooks; f: Forma; evento: string; opcoes: { chave: string; nome: string }[]; aoTrocar: (e: string) => void;
}) {
  const [corpo, setCorpo] = useState<Record<string, unknown> | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const proprios = f.tipo === "http" && f.escolherCampos;
  const dizQueETeste = !proprios || f.campos.some((c) => c.de === "teste");
  const [json, setJson] = useState(f.tipo === "http");
  const pedido = JSON.stringify({ evento, tipo: f.tipo, blocos: f.blocos, campos: camposParaApi(f, true) });
  useEffect(() => {
    let vale = true;
    const t = window.setTimeout(async () => {
      try {
        const r = await enviar<{ corpo: Record<string, unknown> }>("/integracoes/webhooks/previa", JSON.parse(pedido));
        if (vale) { setCorpo(r.corpo); setErro(null); }
      } catch (e) { if (vale) setErro((e as Error).message); }
    }, corpo ? 300 : 0);
    return () => { vale = false; window.clearTimeout(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pedido]);
  return (
    <div className="wh-exemplo">
      <div className="wh-exemplo-cab">
        <b>O que vai chegar lá</b>
        <div className="seg" role="group" aria-label="Como mostrar o exemplo">
          <button type="button" className={json ? "" : "on"} aria-pressed={!json} onClick={() => setJson(false)}>Lista</button>
          <button type="button" className={json ? "on" : ""} aria-pressed={json} onClick={() => setJson(true)}>JSON</button>
        </div>
      </div>
      <label className="wh-exemplo-ev"><IconeEvento dados={dados} evento={evento} /><span>Exemplo de</span>
        <select value={evento} onChange={(e) => aoTrocar(e.target.value)}>
          {(opcoes.length ? opcoes : [{ chave: evento, nome: nomeDoEvento(dados, evento) }]).map((e) => <option key={e.chave} value={e.chave}>{e.nome}</option>)}
        </select></label>
      {erro ? <Alerta tipo="warn">{erro}</Alerta> : !corpo ? <div className="carregando-brilho" style={{ height: 180 }} /> : (
        <>
          {json ? <Json valor={corpo} /> : <Lista dados={dados} corpo={corpo} blocos={f.blocos} proprios={proprios} />}
          <div className="wh-exemplo-pe"><span><AlertTriangle size={12} />Cliente de exemplo. É o que o Testar manda: se o sistema já cadastra ao receber, apague esse cadastro depois.{dizQueETeste ? " No envio de verdade, “teste” vai como não." : ""}</span>
            <Copiar texto={JSON.stringify(corpo, null, 2)} rotulo="Copiar JSON" classe="btn sm ghost" /></div>
        </>
      )}
    </div>
  );
}

const pegar = (corpo: unknown, caminho: string) => caminho.split(".").reduce<any>((v, p) => (v && typeof v === "object" ? v[p] : undefined), corpo);
const legivel = (v: unknown): string => v === true ? "sim" : v === false ? "não" : typeof v === "object" ? JSON.stringify(v)
  : typeof v === "string" && /^\d{4}-\d\d-\d\dT/.test(v) ? new Date(v).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" }) : String(v);

/** O mesmo exemplo para quem não lê JSON: "Nome do cliente: Maria". */
function Lista({ dados, corpo, blocos, proprios }: { dados: TelaWebhooks; corpo: Record<string, unknown>; blocos: string[]; proprios: boolean }) {
  const linhas = (campos: { de: string; nome: string }[]) => campos.map((c) => ({ nome: c.nome, valor: pegar(corpo, c.de) })).filter((l) => l.valor !== null && l.valor !== undefined && l.valor !== "");
  const planas = (v: unknown, de = ""): { nome: string; valor: unknown }[] => v && typeof v === "object" && !Array.isArray(v)
    ? Object.entries(v).flatMap(([k, x]) => planas(x, de ? `${de}.${k}` : k)) : [{ nome: de, valor: v === null ? "(vazio)" : v }];
  const partes = proprios ? [{ titulo: "Campos escolhidos", itens: planas(corpo) }]
    : [{ titulo: "Sempre vai", itens: linhas(dados.sempre) }, ...dados.blocos.filter((b) => blocos.includes(b.chave)).map((b) => ({ titulo: b.nome, itens: linhas(b.campos) }))];
  return (
    <div className="wh-lista-ex" tabIndex={0} aria-label="Exemplo em lista">
      {partes.map((p) => (
        <section key={p.titulo}><h4>{p.titulo}</h4>
          {p.itens.length ? <dl>{p.itens.map((l) => <div key={l.nome}><dt>{l.nome}</dt><dd>{legivel(l.valor)}</dd></div>)}</dl> : <p className="muted">Vazio neste evento.</p>}
        </section>
      ))}
    </div>
  );
}
