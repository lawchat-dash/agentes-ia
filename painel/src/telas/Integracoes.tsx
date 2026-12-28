import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import BotaoBrilho from "@/components/reactbits/BotaoBrilho";
import { ArrowUpRight, Building2, CheckCircle2, ChevronRight, Copy, KeyRound, Link2, Lock, Mail, MapPin, Phone, PlugZap, RefreshCw, Save } from "lucide-react";
import { api, enviar, formatarTelefone, quando, type Canal } from "../api";
import { Alerta, Cabecalho, Carregando, Modal, MolduraOpcional, Situacao, Vazio, useAcao, useCarregar } from "../componentes/ui";
import { useSessao } from "../sessao";
import { useVerCreditos } from "../componentes/AvisoSaldo";
import { IntegracaoZapSign } from "./IntegracaoZapSign";
import { IntegracaoInlead, type DadosInlead } from "./IntegracaoInlead";
import logoInlead from "../assets/inlead-logo.svg";
import { WebhooksPopup, resumoWebhooks } from "./IntegracaoWebhooks";
import type { DadosWebhooks } from "./webhooks/tipos";
import logoWebhook from "../assets/webhook-logo.svg";
import { SeloSaude, TestarConexao, TipoNumero, useSaudeNumeros, type SaudeCanal } from "../componentes/SaudeNumero";
import logoLawChat from "../assets/lawchat-icone.svg";
import fotoLawChat from "../assets/lawchat-perfil.jpg";
import logoZapSign from "../assets/zapsign-logo.png";
import logoTramita from "../assets/tramitasign-logo.png";
import { GuiaTramitaSignPopup, trocarAssinador, type Assinador } from "@/components/agent/TramitaSign";
import logoAsaas from "../assets/asaas.png";
import "./integracoes.css";

interface Integracao { situacao: string; final_segredo: string | null; config: Record<string, any>; erro: string | null; testado_em: string | null; tem_segredo: boolean; }
interface Empresa { nome?: string | null; razao_social?: string | null; documento?: string | null; tipo_pessoa?: string | null; email?: string | null;
  telefone?: string | null; foto?: string | null; cidade?: string | null; sincronizado_em?: string | null }
interface Dados { integracoes: Record<string, Integracao>; canais: Canal[]; url_webhook_configurada: boolean; url_webhook_zapsign: string | null; url_botao_ia: string | null;
  segredo_controle_ia?: string | null; conta_lawchat?: boolean; empresa?: Empresa; assinador?: Assinador }
interface PainelCrm { id: string; titulo: string; tipo: string; etapas: { id: string; titulo: string }[] }
type Aberto = "lawchat" | "crm" | "zapsign" | "tramitasign" | "inlead" | "webhooks" | null;
type Estado = "ok" | "atencao" | "erro" | "pendente" | "bloqueado";
const ROTULO_ESTADO: Record<Estado, string> = { ok: "Conectada", atencao: "Atenção", erro: "Com erro", pendente: "Não configurada", bloqueado: "Depois da LawChat" };

function estadoDe(i?: Integracao): Estado {
  if (!i) return "pendente";
  if (i.situacao === "ok") return "ok";
  if (i.situacao === "erro" || i.erro) return "erro";
  return "pendente";
}

/** Integrações em caixas (dono, 12/12): cada integração numa caixa com a logo, o estado e o resumo; o clique abre a
 *  configuração dela num popup. No topo, a empresa como a LawChat conhece (nome, documento, contato), com a foto. */
export function TelaIntegracoes() {
  const { escritorio, visao } = useSessao();
  const verCreditos = useVerCreditos();
  const { dados, erro, recarregar } = useCarregar<Dados>("/integracoes", [escritorio]);
  const saude = useSaudeNumeros(escritorio);
  const [aberto, setAberto] = useState<Aberto>(null);
  const inlead = useCarregar<DadosInlead>("/integracoes/inlead", [escritorio]);
  const webhooks = useCarregar<DadosWebhooks>("/integracoes/webhooks", [escritorio, visao]);
  if (!dados) return <Carregando erro={erro} />;
  const helena = dados.integracoes.helena;
  const crm = dados.integracoes.crm;
  const zap = dados.integracoes.zapsign;
  const lawchatOk = helena?.situacao === "ok";
  const aoMudar = () => { recarregar(); saude.recarregar(); };

  const caiu = helena?.config?.webhook_situacao === "desconectado";
  const recebendo = !caiu && Boolean(helena?.config?.webhook_conectado);
  const comAgente = dados.canais.filter((c) => c.nome_agente).length;
  const estLawChat: Estado = !lawchatOk ? estadoDe(helena) : caiu ? "erro" : recebendo ? "ok" : "atencao";
  const estCrm: Estado = !lawchatOk ? "bloqueado" : crm?.config?.id_painel ? "ok" : "pendente";
  const zc = zap?.config ?? {};
  const modelos = (zc.modelos ?? []) as { nome: string; padrao: boolean; id_ativado?: string | null; id_agente?: string | null }[];
  const modeloPadrao = modelos.find((m) => m.padrao && !m.id_ativado && !m.id_agente) ?? modelos.find((m) => m.padrao);
  const deProdutos = modelos.filter((m) => m.id_ativado || m.id_agente).length;
  const inl = inlead.dados;
  const linksLigados = (inl?.links ?? []).filter((l) => l.ativo && l.id_agente);
  const estInlead: Estado = !lawchatOk ? "bloqueado" : !inl?.links.length ? "pendente" : linksLigados.length ? "ok" : "atencao";
  // ZapSign ou TramitaSign (22/12): um só em uso; o outro aparece desligado, com "Usar este".
  const tra = dados.integracoes.tramitasign;
  const emTramita = dados.assinador === "tramitasign";
  const modelosTra = (tra?.config?.modelos ?? []) as typeof modelos;
  const padraoTra = modelosTra.find((m) => m.padrao) ?? modelosTra[0];
  const estZapSo: Estado = estadoDe(zap) === "ok" && !modelos.length ? "atencao" : estadoDe(zap);
  const zapPronta = estadoDe(zap) === "ok" && Boolean(zap?.tem_segredo);
  const estZap: Estado = emTramita ? "pendente" : estZapSo;
  const estTra: Estado = emTramita ? estadoDe(tra) : "pendente";
  const usar = async (qual: Assinador) => { if (await trocarAssinador(qual)) recarregar(); };

  return (
    <>
      <Cabecalho eyebrow="Configurar" titulo="Integrações" texto="Cada caixa é uma integração do escritório. Clique para ver e mudar a configuração." />
      <CartaoEmpresa empresa={dados.empresa} contaLawChat={Boolean(dados.conta_lawchat)} />
      <div className="ig-grade">
        <Caixa logo={logoLawChat} nome="LawChat" desc="Central de Atendimento, WhatsApp e recebimento das mensagens para a IA." estado={estLawChat}
          linhas={[
            [lawchatOk ? `${dados.canais.length} ${dados.canais.length === 1 ? "número" : "números"} · ${comAgente} com agente` : "Chave de acesso não salva", true],
            [caiu ? "Recebimento caiu: clique para religar" : recebendo ? "Recebendo as mensagens" : "Recebimento não ligado", !caiu && recebendo],
            [helena?.final_segredo ? `Chave termina em ${helena.final_segredo}` : "", true],
          ]} aoAbrir={() => setAberto("lawchat")} />
        <Caixa logo={logoLawChat} marca="CRM" nome="CRM da LawChat" desc="O painel onde os leads da IA aparecem e andam pelas colunas." estado={estCrm}
          linhas={[[estCrm === "bloqueado" ? "Conecte a LawChat primeiro" : crm?.config?.titulo_painel ? `Painel: ${crm.config.titulo_painel}` : "Nenhum painel escolhido", Boolean(crm?.config?.titulo_painel)]]}
          aoAbrir={estCrm === "bloqueado" ? undefined : () => setAberto("crm")} />
        <Caixa logo={logoZapSign} nome="ZapSign" desc="Contrato gerado pela IA, link de assinatura, lembretes e o que acontece depois que o lead assina." estado={estZap} rotuloEstado={emTramita ? "Desligada" : undefined}
          linhas={[
            [modeloPadrao ? `Modelo: ${modeloPadrao.nome}` : "Nenhum modelo de contrato", Boolean(modeloPadrao)],
            [deProdutos ? `${deProdutos} ${deProdutos === 1 ? "modelo de produto" : "modelos de produtos"}` : "", true],
            [zc.lembretes?.ativo === false ? "Lembretes de assinatura desligados" : "Lembretes de assinatura ligados", zc.lembretes?.ativo !== false],
            [zc.mensagens?.pos_assinatura ? "Mensagem depois da assinatura: personalizada" : "Mensagem depois da assinatura: padrão", true],
          ]} aoAbrir={() => setAberto("zapsign")} />
        <Caixa logo={logoTramita} nome="TramitaSign" desc="O contrato sai da sua conta da Tramitação Inteligente. Use no lugar da ZapSign: um ou outro." estado={estTra} rotuloEstado={!emTramita && zapPronta ? "Desligado" : undefined}
          linhas={[
            [emTramita ? `Contrato: ${padraoTra?.nome ?? "nenhum"}` : zapPronta ? "O escritório usa a ZapSign" : "Escolha este ou a ZapSign", emTramita],
            [emTramita ? "Lembretes e mensagens: na caixa da ZapSign" : "", true],
            [emTramita && !tra?.config?.webhook_id ? "Aviso de assinatura não ligado: a IA confere a cada 30 min" : "", false],
          ]} aoAbrir={() => setAberto("tramitasign")} />
        <Caixa logo={logoInlead} nome="Inlead" desc="Leads dos quizzes da Inlead entram na memória da IA e ela começa a conversa no WhatsApp." estado={estInlead}
          linhas={estInlead === "bloqueado" ? [["Conecte a LawChat primeiro", false]] : [
            [inl?.links.length ? `${linksLigados.length} de ${inl.links.length} ${inl.links.length === 1 ? "link ligado" : "links ligados"} a agente` : "Nenhum link gerado", linksLigados.length > 0],
            [linksLigados.length ? `Agente: ${[...new Set(linksLigados.map((l) => l.nome_agente))].join(", ")}` : "", true],
            [inl?.recebidos.length ? `Último lead: ${quando(inl.recebidos[0].recebido_em)}` : "", true],
          ]} aoAbrir={estInlead === "bloqueado" ? undefined : () => setAberto("inlead")} />
        {webhooks.dados?.liberada && <Caixa logo={logoWebhook} nome="Webhooks" desc="Contrato assinado, mudança de departamento e os outros avisos vão sozinhos para o sistema do escritório."
          {...resumoWebhooks(webhooks.dados)} aoAbrir={() => setAberto("webhooks")} />}
        {verCreditos && <Caixa logo={logoAsaas} nome="Créditos da IA" desc="O consumo da IA sai do saldo do escritório. Recarga por Pix, cartão ou automática." estado="ok" rotuloEstado="Pelo Asaas"
          linhas={[["Ver saldo, consumo e recarregar", true]]} para="/consumo" />}
      </div>

      {aberto === "lawchat" && (
        <Popup titulo="LawChat" logo={logoLawChat} aoFechar={() => setAberto(null)}>
          <IntegracaoHelena semMoldura integracao={helena} canais={dados.canais} saude={saude.dados?.canais ?? []} webhookPossivel={dados.url_webhook_configurada} aoMudar={aoMudar} />
        </Popup>
      )}
      {aberto === "crm" && (
        <Popup titulo="CRM da LawChat" logo={logoLawChat} aoFechar={() => setAberto(null)}>
          <IntegracaoCrm semMoldura integracao={crm} aoMudar={recarregar} />
        </Popup>
      )}
      {aberto === "inlead" && (
        <Popup titulo="Inlead" logo={logoInlead} largura={1000} sub="Cada mudança salva na hora." aoFechar={() => { setAberto(null); inlead.recarregar(); }}>
          <IntegracaoInlead aoMudar={inlead.recarregar} />
        </Popup>
      )}
      {aberto === "webhooks" && webhooks.dados?.liberada && <WebhooksPopup dados={webhooks.dados} recarregar={webhooks.recarregar} aoFechar={() => setAberto(null)} />}
      <GuiaTramitaSignPopup aberto={aberto === "tramitasign"} aoFechar={() => { setAberto(null); recarregar(); }} aoSalvo={() => { setAberto(null); recarregar(); }} />
      {aberto === "zapsign" && (
        <Popup titulo="ZapSign" logo={logoZapSign} largura={1040} aoFechar={() => setAberto(null)}>
          {emTramita && <Alerta tipo="warn">O escritório usa o <b>TramitaSign</b>. As mensagens, os lembretes e a mídia desta tela valem para ele também; o token e os modelos daqui ficam guardados.
            {zapPronta && <> <button className="btn sm" onClick={() => void usar("zapsign")}>Usar a ZapSign</button></>}</Alerta>}
          <IntegracaoZapSign semMoldura integracao={zap} urlWebhook={dados.url_webhook_zapsign} aoMudar={recarregar} />
        </Popup>
      )}
    </>
  );
}

function iniciais(nome: string): string {
  const p = nome.replace(/[^\p{L}\p{N} ]/gu, " ").split(/\s+/).filter(Boolean);
  return ((p[0]?.[0] ?? "?") + (p[1]?.[0] ?? "")).toUpperCase();
}

function CartaoEmpresa({ empresa, contaLawChat }: { empresa?: Empresa; contaLawChat: boolean }) {
  const [falhou, setFalhou] = useState(false);
  if (!empresa?.nome) return null;
  const foto = contaLawChat && !empresa.foto ? fotoLawChat : empresa.foto;
  return (
    <div className="ig-empresa">
      {foto && !falhou ? <img className="ig-empresa-foto" src={foto} alt="" referrerPolicy="no-referrer" onError={() => setFalhou(true)} />
        : <span className="ig-empresa-foto ig-iniciais">{iniciais(empresa.nome)}</span>}
      <div className="ig-empresa-txt">
        <b>{empresa.nome}</b>
        {empresa.razao_social && empresa.razao_social !== empresa.nome && <span className="ig-razao">{empresa.razao_social}</span>}
        <div className="ig-empresa-dados">
          {empresa.documento && <span><Building2 size={13} />{empresa.tipo_pessoa === "PF" ? "CPF" : "CNPJ"} {empresa.documento}</span>}
          {empresa.email && <span><Mail size={13} />{empresa.email}</span>}
          {empresa.telefone && <span><Phone size={13} />{empresa.telefone}</span>}
          {empresa.cidade && <span><MapPin size={13} />{empresa.cidade}</span>}
        </div>
      </div>
      <span className="ig-empresa-fonte"><img src={logoLawChat} alt="" />Dados da conta na LawChat{empresa.sincronizado_em ? ` · atualizados ${quando(empresa.sincronizado_em)}` : ""}</span>
    </div>
  );
}

function Caixa({ logo, marca, nome, desc, estado, rotuloEstado, linhas, aoAbrir, para }: {
  logo: string; marca?: string; nome: string; desc: string; estado: Estado; rotuloEstado?: string; linhas: [string, boolean][];
  aoAbrir?: () => void; para?: string;
}) {
  const conteudo = (
    <>
      <div className="ig-caixa-topo">
        <span className="ig-logo"><img src={logo} alt="" />{marca && <i>{marca}</i>}</span>
        <span className={`ig-estado ${estado}`}>{estado === "bloqueado" && <Lock size={11} />}{rotuloEstado ?? ROTULO_ESTADO[estado]}</span>
      </div>
      <b className="ig-nome">{nome}</b>
      <p className="ig-desc">{desc}</p>
      <ul className="ig-linhas">
        {linhas.filter(([t]) => t).map(([t, bom]) => <li key={t} className={bom ? "" : "aviso"}>{t}</li>)}
      </ul>
      <span className="ig-abrir">{para ? <>Abrir <ArrowUpRight size={14} /></> : aoAbrir ? <>Configurar <ChevronRight size={14} /></> : "Conecte a LawChat para liberar"}</span>
    </>
  );
  if (para) return <Link className="ig-caixa" to={para}>{conteudo}</Link>;
  return <button type="button" className={`ig-caixa${aoAbrir ? "" : " travada"}`} onClick={aoAbrir} disabled={!aoAbrir}>{conteudo}</button>;
}

function Popup({ titulo, logo, largura = 900, sub = "As mudanças salvam em cada botão Salvar.", aoFechar, children }: { titulo: string; logo: string; largura?: number; sub?: string; aoFechar: () => void; children: ReactNode }) {
  return (
    <Modal titulo={titulo} largura={largura} aoFechar={aoFechar}
      texto={<span className="ig-popup-sub"><img src={logo} alt="" />{sub}</span>}
      rodape={<button className="btn" onClick={aoFechar}>Fechar</button>}>
      <div className="ig-popup">{children}</div>
    </Modal>
  );
}

function IntegracaoHelena({ integracao, canais, saude, webhookPossivel, aoMudar, semMoldura }: { integracao?: Integracao; canais: Canal[]; saude: SaudeCanal[]; webhookPossivel: boolean; aoMudar: () => void; semMoldura?: boolean }) {
  const saudeDo = new Map(saude.map((c) => [c.id, c]));
  const { ocupado, executar } = useAcao();
  const [token, setToken] = useState("");
  const conectada = integracao?.situacao === "ok";
  // O vigia (app/vigia.webhooks_ligados) confere a assinatura a cada ~10 min e refaz sozinho; "desconectado" = não deu.
  const caiu = integracao?.config?.webhook_situacao === "desconectado";
  const webhook = !caiu && Boolean(integracao?.config?.webhook_conectado);

  return (
    <MolduraOpcional semMoldura={semMoldura} titulo={<h3 style={{ display: "flex", gap: 8, alignItems: "center" }}><PlugZap className="i" />LawChat <Situacao valor={integracao?.situacao ?? "pendente"} /></h3>}>
      <div className="form">
        <div className="grid2">
          <div className="field">
            <label htmlFor="token-helena">Chave de acesso da Central de Atendimento</label>
            <div style={{ display: "flex", gap: 8 }}>
              <input id="token-helena" type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)}
                placeholder={integracao?.final_segredo ? `Salvo, termina em ${integracao.final_segredo}` : "Cole o token aqui"} />
              <BotaoBrilho size="md" radius={10} disabled={ocupado || token.trim().length < 10}
                onClick={() => executar(async () => { await enviar("/integracoes/helena", { token: token.trim() }, "PUT"); setToken(""); aoMudar(); }, "Token salvo e testado.")}><KeyRound />Salvar</BotaoBrilho>
            </div>
            <span className="ajuda">Normalmente a equipe LawChat já deixa isto pronto. Se pedirem: na Central de Atendimento, Ajustes › Integrações › Integração via API; copie a chave e cole aqui. Ela fica guardada com segurança; aqui só aparece o final.</span>
            {integracao?.erro && <Alerta tipo="bad">{integracao.erro}</Alerta>}
          </div>
          <div className="field">
            <span className="lbl">Recebimento das mensagens</span>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              {caiu ? <span className="chip bad">desconectado</span>
                : webhook ? <span className="chip ok"><CheckCircle2 size={12} />conectado</span> : <span className="chip warn">não conectado</span>}
              <button className="btn" style={caiu ? { background: "var(--bad)", borderColor: "var(--bad)", color: "#fff" } : undefined} disabled={ocupado || !conectada || !webhookPossivel}
                onClick={() => executar(async () => { const r = await api<{ assinatura: { acao: string } }>("/integracoes/helena/conectar", { metodo: "POST" }); aoMudar(); return r; },
                  "Recebimento das mensagens conferido.")}><Link2 />{caiu ? "Religar o recebimento" : webhook ? "Conferir o recebimento" : "Ligar o recebimento"}</button>
            </div>
            <span className="ajuda">Liga a IA às mensagens que chegam no WhatsApp. A ativação do primeiro agente já faz isso sozinha; o sistema confere a cada 10 minutos e religa se cair.</span>
            {caiu && <Alerta tipo="bad">O recebimento das mensagens caiu e não deu para religar sozinho{integracao?.config?.webhook_erro ? `: ${integracao.config.webhook_erro}` : ""}. As mensagens não chegam à IA até clicar em “Religar o recebimento”.</Alerta>}
            {integracao?.config?.webhook_conferido_em && <span className="muted" style={{ fontSize: 12 }}>Conferido pelo sistema: {quando(integracao.config.webhook_conferido_em)}</span>}
            {!webhookPossivel && <Alerta tipo="warn">O recebimento de mensagens ainda não está liberado na sua conta. Fale com o suporte LawChat.</Alerta>}
          </div>
        </div>

        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
            <span className="lbl">Números encontrados na LawChat</span>
            <button className="btn sm" style={{ marginLeft: "auto" }} disabled={ocupado || !conectada}
              onClick={() => executar(async () => { await api("/integracoes/helena/canais", { metodo: "POST" }); aoMudar(); }, "Números atualizados.")}><RefreshCw />Buscar números de novo</button>
          </div>
          {canais.length === 0 ? <Vazio>Nenhum número ainda. Salve o token para buscar.</Vazio> : (
            <div className="lst"><table>
              <thead><tr><th>Número</th><th>Tipo</th><th>Mensagens</th><th>Agente</th><th>Situação</th><th aria-label="Testar conexão" /></tr></thead>
              <tbody>{canais.map((c) => {
                const s = saudeDo.get(c.id);
                return (
                  <tr key={c.id}>
                    <td className="mono">{formatarTelefone(c.numero_normalizado)}</td>
                    <td><TipoNumero tipo={c.tipo} aviso={s?.aviso_tipo} /></td>
                    <td>{s ? <SeloSaude selo={s.selo} /> : <span className="muted">—</span>}</td>
                    <td>{c.nome_agente ?? <span className="muted">livre</span>}</td>
                    <td><Situacao valor={c.ativo ? "ativo" : "encerrado"} texto={c.ativo ? "ativo" : "desconectado no WhatsApp"} /></td>
                    <td style={{ textAlign: "right" }}>{conectada && <TestarConexao idCanal={c.id} numero={formatarTelefone(c.numero_normalizado)} />}</td>
                  </tr>
                );
              })}</tbody>
            </table></div>
          )}
          {saude.find((c) => c.aviso_tipo) && <span className="ajuda" style={{ display: "block", marginTop: 6 }}>{saude.find((c) => c.aviso_tipo)!.aviso_tipo}</span>}
        </div>
        {integracao?.testado_em && <span className="muted" style={{ fontSize: 12 }}>Última conferência: {quando(integracao.testado_em)}</span>}
      </div>
    </MolduraOpcional>
  );
}

function IntegracaoCrm({ integracao, aoMudar, semMoldura }: { integracao?: Integracao; aoMudar: () => void; semMoldura?: boolean }) {
  const { ocupado, executar } = useAcao();
  const [paineis, setPaineis] = useState<PainelCrm[] | null>(null);
  const [escolhido, setEscolhido] = useState<string>(integracao?.config?.id_painel ?? "");
  const carregar = () => executar(async () => { const r = await api<{ paineis: PainelCrm[] }>("/integracoes/helena/paineis"); setPaineis(r.paineis); });
  const painel = paineis?.find((p) => p.id === escolhido);

  return (
    <MolduraOpcional semMoldura={semMoldura} titulo="CRM da LawChat" acoes={<button className="btn sm" onClick={carregar} disabled={ocupado}><RefreshCw />Ler painéis</button>}>
      <div className="form">
        <p className="sec" style={{ margin: 0 }}>Escolha o painel onde os leads da IA aparecem. As colunas com o nome das etapas do atendimento são ligadas sozinhas; para outro nome, peça à equipe LawChat.</p>
        {integracao?.config?.titulo_painel && !paineis && <div><span className="lbl">Painel em uso: </span>{integracao.config.titulo_painel}</div>}
        {paineis && (
          <label className="field"><span className="lbl">Painel</span>
            <select value={escolhido} onChange={(e) => setEscolhido(e.target.value)}>
              <option value="">Escolher…</option>
              {paineis.map((p) => <option key={p.id} value={p.id}>{p.titulo}</option>)}
            </select>
            {painel && <span className="ajuda">Colunas: {painel.etapas.map((e) => e.titulo).join(" → ")}</span>}
          </label>
        )}
        {paineis && <BotaoBrilho size="md" radius={10} style={{ alignSelf: "flex-start" }} disabled={ocupado || !escolhido}
          onClick={() => executar(async () => { await enviar("/integracoes/crm", { id_painel: escolhido, titulo_painel: painel?.titulo }, "PUT"); setPaineis(null); aoMudar(); }, "Painel do CRM salvo.")}><Save />Usar este painel</BotaoBrilho>}
      </div>
    </MolduraOpcional>
  );
}
