import { Component, lazy as lazyReact, type ComponentType, type ReactNode } from "react";

// Baixar o arquivo de uma tela pode falhar por um instante (deploy trocando a versão, rede piscando): tenta de novo
// antes de desistir. Se continuar falhando, a CaixaDeErroDaTela mostra um aviso com "Recarregar" em vez de deixar a
// tela presa no carregamento.
export function lazy<T extends ComponentType<any>>(importar: () => Promise<{ default: T }>) {
  return lazyReact(async () => {
    let ultimoErro: unknown;
    for (const espera of [0, 1000, 3000]) {
      if (espera) await new Promise((ok) => window.setTimeout(ok, espera));
      try {
        const m = await importar();
        if (m && m.default) return m;
      } catch (erro) { ultimoErro = erro; }
    }
    throw ultimoErro ?? new Error("Não deu para abrir esta tela.");
  });
}

export class CaixaDeErroDaTela extends Component<{ chave: string; children: ReactNode }, { erro: boolean; chave: string }> {
  state = { erro: false, chave: this.props.chave };
  static getDerivedStateFromError() { return { erro: true }; }
  static getDerivedStateFromProps(p: { chave: string }, s: { erro: boolean; chave: string }) {
    return p.chave !== s.chave ? { erro: false, chave: p.chave } : null;   // mudou de tela: tenta de novo
  }
  componentDidCatch(erro: unknown) { console.error("tela falhou ao abrir", erro); }
  render() {
    if (!this.state.erro) return this.props.children;
    return (
      <div className="card" style={{ padding: 24, maxWidth: 520, margin: "40px auto", textAlign: "center" }}>
        <h3 style={{ margin: "0 0 6px" }}>Não deu para abrir esta tela</h3>
        <p className="muted" style={{ margin: "0 0 16px" }}>Pode ser uma atualização do painel ou a internet oscilando. Recarregue para tentar de novo.</p>
        <button className="btn primary" onClick={() => window.location.reload()}>Recarregar</button>
      </div>
    );
  }
}
