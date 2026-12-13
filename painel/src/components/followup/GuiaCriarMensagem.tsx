import { useEffect, useState, type CSSProperties, type ReactNode } from "react";
import {
  Blocks, Building2, CalendarClock, Camera, ChevronDown, ChevronLeft, ChevronRight, CircleCheck, ClipboardList, ExternalLink, File,
  FileText, Info, KeyRound, MessageSquareText, MousePointer2, Pause, Play, Plug, Plus, RefreshCw, Repeat, Rocket, Settings, Smile,
  SquarePen, Users, UsersRound, Video,
} from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";

// Passo a passo animado (roda sozinho, como um GIF) de como criar uma mensagem aprovada em Minha conta › Modelos
// (pedido do dono, 13/12). As telas copiam o painel de atendimento a partir dos prints do dono, com dados de exemplo.

const URL_MODELOS = "https://painel.lawchat.com.br/minha-conta/modelos";
const TEMPO_MS = 5600;
const TEXTO = "Oi *[NOME]*, conseguiu ver a análise do seu caso? Se quiser seguir, é só me responder por aqui.";

/** Texto que vai aparecendo letra a letra (t = milissegundos desde que o passo abriu). */
function digitando(texto: string, t: number, inicio = 500, porLetra = 40) {
  const n = Math.max(0, Math.min(texto.length, Math.floor((t - inicio) / porLetra)));
  return <>{texto.slice(0, n)}{n < texto.length && t >= inicio && <i className="gm-caret" />}</>;
}
/** Quadrado vermelho de destaque (como nos prints do dono). */
const Alvo = ({ on, children, className = "" }: { on: boolean; children: ReactNode; className?: string }) =>
  <span className={`gm-alvo${on ? " on" : ""} ${className}`}>{children}</span>;

// ---------------------------------------------------------------- telas
function Lista({ t, nova }: { t: number; nova?: boolean }) {
  const linhas: [string, string, string][] = [
    ["Boas-vindas", "Olá [NOME], recebemos seu contato. Em instantes nossa equipe te responde.", "Atendimento"],
    ["Aviso de documento", "[NOME], seu documento foi recebido. Qualquer dúvida, estamos por aqui.", "Atendimento"],
    ["Lembrete", "[Mensagem]", "Mensagem agendada"],
  ];
  return (
    <div className="gm-app">
      <aside className="gm-cfg">
        <b>Configurações</b>
        {([[Users, "Usuários", "Quem acessa a conta"], [UsersRound, "Equipes", "Departamentos"], [FileText, "Modelos de mensagens", "Modelos aprovados do WhatsApp"],
          [Building2, "Conta", "Dados da empresa"], [Blocks, "Integrações", "Canais e apps"], [Plug, "Integrações da IA", "Números de WhatsApp da IA"]] as const)
          .map(([I, n, d]) => <div key={n} className={n === "Modelos de mensagens" ? "on" : ""}><I size={11} /><span><b>{n}</b><small>{d}</small></span></div>)}
      </aside>
      <main className="gm-pag">
        <div className="gm-pag-h">
          <div><b>Modelos de mensagem</b><small>{nova ? 4 : 3} modelos encontrados</small></div>
          <div className="gm-acoes">
            <span className="gm-ic"><RefreshCw size={10} /></span><span className="gm-bt">Sincronizar</span><span className="gm-bt"><Settings size={9} />Permissões</span>
            <Alvo on={!nova && t > 900}><span className="gm-bt verde"><Plus size={10} />Novo</span></Alvo>
          </div>
        </div>
        <div className="gm-filtros"><span>Digite para pesquisar…</span><span>Todos os tipos <ChevronDown size={9} /></span><span>Todos os canais <ChevronDown size={9} /></span></div>
        <div className="gm-tab">
          <div className="gm-tab-h"><span>Modelo</span><span>Tipo</span><span>Disponibilidade</span><span>Status</span></div>
          {nova && <div className={`gm-tab-l nova${t > 2600 ? " aprovada" : ""}`}>
            <i><ClipboardList size={12} /></i><span><b>Retomada primeiro atendimento</b><small>Oi [NOME], conseguiu ver a análise do seu caso?…</small></span>
            <span>Atendimento</span><span>Número da IA</span>
            <Alvo on={t > 2600}><em className={t > 2600 ? "ativo" : "analise"}>{t > 2600 ? "ATIVO" : "EM ANÁLISE"}</em></Alvo></div>}
          {linhas.map(([n, txt, tipo]) => (
            <div key={n} className="gm-tab-l"><i><ClipboardList size={12} /></i><span><b>{n}</b><small>{txt}</small></span><span>{tipo}</span><span>Toda a empresa</span><em>ATIVO</em></div>
          ))}
        </div>
      </main>
    </div>
  );
}

function Tipos({ t }: { t: number }) {
  const tipos = [[MessageSquareText, "Atendimento", "Utilizado para iniciar ou reiniciar um atendimento via WhatsApp."],
    [SquarePen, "Resposta rápida", "Utilizado durante uma conversa em andamento."], [Rocket, "Campanha", "Utilizado para disparo em massa de mensagens."],
    [Repeat, "Sequência", "Utilizado no envio de sequências."], [CalendarClock, "Mensagem agendada", "Utilizado para disparo de mensagens agendadas."],
    [KeyRound, "Autenticação", "Utilizado para disparo de mensagens de autenticação."]] as const;
  const marcou = t > 1500;
  return (
    <div className="gm-app escuro">
      <Lista t={0} />
      <div className="gm-janela">
        <div className="gm-janela-h"><b>Modelo de mensagem</b><span>×</span></div>
        <small>Selecione o tipo do novo modelo de mensagem</small>
        {tipos.map(([I, n, d], i) => {
          const card = <div className={`gm-tipo${i === 0 && marcou ? " marcado" : ""}`}><i><I size={12} /></i><span><b>{n}</b><small>{d}</small></span>{i === 0 && marcou && <CircleCheck size={12} className="gm-ok" />}</div>;
          return i === 0 ? <Alvo key={n} on={t > 700 && t < 3000} className="bloco">{card}</Alvo> : <div key={n}>{card}</div>;
        })}
        <div className="gm-janela-pe"><span className="gm-bt">Cancelar</span><Alvo on={t > 3000}><span className="gm-bt verde">Continuar</span></Alvo></div>
      </div>
    </div>
  );
}

function Formulario({ t, foco }: { t: number; foco: "dados" | "texto" | "salvar" }) {
  const dados = foco === "dados";
  const texto = foco === "texto";
  const categoria = dados ? (t > 3900 ? "Marketing" : "Utilidade") : "Marketing";
  return (
    <div className="gm-app">
      <div className="gm-form">
        <div className="gm-form-h"><b>Modelo de mensagem</b><small>Atendimento</small></div>
        <div className="gm-form-c">
          <div className="gm-wa">
            <div className="gm-wa-cartao">
              <div className="gm-wa-midia"><span><Camera size={10} /></span><span><Video size={10} /></span><span><File size={10} /></span></div>
              <Alvo on={texto && t < 3200} className="bloco">
                <div className="gm-wa-txt">{texto ? digitando(TEXTO, t, 300, 26) : TEXTO}<Smile size={10} className="gm-wa-emo" /></div>
              </Alvo>
              <div className="gm-wa-rod">Mensagem de rodapé</div>
            </div>
            <div className="gm-wa-botao">Adicionar botão</div>
          </div>
          <div className="gm-campos">
            <label className="largo"><small>Nome *</small>
              <Alvo on={dados && t < 1700} className="bloco"><span className="gm-in">{dados ? digitando("Retomada primeiro atendimento", t, 300, 38) : "Retomada primeiro atendimento"}</span></Alvo></label>
            <label><small>Canal *</small>
              <Alvo on={dados && t >= 1700 && t < 2700} className="bloco"><span className="gm-in">Número da IA deste agente <ChevronDown size={10} /></span></Alvo></label>
            <label className="largo"><small>Disponível para *</small><span className="gm-in">Todas as equipes <ChevronDown size={10} /></span></label>
            <label className="rel"><small>Categoria * <Info size={9} /></small>
              <Alvo on={dados && t >= 2700} className="bloco"><span className="gm-in">{categoria} <ChevronDown size={10} /></span></Alvo>
              {dados && t > 2900 && t < 3900 && (
                <span className="gm-menu">
                  <span><b>Utilidade</b><small>Informação pedida pelo cliente, como situação de um pedido.</small></span>
                  <span className="on"><b>Marketing</b><small>Para iniciar ou reativar uma conversa.</small></span>
                </span>)}
            </label>
            <div className="gm-params">
              <b>Parâmetros</b><small>Defina abaixo como os parâmetros serão tratados</small>
              <div className="gm-par cab"><span>Nome</span><span>Tipo</span><span>Variável</span><span>Exemplo de uso</span></div>
              <div className="gm-par"><b>NOME</b><span className="gm-in mini">Tт <ChevronDown size={8} /></span><span className="gm-in">Informar no momento do envio <ChevronDown size={9} /></span>
                <Alvo on={texto && t >= 3200} className="bloco"><span className="gm-in">{texto ? (t > 3500 ? digitando("Maria", t, 3500, 90) : <em>Exemplo de uso</em>) : "Maria"}</span></Alvo></div>
            </div>
          </div>
        </div>
        <div className="gm-form-pe">
          <span className="gm-chave">Arquivado</span><span className="gm-chave">Rascunho</span><span className="gm-bt">Voltar</span>
          <Alvo on={foco === "salvar"}><span className="gm-bt verde">Salvar</span></Alvo>
        </div>
      </div>
    </div>
  );
}

function Escolher({ t }: { t: number }) {
  const msgs = ["Oi Maria, conseguiu ver a análise do seu caso? Se quiser seguir, é só me responder por aqui.", "Maria, ficou alguma dúvida? Posso te explicar por aqui."];
  return (
    <div className="gm-app escuro claro">
      <div className="gm-janela larga">
        <div className="gm-janela-h"><b>Mensagens de Primeiro atendimento</b><span>×</span></div>
        <small>Marque as mensagens aprovadas que podem sair nesta etapa.</small>
        {msgs.map((m, i) => {
          const on = (i === 0 && t > 1800) || (i === 1 && t > 2700);
          return <Alvo key={m} on={i === 0 && t > 600 && t < 1900} className="bloco"><div className={`gm-chk${on ? " on" : ""}`}><i>{on && "✓"}</i>{m}</div></Alvo>;
        })}
        <div className="gm-janela-pe"><span className="gm-bt"><RefreshCw size={9} />Atualizar lista</span><Alvo on={t > 3300}><span className="gm-bt verde">Usar nesta etapa</span></Alvo></div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- roteiro
// zoom: [x%, y%, escala] — a câmera chega perto do ponto do clique; cursor: [x%, y%].
interface Passo { titulo: string; texto: string; tela: (t: number) => JSX.Element; cursor: [number, number][]; zoom: [number, number, number] }
const PASSOS: Passo[] = [
  { titulo: "Abra Minha conta › Modelos de mensagens e clique em Novo", texto: "É a lista de mensagens do escritório. O botão Novo fica no canto de cima, à direita.",
    tela: (t) => <Lista t={t} />, cursor: [[92, 9]], zoom: [92, 9, 1.5] },
  { titulo: "Escolha o tipo Atendimento e clique em Continuar", texto: "Atendimento é o tipo usado para iniciar ou retomar uma conversa no WhatsApp.",
    tela: (t) => <Tipos t={t} />, cursor: [[48, 26], [66, 86]], zoom: [55, 50, 1.25] },
  { titulo: "Dê um nome, escolha o número da IA e a categoria Marketing", texto: "O nome é só para você achar depois. Em Canal, o número deste agente. Em Categoria, Marketing: é a certa para retomar conversa.",
    tela: (t) => <Formulario t={t} foco="dados" />, cursor: [[52, 18], [80, 18], [80, 30], [78, 41]], zoom: [66, 24, 1.35] },
  { titulo: "Escreva a mensagem e use [NOME] onde vai o nome", texto: "Curta, no tom de conversa e sem link. Em Exemplo de uso, coloque um nome qualquer, como Maria: a Meta pede isso para aprovar.",
    tela: (t) => <Formulario t={t} foco="texto" />, cursor: [[14, 30], [80, 50]], zoom: [45, 40, 1.2] },
  { titulo: "Clique em Salvar", texto: "A mensagem vai para a Meta analisar.",
    tela: (t) => <Formulario t={t} foco="salvar" />, cursor: [[95, 96]], zoom: [96, 97, 1.45] },
  { titulo: "Espere a Meta aprovar", texto: "Costuma levar de alguns minutos a 24 horas. Quando aprovar, a mensagem aparece como ATIVO na lista.",
    tela: (t) => <Lista t={t} nova />, cursor: [[92, 47]], zoom: [70, 45, 1.3] },
  { titulo: "Volte aqui e escolha a mensagem na etapa", texto: "Na aba Número oficial, clique em Escolher, depois em Atualizar lista, e marque a mensagem. Crie pelo menos 2 por etapa, com textos diferentes.",
    tela: (t) => <Escolher t={t} />, cursor: [[22, 40], [22, 58], [82, 84]], zoom: [50, 55, 1.15] },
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
    }, 50);
    return () => window.clearInterval(id);
  }, [aberto, tocando, i]); // eslint-disable-line react-hooks/exhaustive-deps
  const ir = (n: number) => { setI((n + PASSOS.length) % PASSOS.length); setT(0); };
  const p = PASSOS[i];
  // Cursor: percorre os pontos do passo, dividindo o tempo entre eles.
  const fatia = (TEMPO_MS - 800) / p.cursor.length;
  const k = Math.min(p.cursor.length - 1, Math.floor(t / fatia));
  const de = k === 0 ? [50, 60] : p.cursor[k - 1];
  const ate = p.cursor[k];
  const ida = Math.min(1, ((t - k * fatia) / 700));
  const suave = 1 - (1 - ida) ** 3;
  const cursor: CSSProperties = { left: `${de[0] + (ate[0] - de[0]) * suave}%`, top: `${de[1] + (ate[1] - de[1]) * suave}%` };
  // Câmera: aproxima depois de 0,6 s e volta no fim do passo.
  const [zx, zy, ze] = p.zoom;
  const perto = t > 600 && t < TEMPO_MS - 700;
  const camera: CSSProperties = { transformOrigin: `${zx}% ${zy}%`, transform: `scale(${perto ? ze : 1})` };

  return (
    <Dialog open={aberto} onOpenChange={(v) => { if (!v) aoFechar(); }}>
      <DialogContent className="sm:max-w-3xl gm">
        <DialogHeader>
          <DialogTitle>Como criar uma mensagem aprovada</DialogTitle>
          <DialogDescription>Leva uns 2 minutos em Minha conta › Modelos. Depois a Meta aprova, e a mensagem fica disponível para escolher aqui.</DialogDescription>
        </DialogHeader>
        <div className="gm-palco" onClick={() => setTocando((v) => !v)} title={tocando ? "Pausar" : "Continuar"}>
          <div key={i} className="gm-quadro">
            <div className="gm-camera" style={camera}>
              {p.tela(t)}
              <MousePointer2 className={`gm-cursor${ida >= 1 ? " clicou" : ""}`} style={cursor} size={18} key={k} />
            </div>
          </div>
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
