// Passo 1 da ativação (produtos de áudio): como o agente vai mandar os áudios do roteiro.
// Duas caixas: "Usar áudios prontos (IA)" (escolhe a voz, ouve, marca o aceite) ou "Gravar o roteiro com a minha voz".
// É só apresentação (controlado): o ProductConfigurator grava a escolha no "Continuar" (POST .../vozes/{voz}/usar ou
// PUT .../escolha). O prompt guarda os marcadores [[audio:...]] e o motor manda, a cada resposta, a mídia de hoje
// (a gravação do escritório ou o áudio atual da voz escolhida): nada a confirmar áudio a áudio.
// AudiosAplicados: a escolha que já está valendo ("Voz Júlia aplicada · Honorários em texto · Trocar").
// Honorários com o áudio da voz: os campos {{ }} que o áudio fala (campos_prontos da parte, migração 021) o
// ProductConfigurator preenche sozinho no prompt, para o texto não ficar diferente do áudio; em texto, a pessoa preenche.
import { Check, Headphones, Info, Mic, RefreshCw, Sparkles, Users } from "lucide-react";
import { OuvirAudios, iniciais, nomeCurto } from "./VozesProntas";
import { falaDoAviso } from "./tipos";
import type { EscolhaDoProduto, ParteRoteiro, ParteSemAudio, RoteiroDoProduto, VozPronta, VozesDoProduto } from "./tipos";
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

/** "A, B e mais 2" */
const listaCurta = (nomes: string[], max = 3) =>
  nomes.length <= max ? nomes.join(", ") : `${nomes.slice(0, max).join(", ")} e mais ${nomes.length - max}`;

/** A gravação da parte continua depois de usar a voz idVoz numa parte que ela não cobre? O /usar (servidor) tira, nessas
 *  partes, a gravação pronta de OUTRA voz (a conversa não mistura duas vozes); ficam a gravação própria, a da mesma voz e
 *  a de parte geral (chave_geral: vale para os outros produtos do escritório). */
export function gravacaoFicaAoUsar(parte: ParteRoteiro, idVoz: string | null): boolean {
  const g = parte.gravacao;
  if (!g) return false;
  return (g.origem ?? "propria") !== "pronta" || !!parte.chave_geral || (!!idVoz && g.id_voz === idVoz);
}

/** Partes ativas do roteiro que a voz não cobre e que ficam sem gravação ao usá-la: vão em texto até gravar. Parte com a
 *  gravação própria (ou geral) continua com ela; a de outra voz pronta sai no /usar (ver gravacaoFicaAoUsar). */
export function partesSemAudioDaVoz(voz: VozPronta, roteiro: RoteiroDoProduto | null): ParteSemAudio[] {
  const cobertas = new Set(voz.audios.map((a) => a.id_parte));
  return (roteiro?.partes ?? [])
    .filter((p) => !cobertas.has(p.id) && !gravacaoFicaAoUsar(p, voz.id))
    .map((p) => ({ id_parte: p.id, titulo: p.titulo, secao: p.secao }));
}

export function AudiosNaAtivacao({ vozes, roteiro, valor, aoMudar, aplicada, aceiteDispensado }: {
  vozes: VozesDoProduto; roteiro: RoteiroDoProduto | null; valor: EscolhaAudios; aoMudar: (v: EscolhaAudios) => void;
  /** Voz já aplicada a este produto: aparece com o selo "Em uso". */
  aplicada?: string | null;
  /** A voz escolhida já foi aceita antes para este produto: não pede o "Li e concordo" de novo. */
  aceiteDispensado?: boolean;
}) {
  const liberado = vozes.liberado ?? roteiro?.liberado ?? true;
  const motivo = vozes.motivo ?? roteiro?.motivo ?? null;
  const proprias = (roteiro?.partes ?? []).filter((p) => p.gravacao && (p.gravacao.origem ?? "propria") === "propria").length;
  const total = roteiro?.total ?? 0;
  const voz = vozes.vozes.find((v) => v.id === valor.vozId) ?? null;
  const mudar = (parcial: Partial<EscolhaAudios>) => aoMudar({ ...valor, ...parcial });
  const semAudio = voz ? partesSemAudioDaVoz(voz, roteiro) : [];
  // Com a voz, a parte GERAL gravada por você (em outro produto) vai com a voz neste produto, se ela tiver o áudio.
  const cobertasPelaVoz = new Set(voz?.audios.map((a) => a.id_parte) ?? []);
  const propriasQueFicam = (roteiro?.partes ?? []).filter((p) => p.gravacao && (p.gravacao.origem ?? "propria") === "propria"
    && !(p.chave_geral && cobertasPelaVoz.has(p.id))).length;
  const opcoes: { id: ModoAudios; Icone: typeof Mic; titulo: string; texto: string; desligada?: boolean }[] = [
    { id: "pronta", Icone: Headphones, titulo: "Usar áudios prontos (IA)",
      texto: "Áudios já gravados por uma voz de IA. Você escolhe a voz e o agente já sai com todos os áudios.",
      desligada: !liberado },
    { id: "gravar", Icone: Mic, titulo: "Gravar o roteiro com a minha voz",
      texto: proprias ? `Você já gravou ${proprias} de ${total} partes. O agente já manda o que você gravou.`
        : "Você grava cada parte pelo roteiro. A sua voz passa mais confiança." },
  ];
  let etapa = 0;

  return (
    <div className="vp-ativ">
      <div className="vp-escolha" role="radiogroup" aria-label="Como fazer os áudios do agente">
        {opcoes.map(({ id, Icone, titulo, texto, desligada }) => (
          <button key={id} type="button" role="radio" aria-checked={valor.modo === id} disabled={desligada}
            title={desligada ? motivo ?? undefined : undefined}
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
          <div className="vp-dlg-etapa"><span>{++etapa}</span>Escolha a voz</div>
          <div className="vp-ativ-vozes" role="radiogroup" aria-label="Vozes">
            {vozes.vozes.map((v, i) => {
              const on = v.id === valor.vozId;
              const chips = [v.tom, v.genero === "feminina" ? "Feminina" : v.genero === "masculina" ? "Masculina" : null,
                v.origem === "equipe" ? "Voz da equipe" : "Voz de IA"].filter(Boolean) as string[];
              return (
                <div key={v.id} className={`vp-ativ-voz ${on ? "on" : ""}`}>
                  <button type="button" role="radio" aria-checked={on} className="vp-ativ-voz-topo"
                    onClick={() => mudar({ vozId: v.id, pular: v.id === valor.vozId ? valor.pular : [] })}>
                    <span className={`vp-avatar tom-${i % 4}`} aria-hidden>{iniciais(v.nome)}</span>
                    <span className="vp-ativ-voz-nome">
                      <b>{v.nome}{(aplicada === v.id || v.em_uso) && <span className="vp-em-uso"><Check size={11} strokeWidth={3} />Em uso</span>}</b>
                      <span className="vp-chips">{chips.map((c) => <span key={c} className="vp-chip">{c}</span>)}</span>
                      <small>{v.partes_cobertas} de {v.total_partes} partes do roteiro
                        {v.total_partes > v.partes_cobertas ? ` · ${plural(v.total_partes - v.partes_cobertas, "vai", "vão")} em texto até você gravar` : ""}</small>
                    </span>
                    <span className="vp-escolha-marca" aria-hidden>{on && <Check size={13} strokeWidth={3} />}</span>
                  </button>
                  <OuvirAudios amostra={v.amostra} grupos={[{ id: v.id, nome: "", audios: v.audios }]} />
                </div>
              );
            })}
          </div>

          {voz && (voz.avisos ?? []).length > 0 && <>
            <div className="vp-dlg-etapa"><span>{++etapa}</span>O áudio de honorários fala um valor padrão</div>
            {(voz.avisos ?? []).map((a) => {
              const usar = !valor.pular.includes(a.id_parte);
              const nCampos = Object.keys(a.campos ?? {}).length;
              const gravouAPropria = (roteiro?.partes ?? []).some((p) => p.id === a.id_parte && p.gravacao
                && (p.gravacao.origem ?? "propria") === "propria");
              const preenche = usar && nCampos > 0 && !gravouAPropria;
              return (
                <label key={a.id_parte} className={`vp-caixa vp-caixa--leve ${usar ? "on" : ""}`}>
                  <input type="checkbox" checked={usar}
                    onChange={() => mudar({ pular: usar ? [...valor.pular, a.id_parte] : valor.pular.filter((x) => x !== a.id_parte) })} />
                  <span>
                    {usar ? "Usar o áudio de honorários" : "Honorários vão em texto"}
                    {preenche
                      ? <small className="vp-dlg-fala vp-dlg-campos"><Check size={12} strokeWidth={3} />Os honorários do prompt já ficam iguais ao áudio: {falaDoAviso(a.aviso)}</small>
                      : <small className="vp-dlg-fala">{falaDoAviso(a.aviso)}</small>}
                    <small>{preenche
                      ? `${nCampos === 1 ? "O campo de honorários da Edição rápida de Prompt é preenchido sozinho" : `Os ${nCampos} campos de honorários da Edição rápida de Prompt são preenchidos sozinhos`} com esses valores, sem precisar digitar. Cobra diferente? Desmarque: essa parte vai em texto e você preenche os seus valores.`
                      : usar ? "Cobra diferente? Desmarque: essa parte vai em texto, com os valores do seu prompt."
                      : nCampos > 0 ? "Essa parte vai em texto: preencha os seus valores na Edição rápida de Prompt."
                      : "Essa parte vai em texto, com os valores do seu prompt."}</small>
                  </span>
                </label>
              );
            })}
          </>}

          {voz && <>
            {aceiteDispensado ? (
              <p className="vp-dlg-resumo"><Check size={14} /><span>Você já aceitou usar esta voz neste produto.</span></p>
            ) : <>
              <div className="vp-dlg-etapa"><span>{++etapa}</span>Confirme</div>
              <label className={`vp-dlg-aceite ${valor.aceite ? "on" : ""}`}>
                <span className="vp-dlg-aceite-txt"><Users size={15} /><span>{vozes.texto_aceite}</span></span>
                <span className="vp-dlg-aceite-marca">
                  <input type="checkbox" checked={valor.aceite} onChange={(e) => mudar({ aceite: e.target.checked })} />
                  Li e concordo
                </span>
              </label>
            </>}
            {semAudio.length > 0 && (
              <p className="vp-dlg-resumo vp-dlg-resumo--aviso">
                <Info size={14} />
                <span>{semAudio.length === 1 ? "Esta parte vai" : "Estas partes vão"} em texto até você gravar: <b>{listaCurta(semAudio.map((p) => p.titulo))}</b>.</span>
              </p>
            )}
            <p className="vp-dlg-resumo">
              <Sparkles size={14} />
              <span>Ao continuar, o agente já manda os áudios da voz {voz.genero === "masculina" ? "do" : "da"} <b>{nomeCurto(voz.nome)}</b>:
                não precisa confirmar um por um. Áudios novos ou corrigidos pela LawChat entram sozinhos.
                {propriasQueFicam > 0 ? ` As ${propriasQueFicam} partes que você gravou continuam com a sua voz.` : ""}</span>
            </p>
          </>}
        </div>
      )}

      {valor.modo === "gravar" && (
        <p className="vp-dlg-resumo">
          <Info size={14} />
          <span>{proprias >= total && total > 0
            ? "O roteiro já está todo gravado: o agente já manda os seus áudios."
            : "O agente já manda os áudios que você gravou. O que faltar, você grava pelo botão \"Gravar o roteiro\" no passo Conteúdo: entra sozinho, sem mexer no prompt."}</span>
        </p>
      )}
    </div>
  );
}

/** A escolha que já está valendo para este produto (voltou ao passo 1, recarregou ou está editando o agente). */
export function AudiosAplicados({ escolhida, vozes, roteiro, semAudio, aoTrocar }: {
  escolhida: EscolhaDoProduto; vozes: VozesDoProduto; roteiro: RoteiroDoProduto | null;
  /** sem_audio da última aplicação (POST /usar); sem ela, calcula pelo roteiro. */
  semAudio?: ParteSemAudio[] | null;
  aoTrocar: () => void;
}) {
  // Parte geral gravada em outro produto e coberta pela voz escolhida (pela_voz): o motor manda a voz, não conta.
  const proprias = (roteiro?.partes ?? []).filter((p) => p.gravacao && (p.gravacao.origem ?? "propria") === "propria"
    && !(escolhida.modo === "pronta" && p.pela_voz)).length;
  const total = roteiro?.total ?? 0;
  const voz = escolhida.modo === "pronta" ? vozes.vozes.find((v) => v.id === escolhida.id_voz) ?? null : null;
  const indice = voz ? vozes.vozes.indexOf(voz) : 0;
  const titulo = (id: string) => roteiro?.partes.find((p) => p.id === id)?.titulo
    ?? voz?.audios.find((a) => a.id_parte === id)?.titulo ?? "Parte do roteiro";
  const emTexto = new Set(escolhida.partes_em_texto);
  // O sem_audio do /usar não olha as gravações: parte que segue com uma (própria ou geral) não vai em texto.
  const comGravacao = new Set((roteiro?.partes ?? []).filter((p) => gravacaoFicaAoUsar(p, escolhida.id_voz)).map((p) => p.id));
  const faltam = (semAudio ?? (voz ? partesSemAudioDaVoz(voz, roteiro) : []))
    .filter((p) => !emTexto.has(p.id_parte) && !comGravacao.has(p.id_parte));

  if (escolhida.modo === "pronta" && voz) {
    const avisos = voz.avisos ?? [];
    return (
      <div className="vp-ativ">
        <div className="vp-ativ-voz on vp-aplicada">
          <div className="vp-ativ-voz-topo" style={{ cursor: "default" }}>
            <span className={`vp-avatar tom-${indice % 4}`} aria-hidden>{iniciais(voz.nome)}</span>
            <span className="vp-ativ-voz-nome">
              <b>Voz {nomeCurto(voz.nome)} aplicada<span className="vp-em-uso"><Check size={11} strokeWidth={3} />Em uso</span></b>
              <span className="vp-chips">
                {avisos.map((a) => <span key={a.id_parte} className="vp-chip">{a.titulo} em {emTexto.has(a.id_parte) ? "texto" : "áudio"}</span>)}
                {[...emTexto].filter((id) => !avisos.some((a) => a.id_parte === id))
                  .map((id) => <span key={id} className="vp-chip">{titulo(id)} em texto</span>)}
              </span>
              <small>O agente manda os áudios desta voz a cada resposta. Áudios novos ou corrigidos pela LawChat entram sozinhos.
                {proprias > 0 ? ` As ${proprias} partes que você gravou vão com a sua voz.` : ""}</small>
            </span>
            <button type="button" className="vp-trocar" onClick={aoTrocar}><RefreshCw size={14} />Trocar</button>
          </div>
          <OuvirAudios amostra={voz.amostra} grupos={[{ id: voz.id, nome: "", audios: voz.audios }]} />
        </div>
        {avisos.filter((a) => !emTexto.has(a.id_parte) && Object.keys(a.campos ?? {}).length > 0
          && !(roteiro?.partes ?? []).some((p) => p.id === a.id_parte && p.gravacao && (p.gravacao.origem ?? "propria") === "propria"))
          .map((a) => (
            <p key={a.id_parte} className="vp-dlg-resumo">
              <Check size={14} />
              <span>Os honorários do prompt já ficam iguais ao áudio: <b>{falaDoAviso(a.aviso)}</b>. Os campos da Edição rápida de Prompt
                são preenchidos sozinhos.</span>
            </p>
          ))}
        {faltam.length > 0 && (
          <p className="vp-dlg-resumo vp-dlg-resumo--aviso">
            <Info size={14} />
            <span>{faltam.length === 1 ? "Vai" : "Vão"} em texto (a voz não tem esse áudio): <b>{listaCurta(faltam.map((p) => p.titulo))}</b>. Grave quando quiser pelo roteiro.</span>
          </p>
        )}
      </div>
    );
  }

  // "Vou gravar" não apaga o que já veio de uma voz pronta: cada parte segue com ela até a pessoa gravar a sua.
  const prontasQueSeguem = (roteiro?.partes ?? []).filter((p) => p.ativo && !p.em_texto && p.gravacao?.origem === "pronta");
  const nomesDasProntas = [...new Set(prontasQueSeguem.map((p) => p.gravacao?.voz_nome
    || vozes.vozes.find((v) => v.id === p.gravacao?.id_voz)?.nome || "pronta"))];
  return (
    <div className="vp-ativ">
      <div className="vp-escolha-op on vp-aplicada" style={{ cursor: "default" }}>
        <span className="vp-escolha-ico"><Mic size={18} /></span>
        <span className="vp-escolha-txt">
          <b>Gravar o roteiro com a minha voz</b>
          <small>{total ? `${proprias} de ${total} partes gravadas com a sua voz. ` : ""}
            {prontasQueSeguem.length > 0
              ? `${prontasQueSeguem.length} ${prontasQueSeguem.length === 1 ? "parte segue" : "partes seguem"} com a voz ${listaCurta(nomesDasProntas)} até você gravar a sua. `
              : ""}O agente manda cada gravação assim que você envia, sem mexer no prompt.</small>
        </span>
        <button type="button" className="vp-trocar" onClick={aoTrocar}><RefreshCw size={14} />Trocar</button>
      </div>
    </div>
  );
}
