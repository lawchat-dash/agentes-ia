import { useEffect, useState, type CSSProperties } from "react";
import { ChevronLeft, ChevronRight, ExternalLink, MousePointer2, Pause, Play } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";

// Passo a passo animado (roda sozinho, como um GIF) de como criar uma mensagem aprovada em Minha conta › Modelos
// (pedido do dono, 13/12). As telas são desenhos simplificados do painel de atendimento, sem dado de ninguém.

const URL_MODELOS = "https://painel.lawchat.com.br/minha-conta/modelos";
const TEMPO_MS = 4200;

interface Passo { titulo: string; texto: string; cursor: [number, number]; tela: (t: number) => JSX.Element }

/** Texto que vai aparecendo letra a letra (t = milissegundos desde que o passo abriu). */
function digitando(texto: string, t: number, inicio = 500, porLetra = 45) {
  const n = Math.max(0, Math.min(texto.length, Math.floor((t - inicio) / porLetra)));
  return <>{texto.slice(0, n)}{n < texto.length && <i className="gm-caret" />}</>;
}

const Cabecalho = ({ titulo }: { titulo: string }) => (
  <div className="gm-top"><span className="gm-dots"><i /><i /><i /></span><span className="gm-url">painel.lawchat.com.br/minha-conta/modelos</span><b>{titulo}</b></div>
);

const PASSOS: Passo[] = [
  {
    titulo: "Abra Modelos de mensagem e clique em Novo",
    texto: "Em Minha conta › Modelos de mensagens fica a lista das mensagens do escritório. Clique em Novo, no canto de cima.",
    cursor: [88, 22],
    tela: () => (
      <div className="gm-tela">
        <Cabecalho titulo="" />
        <div className="gm-corpo gm-lista">
          <div className="gm-lado"><span>Usuários</span><span>Equipes</span><span className="on">Modelos de mensagens</span><span>Conta</span></div>
          <div className="gm-main">
            <div className="gm-h"><b>Modelos de mensagem</b><span className="gm-btn verde alvo">+ Novo</span></div>
            {[0, 1, 2].map((i) => <div key={i} className="gm-row"><i /><span><b /><em /></span><small>ATIVO</small></div>)}
          </div>
        </div>
      </div>
    ),
  },
  {
    titulo: "Escolha o tipo Atendimento",
    texto: "É o tipo usado para iniciar ou retomar uma conversa no WhatsApp. Marque Atendimento e clique em Continuar.",
    cursor: [46, 34],
    tela: (t) => (
      <div className="gm-tela escura">
        <Cabecalho titulo="" />
        <div className="gm-modal">
          <b>Selecione o tipo do novo modelo</b>
          {["Atendimento", "Resposta rápida", "Campanha", "Sequência"].map((n, i) => (
            <div key={n} className={`gm-opc${i === 0 ? " alvo" : ""}${i === 0 && t > 1600 ? " marcada" : ""}`}><i />{n}{i === 0 && t > 1600 && <em>✓</em>}</div>
          ))}
          <div className="gm-modal-pe"><span className="gm-btn">Cancelar</span><span className={`gm-btn verde${t > 2600 ? " alvo" : ""}`}>Continuar</span></div>
        </div>
      </div>
    ),
  },
  {
    titulo: "Dê um nome, escolha o número e a categoria Marketing",
    texto: "O nome é só para você achar depois. Em Canal, escolha o número deste agente. Em Categoria, escolha Marketing: é a categoria certa para retomar conversa.",
    cursor: [84, 46],
    tela: (t) => (
      <div className="gm-tela">
        <Cabecalho titulo="Modelo de mensagem · Atendimento" />
        <div className="gm-form">
          <label className="gm-campo largo"><small>Nome *</small><span>{digitando("Retomada primeiro atendimento 1", t, 300, 35)}</span></label>
          <label className="gm-campo"><small>Canal *</small><span>Número deste agente ▾</span></label>
          <label className="gm-campo largo"><small>Disponível para *</small><span>Todas as equipes ▾</span></label>
          <label className={`gm-campo${t > 1800 ? " alvo" : ""}`}><small>Categoria *</small><span>{t > 2600 ? "Marketing" : "Utilidade"} ▾</span>
            {t > 1900 && t < 2700 && <span className="gm-menu"><i>Utilidade</i><i className="on">Marketing</i></span>}</label>
        </div>
      </div>
    ),
  },
  {
    titulo: "Escreva a mensagem e use [NOME] para o nome do lead",
    texto: "Escreva como numa conversa, curto e sem link. Onde vai o nome, escreva [NOME]; embaixo, em Exemplo de uso, coloque um nome qualquer, como Maria.",
    cursor: [70, 76],
    tela: (t) => (
      <div className="gm-tela">
        <Cabecalho titulo="Modelo de mensagem · Atendimento" />
        <div className="gm-form duas">
          <div className="gm-wa"><div className="gm-wa-balao">{digitando("Oi [NOME], conseguiu ver a análise do seu caso? Se quiser seguir, é só me responder.", t, 200, 28)}</div></div>
          <div className="gm-params">
            <small>Parâmetros</small>
            <div className="gm-param"><b>NOME</b><span>Informar no envio</span><span className={`gm-ex${t > 2700 ? " alvo" : ""}`}>{t > 2900 ? "Maria" : "Exemplo de uso"}</span></div>
          </div>
        </div>
      </div>
    ),
  },
  {
    titulo: "Salve e espere a Meta aprovar",
    texto: "Clique em Salvar. A Meta analisa a mensagem: costuma levar de alguns minutos a 24 horas. Quando aprovar, ela aparece como Ativo na lista.",
    cursor: [90, 88],
    tela: (t) => (
      <div className="gm-tela">
        <Cabecalho titulo="Modelos de mensagem" />
        <div className="gm-corpo gm-lista so">
          <div className="gm-main">
            <div className="gm-row grande"><i /><span><b className="txt">Retomada primeiro atendimento 1</b><em className="txt">Oi [NOME], conseguiu ver a análise do seu caso?…</em></span>
              <small className={t > 2200 ? "ok" : "espera"}>{t > 2200 ? "ATIVO" : "EM ANÁLISE"}</small></div>
            <div className="gm-row"><i /><span><b /><em /></span><small>ATIVO</small></div>
          </div>
        </div>
        {t < 1400 && <span className="gm-btn verde gm-salvar alvo">Salvar</span>}
      </div>
    ),
  },
  {
    titulo: "Volte aqui e escolha a mensagem na etapa",
    texto: "Na aba Número oficial, clique em Escolher na etapa, depois em Atualizar lista, e marque a mensagem nova. Crie pelo menos 2 por etapa, com textos diferentes, para o sistema revezar.",
    cursor: [12, 44],
    tela: (t) => (
      <div className="gm-tela">
        <Cabecalho titulo="Follow-up › Número oficial" />
        <div className="gm-escolha">
          <b>Mensagens de Primeiro atendimento</b>
          {["Oi Maria, conseguiu ver a análise do seu caso? Se quiser seguir, é só me responder.", "Maria, ficou alguma dúvida? Posso te explicar por aqui."].map((m, i) => (
            <div key={m} className={`gm-chk${(i === 0 && t > 1300) || (i === 1 && t > 2400) ? " on" : ""}${i === 0 ? " alvo" : ""}`}><i />{m}</div>
          ))}
          <span className="gm-btn verde">Usar nesta etapa</span>
        </div>
      </div>
    ),
  },
];

export function GuiaCriarMensagem({ aberto, aoFechar }: { aberto: boolean; aoFechar: () => void }) {
  const [i, setI] = useState(0);
  const [t, setT] = useState(0);
  const [tocando, setTocando] = useState(true);
  useEffect(() => { if (aberto) { setI(0); setT(0); setTocando(true); } }, [aberto]);
  useEffect(() => {
    if (!aberto || !tocando) return;
    const inicio = performance.now() - t;
    const id = window.setInterval(() => {
      const agora = performance.now() - inicio;
      if (agora >= TEMPO_MS) { setI((v) => (v + 1) % PASSOS.length); setT(0); window.clearInterval(id); }
      else setT(agora);
    }, 60);
    return () => window.clearInterval(id);
  }, [aberto, tocando, i]); // eslint-disable-line react-hooks/exhaustive-deps
  const ir = (n: number) => { setI((n + PASSOS.length) % PASSOS.length); setT(0); };
  const p = PASSOS[i];
  // O cursor sai do centro e chega no alvo na primeira metade do passo.
  const chegou = Math.min(1, t / 1100);
  const pos: CSSProperties = { left: `${50 + (p.cursor[0] - 50) * chegou}%`, top: `${55 + (p.cursor[1] - 55) * chegou}%` };

  return (
    <Dialog open={aberto} onOpenChange={(v) => { if (!v) aoFechar(); }}>
      <DialogContent className="sm:max-w-2xl gm">
        <DialogHeader>
          <DialogTitle>Como criar uma mensagem aprovada</DialogTitle>
          <DialogDescription>Leva uns 2 minutos. Depois a Meta aprova, e a mensagem fica disponível para escolher aqui.</DialogDescription>
        </DialogHeader>
        <div className="gm-palco" onClick={() => setTocando((v) => !v)} title={tocando ? "Pausar" : "Continuar"}>
          <div key={i} className="gm-quadro">{p.tela(t)}</div>
          <MousePointer2 className={`gm-cursor${chegou >= 1 ? " clicou" : ""}`} style={pos} size={20} />
          <span className="gm-barra"><i style={{ width: `${(t / TEMPO_MS) * 100}%` }} /></span>
        </div>
        <div className="gm-legenda">
          <span className="gm-num">{i + 1}<small>/{PASSOS.length}</small></span>
          <div><b>{p.titulo}</b><p>{p.texto}</p></div>
        </div>
        <div className="gm-pe">
          <div className="gm-pontos">{PASSOS.map((_, n) => <button key={n} type="button" aria-label={`Passo ${n + 1}`} className={n === i ? "on" : ""} onClick={() => ir(n)} />)}</div>
          <div className="gm-ctrl">
            <button type="button" aria-label="Passo anterior" onClick={() => ir(i - 1)}><ChevronLeft size={16} /></button>
            <button type="button" aria-label={tocando ? "Pausar" : "Continuar"} onClick={() => setTocando((v) => !v)}>{tocando ? <Pause size={15} /> : <Play size={15} />}</button>
            <button type="button" aria-label="Próximo passo" onClick={() => ir(i + 1)}><ChevronRight size={16} /></button>
          </div>
          <a className="gm-abrir" href={URL_MODELOS} target="_blank" rel="noopener noreferrer">Abrir Modelos de mensagem<ExternalLink size={13} /></a>
        </div>
      </DialogContent>
    </Dialog>
  );
}
