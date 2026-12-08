/**
 * Gravar o roteiro pelo celular (/g/:token), sem login. Aberto pelo QR code da ativação (passo Áudios › Gravar com a voz
 * da equipe › Gravar pelo celular). Mostra só o roteiro daquele produto: a lista de partes e o mesmo gravador do painel.
 * Cada gravação vai para /api/publico/gravar/{token}/partes/{id}; o computador vê aparecer sozinho.
 */
import { useEffect, useState } from "react";
import { CheckCircle2, ChevronDown, Mic, Video } from "lucide-react";
import { GravadorParte } from "@/components/roteiro/GravadorParte";
import type { ParteRoteiro } from "@/components/roteiro/tipos";
import "@/components/roteiro/roteiro.css";
import "@/components/roteiro/vozesProntas.css";
import "./gravarCelular.css";

interface Roteiro { escritorio: string; produto: { nome: string }; partes: ParteRoteiro[]; liberado: boolean; motivo: string | null }

const feita = (p: ParteRoteiro) => !!p.gravacao;

export default function GravarCelular() {
  const token = window.location.pathname.replace(/^\/g\//, "").replace(/\/+$/, "");
  const [dados, setDados] = useState<Roteiro | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [aberta, setAberta] = useState<string | null>(null);

  useEffect(() => {
    fetch(`/api/publico/gravar/${encodeURIComponent(token)}`)
      .then(async (r) => {
        const corpo = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(corpo?.detail || "Este link não vale mais. Gere outro no computador.");
        return corpo as Roteiro;
      })
      .then((d) => {
        setDados(d);
        setAberta(d.partes.find((p) => !feita(p))?.id ?? null);   // abre a primeira que falta
      })
      .catch((e) => setErro((e as Error).message));
  }, [token]);

  if (erro) return <div className="gc"><div className="gc-erro"><b>Não deu para abrir</b><p>{erro}</p></div></div>;
  if (!dados) return <div className="gc"><div className="gc-carregando"><span className="gc-giro" />Abrindo o roteiro…</div></div>;

  const total = dados.partes.length;
  const prontas = dados.partes.filter(feita).length;
  const atualizar = (nova: ParteRoteiro) => {
    setDados((d) => {
      if (!d) return d;
      const partes = d.partes.map((p) => (p.id === nova.id ? { ...p, ...nova } : p));
      const proxima = partes.find((p) => !feita(p));
      setAberta(proxima?.id ?? null);                             // depois de salvar, já abre a próxima que falta
      return { ...d, partes };
    });
  };

  return (
    <div className="gc">
      <header className="gc-topo">
        <span className="gc-olho"><Mic size={13} />Gravar pelo celular</span>
        <h1>{dados.produto.nome}</h1>
        {dados.escritorio && <p>{dados.escritorio}</p>}
        <div className="gc-prog"><div style={{ width: `${total ? (prontas / total) * 100 : 0}%` }} /></div>
        <small>{prontas} de {total} gravadas · o que você grava aparece sozinho no computador</small>
      </header>
      {!dados.liberado && <div className="gc-erro"><p>{dados.motivo ?? "O plano desta conta não grava roteiro."}</p></div>}
      <ol className="gc-lista">
        {dados.partes.map((p, i) => {
          const ok = feita(p);
          const aqui = aberta === p.id;
          return (
            <li key={p.id} className={`gc-parte ${ok ? "ok" : ""} ${aqui ? "aberta" : ""}`}>
              <button type="button" className="gc-cab" onClick={() => setAberta(aqui ? null : p.id)}>
                <span className="gc-n">{ok ? <CheckCircle2 size={18} /> : i + 1}</span>
                <span className="gc-tit"><small>{p.tipo === "video" ? <><Video size={11} />Vídeo</> : <><Mic size={11} />Áudio</>}</small><b>{p.titulo}</b></span>
                <span className="gc-st">{ok ? "Gravada" : "Falta"}</span>
                <ChevronDown size={18} className="gc-seta" />
              </button>
              {aqui && (
                <div className="gc-corpo">
                  <GravadorParte parte={p} aoMudar={atualizar} liberado={dados.liberado}
                    urlEnvio={`/publico/gravar/${encodeURIComponent(token)}/partes/${p.id}`} />
                </div>
              )}
            </li>
          );
        })}
      </ol>
      {total > 0 && prontas === total && (
        <div className="gc-fim"><CheckCircle2 size={22} /><div><b>Tudo gravado!</b><p>Pode voltar para o computador e seguir a ativação.</p></div></div>
      )}
    </div>
  );
}
