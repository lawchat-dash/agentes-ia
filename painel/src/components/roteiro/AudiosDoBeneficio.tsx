// Áudios do agente de um benefício, num lugar só (decisão do dono, 29/11): a pessoa escolhe aqui, na ativação, no card
// do agente ou no atalho "Roteiros de gravação", e nunca precisa passar pela Biblioteca nem confirmar áudio por áudio.
// Dois caminhos, sem misturar voz:
//   - "Áudios prontos (IA)": ouve TODOS os áudios do benefício na voz, escolhe a voz e usa. O agente manda só os
//     áudios dessa voz (parte que a voz não tem vai em texto).
//   - "Gravar com a minha voz": grava parte por parte aqui mesmo. O agente manda só o que o escritório gravou (o que
//     falta vai em texto; nenhum áudio da IA entra).
// Servidor: GET /roteiro-gravacao/{id}/vozes e /roteiro-gravacao/{id}; POST .../vozes/{voz}/usar; PUT .../escolha.
import { useEffect, useMemo, useRef, useState, type MutableRefObject } from "react";
import { ArrowLeft, ArrowRight, Check, Headphones, Info, Mic, Pause, Play, RefreshCw, Sparkles, Users } from "lucide-react";
import { toast } from "sonner";
import { api, enviar } from "@/api";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { RoteiroGravacao } from "./RoteiroGravacao";
import { BotaoGravarPeloCelular } from "./GravarPeloCelular";
import { iniciais, nomeCurto } from "./VozesProntas";
import { NOME_SECAO, falaDoAviso, parteComMidia, type EscolhaDoProduto, type ParteRoteiro, type ResultadoEscolha,
  type ResultadoUsarVoz, type RoteiroDoProduto, type VozPronta, type VozesDoProduto } from "./tipos";
import "./roteiro.css";
import "./vozesProntas.css";
import "./audiosDoBeneficio.css";

export type AbaAudios = "pronta" | "gravar";

/** "Auxílio Acidente · v2 (novo)" -> "Auxílio Acidente". */
const nomeDoBeneficio = (nome: string) => nome.replace(/\s*·\s*v\d.*$/i, "").replace(/\s*\(novo\)\s*$/i, "").trim() || nome;
const plural = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;

/** A escolha que vale hoje: a guardada no servidor; sem ela (servidor antigo), a voz em uso vira "pronta". */
export function escolhaDeHoje(vozes: VozesDoProduto | null | undefined): EscolhaDoProduto | null {
  if (vozes?.escolhida) return vozes.escolhida;
  // 13/12: o servidor manda "escolhida" (mesmo null) = vale só a escolha DESTE produto. A voz em uso em outro produto
  // não conta: senão a caixa dava "escolhido" e o Continuar da ativação pedia a escolha (pedido em análise, LawChat).
  if (vozes && "escolhida" in vozes) return null;
  const emUso = vozes?.vozes.find((v) => v.em_uso);
  return emUso ? { modo: "pronta", id_voz: emUso.id, partes_em_texto: [] } : null;
}

/** Um player de cada vez dentro do elemento: dar play num pausa os outros. */
function useUmPlayerSo(ref: React.RefObject<HTMLElement | null>, ligado: boolean) {
  useEffect(() => {
    const el = ref.current;
    if (!el || !ligado) return;
    const tocar = (e: Event) => {
      el.querySelectorAll<HTMLMediaElement>("audio, video").forEach((m) => { if (m !== e.target && !m.paused) m.pause(); });
    };
    el.addEventListener("play", tocar, true);
    return () => el.removeEventListener("play", tocar, true);
  });
}

/** Áudio: o balão de áudio do WhatsApp (como o lead recebe). Vídeo: em pé, num quadro de celular, sem tomar a tela. */
function Player({ url, tipo }: { url: string; tipo: string }) {
  return tipo === "video"
    ? <div className="ab-video"><video src={url} controls preload="metadata" playsInline /></div>
    : <div className="ab-audio"><BolhaDeAudio url={url} /></div>;
}

/** Preenchido pelo roteiro aberto: sai (`ir`) na hora ou, com gravação ainda não enviada, só se a pessoa confirmar. */
export type SairDoRoteiro = MutableRefObject<((ir: () => void) => void) | null>;
export const sairCom = (sair: SairDoRoteiro, ir: () => void) => { if (sair.current) sair.current(ir); else ir(); };

interface PropsAudios {
  idProduto: string;
  /** Nome do benefício (sem ele, o do roteiro). */
  nome?: string;
  aberto: boolean;
  aoFechar: () => void;
  /** Aba que abre (sem ela: a da escolha de hoje, ou os áudios prontos). */
  aba?: AbaAudios;
  /** Depois de guardar uma escolha (usar a voz ou a minha voz): quem abriu atualiza a tela dele. */
  aoAplicar?: (escolhida: EscolhaDoProduto, resultado?: ResultadoUsarVoz) => void;
}

export function AudiosDoBeneficio(props: PropsAudios) {
  const [enviando, setEnviando] = useState(false);
  const sair: SairDoRoteiro = useRef(null);
  return (
    <Dialog open={props.aberto} onOpenChange={(a) => { if (!a && !enviando) sairCom(sair, props.aoFechar); }}>
      <DialogContent className="ab-dialogo vp-dialogo max-w-3xl w-[calc(100vw-2rem)] p-0 gap-0 overflow-hidden rounded-2xl">
        <MioloAudios {...props} sair={sair} enviando={enviando} setEnviando={setEnviando} />
      </DialogContent>
    </Dialog>
  );
}

/** O mesmo conteúdo do popup, dentro da página (ativação guiada, passo Áudios): sem o botão Fechar. */
export function AudiosDoBeneficioEmbutido({ idProduto, nome, aoAplicar, aoEscolha, aoVoltarDentro, sair }: {
  idProduto: string; nome?: string; aoAplicar?: PropsAudios["aoAplicar"];
  /** Tela das duas caixas: avisa quem abriu se ainda está escolhendo e como seguir com a caixa marcada. */
  aoEscolha?: (e: { escolhendo: boolean; seguir: () => void; marcada: AbaAudios } | null) => void;
  /** Dentro de um caminho (roteiro ou vozes): como voltar às duas caixas; null = já está nas caixas. */
  aoVoltarDentro?: (voltar: (() => void) | null) => void;
  /** Para quem abriu perguntar antes de tirar esta parte da tela (gravação ainda não enviada). */
  sair?: SairDoRoteiro;
}) {
  const [enviando, setEnviando] = useState(false);
  const meuSair: SairDoRoteiro = useRef(null);
  return (
    <div className="ab-dialogo vp-dialogo ab-embutido">
      <MioloAudios idProduto={idProduto} nome={nome} aberto aoFechar={() => {}} aoAplicar={aoAplicar} sair={sair ?? meuSair}
        enviando={enviando} setEnviando={setEnviando} embutido aoEscolha={aoEscolha} aoVoltarDentro={aoVoltarDentro} />
    </div>
  );
}

function MioloAudios({ idProduto, nome, aberto, aoFechar, aba: abaInicial, aoAplicar, sair, enviando, setEnviando, embutido = false, aoEscolha, aoVoltarDentro }: PropsAudios & {
  sair: SairDoRoteiro; enviando: boolean; setEnviando: (v: boolean) => void; embutido?: boolean;
  aoEscolha?: (e: { escolhendo: boolean; seguir: () => void; marcada: AbaAudios } | null) => void;
  aoVoltarDentro?: (voltar: (() => void) | null) => void;
}) {
  const [vozes, setVozes] = useState<VozesDoProduto | null>(null);
  const [roteiro, setRoteiro] = useState<RoteiroDoProduto | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [versao, setVersao] = useState(0);
  const [aba, setAba] = useState<AbaAudios>("pronta");
  // Embutido (ativação guiada): primeiro a pessoa ESCOLHE o caminho em duas caixas; só depois abre a parte escolhida.
  const [escolheu, setEscolheu] = useState(false);
  const [doCelular, setDoCelular] = useState(0);           // gravação chegou pelo celular: a lista do roteiro relê
  const [marcada, setMarcada] = useState<AbaAudios | null>(null);
  const [nomeEscritorio, setNomeEscritorio] = useState("");
  useEffect(() => {
    if (!embutido) return;
    api<{ valores?: Record<string, string> }>("/escritorio/dados").then((d) => setNomeEscritorio((d?.valores?.nome ?? "").trim())).catch(() => {});
  }, [embutido]);
  const [vozId, setVozId] = useState<string | null>(null);
  const [pular, setPular] = useState<string[]>([]);
  const [aceite, setAceite] = useState(false);
  const iniciou = useRef(false);
  const corpo = useRef<HTMLDivElement>(null);
  useUmPlayerSo(corpo, aberto);

  // Abre: lê as vozes e o roteiro de agora (e de novo depois de cada escolha ou gravação).
  useEffect(() => {
    if (!aberto) { iniciou.current = false; return; }
    let vivo = true;
    setErro(null);
    Promise.all([
      api<VozesDoProduto>(`/roteiro-gravacao/${idProduto}/vozes`).catch(() => null),
      api<RoteiroDoProduto>(`/roteiro-gravacao/${idProduto}`),
    ]).then(([v, r]) => {
      if (!vivo) return;
      setVozes(v);
      setRoteiro(r);
      if (iniciou.current) return;
      iniciou.current = true;
      const hoje = escolhaDeHoje(v) ?? r.escolhida ?? null;
      const temVozes = !!v?.vozes.length;
      setAba(abaInicial ?? (hoje?.modo ?? (temVozes ? "pronta" : "gravar")));
      const daEscolha = hoje?.modo === "pronta" && v?.vozes.some((x) => x.id === hoje.id_voz) ? hoje.id_voz : null;
      // Sem escolha: começa na voz mais completa (a que tem mais partes do roteiro).
      const maisCompleta = [...(v?.vozes ?? [])].sort((a, b) => b.partes_cobertas - a.partes_cobertas)[0];
      setVozId(daEscolha ?? maisCompleta?.id ?? null);
      setPular(hoje?.modo === "pronta" ? [...hoje.partes_em_texto] : []);
      setAceite(false);
    }).catch((e) => { if (vivo) setErro((e as Error).message || "Não deu para abrir os áudios."); });
    return () => { vivo = false; };
  }, [aberto, idProduto, versao, abaInicial]);

  // Sem as vozes (a leitura falhou), vale a escolha que vem no roteiro: senão gravar uma parte tirava os áudios prontos.
  const hoje = escolhaDeHoje(vozes) ?? roteiro?.escolhida ?? null;
  const liberado = vozes?.liberado ?? roteiro?.liberado ?? true;
  const motivo = vozes?.motivo ?? roteiro?.motivo ?? null;
  const titulo = nomeDoBeneficio(nome ?? roteiro?.produto?.nome ?? "");
  const voz = vozes?.vozes.find((v) => v.id === vozId) ?? null;
  const partes = (roteiro?.partes ?? []).filter((p) => p.ativo);
  const mesmaVoz = hoje?.modo === "pronta" && !!voz && hoje.id_voz === voz.id;
  const mesmasPartes = mesmaVoz && hoje!.partes_em_texto.length === pular.length && pular.every((x) => hoje!.partes_em_texto.includes(x));
  const vozEmUso = mesmaVoz && mesmasPartes;
  const precisaAceite = !mesmaVoz;

  const usarVoz = async () => {
    if (!voz || (precisaAceite && !aceite)) return;
    setEnviando(true);
    try {
      const r = await enviar<ResultadoUsarVoz>(`/roteiro-gravacao/${idProduto}/vozes/${voz.id}/usar`,
        { aceite: true, substituir_minhas: false, pular_partes: pular });
      const nova: EscolhaDoProduto = { modo: "pronta", id_voz: voz.id, partes_em_texto: r.em_texto ?? pular };
      const semAudio = partes.filter((p) => !voz.audios.some((a) => a.id_parte === p.id) && !nova.partes_em_texto.includes(p.id));
      toast.success(`Voz ${nomeCurto(voz.nome)} no agente`, {
        id: "audios-do-beneficio",
        description: `O agente manda os áudios desta voz${semAudio.length ? `; ${plural(semAudio.length, "parte vai", "partes vão")} em texto` : ""}.`,
      });
      aoAplicar?.(nova, r);
      setVersao((n) => n + 1);
      aoFechar();
    } catch (e) {
      toast.error((e as Error).message || "Não deu para usar a voz", { id: "audios-do-beneficio" });
    } finally {
      setEnviando(false);
    }
  };

  const usarMinhaVoz = async (silencioso = false) => {
    const eraPronta = hoje?.modo === "pronta";
    setEnviando(true);
    try {
      const r = await enviar<ResultadoEscolha>(`/roteiro-gravacao/${idProduto}/escolha`, { modo: "gravar" }, "PUT");
      const nova: EscolhaDoProduto = r?.escolhida ?? { modo: "gravar", id_voz: null, partes_em_texto: [] };
      if (!silencioso) toast.success("O agente vai usar a sua voz", {
        id: "audios-do-beneficio",
        description: "Ele manda cada gravação assim que você envia. O que ainda não foi gravado vai em texto."
          + (eraPronta ? " Confira os honorários do prompt: se estavam com os valores do áudio da IA, troque pelos seus." : ""),
      });
      aoAplicar?.(nova);
      setVersao((n) => n + 1);
    } catch (e) {
      toast.error((e as Error).message || "Não deu para guardar a escolha", { id: "audios-do-beneficio" });
    } finally {
      setEnviando(false);
    }
  };

  const temVozes = !!vozes?.vozes.length;
  const gravadasMinhas = partes.filter((p) => p.gravacao && (p.gravacao.origem ?? "propria") === "propria").length;

  const marcadaAgora: AbaAudios = marcada ?? hoje?.modo ?? (temVozes ? "pronta" : "gravar");
  // Caixa marcada = a escolha já guardada (ex.: voltou depois de "Usar a voz"): o Continuar de baixo segue o passo.
  const escolhendoAgora = embutido && !escolheu && !!roteiro && !(hoje?.modo && hoje.modo === marcadaAgora);
  useEffect(() => {
    if (!aoEscolha) return;
    aoEscolha(escolhendoAgora ? { escolhendo: true, marcada: marcadaAgora, seguir: () => { setAba(marcadaAgora); setEscolheu(true); } } : null);
  }, [escolhendoAgora, marcadaAgora]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => aoEscolha?.(null), []); // eslint-disable-line react-hooks/exhaustive-deps
  // Ativação guiada (10/12): dentro do roteiro ou das vozes, o Voltar de baixo volta às duas caixas (antes saía do passo).
  useEffect(() => { aoVoltarDentro?.(embutido && escolheu ? () => sairCom(sair, () => setEscolheu(false)) : null); }, [embutido, escolheu]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => aoVoltarDentro?.(null), []); // eslint-disable-line react-hooks/exhaustive-deps

  const textoTitulo = `Áudios do agente${titulo ? ` · ${titulo}` : ""}`;
  const textoSub = embutido && !escolheu ? "Escolha um caminho. Um ou outro, sem misturar: dá para trocar depois." : "Escolha um caminho: os áudios prontos da IA ou a sua voz. Um ou outro, sem misturar.";
  return (
      <>
        {!(embutido && !escolheu) && <div className="ab-topo">
          {embutido ? <h2 className="ab-tit">{textoTitulo}</h2> : <DialogTitle className="ab-tit">{textoTitulo}</DialogTitle>}
          {embutido ? <p className="ab-sub">{textoSub}</p> : <DialogDescription className="ab-sub">{textoSub}</DialogDescription>}
          {embutido && escolheu && (
            <button type="button" className="ab-trocar" onClick={() => sairCom(sair, () => setEscolheu(false))}>
              <ArrowLeft size={14} />Trocar a escolha
              <span>· {aba === "pronta" ? "Áudios prontos da IA" : "Gravar com a minha voz"}</span>
            </button>
          )}
          {!embutido && <div className="ab-abas" role="tablist" aria-label="Como o agente manda os áudios">
            {([["pronta", Headphones, "Áudios prontos (IA)", "Prontos (IA)"], ["gravar", Mic, "Gravar com a minha voz", "Minha voz"]] as const).map(([id, Icone, rotulo, curto]) => (
              <button key={id} type="button" role="tab" aria-selected={aba === id} className={aba === id ? "on" : ""}
                disabled={id === "pronta" && !temVozes} onClick={() => { if (id !== aba) sairCom(sair, () => setAba(id)); }}>
                <Icone size={15} /><span className="ab-longo">{rotulo}</span><span className="ab-curto">{curto}</span>
                {hoje?.modo === id && <span className="vp-em-uso"><Check size={11} strokeWidth={3} />Em uso</span>}
              </button>
            ))}
          </div>}
        </div>}

        <div className={`ab-corpo ${embutido && !escolheu ? "ab-corpo-escolha" : ""}`} ref={corpo}>
          {erro && !roteiro ? <p className="ab-vazio">{erro}</p>
            : !roteiro ? <p className="ab-vazio ab-abrindo"><span className="ab-giro" aria-hidden />Abrindo os áudios…</p>
            : embutido && !escolheu ? (
              <EscolhaDosAudios vozes={vozes} partes={partes} marcada={marcadaAgora} temVozes={temVozes}
                escritorio={nomeEscritorio} aoMarcar={setMarcada} salva={hoje?.modo ?? null}
                aoAbrir={(a) => { setMarcada(a); setAba(a); setEscolheu(true); }} />
            )
            : aba === "pronta" ? (
              !temVozes ? <p className="ab-vazio">{vozes ? "Este benefício ainda não tem áudios prontos. Grave com a sua voz."
                : "Não deu para carregar os áudios prontos. Feche e abra de novo."}</p> : <>
                {(vozes?.vozes.length ?? 0) > 1 && (
                  <div className="ab-vozes" role="radiogroup" aria-label="Voz">
                    {vozes!.vozes.map((v, i) => (
                      <button key={v.id} type="button" role="radio" aria-checked={v.id === vozId}
                        className={`ab-voz ${v.id === vozId ? "on" : ""}`}
                        onClick={() => { setVozId(v.id); setPular(hoje?.modo === "pronta" && hoje.id_voz === v.id ? [...hoje.partes_em_texto] : []); setAceite(false); }}>
                        <span className={`vp-avatar tom-${i % 4}`} aria-hidden>{iniciais(v.nome)}</span>
                        <span className="ab-voz-nome"><b>{nomeCurto(v.nome)}</b>
                          <small>{[v.tom, v.genero === "feminina" ? "Feminina" : v.genero === "masculina" ? "Masculina" : null].filter(Boolean).join(" · ")}</small></span>
                      </button>
                    ))}
                  </div>
                )}
                {voz && <ListaDaVoz voz={voz} partes={partes} pular={pular} aoPular={setPular} />}
              </>
            ) : (
              <>
                {hoje?.modo === "pronta" && (
                  <p className="ab-aviso"><Info size={14} /><span>Hoje o agente usa os áudios prontos. Escolhendo a sua voz, nenhum áudio da IA
                    vai mais: o que você ainda não gravou vai em texto.</span></p>
                )}
                <BotaoGravarPeloCelular idProduto={idProduto} aoChegar={() => { setDoCelular((n) => n + 1); setVersao((n) => n + 1); }} />
                <RoteiroGravacao idProduto={idProduto} compacto soPropria sair={sair} reler={doCelular} aoGravou={(p) => {
                  // Gravou sem ter escolhido nada: a escolha passa a ser a voz do escritório (senão a ativação pediria de novo).
                  if (!hoje && p.gravacao) void usarMinhaVoz(true);
                  setVersao((n) => n + 1);
                }} />
              </>
            )}
        </div>

        {!(embutido && !escolheu) && <div className="ab-rodape">
          {aba === "pronta" && voz && roteiro ? <>
            {precisaAceite && (
              <label className={`ab-aceite ${aceite ? "on" : ""}`}>
                <input type="checkbox" checked={aceite} onChange={(e) => setAceite(e.target.checked)} />
                <span><Users size={14} />{vozes?.texto_aceite}</span>
              </label>
            )}
            <div className="ab-botoes">
              {!embutido && <button type="button" className="rg-btn" disabled={enviando} onClick={aoFechar}>Fechar</button>}
              {vozEmUso
                ? <span className="ab-em-uso"><Check size={14} strokeWidth={3} />Voz {nomeCurto(voz.nome)} em uso</span>
                : <button type="button" className="rg-btn rg-btn--pri" disabled={enviando || !liberado || (precisaAceite && !aceite)}
                    title={liberado ? undefined : motivo ?? undefined} onClick={() => { void usarVoz(); }}>
                    <Sparkles size={15} />{enviando ? "Aplicando…" : mesmaVoz ? "Guardar" : `Usar a voz ${nomeCurto(voz.nome)}`}</button>}
            </div>
          </> : aba === "gravar" && roteiro ? (
            <div className="ab-botoes">
              <span className="ab-progresso">{plural(gravadasMinhas, "parte gravada", "partes gravadas")} de {partes.length}</span>
              {!embutido && <button type="button" className="rg-btn" disabled={enviando} onClick={() => sairCom(sair, aoFechar)}>Fechar</button>}
              {hoje?.modo === "gravar"
                ? <span className="ab-em-uso"><Check size={14} strokeWidth={3} />A sua voz em uso</span>
                : <button type="button" className="rg-btn rg-btn--pri" disabled={enviando} onClick={() => { void usarMinhaVoz(); }}>
                    <Mic size={15} />{enviando ? "Guardando…" : "Usar a minha voz"}</button>}
            </div>
          ) : embutido ? null : <div className="ab-botoes"><button type="button" className="rg-btn" onClick={aoFechar}>Fechar</button></div>}
        </div>}
      </>
  );
}

/** Todos os áudios do benefício na voz, na ordem do roteiro e por seção. Honorários com valor padrão: dá para mandar em
 *  texto (desmarcar). Parte que a voz não tem: vai em texto. */
function ListaDaVoz({ voz, partes, pular, aoPular }: {
  voz: VozPronta; partes: ParteRoteiro[]; pular: string[]; aoPular: (p: string[]) => void;
}) {
  const comAudio = partes.filter((p) => voz.audios.some((a) => a.id_parte === p.id)).length;
  return (
    <div className="ab-lista">
      <p className="ab-resumo"><b>{comAudio} de {partes.length}</b> partes do atendimento com áudio da voz {nomeCurto(voz.nome)}.
        {partes.length > comAudio ? " O resto vai em texto." : ""} Os áudios não falam o nome do escritório: a apresentação vai por texto.</p>
      {partes.map((p, i) => {
        const audio = voz.audios.find((a) => a.id_parte === p.id);
        const aviso = (voz.avisos ?? []).find((a) => a.id_parte === p.id);
        const emTexto = pular.includes(p.id);
        return (
          <div key={p.id}>
            {(i === 0 || partes[i - 1].secao !== p.secao) && <p className="ab-secao">{NOME_SECAO[p.secao] ?? ""}</p>}
            <div className={`ab-item ${!audio || emTexto ? "texto" : ""} ${audio?.tipo === "video" ? "ab-item-video" : ""}`}>
              <div className="ab-item-topo">
                <span className="ab-num">{i + 1}</span>
                <b>{p.titulo}</b>
                {(!audio || emTexto) && <span className="ab-selo">Vai em texto</span>}
              </div>
              {audio ? <Player url={audio.url} tipo={audio.tipo} />
                : <small className="ab-sem">Esta voz não tem este áudio.</small>}
              {audio && aviso && (
                <label className={`ab-honor ${emTexto ? "" : "on"}`}>
                  <input type="checkbox" checked={!emTexto}
                    onChange={() => aoPular(emTexto ? pular.filter((x) => x !== p.id) : [...pular, p.id])} />
                  <span>{emTexto ? "Vai em texto, com os valores do seu prompt" : "Usar este áudio"}
                    <small>O áudio fala: {falaDoAviso(aviso.aviso)}. Cobra diferente? Desmarque e esta parte vai em texto.</small></span>
                </label>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** Resumo de como o agente manda os áudios do benefício, com o botão que abre o popup. Sem escolha: os dois caminhos. */
export function ResumoAudios({ vozes, roteiro, aoAbrir }: {
  vozes: VozesDoProduto | null; roteiro: RoteiroDoProduto | null; aoAbrir: (aba?: AbaAudios) => void;
}) {
  const hoje = escolhaDeHoje(vozes);
  const partes = (roteiro?.partes ?? []).filter((p) => p.ativo);
  const comMidia = partes.filter(parteComMidia).length;
  const voz = hoje?.modo === "pronta" ? vozes?.vozes.find((v) => v.id === hoje.id_voz) ?? null : null;
  const indice = voz && vozes ? vozes.vozes.indexOf(voz) : 0;
  const temVozes = !!vozes?.vozes.length;

  if (!hoje || (hoje.modo === "pronta" && !voz)) {
    return (
      <div className="vp-ativ"><div className="vp-escolha" role="group" aria-label="Como o agente manda os áudios">
        {temVozes && (
          <button type="button" className="vp-escolha-op" onClick={() => aoAbrir("pronta")}>
            <span className="vp-escolha-ico"><Headphones size={18} /></span>
            <span className="vp-escolha-txt"><b>Usar os áudios prontos (IA)</b>
              <small>Ouça todos os áudios deste benefício e escolha a voz. O agente já sai com tudo.</small></span>
          </button>
        )}
        <button type="button" className="vp-escolha-op" onClick={() => aoAbrir("gravar")}>
          <span className="vp-escolha-ico"><Mic size={18} /></span>
          <span className="vp-escolha-txt"><b>Gravar com a minha voz</b>
            <small>Você grava cada parte. O que ainda não gravou vai em texto.</small></span>
        </button>
      </div></div>
    );
  }
  const emTexto = hoje.modo === "pronta" ? partes.filter((p) => hoje.partes_em_texto.includes(p.id)) : [];
  return (
    <div className="vp-ativ"><div className="ab-resumo-card">
      {voz ? <span className={`vp-avatar tom-${indice % 4}`} aria-hidden>{iniciais(voz.nome)}</span>
        : <span className="vp-escolha-ico"><Mic size={18} /></span>}
      <span className="ab-resumo-txt">
        <b>{voz ? `Áudios prontos · voz ${nomeCurto(voz.nome)}` : "A sua voz"}</b>
        <small>{roteiro ? `${comMidia} de ${partes.length} partes com áudio` : ""}
          {emTexto.length ? ` · ${emTexto.map((p) => p.titulo).join(", ")} em texto` : ""}
          {roteiro && comMidia < partes.length ? " · o resto vai em texto" : ""}</small>
      </span>
      <span className="ab-resumo-botoes">
        {voz ? <>
          <button type="button" className="vp-trocar" onClick={() => aoAbrir("pronta")}><Headphones size={14} />Ouvir e trocar a voz</button>
          <button type="button" className="vp-trocar" onClick={() => aoAbrir("gravar")}><Mic size={14} />Gravar com a minha voz</button>
        </> : <>
          <button type="button" className="vp-trocar" onClick={() => aoAbrir("gravar")}><Mic size={14} />Gravar e ouvir</button>
          {temVozes && <button type="button" className="vp-trocar" onClick={() => aoAbrir("pronta")}><RefreshCw size={14} />Usar os áudios prontos</button>}
        </>}
      </span>
    </div></div>
  );
}

/** Ativação guiada, passo Áudios: as duas caixas (desenho C-2). Áudios prontos da IA, com a voz de verdade tocando
 *  num balão de WhatsApp, ou gravar com a voz da equipe, com a primeira parte do roteiro. Clicar numa caixa abre a parte dela. */
function EscolhaDosAudios({ vozes, partes, marcada, temVozes, escritorio, aoMarcar, salva, aoAbrir }: {
  vozes: VozesDoProduto | null; partes: ParteRoteiro[]; marcada: AbaAudios; temVozes: boolean; escritorio: string;
  aoMarcar: (aba: AbaAudios) => void;
  /** Escolha já salva. A caixa dela ganha o botão de abrir (13/12: voltar ao passo 2 com "gravar" salvo não abria
   *  mais o roteiro, e quem tinha usado a voz não conseguia trocar de voz nem desmarcar os honorários aqui). */
  salva?: AbaAudios | null; aoAbrir?: (aba: AbaAudios) => void;
}) {
  const abrir = (a: AbaAudios, texto: string) => salva === a && aoAbrir ? (
    <button type="button" className="rg-btn rg-btn--pri ab-op-abrir" onClick={(e) => { e.stopPropagation(); aoAbrir(a); }}>{texto}</button>
  ) : null;
  const voz = [...(vozes?.vozes ?? [])].sort((a, b) => b.partes_cobertas - a.partes_cobertas)[0] ?? null;
  const audioDa = (p?: ParteRoteiro) => (p && voz ? voz.audios.find((a) => a.id_parte === p.id) ?? null : null);
  const comAudio = partes.filter((p) => audioDa(p));
  const primeira = comAudio[0];
  const assinado = comAudio.find((p) => /assinad/i.test(p.titulo)) ?? comAudio[comAudio.length - 1];
  const exemplos = [primeira, assinado !== primeira ? assinado : undefined].filter(Boolean) as ParteRoteiro[];
  const quando = (p: ParteRoteiro, i: number) => i === 0 ? "Quando o lead chama pela 1ª vez" : /assinad/i.test(p.titulo) ? "Quando o lead assina o contrato" : p.titulo;
  const videos = partes.filter((p) => p.tipo === "video").length;
  const p1 = partes[0];
  return (
    <div className="ab-escolha" role="radiogroup" aria-label="Como o agente fala com os leads">
      <div role="radio" aria-checked={marcada === "pronta"} aria-disabled={!temVozes} tabIndex={temVozes ? 0 : -1}
        className={`ab-op ${marcada === "pronta" ? "on" : ""} ${temVozes ? "" : "off"}`}
        onClick={() => temVozes && aoMarcar("pronta")} onKeyDown={(e) => { if (temVozes && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); aoMarcar("pronta"); } }}>
        {temVozes && <span className="ab-op-selo">★ Recomendado para começar hoje</span>}
        <span className="ab-op-radio" aria-hidden />
        <span className="ab-op-ico"><Headphones size={19} /></span>
        <b className="ab-op-tit">Usar os áudios prontos da IA</b>
        <span className="ab-op-txt">{temVozes ? "Uma voz profissional, já gravada para cada momento da conversa. O agente sai hoje com todos os áudios."
          : vozes ? "Este benefício ainda não tem áudios prontos. Grave com a voz da equipe."
          : "Não deu para carregar os áudios prontos. Atualize a página para tentar de novo."}</span>
        {temVozes && exemplos.length > 0 && <>
          <div className="ab-op-dica"><span className="ab-op-dica-ic"><Play size={12} fill="#fff" /></span>
            <div><b>Aperte o play e escute a voz</b><small>É assim que o lead recebe no WhatsApp.</small></div></div>
          <div className="ab-zap" onClick={(e) => e.stopPropagation()}>
            <div className="ab-zap-topo"><span className="ab-zap-av">{(escritorio || "S")[0].toUpperCase()}</span>
              <div><b>{escritorio || "Seu escritório"}</b><small>online</small></div></div>
            <div className="ab-zap-chat">
              {exemplos.map((p, i) => (
                <div key={p.id} className="ab-zap-msg">
                  <span className="ab-zap-quando">{quando(p, i)}</span>
                  <BolhaDeAudio url={audioDa(p)!.url} hora={i === 0 ? "10:32" : "10:58"} />
                </div>
              ))}
            </div>
          </div>
        </>}
        {temVozes && <span className="ab-op-muda"><b>O que muda:</b> nada para gravar. Começa a atender hoje.</span>}
        {abrir("pronta", "Ouvir e trocar a voz")}
      </div>

      <div role="radio" aria-checked={marcada === "gravar"} tabIndex={0} className={`ab-op ${marcada === "gravar" ? "on" : ""}`}
        onClick={() => aoMarcar("gravar")} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); aoMarcar("gravar"); } }}>
        <span className="ab-op-radio" aria-hidden />
        <span className="ab-op-ico"><Mic size={19} /></span>
        <b className="ab-op-tit">Gravar com a voz da equipe</b>
        <span className="ab-op-txt">Você grava os áudios pelo roteiro, no celular ou no computador. O lead escuta a voz do seu escritório.</span>
        {p1 && (
          <div className="ab-rot">
            <small>Como é o roteiro:</small>
            <div className="ab-rot-linha"><span className="ab-rot-n">1</span>
              <div><b>{p1.titulo}</b><q>“{p1.texto.length > 140 ? `${p1.texto.slice(0, 140).trim()}…` : p1.texto}”</q></div>
              <span className="ab-rot-gr"><Mic size={11} />Gravar</span></div>
            <div className="ab-rot-meta"><span>{plural(partes.length, "parte", "partes")}{videos ? `: ${plural(videos, "vídeo", "vídeos")} e ${plural(partes.length - videos, "áudio", "áudios")}` : `, todas em áudio`}</span>
              <span>você lê o texto e grava</span><span>uns 20 minutos</span></div>
          </div>
        )}
        <span className="ab-op-muda"><b>O que muda:</b> o agente ativa hoje. O que você ainda não gravou, ele manda em texto; cada áudio entra assim que você grava.</span>
        {abrir("gravar", "Abrir o roteiro e continuar gravando")}
      </div>
    </div>
  );
}

/** Balão de áudio do WhatsApp com a voz de verdade: play/pausa, ondas que acendem conforme toca e o tempo. */
function BolhaDeAudio({ url, hora }: { url: string; hora?: string }) {
  const ref = useRef<HTMLAudioElement>(null);
  const [tocando, setTocando] = useState(false);
  const [pos, setPos] = useState(0);
  const [dur, setDur] = useState(0);
  const barras = useMemo(() => Array.from({ length: 30 }, (_, i) => 30 + Math.round(Math.abs(Math.sin(i * 1.7 + url.length)) * 70)), [url]);
  const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const alternar = () => {
    const a = ref.current; if (!a) return;
    if (a.paused) { document.querySelectorAll("audio").forEach((x) => { if (x !== a) x.pause(); }); void a.play(); } else a.pause();
  };
  const frac = dur ? pos / dur : 0;
  return (
    <div className={`ab-bolha ${tocando ? "tocando" : ""}`}>
      <audio ref={ref} src={url} preload="metadata" onPlay={() => setTocando(true)} onPause={() => setTocando(false)}
        onEnded={() => { setTocando(false); setPos(0); }} onTimeUpdate={(e) => setPos(e.currentTarget.currentTime)}
        onLoadedMetadata={(e) => setDur(Number.isFinite(e.currentTarget.duration) ? e.currentTarget.duration : 0)} />
      <button type="button" className="ab-bolha-play" aria-label={tocando ? "Pausar" : "Ouvir"} onClick={alternar}>
        {tocando ? <Pause size={16} fill="#fff" /> : <Play size={16} fill="#fff" />}</button>
      <div className="ab-bolha-meio">
        <div className="ab-bolha-onda" aria-hidden>{barras.map((h, i) => <i key={i} className={i / barras.length < frac ? "on" : ""} style={{ height: `${h}%` }} />)}</div>
        <div className="ab-bolha-rodape"><span>{fmt(tocando || pos ? pos : dur)}</span>{hora && <span>{hora}</span>}</div>
      </div>
      <span className="ab-bolha-av">IA<em><Mic size={8} /></em></span>
    </div>
  );
}
