// Filtro do Placar da IA em lista suspensa bonita (11/12, pedido do dono: a lista nativa do navegador ficava feia).
// Radix Select: abre um cartão com as opções, a marcada com ✓; "" (todos) vira o valor interno "__todos".
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

const TODOS = "__todos";

export function FiltroPilula({ valor, aoMudar, opcoes, rotulo, todos }: {
  valor: string; aoMudar: (v: string) => void; opcoes: [string, string][]; rotulo: string; todos?: string;
}) {
  const ativo = Boolean(valor) && valor !== "todos";
  return (
    <Select value={valor || TODOS} onValueChange={(v) => aoMudar(v === TODOS ? "" : v)}>
      <SelectTrigger aria-label={rotulo} className={`pl-filtro${ativo ? " on" : ""}`}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent className="pl-filtro-lista">
        {todos && <SelectItem value={TODOS}>{todos}</SelectItem>}
        {opcoes.map(([v, r]) => <SelectItem key={v} value={v}>{r}</SelectItem>)}
      </SelectContent>
    </Select>
  );
}
