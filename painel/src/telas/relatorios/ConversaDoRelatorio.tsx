// A conversa que prova um ponto do relatório: a mesma visão de conversa do Placar (Balao), com o que a revisão precisa por
// cima: as mensagens que provam destacadas (com ir e voltar entre elas), o dia e as pausas à vista, os chamados e o contrato no
// lugar em que aconteceram, e onde começa e termina o período do relatório.
import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, ChevronUp, ExternalLink } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Balao } from "@/components/dashboard/CartaoEquipeIA";
import { useRolagemDaConversa } from "@/components/dashboard/conversaAoVivo";
import "@/components/dashboard/inicioNovo.css";
import { api } from "../../api";
import { diaCurto, type Relatorio } from "./tipos";

interface Mensagem { id: string; autor: string; lembrete: boolean; tipo: string; texto: string | null; url_midia: string | null; enviada_em: string | null; falhou: boolean }
interface Resposta { nome: string; link: string; mensagens: Mensagem[]; marcos: { em: string; texto: string }[]; cortada: boolean }
export interface ConversaAberta { lead: string; titulo: string; provas: string[] }

type Linha = { tipo: "dia" | "pausa" | "marco" | "periodo"; texto: string } | { tipo: "msg"; m: Mensagem; prova: number; fora: boolean };
const PAUSA_MS = 2 * 3_600_000;

function pausa(ms: number): string {
  const horas = Math.round(ms / 3_600_000);
  if (horas < 24) return `${horas} h depois`;
  const dias = Math.floor(horas / 24), resto = horas % 24;
  return `${dias} ${dias === 1 ? "dia" : "dias"}${resto ? ` e ${resto} h` : ""} depois`;
}

/** Mensagens, dias, pausas e marcos na ordem em que aconteceram. */
export function montarLinhas(r: Resposta, provas: string[], de: string, ate: string): Linha[] {
  const ini = new Date(`${de}T00:00:00-03:00`).getTime(), fim = new Date(`${ate}T23:59:59.999-03:00`).getTime();
  const linhas: Linha[] = [], marcos = [...r.marcos];
  let dia = "", antes = 0, comecou = false, terminou = false;
  const soltar = (limite: number) => { while (marcos.length && new Date(marcos[0].em).getTime() <= limite) linhas.push({ tipo: "marco", texto: marcos.shift()!.texto }); };
  for (const m of r.mensagens) {
    const quando = m.enviada_em ? new Date(m.enviada_em).getTime() : antes;
    const espera = antes && quando - antes >= PAUSA_MS ? pausa(quando - antes) : "";
    soltar(quando);
    if (!comecou && quando >= ini) { comecou = true; if (antes) linhas.push({ tipo: "periodo", texto: `Começa o período do relatório (${diaCurto(de)})` }); }
    if (!terminou && quando > fim) { terminou = true; linhas.push({ tipo: "periodo", texto: `Fim do período do relatório (${diaCurto(ate)})` }); }
    const hoje = m.enviada_em ? new Date(m.enviada_em).toLocaleDateString("pt-BR", { weekday: "long", day: "2-digit", month: "2-digit" }) : dia;
    if (hoje !== dia) { dia = hoje; linhas.push({ tipo: "dia", texto: espera ? `${hoje} · ${espera}` : hoje }); }
    else if (espera) linhas.push({ tipo: "pausa", texto: espera });
    linhas.push({ tipo: "msg", m, prova: provas.indexOf(m.id), fora: quando < ini || quando > fim });
    antes = quando;
  }
  soltar(Infinity);
  return linhas;
}

export function ConversaDoRelatorio({ relatorio, aberta, aoFechar }: { relatorio: Relatorio; aberta: ConversaAberta; aoFechar: () => void }) {
  const [dados, setDados] = useState<Resposta | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [vez, setVez] = useState(0);
  const caixa = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let vale = true;
    setDados(null); setErro(null); setVez(0);
    api<Resposta>(`/relatorios-atendimento/${relatorio.id}/conversa/${aberta.lead}`)
      .then((r) => { if (vale) setDados(r); }).catch((e: Error) => { if (vale) setErro(e.message); });
    return () => { vale = false; };
  }, [relatorio.id, aberta.lead]);
  const linhas = useMemo(() => (dados ? montarLinhas(dados, aberta.provas, relatorio.de, relatorio.ate) : null), [dados, aberta.provas, relatorio.de, relatorio.ate]);
  // As provas na ordem da conversa (a lista do ponto pode vir em outra), só as que estão nesta conversa.
  const provas = useMemo(() => (linhas ?? []).flatMap((l) => (l.tipo === "msg" && l.prova >= 0 ? [l.m.id] : [])), [linhas]);
  const achar = (id: string) => caixa.current?.querySelector<HTMLElement>(`[data-msg="${id}"]`) ?? null;
  const aoRolar = useRolagemDaConversa(caixa, linhas, () => (provas[0] ? achar(provas[0]) : null));
  const ir = (i: number) => {
    const no = achar(provas[i]);
    if (!no || !caixa.current) return;
    setVez(i);
    caixa.current.scrollTo({ top: Math.max(0, no.offsetTop - caixa.current.clientHeight / 3), behavior: "smooth" });
  };

  return (
    <Dialog open onOpenChange={(aberto) => { if (!aberto) aoFechar(); }}>
      <DialogContent className="lc-eq-dialogo rel-conversa max-w-3xl w-[calc(100vw-24px)] p-0 gap-0 overflow-hidden">
        <div className="lc-eq-dialogo__topo">
          <div className="min-w-0 pr-8">
            <DialogTitle className="lc-eq-dialogo__nome">{dados?.nome ?? "Conversa do lead"}</DialogTitle>
            <DialogDescription className="lc-eq-dialogo__sub">{aberta.titulo}{provas.length ? " · o que prova está destacado" : ""}</DialogDescription>
          </div>
        </div>
        <div className="lc-equipe-chat lc-eq-chat rel-chat" role="log" aria-label="Conversa do lead" tabIndex={0} ref={caixa} onScroll={aoRolar}>
          {erro && <p className="lc-eq-chat__vazio">{erro}</p>}
          {!dados && !erro && <p className="lc-eq-chat__vazio">Carregando a conversa…</p>}
          {dados?.cortada && <p className="rel-chat__linha is-pausa">Conversa longa: aqui estão as últimas 600 mensagens</p>}
          {dados && !dados.mensagens.length && <p className="lc-eq-chat__vazio">Sem mensagens nesta conversa.</p>}
          {linhas?.map((l, i) => (l.tipo !== "msg" ? <p key={i} className={`rel-chat__linha is-${l.tipo}`}><span>{l.texto}</span></p> : (
            <div key={l.m.id} data-msg={l.m.id} className={`rel-chat__msg${l.prova >= 0 ? " is-prova" : ""}${l.fora ? " is-fora" : ""}`}>
              {(l.m.lembrete || l.m.falhou) && <small className="rel-chat__nota">{l.m.falhou ? "não foi entregue" : "lembrete automático"}</small>}
              <Balao m={l.m} />
            </div>
          )))}
        </div>
        <div className="lc-eq-dialogo__rodape">
          {provas.length > 1 ? (
            <span className="rel-provas"><b>{vez + 1} de {provas.length}</b> mensagens que provam
              <button type="button" className="btn sm" disabled={vez === 0} onClick={() => ir(vez - 1)} aria-label="Mensagem anterior que prova"><ChevronUp /></button>
              <button type="button" className="btn sm" disabled={vez >= provas.length - 1} onClick={() => ir(vez + 1)} aria-label="Próxima mensagem que prova"><ChevronDown /></button></span>
          ) : <span className="rel-provas">{dados ? `${dados.mensagens.length} mensagens` : ""}</span>}
          {dados?.link && <a className="btn sm" href={dados.link} target="_blank" rel="noreferrer"><ExternalLink />Abrir no atendimento</a>}
        </div>
      </DialogContent>
    </Dialog>
  );
}
