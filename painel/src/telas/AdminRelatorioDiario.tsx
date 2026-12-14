// Superadmin > Relatório diário (dono, 13/12): o resumo do dia no grupo de WhatsApp de cada cliente, comemorando as
// pequenas conquistas (contratos da equipe + IA, honorários projetados, leads, conversas). Z-API da LawChat: conectar,
// sincronizar os grupos, vincular um grupo a cada escritório, a hora e o modelo da mensagem.
// Dados: app/gestao/relatorio_diario.py (GET/PUT /api/admin/relatorio-diario...).
import { useEffect, useMemo, useRef, useState } from "react";
import { CalendarClock, Eye, MessageCircle, PlugZap, RefreshCw, RotateCcw, Send } from "lucide-react";
import { api, enviar } from "../api";
import { Alerta, Cabecalho, Carregando, Interruptor, Modal, Painel, Vazio, useAcao, useCarregar, useConfirmar } from "../componentes/ui";
import "./adminRelatorioDiario.css";

type Grupo = { id: string; nome: string };
type Ultimo = { situacao: string; erro: string | null; criado_em: string; dia: string; automatico: boolean } | null;
type Escritorio = {
  id: string; nome: string; id_grupo: string | null; nome_grupo: string | null; ativo: boolean; hora: number;
  tratamento: string | null; modelo: string | null; ultimo: Ultimo;
};
type Tela = {
  id_instancia: string | null; final_token: string | null; tem_client_token: boolean; situacao: "pendente" | "ok" | "erro";
  erro: string | null; testado_em: string | null; grupos: Grupo[]; grupos_em: string | null; modelo_padrao: string;
  modelo_de_fabrica: string; pular_sem_movimento: boolean; variaveis: Record<string, string>; escritorios: Escritorio[];
};
type Envio = { id: string; escritorio: string; dia: string; automatico: boolean; situacao: string; erro: string | null; texto: string | null; criado_em: string };
type Previa = { texto: string; dia: string; periodo: string; sem_movimento: boolean; numeros: Record<string, number | string | null> };

const quando = (iso: string | null) => (iso ? new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");
const ROTULO_ENVIO: Record<string, string> = { enviado: "enviado", erro: "erro", pulado: "sem movimento", enviando: "enviando" };
const COR_ENVIO: Record<string, string> = { enviado: "ok", erro: "bad", pulado: "", enviando: "" };

/** Balão do WhatsApp com a formatação dele (*negrito*, _itálico_). */
function BalaoWhats({ texto }: { texto: string }) {
  const html = texto
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/\*([^*\n]+)\*/g, "<b>$1</b>").replace(/_([^_\n]+)_/g, "<i>$1</i>");
  return <div className="rd-zap"><div className="rd-balao" dangerouslySetInnerHTML={{ __html: html }} /></div>;
}

export function TelaAdminRelatorioDiario() {
  const { dados, erro, setDados, recarregar } = useCarregar<Tela>("/admin/relatorio-diario");
  const envios = useCarregar<Envio[]>("/admin/relatorio-diario/envios");
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();

  const [instancia, setInstancia] = useState("");
  const [token, setToken] = useState("");
  const [clientToken, setClientToken] = useState("");
  const [modelo, setModelo] = useState("");
  const [linhas, setLinhas] = useState<Record<string, Escritorio>>({});
  const [previa, setPrevia] = useState<{ esc: Escritorio; p: Previa } | null>(null);
  const caixaModelo = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (!dados) return;
    setInstancia((v) => v || dados.id_instancia || "");
    setModelo(dados.modelo_padrao);
    setLinhas(Object.fromEntries(dados.escritorios.map((e) => [e.id, e])));
  }, [dados]);

  const ligados = useMemo(() => (dados?.escritorios ?? []).filter((e) => e.ativo).length, [dados]);
  if (!dados) return <Carregando erro={erro} />;

  const conectar = async () => {
    const r = await executar(() => enviar<Tela>("/admin/relatorio-diario/zapi", {
      id_instancia: instancia.trim(), token: token.trim() || null, ...(clientToken.trim() ? { client_token: clientToken.trim() } : {}),
    }, "PUT"));
    if (!r) return;
    setToken(""); setClientToken("");
    setDados({ ...dados, ...r });
  };
  const sincronizar = async () => {
    const r = await executar(() => enviar<Tela>("/admin/relatorio-diario/zapi/sincronizar", {}), "Grupos sincronizados.");
    if (r) setDados({ ...dados, ...r });
  };
  const salvarModelo = async (texto = modelo, pular = dados.pular_sem_movimento) => {
    const r = await executar(() => enviar<Tela>("/admin/relatorio-diario/modelo", { modelo_padrao: texto, pular_sem_movimento: pular }, "PUT"), "Modelo salvo.");
    if (r) setDados({ ...dados, ...r });
  };
  const inserir = (nome: string) => {
    const el = caixaModelo.current;
    const trecho = `{${nome}}`;
    if (!el) { setModelo((m) => m + trecho); return; }
    const [a, b] = [el.selectionStart ?? modelo.length, el.selectionEnd ?? modelo.length];
    const novo = modelo.slice(0, a) + trecho + modelo.slice(b);
    setModelo(novo);
    requestAnimationFrame(() => { el.focus(); el.setSelectionRange(a + trecho.length, a + trecho.length); });
  };

  const mudar = (id: string, campos: Partial<Escritorio>) => setLinhas((l) => ({ ...l, [id]: { ...l[id], ...campos } }));
  const salvarLinha = async (e: Escritorio, campos: Partial<Escritorio> = {}) => {
    const x = { ...e, ...campos };
    if (x.ativo && !x.id_grupo) { await executar(async () => { throw new Error("Escolha o grupo antes de ligar o envio."); }); return; }
    if (campos.ativo && !e.ativo) {
      const ok = await confirmar({
        titulo: `Ligar o relatório diário de ${e.nome}?`, confirmar: "Ligar",
        texto: <>Todo dia às <b>{x.hora}h</b> o resumo vai para o grupo <b>{x.nome_grupo ?? x.id_grupo}</b>. Dia sem nenhum movimento
          {dados.pular_sem_movimento ? " não manda nada." : " manda assim mesmo."} Confira a prévia antes.</>,
      });
      if (!ok) return;
    }
    const r = await executar(() => enviar(`/admin/relatorio-diario/escritorios/${e.id}`, {
      id_grupo: x.id_grupo, nome_grupo: x.nome_grupo, ativo: x.ativo, hora: x.hora, tratamento: x.tratamento, modelo: x.modelo,
    }, "PUT"), campos.ativo === undefined ? "Salvo." : x.ativo ? "Relatório diário ligado." : "Relatório diário desligado.");
    if (r !== undefined) { mudar(e.id, campos); recarregar(); }
  };
  const verPrevia = async (e: Escritorio) => {
    const p = await executar(() => api<Previa>(`/admin/relatorio-diario/escritorios/${e.id}/previa`));
    if (p) setPrevia({ esc: e, p });
  };
  const enviarTeste = async (e: Escritorio) => {
    const ok = await confirmar({
      titulo: `Enviar agora para o grupo de ${e.nome}?`, confirmar: "Enviar agora",
      texto: <>A mensagem de hoje vai <b>agora</b> para o grupo <b>{e.nome_grupo ?? e.id_grupo}</b>, que o cliente vê. Fica no histórico como envio manual.</>,
    });
    if (!ok) return;
    const r = await executar(() => enviar(`/admin/relatorio-diario/escritorios/${e.id}/enviar`, {}), "Mensagem enviada para o grupo.");
    if (r) { setPrevia(null); envios.recarregar(); recarregar(); }
  };

  const conectado = dados.situacao === "ok";
  return (
    <div className="rd">
      {janela}
      <Cabecalho eyebrow="Superadmin" titulo="Relatório diário"
        texto="O resumo do dia no grupo de WhatsApp de cada cliente: contratos da equipe + IA, honorários projetados, leads e as pequenas conquistas." />

      <div className="rd-topo">
        <Painel titulo={<span className="rd-tit"><PlugZap size={16} />Z-API</span>}
          acoes={<span className={`chip ${conectado ? "ok" : dados.situacao === "erro" ? "bad" : ""}`}>{conectado ? "conectada" : dados.situacao === "erro" ? "com erro" : "não conectada"}</span>}>
          <div className="rd-campos">
            <label><span>ID da instância</span>
              <input className="inp" value={instancia} onChange={(e) => setInstancia(e.target.value)} placeholder="o ID que aparece na Z-API" autoComplete="off" /></label>
            <label><span>Token da instância</span>
              <input className="inp" type="password" value={token} onChange={(e) => setToken(e.target.value)} autoComplete="new-password"
                placeholder={dados.final_token ? `salvo · termina em ${dados.final_token} (cole para trocar)` : "cole o token"} /></label>
            <label><span>Client-Token <small>(só se a conta da Z-API tiver token de segurança)</small></span>
              <input className="inp" type="password" value={clientToken} onChange={(e) => setClientToken(e.target.value)} autoComplete="new-password"
                placeholder={dados.tem_client_token ? "salvo (cole para trocar)" : "opcional"} /></label>
          </div>
          {dados.erro && <Alerta tipo="bad">{dados.erro}</Alerta>}
          <div className="rd-linha">
            <button className="btn pri" disabled={ocupado || instancia.trim().length < 8 || (!token.trim() && !dados.final_token)} onClick={() => void conectar()}>
              <PlugZap size={15} />{dados.final_token ? "Salvar e testar" : "Conectar"}</button>
            <button className="btn" disabled={ocupado || !conectado} onClick={() => void sincronizar()}><RefreshCw size={15} />Sincronizar grupos</button>
            <span className="s">{dados.grupos.length} grupo{dados.grupos.length === 1 ? "" : "s"} · lidos {quando(dados.grupos_em)}</span>
          </div>
          <p className="s rd-nota">O token fica guardado no cofre do servidor e não volta para a tela.</p>
        </Painel>

        <Painel titulo={<span className="rd-tit"><MessageCircle size={16} />Modelo da mensagem</span>}
          acoes={<button className="btn sm" disabled={ocupado} onClick={() => { setModelo(dados.modelo_de_fabrica); }}><RotateCcw size={13} />Modelo de fábrica</button>}>
          <textarea ref={caixaModelo} className="inp rd-modelo" value={modelo} onChange={(e) => setModelo(e.target.value)} rows={13} />
          <div className="rd-vars">
            {Object.entries(dados.variaveis).map(([nome, ajuda]) => (
              <button key={nome} type="button" className="rd-var" title={ajuda} onClick={() => inserir(nome)}>{`{${nome}}`}</button>
            ))}
          </div>
          <p className="s rd-nota">Linha com uma variável vazia sai inteira (ex.: dia sem campanha, sem conquista). *negrito* e _itálico_ como no WhatsApp.</p>
          <div className="rd-linha">
            <label className="rd-check"><input type="checkbox" checked={dados.pular_sem_movimento}
              onChange={(e) => void salvarModelo(modelo, e.target.checked)} /> Não mandar no dia sem nenhum movimento</label>
            <span style={{ flex: 1 }} />
            <button className="btn pri" disabled={ocupado || modelo === dados.modelo_padrao} onClick={() => void salvarModelo()}>Salvar modelo</button>
          </div>
        </Painel>
      </div>

      <Painel titulo={<span className="rd-tit"><CalendarClock size={16} />Clientes <span className="chip ok">{ligados} ligado{ligados === 1 ? "" : "s"}</span></span>}>
        <p className="s rd-nota">Antes do meio-dia o resumo é de <b>ontem</b>; do meio-dia em diante, de <b>hoje</b>. Contratos pela mesma regra do Placar (equipe + IA); honorários = contratos × ticket do produto.</p>
        {dados.escritorios.length === 0 ? <Vazio>Nenhum escritório ativo.</Vazio> : (
          <div className="lst"><table>
            <thead><tr><th>Escritório</th><th>Grupo</th><th>Tratamento</th><th>Hora</th><th>Envio</th><th>Último</th><th /></tr></thead>
            <tbody>{dados.escritorios.map((orig) => {
              const e = linhas[orig.id] ?? orig;
              const mudou = e.id_grupo !== orig.id_grupo || (e.tratamento ?? "") !== (orig.tratamento ?? "") || e.hora !== orig.hora;
              return (
                <tr key={e.id}>
                  <td className="t">{e.nome}</td>
                  <td>
                    <select className="inp rd-grupo" value={e.id_grupo ?? ""} disabled={!dados.grupos.length}
                      onChange={(ev) => { const g = dados.grupos.find((x) => x.id === ev.target.value); mudar(e.id, { id_grupo: g?.id ?? null, nome_grupo: g?.nome ?? null }); }}>
                      <option value="">{dados.grupos.length ? "Escolha o grupo…" : "Sincronize os grupos"}</option>
                      {e.id_grupo && !dados.grupos.some((g) => g.id === e.id_grupo) && <option value={e.id_grupo}>{e.nome_grupo ?? e.id_grupo}</option>}
                      {dados.grupos.map((g) => <option key={g.id} value={g.id}>{g.nome}</option>)}
                    </select>
                  </td>
                  <td><input className="inp rd-trat" value={e.tratamento ?? ""} placeholder="Dr. Rafael" onChange={(ev) => mudar(e.id, { tratamento: ev.target.value })} /></td>
                  <td><select className="inp rd-hora" value={e.hora} onChange={(ev) => mudar(e.id, { hora: Number(ev.target.value) })}>
                    {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{String(h).padStart(2, "0")}h</option>)}</select></td>
                  <td><Interruptor ligado={orig.ativo} rotulo={`Relatório diário de ${e.nome}`} desligado={ocupado || (!orig.ativo && !e.id_grupo)}
                    aoMudar={(v) => void salvarLinha(e, { ativo: v })} /></td>
                  <td className="s">{e.ultimo ? <><span className={`chip ${COR_ENVIO[e.ultimo.situacao] ?? ""}`}>{ROTULO_ENVIO[e.ultimo.situacao] ?? e.ultimo.situacao}</span>
                    <div>{quando(e.ultimo.criado_em)}{e.ultimo.automatico ? "" : " · teste"}</div></> : "—"}</td>
                  <td className="rd-acoes">
                    {mudou && <button className="btn sm pri" disabled={ocupado} onClick={() => void salvarLinha(e)}>Salvar</button>}
                    <button className="btn sm" disabled={ocupado} onClick={() => void verPrevia(e)}><Eye size={13} />Prévia</button>
                  </td>
                </tr>
              );
            })}</tbody>
          </table></div>
        )}
      </Painel>

      <Painel titulo="Últimos envios">
        {!envios.dados?.length ? <Vazio>Nenhum envio ainda.</Vazio> : (
          <div className="lst"><table>
            <thead><tr><th>Quando</th><th>Escritório</th><th>Resumo de</th><th>Tipo</th><th>Situação</th></tr></thead>
            <tbody>{envios.dados.map((v) => (
              <tr key={v.id} title={v.texto ?? v.erro ?? ""}>
                <td className="s">{quando(v.criado_em)}</td><td className="t">{v.escritorio}</td>
                <td className="s">{new Date(`${v.dia}T12:00:00`).toLocaleDateString("pt-BR")}</td>
                <td className="s">{v.automatico ? "automático" : "teste"}</td>
                <td><span className={`chip ${COR_ENVIO[v.situacao] ?? ""}`}>{ROTULO_ENVIO[v.situacao] ?? v.situacao}</span>{v.erro && v.situacao === "erro" && <div className="s">{v.erro}</div>}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Painel>

      {previa && (
        <Modal titulo={`Prévia · ${previa.esc.nome}`} largura={520} aoFechar={() => setPrevia(null)}
          texto={<>Resumo de <b>{previa.p.periodo}</b> ({new Date(`${previa.p.dia}T12:00:00`).toLocaleDateString("pt-BR")}).
            {previa.p.sem_movimento && dados.pular_sem_movimento && <> Sem movimento: o automático <b>não mandaria</b> hoje.</>}</>}
          rodape={<>
            <button className="btn" onClick={() => setPrevia(null)}>Fechar</button>
            <button className="btn pri" disabled={ocupado || !conectado || !previa.esc.id_grupo} title={!previa.esc.id_grupo ? "Vincule e salve um grupo primeiro" : undefined}
              onClick={() => void enviarTeste(previa.esc)}><Send size={14} />Enviar agora para o grupo</button>
          </>}>
          <BalaoWhats texto={previa.p.texto} />
        </Modal>
      )}
    </div>
  );
}
