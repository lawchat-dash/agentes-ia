import { useCallback, useEffect, useRef, useState } from "react";
import { Ban, Check, ChevronDown, Clock, RefreshCw, RotateCcw, X, type LucideIcon } from "lucide-react";
import { api, quando } from "../../api";
import { Alerta, Carregando, Vazio, useAcao, useAvisar, useConfirmar } from "../../componentes/ui";
import { IconeEvento } from "./icones";
import { Copiar, Json, Quadro, RespostaDoSistema, Rodape } from "./pecas";
import { hostDe, type Envio, type EnvioCompleto, type Numeros, type Resultado, type TelaWebhooks, type WebhookSalvo } from "./tipos";

interface Pagina { envios: Envio[]; mais: boolean; numeros: Numeros; a_reenviar: number }
type Filtro = "todos" | "enviados" | "falharam" | "na_fila" | "testes";
const FILTROS: [Filtro, string][] = [["todos", "Todos"], ["enviados", "Enviados"], ["falharam", "Falharam"], ["na_fila", "Na fila"], ["testes", "Testes"]];
const SINAL: Record<string, LucideIcon> = { ok: Check, bad: X, info: Clock, warn: RefreshCw };
const ATUALIZAR_MS = 8000;

function situacaoDo(e: Envio, falhando: boolean): { rotulo: string; tom: string; detalhe: string } {
  if (e.situacao === "enviado") return { rotulo: "Enviado", tom: "ok", detalhe: e.status ? `resposta ${e.status}` : "" };
  if (e.situacao === "falhou") return { rotulo: "Falhou", tom: "bad", detalhe: e.erro ?? "" };
  if (e.situacao === "cancelado") return { rotulo: "Não enviado", tom: "", detalhe: e.erro ?? "" };
  if (!e.tentativas) return { rotulo: "Na fila", tom: "info", detalhe: falhando ? "espera o sistema voltar" : "sai em instantes" };
  if (!e.proxima_em) return { rotulo: "Tentando de novo", tom: "warn", detalhe: "saindo agora" };
  return { rotulo: "Tentando de novo", tom: "warn", detalhe: `tentativa ${Math.min(e.tentativas + 1, e.max_tentativas)} de ${e.max_tentativas} às ${quando(e.proxima_em)}` };
}

/** O que saiu, o que falhou e por quê. Clique num envio para ver os dados, a resposta e as tentativas; "Reenviar" manda
 *  na hora com o mesmo código, para o outro sistema não cadastrar duas vezes. */
export function Historico({ dados, webhook, aoVoltar }: { dados: TelaWebhooks; webhook: WebhookSalvo; aoVoltar: () => void }) {
  const [filtro, setFiltro] = useState<Filtro>("todos");
  const [pagina, setPagina] = useState<Pagina | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [aberto, setAberto] = useState<string | null>(null);
  const { ocupado, executar } = useAcao();
  const avisar = useAvisar();
  const [digitado, setDigitado] = useState("");
  const [busca, setBusca] = useState("");
  useEffect(() => { const t = window.setTimeout(() => setBusca(digitado.trim()), 350); return () => window.clearTimeout(t); }, [digitado]);
  const caminho = `/integracoes/webhooks/${webhook.id}/envios?filtro=${filtro}&busca=${encodeURIComponent(busca)}`;
  const atual = useRef(caminho);
  atual.current = caminho;

  const carregar = useCallback(async (pular = 0) => {
    try {
      const r = await api<Pagina>(`${caminho}&pular=${pular}`);
      if (atual.current !== caminho) return;                 // a pessoa já trocou de filtro
      setPagina((antes) => (pular && antes ? { ...r, envios: [...antes.envios, ...r.envios.filter((e) => !antes.envios.some((x) => x.id === e.id))] } : r));
      setErro(null);
    } catch (e) { if (atual.current === caminho) setErro((e as Error).message); }
  }, [caminho]);
  useEffect(() => { setPagina(null); void carregar(); }, [carregar]);
  // Enquanto está aberta na primeira página, acompanha sozinha.
  const naPrimeira = (pagina?.envios.length ?? 0) <= 30;
  useEffect(() => {
    if (!naPrimeira) return;
    const t = window.setInterval(() => { if (!document.hidden) void carregar(); }, ATUALIZAR_MS);
    return () => window.clearInterval(t);
  }, [carregar, naPrimeira]);

  const reenviarFalhas = () => executar(async () => {
    const r = await api<{ na_fila: number }>(`/integracoes/webhooks/${webhook.id}/reenviar-falhas`, { metodo: "POST" });
    avisar(r.na_fila === 1 ? "1 envio voltou para a fila." : `${r.na_fila} envios voltaram para a fila.`);
    await carregar();
  });
  const n = pagina?.numeros;
  return (
    <Quadro>
      <div className="wh-hist-topo">
        <div className="wh-numeros grandes">
          <span className="ok"><b>{n?.enviados ?? "–"}</b>enviados</span><span className={n?.falharam ? "bad" : ""}><b>{n?.falharam ?? "–"}</b>falharam</span><span><b>{n?.na_fila ?? "–"}</b>na fila</span>
        </div>
        <span className="muted">Últimos {dados.dias_do_resumo} dias</span>
      </div>
      <div className="wh-linha">
        <div className="seg" role="group" aria-label="Filtrar envios">{FILTROS.map(([c, t]) => <button key={c} type="button" className={filtro === c ? "on" : ""} aria-pressed={filtro === c} onClick={() => { setFiltro(c); setAberto(null); }}>{t}</button>)}</div>
        <button type="button" className="btn sm ghost" style={{ marginLeft: "auto" }} onClick={() => void carregar()}><RefreshCw />Atualizar</button>
      </div>
      <input type="search" className="wh-busca" aria-label="Buscar cliente" placeholder="Buscar cliente por nome ou telefone" value={digitado} maxLength={80} onChange={(e) => setDigitado(e.target.value)} />
      {erro && <Alerta tipo="bad">{erro}</Alerta>}
      {!pagina ? !erro && <Carregando /> : pagina.envios.length === 0
        ? <Vazio>{busca ? "Nenhum envio desse cliente aqui." : filtro === "todos" ? "Nada saiu ainda. Quando um dos eventos escolhidos acontecer, o envio aparece aqui." : "Nenhum envio neste filtro."}</Vazio>
        : (
          <ul className="wh-envios">
            {pagina.envios.map((e) => {
              const s = situacaoDo(e, webhook.situacao === "falhando");
              const Sinal = SINAL[s.tom] ?? Ban;
              const on = aberto === e.id;
              return (
                <li key={e.id} className={on ? "on" : ""}>
                  <button type="button" className="wh-envio" aria-expanded={on} onClick={() => setAberto(on ? null : e.id)}>
                    <IconeEvento dados={dados} evento={e.evento} />
                    <span className="wh-envio-t"><b>{e.evento_nome}</b><small>{e.cliente}</small></span>
                    <span className="wh-envio-q">{quando(e.ocorrido_em)}</span>
                    <span className="wh-envio-s"><span className={`chip ${s.tom}`}><Sinal size={11} aria-hidden />{s.rotulo}</span><small>{s.detalhe}</small></span>
                    <ChevronDown size={16} className="wh-seta-b" aria-hidden />
                  </button>
                  {on && <Detalhe id={e.id} webhook={webhook} aoMudar={() => void carregar()} />}
                </li>
              );
            })}
          </ul>
        )}
      {pagina?.mais && <button type="button" className="btn sm" style={{ alignSelf: "center" }} disabled={ocupado} onClick={() => void executar(() => carregar(pagina.envios.length))}>Ver mais</button>}
      <span className="muted wh-pe">O histórico fica guardado por {dados.guarda_dias} dias.</span>
      <Rodape>
        <button type="button" className="btn ghost" onClick={aoVoltar}>Voltar</button><span className="sp" />
        {Boolean(pagina?.a_reenviar) && !webhook.ativo && <span className="muted">{pagina!.a_reenviar} para reenviar: ligue o webhook antes</span>}
        {Boolean(pagina?.a_reenviar) && webhook.ativo && <button type="button" className="btn" disabled={ocupado} onClick={() => void reenviarFalhas()}>
          <RotateCcw />Reenviar os que falharam ({pagina!.a_reenviar})</button>}
      </Rodape>
    </Quadro>
  );
}

function Detalhe({ id, webhook, aoMudar }: { id: string; webhook: WebhookSalvo; aoMudar: () => void }) {
  const [envio, setEnvio] = useState<EnvioCompleto | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [resultado, setResultado] = useState<Resultado | null>(null);
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  useEffect(() => {
    let vale = true;
    api<{ envio: EnvioCompleto }>(`/integracoes/webhooks/envios/${id}`).then((r) => vale && setEnvio(r.envio), (e) => vale && setErro((e as Error).message));
    return () => { vale = false; };
  }, [id]);
  if (erro) return <div className="wh-detalhe"><Alerta tipo="bad">{erro}</Alerta></div>;
  if (!envio) return <div className="wh-detalhe"><div className="carregando-brilho" style={{ height: 90 }} /></div>;
  const reenviar = async () => {
    if (envio.situacao === "enviado" && !(await confirmar({ titulo: "Reenviar este envio?", confirmar: "Reenviar",
      texto: "Ele já chegou. Vai com o mesmo código, mas pode cadastrar duas vezes se o sistema de vocês não conferir esse código." }))) return;
    await executar(async () => {
      setResultado(null);
      const r = await api<Resultado & { envio: EnvioCompleto }>(`/integracoes/webhooks/envios/${id}/reenviar`, { metodo: "POST" });
      setEnvio(r.envio); setResultado(r); aoMudar();
    });
  };
  return (
    <div className="wh-detalhe">
      <div className="wh-det-grade">
        <div>
          <div className="wh-linha"><span className="lbl">O que foi enviado</span>{envio.corpo != null && <Copiar texto={JSON.stringify(envio.corpo, null, 2)} classe="btn sm ghost" />}</div>
          {envio.corpo != null ? <Json valor={envio.corpo} /> : <p className="muted">{envio.situacao === "falhou" || envio.situacao === "cancelado" ? "Não saiu." : "Ainda não saiu."} {envio.erro ?? "Os dados são montados na hora do envio."}</p>}
        </div>
        <div>
          {envio.historico.length > 0 && <>
            <span className="lbl">Tentativas</span>
            <ol className="wh-tentativas">{envio.historico.map((t, i) => (
              <li key={i} className={t.erro ? "ruim" : "ok"}><b>{quando(t.em)}{t.status && t.erro ? ` · resposta ${t.status}` : ""}</b>
                <span>{t.erro ?? `Resposta ${t.status}`}{t.manual && !envio.teste ? " (reenviado na tela)" : ""}</span></li>))}</ol></>}
          {!resultado && envio.resposta && <><span className="lbl">Última resposta do sistema</span><pre className="wh-texto">{envio.resposta}</pre></>}
          <span className="lbl">Código do evento</span><code className="wh-codigo">{envio.id_evento}</code>
          {resultado && <RespostaDoSistema resultado={resultado} host={hostDe(webhook.url)} oQue="o envio" />}
          {!envio.teste && <button type="button" className="btn sm" disabled={ocupado} onClick={() => void reenviar()}><RotateCcw />{ocupado ? "Enviando…" : "Reenviar agora"}</button>}
        </div>
      </div>
      {janela}
    </div>
  );
}
