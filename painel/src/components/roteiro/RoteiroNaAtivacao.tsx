// O roteiro de gravação dentro da ativação/edição do produto (Passo 1 › Áudios e Passo 3 › Conteúdo):
// - useRoteiroDoProduto: as partes do roteiro e o que o escritório já gravou;
// - midiasCobertas: para cada marcador [[audio:x]] do prompt, a mídia que o motor vai mandar hoje (a gravação do
//   escritório ou o áudio da voz pronta escolhida). O prompt GUARDA o marcador e o motor troca na hora de cada resposta:
//   gravar a própria voz, a LawChat corrigir um áudio ou trocar de voz vale sem mexer no prompt;
// - marcadoresEmTexto: marcadores das partes que o escritório quis em texto (ficam no prompt; o motor tira na hora);
// - CardRoteiroAtivacao: card da lateral "Roteiro de gravação · faltam X" com "Gravar o roteiro".
import { useEffect, useState } from "react";
import { Clapperboard, Mic, Video } from "lucide-react";
import { api } from "@/api";
import { nomeCurto } from "./VozesProntas";
import { normalizarMarcador, parteResolvida, type ParteRoteiro, type Qualidade, type RoteiroDoProduto, type VozesDoProduto } from "./tipos";

/** versao: mudar o número busca de novo (ex.: depois de aplicar uma voz pronta). */
export function useRoteiroDoProduto(idProduto: string | null | undefined, ligado: boolean, versao = 0) {
  const [dados, setDados] = useState<RoteiroDoProduto | null>(null);
  useEffect(() => {
    if (!ligado || !idProduto) { setDados(null); return; }
    let vivo = true;
    api<RoteiroDoProduto>(`/roteiro-gravacao/${idProduto}`)
      .then((r) => { if (vivo) setDados(r); })
      .catch(() => { if (vivo) setDados(null); });           // sem roteiro (ou sem a migração): o card não aparece
    return () => { vivo = false; };
  }, [idProduto, ligado, versao]);
  return dados;
}

/** O que o motor manda hoje no lugar de um marcador do prompt. */
export interface MidiaCoberta {
  marcador: string; titulo: string; id_parte: string;
  /** "Sua gravação" ou "Voz Júlia". */
  rotulo: string; origem: "propria" | "pronta";
  url: string; tipo: "audio" | "video"; qualidade: Qualidade | null;
}

const nomeDoMarcador = (mk: string) => (mk.includes(":") ? mk.slice(mk.indexOf(":") + 1) : mk);

const ehPropria = (p: ParteRoteiro) => !!p.gravacao && (p.gravacao.origem ?? "propria") !== "pronta";

/** Partes que vão em texto por escolha: a do escritório nos áudios prontos (partes_em_texto) ou o que o roteiro já marca
 *  como em_texto. */
export function partesEmTexto(roteiro: RoteiroDoProduto | null, vozes: VozesDoProduto | null): Set<string> {
  const ids = new Set<string>(vozes?.escolhida?.partes_em_texto ?? []);
  for (const p of roteiro?.partes ?? []) {
    if (p.em_texto) ids.add(p.id);
    // Servidor novo (vai_por): o em_texto dele já vale (nos áudios prontos a gravação própria não vai). Antigo: a própria
    // sempre ia.
    if (p.vai_por === undefined && ehPropria(p)) ids.delete(p.id);
  }
  if (vozes?.escolhida?.modo === "gravar") for (const id of vozes.escolhida.partes_em_texto) {
    if (!(roteiro?.partes ?? []).some((p) => p.id === id && p.em_texto)) ids.delete(id);   // no "gravar" não há parte em texto
  }
  return ids;
}

function partesPorMarcador(roteiro: RoteiroDoProduto | null): Map<string, ParteRoteiro> {
  return new Map((roteiro?.partes ?? []).filter((p) => p.marcador).map((p) => [normalizarMarcador(p.marcador!), p]));
}

/** A mídia que cobre uma parte hoje, na mesma ordem do motor: gravação do escritório > áudio da voz pronta escolhida.
 *  Parte em texto: nada. */
export function midiaDaParte(parte: ParteRoteiro, vozes: VozesDoProduto | null, emTexto: Set<string>):
  Omit<MidiaCoberta, "marcador"> | null {
  if (emTexto.has(parte.id)) return null;
  const g = parte.gravacao;
  // O servidor já diz o que o motor manda (vai_por): sem misturar voz, nos áudios prontos só a voz e no "gravar" só a
  // gravação do escritório. Servidor antigo (sem vai_por): a ordem de antes, abaixo.
  if (parte.vai_por !== undefined) {
    if (!parte.vai_por) return null;
    if (parte.vai_por === "propria" && g) {
      return { titulo: parte.titulo, id_parte: parte.id, rotulo: "Sua gravação", origem: "propria", url: g.url, tipo: g.tipo, qualidade: g.qualidade };
    }
    const nomeVoz = parte.audio_pela_voz?.voz_nome ?? g?.voz_nome ?? null;
    const url = parte.audio_pela_voz?.url ?? g?.url;
    if (!url) return null;
    return { titulo: parte.titulo, id_parte: parte.id, rotulo: nomeVoz ? `Voz ${nomeCurto(nomeVoz)}` : "Voz pronta", origem: "pronta",
             url, tipo: ((parte.audio_pela_voz?.tipo ?? g?.tipo ?? parte.tipo) === "video" ? "video" : "audio"), qualidade: null };
  }
  // Parte geral gravada com outra voz (ou com a própria voz em outro produto): o motor manda a voz escolhida.
  const esc = vozes?.escolhida;
  const vozDoProduto = parte.pela_voz && esc?.modo === "pronta" && esc.id_voz
    ? vozes?.vozes.find((v) => v.id === esc.id_voz) : undefined;
  const audioDoProduto = vozDoProduto?.audios.find((a) => a.id_parte === parte.id);
  if (vozDoProduto && audioDoProduto) {
    return { titulo: parte.titulo, id_parte: parte.id, rotulo: `Voz ${nomeCurto(vozDoProduto.nome)}`, origem: "pronta",
             url: audioDoProduto.url, tipo: audioDoProduto.tipo, qualidade: null };
  }
  if (g && (g.origem ?? "propria") !== "pronta") {
    return { titulo: parte.titulo, id_parte: parte.id, rotulo: "Sua gravação", origem: "propria", url: g.url, tipo: g.tipo, qualidade: g.qualidade };
  }
  if (g) {
    // Gravação da voz pronta: o motor manda o áudio ATUAL dessa voz (a LawChat pode ter corrigido).
    const voz = vozes?.vozes.find((v) => v.id === g.id_voz);
    const atual = voz?.audios.find((a) => a.id_parte === parte.id);
    const nome = voz?.nome ?? g.voz_nome ?? null;
    return { titulo: parte.titulo, id_parte: parte.id, rotulo: nome ? `Voz ${nomeCurto(nome)}` : "Voz pronta", origem: "pronta",
             url: atual?.url ?? g.url, tipo: atual?.tipo ?? g.tipo, qualidade: null };
  }
  if (esc?.modo === "pronta" && esc.id_voz) {
    const voz = vozes?.vozes.find((v) => v.id === esc.id_voz);
    const audio = voz?.audios.find((a) => a.id_parte === parte.id);
    if (voz && audio) {
      return { titulo: parte.titulo, id_parte: parte.id, rotulo: `Voz ${nomeCurto(voz.nome)}`, origem: "pronta",
               url: audio.url, tipo: audio.tipo, qualidade: null };
    }
  }
  return null;
}

/** Marcadores do prompt ("audio:Honorários") → a mídia que o motor vai mandar no lugar (o prefixo não importa). */
export function midiasCobertas(marcadores: string[], roteiro: RoteiroDoProduto | null, vozes: VozesDoProduto | null): Record<string, MidiaCoberta> {
  const saida: Record<string, MidiaCoberta> = {};
  if (!roteiro) return saida;
  const porNome = partesPorMarcador(roteiro);
  const emTexto = partesEmTexto(roteiro, vozes);
  for (const mk of marcadores) {
    const parte = porNome.get(normalizarMarcador(nomeDoMarcador(mk)));
    const midia = parte && midiaDaParte(parte, vozes, emTexto);
    if (midia) saida[mk] = { marcador: mk, ...midia };
  }
  return saida;
}

/** Marcadores das partes que o escritório quis em texto. O marcador FICA no prompt (o motor tira na hora de responder):
 *  se depois ele gravar a parte ou trocar a escolha, o áudio volta a valer sozinho. Aqui só não contam como pendência. */
export function marcadoresEmTexto(marcadores: string[], roteiro: RoteiroDoProduto | null, vozes: VozesDoProduto | null): string[] {
  if (!roteiro) return [];
  const emTexto = partesEmTexto(roteiro, vozes);
  if (!emTexto.size) return [];
  const porNome = partesPorMarcador(roteiro);
  return marcadores.filter((mk) => {
    const parte = porNome.get(normalizarMarcador(nomeDoMarcador(mk)));
    return !!parte && emTexto.has(parte.id);
  });
}

/** Nome normalizado do marcador → rótulo da mídia ("Voz Júlia · Honorários"): o editor pinta como mídia ligada. */
export function rotulosDasMidias(cobertas: Record<string, MidiaCoberta>): Record<string, string> {
  const saida: Record<string, string> = {};
  for (const c of Object.values(cobertas)) saida[normalizarMarcador(nomeDoMarcador(c.marcador))] = `${c.rotulo} · ${c.titulo}`;
  return saida;
}

export function CardRoteiroAtivacao({ roteiro, aoGravar }: { roteiro: RoteiroDoProduto; aoGravar: () => void }) {
  if (!roteiro.total) return null;
  const tudo = roteiro.gravadas >= roteiro.total;
  // Obrigatórios = vídeos + áudios principais; quebra de objeção é opcional (vai em texto até gravar).
  const obrig = roteiro.obrigatorias ?? roteiro.total;
  const feitas = roteiro.obrigatorias_gravadas ?? roteiro.gravadas;
  const pronto = roteiro.concluido ?? tudo;
  const objFaltam = (roteiro.objecoes ?? 0) - (roteiro.objecoes_gravadas ?? 0);
  // Parte em texto (escolha do escritório) ou que vai com a voz escolhida (pela_voz) não falta.
  const partesFaltam = roteiro.partes.filter((p) => p.secao !== "objecoes" && !parteResolvida(p));
  const audiosFaltam = partesFaltam.filter((p) => p.tipo === "audio").length;
  const videosFaltam = partesFaltam.filter((p) => p.tipo === "video").length;
  return (
    <div className="mt-2 rounded-xl p-3" style={{ border: "1px solid #d9f2df", backgroundImage: "linear-gradient(135deg, #f3fcf5, #fbfffc)" }}>
      <div className="flex items-center gap-2">
        <div className="size-7 rounded-lg grid place-items-center shrink-0 shadow-sm" style={{ backgroundImage: "linear-gradient(135deg, #34e06b, #00852a)", color: "#fff" }}>
          <Clapperboard className="size-4" />
        </div>
        <span className="text-sm font-bold flex-1 min-w-0 truncate text-[#101828]">Roteiro de gravação</span>
        <span className="text-[10px] font-bold rounded-full px-1.5 py-0.5 bg-[#e6f5eb] text-[#0b5e27] shrink-0" title="Materiais obrigatórios enviados">{feitas}/{obrig}</span>
      </div>
      <div className="mt-2 h-1.5 rounded-full bg-[#e4eae6] overflow-hidden">
        <div className="h-full rounded-full" style={{ width: `${obrig ? (feitas / obrig) * 100 : 0}%`, background: "linear-gradient(90deg,#00bc33,#34e06b)" }} />
      </div>
      <p className="text-[10.5px] mt-1.5 leading-snug text-[#3d6b4b]">
        {pronto
          ? <>Obrigatórios no lugar: o agente já manda esses áudios.{objFaltam > 0 ? ` ${objFaltam} objeç${objFaltam > 1 ? "ões" : "ão"} em aberto (opcional, vai em texto até gravar).` : ""}</>
          : <>Faltam {audiosFaltam > 0 && <><Mic className="inline size-3 -mt-0.5" /> {audiosFaltam} áudio{audiosFaltam > 1 ? "s" : ""}</>}
              {audiosFaltam > 0 && videosFaltam > 0 && " e "}
              {videosFaltam > 0 && <><Video className="inline size-3 -mt-0.5" /> {videosFaltam} vídeo{videosFaltam > 1 ? "s" : ""}</>} obrigatório{audiosFaltam + videosFaltam > 1 ? "s" : ""}.</>}
      </p>
      <button type="button" onClick={aoGravar}
        className="mt-2 w-full h-8 rounded-lg text-[12.5px] font-semibold text-white transition-transform active:scale-[.98]"
        style={{ background: "linear-gradient(135deg,#12c94a,#00852a)", boxShadow: "0 6px 14px -8px rgba(0,163,44,.7)" }}>
        {tudo ? "Ver o roteiro" : pronto ? "Gravar as objeções" : roteiro.gravadas ? "Continuar gravando" : "Gravar o roteiro agora"}
      </button>
    </div>
  );
}
