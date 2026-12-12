# Migração Weaver → sistema novo — Paloma Louro (Auxílio-Acidente + Salário-Maternidade)

12/12/2026. Levantamento só de leitura. Segue a **PARTE W** de [MIGRACAO_WEAVER_KARINA.md](MIGRACAO_WEAVER_KARINA.md)
(roteiro testado na Karina); aqui só o que muda. Dados de leads ficam em `.migracao_privada/paloma/` (fora do git).

## 1. O cliente

| | |
|---|---|
| Escritório | Paloma Louro Advocacia (Paloma Louro de Hollanda Sociedade Individual de Advocacia), CNPJ 68.696.544/0001-73, Taquara/RJ |
| Weaver | conta `2b6132f5-5d95-4277-9c8e-8a9d515978b2`, cliente Helena `17f2b750-7b71-4dff-9623-9c874ed793a6` |
| Sistema novo | escritório **já existe vazio** `fc09978c-cc68-45fa-8867-16286de3fc2c` (criado 26/11; sem onboarding, canal, agente nem carteira) |
| CRM | **um painel só** para os dois produtos (`01a1d609-573d-c87b-f0cb-db22fc677acd`): 📞SDR, 🛒 Comercial, 📄 Contrato em Elaboração, ✅ Contrato Assinado, ❌ Desqualificado |

| Agente Weaver | Produto | Número da IA | Leads | Mensagens | Etapas hoje |
|---|---|---|---|---|---|
| 12 · Camila | Auxílio Acidente · Mídia | 5521993147840 | 120 (13/11 → 11/12) | 7.791 (lead 3.483, IA 4.248, equipe 60) | SDR 64, closer 23, desq. 17, assinado 7, contratos 3, assinatura 3, IA desativada 2, período de graça 1 |
| 15 · Camila | Salário Maternidade · Mídia | 5521995360945 | 5 (27/11 → 02/12) | 625 | SDR 4, assinado 1 |

## 2. O que é diferente da Karina

1. **Dois produtos, dois números, um escritório.** Dois agentes novos (Auxílio-Acidente v2 e Salário-Maternidade v2,
   os dois publicados na biblioteca), cada um no seu canal. O lead no sistema novo é por número + pessoa: **1 mãe falou
   com os dois agentes e assinou os dois contratos** → dois leads, os dois contam.
2. **Ajuste de código antes:** o exportador pula "já importado no escritório"; com dois números ele pularia essa mãe na
   segunda carga. Passa a pular por **escritório + número** (`--numero`). A carga em bloco já procura o lead por
   número + pessoa (não muda).
3. **Honorários só por áudio** nos dois produtos (o prompt dela nunca escreve valor). Para preencher os campos do v2
   (honorários) é preciso **transcrever** `honorarios.ogg` e `honorarios_maternidade.ogg` e o dono confirmar os valores.
4. **Contratos não batem:** o Weaver marca 8 leads como assinados (7 Auxílio + 1 Maternidade), mas só 4 cards estão em
   "✅ Contrato Assinado" (3 + 1) e há 11 `id_contrato`. Conferir na ZapSign dela antes de decidir (decisões por lead).
5. **ZapSign já conectada no Weaver** (plano a conferir), dois modelos padrão de 15 variáveis (todas reconhecidas pela
   regra nova): `CONTRATO DE PRESTACAO DE SERVICO` (Auxílio) e `... SALARIO MATERNIDADE`. O e-mail é pedido como
   opcional no v2? Conferir no prompt de contrato dos dois produtos (no BPC Autismo foi incluído em 12/12).
6. **Carteira:** saldo **−R$ 0,86** (recarregou R$ 50, gastou R$ 50,86); bônus do plano dado em **novembro**, o de
   dezembro **não** → o bônus do mês na conta nova é legítimo (não zerar, ao contrário da Karina). Lançar o −0,86 como
   `ajuste`.
7. **Sem micro-mudanças de regra conhecidas.** Regras gerais = modelo do Weaver; objeções com áudio próprio. FAQ vazio.
   Diferenças de prompt a levantar só se o dono pedir.

## 3. Mídias (bucket `agent-media/2b6132f5…/`)

| Auxílio (14 + 2 vídeos) | Maternidade (5) |
|---|---|
| como_funciona_auxilio_acidente, honorarios, assinatura_de_contrato, contrato_assinado, vídeo inicial (3,9 MB), vídeo de assinatura (14,8 MB) | mudanca_na_lei, nao_arrisque_pedido, desempregada, guia_de_contribuicao, honorarios_maternidade |
| objeções: áudio, continuar trabalhando, desistência, distância, insegurança, negado, preciso pensar, tem medo, tempo, valores | (as objeções do Maternidade usam os áudios de objeção do Auxílio: conferir) |

Casar cada arquivo com a parte do roteiro do v2 pelo conteúdo (transcrever); o que não tiver gravação vai em texto
(`partes_em_texto`). Vídeo de 14,8 MB: comprimir para 720p.

## 4. Ordem

**Antes (sem risco, de dia):**
1. Código: exportador com `--numero` (pulo por canal) + teste; script de conferência W4 (recomendado: roda tudo e mostra o que não bate).
2. Onboarding da conta `fc09978c` (token Helena, **os dois canais**, webhook, painel `01a1d609` com `etapas_por_tipo`, equipe).
3. Transcrever os áudios; **dono confirma honorários** dos dois produtos.
4. Produto Auxílio-Acidente v2 → agente **Camila** no 5521993147840; produto Salário-Maternidade v2 → agente
   **Camila** no 5521995360945. Dados do escritório (endereço, e-mail, telefone (21) 98189-9792, Google, site
   bio.site), mídias casadas, follow-up.
5. ZapSign: **dono cola o token**; modelo certo em cada produto; 1 contrato de teste por produto (ler o PDF, excluir).
6. Carteira: plano que o dono escolher; `ajuste` −0,86 com o histórico do Weaver no `detalhe`.
7. Decisões por lead (ZapSign × card × etapa do Weaver), exportar os dois agentes (`--escritorio fc09978c --numero …`),
   carga em bloco de cada um (`--numero` do canal certo).
8. Conferência W4 (leads, cards, contratos, mídias, carteira, simulação de memória com 3 leads reais, guia verde).

**Virada:**
9. Weaver pelo banco (agentes 12 e 15): IA desligada nos leads, fila de follow-up cancelada, cadências e repescagem
   paradas, agentes `ativo=false`; guardar o "antes".
10. Ligar as duas Camilas **pela página Agentes** (nunca pelo "Ligar" do guia nem por modo teste).
11. Follow-up de quem a IA do Weaver deixou no meio (com o OK do dono).
12. **Dono remove o webhook do Weaver** na Helena dela.
13. Vigiar: 1ª resposta real em cada número, nada chegando no Weaver.

## 5. O que preciso do dono

- [ ] OK para começar (passos 1 a 8 não mexem no Weaver nem falam com lead).
- [ ] Plano da carteira (Ouro como a Karina?).
- [ ] Confirmar os honorários depois da transcrição.
- [ ] Colar o token da ZapSign na conta nova.
- [ ] OK para os follow-ups e remover o webhook na virada.
