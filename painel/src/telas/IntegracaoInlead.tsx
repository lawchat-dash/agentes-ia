import { useEffect, useState } from "react";
import { Check, ChevronDown, Copy, Plus, Power, Save, Trash2, Webhook } from "lucide-react";
import BotaoBrilho from "@/components/reactbits/BotaoBrilho";
import { api, enviar, formatarTelefone, quando } from "../api";
import { Alerta, Carregando, Vazio, useAcao, useCarregar } from "../componentes/ui";
import logoInlead from "../assets/inlead-logo.svg";
import "./inlead.css";

export interface LinkInlead {
  id: string; nome: string; ativo: boolean; id_agente: string | null; nome_agente: string | null; situacao_agente: string | null;
  modo_agente: string | null; numero_canal: string | null; campo_final: string; perguntas: Record<string, string>;
  recebidos: number; iniciados: number; ultimo_em: string | null; url: string | null;
}
interface AgenteOp { id: string; nome: string; situacao: string; modo: string; numero: string | null; tipo_canal: string | null }
interface Recebido { id: string; nome: string | null; telefone: string | null; situacao: string; detalhe: string | null; recebido_em: string; nome_link: string;
  respostas: { pergunta: string; resposta: string }[] }
export interface DadosInlead { liberada: boolean; links: LinkInlead[]; recebidos: Recebido[]; agentes: AgenteOp[] }

const SITUACAO: Record<string, [string, string]> = {
  iniciado: ["IA iniciou a conversa", "ok"], ja_era_lead: ["Já era lead", "warn"], recebido: ["Recebido", "info"],
  sem_telefone: ["Sem WhatsApp válido", "bad"], sem_agente: ["Link sem agente", "bad"], sem_numero: ["Número desconectado", "bad"],
  numero_oficial: ["Número oficial", "bad"], agente_pausado: ["Agente pausado", "warn"], fora_do_teste: ["Fora da lista de teste", "warn"], ignorado: ["Ignorado", "warn"], erro: ["Erro", "bad"],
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
  const ativos = dados.agentes.filter((a) => a.situacao === "ativo" && a.tipo_canal !== "oficial");
  const comuns = dados.agentes.filter((a) => a.tipo_canal !== "oficial");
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
          <BotaoBrilho size="md" radius={10} disabled={ocupado} onClick={gerar}><Power />Ativar e gerar o link</BotaoBrilho>
        </div>
      ) : (
        <>
          <div className="inl-cab"><span className="lbl">Links (um por quiz ou por agente)</span>
            <button className="btn sm" disabled={ocupado} onClick={gerar}><Plus />Gerar outro link</button></div>
          {dados.links.map((l) => <CartaoLink key={l.id} link={l} agentes={dados.agentes} aoMudar={mudou} />)}
          {!ativos.length && <Alerta tipo="warn">Nenhum agente ativo em número comum. Os leads chegam e ficam guardados, mas a IA só começa a conversa quando o agente do link estiver ativo.</Alerta>}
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
                  <td><span className={`chip ${tom}`}>{rotulo}</span>{r.detalhe && <div className="muted inl-detalhe">{r.detalhe}</div>}</td>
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
  const opcoes = agentes.filter((a) => a.tipo_canal !== "oficial");
  const semAgente = !link.id_agente;
  const agentePausado = link.id_agente && link.situacao_agente !== "ativo";

  return (
    <div className={`inl-link${link.ativo && !semAgente ? " ligado" : ""}`}>
      <div className="inl-link-topo">
        <input className="inl-nome" value={nome} maxLength={80} onChange={(e) => setNome(e.target.value)}
          onBlur={() => nome.trim() && nome !== link.nome && mudar({ nome }, "Nome salvo.")} aria-label="Nome do link" />
        <span className={`chip ${link.ativo && !semAgente ? "ok" : "warn"}`}>{semAgente ? "escolha o agente" : link.ativo ? "ligado" : "desligado"}</span>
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
        <label className="field">
          <span className="lbl">Agente que atende os leads deste link</span>
          <select value={link.id_agente ?? ""} disabled={ocupado}
            onChange={(e) => mudar({ id_agente: e.target.value || null, ...(e.target.value ? { ativo: true } : {}) }, "Agente ligado ao link.")}>
            <option value="">Escolher agente…</option>
            {opcoes.map((a) => <option key={a.id} value={a.id}>
              {a.nome}{a.numero ? ` · ${formatarTelefone(a.numero)}` : ""}{a.situacao !== "ativo" ? " (pausado)" : a.modo === "teste" ? " (em teste)" : ""}</option>)}
          </select>
          {agentePausado && <span className="ajuda aviso">O agente está pausado: os leads chegam, mas a IA só responde quando ele for religado.</span>}
          {link.modo_agente === "teste" && <span className="ajuda aviso">Agente em modo teste: a IA só fala com os números de teste dele.</span>}
        </label>
      </div>

      <div className="inl-numeros">
        <span><b>{link.recebidos}</b> leads recebidos</span>
        <span><b>{link.iniciados}</b> conversas iniciadas pela IA</span>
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
          <BotaoBrilho size="md" radius={10} style={{ alignSelf: "flex-start" }} disabled={ocupado}
            onClick={() => mudar({ campo_final: campoFinal, perguntas: Object.fromEntries(perguntas.split("\n").map((l) => l.split("="))
              .filter((p) => p.length >= 2 && p[0].trim() && p.slice(1).join("=").trim()).map((p) => [p[0].trim(), p.slice(1).join("=").trim()])) },
              "Ajustes do quiz salvos.")}><Save />Salvar ajustes</BotaoBrilho>
        </div>
      )}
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
