import { useEffect, useState } from "react";
import { Check, ChevronDown, Copy, ExternalLink, MessageSquareText, Phone, Plus, Power, RefreshCw, Save, Search, Trash2, Webhook } from "lucide-react";
import { api, enviar, formatarTelefone, quando } from "../api";
import { Alerta, Carregando, Vazio, useAcao, useCarregar } from "../componentes/ui";
import logoInlead from "../assets/inlead-logo.svg";
import { exemplo as exemploFollowup, URL_CRIAR_MENSAGEM } from "../components/followup/MensagensOficiais";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import "../estilo-automacao.css";
import "./inlead.css";

export interface LinkInlead {
  id: string; nome: string; ativo: boolean; id_agente: string | null; nome_agente: string | null; situacao_agente: string | null;
  modo_agente: string | null; numero_canal: string | null; campo_final: string; perguntas: Record<string, string>;
  recebidos: number; iniciados: number; ultimo_em: string | null; url: string | null;
  id_canal: string | null; id_canal_link: string | null; tipo_canal: string | null; modelo: ModeloOficial | null;
  modelos_enviados: number; responderam_modelo: number;
}
interface ModeloOficial { id: string; nome: string; texto: string; parametros: string[] }
interface NumeroOp { id_canal: string; numero: string; tipo: string; nome: string | null; principal: boolean; ativo: boolean }
interface AgenteOp { id: string; nome: string; situacao: string; modo: string; numero: string | null; tipo_canal: string | null; numeros: NumeroOp[] }
interface Recebido { id: string; nome: string | null; telefone: string | null; situacao: string; detalhe: string | null; recebido_em: string; nome_link: string;
  respostas: { pergunta: string; resposta: string }[]; pela_mensagem_aprovada: boolean; etapa: string | null;
  estado_lead: string | null; motivo_estado: string | null; ultima_mensagem_lead_em: string | null; ultima_resposta_ia_em: string | null }

const ETAPA: Record<string, string> = { sdr: "SDR (qualificação)", closer: "Closer (proposta)", contratos: "Contrato", desqualificado: "Desqualificado" };

/** Em que passo o lead está agora (dono, 17/12: "ir sabendo sempre o que está acontecendo com a IA"). */
function passoDoLead(r: Recebido): string | null {
  if (r.situacao === "modelo_enviado") return "Esperando o lead responder à mensagem aprovada. A IA entra assim que ele responder.";
  if (r.situacao !== "iniciado") return null;
  const etapa = r.etapa ? ETAPA[r.etapa] ?? r.etapa : null;
  if (r.estado_lead === "pausado") return `IA pausada${r.motivo_estado === "desativada_pela_equipe" ? " pela equipe" : ""}${etapa ? ` · ${etapa}` : ""}.`;
  const comeco = r.pela_mensagem_aprovada ? "Respondeu à mensagem aprovada; a IA seguiu o atendimento normal" : "A IA abriu a conversa";
  return `${comeco}${etapa ? ` · agora em ${etapa}` : ""}${r.ultima_resposta_ia_em ? ` · última resposta da IA ${quando(r.ultima_resposta_ia_em)}` : ""}.`;
}
export interface DadosInlead { liberada: boolean; links: LinkInlead[]; recebidos: Recebido[]; agentes: AgenteOp[] }

const SITUACAO: Record<string, [string, string]> = {
  iniciado: ["IA iniciou a conversa", "ok"], ja_era_lead: ["Já era lead", "warn"], recebido: ["Recebido", "info"],
  sem_telefone: ["Sem WhatsApp válido", "bad"], sem_agente: ["Link sem agente", "bad"], sem_numero: ["Número desconectado", "bad"],
  numero_oficial: ["Número oficial", "bad"], modelo_enviado: ["Mensagem aprovada enviada", "ok"], sem_modelo: ["Falta a mensagem aprovada", "bad"], agente_pausado: ["Agente pausado", "warn"], fora_do_teste: ["Fora da lista de teste", "warn"], ignorado: ["Ignorado", "warn"], erro: ["Erro", "bad"],
};

const PASSOS: { titulo: string; texto: string; tela: string }[] = [
  { titulo: "Gere e copie o link", texto: "Aqui na LawChat, clique em Copiar no link do agente que vai atender.", tela: "copiar" },
  { titulo: "Abra o funil na Inlead", texto: "No painel da Inlead, entre no funil (quiz) e vá em Configurações › Webhook.", tela: "menu" },
  { titulo: "Cole em “API URL”", texto: "Cole o link no campo API URL.", tela: "url" },
  { titulo: "Gatilho: clique em componente", texto: "Em Gatilho de envio, escolha “Clique em componente” e informe o ID/Name do último botão do quiz: lead_completo.", tela: "gatilho" },
  { titulo: "Concluir e Publicar", texto: "Clique em Concluir e depois em Publicar. Pode levar alguns minutos para valer.", tela: "publicar" },
  { titulo: "Pronto: a IA começa", texto: "Quem terminar o quiz recebe a mensagem da IA no WhatsApp, com o vídeo e a apresentação do agente.", tela: "whats" },
];

/** Integração com a Inlead (dono, 15/12): o escritório gera o link (webhook), cola na Inlead e liga o link a um agente
 *  ativo. Quem termina o quiz entra na memória da IA com as respostas e a IA começa a conversa no WhatsApp. */
export function IntegracaoInlead({ aoMudar }: { aoMudar?: () => void }) {
  const { dados, erro, recarregar } = useCarregar<DadosInlead>("/integracoes/inlead", []);
  const { ocupado, executar } = useAcao();
  if (!dados) return <Carregando erro={erro} />;
  const mudou = () => { recarregar(); aoMudar?.(); };
  if (!dados.liberada) return <Alerta tipo="warn">A integração com a Inlead ainda não foi liberada nesta conta. Fale com a equipe LawChat.</Alerta>;
  const ativos = dados.agentes.filter((a) => a.situacao === "ativo");
  const comuns = dados.agentes;
  const gerar = () => executar(async () => {
    await enviar("/integracoes/inlead/links", { nome: dados.links.length ? `Quiz Inlead ${dados.links.length + 1}` : "Quiz Inlead",
      id_agente: ativos.length === 1 ? ativos[0].id : comuns.length === 1 ? comuns[0].id : null });
    mudou();
  }, "Link gerado. Agora escolha o agente e cole o link na Inlead.");

  return (
    <div className="inl">
      <div className="inl-topo">
        <img src={logoInlead} alt="" />
        <div>
          <b>Leads dos quizzes da Inlead direto para a IA</b>
          <p>Quem termina o quiz cai na memória da IA com todas as respostas. A IA começa a conversa no WhatsApp pelo fluxo normal do agente
            (vídeo inicial e apresentação), já sabendo o que o lead respondeu, e deixa uma nota no atendimento com o formulário.</p>
        </div>
      </div>

      {dados.links.length === 0 ? (
        <div className="inl-vazio">
          <Webhook size={28} />
          <b>Nenhum link ainda</b>
          <span>Clique em Ativar para gerar o link (webhook) que você vai colar na Inlead.</span>
          <button type="button" className="btn pri inl-ativar" disabled={ocupado} onClick={gerar}><Power />Ativar e gerar o link</button>
        </div>
      ) : (
        <>
          <div className="inl-cab"><span className="lbl">Links (um por quiz ou por agente)</span>
            <button className="btn sm" disabled={ocupado} onClick={gerar}><Plus />Gerar outro link</button></div>
          {dados.links.map((l) => <CartaoLink key={l.id} link={l} agentes={dados.agentes} aoMudar={mudou} />)}
          {!ativos.length && <Alerta tipo="warn">Nenhum agente ativo. Os leads chegam e ficam guardados, mas a IA só começa a conversa quando o agente do link estiver ativo.</Alerta>}
        </>
      )}

      <PassoAPasso />

      <div>
        <span className="lbl">Últimos leads recebidos</span>
        {dados.recebidos.length === 0 ? <Vazio>Nenhum lead chegou pela Inlead ainda.</Vazio> : (
          <div className="lst"><table>
            <thead><tr><th>Quando</th><th>Lead</th><th>Link</th><th>O que aconteceu</th></tr></thead>
            <tbody>{dados.recebidos.map((r) => {
              const [rotulo, tom] = SITUACAO[r.situacao] ?? [r.situacao, "info"];
              return (
                <tr key={r.id} title={(r.respostas ?? []).map((p) => `${p.pergunta} ${p.resposta}`).join("\n")}>
                  <td className="muted">{quando(r.recebido_em)}</td>
                  <td><b>{r.nome ?? "Sem nome"}</b><br /><span className="mono muted">{r.telefone ? formatarTelefone(r.telefone) : "—"}</span></td>
                  <td>{r.nome_link}</td>
                  <td><span className={`chip ${tom}`}>{rotulo}</span>
                    {(passoDoLead(r) ?? r.detalhe) && <div className="muted inl-detalhe">{passoDoLead(r) ?? r.detalhe}</div>}</td>
                </tr>
              );
            })}</tbody>
          </table></div>
        )}
      </div>
    </div>
  );
}

function CartaoLink({ link, agentes, aoMudar }: { link: LinkInlead; agentes: AgenteOp[]; aoMudar: () => void }) {
  const { ocupado, executar } = useAcao();
  const [copiado, setCopiado] = useState(false);
  const [nome, setNome] = useState(link.nome);
  const [avancado, setAvancado] = useState(false);
  const [campoFinal, setCampoFinal] = useState(link.campo_final ?? "lead_completo");
  const [perguntas, setPerguntas] = useState(Object.entries(link.perguntas ?? {}).map(([k, v]) => `${k} = ${v}`).join("\n"));
  useEffect(() => { setNome(link.nome); }, [link.nome]);
  const mudar = (corpo: Record<string, unknown>, ok: string) =>
    executar(async () => { await enviar(`/integracoes/inlead/links/${link.id}`, corpo, "PATCH"); aoMudar(); }, ok);
  const opcoes = agentes;
  const agente = agentes.find((a) => a.id === link.id_agente);
  const numeros = agente?.numeros ?? [];
  const oficial = link.tipo_canal === "oficial";
  const semModelo = oficial && !link.modelo?.id;
  const semAgente = !link.id_agente;
  const agentePausado = link.id_agente && link.situacao_agente !== "ativo";

  return (
    <div className={`inl-link${link.ativo && !semAgente ? " ligado" : ""}`}>
      <div className="inl-link-topo">
        <input className="inl-nome" value={nome} maxLength={80} onChange={(e) => setNome(e.target.value)}
          onBlur={() => nome.trim() && nome !== link.nome && mudar({ nome }, "Nome salvo.")} aria-label="Nome do link" />
        <span className={`chip ${link.ativo && !semAgente && !semModelo ? "ok" : "warn"}`}>
          {semAgente ? "escolha o agente" : semModelo ? "escolha a mensagem aprovada" : link.ativo ? "ligado" : "desligado"}</span>
        <button className="btn sm" style={{ marginLeft: "auto" }} disabled={ocupado || semAgente}
          onClick={() => mudar({ ativo: !link.ativo }, link.ativo ? "Link desligado: a IA para de iniciar conversas por ele." : "Link ligado.")}>
          <Power />{link.ativo && !semAgente ? "Desligar" : "Ligar"}</button>
        <button className="btn sm" aria-label="Apagar link" disabled={ocupado}
          onClick={() => window.confirm("Apagar este link? A Inlead deixa de conseguir mandar leads por ele.") &&
            executar(async () => { await api(`/integracoes/inlead/links/${link.id}`, { metodo: "DELETE" }); aoMudar(); }, "Link apagado.")}><Trash2 /></button>
      </div>

      <div className="grid2">
        <div className="field">
          <span className="lbl">Link do webhook (cole na Inlead em “API URL”)</span>
          <div className="inl-url">
            <code>{link.url ?? "Endereço público do servidor não configurado"}</code>
            <button type="button" className={`btn sm${copiado ? " ok" : ""}`} disabled={!link.url}
              onClick={() => { void navigator.clipboard?.writeText(link.url ?? ""); setCopiado(true); setTimeout(() => setCopiado(false), 1600); }}>
              {copiado ? <><Check />Copiado</> : <><Copy />Copiar</>}</button>
          </div>
          <span className="ajuda">Link exclusivo deste escritório, com chave própria. Não compartilhe fora da Inlead.</span>
        </div>
        <div className="field">
          <span className="lbl">Agente que atende os leads deste link</span>
          <select value={link.id_agente ?? ""} disabled={ocupado}
            onChange={(e) => mudar({ id_agente: e.target.value || null, ...(e.target.value ? { ativo: true } : {}) }, "Agente ligado ao link.")}>
            <option value="">Escolher agente…</option>
            {opcoes.map((a) => <option key={a.id} value={a.id}>
              {a.nome}{a.numeros?.length > 1 ? ` · ${a.numeros.length} números` : a.numero ? ` · ${formatarTelefone(a.numero)}` : ""}
              {a.tipo_canal === "oficial" ? " · oficial" : ""}{a.situacao !== "ativo" ? " (pausado)" : a.modo === "teste" ? " (em teste)" : ""}</option>)}
          </select>
          {numeros.length > 1 && <>
            <span className="lbl" style={{ marginTop: 12 }}>Número que atende os leads deste link</span>
            <div className="inl-nums" role="radiogroup" aria-label="Número que atende os leads deste link">
              {numeros.map((n) => {
                const on = n.id_canal === link.id_canal;
                return (
                  <button key={n.id_canal} type="button" role="radio" aria-checked={on} disabled={ocupado || on}
                    className={`inl-num${on ? " on" : ""}${n.ativo ? "" : " off"}`}
                    onClick={() => mudar({ id_canal: n.principal ? null : n.id_canal, modelo: null }, "Número do link salvo. Escolha a mensagem aprovada dele.")}>
                    <Phone size={14} />
                    <span><b>{formatarTelefone(n.numero)}</b>
                      <small>{[n.principal && "Principal", n.tipo === "oficial" ? "Oficial" : "Comum", !n.ativo && "Desconectado"].filter(Boolean).join(" · ")}</small></span>
                    {on && <Check size={14} className="inl-num-ok" />}
                  </button>
                );
              })}
            </div>
            <span className="ajuda">O agente atende {numeros.length} números: o lead do quiz recebe a 1ª mensagem pelo número marcado.</span>
          </>}
          {agentePausado && <span className="ajuda aviso">O agente está pausado: os leads chegam, mas a IA só responde quando ele for religado.</span>}
          {link.modo_agente === "teste" && <span className="ajuda aviso">Agente em modo teste: a IA só fala com os números de teste dele.</span>}
        </div>
      </div>

      {oficial && link.id_agente && link.id_canal &&
        <SeletorModelo link={link} ocupado={ocupado} aoEscolher={(m) => mudar({ modelo: m }, m ? "Mensagem aprovada salva." : "Mensagem tirada.")} />}
      {link.id_agente && link.id_canal && <ComoFunciona oficial={oficial} />}
      {link.id_agente && <span className="ajuda inl-etiqueta">Todo lead deste link ganha a etiqueta <b>📝Formulário</b> na Central e card no CRM (coluna SDR): filtre pela etiqueta para ver só os leads do quiz.</span>}

      <div className="inl-numeros">
        <span><b>{link.recebidos}</b> leads recebidos</span>
        {oficial
          ? <><span><b>{link.modelos_enviados}</b> mensagens aprovadas enviadas</span><span><b>{link.responderam_modelo}</b> responderam e a IA seguiu</span></>
          : <span><b>{link.iniciados}</b> conversas iniciadas pela IA</span>}
        <span>Último: {link.ultimo_em ? quando(link.ultimo_em) : "nenhum ainda"}</span>
        <button type="button" className="inl-mais" onClick={() => setAvancado((v) => !v)}>Ajustes do quiz <ChevronDown size={14} className={avancado ? "girado" : ""} /></button>
      </div>

      {avancado && (
        <div className="inl-avancado">
          <label className="field">
            <span className="lbl">ID/Name do último botão do quiz</span>
            <input value={campoFinal} onChange={(e) => setCampoFinal(e.target.value)} placeholder="lead_completo" />
            <span className="ajuda">É o mesmo nome do “Clique em componente” na Inlead. Só esse envio inicia a conversa. Deixe vazio se a Inlead manda um envio só, no fim.</span>
          </label>
          <label className="field">
            <span className="lbl">Texto das perguntas (opcional)</span>
            <textarea rows={4} value={perguntas} onChange={(e) => setPerguntas(e.target.value)}
              placeholder={"afastamento_inss = Ficou afastado pelo INSS?\ntempo_alta = Há quanto tempo teve alta?"} />
            <span className="ajuda">Um por linha: nome do campo na Inlead = a pergunta. Sem isso, a IA lê o próprio nome do campo (ex.: “Afastamento inss? Sim”).</span>
          </label>
          <button type="button" className="btn pri" style={{ alignSelf: "flex-start" }} disabled={ocupado}
            onClick={() => mudar({ campo_final: campoFinal, perguntas: Object.fromEntries(perguntas.split("\n").map((l) => l.split("="))
              .filter((p) => p.length >= 2 && p[0].trim() && p.slice(1).join("=").trim()).map((p) => [p[0].trim(), p.slice(1).join("=").trim()])) },
              "Ajustes do quiz salvos.")}><Save />Salvar ajustes</button>
        </div>
      )}
    </div>
  );
}

/** Número oficial (API da Meta): a conversa nova só começa com mensagem aprovada. O escritório escolhe uma das
 * aprovadas do número num popup com busca e prévia em balão (mesmo visual do Follow-up); o parâmetro de nome
 * ({{NOME}}, {{1}}) recebe o primeiro nome do lead. A IA segue quando o lead responder. */
function SeletorModelo({ link, ocupado, aoEscolher }: { link: LinkInlead; ocupado: boolean; aoEscolher: (m: ModeloOficial | null) => void }) {
  const url = `/integracoes/inlead/modelos?id_agente=${link.id_agente}&id_canal=${link.id_canal}`;
  const lista = useCarregar<{ oficial: boolean; modelos: ModeloOficial[] }>(url, [url], { guardar: false });
  const [aberto, setAberto] = useState(false);
  const modelos = lista.dados?.modelos ?? [];
  const atual = link.modelo?.id ? modelos.find((m) => m.id === link.modelo?.id) ?? link.modelo : null;
  const sumiu = Boolean(link.modelo?.id && lista.dados && !modelos.some((m) => m.id === link.modelo?.id));
  return (
    <div className="field inl-modelo">
      <span className="lbl">Mensagem aprovada que começa a conversa</span>
      {atual ? (
        <div className={`inl-modelo-atual${sumiu ? " ruim" : ""}`}>
          <div className="inl-modelo-cab">
            <MessageSquareText size={15} />
            <b title={atual.nome}>{atual.nome || "Mensagem escolhida"}</b>
            {sumiu && <span className="chip bad">não está mais aprovada</span>}
            <button type="button" className="btn sm" disabled={ocupado} onClick={() => setAberto(true)}>Trocar</button>
          </div>
          <div className="fu2-of-balao">{exemplo(atual.texto) || "(mensagem sem texto)"}</div>
          <span className="ajuda">Prévia com um nome de exemplo: o lead recebe com o primeiro nome dele.</span>
        </div>
      ) : (
        <button type="button" className="inl-modelo-vazio" disabled={ocupado} onClick={() => setAberto(true)}>
          <MessageSquareText size={20} />
          <span><b>Escolher a mensagem aprovada</b>
            <small>Obrigatório no número oficial: sem ela, nenhum lead do quiz recebe mensagem.</small></span>
        </button>
      )}
      {lista.erro && <span className="ajuda aviso">Não deu para buscar as mensagens do número: {lista.erro}</span>}
      <EscolherModelo aberto={aberto} modelos={lista.dados ? modelos : null} carregando={lista.carregando} atual={link.modelo?.id ?? null}
        aoAtualizar={() => lista.recarregar()} aoFechar={() => setAberto(false)}
        aoEscolher={(m) => { aoEscolher(m); setAberto(false); }} />
    </div>
  );
}

/** Prévia como o lead vê: [NOME] e {{NOME}}/{{1}} viram um primeiro nome de exemplo. */
const exemplo = (texto: string) => exemploFollowup(texto.replace(/\[\s*(nome|name|primeiro_nome|cliente|lead)\s*\]/gi, "Maria"));
const temNome = (m: ModeloOficial) => (m.parametros?.length ?? 0) > 0 || /\[\s*(nome|name|primeiro_nome)\s*\]|\{\{\s*(1|nome|name)\s*\}\}/i.test(m.texto);

const ordemNatural = new Intl.Collator("pt-BR", { numeric: true, sensitivity: "base" });
const semAcento = (t: string) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

function EscolherModelo({ aberto, modelos, carregando, atual, aoAtualizar, aoFechar, aoEscolher }: {
  aberto: boolean; modelos: ModeloOficial[] | null; carregando: boolean; atual: string | null;
  aoAtualizar: () => void; aoFechar: () => void; aoEscolher: (m: ModeloOficial) => void;
}) {
  const [busca, setBusca] = useState("");
  const [marcada, setMarcada] = useState<string | null>(atual);
  useEffect(() => { if (aberto) { setMarcada(atual); setBusca(""); } }, [aberto, atual]);
  const ordenadas = [...(modelos ?? [])].sort((a, b) => ordemNatural.compare(a.nome || a.texto, b.nome || b.texto));
  const termos = semAcento(busca).split(/\s+/).filter(Boolean);
  const visiveis = termos.length ? ordenadas.filter((m) => termos.every((t) => semAcento(`${m.nome} ${m.texto}`).includes(t))) : ordenadas;
  const escolhida = ordenadas.find((m) => m.id === marcada) ?? null;
  return (
    <Dialog open={aberto} onOpenChange={(v) => { if (!v) aoFechar(); }}>
      <DialogContent className="sm:max-w-2xl fu2-of-dialogo">
        <DialogHeader>
          <DialogTitle>Mensagem que começa a conversa</DialogTitle>
          <DialogDescription>Escolha a mensagem aprovada que o lead recebe ao terminar o quiz. Quando ele responder, a IA segue o atendimento normal com as respostas do quiz na memória.</DialogDescription>
        </DialogHeader>
        <label className="inl-busca">
          <Search size={15} />
          <input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar pelo nome ou pelo texto (ex.: formulário, auxílio)" autoFocus />
          {modelos && <small>{visiveis.length} de {modelos.length}</small>}
        </label>
        <div className="fu2-of-lista inl-lista" role="radiogroup" aria-label="Mensagens aprovadas">
          {carregando && !modelos ? <p className="fu2-of-vazio">Buscando as mensagens aprovadas do número…</p>
            : !modelos?.length ? <p className="fu2-of-vazio">Este número ainda não tem mensagem aprovada pela Meta. Crie a mensagem, espere a aprovação e clique em <b>Atualizar lista</b>.</p>
            : !visiveis.length ? <p className="fu2-of-vazio">Nenhuma mensagem com “{busca}”.</p>
            : visiveis.map((m) => {
                const on = m.id === marcada;
                return (
                  <button key={m.id} type="button" role="radio" aria-checked={on} className={`fu2-of-opcao${on ? " on" : ""}`}
                    onClick={() => setMarcada(m.id)} onDoubleClick={() => aoEscolher(m)}>
                    <span className="fu2-of-marca inl-radio" aria-hidden>{on && <Check size={13} strokeWidth={3} />}</span>
                    <span className="fu2-of-corpo">
                      <span className="inl-op-nome">{m.nome || "Sem nome"}</span>
                      <span className="fu2-of-balao">{exemplo(m.texto) || "(mensagem sem texto)"}</span>
                      {temNome(m) && <span className="fu2-of-info"><span className="fu2-of-tipo">Com o nome do lead</span></span>}
                    </span>
                  </button>
                );
              })}
        </div>
        <div className="fu2-of-rodape">
          <button type="button" className="fu2-of-atualizar" onClick={aoAtualizar} disabled={carregando}>
            <RefreshCw size={14} className={carregando ? "gira" : ""} />Atualizar lista</button>
          <a className="fu2-of-atualizar" href={URL_CRIAR_MENSAGEM} target="_blank" rel="noopener noreferrer"><Plus size={14} />Criar mensagem<ExternalLink size={12} /></a>
          <span className="fu2-of-conta">{escolhida ? "1 escolhida" : "Nenhuma escolhida"}</span>
          <button type="button" className="fu2-of-salvar" disabled={!escolhida} onClick={() => escolhida && aoEscolher(escolhida)}>Usar esta mensagem</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** O caminho do lead neste link, em 3 passos: no oficial a conversa começa pela mensagem aprovada e a IA entra na
 * resposta do lead; no número comum a IA começa sozinha. */
function ComoFunciona({ oficial }: { oficial: boolean }) {
  const passos = oficial ? [
    ["Lead termina o quiz", "Sai a mensagem aprovada escolhida acima, com o primeiro nome dele. O card no CRM, a etiqueta 📝Formulário e a nota com as respostas já entram."],
    ["A IA espera a resposta", "No número oficial a IA só pode escrever depois que o lead responde. Se ele não responder, o follow-up do número oficial segue a cadência."],
    ["Lead respondeu: atendimento normal", "A IA faz a abertura do agente (apresentação e vídeo), já com as respostas do quiz na memória, e segue o roteiro até o contrato."],
  ] : [
    ["Lead termina o quiz", "As respostas entram na memória da IA. O card no CRM, a etiqueta 📝Formulário e a nota com as respostas entram junto."],
    ["A IA começa a conversa", "Abertura normal do agente (apresentação e vídeo), sem perguntar de novo o que o lead já marcou no quiz."],
    ["Atendimento normal", "Daí em diante é o roteiro do agente, com follow-up, troca de etapa e contrato."],
  ];
  return (
    <div className="inl-como">
      <span className="lbl">Como vai funcionar {oficial ? "(número oficial: começa pela mensagem aprovada)" : "(número comum: a IA começa sozinha)"}</span>
      <ol>{passos.map(([t, x], i) => <li key={t}><i>{i + 1}</i><div><b>{t}</b><span>{x}</span></div></li>)}</ol>
    </div>
  );
}

/** Passo a passo animado (o "gifzinho"): troca sozinho a cada 3,5 s; clicar num passo para nele. */
function PassoAPasso() {
  const [passo, setPasso] = useState(0);
  const [parado, setParado] = useState(false);
  useEffect(() => {
    if (parado) return;
    const t = setInterval(() => setPasso((p) => (p + 1) % PASSOS.length), 3500);
    return () => clearInterval(t);
  }, [parado]);
  const p = PASSOS[passo];
  return (
    <div className="inl-passos">
      <span className="lbl">Como ligar na Inlead</span>
      <div className="inl-passos-corpo">
        <ol>
          {PASSOS.map((x, i) => (
            <li key={x.titulo} className={i === passo ? "atual" : i < passo ? "feito" : ""}>
              <button type="button" onClick={() => { setPasso(i); setParado(true); }}><i>{i + 1}</i>{x.titulo}</button>
            </li>
          ))}
        </ol>
        <div className="inl-tela" key={passo}>
          <TelaFalsa tela={p.tela} />
          <p>{p.texto}</p>
        </div>
      </div>
    </div>
  );
}

function TelaFalsa({ tela }: { tela: string }) {
  if (tela === "copiar") return (
    <div className="tf"><div className="tf-barra"><span /><span /><span /></div>
      <div className="tf-corpo"><div className="tf-url">https://…/webhook/inlead/…<em className="tf-clique">Copiar</em></div></div></div>);
  if (tela === "menu") return (
    <div className="tf"><div className="tf-barra"><span /><span /><span /><b>inlead</b></div>
      <div className="tf-corpo tf-abas"><span>Editor</span><span className="on tf-pisca">Configurações</span><span>Leads</span>
        <div className="tf-sub"><span>Geral</span><span className="on tf-pisca2">Webhook</span><span>Pixel</span></div></div></div>);
  if (tela === "url") return (
    <div className="tf"><div className="tf-barra"><span /><span /><span /><b>Webhook</b></div>
      <div className="tf-corpo"><label>API URL</label><div className="tf-campo tf-digita">https://…/webhook/inlead/…</div></div></div>);
  if (tela === "gatilho") return (
    <div className="tf"><div className="tf-barra"><span /><span /><span /><b>Webhook</b></div>
      <div className="tf-corpo"><label>Gatilho de envio</label>
        <div className="tf-op"><i />A cada etapa</div><div className="tf-op on"><i />Clique em componente</div>
        <div className="tf-campo tf-digita">lead_completo</div></div></div>);
  if (tela === "publicar") return (
    <div className="tf"><div className="tf-barra"><span /><span /><span /><b>Webhook</b></div>
      <div className="tf-corpo tf-botoes"><em className="tf-btn">Concluir</em><em className="tf-btn azul tf-pisca2">Publicar</em></div></div>);
  return (
    <div className="tf tf-whats"><div className="tf-barra verde"><b>WhatsApp</b></div>
      <div className="tf-corpo"><div className="tf-bolha video">▶ vídeo de apresentação</div>
        <div className="tf-bolha">Olá, Jefferson! Vi que você respondeu nosso formulário…</div>
        <div className="tf-bolha">Em que mês e ano foi o acidente?</div></div></div>);
}
