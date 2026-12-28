// Os três contratos do BPC (dono, 27/12): um para criança, um para adulto e um a rogo. A mesma tela para a ZapSign e o
// TramitaSign, na ativação e na edição do produto. Quem confere o modelo e liga os campos é o servidor.
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, Check, Loader2, RefreshCw, X } from "lucide-react";
import { toast } from "sonner";
import { api, enviar } from "@/api";
import type { Assinador } from "./TramitaSign";
import "./ativacaoGuiada.css";
import "./tramitaSign.css";
import "./contratosPorCaso.css";

type Uso = "crianca" | "adulto" | "a_rogo";
interface Ligacao { variavel: string; campo: string; valor?: string }
interface Testemunha { nome: string; email: string; cpf: string; id_usuario: string }
interface Leitura {
  aplica: boolean; modelos: { id: string; nome: string }[]; pessoas: { id: string; nome: string; email: string }[]; id_usuario: string | null;
  casos: Partial<Record<Uso, { id_modelo: string; nome: string; mapeamento: Ligacao[] }>>; padrao: string | null; testemunhas: Testemunha[];
}
interface Conferido {
  preenche: number; faltam: string[]; em_branco: string[]; de_crianca: boolean; cpf_das_testemunhas: boolean; erros: string[];
  perguntar: { nome: string; rotulo: string; tipo: string; opcoes: string[] }[]; campos: Record<string, string>;
}

const CASOS: { uso: Uso; nome: string; quando: string }[] = [
  { uso: "crianca", nome: "Criança ou adolescente", quando: "Até 17 anos. A mãe, o pai ou o responsável assina." },
  { uso: "adulto", nome: "Adulto", quando: "18 anos ou mais e ele mesmo assina." },
  { uso: "a_rogo", nome: "A rogo", quando: "O adulto não sabe ler ou não consegue assinar, e outra pessoa assina por ele." },
];
const EM_BRANCO = "____________________";
const VAZIA: Testemunha = { nome: "", email: "", cpf: "", id_usuario: "" };
const juntar = (nomes: string[]) => nomes.length < 2 ? nomes.join("") : `${nomes.slice(0, -1).join(", ")} e ${nomes[nomes.length - 1]}`;

/** Produto de BPC: mostra os três campos. Outro produto: mostra a tela de um contrato só (children). */
export function ContratosPorCaso({ provedor, idAtivado, versao = 0, aoSalvo, rodape, solta, children }: {
  provedor: Assinador; idAtivado?: string | null;
  /** Muda quando a lista de modelos da conta foi lida de novo. */
  versao?: number | string;
  aoSalvo: (nome: string, idPrincipal: string) => void | Promise<void>; rodape?: ReactNode;
  /** Fora do passo a passo (o visual vem junto). */
  solta?: boolean; children: ReactNode;
}) {
  const [lido, setLido] = useState<Leitura | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [lendo, setLendo] = useState(true);
  const [ids, setIds] = useState<Record<Uso, string>>({ crianca: "", adulto: "", a_rogo: "" });
  const [conf, setConf] = useState<Partial<Record<Uso, Conferido | { falha: string }>>>({});
  const [ditos, setDitos] = useState<Partial<Record<Uso, Record<string, Ligacao>>>>({});
  const [testemunhas, setTestemunhas] = useState<Testemunha[]>([VAZIA, VAZIA]);
  const [usuario, setUsuario] = useState("");
  const [salvando, setSalvando] = useState(false);
  const [salvo, setSalvo] = useState(false);
  const rota = `/integracoes/contrato-por-caso/${provedor}/${encodeURIComponent(idAtivado ?? "")}`;
  const tramita = provedor === "tramitasign";

  const ler = useCallback(async (manter: boolean) => {
    if (!idAtivado) { setLendo(false); return; }
    setLendo(true); setErro(null);
    try {
      const r = await api<Leitura>(rota);
      setLido(r);
      if (!r.aplica || manter) return;
      setIds({ crianca: r.casos.crianca?.id_modelo ?? "", adulto: r.casos.adulto?.id_modelo ?? "", a_rogo: r.casos.a_rogo?.id_modelo ?? "" });
      setDitos(Object.fromEntries(CASOS.map(({ uso }) => [uso, Object.fromEntries((r.casos[uso]?.mapeamento ?? []).map((l) => [l.variavel, l]))])));
      setTestemunhas([0, 1].map((i) => ({ ...VAZIA, ...r.testemunhas[i] })));
      setUsuario(r.pessoas.some((p) => p.id === r.id_usuario) ? r.id_usuario! : r.pessoas.length === 1 ? r.pessoas[0].id : "");
      setSalvo(Object.keys(r.casos).length > 0);
    } catch (e) { setErro((e as Error).message); } finally { setLendo(false); }
  }, [rota, idAtivado]);
  useEffect(() => { void ler(false); }, [ler, versao]);

  if (!idAtivado || (lido && !lido.aplica)) return <>{children}</>;
  const casca = (tela: ReactNode) => (solta ? <div className="ag-guia cc-solta">{tela}</div> : <>{tela}</>);
  if (!lido) return casca(lendo ? <span className="ag-ok"><span className="ag-giro mini" />Lendo os contratos da sua conta…</span>
    : <div className="ag-erro" role="alert">{erro} <button type="button" className="cc-link" onClick={() => void ler(false)}>Tentar de novo</button></div>);

  const escolhidos = CASOS.filter((c) => ids[c.uso]);
  const varios = new Set(escolhidos.map((c) => ids[c.uso])).size > 1;
  const faltando = CASOS.filter((c) => !ids[c.uso]).map((c) => c.nome);
  const comTestemunhas = varios && !!ids.a_rogo;
  const pedeCpf = comTestemunhas && !!(conf.a_rogo as Conferido | undefined)?.cpf_das_testemunhas;
  const semTestemunhas = comTestemunhas && testemunhas.some((t) => (tramita ? !t.id_usuario : !t.nome.trim() || !t.email.trim()) || (pedeCpf && !t.cpf.trim()));
  const semResposta = escolhidos.some(({ uso }) => ((conf[uso] as Conferido | undefined)?.perguntar ?? []).some((v) => {
    const l = ditos[uso]?.[v.nome];
    return !l?.campo || (l.campo === "@fixo" && !l.valor?.trim());
  }));
  const comProblema = escolhidos.some(({ uso }) => { const c = conf[uso]; return !c || "falha" in c || c.erros.length > 0; });
  const impede = !escolhidos.length ? "Escolha pelo menos um contrato." : semTestemunhas ? "Falta preencher as duas testemunhas do contrato a rogo."
    : tramita && !usuario ? "Falta escolher o responsável pelos contratos." : semResposta ? "Falta dizer de onde vem um campo do contrato." : null;

  const mexeu = () => { setSalvo(false); setErro(null); };
  const salvar = async () => {
    setSalvando(true); setErro(null);
    try {
      const r = await enviar<{ nome: string; aviso_de_assinatura: string | null; nao_trocou?: string | null }>(rota, {
        casos: Object.fromEntries(escolhidos.map(({ uso }) => [uso, { id_modelo: ids[uso],
          mapeamento: ((conf[uso] as Conferido)?.perguntar ?? []).map((v) => ditos[uso]?.[v.nome]).filter(Boolean) }])),
        testemunhas: comTestemunhas ? testemunhas : [], id_usuario: usuario,
      }, "PUT");
      if (r.nao_trocou) toast.warning(`Contratos salvos. ${r.nao_trocou}`);
      else if (r.aviso_de_assinatura) toast.warning(`Contratos salvos. O aviso automático de assinatura não ligou: ${r.aviso_de_assinatura}`);
      else toast.success(varios ? "Contratos salvos" : "Contrato salvo");
      setSalvo(true);
      await aoSalvo(varios ? `${escolhidos.length} contratos (${juntar(escolhidos.map((c) => c.nome.toLowerCase()))})` : r.nome, ids[escolhidos[0].uso]);
    } catch (e) { setErro((e as Error).message); } finally { setSalvando(false); }
  };

  return casca(
    <div className="cc-tela">
      <div className="cc-topo">
        <div><b>Qual contrato a IA manda em cada caso?</b><small>Escolha o modelo de cada um. A IA descobre o caso na conversa.</small></div>
        <button type="button" className="cc-link" disabled={lendo || salvando} onClick={() => void ler(true)}>
          <RefreshCw size={13} className={lendo ? "animate-spin" : ""} />Atualizar modelos</button>
      </div>
      {lido.padrao && !escolhidos.length && <div className="sinc-certo aviso">Hoje este agente usa o contrato padrão do escritório: {lido.padrao}.</div>}
      {CASOS.map(({ uso, nome, quando }) => (
        <Campo key={uso} uso={uso} nome={nome} quando={quando} rota={rota} valor={ids[uso]} modelos={lido.modelos} tramita={tramita} travado={salvando}
          ditos={ditos[uso] ?? {}} aoDizer={(l) => { mexeu(); setDitos((d) => ({ ...d, [uso]: { ...d[uso], [l.variavel]: l } })); }}
          aoEscolher={(v) => { mexeu(); setIds((x) => ({ ...x, [uso]: v })); }}
          aoConferir={(c) => setConf((x) => ({ ...x, [uso]: c }))}>
          {uso === "a_rogo" && comTestemunhas && <div className="cc-testemunhas">
            <b>Quem do escritório assina junto?</b><small>Todo contrato a rogo leva duas testemunhas. Vale para todos os agentes.</small>
            {testemunhas.map((t, i) => {
              const mudar = (p: Partial<Testemunha>) => { mexeu(); setTestemunhas((l) => l.map((x, j) => (j === i ? { ...x, ...p } : x))); };
              return <div key={i} className="cc-testemunha">
                {tramita ? <select className="ts-campo" aria-label={`Testemunha ${i + 1}`} value={t.id_usuario} onChange={(e) => mudar({ id_usuario: e.target.value })}>
                  <option value="">Testemunha {i + 1}…</option>
                  {lido.pessoas.filter((p) => p.id !== testemunhas[1 - i].id_usuario).map((p) => <option key={p.id} value={p.id}>{p.nome}</option>)}
                </select> : <>
                  <input className="ts-campo" aria-label={`Nome completo da testemunha ${i + 1}`} placeholder={`Nome completo da testemunha ${i + 1}`} value={t.nome} onChange={(e) => mudar({ nome: e.target.value })} />
                  <input className="ts-campo" type="email" aria-label={`E-mail da testemunha ${i + 1}`} placeholder="E-mail dela" value={t.email} onChange={(e) => mudar({ email: e.target.value })} />
                </>}
                {pedeCpf && <input className="ts-campo" inputMode="numeric" aria-label={`CPF da testemunha ${i + 1}`} placeholder="CPF dela" value={t.cpf} onChange={(e) => mudar({ cpf: e.target.value })} />}
              </div>;
            })}
          </div>}
        </Campo>
      ))}
      {tramita && lido.pessoas.length > 1 && <label className="cc-responsavel"><b>Responsável pelos contratos</b>
        <select className="ts-campo" value={usuario} onChange={(e) => { mexeu(); setUsuario(e.target.value); }}>
          <option value="">Escolher…</option>{lido.pessoas.map((p) => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select></label>}
      <p className="cc-frase" aria-live="polite">{!escolhidos.length ? "Tem um contrato só? Preencha só o dele: ele vale para todos os casos."
        : !varios ? "Com um contrato só, a IA manda este em todos os casos."
        : faltando.length ? `Sem contrato de ${juntar(faltando.map((n) => `"${n}"`))}, a IA junta os dados e avisa a sua equipe.`
        : "Os três casos têm contrato. A IA manda o certo em cada conversa."}</p>
      {erro && <div className="ag-erro" role="alert">{erro}</div>}
      {salvo ? <div className="salvo8"><Check size={15} /><b>Salvo!</b> Mude algum campo só se quiser trocar.</div>
        : <div className="cc-salvar">
          <button type="button" className="ag-btn verde" disabled={salvando || lendo || !!impede || comProblema} onClick={() => void salvar()}>
            {salvando ? <Loader2 size={15} className="animate-spin" /> : <Check size={15} />}{varios ? "Salvar os contratos" : "Salvar o contrato"}</button>
          {impede && escolhidos.length > 0 && <small>{impede}</small>}
        </div>}
      {rodape}
    </div>,
  );
}

function Campo({ uso, nome, quando, rota, valor, modelos, tramita, travado, ditos, aoDizer, aoEscolher, aoConferir, children }: {
  uso: Uso; nome: string; quando: string; rota: string; valor: string; modelos: Leitura["modelos"]; tramita: boolean; travado: boolean;
  ditos: Record<string, Ligacao>; aoDizer: (l: Ligacao) => void; aoEscolher: (v: string) => void;
  aoConferir: (c: Conferido | { falha: string } | undefined) => void; children?: ReactNode;
}) {
  const [c, setC] = useState<Conferido | { falha: string } | null>(null);
  useEffect(() => {
    setC(null); aoConferir(undefined);
    if (!valor) return;
    let vivo = true;
    const pronto = (r: Conferido | { falha: string }) => { if (vivo) { setC(r); aoConferir(r); } };
    api<Conferido>(`${rota}/conferir?uso=${uso}&id_modelo=${encodeURIComponent(valor)}`).then(pronto, (e: Error) => pronto({ falha: e.message }));
    return () => { vivo = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [valor, uso, rota]);
  // TramitaSign: o lead pode assinar mais de um documento no mesmo link (contrato, procuração…).
  const lista = tramita ? valor.split(",").filter(Boolean) : valor ? [valor] : [];
  const nomeDe = (id: string) => modelos.find((m) => m.id === id)?.nome ?? "Modelo que saiu da sua conta";
  const opcoes = (tirar: string[]) => modelos.filter((m) => !tirar.includes(m.id)).map((m) => <option key={m.id} value={m.id}>{m.nome}</option>);
  const lido = c && !("falha" in c) ? c : null;
  const avisos = !lido ? [] : [
    ...(lido.erros.length ? [`Corrija o modelo antes de salvar: ${lido.erros.join("; ")}`] : []),
    ...(lido.de_crianca ? ["Este modelo tem campos de criança. Confira se é o contrato certo."] : []),
    ...(lido.faltam.length ? [`Falta no modelo: ${juntar(lido.faltam)}.`] : []),
    ...(lido.em_branco.length ? [`Sai em branco: ${juntar(lido.em_branco)}.`] : []),
  ];
  return (
    <section className={`cc-campo ${valor ? "on" : ""}`}>
      <label htmlFor={`cc-${uso}`}><b>{nome}</b><small>{quando}</small></label>
      {tramita && lista.length > 0 && <ul className="cc-docs">{lista.map((id) => <li key={id}><span>{nomeDe(id)}</span>
        <button type="button" aria-label={`Tirar ${nomeDe(id)}`} disabled={travado} onClick={() => aoEscolher(lista.filter((x) => x !== id).join(","))}><X size={14} /></button></li>)}</ul>}
      {tramita ? <select id={`cc-${uso}`} className="ts-campo" value="" disabled={travado} onChange={(e) => e.target.value && aoEscolher([...lista, e.target.value].join(","))}>
        <option value="">{lista.length ? "+ Juntar outro documento (procuração…)" : "Escolher o contrato…"}</option>{opcoes(lista)}</select>
        : <select id={`cc-${uso}`} className="ts-campo" value={valor} disabled={travado} onChange={(e) => aoEscolher(e.target.value)}>
          <option value="">Escolher o contrato…</option>
          {valor && !modelos.some((m) => m.id === valor) && <option value={valor}>{nomeDe(valor)}</option>}{opcoes([])}</select>}
      {valor && !c && <span className="ag-ok"><span className="ag-giro mini" />Conferindo o modelo…</span>}
      {c && "falha" in c && <p className="cc-aviso"><AlertTriangle size={14} />{c.falha}</p>}
      {lido && !avisos.length && <p className="cc-certo"><Check size={14} />{lido.perguntar.length ? "A" : "Pronto: a"} IA preenche {lido.preenche} {lido.preenche === 1 ? "dado" : "dados"}{lido.perguntar.length ? ". Diga de onde vem o resto:" : "."}</p>}
      {avisos.map((a) => <p key={a} className="cc-aviso"><AlertTriangle size={14} />{a}</p>)}
      {lido?.perguntar.map((v) => {
        const l = ditos[v.nome] ?? { variavel: v.nome, campo: "", valor: "" };
        const branco = l.campo === "@fixo" && l.valor === EM_BRANCO;
        const livre = v.tipo === "text" && !v.opcoes.length;
        return <div key={v.nome} className="ts-livre"><label htmlFor={`cc-${uso}-${v.nome}`}>{v.rotulo}</label>
          <select id={`cc-${uso}-${v.nome}`} className="ts-campo" value={branco ? "branco" : l.campo}
            onChange={(e) => aoDizer({ variavel: v.nome, ...(e.target.value === "branco" ? { campo: "@fixo", valor: EM_BRANCO } : { campo: e.target.value, valor: "" }) })}>
            <option value="">De onde vem?</option><option value="@fixo">Sempre o mesmo texto</option>{livre && <option value="branco">Deixar em branco</option>}
            {Object.entries(lido.campos).map(([k, r]) => <option key={k} value={k}>{r}</option>)}
          </select>
          {l.campo === "@fixo" && !branco && (v.opcoes.length
            ? <select className="ts-campo" aria-label={`Valor de ${v.rotulo}`} value={l.valor} onChange={(e) => aoDizer({ ...l, valor: e.target.value })}><option value="">Escolher…</option>{v.opcoes.map((o) => <option key={o}>{o}</option>)}</select>
            : <input className="ts-campo" aria-label={`Valor de ${v.rotulo}`} placeholder="Escreva o texto" value={l.valor} onChange={(e) => aoDizer({ ...l, valor: e.target.value })} />)}
        </div>;
      })}
      {children}
    </section>
  );
}
