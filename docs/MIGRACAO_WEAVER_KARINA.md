# Migração Weaver → sistema novo — Karina Guimarães (BPC Autismo)

12/12/2026. Levantamento só de leitura no projeto **AGENT WEAVER** (`iufswlfeceviybrbpbaq`). Segue o roteiro testado no
Gasparotto ([MIGRACAO_CLIENTES_ANTIGOS_OURO.md](MIGRACAO_CLIENTES_ANTIGOS_OURO.md), parte A); aqui só o que muda.

## 1. O cliente

| | Weaver | Sistema novo |
|---|---|---|
| Conta | `clientes.id_ulid = 7232ea53…` (= conta Helena), `sistemaia_contas.id = 350edc53…`, plano 3 | escritório `92826bb2…` **já existe** (sincronizado em 26/11), **vazio**: sem token, canal, agente, ZapSign, leads |
| Agente | **Elisa** (agentes.id 10), número **5531972084380**, conexão 10 | — |
| Produto | "BPC/LOAS Autismo, TDAH e TOD · Mídia" 1.0.0 | **BPC Autismo v2 (2.5.0)**, o mesmo da Emma (Elson) em produção |
| Leads | **475** (desde 23/09/2026) | — |
| Mensagens | **20.113** em `mensagens`, todas com hora: lead 8.478 · IA 4.977 · equipe 6.658 | — |
| Equipe | atende muito (Raquel, `*Raquel:*`, 1.926 áudios) | — |

## 2. Por que é mais fácil que o n8n

- **Conversa completa e limpa**: `mensagens` tem tudo, com hora e quem falou: `origem = gateway` (lead), `ai_agent`
  (IA), `plataforma` (equipe pela Helena). 99,6% ligadas ao lead (`id_conversa → conversas_agentes.id_lead`).
  Não precisa da `memoria` (LangChain, 18 mil linhas) nem adivinhar quem foi a equipe.
- **Mesma estrutura de etapas** (sdr, closer, contratos, assinatura, desqualificado, contratoassinado, iadesativada) e
  `lead.ia_ligada` dizendo se a equipe desligou a IA.
- **Helena igual à nossa**: as 7 etiquetas padrão já existem com os mesmos nomes; um painel de CRM (`ea1234b6…`) com as
  6 colunas já tipadas (SDR, COMERCIAL, CONTRATO, AGUARDANDO_ASSINATURA, CONTRATO_ASSINADO, DESQUALIFICADO).
- **Volume pequeno**: 475 leads cabem num lote de carga em bloco (alguns segundos).

## 3. De → para

| Weaver | Sistema novo |
|---|---|
| `lead.etapa_atual` sdr/closer/contratos/assinatura/desqualificado | mesma etapa do agente v2 |
| `contratoassinado` | contrato_assinado (encerrado) |
| `iadesativada` ou `ia_ligada = false` com conversa da equipe | pausado `desativada_pela_equipe` (IA + equipe) |
| `mensagens` gateway / ai_agent / plataforma | autor lead / ia / humano, `id_externo = weaver:<id>`, preso a turno fechado |
| mídia (`arquivo_url`, AUDIO/VIDEO/IMAGE) | `url_midia` + texto do marcador; transcrição quando o Weaver já tem ("[O atendente enviou um vídeo. O que é falado nele: …]") |
| card | **ler a coluna na Helena** (o `card.id_etapa` do Weaver ficou no SDR para 374 de 394: não acompanha o painel) |
| contrato | Helena (coluna Contrato Assinado) + ZapSign dela (`sistemaia_integracoes` provedor zapsign, ativo, com webhook) |
| `followups` (380) | não importa; na virada, agendar o 1º toque de quem estava na cadência (como no Gasparotto) |

**Decisões por lead** como no Gasparotto (etapa × coluna do card × ZapSign), em `.migracao_privada/` (fora do git).

## 4. Produto: v2 com os ajustes dela

Base = **BPC Autismo v2**. Trazer do prompt dela (comparação de 12/12):

- **Dados do escritório**: "Karina Guimarães Advocacia Previdenciária", CNPJ 62.938.474/0001-36, Av. Cula Mangabeira
  210, salas 901/903, Centro, Montes Claros/MG, CEP 39.401-696, e-mail escritorioadv1996@outlook.com, telefone
  (38) 99740-1040, site, avaliação Google `https://g.page/r/Ceqxf4yjaajgEBM/review`. Endereço: "atendimento online"
  primeiro, endereço só se insistir (igual ao v2).
- **Honorários**: 3 salários mínimos em até 6x + 30% dos atrasados; se o BPC não sair, não paga nada (conferir com o
  áudio `honorarios.ogg`).
- **Mídias** (bucket `agent-media/350edc53…/`): vídeo inicial, como funciona o BPC, honorários, assinatura (áudio e
  vídeo) e 9 objeções → casar com as partes do roteiro v2. O v2 tem áudios que ela não tem (grupo familiar, 3 de
  laudo): ficam em texto ou na voz pronta.
- **Regras**: as do v2 valem (as dela são versões antigas da mesma regra). Diferença real a confirmar com ela: o
  **teto de R$ 4.000 de renda total** (no v2 não existe; acima de R$ 1.000 por pessoa sem gasto comprovado desqualifica).
- Fora do prompt dela, errado ou proibido no v2: salário mínimo fixo R$ 1.621, oferecer videochamada, "imprimir o
  contrato", "já analisei o caso", "chances de aprovação".

## 5. Código a ajustar antes (vale para todo cliente Weaver)

As correções do Gasparotto olham o prefixo `n8n:` do `id_externo`. Para o Weaver:
1. Placar (defeitos) e "assinou na conversa": excluir também `weaver:` (generalizar para "mensagem importada").
2. Script de exportação Weaver → arquivo da carga em bloco (`carga_bloco_n8n.py` serve; só muda a leitura). Marca
   `origem.importado_de = 'weaver'` (o filtro "IA Weaver" do Placar já existe).
3. Simulação de memória com 3 leads reais antes de ligar.

## 6. Ordem

1. Onboarding da conta `92826bb2` (token Helena, canal 5531972084380, webhook, CRM no painel `ea1234b6`, ZapSign).
2. Produto v2 em **modo teste**, agente **Elisa**, dados e honorários dela, mídias casadas, 1 contrato de teste.
3. Ajustes de código (seção 5) com testes.
4. Exportar + carga em bloco (1 conexão, vigia) + conferência (contratos contra a Helena).
5. Virada: desligar a Elisa no Weaver (`agentes.ativo`/`ia_ligada`) → limpar duplicadas → ligar a Elisa nova → follow-up
   de quem estava na cadência → vigiar 2 h.

## 7. Decisões (dono, 12/12)

- **Teto de R$ 4.000 de renda total da família: mantém** ("muito importante para ela"). Entra como ajuste no prompt do
  agente dela (SDR): renda por pessoa acima de R$ 810,50 e renda total até R$ 4.000 segue a regra de gastos/análise do
  v2; renda total acima de R$ 4.000 desqualifica. O resto das regras é o v2.
- **Áudios: voz própria** com os que ela gravou; as partes sem gravação (grupo familiar, laudo) ficam **em texto**.
- OAB, horário de atendimento e YouTube: campos opcionais em Ajustes; ficam em branco (a IA só usa se preenchidos).
