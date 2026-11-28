import { useState } from "react";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Headphones, Music, Library, Trash2, CheckCircle2 } from "lucide-react";
import { MediaLibrary } from "./MediaLibrary";
import type { MidiaCoberta } from "@/components/roteiro/RoteiroNaAtivacao";

/** Token do MediaLibrary.onInsert é "[tipo:nome](url)" — extrai a URL de QUALQUER mídia
 *  (áudio, vídeo ou imagem). O marcador vira o link inline; o bot envia qualquer mídia do @. */
const urlDoToken = (token: string): string | null => {
  const m = token.match(/\]\(([^)]+)\)/); // pega a url dentro de ...](url)
  if (m) return m[1].trim();
  // fallback: token pode ser a URL pura
  const t = token.trim();
  return /^https?:\/\//.test(t) ? t : null;
};

interface Props {
  /** Marcadores [[midia:nome]] (prefixo:nome) achados em todos os textos. */
  markers: string[];
  /** Escolheu outro arquivo → troca [[prefixo:nome]] pela URL fixa no prompt (exceção manual, igual @ → Biblioteca). */
  onFill: (marker: string, url: string) => void;
  /** Excluir → remove o marcador dos textos (pra quem não tem essa mídia). */
  onRemove: (marker: string) => void;
  /** Marcadores que já têm mídia hoje (gravação do escritório ou áudio da voz escolhida): o motor troca sozinho. */
  cobertas?: Record<string, MidiaCoberta>;
  /** Marcadores das partes que o escritório quis em texto: ficam no prompt (o motor tira na hora) e não são pendência. */
  emTexto?: string[];
  /** Abre o roteiro de gravação (salva o rascunho e vai para Roteiros). */
  onGravarRoteiro?: () => void;
  /** Marcadores que NÃO são obrigatórios (áudios de objeção): sem áudio, o agente responde a objeção em texto. */
  opcionais?: Set<string>;
}

/**
 * Edição rápida de MÍDIAS: lista cada [[audio:nome]] do funil. O marcador fica no prompt e o motor manda, a cada resposta,
 * a mídia de hoje do escritório (a gravação dele ou o áudio da voz pronta escolhida): quem tem mídia aparece como ligado,
 * com "ouvir". "Escolher outro arquivo" troca o marcador pelo LINK fixo da Biblioteca (aí não muda mais sozinho).
 */
export const AudioSlotsPanel = ({ markers: todos, onFill, onRemove, cobertas = {}, emTexto = [], onGravarRoteiro, opcionais }: Props) => {
  const ehOpcional = (mk: string) => !!opcionais?.has(mk);
  const vaiEmTexto = (mk: string) => !cobertas[mk] && emTexto.includes(mk);
  // Pendentes primeiro (obrigatórios, depois opcionais); os em texto e os já ligados no fim.
  const pendentes = todos.filter((m) => !cobertas[m] && !vaiEmTexto(m));
  const ligados = todos.filter((m) => cobertas[m]);
  const markers = [...pendentes.filter((m) => !ehOpcional(m)), ...pendentes.filter(ehOpcional), ...todos.filter(vaiEmTexto), ...ligados];
  const nOpcionais = pendentes.filter(ehOpcional).length;
  const nObrigatorios = pendentes.length - nOpcionais;
  const [picking, setPicking] = useState<string | null>(null); // marcador em escolha

  return (
    <Card className="lc-card p-5 space-y-4">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2 min-w-0">
          <div className="size-9 rounded-lg grid place-items-center bg-cyan-500/10 text-cyan-600 shrink-0">
            <Headphones className="size-4" />
          </div>
          <div className="min-w-0">
            <h3 className="font-semibold text-foreground flex items-center gap-2">
              Edição rápida de mídias
              <Badge className="bg-cyan-500/10 text-cyan-600 border-cyan-500/30 text-[11px]">Mídia</Badge>
            </h3>
            <p className="text-xs text-muted-foreground">
              Cada <code className="text-cyan-600 font-medium">[[midia:nome]]</code> do roteiro já sai com a mídia de hoje: a sua gravação ou a voz escolhida.
            </p>
          </div>
        </div>
        {markers.length > 0 && (
          <div className="flex items-center gap-1.5 flex-wrap">
            {ligados.length > 0 && <Badge variant="outline" className="text-[11px] border-[#a7ddb5] text-[#0b5e27] bg-[#f4fbf6]">{ligados.length} ligada{ligados.length > 1 ? "s" : ""}</Badge>}
            {nObrigatorios > 0 && <Badge variant="outline" className="text-[11px] border-amber-500/40 text-amber-700 bg-amber-500/10">{nObrigatorios} obrigatório{nObrigatorios > 1 ? "s" : ""}</Badge>}
            {nOpcionais > 0 && <Badge variant="outline" className="text-[11px] text-muted-foreground">{nOpcionais} não obrigatório{nOpcionais > 1 ? "s" : ""}</Badge>}
          </div>
        )}
      </div>

      {ligados.length > 0 && (
        <div className="rounded-xl border border-[#a7ddb5] bg-[#f4fbf6] p-3 flex items-center gap-2">
          <CheckCircle2 className="size-4 text-[#00852a] shrink-0" />
          <p className="text-[13px] text-[#0b5e27]">
            <strong>{ligados.length}</strong> {ligados.length > 1 ? "mídias já estão ligadas" : "mídia já está ligada"} ao agente. Nada a confirmar:
            se você gravar de novo ou trocar a voz, o agente passa a mandar a nova sozinho.
          </p>
        </div>
      )}

      {nOpcionais > 0 && (
        <div className="rounded-xl border border-cyan-500/25 bg-cyan-500/5 px-3 py-2.5 text-[12.5px] text-[#155e75] leading-relaxed">
          <strong>Os áudios de objeção não são obrigatórios.</strong> Sem o áudio, o agente responde a objeção com o texto que já
          está no roteiro, e você pode continuar normalmente. Com o áudio gravado, a resposta fica mais pessoal e o agente
          converte melhor.
        </div>
      )}

      {markers.length === 0 ? (
        <div className="rounded-xl border border-dashed border-border p-6 text-center">
          <div className="size-10 rounded-xl bg-muted grid place-items-center mx-auto mb-2 text-muted-foreground"><Music className="size-5" /></div>
          <p className="text-sm text-muted-foreground">Nenhum marcador de mídia nos textos.</p>
          {onGravarRoteiro && <button type="button" onClick={onGravarRoteiro} className="mt-2 text-[12.5px] font-semibold text-[#00852a] underline">Abrir o roteiro de gravação</button>}
          <p className="text-[12px] text-muted-foreground mt-1">
            No prompt, clique no botão <strong>🎵 (mídia)</strong> do editor (ou digite <code className="text-cyan-600">[[midia:nome]]</code>) onde quiser que o agente envie uma mídia.
          </p>
        </div>
      ) : (
        <div className="space-y-2">
          {markers.map((mk) => {
            const ligada = cobertas[mk];
            return (
            <div key={mk} className={`rounded-xl border p-3 flex items-center justify-between gap-3 flex-wrap ${ligada ? "border-[#a7ddb5] bg-white" : "border-border/60 bg-muted/20"}`}>
              <div className="flex items-center gap-2 min-w-0">
                <div className={`size-7 rounded-lg grid place-items-center shrink-0 ${ligada ? "bg-[#e6f5eb] text-[#00852a]" : "bg-cyan-500/10 text-cyan-600"}`}>
                  {ligada ? <CheckCircle2 className="size-3.5" /> : <Headphones className="size-3.5" />}
                </div>
                <code className="text-[13px] font-semibold text-foreground truncate">{`[[${mk}]]`}</code>
                {ligada
                  ? <span className="shrink-0 text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-md bg-[#e6f5eb] text-[#0b5e27] border border-[#a7ddb5]">{ligada.rotulo}</span>
                  : vaiEmTexto(mk)
                  ? <span className="shrink-0 text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-md bg-muted text-muted-foreground border border-border"
                      title="Você escolheu esta parte em texto: o agente fala em texto aqui. Se gravar a parte depois, o áudio volta a valer sozinho.">Vai em texto</span>
                  : ehOpcional(mk)
                  ? <span className="shrink-0 text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-md bg-muted text-muted-foreground border border-border">Não obrigatório</span>
                  : <span className="shrink-0 text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-md bg-amber-500/10 text-amber-700 border border-amber-500/30">Obrigatório</span>}
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                <button
                  type="button"
                  onClick={() => onRemove(mk)}
                  className="size-8 grid place-items-center rounded-lg text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition-colors"
                  title="Excluir marcador (não quero mídia neste ponto)"
                >
                  <Trash2 className="size-4" />
                </button>
                <Button
                  type="button"
                  size="sm"
                  variant={ligada ? "outline" : "default"}
                  className={ligada ? "gap-1.5" : "gap-1.5 bg-cyan-600 hover:bg-cyan-600/90 text-white"}
                  title={ligada ? "Troca pelo link fixo de outro arquivo: este ponto deixa de mudar sozinho" : undefined}
                  onClick={() => setPicking(mk)}
                >
                  <Library className="size-3.5" />
                  {ligada ? "Escolher outro arquivo" : "Escolher da biblioteca"}
                </Button>
              </div>
              {ligada && (
                <div className="basis-full flex items-center gap-3 flex-wrap rounded-lg bg-[#f4fbf6] px-3 py-2">
                  <div className="min-w-0 flex-1">
                    <div className="text-[11px] font-bold uppercase tracking-wider text-[#00852a]">{ligada.origem === "propria" ? "Sua gravação do roteiro" : ligada.rotulo}</div>
                    <div className="text-[13px] font-semibold text-foreground truncate">{ligada.titulo}</div>
                    {ligada.qualidade && ligada.qualidade !== "boa" && <div className="text-[11px] text-[#a85b06]">Recebida com problema de som: vale ouvir.</div>}
                  </div>
                  {ligada.tipo === "video"
                    ? <video src={ligada.url} controls preload="metadata" className="h-24 rounded-md bg-black" />
                    : <audio src={ligada.url} controls preload="metadata" className="h-9 max-w-[260px]" />}
                </div>
              )}
            </div>
            );
          })}
        </div>
      )}

      {/* Popup real da biblioteca de mídia — ao escolher, troca o marcador pela URL */}
      <MediaLibrary
        open={!!picking}
        onOpenChange={(o) => { if (!o) setPicking(null); }}
        onInsert={(token) => {
          const url = urlDoToken(token);
          if (picking && url) onFill(picking, url);
          setPicking(null);
        }}
      />
    </Card>
  );
};
