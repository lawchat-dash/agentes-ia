// Vozes prontas: áudios do roteiro já gravados pela LawChat (voz de IA ou da equipe). O escritório que não quer gravar
// ouve as vozes, aceita que são modelos usados por outros escritórios e aplica uma: os áudios entram na Biblioteca dele
// (pasta "Roteiros prontos/<voz>") como se tivesse gravado. Servidor: app/gestao/rotas_vozes_prontas.py.
import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Headphones, Info, Mic, Play, Sparkles, Users } from "lucide-react";
import { toast } from "sonner";
import { enviar } from "@/api";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { NOME_SECAO, type ResultadoUsarVoz, type VozPronta, type VozesDoProduto } from "./tipos";
import "./vozesProntas.css";

export type ModoRoteiro = "gravar" | "pronta";

/** Os dois caminhos do roteiro: gravar com a própria voz ou usar uma voz pronta. */
export function EscolhaModo({ modo, aoEscolher }: { modo: ModoRoteiro; aoEscolher: (m: ModoRoteiro) => void }) {
  const opcoes: { id: ModoRoteiro; Icone: typeof Mic; titulo: string; texto: string }[] = [
    { id: "gravar", Icone: Mic, titulo: "Gravar com a minha voz", texto: "Você lê o roteiro e grava. A IA fala com a sua voz." },
    { id: "pronta", Icone: Headphones, titulo: "Usar uma voz pronta", texto: "Áudios prontos da LawChat. Escolha o tom e ative na hora." },
  ];
  return (
    <div className="vp-escolha" role="radiogroup" aria-label="Como fazer os áudios do roteiro">
      {opcoes.map(({ id, Icone, titulo, texto }) => (
        <button key={id} type="button" role="radio" aria-checked={modo === id} className={`vp-escolha-op ${modo === id ? "on" : ""}`}
          onClick={() => aoEscolher(id)}>
          <span className="vp-escolha-ico"><Icone size={18} /></span>
          <span className="vp-escolha-txt"><b>{titulo}</b><small>{texto}</small></span>
          <span className="vp-escolha-marca" aria-hidden>{modo === id && <Check size={13} strokeWidth={3} />}</span>
        </button>
      ))}
    </div>
  );
}

export const iniciais = (nome: string) => {
  const base = nome.split(/\s+[—–-]\s+/)[0] || nome;
  const palavras = base.trim().split(/\s+/).filter(Boolean);
  return ((palavras[0]?.[0] ?? "") + (palavras[1]?.[0] ?? "")).toUpperCase() || "?";
};
export const nomeCurto = (nome: string) => (nome.split(/\s+[—–-]\s+/)[0] || nome).trim().replace(/^voz\s+(?=\S)/i, "");
const plural = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;

function Midia({ url, tipo }: { url: string; tipo: "audio" | "video" }) {
  return tipo === "video"
    ? <video src={url} controls preload="metadata" playsInline />
    : <audio src={url} controls preload="none" />;
}

export interface GrupoDeAudios { id: string; nome: string; audios: VozPronta["audios"] }

/** "Ouça antes de escolher": a amostra em destaque e, num botão bem visível, todos os áudios da voz (por produto,
 *  quando a voz cobre mais de um), na ordem do roteiro e separados por seção. */
export function OuvirAudios({ amostra, grupos }: { amostra: VozPronta["amostra"] | null | undefined; grupos: GrupoDeAudios[] }) {
  const [aberto, setAberto] = useState(false);
  const comAudios = grupos.filter((g) => g.audios.length > 0);
  const [qual, setQual] = useState(comAudios[0]?.id ?? "");
  const grupo = comAudios.find((g) => g.id === qual) ?? comAudios[0];
  const total = grupo?.audios.length ?? 0;
  return (
    <section className="vp-ouvir" aria-label="Ouvir a voz">
      <div className="vp-ouvir-tit"><Headphones size={15} /><b>Ouça antes de escolher</b></div>
      {amostra && (
        <div className="vp-amostra">
          <span>Amostra: {amostra.titulo}</span>
          <Midia url={amostra.url} tipo={amostra.tipo} />
        </div>
      )}
      {comAudios.length > 0 && (
        <button type="button" className="vp-ouvir-btn" aria-expanded={aberto} onClick={() => setAberto((v) => !v)}>
          <Play size={14} />
          {aberto ? "Esconder os áudios" : comAudios.length > 1 ? "Ouvir todos os áudios" : `Ouvir todos os áudios (${total})`}
          <ChevronDown size={15} className={aberto ? "girado" : ""} />
        </button>
      )}
      {aberto && grupo && (
        <div className="vp-ouvir-lista">
          {comAudios.length > 1 && (
            <div className="vp-ouvir-produtos" role="tablist" aria-label="Produto">
              {comAudios.map((g) => (
                <button key={g.id} type="button" role="tab" aria-selected={g.id === grupo.id}
                  className={`vp-ouvir-produto ${g.id === grupo.id ? "on" : ""}`} onClick={() => setQual(g.id)}>
                  {g.nome} <small>{g.audios.length}</small>
                </button>
              ))}
            </div>
          )}
          <ol className="vp-lista">
            {grupo.audios.map((a, i) => (
              <li key={a.id_parte}>
                {(i === 0 || grupo.audios[i - 1].secao !== a.secao) && <p className="vp-lista-secao">{NOME_SECAO[a.secao] ?? ""}</p>}
                <div><b>{a.titulo}</b></div>
                <Midia url={a.url} tipo={a.tipo} />
              </li>
            ))}
          </ol>
        </div>
      )}
    </section>
  );
}

function CartaoVoz({ voz, indice, liberado, motivo, aoUsar }: {
  voz: VozPronta; indice: number; liberado: boolean; motivo: string | null; aoUsar: () => void;
}) {
  const chips = [
    voz.tom,
    voz.genero === "feminina" ? "Feminina" : voz.genero === "masculina" ? "Masculina" : null,
    voz.origem === "equipe" ? "Voz da equipe" : "Voz de IA",
  ].filter(Boolean) as string[];
  const faltam = voz.total_partes - voz.partes_cobertas;
  return (
    <article className={`vp-voz ${voz.em_uso ? "em-uso" : ""}`}>
      <header className="vp-voz-topo">
        <span className={`vp-avatar tom-${indice % 4}`} aria-hidden>{iniciais(voz.nome)}</span>
        <div className="vp-voz-nome">
          <b>{voz.nome}</b>
          <div className="vp-chips">
            {chips.map((c) => <span key={c} className="vp-chip">{c}</span>)}
          </div>
        </div>
        {voz.em_uso && <span className="vp-em-uso"><Check size={12} strokeWidth={3} />Em uso</span>}
      </header>

      {voz.descricao && <p className="vp-voz-desc">{voz.descricao}</p>}

      <OuvirAudios amostra={voz.amostra} grupos={[{ id: voz.id, nome: "", audios: voz.audios }]} />

      <div className="vp-cobertura">
        <span><b>{voz.partes_cobertas} de {voz.total_partes}</b> partes do roteiro</span>
        {faltam > 0 && <small>{plural(faltam, "parte fica", "partes ficam")} para você gravar</small>}
      </div>
      <p className="vp-aviso"><Info size={13} />Não fala o nome do seu escritório: a apresentação vai por texto.</p>
      {(voz.avisos ?? []).map((a) => (
        <p key={a.id_parte} className="vp-aviso vp-aviso--valor"><Info size={13} /><span><b>{a.titulo}:</b> {a.aviso}</span></p>
      ))}

      <button type="button" className="rg-btn rg-btn--pri vp-usar" disabled={!liberado} title={liberado ? undefined : motivo ?? undefined} onClick={aoUsar}>
        <Sparkles size={15} />{voz.em_uso ? "Usar esta voz de novo" : "Usar esta voz"}
      </button>
    </article>
  );
}

export function VozesProntas({ idProduto, dados, minhasGravacoes, liberado = true, motivo = null, aoUsar }: {
  idProduto: string; dados: VozesDoProduto;
  /** Partes do roteiro com gravação própria do escritório: só com elas aparece "Trocar também as minhas gravações". */
  minhasGravacoes: number;
  liberado?: boolean; motivo?: string | null;
  /** Depois de aplicar a voz: o pai recarrega o roteiro. */
  aoUsar: (r: ResultadoUsarVoz, voz: VozPronta) => void;
}) {
  const [escolhida, setEscolhida] = useState<VozPronta | null>(null);
  const [aceite, setAceite] = useState(false);
  const [substituir, setSubstituir] = useState(false);
  const [pular, setPular] = useState<string[]>([]);
  const [enviando, setEnviando] = useState(false);
  const galeria = useRef<HTMLDivElement>(null);

  // Um player de cada vez: dar play numa amostra pausa as outras.
  useEffect(() => {
    const el = galeria.current;
    if (!el) return;
    const tocar = (e: Event) => {
      el.querySelectorAll<HTMLMediaElement>("audio, video").forEach((m) => { if (m !== e.target && !m.paused) m.pause(); });
    };
    el.addEventListener("play", tocar, true);
    return () => el.removeEventListener("play", tocar, true);
  }, []);

  const abrir = (voz: VozPronta) => {
    galeria.current?.querySelectorAll<HTMLMediaElement>("audio, video").forEach((m) => m.pause());
    setAceite(false);
    setSubstituir(false);
    setPular([]);
    setEscolhida(voz);
  };

  const confirmar = async () => {
    if (!escolhida || !aceite) return;
    setEnviando(true);
    try {
      const r = await enviar<ResultadoUsarVoz>(`/roteiro-gravacao/${idProduto}/vozes/${escolhida.id}/usar`,
        { aceite: true, substituir_minhas: substituir, pular_partes: pular });
      const nome = nomeCurto(escolhida.nome);
      const mantidas = r.mantidas > 0 ? `${plural(r.mantidas, "gravação sua foi mantida", "gravações suas foram mantidas")}.` : undefined;
      if (r.usadas > 0) toast.success(`Voz ${nome} aplicada: ${plural(r.usadas, "áudio", "áudios")} na pasta Roteiros prontos da sua Biblioteca`, { description: mantidas });
      else toast.success(`Nenhum áudio trocado: ${mantidas ?? "não havia parte para preencher."}`);
      setEscolhida(null);
      aoUsar(r, escolhida);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setEnviando(false);
    }
  };

  return (
    <div className="vp">
      <div className="vp-intro">
        <h3>Escolha uma voz</h3>
        <p>Ouça a amostra de cada voz, ou todos os áudios do roteiro, e escolha a que combina com o seu escritório. Os
          áudios entram na sua Biblioteca e você pode trocar qualquer um pela sua própria gravação depois.</p>
      </div>

      <div className="vp-galeria" ref={galeria}>
        {dados.vozes.map((v, i) => (
          <CartaoVoz key={v.id} voz={v} indice={i} liberado={liberado} motivo={motivo} aoUsar={() => abrir(v)} />
        ))}
      </div>

      <Dialog open={!!escolhida} onOpenChange={(aberto) => { if (!aberto && !enviando) setEscolhida(null); }}>
        <DialogContent className="vp-dialogo max-w-md w-[calc(100vw-2rem)] p-0 gap-0 overflow-hidden rounded-2xl">
          {escolhida && (
            <div className="vp-dialogo-corpo">
              <div className="vp-dialogo-topo">
                <span className="vp-avatar tom-0" aria-hidden>{iniciais(escolhida.nome)}</span>
                <div>
                  <DialogTitle className="vp-dialogo-tit">Usar a voz {nomeCurto(escolhida.nome)}</DialogTitle>
                  <DialogDescription className="vp-dialogo-sub">
                    {plural(escolhida.partes_cobertas, "áudio entra", "áudios entram")} na pasta Roteiros prontos da sua Biblioteca.
                  </DialogDescription>
                </div>
              </div>

              <div className="vp-aceite-texto"><Users size={15} /><p>{dados.texto_aceite}</p></div>

              <label className={`vp-caixa ${aceite ? "on" : ""}`}>
                <input type="checkbox" checked={aceite} onChange={(e) => setAceite(e.target.checked)} />
                <span>Li e concordo</span>
              </label>

              {(escolhida.avisos ?? []).map((a) => {
                const usar = !pular.includes(a.id_parte);
                return (
                  <label key={a.id_parte} className={`vp-caixa vp-caixa--leve ${usar ? "on" : ""}`}>
                    <input type="checkbox" checked={usar}
                      onChange={(e) => setPular((l) => (e.target.checked ? l.filter((x) => x !== a.id_parte) : [...l, a.id_parte]))} />
                    <span>
                      Usar também o áudio de {a.titulo}
                      <small>{a.aviso} {usar ? "Se os seus valores forem diferentes, desmarque: essa parte vai em texto (ou você grava a sua)."
                        : "Essa parte vai em texto, com os valores do seu prompt. Você pode gravar a sua depois."}</small>
                    </span>
                  </label>
                );
              })}

              {minhasGravacoes > 0 && (
                <label className={`vp-caixa vp-caixa--leve ${substituir ? "on" : ""}`}>
                  <input type="checkbox" checked={substituir} onChange={(e) => setSubstituir(e.target.checked)} />
                  <span>
                    Trocar também as minhas gravações por esta voz
                    <small>{substituir
                      ? `${plural(minhasGravacoes, "gravação sua sai", "gravações suas saem")} do roteiro e dá lugar à voz pronta.`
                      : `Sem marcar, ${plural(minhasGravacoes, "a gravação que você já fez continua", "as gravações que você já fez continuam")} valendo.`}</small>
                  </span>
                </label>
              )}

              <div className="vp-dialogo-botoes">
                <button type="button" className="rg-btn" disabled={enviando} onClick={() => setEscolhida(null)}>Cancelar</button>
                <button type="button" className="rg-btn rg-btn--pri" disabled={!aceite || enviando} onClick={confirmar}>
                  <Sparkles size={15} />{enviando ? "Aplicando…" : "Usar esta voz"}
                </button>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
