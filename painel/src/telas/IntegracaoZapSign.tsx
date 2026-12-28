import { useEffect, useState } from "react";
import { Bot, Bell, Check, Music, Upload, CheckCircle2, ChevronDown, Clapperboard, Copy, FileSignature, KeyRound, Library, Minus, Plus, RefreshCw, Save, Webhook, X } from "lucide-react";
import { MediaLibrary } from "@/components/agent/MediaLibrary";
import { api, enviar } from "../api";
import { Alerta, MolduraOpcional, Situacao, useAcao, useAvisar } from "../componentes/ui";
import "./zapsign.css";

interface Ligacao { variavel: string; campo: string; valor?: string }
interface ModeloContrato { id_modelo: string; nome: string; padrao: boolean; mapeamento: Ligacao[]; obrigatorios?: string[]; casos?: Record<string, unknown>; id_agente?: string | null; id_ativado?: string | null }
interface Integracao { situacao: string; final_segredo: string | null; config: Record<string, any>; erro: string | null }
interface AgenteTela { id: string; nome: string; situacao: string; numero_canal?: string | null; funcoes?: Record<string, boolean> }
interface Leitura { modelos: { id: string; nome: string }[]; variaveis?: string[]; campos: Record<string, string>; mapeamento_padrao: Ligacao[] }

const MENSAGENS: { chave: string; titulo: string; dica: string; link: boolean }[] = [
  { chave: "link", titulo: "Envio do link do contrato", dica: "Quando o contrato fica pronto e vai para o lead.", link: true },
  { chave: "nova_versao", titulo: "Contrato atualizado", dica: "Quando o lead corrige um dado e sai uma nova versão.", link: true },
  { chave: "lembrete", titulo: "Lembrete de assinatura", dica: "Nos horários dos lembretes, para quem ainda não assinou.", link: true },
  { chave: "pos_assinatura", titulo: "Depois que o lead assina", dica: "A confirmação logo depois da assinatura.", link: false },
  { chave: "equipe_envia", titulo: "Quando a ZapSign recusa", dica: "O contrato não saiu e a equipe vai enviar.", link: false },
];
const HORAS_SUGERIDAS = [1, 2, 6, 12, 24, 48, 72];
// Os limites do servidor (PUT /integracoes/zapsign/config): além deles o lembrete era cortado calado ao salvar.
const MAX_HORAS = 240;
const MAX_LEMBRETES = 5;

function horasDe(texto: string): number[] {
  return [...new Set(texto.split(/[,; ]+/).map(Number).filter((n) => n > 0 && n <= MAX_HORAS))].sort((a, b) => a - b);
}
function formatarNumero(n: string): string {
  const d = n.replace(/\D/g, "").replace(/^55(?=\d{10,11}$)/, "");
  return d.length === 11 ? `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}` : d.length === 10 ? `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}` : n;
}
const ehVideo = (url: string) => /\.(mp4|mov|webm)(\?|$)/i.test(url);
/** Nome amigável: o da Biblioteca, senão o fim do link sem o código na frente (ex.: "af04…-boas-vindas.mp3" → "boas-vindas.mp3"). */
function nomeDaMidia(url: string, nome?: string): string {
  if (nome?.trim()) return nome.trim();
  const fim = decodeURIComponent(url.split("?")[0].split("/").pop() || "arquivo");
  return fim.replace(/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}[-_]?/i, "").replace(/^\d{10,}[-_]/, "") || fim;
}
const rotuloHora = (h: number) => (h % 24 === 0 && h >= 24 ? `${h / 24} ${h === 24 ? "dia" : "dias"}` : `${h} h`);

/** Contrato na ZapSign: token no cofre, modelo, ligação das variáveis com os dados do lead e o que acontece depois.
 *  15/12 (dono): tela refeita em blocos numerados (conexão, modelo, assinatura e lembretes, depois da assinatura). */
export function IntegracaoZapSign({ integracao, urlWebhook, aoMudar, semMoldura }: { integracao?: Integracao; urlWebhook: string | null; aoMudar: () => void; semMoldura?: boolean }) {
  const { ocupado, executar } = useAcao();
  const avisar = useAvisar();
  const config = integracao?.config ?? {};
  const [token, setToken] = useState("");
  const [ambiente, setAmbiente] = useState<string>(config.ambiente ?? "producao");
  const [leitura, setLeitura] = useState<Leitura | null>(null);
  // Esta tela cuida do modelo GERAL (padrão do escritório). Os modelos de cada produto são salvos na
  // tela do produto e o servidor os mantém quando esta tela salva (PUT /integracoes/zapsign/config).
  const doProduto = (m: ModeloContrato) => !!(m.id_ativado || m.id_agente);
  const todos: ModeloContrato[] = config.modelos ?? [];
  const gerais = todos.filter((m) => !doProduto(m));
  const deProdutos = todos.filter(doProduto);
  const atual: ModeloContrato | undefined = gerais.find((m) => m.padrao) ?? gerais[0];
  // Sem modelo geral, o padrão que vale (para o agente sem modelo próprio) é o de um produto.
  const padraoDeProduto: ModeloContrato | undefined = gerais.length ? undefined : deProdutos.find((m) => m.padrao);
  const [modelo, setModelo] = useState<ModeloContrato | null>(atual ?? null);
  const [limite, setLimite] = useState<number>(config.limite_versoes ?? 3);
  const [horas, setHoras] = useState<number[]>(horasDe(((config.lembretes?.horas ?? [2, 24, 72]) as number[]).join(",")));
  const [novaHora, setNovaHora] = useState("");
  const [lembretesAtivos, setLembretesAtivos] = useState<boolean>(config.lembretes?.ativo ?? true);
  const [video, setVideo] = useState<string>(config.midia_pos_assinatura?.url ?? "");
  const [nomeMidia, setNomeMidia] = useState<string>(config.midia_pos_assinatura?.nome ?? "");
  const [mensagens, setMensagens] = useState<Record<string, string>>(config.mensagens ?? {});
  const [abertas, setAbertas] = useState(false);
  const [copiado, setCopiado] = useState(false);
  const conectada = integracao?.situacao === "ok";
  const situacao = integracao?.situacao ?? "pendente";
  // Mídia depois da assinatura: escolher da Biblioteca ou usar a gravação "Contrato assinado" do roteiro de gravação.
  const [escolhendo, setEscolhendo] = useState<false | "todos" | "audio" | "video">(false);
  const [doRoteiro, setDoRoteiro] = useState<{ url: string; nome: string } | null>(null);
  // 15/12 (dono): cada agente ativo com o contrato que ele usa (o escritório pode ter vários agentes e produtos).
  const [agentes, setAgentes] = useState<AgenteTela[] | null>(null);
  useEffect(() => {
    api<AgenteTela[]>("/agentes").then((r) => setAgentes((r ?? []).filter((a) => a.situacao !== "arquivado"))).catch(() => setAgentes([]));
  }, []);
  const geral = modelo ?? atual ?? padraoDeProduto ?? null;
  const contratoDo = (a: AgenteTela): { m: ModeloContrato | null; origem: "proprio" | "geral" | "desligado" } => {
    if (a.funcoes && a.funcoes.contrato_zapsign === false) return { m: null, origem: "desligado" };
    const proprio = todos.find((m) => m.id_agente === a.id);
    return proprio ? { m: proprio, origem: "proprio" } : { m: geral, origem: "geral" };
  };
  const comContrato = (agentes ?? []).filter((a) => contratoDo(a).m).length;
  useEffect(() => {
    api<{ gravacao: { url: string; nome: string } | null }>("/roteiro-gravacao/geral/contrato_assinado")
      .then((r) => setDoRoteiro(r.gravacao)).catch(() => setDoRoteiro(null));
  }, []);

  const ler = (id?: string) => executar(async () => {
    const r = await api<Leitura>(`/integracoes/zapsign/modelos${id ? `?id_modelo=${encodeURIComponent(id)}` : ""}`);
    setLeitura(r);
    if (id && r.variaveis) {
      // Liga sozinho as variáveis com o mesmo nome do modelo padrão da LawChat.
      const padrao = new Map(r.mapeamento_padrao.map((m) => [m.variavel.toLowerCase(), m.campo]));
      const antigas = new Map((modelo?.id_modelo === id ? modelo.mapeamento : []).map((m) => [m.variavel, m]));
      setModelo({ id_modelo: id, nome: r.modelos.find((m) => m.id === id)?.nome ?? id, padrao: true,
        mapeamento: r.variaveis.map((v) => antigas.get(v) ?? { variavel: v, campo: padrao.get(v.toLowerCase()) ?? "" }) });
    }
  });
  const mudarLigacao = (i: number, p: Partial<Ligacao>) => modelo && setModelo({ ...modelo, mapeamento: modelo.mapeamento.map((l, j) => (j === i ? { ...l, ...p } : l)) });
  const semLigacao = (modelo?.mapeamento ?? []).filter((l) => !l.campo).length;
  const campos = leitura?.campos ?? {};
  const personalizadas = MENSAGENS.filter((m) => (mensagens[m.chave] ?? "").trim()).length;
  const cheio = horas.length >= MAX_LEMBRETES;
  const addHora = (h: number) => h > 0 && h <= MAX_HORAS && !cheio && setHoras(horasDe([...horas, h].join(",")));

  const salvarToken = () => executar(async () => {
    const r = await enviar<Integracao>("/integracoes/zapsign", { token: token.trim(), ambiente }, "PUT"); setToken(""); aoMudar();
    // O servidor responde 200 com situacao "erro" quando a ZapSign não aceita: não é "salvo e testado".
    if (r?.situacao === "erro") throw new Error(r.erro ?? "A ZapSign recusou o token.");
  }, "Token salvo e testado.");
  // O contrato tem variáveis e nenhuma foi ligada: sairia em branco. O modelo não é salvo, só o resto da tela.
  const nenhumaLigada = !!modelo && modelo.mapeamento.length > 0 && semLigacao === modelo.mapeamento.length;
  const salvar = () => executar(async () => {
    await enviar("/integracoes/zapsign/config", {
      // O modelo desta tela é o padrão do escritório; sem modelo geral, os modelos dos produtos ficam como estão.
      // Variável "(em branco)" fica de fora, como na tela do produto: o servidor só aceita a que tem um campo ligado, e uma
      // em branco recusava a configuração inteira (lembretes e mensagens junto).
      modelos: nenhumaLigada ? undefined : modelo ? [{ ...modelo, mapeamento: modelo.mapeamento.filter((l) => l.campo), padrao: true }] : [], limite_versoes: limite, mensagens,
      lembretes: { ativo: lembretesAtivos, horas },
      midia_pos_assinatura: { url: video.trim() || null, nome: video.trim() ? (nomeMidia || null) : null },
    }, "PUT");
    aoMudar();
    if (nenhumaLigada) avisar("Ligue pelo menos uma variável do contrato a um dado do lead. O modelo não foi salvo; os lembretes e as mensagens foram.", "bad");
    else avisar("Configuração do contrato salva.");
  });

  return (
    <MolduraOpcional semMoldura={semMoldura} titulo={<h3 style={{ display: "flex", gap: 8, alignItems: "center" }}><FileSignature className="i" />ZapSign (contrato) <Situacao valor={situacao} /></h3>}>
      <div className="zs">
        {/* Situação em uma linha */}
        <div className={`zs-status ${conectada ? "ok" : situacao === "erro" ? "erro" : "pendente"}`}>
          <span className="zs-status-ico">{conectada ? <CheckCircle2 /> : <KeyRound />}</span>
          <div className="zs-status-txt">
            <b>{conectada ? "Conectada à ZapSign" : situacao === "erro" ? "A ZapSign recusou a chave" : "Falta conectar a ZapSign"}</b>
            <small>{conectada
              ? `${config.ambiente === "sandbox" ? "Conta de teste" : "Conta real"}${integracao?.final_segredo ? ` · chave terminada em ${integracao.final_segredo}` : ""}`
              : "Cole a chave de acesso da sua conta ZapSign no passo 1."}</small>
          </div>
          {conectada && <div className="zs-status-chips">
            {agentes && agentes.length > 0
              ? <span className={comContrato === agentes.length ? "ok" : "aviso"}><FileSignature />{comContrato} de {agentes.length} {agentes.length === 1 ? "agente" : "agentes"} com contrato</span>
              : <span className={geral ? "ok" : "aviso"}><FileSignature />{geral?.nome ?? "Sem modelo"}</span>}
            <span className={lembretesAtivos && horas.length ? "ok" : ""}><Bell />{lembretesAtivos && horas.length ? `${horas.length} lembrete${horas.length > 1 ? "s" : ""}` : "Sem lembretes"}</span>
          </div>}
        </div>

        {/* 1. Conexão */}
        <section className="zs-bloco">
          <header><span className="zs-num">1</span><div><h4>Conexão</h4><p>Na ZapSign: Configurações › Integrações › API. Copie o token e cole aqui. Fica guardado com segurança; aqui só aparece o final.</p></div></header>
          <div className="zs-token">
            <label className="zs-entrada">
              <KeyRound />
              <input id="token-zapsign" type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && token.trim().length >= 8) void salvarToken(); }}
                placeholder={integracao?.final_segredo ? `Chave salva (termina em ${integracao.final_segredo}). Cole outra para trocar` : "Cole a chave de acesso (token)"}
                aria-label="Chave de acesso da ZapSign" />
            </label>
            <div className="zs-segmento" role="radiogroup" aria-label="Ambiente da ZapSign">
              {([["producao", "Conta real"], ["sandbox", "Conta de teste"]] as const).map(([v, r]) => (
                <button key={v} type="button" role="radio" aria-checked={ambiente === v} className={ambiente === v ? "on" : ""} onClick={() => setAmbiente(v)}>{r}</button>
              ))}
            </div>
            <button className="btn pri" disabled={ocupado || token.trim().length < 8} onClick={() => void salvarToken()}><KeyRound />Salvar chave</button>
          </div>
          {integracao?.erro && <Alerta tipo="bad">{integracao.erro}</Alerta>}

          <div className="zs-webhook">
            <div className="zs-webhook-cab"><Webhook /><b>Aviso de contrato assinado</b>
              <span className="zs-etq">automático</span></div>
            {urlWebhook ? (
              <div className="zs-webhook-url">
                <code title={urlWebhook}>{urlWebhook}</code>
                <button type="button" className={`btn sm${copiado ? " ok" : ""}`} aria-label="Copiar endereço"
                  onClick={() => { void navigator.clipboard?.writeText(urlWebhook); setCopiado(true); setTimeout(() => setCopiado(false), 1600); }}>
                  {copiado ? <><Check />Copiado</> : <><Copy />Copiar</>}</button>
              </div>
            ) : <Alerta tipo="warn">O servidor ainda não tem endereço público.</Alerta>}
            <p>É criado sozinho quando você conclui a ZapSign na ativação do agente. Se precisar fazer à mão, cole na ZapSign em
              Configurações › Webhooks, evento "documento assinado". Mesmo sem ele, o sistema confere quando o lead diz que assinou e nos lembretes.</p>
          </div>
        </section>

        {conectada && <>
          {/* 2. Modelo */}
          <section className="zs-bloco">
            <header><span className="zs-num">2</span><div><h4>Contrato de cada agente</h4><p>Qual contrato cada agente manda para os leads dele. O modelo do produto é escolhido na tela do produto; quem não tem usa o padrão do escritório, logo abaixo.</p></div></header>
            {agentes && agentes.length > 0 && (
              <div className="zs-agentes">
                {agentes.map((a) => {
                  const { m, origem } = contratoDo(a);
                  return (
                    <div key={a.id} className={`zs-agente${m ? "" : " falta"}`}>
                      <span className="zs-agente-ico"><Bot /></span>
                      <div className="zs-agente-txt"><b>{a.nome}</b>
                        <small>{a.numero_canal ? formatarNumero(a.numero_canal) : "Sem número"}{a.situacao !== "ativo" ? ` · ${a.situacao}` : ""}</small></div>
                      <span className="zs-seta">→</span>
                      <div className="zs-agente-contrato">
                        {m ? <><b title={m.nome}>{m.casos ? `${Object.keys(m.casos).length} contratos, um para cada caso` : m.nome}</b><span className={`zs-etq${origem === "proprio" ? " ok" : ""}`}>{origem === "proprio" ? "do produto" : "padrão do escritório"}</span></>
                          : origem === "desligado" ? <><b className="cinza">Contrato desligado</b><span className="zs-etq">a equipe envia</span></>
                          : <><b className="cinza">Nenhum modelo</b><span className="zs-etq aviso">escolha abaixo</span></>}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
            <div className="zs-sub">Modelo padrão do escritório</div>
            <div className="zs-modelo">
              <span className="zs-modelo-ico"><FileSignature /></span>
              <div className="zs-modelo-txt">
                {leitura ? (
                  <select className="inp" aria-label="Modelo de contrato" value={modelo?.id_modelo ?? ""} onChange={(e) => e.target.value && ler(e.target.value)}>
                    <option value="">Escolha o modelo…</option>
                    {leitura.modelos.map((m) => <option key={m.id} value={m.id}>{m.nome}</option>)}
                  </select>
                ) : <b>{modelo?.nome ?? (padraoDeProduto ? padraoDeProduto.nome : "Nenhum modelo escolhido")}</b>}
                <small>{modelo ? `${modelo.mapeamento.length} campos ligados aos dados do lead`
                  : padraoDeProduto ? "Escolhido na tela de um produto e usado hoje como padrão" : "Leia os modelos da sua conta e escolha um"}</small>
              </div>
              <button className="btn" disabled={ocupado} onClick={() => ler(modelo?.id_modelo)}><RefreshCw />{leitura ? "Ler de novo" : "Ler modelos da ZapSign"}</button>
            </div>
            {deProdutos.length > 0 && !agentes?.length && (
              <div className="zs-nota">
                <b>{deProdutos.length === 1 ? "1 produto tem modelo próprio" : `${deProdutos.length} produtos têm modelo próprio`}</b>, escolhido na tela do produto: salvar aqui não muda {deProdutos.length === 1 ? "esse" : "esses"}.
                {padraoDeProduto && <> Ainda não há modelo geral; escolher um aqui o torna o padrão do escritório.</>}
              </div>
            )}

            {modelo && (
              <div className="zs-campos">
                <div className="zs-campos-cab"><b>De onde vem cada dado</b>
                  {semLigacao > 0 ? <span className="zs-etq aviso">{semLigacao} em branco</span> : <span className="zs-etq ok">todos ligados</span>}
                  {!leitura && <small>Para editar, use "Ler modelos da ZapSign".</small>}</div>
                <div className="zs-campos-lista">
                  {modelo.mapeamento.map((l, i) => (
                    <div key={l.variavel + i} className={`zs-campo${l.campo ? "" : " sem"}`}>
                      <code>{l.variavel}</code>
                      <span className="zs-seta">→</span>
                      {leitura ? <div className="zs-campo-valor">
                        <select className="inp" aria-label={`Campo para ${l.variavel}`} value={l.campo} onChange={(e) => mudarLigacao(i, { campo: e.target.value })}>
                          <option value="">(em branco)</option>
                          {Object.entries(campos).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                        </select>
                        {l.campo === "@fixo" && <input className="inp" aria-label="Texto fixo" placeholder="Texto fixo" value={l.valor ?? ""} onChange={(e) => mudarLigacao(i, { valor: e.target.value })} />}
                      </div> : <span className="zs-campo-txt">{l.campo === "@fixo" ? `"${l.valor ?? ""}"` : (campos[l.campo] ?? (l.campo || "(em branco)"))}</span>}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>

          {/* 3. Assinatura e lembretes */}
          <section className="zs-bloco">
            <header><span className="zs-num">3</span><div><h4>Assinatura e lembretes</h4><p>Quantas vezes o contrato pode ser refeito e quando lembrar quem ainda não assinou.</p></div></header>
            <div className="zs-duas">
              <div className="zs-cartao">
                <b>Versões por lead</b>
                <div className="zs-passo" role="group" aria-label="Máximo de versões por lead">
                  <button type="button" aria-label="Menos" disabled={limite <= 1} onClick={() => setLimite(Math.max(1, limite - 1))}><Minus /></button>
                  <span>{limite}</span>
                  <button type="button" aria-label="Mais" disabled={limite >= 10} onClick={() => setLimite(Math.min(10, limite + 1))}><Plus /></button>
                </div>
                <small>Depois disso, qualquer alteração no contrato fica com a equipe.</small>
              </div>
              <div className={`zs-cartao${lembretesAtivos ? "" : " off"}`}>
                <div className="zs-cartao-cab"><b>Lembretes de assinatura</b>
                  <button type="button" role="switch" aria-checked={lembretesAtivos} aria-label="Lembrar quem não assinou"
                    className={`zs-chave${lembretesAtivos ? " on" : ""}`} onClick={() => setLembretesAtivos(!lembretesAtivos)}><span /></button></div>
                <div className="zs-horas">
                  {horas.map((h) => (
                    <span key={h} className="zs-hora">{rotuloHora(h)}
                      <button type="button" aria-label={`Tirar ${rotuloHora(h)}`} disabled={!lembretesAtivos} onClick={() => setHoras(horas.filter((x) => x !== h))}><X /></button></span>
                  ))}
                  {lembretesAtivos && !cheio && <span className="zs-hora-nova">
                    <input inputMode="numeric" aria-label="Novo lembrete em horas" placeholder="+ horas" value={novaHora}
                      onChange={(e) => setNovaHora(e.target.value.replace(/\D/g, "").slice(0, 3))}
                      onKeyDown={(e) => { if (e.key === "Enter") { addHora(Number(novaHora)); setNovaHora(""); } }}
                      onBlur={() => { if (novaHora) { addHora(Number(novaHora)); setNovaHora(""); } }} />
                  </span>}
                </div>
                {lembretesAtivos && !cheio && <div className="zs-sugestoes">
                  {HORAS_SUGERIDAS.filter((h) => !horas.includes(h)).map((h) => (
                    <button key={h} type="button" onClick={() => addHora(h)}>+ {rotuloHora(h)}</button>
                  ))}
                </div>}
                <small>{lembretesAtivos ? `Contadas a partir do envio do link. Até ${MAX_LEMBRETES} lembretes, de 1 h a ${MAX_HORAS / 24} dias.` : "Desligado: ninguém recebe lembrete."}</small>
              </div>
            </div>
          </section>

          {/* 4. Depois que assina */}
          <section className="zs-bloco">
            <header><span className="zs-num">4</span><div><h4>Depois que o lead assina</h4><p>Áudio ou vídeo que vai logo após a assinatura, antes da mensagem de confirmação (opcional).</p></div></header>
            {/* 15/12 (dono): escolher ou enviar o arquivo, sem mostrar o link; com o arquivo escolhido, ouve/vê aqui. */}
            {video.trim() ? (
              <div className="zs-arquivo">
                <span className="zs-arquivo-ico">{ehVideo(video) ? <Clapperboard /> : <Music />}</span>
                <div className="zs-arquivo-txt">
                  <b title={nomeDaMidia(video, nomeMidia)}>{nomeDaMidia(video, nomeMidia)}</b>
                  <small>{ehVideo(video) ? "Vídeo" : "Áudio"}{doRoteiro && video.trim() === doRoteiro.url ? " · gravação do roteiro" : ""}</small>
                  {ehVideo(video)
                    ? <video src={video} controls preload="metadata" className="zs-arquivo-video" />
                    : <audio src={video} controls preload="none" className="zs-arquivo-audio" />}
                </div>
                <div className="zs-arquivo-acoes">
                  <button type="button" className="btn sm" onClick={() => setEscolhendo("todos")}><RefreshCw />Trocar</button>
                  <button type="button" className="btn sm ghost" onClick={() => { setVideo(""); setNomeMidia(""); }}><X />Tirar</button>
                </div>
              </div>
            ) : (
              <div className="zs-vazio-midia">
                <button type="button" className="zs-opcao" onClick={() => setEscolhendo("todos")}><Library /><b>Escolher da Biblioteca</b><small>Áudios e vídeos que você já subiu</small></button>
                <button type="button" className="zs-opcao" onClick={() => setEscolhendo("audio")}><Upload /><b>Enviar áudio</b><small>MP3, OGG ou M4A do seu computador</small></button>
                <button type="button" className="zs-opcao" onClick={() => setEscolhendo("video")}><Upload /><b>Enviar vídeo</b><small>MP4 do seu computador</small></button>
              </div>
            )}
            {doRoteiro && video.trim() !== doRoteiro.url && (
              <button type="button" className="zs-sugestao-midia" onClick={() => { setVideo(doRoteiro.url); setNomeMidia(doRoteiro.nome); }}>
                <Clapperboard /><span>Usar a gravação do roteiro <b>{doRoteiro.nome}</b></span></button>
            )}
            <small className="zs-ajuda">Sem arquivo escolhido, a gravação "Contrato assinado" do roteiro de gravação entra sozinha. Lembre de salvar no fim da tela.</small>
            <MediaLibrary open={!!escolhendo} uploadOnly={escolhendo === "audio" || escolhendo === "video" ? escolhendo : undefined}
              onOpenChange={(v) => { if (!v) setEscolhendo(false); }} onInsert={(tk) => {
              const url = tk.match(/\]\(([^)]+)\)/)?.[1] ?? (/^https?:\/\//.test(tk.trim()) ? tk.trim() : "");
              const nome = tk.match(/\[(?:[a-z]+:)?([^\]]+)\]/)?.[1] ?? "";
              if (url) { setVideo(url); setNomeMidia(nome); }
              setEscolhendo(false);
            }} />
          </section>

          {/* 5. Mensagens */}
          <section className={`zs-bloco zs-dobra${abertas ? " aberta" : ""}`}>
            <button type="button" className="zs-dobra-cab" aria-expanded={abertas} onClick={() => setAbertas(!abertas)}>
              <span className="zs-num">5</span>
              <div><h4>Mensagens ao lead</h4><p>{personalizadas ? `${personalizadas} de ${MENSAGENS.length} personalizadas; as outras usam o texto padrão.` : "Todas usam o texto padrão. Abra para personalizar."}</p></div>
              <ChevronDown className="zs-dobra-seta" />
            </button>
            {abertas && <div className="zs-mensagens">
              {MENSAGENS.map((m) => (
                <label key={m.chave} className="zs-msg">
                  <span className="zs-msg-cab"><b>{m.titulo}</b>{(mensagens[m.chave] ?? "").trim() ? <span className="zs-etq ok">personalizada</span> : <span className="zs-etq">padrão</span>}</span>
                  <small>{m.dica}{m.link && <> Escreva <code>{"{link}"}</code> onde o link deve aparecer.</>}</small>
                  <textarea rows={m.chave === "pos_assinatura" ? 4 : 3} value={mensagens[m.chave] ?? ""} placeholder="Vazio = texto padrão da LawChat"
                    onChange={(e) => setMensagens({ ...mensagens, [m.chave]: e.target.value })} />
                </label>
              ))}
            </div>}
          </section>

          <div className="zs-salvar">
            <p>Depois, abra o agente (Apps › Agentes Inteligentes › Editar), passo 4 Integrações, e clique em Conectar na ZapSign. A IA pede os dados, confirma com o lead, e o sistema gera, manda o link, lembra e confere a assinatura.</p>
            <button className="btn pri" disabled={ocupado} onClick={() => void salvar()}><Save />Salvar configuração</button>
          </div>
        </>}
      </div>
    </MolduraOpcional>
  );
}
