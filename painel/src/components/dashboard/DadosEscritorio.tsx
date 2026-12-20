// Dados do escritório: informações da firma guardadas uma vez e aplicadas a todos os agentes
// (GET/PUT /api/escritorio/dados, app/gestao/rotas_dados_escritorio.py). Na ativação, cada campo preenche os {{...}}
// do prompt que pedem a mesma coisa. Abre pelo passo "Dados do escritório" do Início e por Ajustes › Dados do escritório.
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Building2, RotateCcw, Save, Trash2 } from "lucide-react";
import { api, enviar } from "@/api";
import { Cabecalho, Carregando, Modal, useAcao, useAvisar } from "@/componentes/ui";

export interface CampoDados { chave: string; rotulo: string; ajuda: string; exemplo: string; preenche: string[] }
export interface RespostaDados {
  campos: CampoDados[]; valores: Record<string, string>; preenchido: boolean;
  /** Campos que o escritório marcou como "Não tenho" (saem dos agentes). */
  nao_tem?: string[];
  /** Ao salvar: quantos agentes já existentes receberam os dados novos. */
  agentes_atualizados?: number;
  /** Ao salvar: campos que o servidor recusou (CNPJ que não confere, texto de modelo). Os outros foram salvos. */
  alertas?: { campo: string; motivo: string }[];
}

/** Lê os dados do escritório (para a ativação preencher os {{...}}). Falha = sem dados (a ativação segue normal). */
export async function lerDadosDoEscritorio(): Promise<RespostaDados | null> {
  try {
    return await api<RespostaDados>("/escritorio/dados");
  } catch {
    return null;
  }
}

export function useDados() {
  const [dados, setDados] = useState<RespostaDados | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [valores, setValores] = useState<Record<string, string>>({});
  const [naoTem, setNaoTem] = useState<string[]>([]);
  useEffect(() => {
    let vivo = true;
    api<RespostaDados>("/escritorio/dados")
      .then((r) => { if (vivo) { setDados(r); setValores(r.valores ?? {}); setNaoTem(r.nao_tem ?? []); } })
      .catch((e) => { if (vivo) setErro((e as Error).message); });
    return () => { vivo = false; };
  }, []);
  const salvar = async () => {
    const r = await enviar<RespostaDados>("/escritorio/dados", { valores, nao_tem: naoTem }, "PUT");
    const recusados = r.alertas ?? [];
    // O recusado continua escrito no campo, para corrigir: antes ele sumia e a tela só dizia "salvos".
    setValores({ ...(r.valores ?? valores), ...Object.fromEntries(recusados.map((a) => [a.campo, valores[a.campo] ?? ""])) });
    recusados.forEach((a) => toast.error(`${r.campos?.find((c) => c.chave === a.campo)?.rotulo ?? a.campo} não foi salvo`, {
      id: `dados-recusado:${a.campo}`, description: `Motivo: ${a.motivo}. Corrija e salve de novo.`, duration: 10000 }));
    setNaoTem(r.nao_tem ?? naoTem);
    return r;
  };
  return { dados, erro, valores, setValores, naoTem, setNaoTem, salvar };
}

export const mensagemSalvo = (r: RespostaDados) => r.alertas?.length ? "Os outros dados foram salvos." : r.agentes_atualizados
  ? `Dados salvos e levados ${r.agentes_atualizados === 1 ? "ao agente" : `aos ${r.agentes_atualizados} agentes`} que você já tem.`
  : "Dados do escritório salvos.";

type PropsCampos = {
  campos: CampoDados[]; valores: Record<string, string>; mudar: (k: string, v: string) => void;
  naoTem: string[]; setNaoTem: (f: (x: string[]) => string[]) => void;
};

export function Campos({ campos, valores, mudar, naoTem, setNaoTem }: PropsCampos) {
  const usados = campos.filter((c) => !naoTem.includes(c.chave));
  const tirados = campos.filter((c) => naoTem.includes(c.chave));
  const tirar = (c: CampoDados) => { mudar(c.chave, ""); setNaoTem((x) => [...x, c.chave]); };
  const voltar = (c: CampoDados) => setNaoTem((x) => x.filter((k) => k !== c.chave));
  return (
    <>
      <div className="dados-esc-lista">
        {usados.map((c) => (
          <div key={c.chave} className="dados-esc-linha">
            <label className="dados-esc-rotulo" htmlFor={`dados-${c.chave}`}>
              <b>{c.rotulo}{c.chave === "nome" && <em className="dados-esc-obrig"> obrigatório</em>}</b>
              <small>{c.ajuda}</small>
            </label>
            <div className="dados-esc-campo">
              <input id={`dados-${c.chave}`} className="inp" value={valores[c.chave] ?? ""} placeholder={c.exemplo ? `Ex.: ${c.exemplo}` : ""}
                maxLength={300} onChange={(e) => mudar(c.chave, e.target.value)} />
              {c.chave !== "nome" && (
                <button type="button" className="dados-esc-tirar" onClick={() => tirar(c)}
                  title={`Não tenho ${c.rotulo.replace(/ \(opcional\)$/, "")}: sai dos agentes`} aria-label={`Não tenho: ${c.rotulo}`}>
                  <Trash2 size={15} /><span>Não tenho</span>
                </button>
              )}
            </div>
          </div>
        ))}
      </div>
      {tirados.length > 0 && (
        <div className="dados-esc-tirados">
          <b>O escritório não tem</b>
          <small>Estes dados saem dos agentes: a IA não fala deles e não pede para preencher.</small>
          <div className="dados-esc-chips">
            {tirados.map((c) => (
              <button key={c.chave} type="button" className="dados-esc-chip" onClick={() => voltar(c)} title="Voltar a preencher">
                {c.rotulo.replace(/ \(opcional\)$/, "")} <RotateCcw size={13} />
              </button>
            ))}
          </div>
        </div>
      )}
    </>
  );
}

export const ESTILO_DADOS = `
.dados-esc-lista { display: flex; flex-direction: column; border: 1px solid var(--line, #E2E9E4); border-radius: 12px; overflow: hidden; }
.dados-esc-linha { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr); gap: 14px; align-items: center;
  padding: 10px 14px; border-top: 1px solid var(--line, #E2E9E4); background: #fff; }
.dados-esc-campo { display: flex; align-items: center; gap: 8px; min-width: 0; }
.dados-esc-campo .inp { flex: 1; min-width: 0; }
.dados-esc-tirar { flex: none; display: inline-flex; align-items: center; gap: 5px; height: 36px; padding: 0 10px; border: 1px solid transparent;
  border-radius: 10px; background: none; color: #98A2B3; font-size: 12px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.dados-esc-tirar:hover { color: #B42318; background: #FEF3F2; border-color: #FECDCA; }
.dados-esc-tirados { margin-top: 12px; padding: 12px 14px; border-radius: 12px; border: 1px dashed #D0D5DD; background: #F9FAFB;
  display: flex; flex-direction: column; gap: 4px; }
.dados-esc-tirados b { font-size: 13px; color: #344054; }
.dados-esc-tirados small { font-size: 12px; color: #667085; }
.dados-esc-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.dados-esc-chip { display: inline-flex; align-items: center; gap: 6px; padding: 5px 10px; border-radius: 99px; border: 1px solid #E4E7EC;
  background: #fff; color: #475467; font-size: 12.5px; font-weight: 600; cursor: pointer; text-decoration: line-through; text-decoration-color: #D0D5DD; }
.dados-esc-chip:hover { color: #05662A; border-color: #A7DDB5; text-decoration: none; }
.dados-esc-linha:first-child { border-top: 0; }
.dados-esc-rotulo { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.dados-esc-rotulo b { font-size: 13.5px; color: #101828; }
.dados-esc-rotulo small { font-size: 12px; color: #667085; }
.dados-esc-obrig { font-style: normal; font-weight: 600; font-size: 10.5px; color: #00852A; margin-left: 6px; text-transform: uppercase; letter-spacing: .04em; }
.dados-esc-intro { display: flex; gap: 10px; align-items: flex-start; padding: 12px 14px; border-radius: 12px; background: #F2FBF4;
  border: 1px solid #CDEFD6; color: #0B5E27; font-size: 13px; line-height: 1.5; margin-bottom: 12px; }
.dados-esc-intro svg { flex: none; margin-top: 2px; }
@media (max-width: 640px) { .dados-esc-linha { grid-template-columns: 1fr; gap: 6px; } .dados-esc-tirar span { display: none; } }
`;

function Intro() {
  return (
    <div className="dados-esc-intro"><Building2 size={16} aria-hidden />
      <span>Preencha uma vez. Estes dados valem para <b>todos os agentes</b>, inclusive os que já estão ligados: ao salvar, eles passam a usar
        os dados novos. Não tem algum? Clique em <b>Não tenho</b> e ele sai dos agentes.</span>
    </div>
  );
}

/** Pop-up (Início › Primeiros passos). */
export function ModalDadosEscritorio({ aoFechar, aoSalvar }: { aoFechar: () => void; aoSalvar?: () => void }) {
  const { dados, erro, valores, setValores, naoTem, setNaoTem, salvar: gravar } = useDados();
  const { ocupado, executar } = useAcao();
  const avisar = useAvisar();
  const salvar = () => executar(async () => {
    const r = await gravar();
    avisar(mensagemSalvo(r));
    aoSalvar?.();
    if (!r.alertas?.length) aoFechar();   // campo recusado: continua aberto para corrigir
  });
  return (
    <Modal titulo="Dados do escritório" texto="Informações da firma aplicadas a todos os agentes." aoFechar={aoFechar} largura={760}
      rodape={<><button type="button" className="btn" onClick={aoFechar}>Depois</button><span className="sp" />
        <button type="button" className="btn pri" disabled={ocupado || !dados || !(valores.nome ?? "").trim()} onClick={salvar}><Save />Salvar dados</button></>}>
      <style>{ESTILO_DADOS}</style>
      <Intro />
      {!dados ? <Carregando erro={erro} /> : <Campos campos={dados.campos} valores={valores} mudar={(k, v) => setValores((x) => ({ ...x, [k]: v }))}
        naoTem={naoTem} setNaoTem={setNaoTem} />}
    </Modal>
  );
}

/** Tela de Ajustes › Dados do escritório (mesmo formulário). */
export function TelaDadosEscritorio() {
  const { dados, erro, valores, setValores, naoTem, setNaoTem, salvar } = useDados();
  const { ocupado, executar } = useAcao();
  const avisar = useAvisar();
  return (
    <div className="stack">
      <style>{ESTILO_DADOS}</style>
      <Cabecalho eyebrow="Ajustes" titulo="Dados do escritório" texto="Informações da firma aplicadas a todos os agentes." />
      <div className="panel" style={{ padding: 16 }}>
        <Intro />
        {!dados ? <Carregando erro={erro} /> : (
          <>
            <Campos campos={dados.campos} valores={valores} mudar={(k, v) => setValores((x) => ({ ...x, [k]: v }))}
              naoTem={naoTem} setNaoTem={setNaoTem} />
            <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 14 }}>
              <button type="button" className="btn pri" disabled={ocupado || !(valores.nome ?? "").trim()}
                onClick={() => executar(async () => { avisar(mensagemSalvo(await salvar())); })}>
                <Save />Salvar dados do escritório
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
