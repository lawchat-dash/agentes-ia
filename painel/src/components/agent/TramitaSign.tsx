// TramitaSign (22/12, dono): o segundo assinador de contratos. O escritório usa a ZapSign OU o TramitaSign, nunca os dois.
// O passo a passo é um só para os dois lugares: a ativação do agente (com idAtivado) e a tela Integrações (contrato padrão).
import { useCallback, useEffect, useState } from "react";
import { Check, ExternalLink, FileText, KeyRound, Loader2, RefreshCw, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { api, enviar } from "@/api";
import { DemoAnimada } from "@/components/common/DemoAnimada";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import tramitaLogo from "@/assets/tramitasign-logo.png";
import { temaDoGuia } from "./AtivacaoGuiada";
import { ContratosPorCaso } from "./ContratosPorCaso";
import "./ativacaoGuiada.css";
import "./tramitaSign.css";

export type Assinador = "zapsign" | "tramitasign";
export const NOME_ASSINADOR: Record<Assinador, string> = { zapsign: "ZapSign", tramitasign: "TramitaSign" };
const PAGINA_CHAVES = "https://planilha.tramitacaointeligente.com.br/api/chaves";
const LARANJA: [string, string] = ["#E08A3C", "#C2571F"];     // a cor da Tramitação, em qualquer produto (dono, 22/12)

interface Ligacao { variavel: string; campo: string; valor?: string | null }
interface ModeloSalvo { id_modelo: string; nome: string; casos?: Record<string, unknown>; mapeamento?: Ligacao[] }
interface Contrato { modelo: ModeloSalvo | null; padrao: ModeloSalvo | null; id_usuario: string | null }
interface Livre { nome: string; rotulo: string; tipo: string; opcoes: string[]; campo: string | null }
interface Campos { livres: Livre[]; do_cliente: { nome: string; rotulo: string; campo: string | null }[]; erros: string[]; campos: Record<string, string> }

/** Qual assinador o escritório usa e o que cada um já tem. */
export function useAssinador(idAtivado?: string | null) {
  const [estado, setEstado] = useState<{ assinador: Assinador; zapsign: any; tramitasign: any; modelo: string | null } | null>(null);
  const recarregar = useCallback(async () => {
    try {
      const r = await api<{ integracoes: Record<string, any>; assinador?: Assinador }>("/integracoes");
      const tramita = r?.integracoes?.tramitasign ?? null;
      let modelo: string | null = null;
      if (tramita?.tem_segredo) {
        const c = await api<Contrato>(`/integracoes/tramitasign/contrato${idAtivado ? `?id_ativado=${encodeURIComponent(idAtivado)}` : ""}`).catch(() => null);
        modelo = c?.modelo?.casos ? `${Object.keys(c.modelo.casos).length} contratos, um para cada caso` : c?.modelo?.nome ?? c?.padrao?.nome ?? null;
      }
      setEstado({ assinador: r?.assinador ?? "zapsign", zapsign: r?.integracoes?.zapsign ?? null, tramitasign: tramita, modelo });
    } catch { /* sem leitura: a tela segue como estava, com a ZapSign */ }
  }, [idAtivado]);
  useEffect(() => { void recarregar(); }, [recarregar]);
  return {
    assinador: estado?.assinador ?? "zapsign" as Assinador, carregado: !!estado, recarregar,
    zapConectada: estado?.zapsign?.situacao === "ok" && !!estado?.zapsign?.tem_segredo,
    tramitaConectada: !!estado?.tramitasign?.tem_segredo, tramitaModelo: estado?.modelo ?? null,
  };
}

/** Passa a usar o outro assinador (um desliga o outro). Devolve se trocou. */
export async function trocarAssinador(para: Assinador): Promise<boolean> {
  const de: Assinador = para === "zapsign" ? "tramitasign" : "zapsign";
  if (!window.confirm(`Usar o ${NOME_ASSINADOR[para]} em todos os agentes?\n\nOs próximos contratos saem por ele e o ${NOME_ASSINADOR[de]} é desligado. Os contratos já enviados continuam valendo onde estão.`)) return false;
  try {
    await enviar("/integracoes/assinador", { assinador: para }, "PUT");
    toast.success(`Contratos agora pelo ${NOME_ASSINADOR[para]}`);
    return true;
  } catch (e) {
    toast.error((e as Error).message);
    return false;
  }
}

const PERMISSOES = [["Clientes", "Leitura e edição"], ["Documentos e modelos", "Leitura e edição"], ["Assinaturas", "Leitura e edição"], ["Usuários e permissões", "Leitura"], ["Webhooks", "Leitura e edição"]];
const VARIAVEIS = [["cliente_nome", "Nome"], ["cliente_endereco", "Endereço"], ["cliente_estado_civil", "Estado civil"]];
const PARTES = ["Preparar os modelos", "Criar a chave", "Conectar e conferir"];

export function GuiaTramitaSignPopup({ aberto, aoFechar, idAtivado, nomeProduto, aoSalvo }: {
  aberto: boolean; aoFechar: () => void; idAtivado?: string | null; nomeProduto?: string; aoSalvo: (nomeModelo: string) => void;
}) {
  const [parte, setParte] = useState(0);
  return (
    <Dialog open={aberto} onOpenChange={(o) => { if (!o) aoFechar(); }}>
      <DialogContent className="flex max-h-[92vh] w-[calc(100vw-24px)] max-w-[980px] flex-col gap-0 overflow-hidden p-0">
        <DialogTitle className="sr-only">Conectar o TramitaSign</DialogTitle>
        <DialogDescription className="sr-only">Passo a passo em 3 partes: preparar os modelos, criar a chave de acesso, conectar e conferir.</DialogDescription>
        <div className="ag-guia ag-popup ts-popup" style={temaDoGuia(LARANJA)}>
          <nav className="ag-popup-nav" aria-label="Partes do TramitaSign">
            <span className="ag-popup-marca"><img src={tramitaLogo} alt="" />TramitaSign</span>
            {PARTES.map((nome, i) => (
              <button key={nome} type="button" className={`ag-passo clica ${i === parte ? "agora" : i < parte ? "feito" : ""}`} aria-current={i === parte ? "step" : undefined} onClick={() => setParte(i)}>
                <span className="ag-passo-n">{i < parte ? <Check size={11} strokeWidth={3} /> : i + 1}</span>{nome}
              </button>
            ))}
          </nav>
          <div className="ag-popup-corpo" key={parte}>
            {parte === 0 ? <Modelos /> : parte === 1 ? <CriarChave /> : <Conectar idAtivado={idAtivado} nomeProduto={nomeProduto} aoSalvo={aoSalvo} />}
          </div>
          <div className="ag-popup-rodape">
            <button type="button" className="ag-btn borda peq" onClick={() => (parte ? setParte(parte - 1) : aoFechar())}>{parte ? "Anterior" : "Fechar"}</button>
            <span className="dica">{["Já tem os modelos prontos? Pode seguir.", "A chave aparece uma vez só: copie antes de sair da página.", "Ao salvar, os contratos passam a sair pelo TramitaSign."][parte]}</span>
            <span className="sp" />
            {parte < 2 && <button type="button" className="ag-btn verde peq" onClick={() => setParte(parte + 1)}>Próxima parte</button>}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function Cartao({ titulo, sub, children }: { titulo: string; sub: string; children: React.ReactNode }) {
  return (
    <section className="ag-cartao ts-cartao">
      <header className="ag-cab"><div><h3>{titulo}</h3><p>{sub}</p></div></header>
      <div className="ag-corpo">{children}</div>
    </section>
  );
}

function Modelos() {
  const copiar = (t: string) => void navigator.clipboard?.writeText(t).then(() => toast.success(`${t} copiado`), () => toast.error("Não deu para copiar. Selecione e copie à mão."));
  return (
    <Cartao titulo="Prepare os modelos no TramitaSign" sub="Um modelo para cada documento que o lead assina: contrato, procuração, declaração…">
      <DemoAnimada nome="etapa-08-0-modelo-tramitasign" alt="Como preparar o modelo no TramitaSign: colar o contrato, clicar em Transformar em modelo, conferir as variáveis e repetir com os outros documentos." />
      <ol className="ts-passos ts-depois">
        <li>No TramitaSign, abra <b>Documentos</b>, crie um documento e <b>cole o texto</b> do seu contrato.</li>
        <li>Clique em <b>Transformar em modelo</b>. O TramitaSign troca os dados do cliente por <b>variáveis</b> e cria o modelo.</li>
        <li>Confira se cada dado virou variável. Se faltar alguma, escreva no lugar do dado:
          <div className="chaves8 ts-vars">{VARIAVEIS.map(([v, r]) => <button key={v} type="button" className="ch8" onClick={() => copiar(`{{ ${v} }}`)}><code>{`{{ ${v} }}`}</code><span>{r}</span></button>)}</div>
          <small>São exemplos. O editor do TramitaSign mostra as outras (CPF, profissão, CEP…).</small></li>
        <li>Faça o mesmo nos outros documentos. O lead assina todos em <b>um link só</b>.</li>
      </ol>
      <div className="alerta8"><span className="al-ic">!</span><div><b>Precisa de plano pago</b><span>A ligação com outros sistemas só funciona a partir do plano Essencial do TramitaSign.</span></div></div>
    </Cartao>
  );
}

function CriarChave() {
  return (
    <Cartao titulo="Crie a chave de acesso" sub="É ela que deixa a LawChat gerar o contrato na sua conta.">
      <DemoAnimada nome="etapa-08-7-pegar-chave-tramitasign" alt="Como gerar a chave no TramitaSign: Gerar nova chave, dar o nome LawChat, marcar as 5 permissões, gerar e copiar." />
      <ol className="ts-passos ts-depois">
        <li>Entre no TramitaSign como <b>administrador</b> e abra a página de chaves.
          <div><a className="ag-btn verde peq" href={PAGINA_CHAVES} target="_blank" rel="noreferrer"><ExternalLink size={13} />Abrir a página de chaves</a></div></li>
        <li>Clique em <b>Gerar nova chave</b> e dê o nome <b>LawChat</b>. Deixe a validade em branco.</li>
        <li>Deixe <b>Acesso total</b> desligado e marque só estas cinco áreas:
          <ul className="ts-perm">{PERMISSOES.map(([a, n]) => <li key={a}><Check size={13} /><b>{a}</b><span>{n}</span></li>)}</ul></li>
        <li>Clique em <b>Gerar chave</b>, copie e siga para a próxima parte.</li>
      </ol>
      <div className="alerta8"><span className="al-ic">!</span><div><b>Quem cria precisa continuar administrador</b><span>Se essa pessoa sair ou perder o acesso, a chave para e os contratos também.</span></div></div>
    </Cartao>
  );
}

function Conectar({ idAtivado, nomeProduto, aoSalvo }: { idAtivado?: string | null; nomeProduto?: string; aoSalvo: (nome: string) => void }) {
  const [final, setFinal] = useState<string | null>(null);
  const [chave, setChave] = useState("");
  const [lista, setLista] = useState<{ modelos: { id: string; nome: string }[]; usuarios: { id: string; nome: string; email: string }[] } | null>(null);
  const [escolhidos, setEscolhidos] = useState<string[]>([]);
  const [usuario, setUsuario] = useState("");
  const [campos, setCampos] = useState<Campos | null>(null);
  const [ligacoes, setLigacoes] = useState<Record<string, { campo: string; valor: string }>>({});
  const [ocupado, setOcupado] = useState<"" | "chave" | "campos" | "salvar">("");
  const [erro, setErro] = useState<string | null>(null);
  const alvo = idAtivado ? `?id_ativado=${encodeURIComponent(idAtivado)}` : "";

  const buscar = useCallback(async () => {
    const [l, salvo] = await Promise.all([api<NonNullable<typeof lista>>("/integracoes/tramitasign/modelos"), api<Contrato>(`/integracoes/tramitasign/contrato${alvo}`)]);
    const atual = salvo.modelo ?? salvo.padrao;
    setLista(l);
    setUsuario((u) => (l.usuarios.some((x) => x.id === u) && u) || (l.usuarios.some((x) => x.id === salvo.id_usuario) ? salvo.id_usuario! : l.usuarios.length === 1 ? l.usuarios[0].id : ""));
    // Trocar a chave não perde o que já estava marcado, se ainda existir na conta.
    const existe = (id: string) => l.modelos.some((m) => m.id === id);
    setEscolhidos((e) => (e.some(existe) ? e.filter(existe) : (atual?.id_modelo ?? "").split(",").filter(existe)));
    setLigacoes((x) => ({ ...Object.fromEntries((atual?.mapeamento ?? []).map((m) => [m.variavel, { campo: m.campo, valor: m.valor ?? "" }])), ...x }));
  }, [alvo]);

  // Chave já salva na conta: lê os modelos sozinho.
  useEffect(() => {
    let vivo = true;
    setOcupado("chave");
    api<{ integracoes: Record<string, any> }>("/integracoes").then(async (r) => {
      const t = r?.integracoes?.tramitasign;
      if (!vivo || !t?.tem_segredo) return;
      setFinal(t.final_segredo ?? "…");
      await buscar();
    }).catch((e) => vivo && setErro(e.message)).finally(() => vivo && setOcupado(""));
    return () => { vivo = false; };
  }, [buscar]);

  // O que os modelos escolhidos pedem (a resposta de uma escolha antiga não vale mais).
  const ids = escolhidos.join(",");
  useEffect(() => {
    setCampos(null);
    if (!ids) return;
    let vivo = true;
    setOcupado("campos"); setErro(null);
    api<Campos>(`/integracoes/tramitasign/modelos?ids=${ids}`).then((c) => {
      if (!vivo) return;
      setCampos(c);
      setLigacoes((x) => ({ ...Object.fromEntries(c.livres.filter((v) => v.campo).map((v) => [v.nome, { campo: v.campo!, valor: "" }])), ...x }));
    }).catch((e) => vivo && setErro(e.message)).finally(() => vivo && setOcupado(""));
    return () => { vivo = false; };
  }, [ids]);

  const conectar = async () => {
    setOcupado("chave"); setErro(null);
    try {
      const r = await enviar<{ final_segredo: string }>("/integracoes/tramitasign", { token: chave.trim() }, "PUT");
      setChave(""); setFinal(r.final_segredo);
      await buscar();
    } catch (e) { setErro((e as Error).message); } finally { setOcupado(""); }
  };
  const remover = async () => {
    if (!window.confirm("Remover a chave do TramitaSign? Os contratos param de sair por ele.")) return;
    try {
      await enviar("/integracoes/tramitasign/token", {}, "DELETE");
      setFinal(null); setLista(null); setEscolhidos([]);
      toast.success("Chave removida");
    } catch (e) { setErro((e as Error).message); }
  };
  const falta = (v: Livre) => { const l = ligacoes[v.nome]; return !l?.campo || (l.campo === "@fixo" && !l.valor.trim()); };
  const semColeta = (campos?.do_cliente ?? []).filter((v) => !v.campo);
  const pronto = !!campos && !campos.erros.length && !!usuario && !campos.livres.some(falta);
  const salvar = async () => {
    setOcupado("salvar"); setErro(null);
    try {
      const r = await enviar<{ modelo: ModeloSalvo; aviso_de_assinatura: string | null; nao_trocou?: string | null }>(`/integracoes/tramitasign/contrato${alvo}`, {
        ids_modelos: escolhidos, id_usuario: usuario,
        mapeamento: campos!.livres.map((v) => ({ variavel: v.nome, campo: ligacoes[v.nome].campo, valor: ligacoes[v.nome].campo === "@fixo" ? ligacoes[v.nome].valor.trim() : null })),
      }, "PUT");
      if (r.nao_trocou) toast.warning(`Contrato salvo. ${r.nao_trocou}`);
      else if (r.aviso_de_assinatura) toast.warning(`Contrato salvo. O aviso automático de assinatura não ligou: ${r.aviso_de_assinatura} A IA confere a cada 30 minutos.`);
      else toast.success("Contrato salvo", { description: "Os próximos contratos saem pelo TramitaSign." });
      aoSalvo(r.modelo.nome);
    } catch (e) { setErro((e as Error).message); } finally { setOcupado(""); }
  };
  const girando = <Loader2 size={15} className="animate-spin" />;

  return (
    <Cartao titulo="Conecte e confira" sub={nomeProduto ? `O contrato que o agente ${nomeProduto} manda para o lead.` : "O contrato padrão do escritório: vale para todo agente sem contrato próprio."}>
      {erro && <div className="ag-erro" role="alert">{erro}</div>}
      <div className="fluxo8">
        <div className={`f8 ${lista ? "feito" : "agora"}`}><span className="ag-n">{lista ? "✓" : "1"}</span><div className="f8-c">
          <b>{final ? "Chave conectada" : "Cole a chave de acesso"}</b>
          <small>{final ? `Termina em ${final}. Cole outra só se quiser trocar.` : "A que você criou na parte 2. Ela fica guardada no cofre e não aparece mais."}</small>
          <div className="tokrow">
            <input type="password" autoComplete="off" aria-label="Chave de acesso do TramitaSign" value={chave} onChange={(e) => setChave(e.target.value)} placeholder={final ? "Nova chave" : "Cole a chave aqui"} />
            <button type="button" className="ag-btn verde" disabled={!!ocupado || chave.trim().length < 8} onClick={() => void conectar()}>{ocupado === "chave" ? girando : <KeyRound size={15} />}Conectar</button>
          </div>
          {final && <div className="ts-acoes">
            <button type="button" className="tok-remover ts-neutro" disabled={!!ocupado} onClick={() => { setErro(null); setOcupado("chave"); void buscar().catch((e) => setErro(e.message)).finally(() => setOcupado("")); }}><RefreshCw size={13} />Atualizar modelos</button>
            <button type="button" className="tok-remover" disabled={!!ocupado} onClick={() => void remover()}><Trash2 size={13} />Remover chave</button>
          </div>}
        </div></div>

        <ContratosPorCaso provedor="tramitasign" idAtivado={lista ? idAtivado : null} versao={final ?? ""} aoSalvo={(nome) => aoSalvo(nome)}>
        <div className={`f8 ${!lista ? "espera" : escolhidos.length ? "feito" : "agora"}`}><span className="ag-n">{escolhidos.length ? "✓" : "2"}</span><div className="f8-c">
          <b>Escolha o que o lead assina</b><small>Marque na ordem em que os documentos devem aparecer.</small>
          {!lista ? <div className="vazio8">Aparece depois de conectar a chave</div>
            : !lista.modelos.length ? <div className="vazio8">Nenhum modelo nesta conta. Crie na parte 1 e clique em Atualizar modelos.</div>
            : <div className="mods8">{lista.modelos.map((m) => {
              const n = escolhidos.indexOf(m.id);
              return <button key={m.id} type="button" role="checkbox" aria-checked={n >= 0} className={`mod8 ${n >= 0 ? "on" : ""}`} disabled={ocupado === "salvar" || ocupado === "chave"}
                onClick={() => setEscolhidos((e) => (e.includes(m.id) ? e.filter((x) => x !== m.id) : [...e, m.id]))}>
                <span className="ts-ordem">{n >= 0 ? n + 1 : ""}</span><FileText size={16} /><div><b>{m.nome}</b></div></button>;
            })}</div>}
        </div></div>

        <div className={`f8 ${!lista ? "espera" : usuario ? "feito" : "agora"}`}><span className="ag-n">{usuario ? "✓" : "3"}</span><div className="f8-c">
          <b>Quem é o responsável</b><small>A pessoa do escritório que aparece como dona dos contratos.</small>
          <select className="ts-campo" aria-label="Responsável" disabled={!lista} value={usuario} onChange={(e) => setUsuario(e.target.value)}>
            <option value="">Escolher…</option>
            {lista?.usuarios.map((u) => <option key={u.id} value={u.id}>{u.nome}{u.email && u.email !== u.nome ? ` · ${u.email}` : ""}</option>)}
          </select>
        </div></div>

        <div className={`f8 ${campos ? "agora" : "espera"}`}><span className="ag-n">4</span><div className="f8-c">
          <b>Confira e salve</b>
          {ocupado === "campos" && <span className="ag-ok"><span className="ag-giro mini" />Lendo os modelos…</span>}
          {!campos && ocupado !== "campos" && <small>Aparece depois de escolher os modelos.</small>}
          {campos && <>
            {campos.erros.length > 0 && <div className="ag-erro">Corrija no TramitaSign antes de salvar: {campos.erros.join("; ")}</div>}
            {campos.do_cliente.length > 0 && <div className="conf8g">{campos.do_cliente.map((v) => (
              <span key={v.nome} className={v.campo ? "" : "falta"}><code>{v.rotulo}</code><i>→</i>{v.campo ? <>a IA preenche<Check size={12} /></> : "sai em branco"}</span>
            ))}</div>}
            {semColeta.length > 0 && <div className="sinc-certo aviso">A IA não pergunta {semColeta.map((v) => v.rotulo).join(", ")}. Se o cadastro do cliente não tiver, sai em branco.</div>}
            {campos.livres.map((v) => {
              const l = ligacoes[v.nome] ?? { campo: "", valor: "" };
              const mudar = (x: Partial<typeof l>) => setLigacoes((a) => ({ ...a, [v.nome]: { ...l, ...x } }));
              return <div key={v.nome} className="ts-livre"><label htmlFor={`ts-${v.nome}`}>{v.rotulo}</label>
                <select id={`ts-${v.nome}`} className="ts-campo" value={l.campo} onChange={(e) => mudar({ campo: e.target.value })}>
                  <option value="">De onde vem?</option>
                  {Object.entries(campos.campos).map(([k, r]) => <option key={k} value={k}>{k === "@fixo" ? "Sempre o mesmo texto" : r}</option>)}
                </select>
                {l.campo === "@fixo" && (v.opcoes.length
                  ? <select className="ts-campo" aria-label={`Valor de ${v.rotulo}`} value={l.valor} onChange={(e) => mudar({ valor: e.target.value })}><option value="">Escolher…</option>{v.opcoes.map((o) => <option key={o}>{o}</option>)}</select>
                  : <input className="ts-campo" aria-label={`Valor de ${v.rotulo}`} value={l.valor} placeholder="Escreva o texto" onChange={(e) => mudar({ valor: e.target.value })} />)}
              </div>;
            })}
            <button type="button" className="ag-btn verde" disabled={!pronto || !!ocupado} onClick={() => void salvar()}>{ocupado === "salvar" ? girando : <Check size={15} />}Salvar e usar o TramitaSign</button>
          </>}
        </div></div>
        </ContratosPorCaso>
      </div>
    </Cartao>
  );
}
