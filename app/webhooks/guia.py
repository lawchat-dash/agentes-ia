"""O guia que o escritório entrega ao técnico dele: uma página só, sem script, que abre no navegador e dá para imprimir.

Os eventos, os campos, os exemplos e os prazos saem do próprio código (eventos.py, dados.py, fila.py): evento ou campo
novo entra aqui sozinho, e o guia nunca conta uma regra diferente da que vale. Os códigos de conferir a assinatura são
rodados nos testes (tests/test_webhooks_regras.py).
"""

from __future__ import annotations

import html as _html
import json
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from app.webhooks import dados, envio, eventos, fila

NODE = '''const crypto = require("crypto");

// corpo = o texto da requisição como chegou, antes de virar objeto
function veioDaLawChat(cabecalhos, corpo, chave) {
  const id = cabecalhos["webhook-id"];
  const momento = cabecalhos["webhook-timestamp"];
  if (!id || !momento || Math.abs(Date.now() / 1000 - Number(momento)) > 300) return false;
  const segredo = Buffer.from(chave.replace("whsec_", ""), "base64");
  const certa = crypto.createHmac("sha256", segredo).update(`${id}.${momento}.${corpo}`).digest("base64");
  return (cabecalhos["webhook-signature"] || "").split(" ").some((parte) => {
    const recebida = Buffer.from(parte.split(",")[1] || "");
    return recebida.length === certa.length && crypto.timingSafeEqual(recebida, Buffer.from(certa));
  });
}'''

PYTHON = '''import base64, hashlib, hmac, time

# corpo = os bytes da requisição como chegaram, antes de virar objeto
def veio_da_lawchat(cabecalhos, corpo, chave):
    id_evento, momento = cabecalhos.get("webhook-id", ""), cabecalhos.get("webhook-timestamp", "")
    if not momento.isdigit() or abs(time.time() - int(momento)) > 300:
        return False
    segredo = base64.b64decode(chave.removeprefix("whsec_"))
    conta = hmac.new(segredo, f"{id_evento}.{momento}.".encode() + corpo, hashlib.sha256).digest()
    certa = base64.b64encode(conta).decode()
    recebidas = cabecalhos.get("webhook-signature", "").split()
    return any(hmac.compare_digest(certa, parte.partition(",")[2]) for parte in recebidas)'''

PHP = '''// $corpo = file_get_contents("php://input"); $cabecalhos = array_change_key_case(getallheaders());
function veioDaLawChat(array $cabecalhos, string $corpo, string $chave): bool {
    $id = $cabecalhos["webhook-id"] ?? "";
    $momento = $cabecalhos["webhook-timestamp"] ?? "0";
    if (abs(time() - (int) $momento) > 300) return false;
    $segredo = base64_decode(substr($chave, strlen("whsec_")));
    $certa = base64_encode(hash_hmac("sha256", "$id.$momento.$corpo", $segredo, true));
    foreach (explode(" ", $cabecalhos["webhook-signature"] ?? "") as $parte) {
        if (hash_equals($certa, explode(",", $parte)[1] ?? "")) return true;
    }
    return false;
}'''

_RECEBER = '''app.post("/webhook", express.raw({ type: "application/json" }), async (req, res) => {
  const corpo = req.body.toString("utf8");
  if (!veioDaLawChat(req.headers, corpo, process.env.CHAVE_LAWCHAT)) return res.sendStatus(401);
  const novo = await guardarSeNovo(req.headers["webhook-id"], corpo);   // índice único no código
  res.sendStatus(200);                                                  // responde logo
  if (novo) processar(JSON.parse(corpo));                               // cadastra o cliente com calma
});'''

# Para o técnico conferir a conta dele antes de receber o primeiro envio (a assinatura é calculada em html()).
EXEMPLO_DE_CONTA = {"chave": "whsec_bGF3Y2hhdC1jaGF2ZS1kZS1leGVtcGxvLTAwMDE=", "id": "evt_exemplo", "corpo": '{"evento":"contrato_assinado"}'}

_CSS = '''
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; background: #fff; color: #22302a; font: 15px/1.6 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 900px; margin: 0 auto; padding: 32px 24px 64px; }
h1 { margin: 0; font-size: 28px; line-height: 1.25; color: #0c1811; }
h2 { margin: 44px 0 10px; font-size: 20px; color: #0c1811; }
h3 { margin: 24px 0 8px; font-size: 15px; color: #0c1811; }
p, ul, ol { margin: 8px 0 12px; } li { margin: 4px 0; } ul, ol { padding-left: 22px; }
a { color: #0f766e; }
.sub { margin: 6px 0 0; font-size: 16px; color: #56655c; }
nav { margin: 22px 0 0; padding: 14px 18px; border: 1px solid #e2e9e4; border-radius: 12px; background: #f8faf9; display: flex; flex-wrap: wrap; gap: 6px 18px; font-size: 14px; }
code { font: 13px/1.5 ui-monospace, "Cascadia Mono", Menlo, Consolas, monospace; background: #f1f5f2; padding: 1px 5px; border-radius: 5px; overflow-wrap: anywhere; }
pre { margin: 10px 0 14px; padding: 14px 16px; border-radius: 12px; background: #0f1a14; color: #dbe7df; overflow-x: auto; }
pre code { background: none; padding: 0; font-size: 12.5px; line-height: 1.6; overflow-wrap: normal; }
.tabela { overflow-x: auto; margin: 10px 0 16px; border: 1px solid #e2e9e4; border-radius: 12px; }
table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
th, td { padding: 8px 12px; text-align: left; vertical-align: top; border-top: 1px solid #e9efeb; }
thead th { border-top: 0; background: #f8faf9; font-size: 12.5px; color: #56655c; }
td.v { color: #56655c; overflow-wrap: anywhere; }
.nota { margin: 12px 0; padding: 12px 16px; border-left: 4px solid #0f766e; border-radius: 0 10px 10px 0; background: #ecf7f5; }
.nota.cuidado { border-color: #d6a21a; background: #fffaeb; }
.selo { display: inline-block; margin-left: 6px; padding: 0 7px; border-radius: 6px; background: #fdf1d3; color: #7a5a0a; font-size: 11.5px; font-weight: 600; }
details { margin: 8px 0; border: 1px solid #e2e9e4; border-radius: 12px; }
summary { padding: 11px 16px; cursor: pointer; }
summary b { color: #0c1811; } summary code { margin-left: 6px; } summary span { display: block; font-size: 13.5px; color: #56655c; }
details pre { margin: 0; border-radius: 0 0 11px 11px; }
footer { margin-top: 48px; padding-top: 16px; border-top: 1px solid #e2e9e4; font-size: 13px; color: #56655c; }
@media print { main { max-width: none; padding: 0; } nav { display: none; } pre { background: #f5f7f6; color: #22302a; white-space: pre-wrap; }
  details::details-content { display: block; content-visibility: visible; } h2, h3, summary { break-after: avoid; } }
'''


def _t(texto: Any) -> str:
    return _html.escape(str(texto), quote=False)


def _codigo(texto: str) -> str:
    return f"<pre><code>{_t(texto)}</code></pre>"


def _json(valor: Any) -> str:
    return _codigo(json.dumps(valor, ensure_ascii=False, indent=2))


def _tabela(titulos: tuple[str, ...], linhas: list[tuple[str, ...]]) -> str:
    """As células já vêm prontas (HTML)."""
    cabeca = "".join(f"<th>{_t(t)}</th>" for t in titulos)
    corpo = "".join("<tr>" + "".join(f"<td{' class=v' if n == 2 else ''}>{c}</td>" for n, c in enumerate(linha)) + "</tr>" for linha in linhas)
    return f'<div class="tabela"><table><thead><tr>{cabeca}</tr></thead><tbody>{corpo}</tbody></table></div>'


def tempo(segundos: float) -> str:
    """60 → "1 minuto"; 7200 → "2 horas"."""
    n, nome = (segundos / 3600, "hora") if segundos >= 3600 else (segundos / 60, "minuto")
    return f"{n:g} {nome}{'' if n == 1 else 's'}"


def _campos(pacote: dict[str, Any]) -> str:
    def linhas(campos: Any) -> list[tuple[str, ...]]:
        saida = []
        for caminho, nome in campos:
            valor = dados._pegar(pacote, caminho)
            texto = "null" if valor is None else valor if isinstance(valor, str) else json.dumps(valor)
            texto = " ".join(str(texto).split())
            saida.append((f"<code>{_t(caminho)}</code>", _t(nome), _t(texto[:90] + ("…" if len(texto) > 90 else ""))))
        return saida

    titulos = ("Campo", "O que é", "Exemplo")
    partes = ["<h3>Sempre vão</h3>", _tabela(titulos, linhas((*dados.SEMPRE, ("versao", "Versão deste formato"))))]
    for b in dados.BLOCOS:
        selo = "" if b["padrao"] else '<span class="selo">só se o escritório ligar</span>'
        partes += [f"<h3>{_t(b['nome'])}{selo}</h3>", _tabela(titulos, linhas(b["campos"]))]
    return "".join(partes)


def _eventos(quando: datetime) -> str:
    partes = []
    for grupo in eventos.grupos_para_tela():
        partes.append(f"<h3>{_t(grupo['titulo'])}</h3>")
        for e in grupo["eventos"]:
            corpo = dados.moldar(dados.exemplo(e["chave"], teste=False, quando=quando), {"blocos": dados.PADRAO})
            partes.append(f"<details><summary><b>{_t(e['nome'])}</b><code>{_t(e['chave'])}</code><span>{_t(e['descricao'])}</span></summary>"
                          f"{_json(corpo)}</details>")
    return "".join(partes)


@lru_cache(maxsize=1)
def html() -> str:
    quando = datetime(2027, 1, 12, 17, 32, 10, tzinfo=timezone.utc)
    completo = dados.exemplo(eventos.ASSINADO, teste=False, quando=quando)
    enxuto = dados.moldar(completo, {"blocos": [*dados.PADRAO, "dados_contrato"]})
    vezes, dias = len(fila.ESPERAS_S) + 1, round(sum(fila.ESPERAS_S) / 86400)
    esperas = ", ".join(tempo(s) for s in fila.ESPERAS_S[:-1]) + f" e mais {tempo(fila.ESPERAS_S[-1])}"
    espera_s, momento = int(envio.RESPONDER_S), int(quando.timestamp())
    assinado = lambda chave, id_evento, corpo: envio.assinar(chave, id_evento, momento, corpo.encode())      # noqa: E731
    conta = EXEMPLO_DE_CONTA
    respostas = [
        ("<b>200 a 299</b>", "Recebido. Não mandamos de novo."),
        ("<b>409</b>", "Você já tinha esse registro. Conta como recebido."),
        ("<b>410</b>", "Esse endereço foi desativado. Desligamos o webhook na hora e avisamos o escritório."),
        ("<b>429</b> ou <b>503</b>", "Espere um pouco. Tentamos depois, respeitando o cabeçalho <code>Retry-After</code> se ele vier."),
        ("<b>300 a 399</b>", "Falha: não seguimos redirecionamento. Cadastre o endereço final."),
        ("<b>Qualquer outra</b>, ou nenhuma em " + f"{espera_s} segundos", "Falha. Tentamos de novo mais tarde."),
    ]
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Webhooks da LawChat: guia para o técnico</title><style>{_CSS}</style></head><body><main>
<h1>Webhooks da LawChat</h1>
<p class="sub">Guia para quem cuida do sistema do escritório.</p>
<nav><a href="#comeco">Começo</a><a href="#exemplo">Exemplo completo</a><a href="#campos">Campos</a><a href="#eventos">Eventos</a>
<a href="#assinatura">Assinatura</a><a href="#tentativas">Respostas e tentativas</a><a href="#duvidas">Dúvidas</a></nav>

<h2 id="comeco">Começo</h2>
<p>Quando algo acontece no atendimento (contrato assinado, mudança de departamento, cliente pediu uma pessoa...), a LawChat manda
um <code>POST</code> com um JSON para o endereço que o escritório cadastrou. O seu sistema recebe e faz o que precisar: cadastrar o
cliente, abrir uma tarefa, avisar alguém.</p>
<ol>
<li>Crie um endereço <code>https</code> no seu sistema que aceite <code>POST</code> com <code>Content-Type: application/json</code> (em
UTF-8). Precisa ter nome, não número de IP, e não pode redirecionar. Em <b>Requisição HTTP</b> o escritório também escolhe
<code>PUT</code> ou <code>PATCH</code> e pode mandar uma chave de acesso sua: token, usuário e senha ou um cabeçalho próprio.</li>
<li><b>Responda 200 em até {espera_s} segundos.</b> Se o trabalho for demorado, guarde, responda e só depois processe.</li>
<li><b>Guarde o código do evento</b> (cabeçalho <code>webhook-id</code>, igual ao campo <code>id</code>) e ignore se ele chegar de novo.
Uma nova tentativa vem sempre com o mesmo código, então ninguém é cadastrado duas vezes.</li>
<li><b>Confira a assinatura</b> com a chave que apareceu ao criar o webhook. É o que garante que o envio veio da LawChat.</li>
<li>No painel, em Integrações › Webhooks, cole o endereço, escolha os eventos e aperte <b>Testar</b>. O teste manda um cliente de
mentira com <code>"teste": true</code> e “(teste)” no fim do nome.</li>
</ol>
<div class="nota cuidado">Quando <code>teste</code> for <code>true</code>, não cadastre: é o botão Testar ou uma conversa de teste do escritório.</div>
<div class="nota">Um mesmo momento pode gerar mais de um evento (ex.: <code>lead_qualificado</code> e <code>mudou_departamento</code>). Olhe
sempre o campo <code>evento</code> e responda 200 também aos que você não usa.</div>

<h2 id="exemplo">Exemplo completo: contrato assinado</h2>
<p>Os cabeçalhos que vão em todo envio:</p>
{_codigo(f'''POST /webhook HTTP/1.1
Content-Type: application/json
User-Agent: {envio.AGENTE}
webhook-id: {completo["id"]}
webhook-timestamp: {momento}
webhook-signature: {assinado(conta["chave"], completo["id"], dados.escrever(enxuto))}''')}
<p>E o corpo, com o bloco “Dados pessoais do contrato” ligado (ele chega numa linha só; aqui está aberto para ler):</p>
{_json(enxuto)}

<h2 id="campos">Campos</h2>
<ul>
<li>Dado que ainda não existe vai como <code>null</code>; um grupo inteiro sem dado (ex.: <code>contrato</code> antes do contrato) também.</li>
<li>Datas no horário de Brasília com o fuso escrito: <code>{completo["ocorrido_em"]}</code>.</li>
<li>Telefone só com números, começando por 55. <code>cliente.id</code> é sempre o mesmo para o mesmo cliente.</li>
<li>Os códigos de departamento mais comuns: <code>sdr</code>, <code>closer</code>, <code>contratos</code>, <code>assinatura</code>,
<code>contrato_assinado</code> e <code>desqualificado</code>.</li>
<li><code>contrato.situacao</code>: <code>aguardando_assinatura</code>, <code>assinado</code>, <code>cancelado</code> ou
<code>substituido</code>. <code>departamento.mudou_por</code>: <code>ia</code>, <code>equipe</code> ou <code>sistema</code>.</li>
<li><code>contrato.confirmado_por</code>, no contrato assinado: <code>assinador</code> (assinou na ZapSign ou na TramitaSign),
<code>equipe</code> (o escritório conferiu) ou <code>card</code> (a equipe moveu o card para a etapa de contrato, ou o cliente disse que
assinou). Para cadastrar só com a assinatura registrada, use apenas <code>assinador</code>.</li>
<li>Os dados pessoais do contrato são texto, como foram escritos nele: tire a pontuação do CPF e do CEP antes de comparar.</li>
<li>Podemos acrescentar campos e eventos: ignore o que não conhecer, em vez de recusar.</li>
</ul>
{_campos(completo)}
<div class="nota">Em <b>Requisição HTTP</b> o escritório também pode escolher só alguns campos e dar a eles os nomes que o seu sistema
espera. Aí o corpo leva exatamente o que ele montou, e o código do evento continua no cabeçalho <code>webhook-id</code>.</div>

<h2 id="eventos">Eventos</h2>
<p>O campo <code>evento</code> traz o código. Clique em um evento para ver o exemplo dele.</p>
{_eventos(quando)}

<h2 id="assinatura">Conferir a assinatura</h2>
<p>Segue o padrão aberto <a href="https://www.standardwebhooks.com" target="_blank" rel="noopener">Standard Webhooks</a>, que tem biblioteca pronta para
várias linguagens. Para fazer na mão: junte <code>webhook-id</code>, <code>webhook-timestamp</code> e o corpo <b>como chegou</b>, com um
ponto entre eles; calcule o HMAC-SHA256 com a chave (a parte depois de <code>whsec_</code>, em base64) e compare com
<code>webhook-signature</code>. Recuse se o horário tiver mais de 5 minutos.</p>
<p>Para conferir o seu código, estes valores têm de bater:</p>
{_codigo(f'''chave:              {conta["chave"]}
webhook-id:         {conta["id"]}
webhook-timestamp:  {momento}
corpo:              {conta["corpo"]}
webhook-signature:  {assinado(conta["chave"], conta["id"], conta["corpo"])}''')}
<p>O horário deste exemplo é fixo: para conferir a conta com os códigos abaixo, desligue por um momento a checagem dos 5 minutos.</p>
<h3>Node.js</h3>{_codigo(NODE)}
<h3>Recebendo com Express</h3>{_codigo(_RECEBER)}
<h3>Python</h3>{_codigo(PYTHON)}
<h3>PHP</h3>{_codigo(PHP)}
<p>Trocou a chave no painel? Por 24 horas vão as duas assinaturas, separadas por espaço (a nova e a antiga). Os códigos acima já
aceitam qualquer uma delas.</p>

<h2 id="tentativas">Respostas e novas tentativas</h2>
{_tabela(("Sua resposta", "O que acontece"), respostas)}
<p>Depois de uma falha tentamos de novo em {esperas}: são {vezes} tentativas em cerca de {dias} dias. Se nesse tempo todo nada for
recebido, o webhook é desligado e o escritório é avisado. O que não chegou fica guardado por {fila.GUARDAR_DIAS} dias e pode ser
reenviado pelo histórico, no painel.</p>

<h2 id="duvidas">Dúvidas</h2>
<h3>Os eventos chegam em ordem?</h3>
<p>Quase sempre, mas uma nova tentativa pode chegar depois de um evento mais novo. Para saber a ordem, use <code>ocorrido_em</code>.</p>
<h3>O contrato assinado pode chegar duas vezes?</h3>
<p>Sai uma vez só por atendimento (<code>caso.id</code>), tenha sido assinado pela ZapSign, pela TramitaSign, conferido pela equipe ou pelo card (veja <code>contrato.confirmado_por</code>). Se a sua resposta se perder no
caminho, a nova tentativa vem com o mesmo código. O mesmo cliente pode fechar outro caso depois: use <code>cliente.id</code> para não
cadastrar a pessoa de novo.</p>
<h3>Por que um evento não se repetiu?</h3>
<p>O mesmo aviso, para o mesmo atendimento, sai no máximo uma vez a cada {eventos.JANELA_H} horas. Mudança de departamento e contrato
saem sempre.</p>
<h3>Meu sistema ficou fora do ar. Perdi alguma coisa?</h3>
<p>Não. O atendimento segue normal e os envios esperam na fila. Quando o seu sistema voltar, o que ficou para trás sai em seguida. Se
ele ficar fora por mais de {dias} dias, o webhook é desligado, mas continuamos anotando o que acontece: ao ligar de novo, o
escritório reenvia tudo com um botão (até {fila.GUARDAR_DIAS} dias).</p>
<h3>Posso liberar só o IP da LawChat?</h3>
<p>O endereço de saída pode mudar. Confie na assinatura: ela funciona de qualquer lugar.</p>
<h3>Uso Make, n8n ou Zapier. Preciso disso tudo?</h3>
<p>Não. Crie o gatilho de webhook lá (Make: <i>Custom webhook</i>; n8n: nó <i>Webhook</i>, com o endereço de produção; Zapier:
<i>Catch Hook</i>), cole o endereço no painel e aperte Testar para a ferramenta aprender os campos.</p>
<h3>Que cuidado devo ter com os dados?</h3>
<p>São dados pessoais e de saúde de clientes do escritório. Receba só por <code>https</code>, não grave o corpo em log aberto e peça para
o escritório ligar apenas os campos que o seu sistema usa.</p>
<footer>LawChat · formato versão {dados.VERSAO}</footer>
</main></body></html>"""
