// Roteiro de gravação de um produto: orientações, materiais principais (vídeos + áudios) e quebra de objeção, com
// progresso e cada parte num cartão que abre. Tela Roteiros e card da ativação do produto usam este mesmo componente.
import { useEffect, useMemo, useRef, useState, type MutableRefObject } from "react";
import { ArrowLeft, ArrowRight, Check, ChevronDown, Lock, Mic, Video } from "lucide-react";
import { useCarregar, useConfirmar } from "@/componentes/ui";
import { GravadorParte } from "./GravadorParte";
import { EscolhaModo, VozesProntas, type ModoRoteiro } from "./VozesProntas";
import { parteResolvida, type ParteRoteiro, type RoteiroDoProduto, type VozesDoProduto } from "./tipos";
import "./roteiro.css";

type Passo = "orientacoes" | "principais" | "objecoes";

/** Já tem o que mandar: gravação ou, sem ela, o áudio da voz pronta escolhida (pela_voz). */
const coberta = (p: ParteRoteiro) => !!p.gravacao || !!p.pela_voz;

function BotaoAtivar({ rotulo, aoClicar }: { rotulo: string; aoClicar: () => void }) {
  return (
    <div style={{ marginTop: 10 }}>
      <button type="button" className="rg-btn rg-btn--pri" onClick={aoClicar}>{rotulo}<ArrowRight size={15} /></button>
    </div>
  );
}

function CartaoParte({ parte, numero, aberto, aoAbrir, aoMudar, aoOcupar, liberado }: {
  parte: ParteRoteiro; numero: number; aberto: boolean; aoAbrir: () => void; aoMudar: (p: ParteRoteiro) => void;
  aoOcupar: (ocupado: boolean) => void; liberado: boolean;
}) {
  const feito = coberta(parte);
  const Icone = parte.tipo === "video" ? Video : Mic;
  return (
    <div className={`rg-cartao ${feito ? "feito" : ""} ${aberto ? "aberto" : ""}`}>
      <button type="button" className="rg-cartao-topo" onClick={aoAbrir} aria-expanded={aberto}>
        <span className={`rg-ico ${parte.tipo}`}><Icone size={16} /></span>
        <span className="rg-cartao-tit">
          <small>{parte.tipo === "video" ? "Vídeo" : "Áudio"} {String(numero).padStart(2, "0")}{parte.chave_geral ? " · geral" : ""}</small>
          <b>{parte.titulo}</b>
          {(parte.gravacao?.origem === "pronta" || parte.pela_voz) && !parte.em_texto && <span className="vp-selo-parte">Voz pronta</span>}
          {/* em_texto vale mais que a gravação pronta (parte geral pulada: a gravação fica para os outros produtos) */}
          {parte.em_texto && <span className="vp-selo-parte">Vai em texto</span>}
        </span>
        <span className={`rg-check ${feito ? "on" : ""}`} aria-label={feito ? "Enviado" : "Falta enviar"}>{feito && <Check size={14} strokeWidth={3} />}</span>
        <ChevronDown size={16} className="rg-seta" />
      </button>
      {aberto && <GravadorParte parte={parte} aoMudar={aoMudar} aoOcupar={aoOcupar} liberado={liberado} />}
    </div>
  );
}

/** Só a voz do escritório: a parte com a gravação da voz pronta (ou coberta pela voz) aparece como "a gravar". É o
 *  "Gravar com a minha voz" do popup dos áudios, que nunca mistura a voz da IA com a do escritório. */
function soAPropria(p: ParteRoteiro): ParteRoteiro {
  const propria = p.gravacao && (p.gravacao.origem ?? "propria") === "propria" ? p.gravacao : null;
  return { ...p, gravacao: propria, pela_voz: false, audio_pela_voz: null, em_texto: false, vai_por: propria ? "propria" : null };
}

export function RoteiroGravacao({ idProduto, aoGravou, compacto = false, soPropria = false, aoVoltar, sair, reler = 0, aoAtivar, rotuloAtivar = "Ativar o agente agora" }: {
  idProduto: string;
  /** Mostra e conta só as gravações do escritório (popup "Gravar com a minha voz"). */
  soPropria?: boolean;
  /** Avisado a cada envio/exclusão. (O marcador do prompt não muda: o motor manda a gravação de hoje.) */
  aoGravou?: (parte: ParteRoteiro) => void;
  compacto?: boolean;
  aoVoltar?: () => void;
  /** Preenchido aqui: quem está fora (ex.: "Voltar para a ativação") chama antes de sair, e só sai se confirmar o descarte. */
  sair?: MutableRefObject<((ir: () => void) => void) | null>;
  /** Muda quando chega gravação por fora (celular): relê as partes sem desmontar, para não perder a prévia não enviada. */
  reler?: number;
  /** Próximo passo quando os obrigatórios estão prontos (botão junto do "você já pode ativar"). Recebe o slug do produto. */
  aoAtivar?: (slug: string) => void;
  rotuloAtivar?: string;
}) {
  const { dados, erro, recarregar } = useCarregar<RoteiroDoProduto>(`/roteiro-gravacao/${idProduto}`, [idProduto], { guardar: false });
  // Vozes prontas (só na tela cheia; na ativação o roteiro é compacto). Sem vozes ou com erro, fica só o "gravar".
  const vozes = useCarregar<VozesDoProduto>(compacto ? null : `/roteiro-gravacao/${idProduto}/vozes`, [idProduto], { guardar: false });
  const temVozes = !!vozes.dados?.vozes.length;
  const [modo, setModo] = useState<ModoRoteiro | null>(null);
  const reabrir = useRef(false);                                          // depois de usar uma voz: abrir a 1ª parte que ainda falta
  const [confirmar, modalConfirmar] = useConfirmar();
  const [partes, setPartes] = useState<ParteRoteiro[]>([]);
  const [passo, setPasso] = useState<Passo>(compacto ? "principais" : "orientacoes");
  const [aberta, setAberta] = useState<string | null>(null);
  // Parte com gravação em andamento ou prévia ainda não enviada: fechar/trocar o cartão descartaria sem aviso.
  const [ocupada, setOcupada] = useState<string | null>(null);
  useEffect(() => { if (dados) setPartes(soPropria ? dados.partes.map(soAPropria) : dados.partes); }, [dados, soPropria]);
  useEffect(() => {
    if (!reler) return;
    reabrir.current = true;
    void recarregar();
  }, [reler]); // eslint-disable-line react-hooks/exhaustive-deps
  // Primeira abertura: começa na voz pronta se ainda não gravou nada e há vozes; senão, no gravar.
  useEffect(() => {
    if (modo || compacto || !dados || (!vozes.dados && !vozes.erro)) return;
    setModo(vozes.dados?.vozes.length && !dados.partes.some((p) => p.gravacao) ? "pronta" : "gravar");
  }, [modo, compacto, dados, vozes.dados, vozes.erro]);

  /** Faz `ir` direto ou, se há gravação não enviada, só depois de confirmar o descarte. */
  const seguir = async (ir: () => void) => {
    if (ocupada && !(await confirmar({ titulo: "Descartar a gravação?", texto: "Descartar a gravação que ainda não foi enviada?", confirmar: "Descartar", perigo: true }))) return;
    setOcupada(null);
    ir();
  };
  useEffect(() => {
    if (!sair) return;
    sair.current = (ir) => { void seguir(ir); };
    return () => { sair.current = null; };
  });
  const irPasso = (novo: Passo) => { if (novo !== passo) void seguir(() => setPasso(novo)); };
  const escolherModo = (novo: ModoRoteiro) => { if (novo !== modo) void seguir(() => setModo(novo)); };
  // Usou uma voz: recarrega o roteiro (as partes chegam preenchidas) e volta para a lista de partes.
  const usouVoz = async () => {
    setModo("gravar");
    setPasso("principais");
    void vozes.recarregar();
    reabrir.current = true;                                               // as partes só mudam quando o roteiro novo chega
    await recarregar();
  };
  const voltar = aoVoltar && (() => { void seguir(aoVoltar); });

  const principais = useMemo(() => partes.filter((p) => p.secao !== "objecoes"), [partes]);
  const objecoes = useMemo(() => partes.filter((p) => p.secao === "objecoes"), [partes]);
  const lista = passo === "objecoes" ? objecoes : principais;
  // Abre a primeira parte que ainda falta ao trocar de passo.
  useEffect(() => {
    if (passo === "orientacoes") return;
    setAberta((lista.find((p) => !coberta(p)) ?? lista[0])?.id ?? null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [passo, partes.length]);
  useEffect(() => {
    if (!reabrir.current || passo === "orientacoes") return;
    reabrir.current = false;
    if (ocupada) return;                                                  // trocar de cartão descartaria a gravação
    setAberta((lista.find((p) => !coberta(p)) ?? lista[0])?.id ?? null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [partes]);

  // Espera também as vozes para não abrir no "gravar" e pular para a voz pronta logo depois.
  const esperandoVozes = !compacto && !modo;
  if (!dados || esperandoVozes) return <div className="rg-carregando">{erro ? `Não deu para abrir o roteiro: ${erro}` : "Abrindo o roteiro…"}</div>;

  const gravadas = partes.filter(coberta).length;
  const total = partes.length;
  // Obrigatórios = vídeos + áudios principais: concluem o roteiro e liberam a ativação. Quebra de objeção é opcional e
  // fica "em aberto" para gravar depois (até lá o agente responde essas objeções em texto).
  const obrigatorias = principais.length;
  // Parte que o escritório quis em texto (voz pronta com "Honorários vão em texto") ou que vai com a voz escolhida não falta.
  const obrigGravadas = principais.filter(parteResolvida).length;
  const concluido = obrigatorias > 0 && obrigGravadas === obrigatorias;
  const objGravadas = objecoes.filter(coberta).length;
  const passos: { id: Passo; rotulo: string }[] = [
    ...(compacto ? [] : [{ id: "orientacoes" as Passo, rotulo: "Orientações" }]),
    { id: "principais", rotulo: "Materiais principais" },
    ...(objecoes.length ? [{ id: "objecoes" as Passo, rotulo: "Quebra de objeção (opcional)" }] : []),
  ];
  const indice = passos.findIndex((p) => p.id === passo);
  const mudar = (recebida: ParteRoteiro) => {
    const semGravacao = recebida.gravacao ? recebida : { ...recebida, vai_por: recebida.vai_por === "propria" ? null : recebida.vai_por };
    const nova = soPropria ? soAPropria(semGravacao) : semGravacao;
    setPartes((v) => v.map((p) => (p.id === nova.id ? nova
      // parte geral: a mesma gravação vale para as outras partes com a mesma chave
      : nova.chave_geral && p.chave_geral === nova.chave_geral
        ? { ...p, gravacao: nova.gravacao && { ...nova.gravacao, reaproveitada: true }, vai_por: nova.vai_por } : p)));
    aoGravou?.(nova);
    // Tirou a gravação: a voz escolhida para o produto pode seguir cobrindo a parte (só o servidor sabe): relê o roteiro.
    if (!nova.gravacao) void recarregar();
    if (nova.gravacao) {
      const proxima = lista.find((p) => p.id !== nova.id && !coberta(p));
      if (proxima) setAberta(proxima.id);
    }
  };
  const feitas = (l: ParteRoteiro[]) => l.filter(coberta).length;
  const contar = (l: ParteRoteiro[], tipo: "audio" | "video") => l.filter((p) => p.tipo === tipo).length;
  const escolha = !compacto && temVozes;
  const verVozes = escolha && modo === "pronta";
  // Partes que já têm gravação do próprio escritório (não da voz pronta): o aceite oferece trocar também essas.
  const minhas = partes.filter((p) => p.gravacao && p.gravacao.origem !== "pronta").length;

  return (
    <div className={`rg ${compacto ? "rg--compacto" : ""}`}>
      {!compacto && (
        <div className="rg-topo">
          {voltar && <button type="button" className="rg-voltar" onClick={voltar}><ArrowLeft size={15} />Roteiros</button>}
          <h2>Seu roteiro de gravação</h2>
          <p>{dados.produto.nome}</p>
          {!verVozes && <div className="rg-passos">
            {passos.map((p, i) => (
              <button key={p.id} type="button" className={i <= indice ? "on" : ""} onClick={() => irPasso(p.id)}>
                <i /><span>{i + 1}. {p.rotulo}</span>
              </button>
            ))}
          </div>}
        </div>
      )}

      {!dados.liberado && (
        <div className="rg-bloqueado"><Lock size={16} /><span>{dados.motivo ?? "O seu plano não inclui o roteiro de gravação."}</span></div>
      )}

      {escolha && <EscolhaModo modo={modo ?? "gravar"} aoEscolher={escolherModo} />}

      <div className="rg-progresso">
        <div><span>Materiais obrigatórios</span><b className={concluido ? "ok" : ""}>{obrigGravadas} de {obrigatorias} enviados</b></div>
        <div className="rg-barra"><i style={{ width: `${obrigatorias ? (obrigGravadas / obrigatorias) * 100 : 0}%` }} /></div>
        {objecoes.length > 0 && <div className="rg-progresso-extra"><span>Quebra de objeção (opcional)</span><span>{objGravadas} de {objecoes.length}</span></div>}
      </div>
      {verVozes && vozes.dados ? (
        <VozesProntas idProduto={idProduto} dados={vozes.dados} minhasGravacoes={minhas} liberado={dados.liberado} motivo={dados.motivo}
          aoUsar={() => { void usouVoz(); }} />
      ) : <>
      {gravadas === total && total > 0
        ? <div className="rg-fim">🎉 Tudo enviado! As gravações já estão na Biblioteca e o agente manda cada uma no lugar certo.
            {aoAtivar && <BotaoAtivar rotulo={rotuloAtivar} aoClicar={() => { void seguir(() => aoAtivar(dados.produto.slug)); }} />}</div>
        : concluido && <div className="rg-fim">✅ Materiais obrigatórios completos: você já pode ativar o agente. Os áudios de objeção não são
            obrigatórios, mas deixam a IA mais convincente: grave quando puder (até lá, ela responde essas objeções em texto).
            {aoAtivar && <BotaoAtivar rotulo={rotuloAtivar} aoClicar={() => { void seguir(() => aoAtivar(dados.produto.slug)); }} />}</div>}

      {compacto && passos.length > 1 && (
        <div className="rg-abas">
          {passos.map((p) => {
            const l = p.id === "objecoes" ? objecoes : principais;
            return <button key={p.id} type="button" className={passo === p.id ? "on" : ""} onClick={() => irPasso(p.id)}>{p.rotulo} <small>{feitas(l)}/{l.length}</small></button>;
          })}
        </div>
      )}

      {passo === "orientacoes" ? (
        <div className="rg-orient">
          <h3>Materiais personalizados para sua IA</h3>
          <p>Grave os áudios e vídeos:</p>
          <div className="rg-dicas"><span>🔇 Num lugar silencioso, sem ruído ao fundo.</span><span>🗣️ Falando de forma natural, como com um cliente.</span></div>
          <div className="rg-contas">
            <div><span className="rg-ico video"><Video size={16} /></span><b>{contar(partes, "video")}</b><small>vídeos</small></div>
            <div><span className="rg-ico audio"><Mic size={16} /></span><b>{contar(principais, "audio")}</b><small>áudios principais</small></div>
            {objecoes.length > 0 && <div><span className="rg-ico audio"><Mic size={16} /></span><b>{objecoes.length}</b><small>áudios de objeção</small></div>}
          </div>
          <ul className="rg-lista-dicas">
            <li>Abra cada item, ouça ou assista ao exemplo e grave ali mesmo, ou envie um arquivo pronto.</li>
            <li>Cada material enviado ganha um ✓ verde ao lado do título.</li>
            <li>Pode parar e voltar depois: o que já foi enviado fica salvo.</li>
            <li>O agente manda cada gravação no lugar certo do atendimento assim que você envia: não precisa mexer no prompt.</li>
          </ul>
          {dados.produto.roteiro_orientacoes && <div className="rg-orient-texto">{dados.produto.roteiro_orientacoes}</div>}
        </div>
      ) : (
        <div className="rg-secao">
          {!compacto && (
            <div className="rg-secao-topo">
              <h3>{passo === "objecoes" ? "Quebra de objeção" : "Materiais principais"}</h3>
              <span>{feitas(lista)} de {lista.length}</span>
            </div>
          )}
          {passo === "objecoes" && (
            <div className="rg-dica-opcional">
              <b>Estes áudios não são obrigatórios, mas fazem diferença.</b>
              <span>Quando o lead hesita ("está caro", "tenho medo de golpe", "preciso pensar"), ouvir a sua voz passa muito mais
                confiança do que um texto. Para a IA ter um desempenho melhor e fechar mais contratos, vale gravar.</span>
              <span>Dá para ativar o agente sem eles e gravar depois: enquanto não houver áudio, o agente responde a objeção em texto.</span>
            </div>
          )}
          <div className="rg-cartoes">
            {lista.map((p) => (
              <CartaoParte key={p.id} parte={p} numero={partes.indexOf(p) + 1} aberto={aberta === p.id} liberado={dados.liberado}
                aoAbrir={() => { void seguir(() => setAberta((a) => (a === p.id ? null : p.id))); }} aoMudar={mudar}
                aoOcupar={(o) => setOcupada((atual) => (o ? p.id : atual === p.id ? null : atual))} />
            ))}
          </div>
        </div>
      )}

      {!compacto && (
        <div className="rg-rodape">
          {indice > 0 ? <button type="button" className="rg-btn" onClick={() => irPasso(passos[indice - 1].id)}><ArrowLeft size={15} />Voltar</button> : <span />}
          <div className="rg-botoes">
            {/* Obrigatórios prontos: já dá para concluir; as objeções ficam em aberto para depois. */}
            {voltar && concluido && passo === "principais" && objecoes.length > 0 && objGravadas < objecoes.length &&
              <button type="button" className="rg-btn" onClick={voltar}><Check size={15} />Concluir (objeções depois)</button>}
            {indice < passos.length - 1
              ? <button type="button" className="rg-btn rg-btn--pri" onClick={() => irPasso(passos[indice + 1].id)}>
                  {passo === "orientacoes" ? "Começar a gravar" : passo === "principais" && concluido ? "Gravar as objeções" : "Próximo"}<ArrowRight size={15} /></button>
              : voltar && <button type="button" className="rg-btn rg-btn--pri" onClick={voltar}><Check size={15} />{concluido ? "Concluído" : "Salvar e sair"}</button>}
          </div>
        </div>
      )}
      </>}
      {modalConfirmar}
    </div>
  );
}
