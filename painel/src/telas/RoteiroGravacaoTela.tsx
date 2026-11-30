// Atalho "Roteiros de gravação" (escritório): os benefícios com áudio e como cada um manda os áudios hoje. Tocar num
// abre o mesmo popup da ativação (AudiosDoBeneficio): ouvir os áudios prontos e escolher a voz, ou gravar com a sua voz.
// /roteiros                lista (?abrir=<id do produto> já abre o popup dele)
// /roteiros/:produto e /roteiros/vozes (antigos) caem aqui com o popup aberto.
import { useState, type CSSProperties } from "react";
import { Navigate, useParams, useSearchParams } from "react-router-dom";
import { ArrowRight, Clapperboard, Headphones, Lock, Mic, Video } from "lucide-react";
import { Cabecalho, Carregando, Vazio, useCarregar } from "@/componentes/ui";
import { AudiosDoBeneficio } from "@/components/roteiro/AudiosDoBeneficio";
import { nomeCurto as nomeCurtoDaVoz } from "@/components/roteiro/VozesProntas";
import { type ProdutoComRoteiro } from "@/components/roteiro/tipos";
import { emojiDoProduto, getCategoryIcon, resolveGradient } from "@/data/categories";
import "@/components/roteiro/roteiro.css";

/** Quadrado do ícone em degradê, o mesmo do cartão do produto na Biblioteca. */
const iconTileStyle = (c1: string, c2: string): CSSProperties => ({
  backgroundImage: `radial-gradient(130% 90% at 25% 0%, rgba(255,255,255,0.42), rgba(255,255,255,0) 58%), linear-gradient(135deg, ${c1} 0%, ${c2} 100%)`,
  boxShadow: `inset 0 1px 0 rgba(255,255,255,0.5), inset 0 -3px 8px ${c2}66, 0 10px 20px -10px ${c1}cc, 0 2px 5px -2px ${c2}66`,
});
const SELO = "h-6 inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider leading-none px-2 rounded-md border whitespace-nowrap shrink-0";
/** "Auxílio Acidente · v2 (novo)" -> "Auxílio Acidente" (o título do cartão é "Roteiro do Auxílio Acidente"). */
const nomeCurto = (nome: string) => nome.replace(/\s*·\s*v\d.*$/i, "").replace(/\s*\(novo\)\s*$/i, "").trim() || nome;

export function TelaRoteirosGravacao() {
  const [busca, setBusca] = useSearchParams();
  const { dados, erro, recarregar } = useCarregar<{ liberado: boolean; motivo: string | null; produtos: ProdutoComRoteiro[] }>("/roteiro-gravacao");
  const [aberto, setAberto] = useState<string | null>(() => busca.get("abrir") ?? busca.get("produto"));
  const abertoNome = dados?.produtos.find((p) => p.id === aberto)?.nome;
  const fechar = () => {
    setAberto(null);
    if (busca.has("abrir") || busca.has("produto")) setBusca({}, { replace: true });
    void recarregar();
  };
  return (
    <div className="stack">
      <Cabecalho eyebrow="Mídia" titulo="Roteiros de gravação"
        texto="Os áudios que o agente manda em cada benefício. Toque num benefício para ouvir os áudios prontos e escolher a voz, ou para gravar com a sua voz." />
      {!dados ? <Carregando erro={erro} /> : (
        <>
          {!dados.liberado && <div className="rg-bloqueado"><Lock size={16} /><span>{dados.motivo}</span></div>}
          {dados.produtos.length === 0 ? (
            <div className="panel"><Vazio icone={<Clapperboard />}>Nenhum benefício com áudios ainda.</Vazio></div>
          ) : (
            <div className="grid gap-4 [grid-template-columns:repeat(auto-fill,minmax(280px,1fr))]">
              {dados.produtos.map((p) => {
                const [c1, c2] = resolveGradient(p.capa_gradiente, p.categoria);
                const emoji = emojiDoProduto(p.icone);
                const CatIcon = getCategoryIcon(p.categoria ?? undefined);
                const a = p.escolha_audios;
                const comAudio = Math.max(0, p.gravadas - (p.em_texto ?? 0));
                const selo: [string, string] = a?.modo === "pronta"
                  ? [`Voz ${nomeCurtoDaVoz(a.voz_nome ?? "pronta")}`, "bg-emerald-500/15 text-emerald-700 border-emerald-500/30"]
                  : a?.modo === "gravar" ? ["A sua voz", "bg-sky-500/15 text-sky-700 border-sky-500/30"]
                  : ["A escolher", "text-muted-foreground bg-muted/60 border-transparent"];
                return (
                  <button key={p.id} type="button" onClick={() => setAberto(p.id)}
                    className="group text-left rounded-2xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-success/70 focus-visible:ring-offset-2">
                    <div className="relative rounded-2xl border border-border bg-card h-full flex flex-col p-4 overflow-hidden transition-all duration-200 hover:border-[var(--cat)] hover:shadow-[0_14px_34px_-16px_var(--catShadow)] hover:-translate-y-1"
                      style={{ ["--cat" as any]: c1, ["--catShadow" as any]: `${c1}59` }}>
                      <div className="absolute -right-10 -top-10 size-32 rounded-full blur-2xl opacity-0 group-hover:opacity-100 transition-opacity duration-300 pointer-events-none" style={{ background: `radial-gradient(circle, ${c1}38, ${c1}00 70%)` }} />
                      <div className="relative flex items-center justify-between gap-2 mb-3">
                        <div className="relative size-11 shrink-0 rounded-xl grid place-items-center overflow-hidden ring-1 ring-inset ring-white/15 transition-transform duration-300 group-hover:-translate-y-0.5 group-hover:scale-[1.07] group-hover:-rotate-3 motion-reduce:transform-none"
                          style={iconTileStyle(c1, c2)}>
                          {emoji
                            ? <span className="text-[21px] leading-none drop-shadow-[0_1px_1px_rgba(0,0,0,0.25)]" aria-hidden>{emoji}</span>
                            : <CatIcon className="size-[19px] text-white drop-shadow-[0_1px_1px_rgba(0,0,0,0.25)]" strokeWidth={2} />}
                        </div>
                        <div className="flex items-center gap-1.5 min-w-0">
                          {p.ativado && <span className={`${SELO} bg-sky-500/15 text-sky-700 border-sky-500/30`}>Ativado</span>}
                          <span className={`${SELO} ${selo[1]}`}>{a?.modo === "pronta" ? <Headphones className="size-2.5" /> : a?.modo === "gravar" ? <Mic className="size-2.5" /> : null}{selo[0]}</span>
                        </div>
                      </div>
                      <h3 className="relative font-semibold text-sm leading-snug line-clamp-1">Áudios do {nomeCurto(p.nome)}</h3>
                      <p className="relative text-xs text-muted-foreground mt-1 line-clamp-1">{p.nome}</p>
                      <div className="relative flex items-center gap-3 mt-3 text-[10.5px] text-muted-foreground">
                        <span className="inline-flex items-center gap-1"><Video className="size-3" /> {p.videos} {p.videos === 1 ? "vídeo" : "vídeos"}</span>
                        <span className="inline-flex items-center gap-1"><Mic className="size-3" /> {p.audios} áudios</span>
                      </div>
                      <p className="relative mt-3 text-[11.5px] text-muted-foreground">
                        {a ? `${comAudio} de ${p.total} partes com áudio${comAudio < p.total ? " · o resto vai em texto" : ""}`
                          : "Escolha os áudios prontos da IA ou grave com a sua voz."}</p>
                      <div className="relative mt-auto pt-3 border-t border-border/60 flex items-center justify-between gap-2" style={{ marginTop: 14 }}>
                        <span className="text-[11px] font-semibold text-muted-foreground group-hover:text-[var(--cat)] transition-colors whitespace-nowrap">
                          {a?.modo === "pronta" ? "Ouvir e trocar" : a?.modo === "gravar" ? "Gravar e ouvir" : "Escolher os áudios"}</span>
                        <div className="size-7 shrink-0 rounded-full bg-muted grid place-items-center text-muted-foreground group-hover:text-white transition-all group-hover:[background:var(--cat)]">
                          <ArrowRight className="size-3.5 group-hover:translate-x-0.5 transition-transform" />
                        </div>
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </>
      )}
      {aberto && <AudiosDoBeneficio idProduto={aberto} nome={abertoNome} aberto aoFechar={fechar} />}
    </div>
  );
}

/** Endereço antigo /roteiros/:produto: a lista com o popup do produto aberto. */
export function TelaRoteiroGravacao() {
  const { produto } = useParams();
  return <Navigate to={produto ? `/roteiros?abrir=${encodeURIComponent(produto)}` : "/roteiros"} replace />;
}

/** Endereço antigo /roteiros/vozes(?produto=): idem. */
export function TelaVozesAntiga() {
  const [busca] = useSearchParams();
  const produto = busca.get("produto");
  return <Navigate to={produto ? `/roteiros?abrir=${encodeURIComponent(produto)}` : "/roteiros"} replace />;
}
