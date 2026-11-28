// Passo 1 da ativação (produtos de áudio): como o agente vai mandar os áudios do roteiro.
// Duas caixas: "Usar áudios prontos (IA)" (escolhe a voz, ouve, marca o aceite) ou "Gravar o roteiro com a minha voz".
// É só apresentação (controlado): o ProductConfigurator aplica a voz no "Continuar" (POST .../vozes/{voz}/usar) e, no
// passo Conteúdo, coloca sozinho no prompt os áudios que o roteiro já tem (os mesmos do "Confirmar todas").
import { Check, Headphones, Info, Mic, Sparkles, Users } from "lucide-react";
import { OuvirAudios, iniciais, nomeCurto } from "./VozesProntas";
import type { RoteiroDoProduto, VozesDoProduto } from "./tipos";
import "./vozesProntas.css";

export type ModoAudios = "pronta" | "gravar";

export interface EscolhaAudios {
  modo: ModoAudios | null;
  vozId: string | null;
  aceite: boolean;
  /** Partes com aviso (honorários) que o escritório prefere em texto: não usam o áudio pronto. */
  pular: string[];
}

const plural = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;

export function AudiosNaAtivacao({ vozes, roteiro, valor, aoMudar, aplicada }: {
  vozes: VozesDoProduto; roteiro: RoteiroDoProduto | null; valor: EscolhaAudios; aoMudar: (v: EscolhaAudios) => void;
  /** Voz já aplicada nesta ativação (voltou ao passo 1): mostra como feita. */
  aplicada?: string | null;
}) {
  const liberado = roteiro?.liberado ?? true;
  const proprias = (roteiro?.partes ?? []).filter((p) => p.gravacao && (p.gravacao.origem ?? "propria") === "propria").length;
  const total = roteiro?.total ?? 0;
  const voz = vozes.vozes.find((v) => v.id === valor.vozId) ?? null;
  const mudar = (parcial: Partial<EscolhaAudios>) => aoMudar({ ...valor, ...parcial });
  const opcoes: { id: ModoAudios; Icone: typeof Mic; titulo: string; texto: string; desligada?: boolean }[] = [
    { id: "pronta", Icone: Headphones, titulo: "Usar áudios prontos (IA)",
      texto: "Áudios já gravados por uma voz de IA. Você escolhe a voz e o agente já sai com todos os áudios.",
      desligada: !liberado },
    { id: "gravar", Icone: Mic, titulo: "Gravar o roteiro com a minha voz",
      texto: proprias ? `Você já gravou ${proprias} de ${total} partes. Os áudios gravados entram sozinhos.`
        : "Você grava cada parte pelo roteiro. A sua voz passa mais confiança." },
  ];

  return (
    <div className="vp-ativ">
      <div className="vp-escolha" role="radiogroup" aria-label="Como fazer os áudios do agente">
        {opcoes.map(({ id, Icone, titulo, texto, desligada }) => (
          <button key={id} type="button" role="radio" aria-checked={valor.modo === id} disabled={desligada}
            title={desligada ? roteiro?.motivo ?? undefined : undefined}
            className={`vp-escolha-op ${valor.modo === id ? "on" : ""}`}
            onClick={() => mudar({ modo: id, vozId: id === "pronta" ? (valor.vozId ?? (vozes.vozes.length === 1 ? vozes.vozes[0].id : null)) : valor.vozId,
              pular: id === "pronta" ? valor.pular : [] })}>
            <span className="vp-escolha-ico"><Icone size={18} /></span>
            <span className="vp-escolha-txt"><b>{titulo}</b><small>{texto}</small></span>
            <span className="vp-escolha-marca" aria-hidden>{valor.modo === id && <Check size={13} strokeWidth={3} />}</span>
          </button>
        ))}
      </div>

      {valor.modo === "pronta" && (
        <div className="vp-ativ-corpo">
          <div className="vp-dlg-etapa"><span>1</span>Escolha a voz</div>
          <div className="vp-ativ-vozes" role="radiogroup" aria-label="Vozes">
            {vozes.vozes.map((v, i) => {
              const on = v.id === valor.vozId;
              const chips = [v.tom, v.genero === "feminina" ? "Feminina" : v.genero === "masculina" ? "Masculina" : null,
                v.origem === "equipe" ? "Voz da equipe" : "Voz de IA"].filter(Boolean) as string[];
              return (
                <div key={v.id} className={`vp-ativ-voz ${on ? "on" : ""}`}>
                  <button type="button" role="radio" aria-checked={on} className="vp-ativ-voz-topo"
                    onClick={() => mudar({ vozId: v.id, pular: [] })}>
                    <span className={`vp-avatar tom-${i % 4}`} aria-hidden>{iniciais(v.nome)}</span>
                    <span className="vp-ativ-voz-nome">
                      <b>{v.nome}{(aplicada === v.id || v.em_uso) && <span className="vp-em-uso"><Check size={11} strokeWidth={3} />Em uso</span>}</b>
                      <span className="vp-chips">{chips.map((c) => <span key={c} className="vp-chip">{c}</span>)}</span>
                      <small>{v.partes_cobertas} de {v.total_partes} partes do roteiro
                        {v.total_partes > v.partes_cobertas ? ` · ${plural(v.total_partes - v.partes_cobertas, "fica", "ficam")} para você gravar` : ""}</small>
                    </span>
                    <span className="vp-escolha-marca" aria-hidden>{on && <Check size={13} strokeWidth={3} />}</span>
                  </button>
                  <OuvirAudios amostra={v.amostra} grupos={[{ id: v.id, nome: "", audios: v.audios }]} />
                </div>
              );
            })}
          </div>

          {voz && (voz.avisos ?? []).length > 0 && <>
            <div className="vp-dlg-etapa"><span>2</span>O áudio de honorários fala um valor padrão</div>
            {(voz.avisos ?? []).map((a) => {
              const usar = !valor.pular.includes(a.id_parte);
              return (
                <label key={a.id_parte} className={`vp-caixa vp-caixa--leve ${usar ? "on" : ""}`}>
                  <input type="checkbox" checked={usar}
                    onChange={() => mudar({ pular: usar ? [...valor.pular, a.id_parte] : valor.pular.filter((x) => x !== a.id_parte) })} />
                  <span>
                    {usar ? "Usar o áudio de honorários" : "Honorários vão em texto"}
                    <small className="vp-dlg-fala">{a.aviso.replace(/^Fala:\s*/i, "")}</small>
                    <small>{usar ? "Cobra diferente? Desmarque: essa parte vai em texto, com os valores do seu prompt."
                      : "Essa parte vai em texto, com os valores do seu prompt."}</small>
                  </span>
                </label>
              );
            })}
          </>}

          {voz && <>
            <div className="vp-dlg-etapa"><span>{(voz.avisos ?? []).length ? 3 : 2}</span>Confirme</div>
            <label className={`vp-dlg-aceite ${valor.aceite ? "on" : ""}`}>
              <span className="vp-dlg-aceite-txt"><Users size={15} /><span>{vozes.texto_aceite}</span></span>
              <span className="vp-dlg-aceite-marca">
                <input type="checkbox" checked={valor.aceite} onChange={(e) => mudar({ aceite: e.target.checked })} />
                Li e concordo
              </span>
            </label>
            <p className="vp-dlg-resumo">
              <Sparkles size={14} />
              <span>Ao continuar, os áudios da voz {voz.genero === "masculina" ? "do" : "da"} <b>{nomeCurto(voz.nome)}</b> entram na sua
                Biblioteca e, no passo Conteúdo, já vão para o prompt.
                {proprias > 0 ? ` As ${proprias} partes que você gravou continuam com a sua voz.` : ""}</span>
            </p>
          </>}
        </div>
      )}

      {valor.modo === "gravar" && (
        <p className="vp-dlg-resumo">
          <Info size={14} />
          <span>{proprias >= total && total > 0
            ? "O roteiro já está todo gravado: no passo Conteúdo os seus áudios entram sozinhos no prompt."
            : "No passo Conteúdo, os áudios que você já gravou entram sozinhos no prompt. O que faltar, você grava pelo botão \"Gravar o roteiro\" e confirma."}</span>
        </p>
      )}
    </div>
  );
}
