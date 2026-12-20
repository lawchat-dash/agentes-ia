import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Check, CheckCircle2, Copy, CreditCard, ExternalLink, FileText, Loader2, Lock, QrCode, RefreshCw, ShieldCheck, Trash2, Zap } from "lucide-react";
import { api, enviar } from "../../api";
import { useAcao, useCarregar } from "../../componentes/ui";
import { PedirRecarga, reais, valorEmReais } from "../../telas/Carteira";
import "./recargaOnline.css";

/*
 * Recarga online pelo Asaas (11/12): Pix (QR na tela, crédito entra sozinho), cartão (o número vira token no Asaas;
 * guardamos só bandeira e final) e fatura do Asaas. Bloco "Pagamento automático": cartão salvo, recarga automática
 * quando o saldo cai abaixo de um valor e Pix Automático mensal. Sem o Asaas ligado, cai no "Pedir recarga" manual.
 * API: app/cobranca/rotas_pagamento.py.
 */

export interface InfoPagamento {
  ligado: boolean;
  cartao: { bandeira: string | null; final: string | null; titular: string | null; salvo_em: string | null; valido: boolean } | null;
  recarga_auto: { ligada: boolean; gatilho_brl: number | null; valor_brl: number | null; limite_mes_brl: number | null; falhas: number; ultima_falha: string | null };
  pix_automatico: { status: string; valor_brl: number; payload: string | null; qr: string | null; criada_em: string | null } | null;
  tem_documento: boolean;
  titular?: { nome: string | null; email: string | null; documento: string | null; faltando: string[] };
}
interface Resultado { id: string; valor_brl: number; situacao: string; metodo: string; url_pagamento: string | null; pix_copia_cola: string | null; pix_qr_base64: string | null }

const VALORES = [50, 150, 300, 500, 1000];
type Forma = "pix" | "cartao" | "link";
const numero = valorEmReais;
// Valor do servidor (29.9) para o campo: com vírgula (lido como milhar, 29.9 virava 299 ao salvar a recarga automática).
const noCampo = (v: number) => String(v).replace(".", ",");
const soDigitos = (t: string) => t.replace(/\D/g, "");

function Copiar({ texto }: { texto: string }) {
  const [ok, setOk] = useState(false);
  return (
    <button type="button" className="ro-copiar" onClick={() => { void navigator.clipboard.writeText(texto); setOk(true); window.setTimeout(() => setOk(false), 1800); }}>
      {ok ? <><Check size={15} /> Copiado</> : <><Copy size={15} /> Copiar código Pix</>}
    </button>
  );
}

/** Espera o pagamento: consulta a situação a cada 4 s (o servidor também pergunta ao Asaas), até a cobrança ser paga ou
 *  encerrada. Com a aba escondida (na fatura, o normal) consulta a cada 1 min, e na hora em que a pessoa volta. */
function useAguardar(id: string | null, aoPagar: () => void) {
  const [situacao, setSituacao] = useState<string | null>(null);
  const pago = useRef(false);
  useEffect(() => {
    if (!id) return;
    let vivo = true, acabou = false, ultima = 0;
    const olhar = async () => {
      if (acabou || (document.hidden && Date.now() - ultima < 60_000)) return;
      ultima = Date.now();
      try {
        const r = await api<{ situacao: string }>(`/carteira/recargas/${id}/situacao`);
        if (!vivo) return;
        setSituacao(r.situacao);
        acabou = r.situacao !== "pendente";
        if (r.situacao === "paga" && !pago.current) { pago.current = true; aoPagar(); }
      } catch { /* tenta de novo */ }
    };
    void olhar();
    const t = window.setInterval(() => void olhar(), 4000);
    const aoVoltar = () => { if (!document.hidden) void olhar(); };
    document.addEventListener("visibilitychange", aoVoltar);
    return () => { vivo = false; window.clearInterval(t); document.removeEventListener("visibilitychange", aoVoltar); };
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  return situacao;
}

function Pago({ valor, aoFechar }: { valor: number; aoFechar: () => void }) {
  return (
    <div className="ro-pago">
      <div className="ro-pago__icone"><CheckCircle2 size={44} /></div>
      <h3>{reais(valor)} entrou no seu saldo</h3>
      <p>A IA já pode usar o crédito. Se ela estava pausada por saldo, voltou a atender sozinha.</p>
      <button type="button" className="ro-bt ro-bt--pri" onClick={aoFechar}>Pronto</button>
    </div>
  );
}

function Campo({ rotulo, children, largo }: { rotulo: string; children: ReactNode; largo?: boolean }) {
  return <label className={`ro-campo${largo ? " is-largo" : ""}`}><span>{rotulo}</span>{children}</label>;
}

type PropsRecarga = { valorInicial?: number; aoFechar: () => void; aoPagar: () => void };

/** A janela vai direto no <body> (15/12, bug do Elson): dentro da tela, um bloco com transform/animação prendia o
 *  position:fixed nele, e a caixa ficava centralizada lá embaixo, fora da vista; só o fundo escuro aparecia. */
export function RecargaOnline(props: PropsRecarga) {
  return createPortal(<JanelaRecarga {...props} />, document.body);
}

function JanelaRecarga({ valorInicial = 150, aoFechar, aoPagar }: PropsRecarga) {
  const info = useCarregar<InfoPagamento>("/carteira/pagamento", []);
  const { ocupado, executar } = useAcao();
  const [valor, setValor] = useState(noCampo(valorInicial));
  const [forma, setForma] = useState<Forma>("pix");
  const [documento, setDocumento] = useState("");
  const [novoCartao, setNovoCartao] = useState(false);
  const [salvar, setSalvar] = useState(true);
  const [c, setC] = useState({ numero: "", titular: "", validade: "", cvv: "", cpf: "", email: "", cep: "", numeroEnd: "", telefone: "" });
  const [res, setRes] = useState<Resultado | null>(null);
  const [pagoValor, setPagoValor] = useState<number | null>(null);
  const situacao = useAguardar(res && res.situacao === "pendente" ? res.id : null, () => { setPagoValor(res?.valor_brl ?? numero(valor)); aoPagar(); });

  useEffect(() => { const f = (e: KeyboardEvent) => { if (e.key === "Escape") aoFechar(); }; window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f); }, [aoFechar]);

  if (info.dados && !info.dados.ligado) return <PedirRecarga valorInicial={numero(valor) || 150} aoFechar={aoFechar} aoPedir={aoPagar} />;

  const d = info.dados;
  const v = numero(valor);
  const cartaoSalvo = d?.cartao && d.cartao.valido ? d.cartao : null;
  const usandoNovo = forma === "cartao" && (novoCartao || !cartaoSalvo);
  const [mes, ano] = c.validade.split("/").map((x) => x.trim());
  // 11/12 (dono): o titular vem dos dados da conta; só pede o que faltar
  const falta = new Set(d?.titular?.faltando ?? ["name", "email", "cpfCnpj", "postalCode", "addressNumber", "phone"]);
  const titularOk = (!falta.has("email") || c.email.includes("@")) && (!falta.has("cpfCnpj") || soDigitos(c.cpf).length >= 11)
    && (!falta.has("postalCode") || soDigitos(c.cep).length === 8) && (!falta.has("addressNumber") || !!c.numeroEnd.trim())
    && (!falta.has("phone") || soDigitos(c.telefone).length >= 10);
  const cartaoOk = !usandoNovo || (soDigitos(c.numero).length >= 13 && c.titular.trim().length > 2 && Number(mes) >= 1 && Number(mes) <= 12
    && soDigitos(ano ?? "").length >= 2 && soDigitos(c.cvv).length >= 3 && titularOk);
  const pedeDocumento = d && !d.tem_documento && forma !== "cartao";
  const podePagar = v >= 20 && v <= 20000 && cartaoOk && (!pedeDocumento || soDigitos(documento).length >= 11);

  const pagar = () => executar(async () => {
    const corpo: Record<string, unknown> = { valor_brl: v, metodo: forma === "cartao" ? (usandoNovo ? "cartao" : "cartao_salvo") : forma };
    if (pedeDocumento) corpo.documento = documento;
    if (usandoNovo) {
      const a = soDigitos(ano ?? "");
      corpo.cartao = { numero: soDigitos(c.numero), titular: c.titular.trim().toUpperCase(), mes: Number(mes), ano: Number(a.length === 2 ? `20${a}` : a), cvv: soDigitos(c.cvv) };
      corpo.titular = { nome: falta.has("name") ? c.titular.trim() : null, email: falta.has("email") ? c.email.trim() : null,
        cpf_cnpj: falta.has("cpfCnpj") ? soDigitos(c.cpf) : null, cep: falta.has("postalCode") ? soDigitos(c.cep) : null,
        numero_endereco: falta.has("addressNumber") ? c.numeroEnd.trim() : null, telefone: falta.has("phone") ? soDigitos(c.telefone) : null };
      corpo.salvar_cartao = salvar;
    }
    const r = await enviar<Resultado>("/carteira/pagar", corpo);
    setC((x) => ({ ...x, numero: "", cvv: "" }));          // o número e o CVV não ficam na tela
    setRes(r);
    if (r.situacao === "paga") { setPagoValor(r.valor_brl); aoPagar(); }
    if (forma === "link" && r.url_pagamento) window.open(r.url_pagamento, "_blank", "noopener");
  });

  return (
    <div className="ro-fundo" role="dialog" aria-modal="true" aria-label="Recarregar créditos" onMouseDown={(e) => { if (e.target === e.currentTarget) aoFechar(); }}>
      <div className="ro-caixa">
        <header className="ro-cab">
          <div><span className="ro-selo"><Zap size={13} /> Créditos de IA</span><h2>Recarregar</h2></div>
          <button type="button" className="ro-fechar" onClick={aoFechar} aria-label="Fechar">×</button>
        </header>

        {pagoValor != null ? <Pago valor={pagoValor} aoFechar={aoFechar} /> : res ? (
          <div className="ro-etapa">
            {res.metodo === "pix" && res.pix_copia_cola ? (
              <div className="ro-pix">
                <div className="ro-pix__qr">{res.pix_qr_base64 ? <img src={`data:image/png;base64,${res.pix_qr_base64}`} alt="QR Code do Pix" /> : <QrCode size={120} />}</div>
                <div className="ro-pix__lado">
                  <b className="ro-pix__valor">{reais(res.valor_brl)}</b>
                  <ol><li>Abra o app do seu banco e escolha <b>Pix</b>.</li><li>Leia o QR Code ou cole o código.</li><li>O crédito entra aqui sozinho em segundos.</li></ol>
                  <Copiar texto={res.pix_copia_cola} />
                  <code className="ro-pix__codigo">{res.pix_copia_cola}</code>
                </div>
              </div>
            ) : res.metodo === "cartao" ? (
              <div className="ro-espera"><Loader2 className="gira" size={28} /><p>Pagamento no cartão em análise pelo Asaas. Assim que for aprovado, o crédito entra sozinho.</p></div>
            ) : (
              <div className="ro-espera"><FileText size={28} /><p>Abrimos a fatura do Asaas em outra aba: lá você paga com Pix, cartão ou boleto.</p>
                {res.url_pagamento && <a className="ro-bt" href={res.url_pagamento} target="_blank" rel="noopener noreferrer"><ExternalLink size={15} /> Abrir a fatura de novo</a>}</div>
            )}
            <div className="ro-aguardando"><span className="ro-ponto" /> {situacao === "estornada" ? "Este pagamento foi devolvido. Gere outra cobrança." : situacao === "cancelada" || situacao === "expirada" ? "Esta cobrança expirou. Gere outra." : "Aguardando o pagamento…"}</div>
          </div>
        ) : (
          <div className="ro-etapa">
            <section>
              <h4>Quanto recarregar</h4>
              <div className="ro-valores">
                {VALORES.map((x) => <button key={x} type="button" className={v === x ? "on" : ""} onClick={() => setValor(String(x))}>{reais(x, 0)}</button>)}
              </div>
              <div className="ro-valor"><span>R$</span><input inputMode="decimal" value={valor} onChange={(e) => setValor(e.target.value)} aria-label="Valor da recarga" /></div>
              {v > 0 && v < 20 && <small className="ro-erro">O mínimo é R$ 20,00.</small>}
            </section>

            <section>
              <h4>Como pagar</h4>
              <div className="ro-formas" role="radiogroup" aria-label="Forma de pagamento">
                {([["pix", <QrCode key="i" size={18} />, "Pix", "Na hora, sem taxa"], ["cartao", <CreditCard key="i" size={18} />, "Cartão de crédito", cartaoSalvo ? `${cartaoSalvo.bandeira ?? "Cartão"} final ${cartaoSalvo.final}` : "Pode salvar para recarga automática"],
                  ["link", <FileText key="i" size={18} />, "Fatura do Asaas", "Pix, cartão ou boleto"]] as const).map(([id, icone, nome, sub]) => (
                  <button key={id} type="button" role="radio" aria-checked={forma === id} className={`ro-forma${forma === id ? " on" : ""}`} onClick={() => setForma(id)}>
                    {icone}<b>{nome}</b><small>{sub}</small>
                  </button>
                ))}
              </div>
            </section>

            {forma === "cartao" && (
              <section className="ro-cartao">
                {cartaoSalvo && (
                  <div className="ro-salvo">
                    <label><input type="radio" checked={!novoCartao} onChange={() => setNovoCartao(false)} /> Usar {cartaoSalvo.bandeira ?? "cartão"} final <b>{cartaoSalvo.final}</b></label>
                    <label><input type="radio" checked={novoCartao} onChange={() => setNovoCartao(true)} /> Outro cartão</label>
                  </div>
                )}
                {usandoNovo && (
                  <div className="ro-grade">
                    <Campo rotulo="Número do cartão" largo><input inputMode="numeric" autoComplete="cc-number" value={c.numero} onChange={(e) => setC({ ...c, numero: e.target.value.replace(/[^\d ]/g, "").slice(0, 23) })} placeholder="0000 0000 0000 0000" /></Campo>
                    <Campo rotulo="Nome impresso no cartão" largo><input autoComplete="cc-name" value={c.titular} onChange={(e) => setC({ ...c, titular: e.target.value })} /></Campo>
                    <Campo rotulo="Validade (MM/AA)"><input inputMode="numeric" autoComplete="cc-exp" value={c.validade} onChange={(e) => setC({ ...c, validade: e.target.value.replace(/[^\d/]/g, "").slice(0, 7) })} placeholder="08/29" /></Campo>
                    <Campo rotulo="CVV"><input inputMode="numeric" autoComplete="cc-csc" value={c.cvv} onChange={(e) => setC({ ...c, cvv: soDigitos(e.target.value).slice(0, 4) })} /></Campo>
                    {d?.titular && (d.titular.nome || d.titular.documento) && (
                      <div className="ro-titular is-largo">
                        <span>Cobrança em nome de</span>
                        <b>{d.titular.nome ?? "—"}</b>
                        <small>{[d.titular.documento, d.titular.email].filter(Boolean).join(" · ")}</small>
                        <em>dados da sua conta</em>
                      </div>
                    )}
                    {falta.has("cpfCnpj") && <Campo rotulo="CPF ou CNPJ do titular"><input inputMode="numeric" value={c.cpf} onChange={(e) => setC({ ...c, cpf: e.target.value })} /></Campo>}
                    {falta.has("email") && <Campo rotulo="E-mail"><input type="email" value={c.email} onChange={(e) => setC({ ...c, email: e.target.value })} /></Campo>}
                    {falta.has("postalCode") && <Campo rotulo="CEP"><input inputMode="numeric" value={c.cep} onChange={(e) => setC({ ...c, cep: e.target.value })} /></Campo>}
                    {falta.has("addressNumber") && <Campo rotulo="Número do endereço"><input value={c.numeroEnd} onChange={(e) => setC({ ...c, numeroEnd: e.target.value })} /></Campo>}
                    {falta.has("phone") && <Campo rotulo="Celular"><input inputMode="tel" value={c.telefone} onChange={(e) => setC({ ...c, telefone: e.target.value })} placeholder="(31) 99999-9999" /></Campo>}
                    <label className="ro-check is-largo"><input type="checkbox" checked={salvar} onChange={(e) => setSalvar(e.target.checked)} /> Salvar este cartão para as próximas recargas e para a recarga automática</label>
                  </div>
                )}
                <p className="ro-seguro"><Lock size={13} /> O cartão é processado pelo Asaas. A LawChat guarda só a bandeira e os 4 últimos números.</p>
              </section>
            )}

            {pedeDocumento && (
              <section><Campo rotulo="CPF ou CNPJ do escritório (para emitir a cobrança)" largo>
                <input inputMode="numeric" value={documento} onChange={(e) => setDocumento(e.target.value)} placeholder="00.000.000/0000-00" />
              </Campo></section>
            )}

            <footer className="ro-rodape">
              <span className="ro-seguro"><ShieldCheck size={14} /> Pagamento seguro pelo Asaas</span>
              <button type="button" className="ro-bt ro-bt--pri" disabled={!podePagar || ocupado || !d} onClick={() => void pagar()}>
                {ocupado ? <Loader2 className="gira" size={16} /> : null}
                {forma === "pix" ? `Gerar Pix de ${reais(v || 0)}` : forma === "cartao" ? `Pagar ${reais(v || 0)} no cartão` : `Gerar fatura de ${reais(v || 0)}`}
              </button>
            </footer>
          </div>
        )}
      </div>
    </div>
  );
}

// ============================================================================ pagamento automático
export function PagamentoAutomatico({ aoMudar }: { aoMudar?: () => void }) {
  const info = useCarregar<InfoPagamento>("/carteira/pagamento", []);
  const { ocupado, executar } = useAcao();
  const [gatilho, setGatilho] = useState("");
  const [valor, setValor] = useState("");
  const [limite, setLimite] = useState("");
  const [pixValor, setPixValor] = useState("300");
  const [abrirRecarga, setAbrirRecarga] = useState(false);
  const d = info.dados;
  useEffect(() => {
    if (!d) return;
    setGatilho(noCampo(d.recarga_auto.gatilho_brl ?? 30));
    setValor(noCampo(d.recarga_auto.valor_brl ?? 150));
    setLimite(d.recarga_auto.limite_mes_brl ? noCampo(d.recarga_auto.limite_mes_brl) : "");
  }, [d?.recarga_auto.gatilho_brl, d?.recarga_auto.valor_brl, d?.recarga_auto.limite_mes_brl]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d || !d.ligado) return null;
  const auto = d.recarga_auto;
  const cartao = d.cartao && d.cartao.valido ? d.cartao : null;
  const salvarAuto = (ligada: boolean) => executar(async () => {
    await enviar("/carteira/recarga-automatica", { ligada, gatilho_brl: numero(gatilho), valor_brl: numero(valor), limite_mes_brl: limite ? numero(limite) : null }, "PUT");
    info.recarregar(); aoMudar?.();
  }, ligada ? "Recarga automática ligada." : "Recarga automática desligada.");
  const pix = d.pix_automatico;

  return (
    <div className="ro-auto">
      <div className="ro-auto__bloco">
        <div className="ro-auto__cab"><span className="ro-auto__icone"><RefreshCw size={18} /></span>
          <div><h3>Recarga automática no cartão</h3><p>Quando o saldo cair abaixo do valor escolhido, recarregamos sozinhos. A IA nunca para por falta de crédito.</p></div>
          {auto.ligada && <span className="ro-tag ok">Ligada</span>}
        </div>
        {cartao ? (
          <div className="ro-cartao-salvo"><CreditCard size={16} /> {cartao.bandeira ?? "Cartão"} final <b>{cartao.final}</b>
            <button type="button" className="ro-link" disabled={ocupado} onClick={() => void executar(async () => { await api("/carteira/cartao", { metodo: "DELETE" }); info.recarregar(); }, "Cartão removido.")}><Trash2 size={13} /> remover</button></div>
        ) : (
          <div className="ro-aviso">{d.cartao && !d.cartao.valido ? "O cartão salvo não é mais aceito. " : ""}Faça uma recarga no cartão marcando “salvar o cartão” para ligar a recarga automática.
            <button type="button" className="ro-link" onClick={() => setAbrirRecarga(true)}>Recarregar no cartão</button></div>
        )}
        <div className="ro-auto__campos">
          <Campo rotulo="Quando o saldo ficar abaixo de"><div className="ro-valor ro-valor--p"><span>R$</span><input inputMode="decimal" value={gatilho} onChange={(e) => setGatilho(e.target.value)} /></div></Campo>
          <Campo rotulo="Recarregar"><div className="ro-valor ro-valor--p"><span>R$</span><input inputMode="decimal" value={valor} onChange={(e) => setValor(e.target.value)} /></div></Campo>
          <Campo rotulo="Limite por mês (opcional)"><div className="ro-valor ro-valor--p"><span>R$</span><input inputMode="decimal" value={limite} onChange={(e) => setLimite(e.target.value)} placeholder="sem limite" /></div></Campo>
        </div>
        {auto.falhas > 0 && <p className="ro-erro">Última tentativa recusada: {auto.ultima_falha}</p>}
        <div className="ro-auto__acoes">
          {auto.ligada ? <>
            <button type="button" className="ro-bt" disabled={ocupado} onClick={() => void salvarAuto(false)}>Desligar</button>
            <button type="button" className="ro-bt ro-bt--pri" disabled={ocupado} onClick={() => void salvarAuto(true)}>Salvar valores</button>
          </> : <button type="button" className="ro-bt ro-bt--pri" disabled={ocupado || !cartao} onClick={() => void salvarAuto(true)}>Ligar recarga automática</button>}
        </div>
      </div>

      <div className="ro-auto__bloco">
        <div className="ro-auto__cab"><span className="ro-auto__icone is-pix"><QrCode size={18} /></span>
          <div><h3>Pix Automático (mensal)</h3><p>Você autoriza uma vez no app do banco e todo mês o valor entra como crédito, sem precisar gerar Pix.</p></div>
          {pix && <span className={`ro-tag ${pix.status === "ACTIVE" ? "ok" : "warn"}`}>{pix.status === "ACTIVE" ? "Ativo" : pix.status === "CREATED" ? "Aguardando autorização" : pix.status}</span>}
        </div>
        {pix && pix.status === "CREATED" && pix.payload ? (
          <div className="ro-pix ro-pix--p">
            <div className="ro-pix__qr">{pix.qr ? <img src={`data:image/png;base64,${pix.qr}`} alt="QR Code do Pix Automático" /> : <QrCode size={90} />}</div>
            <div className="ro-pix__lado"><p>Pague o primeiro Pix de <b>{reais(pix.valor_brl)}</b> e aceite a autorização no app do banco. Esse valor já entra como crédito.</p>
              <Copiar texto={pix.payload} /></div>
          </div>
        ) : pix && pix.status === "ACTIVE" ? (
          <p className="ro-ok"><Check size={15} /> {reais(pix.valor_brl)} por mês, creditados quando o Pix cai.</p>
        ) : (
          <div className="ro-auto__campos">
            <Campo rotulo="Valor por mês"><div className="ro-valor ro-valor--p"><span>R$</span><input inputMode="decimal" value={pixValor} onChange={(e) => setPixValor(e.target.value)} /></div></Campo>
          </div>
        )}
        <div className="ro-auto__acoes">
          {pix ? <button type="button" className="ro-bt" disabled={ocupado} onClick={() => void executar(async () => { await api("/carteira/pix-automatico", { metodo: "DELETE" }); info.recarregar(); }, "Pix Automático cancelado.")}>Cancelar Pix Automático</button>
            : <button type="button" className="ro-bt ro-bt--pri" disabled={ocupado || numero(pixValor) < 50} onClick={() => void executar(async () => { await enviar("/carteira/pix-automatico", { valor_brl: numero(pixValor) }); info.recarregar(); }, "Pix Automático criado: falta autorizar no banco.")}>Criar Pix Automático</button>}
        </div>
      </div>
      {abrirRecarga && <RecargaOnline aoFechar={() => setAbrirRecarga(false)} aoPagar={() => { info.recarregar(); aoMudar?.(); }} />}
    </div>
  );
}
