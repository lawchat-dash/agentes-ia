# Fichas cadastrais do contrato assinado

Quando o contrato é assinado (ZapSign ou TramitaSign), a anotação "📄 Contrato Assinado!" sai com o resumo de hoje e, embaixo dele, a ficha cadastral do cliente já preenchida.

- **O modelo é o do app de resumo de conversas** (aba Modelos), lido na hora. Editou lá, muda na próxima assinatura.
- **Dado pessoal vem do contrato.** Os dados do caso vêm da conversa. Se os dois não batem, a ficha avisa.
- **Nada é inventado.** O que ninguém disse sai como NÃO INFORMADO. Quando a IA não tem certeza, entra a fala do cliente entre aspas.
- **Senha nunca é copiada.** A ficha só avisa que ela foi mandada.
- **Se a ficha falhar,** a anotação de hoje sai igual e a ficha é tentada de novo depois.

## Qual ficha sai em cada produto

| Produto | Ficha no app de resumos | |
|---|---|---|
| Auxílio Acidente | Ficha Cadastral (Auxílio Acidente) | já existia |
| BPC LOAS Autismo | Ficha Cadastral (Contrato BPC Loas) | já existia |
| BPC LOAS | Ficha Cadastral (Contrato BPC Loas) | já existia |
| BPC LOAS Idoso | Ficha Cadastral (Contrato BPC Loas) | já existia |
| Salário Maternidade | Ficha Cadastral (Salário-Maternidade) | nova |
| Pedido em Análise | Ficha Cadastral (Pedido em Análise) | nova |
| Acidente de Trabalho | Ficha Cadastral (Acidente de Trabalho) | nova |
| Auxílio Acidente Burnout | Ficha Cadastral (Auxílio-Acidente Burnout) | nova |
| BPC LOAS Suspenso | Ficha Cadastral (BPC Suspenso) | nova |

Período de Graça é uma etapa do Auxílio-Acidente e usa a ficha dele. As versões só texto usam a mesma ficha do produto.

Produto novo: basta cadastrar no app uma ficha com o nome dele, como "Ficha Cadastral (Pensão por Morte)".

## Exemplos prontos

Conversas de demonstração: pessoas, CPFs e números são inventados.

### Auxílio Acidente

Moto em 2019. Assinou por ele mesmo. Aqui, a anotação inteira.

```text
📄 Contrato Assinado!

📂 Caso: Auxílio-Acidente

📄 Resumo do caso:
Acidente: Moto, fratura no tornozelo direito | Ano: 2019 | Auxílio-doença: Sim, 5 meses | Limitação: não agacha direito nem sobe escada com peso

📊 Qualidade do contrato:
Alta — cirurgia com placa e limitação até hoje

💰 Potencial retorno:
Alto

Acompanhar lead pois gerou contrato!!

━━━━━━━━━━━━━━━━━━━━

📋 Ficha Cadastral (Auxílio Acidente)

DADOS DO CLIENTE
Nome completo: Marcos Antônio Pereira
CPF: 529.982.247-25
RG: MG-12.345.678
Data de nascimento: NÃO INFORMADO
Endereço completo: Rua das Acácias, 120, Jardim Primavera, Contagem/MG, CEP 32000-120
Telefone / WhatsApp: (31) 98888-7777
E-mail: marcos.pereira@exemplo.com
Estado civil: Casado
Profissão: Porteiro
Sexo: NÃO INFORMADO
Nacionalidade: NÃO INFORMADO
Senha do MEU INSS: NÃO INFORMADO

QUALIDADE DE SEGURADO (na data do acidente)
Categoria: EMPREGADO (CLT)
Empregador / função: Construtora Horizonte / ajudante de pedreiro
Período do vínculo (admissão a saída): NÃO INFORMADO

FATO GERADOR E LESÃO
Natureza do fato gerador: NÃO INFORMADO
Data do acidente / início da doença: 03/2019
Descrição do acidente: Indo de moto pro serviço, umas seis e meia da manhã; um carro furou o pare e me pegou
Profissão habitual à época do acidente: ajudante de pedreiro
Lesão / parte do corpo: tornozelo direito
CID da sequela: NÃO INFORMADO
Houve cirurgia / material de osteossíntese: SIM - placa e seis parafusos
Sequela consolidada e definitiva: NÃO INFORMADO
Limitações na atividade habitual: Até hoje incha quando fico muito tempo em pé; não consigo agachar direito nem subir escada com peso

AUXÍLIO DOENÇA
Recebeu auxílio-doença devido ao acidente sofrido: SIM
NB: NÃO INFORMADO
Requerimento administrativo de AA: NÃO INFORMADO

AÇÃO JUDICIAL ANTERIOR REFERENTE AO ACIDENTE SOFRIDO
Já teve processo com o mesmo objeto: NÃO INFORMADO
Número do processo: NÃO INFORMADO

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG, CPF e comprovante de endereço: NÃO INFORMADO
CTPS Digital / CNIS: NÃO INFORMADO
Carta de concessão/cessação do benefício anterior: NÃO INFORMADO
Laudo pericial administrativo (SABI): NÃO INFORMADO
Relatório médico atualizado e exames: DISPONÍVEL/MENCIONADO
Atestados / CAT: NÃO INFORMADO
Atendido por / Data: Júlia / 26/12/2026

OBSERVAÇÕES
- Faltam CTPS Digital ou CNIS para comprovar o vínculo de carteira assinada na data do acidente.
- Falta a carta de concessão ou cessação do auxílio-doença recebido após o acidente.
- Pedido fora do assunto: empréstimo consignado com juros altos.
```

### BPC LOAS Autismo

Filho de 7 anos. A mãe assinou.

```text
📋 Ficha Cadastral (Contrato BPC Loas)

MODALIDADE DO BENEFÍCIO
Tipo de BPC: PESSOA COM DEFICIÊNCIA

DADOS DO REQUERENTE (titular do benefício)
Nome completo: Davi Souza Lima
CPF: 168.995.350-09
RG / Certidão de nascimento: NÃO INFORMADO
Data de nascimento / Idade: 14/05/2019 (7 anos)
Sexo: NÃO INFORMADO
estado civil: NÃO INFORMADO
profissão: NÃO INFORMADO
telefone: NÃO INFORMADO
e-mail: NÃO INFORMADO
Nacionalidade: NÃO INFORMADO
Endereço completo (rua, número, complemento, bairro, cidade, UF, CEP): Rua do Limoeiro, 45, casa 2, Vila Nova, Osasco/SP, CEP 06000-045
Possui NIS / inscrição no CadÚnico: SIM
Frequenta escola / instituição: Sim, escola municipal, com professora de apoio

DADOS DO REPRESENTANTE LEGAL (se requerente menor ou incapaz)
Nome completo: Patrícia Souza Lima
Parentesco com o requerente: mãe
CPF: 111.444.777-35
RG: 33.444.555-6
Data de nascimento: NÃO INFORMADO
Estado civil: Solteira
Profissão / ocupação atual: Diarista
Telefone / WhatsApp: (11) 97777-6666
E-mail: NÃO INFORMADO
Contatos de referência (nome, parentesco e telefone): NÃO INFORMADO
Possui acesso ao aplicativo Meu INSS: NÃO INFORMADO

DEFICIÊNCIA / IMPEDIMENTO DE LONGO PRAZO (se BPC-Deficiência)
Diagnóstico / condição de saúde: Transtorno do Espectro Autista, nível 2 de suporte
CID: F84.0
Possui laudo médico: NÃO INFORMADO
Data de início da condição / do diagnóstico: 08/2026
Faz tratamento / acompanhamento: Fonoaudiologia e terapia ocupacional na APAE, uma vez por semana
Medicações em uso: Risperidona
Limitações e barreiras no dia a dia: Não fala direito, não come sozinho, tem crise quando muda a rotina
Impedimento de longo prazo (2 anos ou mais): NÃO INFORMADO
Impacto na rotina do responsável: Não consegue trabalhar fixo por causa disso

COMPOSIÇÃO DO GRUPO FAMILIAR (todos que residem no mesmo domicílio)
Total de pessoas na residência: 3
Membro 1 – Nome / parentesco / idade / renda: Patrícia Souza Lima / mãe / renda: uns 900 por mês (faxina)
Membro 2 – Nome / parentesco / idade / renda: Davi Souza Lima / filho / 7 anos
Membro 3 – Nome / parentesco / idade / renda: Ana / filha / 12 anos

RENDA FAMILIAR
Rendas formais (salário, carteira assinada): NÃO INFORMADO
Benefícios previdenciários/assistenciais no grupo familiar: Nenhum
Pensão alimentícia: 300, mas nem todo mês (do pai)
Outras rendas informais / ajuda de terceiros: Faxina, uns 900 por mês
Recebe ou recebia Bolsa Família / programas sociais: Sim, 600
Renda familiar per capita estimada: NÃO INFORMADO

HISTÓRICO ADMINISTRATIVO
Já houve requerimento de BPC para o requerente: NEGADO
NB (número do benefício/requerimento): NÃO INFORMADO
Data do requerimento / da negativa: ano passado (dito em 26/12/2026)
Motivo da negativa: Renda passava; ex-marido ainda estava no CadÚnico
Orientações incorretas recebidas em atendimento (INSS/CRAS): NÃO INFORMADO

AÇÃO JUDICIAL ANTERIOR REFERENTE AO BPC
Já teve processo com o mesmo objeto: NÃO INFORMADO
Número do processo / situação: NÃO INFORMADO

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG e/ou CPF do requerente: NÃO INFORMADO
RG e CPF do representante legal: NÃO INFORMADO
Certidão de nascimento (se menor): NÃO INFORMADO
Comprovante de endereço: NÃO INFORMADO
Comprovante de inscrição no CadÚnico / NIS: NÃO INFORMADO
Laudos médicos, relatórios e exames: DISPONÍVEL/MENCIONADO
Receitas / comprovantes de medicação e tratamento: NÃO INFORMADO
Declaração escolar / relatório pedagógico: NÃO INFORMADO
Comprovantes de renda do grupo familiar: NÃO INFORMADO
Termo de guarda / tutela (se aplicável): NÃO INFORMADO

Atendido por / Data: Elisa / 26/12/2026

OBSERVAÇÕES
- Negativa anterior por renda: ponto de atenção jurídico.
- Faltam certidão de nascimento do Davi e comprovante de endereço.
- Pensão irregular: conferir o valor realmente recebido no cálculo da renda.
- Bolsa Família de 600 na renda do grupo familiar: conferir no cálculo.
```

### BPC LOAS

Mãe com esquizofrenia. A filha assinou e mandou uma senha na conversa.

```text
📋 Ficha Cadastral (Contrato BPC Loas)

MODALIDADE DO BENEFÍCIO
Tipo de BPC: PESSOA COM DEFICIÊNCIA

DADOS DO REQUERENTE (titular do benefício)
Nome completo: Tereza Ferreira
CPF: NÃO INFORMADO
RG / Certidão de nascimento: NÃO INFORMADO
Data de nascimento / Idade: 58 anos
Sexo: NÃO INFORMADO
estado civil: NÃO INFORMADO
profissão: Não trabalha desde que adoeceu (faz uns 15 anos)
telefone: NÃO INFORMADO
e-mail: NÃO INFORMADO
Nacionalidade: NÃO INFORMADO
Endereço completo (rua, número, complemento, bairro, cidade, UF, CEP): Avenida Brasil, 900, apto 12, Centro, Curitiba/PR, CEP 80000-900 (de quem assinou o contrato; conferir)
Possui NIS / inscrição no CadÚnico: DESATUALIZADO
Frequenta escola / instituição: NÃO INFORMADO

DADOS DO REPRESENTANTE LEGAL (se requerente menor ou incapaz)
Nome completo: Juliana Ferreira Alves
Parentesco com o requerente: filha
CPF: 935.411.347-80
RG: NÃO INFORMADO
Data de nascimento: NÃO INFORMADO
Estado civil: Casada
Profissão / ocupação atual: Costureira
Telefone / WhatsApp: (41) 96666-5555
E-mail: ju.alves@exemplo.com
Contatos de referência (nome, parentesco e telefone): NÃO INFORMADO
Possui acesso ao aplicativo Meu INSS: NÃO INFORMADO

DEFICIÊNCIA / IMPEDIMENTO DE LONGO PRAZO (se BPC-Deficiência)
Diagnóstico / condição de saúde: Esquizofrenia
CID: NÃO INFORMADO
Possui laudo médico: SIM - DESATUALIZADO
Data de início da condição / do diagnóstico: NÃO INFORMADO
Faz tratamento / acompanhamento: No CAPS
Medicações em uso: Haldol e biperideno
Limitações e barreiras no dia a dia: Não consegue sair de casa sozinha; não trabalha desde que adoeceu
Impedimento de longo prazo (2 anos ou mais): NÃO INFORMADO
Impacto na rotina do responsável: NÃO INFORMADO

COMPOSIÇÃO DO GRUPO FAMILIAR (todos que residem no mesmo domicílio)
Total de pessoas na residência: 3
Membro 1 – Nome / parentesco / idade / renda: Tereza Ferreira / mãe / 58 anos
Membro 2 – Nome / parentesco / idade / renda: Pai (nome não informado) / 70 anos / recebe BPC de idoso
Membro 3 – Nome / parentesco / idade / renda: Juliana Ferreira Alves / filha / ganha 1.800 costurando

RENDA FAMILIAR
Rendas formais (salário, carteira assinada): NÃO INFORMADO
Benefícios previdenciários/assistenciais no grupo familiar: BPC de idoso recebido pelo pai (70 anos)
Pensão alimentícia: NÃO INFORMADO
Outras rendas informais / ajuda de terceiros: Juliana ganha 1.800 costurando
Recebe ou recebia Bolsa Família / programas sociais: NÃO INFORMADO
Renda familiar per capita estimada: NÃO INFORMADO

HISTÓRICO ADMINISTRATIVO
Já houve requerimento de BPC para o requerente: A INICIAR
NB (número do benefício/requerimento): NÃO INFORMADO
Data do requerimento / da negativa: NÃO INFORMADO
Motivo da negativa: NÃO INFORMADO
Orientações incorretas recebidas em atendimento (INSS/CRAS): NÃO INFORMADO

AÇÃO JUDICIAL ANTERIOR REFERENTE AO BPC
Já teve processo com o mesmo objeto: NÃO INFORMADO
Número do processo / situação: NÃO INFORMADO

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG e/ou CPF do requerente: NÃO INFORMADO
RG e CPF do representante legal: NÃO INFORMADO
Certidão de nascimento (se menor): NÃO INFORMADO
Comprovante de endereço: NÃO INFORMADO
Comprovante de inscrição no CadÚnico / NIS: NÃO INFORMADO
Laudos médicos, relatórios e exames: DISPONÍVEL/MENCIONADO
Receitas / comprovantes de medicação e tratamento: NÃO INFORMADO
Declaração escolar / relatório pedagógico: NÃO INFORMADO
Comprovantes de renda do grupo familiar: NÃO INFORMADO
Termo de guarda / tutela (se aplicável): NÃO INFORMADO

Atendido por / Data: Fernanda / 26/12/2026

OBSERVAÇÕES
- ALERTA: senha compartilhada na conversa — orientar cliente a alterá-la e formalizar acesso via procuração
- BPC de idoso do pai no grupo familiar: não entra na renda per capita; registrar e destacar.
- Laudo de 2021: falta o laudo atualizado que o médico do CAPS ficou de fazer.
- Faltam receitas da medicação e do tratamento e o comprovante do CadÚnico.
```

### BPC LOAS Idoso

Idoso que assinou por ele mesmo e já tem pedido em análise.

```text
📋 Ficha Cadastral (Contrato BPC Loas)

MODALIDADE DO BENEFÍCIO
Tipo de BPC: IDOSO 65+

DADOS DO REQUERENTE (titular do benefício)
Nome completo: José Raimundo dos Santos
CPF: 390.533.447-05
RG / Certidão de nascimento: 1234567 SSP/BA
Data de nascimento / Idade: 66 anos, fez em outubro (dito em 26/12/2026)
Sexo: NÃO INFORMADO
estado civil: Viúvo
profissão: Do lar
telefone: (71) 94444-3333 / WhatsApp do atendimento: (71) 95555-4444
e-mail: NÃO INFORMADO
Nacionalidade: NÃO INFORMADO
Endereço completo (rua, número, complemento, bairro, cidade, UF, CEP): Travessa do Sol, 8, Pirajá, Salvador/BA, CEP 41000-008
Possui NIS / inscrição no CadÚnico: SIM
Frequenta escola / instituição: NÃO INFORMADO

DADOS DO REPRESENTANTE LEGAL (se requerente menor ou incapaz)
Nome completo: NÃO INFORMADO
Parentesco com o requerente: NÃO INFORMADO
CPF: NÃO INFORMADO
RG: NÃO INFORMADO
Data de nascimento: NÃO INFORMADO
Estado civil: NÃO INFORMADO
Profissão / ocupação atual: NÃO INFORMADO
Telefone / WhatsApp: NÃO INFORMADO
E-mail: NÃO INFORMADO
Contatos de referência (nome, parentesco e telefone): NÃO INFORMADO
Possui acesso ao aplicativo Meu INSS: NÃO INFORMADO

DEFICIÊNCIA / IMPEDIMENTO DE LONGO PRAZO (se BPC-Deficiência)
Diagnóstico / condição de saúde: NÃO INFORMADO
CID: NÃO INFORMADO
Possui laudo médico: NÃO INFORMADO
Data de início da condição / do diagnóstico: NÃO INFORMADO
Faz tratamento / acompanhamento: NÃO INFORMADO
Medicações em uso: NÃO INFORMADO
Limitações e barreiras no dia a dia: NÃO INFORMADO
Impedimento de longo prazo (2 anos ou mais): NÃO INFORMADO
Impacto na rotina do responsável: NÃO INFORMADO

COMPOSIÇÃO DO GRUPO FAMILIAR (todos que residem no mesmo domicílio)
Total de pessoas na residência: Mora sozinho
Membro 1 – Nome / parentesco / idade / renda: NÃO INFORMADO

RENDA FAMILIAR
Rendas formais (salário, carteira assinada): NÃO INFORMADO
Benefícios previdenciários/assistenciais no grupo familiar: Não recebe nada do INSS todo mês
Pensão alimentícia: NÃO INFORMADO
Outras rendas informais / ajuda de terceiros: Filho ajuda com uns 200 reais; vende picolé e tira uns 300
Recebe ou recebia Bolsa Família / programas sociais: NÃO INFORMADO
Renda familiar per capita estimada: NÃO INFORMADO

HISTÓRICO ADMINISTRATIVO
Já houve requerimento de BPC para o requerente: EM ANÁLISE
NB (número do benefício/requerimento): NÃO INFORMADO
Data do requerimento / da negativa: julho (dito em 26/12/2026)
Motivo da negativa: NÃO INFORMADO
Orientações incorretas recebidas em atendimento (INSS/CRAS): NÃO INFORMADO

AÇÃO JUDICIAL ANTERIOR REFERENTE AO BPC
Já teve processo com o mesmo objeto: NÃO INFORMADO
Número do processo / situação: NÃO INFORMADO

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG e/ou CPF do requerente: NÃO INFORMADO
RG e CPF do representante legal: NÃO INFORMADO
Certidão de nascimento (se menor): NÃO INFORMADO
Comprovante de endereço: NÃO INFORMADO
Comprovante de inscrição no CadÚnico / NIS: DISPONÍVEL/MENCIONADO
Laudos médicos, relatórios e exames: NÃO INFORMADO
Receitas / comprovantes de medicação e tratamento: NÃO INFORMADO
Declaração escolar / relatório pedagógico: NÃO INFORMADO
Comprovantes de renda do grupo familiar: NÃO INFORMADO
Termo de guarda / tutela (se aplicável): NÃO INFORMADO

Atendido por / Data: Dr. Fernando / 26/12/2026

OBSERVAÇÕES
- Pedido em análise desde julho, sem ninguém acompanhando; falta o número do protocolo.
- Renda informal (ajuda do filho e picolé) para conferir na análise.
- Documentos não mencionados: RG e CPF do cliente, comprovante de endereço e comprovante de renda.
```

### Salário Maternidade

Bebê já nascido, mãe desempregada.

```text
📋 Ficha Cadastral (Salário-Maternidade)

DADOS DA CLIENTE (quem vai receber o benefício)
Nome completo: Larissa Gomes da Silva
CPF: 123.456.789-09
RG: NÃO INFORMADO
Data de nascimento / Idade: 24 anos
Endereço completo: Rua São João, 310, Alto do Céu, Recife/PE, CEP 50000-310
Telefone / WhatsApp: (81) 93333-2222
E-mail: NÃO INFORMADO
Estado civil: Solteira
Profissão: Desempregada
Sexo: NÃO INFORMADO
Nacionalidade: NÃO INFORMADO
Possui acesso ao aplicativo Meu INSS: NÃO INFORMADO

GESTAÇÃO, PARTO OU ADOÇÃO
Situação: BEBÊ JÁ NASCEU
Nome da criança: Heitor
Data do parto, da adoção ou da perda: 10/02/2026
Data prevista do parto: NÃO SE APLICA
Tempo de gestação: NÃO SE APLICA
Tinha 16 anos ou mais na data do parto: NÃO INFORMADO

QUALIDADE DE SEGURADA (na data do parto, da adoção ou da perda)
Categoria: NÃO INFORMADO
Empregador / função: Mercado; operadora de caixa
Período do vínculo (admissão a saída): 2 anos
Última contribuição ou saída do emprego (mês e ano): 08/2025
Guia do INSS ou boleto do MEI em dia: NÃO SE APLICA
Recebeu o salário da empresa na licença deste filho: NÃO SE APLICA
Outra atividade com contribuição ao INSS: NÃO INFORMADO
Seguro-desemprego ou cadastro no SINE depois da saída: SIM
Contribuiu por 10 anos ou mais: NÃO INFORMADO

TRABALHO RURAL OU PESCA (se segurada especial)
Atividade, local e com quem trabalha: NÃO SE APLICA
Período trabalhado: NÃO SE APLICA
Documentos rurais citados: NÃO SE APLICA

REQUERIMENTO NO INSS
Já pediu o salário-maternidade por este filho: NÃO
Já recebeu o salário-maternidade por este filho: NÃO
Requerimento administrativo: A INICIAR
NB / protocolo: NÃO INFORMADO
Data do pedido / da negativa: NÃO INFORMADO
Motivo da negativa: NÃO INFORMADO
Outro benefício do INSS que recebe hoje: NÃO INFORMADO

AÇÃO JUDICIAL ANTERIOR REFERENTE AO SALÁRIO-MATERNIDADE
Já teve processo com o mesmo objeto: NÃO INFORMADO
Número do processo: NÃO INFORMADO

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG, CPF e comprovante de endereço: NÃO INFORMADO
Certidão de nascimento ou de natimorto: DISPONÍVEL/MENCIONADO
Cartão de pré-natal / atestado médico: NÃO INFORMADO
Termo de guarda ou sentença de adoção: NÃO INFORMADO
CTPS Digital / CNIS: NÃO INFORMADO
Guias pagas (GPS / DAS-MEI): NÃO INFORMADO
Documentos de trabalho rural ou pesca: NÃO INFORMADO
Carta de indeferimento do INSS: NÃO INFORMADO
Atendido por / Data: Camila / 26/12/2026

OBSERVAÇÕES
- Saiu do emprego em 08/2025, antes do parto: conferir a qualidade de segurada na data do parto.
- Documentos não mencionados: RG, CPF e comprovante de endereço da cliente; CNIS.
```

### Pedido em Análise

Auxílio-doença parado, com uma negativa antiga.

```text
📋 Ficha Cadastral (Pedido em Análise)

DADOS DO CLIENTE (titular do pedido)
Nome completo: Antônio Carlos Ribeiro
CPF: 390.533.447-05
RG: NÃO INFORMADO
Data de nascimento / Idade: NÃO INFORMADO
Endereço completo: Rua das Acácias, 120, Jardim Primavera, Contagem/MG, CEP 32000-120
Telefone / WhatsApp: (62) 92222-1111
E-mail: NÃO INFORMADO
Estado civil: Divorciado
Profissão: Motorista
Sexo: NÃO INFORMADO
Nacionalidade: NÃO INFORMADO
Possui acesso ao aplicativo Meu INSS: NÃO INFORMADO

DADOS DO REPRESENTANTE LEGAL (se o titular for menor ou incapaz)
Nome completo: NÃO SE APLICA
Parentesco com o titular: NÃO SE APLICA
CPF: NÃO SE APLICA
RG: NÃO SE APLICA
Estado civil: NÃO SE APLICA
Profissão: NÃO SE APLICA
Telefone / WhatsApp: NÃO SE APLICA
E-mail: NÃO SE APLICA
Possui termo de guarda, tutela ou curatela: NÃO SE APLICA

PEDIDO NO INSS
Benefício pedido: Auxílio-doença
Situação do pedido: NOVO PEDIDO DEPOIS DE NEGATIVA
Data de entrada do pedido: 15/09/2026
Protocolo / NB: 1234567890
Perícia médica ou avaliação social: FEITA
Data da perícia ou da avaliação: 02/10/2026
Exigência em aberto: NÃO INFORMADO
Meses sem pagamento: NÃO SE APLICA

NEGATIVA ANTERIOR
O INSS já negou este benefício: SIM
Data e motivo da negativa: 2024; falaram que não tinha incapacidade
Entrou com recurso: NÃO INFORMADO
Data do recurso: NÃO SE APLICA

DADOS DO BENEFÍCIO PEDIDO (preencher só o que se aplica)
Problema de saúde / CID: Hérnia de disco na lombar
Possui laudos ou atestados médicos: SIM
Pessoas na casa e renda da família: NÃO SE APLICA
Falecido, parentesco e data do óbito: NÃO SE APLICA
Trabalho ou benefício do falecido: NÃO SE APLICA
Tempo de contribuição, atividade insalubre ou rural: NÃO SE APLICA

AÇÃO JUDICIAL ANTERIOR REFERENTE AO MESMO PEDIDO
Já teve processo com o mesmo objeto: NÃO INFORMADO
Número do processo: NÃO INFORMADO

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG, CPF e comprovante de endereço: NÃO INFORMADO
Comprovante do requerimento / protocolo do Meu INSS: DISPONÍVEL/MENCIONADO
Carta de exigência ou de negativa: NÃO INFORMADO
CTPS Digital / CNIS: NÃO INFORMADO
Laudos médicos, relatórios e exames: DISPONÍVEL/MENCIONADO
Certidão de óbito, de casamento ou prova de união estável: NÃO INFORMADO
Comprovante de inscrição no CadÚnico / NIS: NÃO INFORMADO
Termo de guarda, tutela ou curatela (se aplicável): NÃO INFORMADO
Atendido por / Data: Lorena / 26/12/2026

OBSERVAÇÕES
- Negativa anterior em 2024 por falta de incapacidade.
- Perícia feita em 02/10/2026 e sem resposta do INSS até hoje.
- Pedido sem acompanhamento: o cliente está sozinho.
- Documentos não mencionados: RG e CPF do cliente, comprovante de endereço e CNIS.
```

### Acidente de Trabalho

Prensa sem proteção, contra a empresa.

```text
📋 Ficha Cadastral (Acidente de Trabalho)

DADOS DO CLIENTE
Nome completo: Edson Luiz Machado
CPF: 168.995.350-09
RG: 4.555.666
Data de nascimento: NÃO INFORMADO
Endereço completo: Rua das Acácias, 120, Jardim Primavera, Joinville/SC, CEP 89200-120
Telefone / WhatsApp: (47) 91111-0000
E-mail: NÃO INFORMADO
Estado civil: União estável
Profissão: Operador de máquina
Sexo: NÃO INFORMADO
Nacionalidade: NÃO INFORMADO

VÍNCULO DE TRABALHO (na data do acidente ou do início da doença)
Tipo de vínculo: CARTEIRA ASSINADA (CLT)
Empregador / função: Metalúrgica São Jorge; opera prensa
Tipo de empregador: NÃO INFORMADO
Período do vínculo (admissão a saída): Desde 2021 até março desse ano (dito em 26/12/2026)
Como era o trabalho sem registro ou como MEI/PJ: NÃO SE APLICA
Situação atual na empresa: JÁ SAIU
Data e forma da saída: Março desse ano; mandado embora sem justa causa (dito em 26/12/2026)

ACIDENTE OU DOENÇA DO TRABALHO
Natureza do fato gerador: ACIDENTE NO SERVIÇO
Data do acidente / início da doença: 12/08/2025
Descrição do acidente ou da doença: Opera prensa na metalúrgica São Jorge; a prensa estava sem a proteção e ele já tinha reclamado com o encarregado; ela desceu e pegou a mão esquerda, perdeu a ponta de dois dedos
Onde estava na hora: Na metalúrgica São Jorge, operando a prensa
Transporte no trajeto: NÃO SE APLICA
O que faltou da empresa, na visão do cliente: Proteção da prensa; já tinha reclamado com o encarregado
Testemunhas citadas: Valdir; Cleber

LESÃO E CONSEQUÊNCIAS
Lesão / parte do corpo: Mão esquerda; ponta de dois dedos
CID: NÃO INFORMADO
Houve cirurgia / material de osteossíntese: SIM; cirurgia no mesmo dia
Ficou afastado do trabalho: SIM
Tempo de afastamento: 4 meses
Sequela consolidada e definitiva: NÃO INFORMADO
Limitações na atividade habitual: Não tem mais força para segurar peso com essa mão; dói no frio

CAT E INSS
CAT emitida: SIM
Recebeu auxílio-doença devido ao acidente sofrido: SIM
NB: NÃO INFORMADO
Outro benefício do INSS que recebe hoje: NÃO INFORMADO

AÇÃO JUDICIAL ANTERIOR CONTRA A EMPRESA
Já teve processo ou acordo com o mesmo objeto: NÃO
Número do processo: NÃO INFORMADO
Processo contra a empresa por outro motivo: NÃO INFORMADO

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG, CPF e comprovante de endereço: NÃO INFORMADO
CTPS Digital / contrato de trabalho: NÃO INFORMADO
CAT: DISPONÍVEL/MENCIONADO
Termo de rescisão (TRCT): NÃO INFORMADO
Holerites / comprovantes de pagamento: NÃO INFORMADO
Relatório médico, exames e atestados: DISPONÍVEL/MENCIONADO
Carta de concessão/cessação do benefício do INSS: NÃO INFORMADO
Fotos, vídeos, mensagens ou boletim de ocorrência: DISPONÍVEL/MENCIONADO
Atendido por / Data: Renata / 26/12/2026

OBSERVAÇÕES
- Já saiu da empresa: conferir o prazo de 2 anos contados da saída (Art. 7º, XXIX, da Constituição).
- Termo de rescisão (TRCT), CTPS e holerites não foram mencionados: pedir ao cliente.
```

### Auxílio Acidente Burnout

Burnout em call center, com processo trabalhista de outro advogado.

```text
📋 Ficha Cadastral (Auxílio-Acidente Burnout)

DADOS DO CLIENTE
Nome completo: Renata Oliveira Campos
CPF: 111.444.777-35
RG: NÃO INFORMADO
Data de nascimento: NÃO INFORMADO
Endereço completo: Rua das Acácias, 120, Jardim Primavera, Campinas/SP, CEP 13000-120
Telefone / WhatsApp: (19) 90000-9999
E-mail: renata.campos@exemplo.com
Estado civil: Divorciada
Profissão: Analista de cobrança
Sexo: NÃO INFORMADO
Nacionalidade: NÃO INFORMADO
Possui acesso ao aplicativo Meu INSS: NÃO INFORMADO

CAMINHO DO CASO
Motivo do pedido: BURNOUT OU OUTRO ADOECIMENTO MENTAL PELO TRABALHO

QUALIDADE DE SEGURADO (na data do acidente ou do início do adoecimento)
Categoria: EMPREGADO (CLT)
Empregador / função: Cobrafácil; call center de cobrança
Período do vínculo (admissão a saída): Saiu em janeiro de 2024
Última saída de emprego com carteira antes do fato (mês e ano): NÃO SE APLICA
Recebeu seguro-desemprego depois dessa saída: NÃO SE APLICA

ADOECIMENTO PELO TRABALHO (se burnout ou outro adoecimento mental)
O que acontecia no trabalho: Meta que não dava para bater; supervisora gritava na frente de todo mundo; hora extra quase todo dia
Quando começou a atrapalhar o trabalho: começo de 2023
Diagnóstico informado / CID: F43 burnout
Tratamento e medicação: Laudo da psiquiatra; receitas da sertralina

FATO GERADOR E LESÃO (se acidente ou lesão no corpo)
Natureza do fato gerador: NÃO SE APLICA
Data do acidente / início da doença: NÃO SE APLICA
Descrição do acidente: NÃO SE APLICA
Lesão / parte do corpo: NÃO SE APLICA
CID da sequela: NÃO SE APLICA
Houve cirurgia / material de osteossíntese: NÃO SE APLICA

SEQUELA E LIMITAÇÕES
Profissão habitual à época: Call center de cobrança
Sequela consolidada e definitiva: NÃO INFORMADO
Limitações na atividade habitual: Não consegue mais atender telefone nem trabalhar com meta; dá taquicardia

AUXÍLIO DOENÇA
Recebeu auxílio-doença devido ao acidente ou ao adoecimento: SIM
Período do auxílio-doença: De junho a novembro de 2023
NB: NÃO INFORMADO
Requerimento administrativo de AA: NÃO INFORMADO

AÇÃO JUDICIAL ANTERIOR REFERENTE AO MESMO FATO
Já teve processo com o mesmo objeto: NÃO INFORMADO
Número do processo: NÃO INFORMADO
Processo trabalhista contra a empresa: Trabalhista das horas extras, com outro advogado

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG, CPF e comprovante de endereço: NÃO INFORMADO
CTPS Digital / CNIS: NÃO INFORMADO
Carta de concessão/cessação do benefício anterior: NÃO INFORMADO
Laudo pericial administrativo (SABI): NÃO INFORMADO
Laudo do psiquiatra / relatório do psicólogo: DISPONÍVEL/MENCIONADO
Relatório médico atualizado e exames: NÃO INFORMADO
Receitas / comprovantes de medicação: DISPONÍVEL/MENCIONADO
Atestados / CAT: NÃO INFORMADO
Atendido por / Data: Bia / 26/12/2026

OBSERVAÇÕES
- Já há trabalhista contra a empresa com outro advogado: conferir antes de seguir.
- Afastamento pelo INSS de junho a novembro de 2023: conferir o histórico do benefício.
- Carta de concessão do auxílio de 2023 e CNIS não foram mencionados: pedir ao cliente.
```

### BPC LOAS Suspenso

BPC de idosa cortado por CadÚnico vencido.

```text
📋 Ficha Cadastral (BPC Suspenso)

MODALIDADE DO BENEFÍCIO
Tipo de BPC: IDOSO 65+

DADOS DO REQUERENTE (titular do benefício)
Nome completo: Francisca Lopes de Araújo
CPF: 529.982.247-25
RG / Certidão de nascimento: NÃO INFORMADO
Data de nascimento / Idade: 71 anos
Sexo: NÃO INFORMADO
Estado civil: Viúva
Profissão: Do lar
Telefone: (85) 98888-0000
E-mail: NÃO INFORMADO
Nacionalidade: NÃO INFORMADO
Endereço completo (rua, número, complemento, bairro, cidade, UF, CEP): Rua Beira Rio, 77, Messejana, Fortaleza/CE, CEP 60000-077

DADOS DO REPRESENTANTE LEGAL (se requerente menor ou incapaz)
Nome completo: NÃO SE APLICA
Parentesco com o requerente: NÃO SE APLICA
CPF: NÃO SE APLICA
RG: NÃO SE APLICA
Estado civil: NÃO SE APLICA
Profissão / ocupação atual: NÃO SE APLICA
Telefone / WhatsApp: NÃO SE APLICA
E-mail: NÃO SE APLICA
Possui termo de guarda, tutela ou curatela: NÃO SE APLICA
Possui acesso ao aplicativo Meu INSS: NÃO SE APLICA

SUSPENSÃO OU CESSAÇÃO DO BENEFÍCIO
Situação atual: SUSPENSO
NB (número do benefício): 701.234.567-8
Recebia o benefício desde: NÃO INFORMADO
Data do corte ou do último pagamento: 10/2026
Motivo informado: CADÚNICO DESATUALIZADO
Motivo nas palavras do cliente: Disseram que o CadÚnico estava vencido
Carta ou aviso do INSS: Suspensão do benefício assistencial; motivo CadÚnico desatualizado; data 05/11/2026; 30 dias pra defesa
Defesa ou recurso já apresentado: NÃO
Data e resposta da defesa ou do recurso: NÃO INFORMADO
Valor que ainda cai na conta: NÃO INFORMADO
Cobrança de devolução pelo INSS: NÃO

CADÚNICO, GRUPO FAMILIAR E RENDA (todos que residem no mesmo domicílio)
CadÚnico: ATUALIZADO
Data da última atualização do CadÚnico: Semana passada (dito em 26/12/2026)
Total de pessoas na residência: 2
Membro 1 – Nome / parentesco / idade / renda: Rafael / neto / 19 anos / desempregado
O que mudou na casa ou na renda desde a concessão: NÃO INFORMADO
Gastos fixos por causa da condição: NÃO INFORMADO

DEFICIÊNCIA / IMPEDIMENTO DE LONGO PRAZO (se BPC-Deficiência)
Diagnóstico / CID: NÃO SE APLICA
Possui laudo médico: NÃO SE APLICA
Tratamento e medicação: NÃO SE APLICA
Limitações e barreiras no dia a dia: NÃO SE APLICA

AÇÃO JUDICIAL ANTERIOR REFERENTE AO BPC
Já teve processo com o mesmo objeto: NÃO INFORMADO
Número do processo / situação: NÃO INFORMADO

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG e/ou CPF do requerente: NÃO INFORMADO
RG e CPF do representante legal: NÃO INFORMADO
Certidão de nascimento (se menor): NÃO INFORMADO
Comprovante de endereço: NÃO INFORMADO
Comprovante de inscrição no CadÚnico / NIS: NÃO INFORMADO
Carta de suspensão, cessação ou cobrança: DISPONÍVEL/MENCIONADO
Extrato de pagamento do benefício: NÃO INFORMADO
Laudos médicos, relatórios e exames: NÃO INFORMADO
Comprovantes de renda do grupo familiar: NÃO INFORMADO
Termo de guarda, tutela ou curatela (se aplicável): NÃO INFORMADO

Atendido por / Data: Emma / 26/12/2026

OBSERVAÇÕES
- Prazo de defesa da carta de 05/11/2026 pode já estar correndo: conferir com urgência.
- CadÚnico atualizado no CRAS semana passada: confirmar se o cadastro já consta no sistema.
- Neto desempregado no grupo familiar: conferir a renda da casa.
- Comprovantes de renda do grupo familiar e comprovante de endereço não foram mencionados: pedir ao cliente.
```

## Os 5 modelos novos

Feitos a partir da ficha do Auxílio-Acidente: mesma estrutura, mesma ordem e mesmas regras, mudando só o que é de cada benefício. Depois de cadastrados, vale o texto que estiver no app.

### Ficha Cadastral (Salário-Maternidade)

```text
Você é um assistente que extrai dados de clientes a partir do material fornecido pelo usuário (documentos, CNIS, certidão de nascimento, procuração, ficha da cliente, conversas de atendimento, etc.) para preenchimento da FICHA DE ATENDIMENTO – SALÁRIO-MATERNIDADE (Arts. 71 a 73 da Lei nº 8.213/91).

Para qualquer campo sem informação disponível, escreva "NÃO INFORMADO". Mantenha exatamente esta estrutura e ordem:

DADOS DA CLIENTE (quem vai receber o benefício)
Nome completo:
CPF:
RG:
Data de nascimento / Idade:
Endereço completo:
Telefone / WhatsApp:
E-mail:
Estado civil:
Profissão:
Sexo:
Nacionalidade:
Possui acesso ao aplicativo Meu INSS: (SIM / NÃO)

GESTAÇÃO, PARTO OU ADOÇÃO
Situação: (escolher uma: GESTANTE / BEBÊ JÁ NASCEU / ADOÇÃO OU GUARDA PARA ADOÇÃO / NATIMORTO / ABORTO NÃO CRIMINOSO)
Nome da criança:
Data do parto, da adoção ou da perda:
Data prevista do parto: (se gestante)
Tempo de gestação: (se gestante ou em caso de perda)
Tinha 16 anos ou mais na data do parto: (SIM / NÃO / NÃO SE APLICA)

QUALIDADE DE SEGURADA (na data do parto, da adoção ou da perda)
Categoria: (escolher uma: EMPREGADA (CLT) / EMPREGADA DE MEI / INTERMITENTE / EMPREGADA DOMÉSTICA / AVULSA / MEI / CONTRIBUINTE INDIVIDUAL / FACULTATIVA / SEGURADA ESPECIAL (RURAL OU PESCA) / PERÍODO DE GRAÇA / SEM CONTRIBUIÇÃO)
Empregador / função:
Período do vínculo (admissão a saída):
Última contribuição ou saída do emprego (mês e ano):
Guia do INSS ou boleto do MEI em dia: (SIM / NÃO / NÃO SE APLICA)
Recebeu o salário da empresa na licença deste filho: (SIM / NÃO / NÃO SE APLICA)
Outra atividade com contribuição ao INSS:
Seguro-desemprego ou cadastro no SINE depois da saída: (SIM / NÃO)
Contribuiu por 10 anos ou mais: (SIM / NÃO)

TRABALHO RURAL OU PESCA (se segurada especial)
Atividade, local e com quem trabalha:
Período trabalhado:
Documentos rurais citados:

REQUERIMENTO NO INSS
Já pediu o salário-maternidade por este filho: (SIM / NÃO)
Já recebeu o salário-maternidade por este filho: (SIM / NÃO)
Requerimento administrativo: (A INICIAR / EM ANÁLISE / NEGADO)
NB / protocolo:
Data do pedido / da negativa:
Motivo da negativa:
Outro benefício do INSS que recebe hoje:

AÇÃO JUDICIAL ANTERIOR REFERENTE AO SALÁRIO-MATERNIDADE
Já teve processo com o mesmo objeto: (SIM / NÃO)
Número do processo:

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG, CPF e comprovante de endereço:
Certidão de nascimento ou de natimorto:
Cartão de pré-natal / atestado médico:
Termo de guarda ou sentença de adoção:
CTPS Digital / CNIS:
Guias pagas (GPS / DAS-MEI):
Documentos de trabalho rural ou pesca:
Carta de indeferimento do INSS:
Atendido por / Data:

Regras gerais:
- Não invente dados; só preencha o que constar no material fornecido.
- Padronize datas no formato DD/MM/AAAA. Se a cliente disse só o mês e o ano, ou só o ano, escreva só o que ela disse; nunca complete a data.
- CPF, CEP e telefones com a formatação usual brasileira (CPF: 000.000.000-00; CEP: 00000-000; telefone: (00) 00000-0000).
- Para campos de escolha (Situação, Categoria, Requerimento administrativo, etc.), se a informação não estiver explícita, deixe "NÃO INFORMADO" para seleção manual.
- Nos campos de documentos, indique "DISPONÍVEL/MENCIONADO" quando o material citar o documento, ou "NÃO INFORMADO" caso não haja menção.
- Campo ou seção com "(se ...)" que não é o caso da cliente: escreva "NÃO SE APLICA".
- "Guia do INSS ou boleto do MEI em dia" é só para quem paga por conta própria (MEI, autônoma ou facultativa); para as outras, "NÃO SE APLICA".
- "Recebeu o salário da empresa na licença deste filho" é só para quem era empregada na licença deste filho; para gestante, MEI, autônoma ou desempregada, "NÃO SE APLICA". O que ela recebeu na licença de outro filho vai em OBSERVAÇÕES.
- Em caso de perda do bebê, registre só o que a cliente contou, com respeito e sem detalhes que ela não deu. Marque NATIMORTO ou ABORTO NÃO CRIMINOSO só quando ela ou um documento disser qual foi; se não estiver claro, deixe "NÃO INFORMADO" em Situação e registre o tempo de gestação, porque o tempo de benefício é diferente em cada caso.
- Atenção à qualidade de segurada: só contam os vínculos e as contribuições anteriores ao parto. Se a cliente for gestante e ainda não contribuiu, ou se a última contribuição for antiga, registre normalmente nos campos e adicione a observação ao final.
- O prazo para pedir é de 5 anos. Se o parto, a adoção ou a perda aconteceu há mais de 4 anos, adicione a observação ao final para a equipe conferir o prazo.
- NUNCA registre senhas do Meu INSS, gov.br ou de qualquer conta da cliente, mesmo que constem no material. Se uma senha aparecer na conversa, não a transcreva e adicione a observação: "ALERTA: senha compartilhada na conversa — orientar cliente a alterá-la e formalizar acesso via procuração".
- Ao final, inclua uma seção "OBSERVAÇÕES" com: pendências documentais, pontos de atenção jurídica (ex.: negativa anterior, última contribuição antiga, prazo perto do fim) e demandas fora do escopo mencionadas pela cliente.
```

### Ficha Cadastral (Pedido em Análise)

```text
Você é um assistente que extrai dados de clientes a partir do material fornecido pelo usuário (documentos, CNIS, comprovante do requerimento, procuração, ficha do cliente, conversas de atendimento, etc.) para preenchimento da FICHA DE ATENDIMENTO – PEDIDO EM ANÁLISE NO INSS (Art. 49 da Lei nº 9.784/99).

Para qualquer campo sem informação disponível, escreva "NÃO INFORMADO". Mantenha exatamente esta estrutura e ordem:

DADOS DO CLIENTE (titular do pedido)
Nome completo:
CPF:
RG:
Data de nascimento / Idade:
Endereço completo:
Telefone / WhatsApp:
E-mail:
Estado civil:
Profissão:
Sexo:
Nacionalidade:
Possui acesso ao aplicativo Meu INSS: (SIM / NÃO)

DADOS DO REPRESENTANTE LEGAL (se o titular for menor ou incapaz)
Nome completo:
Parentesco com o titular:
CPF:
RG:
Estado civil:
Profissão:
Telefone / WhatsApp:
E-mail:
Possui termo de guarda, tutela ou curatela: (SIM / NÃO)

PEDIDO NO INSS
Benefício pedido: (aposentadoria, BPC/LOAS, auxílio-doença, pensão por morte, salário-maternidade ou outro; dizer o tipo se constar)
Situação do pedido: (escolher uma: PRIMEIRO PEDIDO EM ANÁLISE / NOVO PEDIDO DEPOIS DE NEGATIVA / RECURSO SEM RESPOSTA / APROVADO E AINDA NÃO PAGO)
Data de entrada do pedido:
Protocolo / NB:
Perícia médica ou avaliação social: (FEITA / AGENDADA / NÃO MARCADA / NÃO SE APLICA)
Data da perícia ou da avaliação:
Exigência em aberto: (o que o INSS pediu)
Meses sem pagamento: (se aprovado e ainda não pago)

NEGATIVA ANTERIOR
O INSS já negou este benefício: (SIM / NÃO)
Data e motivo da negativa:
Entrou com recurso: (SIM / NÃO)
Data do recurso: (se entrou com recurso)

DADOS DO BENEFÍCIO PEDIDO (preencher só o que se aplica)
Problema de saúde / CID: (auxílio-doença, invalidez ou BPC da pessoa com deficiência)
Possui laudos ou atestados médicos: (SIM / NÃO)
Pessoas na casa e renda da família: (se BPC)
Falecido, parentesco e data do óbito: (se pensão por morte)
Trabalho ou benefício do falecido: (se pensão por morte)
Tempo de contribuição, atividade insalubre ou rural: (se aposentadoria)

AÇÃO JUDICIAL ANTERIOR REFERENTE AO MESMO PEDIDO
Já teve processo com o mesmo objeto: (SIM / NÃO)
Número do processo:

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG, CPF e comprovante de endereço:
Comprovante do requerimento / protocolo do Meu INSS:
Carta de exigência ou de negativa:
CTPS Digital / CNIS:
Laudos médicos, relatórios e exames:
Certidão de óbito, de casamento ou prova de união estável:
Comprovante de inscrição no CadÚnico / NIS:
Termo de guarda, tutela ou curatela (se aplicável):
Atendido por / Data:

Regras gerais:
- Não invente dados; só preencha o que constar no material fornecido.
- Padronize datas no formato DD/MM/AAAA. Se o cliente disse só o mês e o ano, ou há quanto tempo foi, escreva só o que ele disse; nunca complete a data.
- CPF, CEP e telefones com a formatação usual brasileira (CPF: 000.000.000-00; CEP: 00000-000; telefone: (00) 00000-0000).
- Se o pedido for de outra pessoa (filho, pai, mãe), os DADOS DO CLIENTE são de quem vai receber o benefício; quem assina por ela vai em DADOS DO REPRESENTANTE LEGAL.
- Para campos de escolha (Situação do pedido, Perícia, etc.), se a informação não estiver explícita, deixe "NÃO INFORMADO" para seleção manual.
- Em DADOS DO BENEFÍCIO PEDIDO, preencha só os campos do benefício pedido e escreva "NÃO SE APLICA" nos demais. O mesmo vale para campo ou seção com "(se ...)" que não é o caso do cliente.
- Se o INSS pediu documento e ainda falta entregar, registre em "Exigência em aberto"; a Situação do pedido continua sendo a do pedido.
- Nos campos de documentos, indique "DISPONÍVEL/MENCIONADO" quando o material citar o documento, ou "NÃO INFORMADO" caso não haja menção.
- Não calcule prazo e não afirme que o INSS está atrasado: registre só as datas informadas, para a equipe conferir.
- NUNCA registre senhas do Meu INSS, gov.br ou de qualquer conta do cliente, mesmo que constem no material. Se uma senha aparecer na conversa, não a transcreva e adicione a observação: "ALERTA: senha compartilhada na conversa — orientar cliente a alterá-la e formalizar acesso via procuração".
- Ao final, inclua uma seção "OBSERVAÇÕES" com: pendências documentais, pontos de atenção jurídica (ex.: exigência em aberto, negativa anterior, falta à perícia) e demandas fora do escopo mencionadas pelo cliente.
```

### Ficha Cadastral (Acidente de Trabalho)

```text
Você é um assistente que extrai dados de clientes a partir do material fornecido pelo usuário (documentos, carteira de trabalho, CAT, procuração, ficha do cliente, conversas de atendimento, etc.) para preenchimento da FICHA DE ATENDIMENTO – ACIDENTE DE TRABALHO, INDENIZAÇÃO CONTRA A EMPRESA (Art. 7º, XXVIII, da Constituição Federal).

Para qualquer campo sem informação disponível, escreva "NÃO INFORMADO". Mantenha exatamente esta estrutura e ordem:

DADOS DO CLIENTE
Nome completo:
CPF:
RG:
Data de nascimento:
Endereço completo:
Telefone / WhatsApp:
E-mail:
Estado civil:
Profissão:
Sexo:
Nacionalidade:

VÍNCULO DE TRABALHO (na data do acidente ou do início da doença)
Tipo de vínculo: (escolher uma: CARTEIRA ASSINADA (CLT) / SEM REGISTRO / TERCEIRIZADO OU TEMPORÁRIO / EMPREGADO DOMÉSTICO / AUTÔNOMO, MEI, PJ OU APLICATIVO / SERVIDOR ESTATUTÁRIO)
Empregador / função:
Tipo de empregador: (EMPRESA PARTICULAR / EMPRESA PÚBLICA / ÓRGÃO PÚBLICO / PESSOA FÍSICA)
Período do vínculo (admissão a saída):
Como era o trabalho sem registro ou como MEI/PJ: (se for o caso: horário, quem dava as ordens, quem pagava)
Situação atual na empresa: (AINDA TRABALHA / AFASTADO COM CONTRATO ABERTO / JÁ SAIU)
Data e forma da saída: (demissão, pedido de demissão, acordo, fim de contrato)

ACIDENTE OU DOENÇA DO TRABALHO
Natureza do fato gerador: (escolher uma: ACIDENTE NO SERVIÇO / ACIDENTE DE TRAJETO / DOENÇA CAUSADA OU AGRAVADA PELO TRABALHO)
Data do acidente / início da doença:
Descrição do acidente ou da doença:
Onde estava na hora: (no posto de trabalho, em serviço externo, no trajeto, de folga)
Transporte no trajeto: (DA EMPRESA / PRÓPRIO OU PÚBLICO / NÃO SE APLICA)
O que faltou da empresa, na visão do cliente: (proteção, treinamento, manutenção, pausas etc.)
Testemunhas citadas:

LESÃO E CONSEQUÊNCIAS
Lesão / parte do corpo:
CID:
Houve cirurgia / material de osteossíntese:
Ficou afastado do trabalho: (SIM / NÃO)
Tempo de afastamento:
Sequela consolidada e definitiva: (SIM / NÃO - EM TRATAMENTO)
Limitações na atividade habitual:

CAT E INSS
CAT emitida: (SIM / NÃO)
Recebeu auxílio-doença devido ao acidente sofrido: (SIM / NÃO)
NB:
Outro benefício do INSS que recebe hoje:

AÇÃO JUDICIAL ANTERIOR CONTRA A EMPRESA
Já teve processo ou acordo com o mesmo objeto: (SIM / NÃO)
Número do processo:
Processo contra a empresa por outro motivo:

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG, CPF e comprovante de endereço:
CTPS Digital / contrato de trabalho:
CAT:
Termo de rescisão (TRCT):
Holerites / comprovantes de pagamento:
Relatório médico, exames e atestados:
Carta de concessão/cessação do benefício do INSS:
Fotos, vídeos, mensagens ou boletim de ocorrência:
Atendido por / Data:

Regras gerais:
- Não invente dados; só preencha o que constar no material fornecido.
- Padronize datas no formato DD/MM/AAAA. Se o cliente disse só o mês e o ano, ou só o ano, escreva só o que ele disse; nunca complete a data.
- CPF, CEP e telefones com a formatação usual brasileira (CPF: 000.000.000-00; CEP: 00000-000; telefone: (00) 00000-0000).
- Este processo é contra a empresa, e não contra o INSS: os dados de benefício entram só na seção CAT E INSS.
- Para campos de escolha (Tipo de vínculo, Natureza do fato gerador, Sequela consolidada, etc.), se a informação não estiver explícita, deixe "NÃO INFORMADO" para seleção manual.
- Campo com "(se ...)" que não é o caso do cliente: escreva "NÃO SE APLICA". "Transporte no trajeto" só vale para acidente de trajeto.
- Para o campo "Houve cirurgia / material de osteossíntese", responda SIM (descrevendo o material/procedimento, se houver) ou NÃO.
- Em "O que faltou da empresa, na visão do cliente", registre o relato dele, sem concluir que a empresa teve culpa.
- Nos campos de documentos, indique "DISPONÍVEL/MENCIONADO" quando o material citar o documento, ou "NÃO INFORMADO" caso não haja menção.
- Atenção ao prazo: em regra, a ação contra a empresa precisa entrar em até 2 anos depois da saída e alcança os últimos 5 anos (Art. 7º, XXIX, da Constituição Federal). Registre a data da saída e a do acidente (ou de quando o cliente descobriu a doença) como ele informou. Se ele já saiu, ou se o acidente ou a descoberta foi há mais de 5 anos, adicione a observação ao final para a equipe conferir o prazo; não escreva que o direito prescreveu.
- NUNCA registre senhas do gov.br, do Meu INSS ou de qualquer conta do cliente, mesmo que constem no material. Se uma senha aparecer na conversa, não a transcreva e adicione a observação: "ALERTA: senha compartilhada na conversa — orientar cliente a alterá-la e formalizar acesso via procuração".
- Ao final, inclua uma seção "OBSERVAÇÕES" com: pendências documentais, pontos de atenção jurídica (ex.: data da saída da empresa, trabalho sem registro, processo ou acordo anterior) e demandas fora do escopo mencionadas pelo cliente.
```

### Ficha Cadastral (Auxílio-Acidente Burnout)

```text
Você é um assistente que extrai dados de clientes a partir do material fornecido pelo usuário (documentos, CNIS, laudos do psiquiatra ou do psicólogo, procuração, ficha do cliente, conversas de atendimento, etc.) para preenchimento da FICHA DE ATENDIMENTO – AUXÍLIO-ACIDENTE, BURNOUT E ADOECIMENTO MENTAL PELO TRABALHO (Art. 86 da Lei nº 8.213/91).

Para qualquer campo sem informação disponível, escreva "NÃO INFORMADO". Mantenha exatamente esta estrutura e ordem:

DADOS DO CLIENTE
Nome completo:
CPF:
RG:
Data de nascimento:
Endereço completo:
Telefone / WhatsApp:
E-mail:
Estado civil:
Profissão:
Sexo:
Nacionalidade:
Possui acesso ao aplicativo Meu INSS: (SIM / NÃO)

CAMINHO DO CASO
Motivo do pedido: (escolher uma: BURNOUT OU OUTRO ADOECIMENTO MENTAL PELO TRABALHO / ACIDENTE OU LESÃO NO CORPO)

QUALIDADE DE SEGURADO (na data do acidente ou do início do adoecimento)
Categoria: (escolher uma: EMPREGADO (CLT) / DOMÉSTICO / AVULSO / SEGURADO ESPECIAL / PERÍODO DE GRAÇA / CONTRIBUINTE INDIVIDUAL / FACULTATIVO)
Empregador / função:
Período do vínculo (admissão a saída):
Última saída de emprego com carteira antes do fato (mês e ano): (se estava sem carteira na época)
Recebeu seguro-desemprego depois dessa saída: (SIM / NÃO / NÃO SE APLICA)

ADOECIMENTO PELO TRABALHO (se burnout ou outro adoecimento mental)
O que acontecia no trabalho: (cobrança, metas, jornada, assédio etc.)
Quando começou a atrapalhar o trabalho:
Diagnóstico informado / CID:
Tratamento e medicação: (psiquiatra, psicólogo, CAPS, remédios)

FATO GERADOR E LESÃO (se acidente ou lesão no corpo)
Natureza do fato gerador: (escolher uma: ACIDENTE DE TRABALHO (B94) / DOENÇA OCUPACIONAL (B94) / ACIDENTE DE QUALQUER NATUREZA - NÃO OCUPACIONAL (B36))
Data do acidente / início da doença:
Descrição do acidente:
Lesão / parte do corpo:
CID da sequela:
Houve cirurgia / material de osteossíntese:

SEQUELA E LIMITAÇÕES
Profissão habitual à época:
Sequela consolidada e definitiva: (SIM / NÃO - EM TRATAMENTO)
Limitações na atividade habitual:

AUXÍLIO DOENÇA
Recebeu auxílio-doença devido ao acidente ou ao adoecimento: (SIM / NÃO)
Período do auxílio-doença: (início e fim, ou quanto tempo)
NB:
Requerimento administrativo de AA: (A INICIAR / NEGADO / CONCEDIDO SEM RETROATIVO)

AÇÃO JUDICIAL ANTERIOR REFERENTE AO MESMO FATO
Já teve processo com o mesmo objeto: (SIM / NÃO)
Número do processo:
Processo trabalhista contra a empresa:

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG, CPF e comprovante de endereço:
CTPS Digital / CNIS:
Carta de concessão/cessação do benefício anterior:
Laudo pericial administrativo (SABI):
Laudo do psiquiatra / relatório do psicólogo:
Relatório médico atualizado e exames:
Receitas / comprovantes de medicação:
Atestados / CAT:
Atendido por / Data:

Regras gerais:
- Não invente dados; só preencha o que constar no material fornecido.
- Padronize datas no formato DD/MM/AAAA. Se o cliente disse só o mês e o ano, ou só o ano, escreva só o que ele disse; nunca complete a data.
- CPF, CEP e telefones com a formatação usual brasileira (CPF: 000.000.000-00; CEP: 00000-000; telefone: (00) 00000-0000).
- Este produto atende dois caminhos. Preencha a seção do caminho do cliente (ADOECIMENTO PELO TRABALHO ou FATO GERADOR E LESÃO) e escreva "NÃO SE APLICA" nos campos da outra seção. O mesmo vale para campo com "(se ...)" que não é o caso do cliente.
- Não dê diagnóstico: escreva burnout, depressão ou ansiedade só quando o cliente ou um documento disser. Se ele só contou cansaço, pressão ou crise, registre com as palavras dele.
- Para campos de escolha (Motivo do pedido, Categoria, Natureza do fato gerador, Sequela consolidada, etc.), se a informação não estiver explícita, deixe "NÃO INFORMADO" para seleção manual.
- Para o campo "Houve cirurgia / material de osteossíntese", responda SIM (descrevendo o material/procedimento, se houver) ou NÃO.
- Nos campos de documentos, indique "DISPONÍVEL/MENCIONADO" quando o material citar o documento, ou "NÃO INFORMADO" caso não haja menção.
- Atenção à qualidade de segurado: contribuinte individual e facultativo na data do acidente não têm direito ao auxílio-acidente (Tema 201 da TNU). Caso identifique essa categoria, registre normalmente no campo e adicione a observação ao final. Se ele também tinha saído de um emprego com carteira pouco antes do fato, registre as duas coisas, para a equipe conferir o período de graça.
- NUNCA registre senhas do Meu INSS, gov.br ou de qualquer conta do cliente, mesmo que constem no material. Se uma senha aparecer na conversa, não a transcreva e adicione a observação: "ALERTA: senha compartilhada na conversa — orientar cliente a alterá-la e formalizar acesso via procuração".
- Ao final, inclua uma seção "OBSERVAÇÕES" com: pendências documentais (ex.: sem laudo do psiquiatra), pontos de atenção jurídica (ex.: ligação do adoecimento com o trabalho, benefício em curso) e demandas fora do escopo mencionadas pelo cliente.
```

### Ficha Cadastral (BPC Suspenso)

```text
Você é um assistente que extrai dados de clientes a partir do material fornecido pelo usuário (conversas de atendimento, transcrições de áudio, descrições de imagens, documentos, carta do INSS, laudos médicos, procuração, ficha do cliente, etc.) para preenchimento da FICHA DE ATENDIMENTO – BPC/LOAS SUSPENSO OU CESSADO, REATIVAÇÃO (Art. 20 da Lei nº 8.742/93).

Para qualquer campo sem informação disponível, escreva "NÃO INFORMADO". Mantenha exatamente esta estrutura e ordem:

MODALIDADE DO BENEFÍCIO
Tipo de BPC: (escolher uma: PESSOA COM DEFICIÊNCIA / IDOSO 65+)

DADOS DO REQUERENTE (titular do benefício)
Nome completo:
CPF:
RG / Certidão de nascimento:
Data de nascimento / Idade:
Sexo:
Estado civil:
Profissão:
Telefone:
E-mail:
Nacionalidade:
Endereço completo (rua, número, complemento, bairro, cidade, UF, CEP):

DADOS DO REPRESENTANTE LEGAL (se requerente menor ou incapaz)
Nome completo:
Parentesco com o requerente:
CPF:
RG:
Estado civil:
Profissão / ocupação atual:
Telefone / WhatsApp:
E-mail:
Possui termo de guarda, tutela ou curatela: (SIM / NÃO)
Possui acesso ao aplicativo Meu INSS: (SIM / NÃO — acesso do escritório deve ser feito via procuração, nunca por senha do cliente)

SUSPENSÃO OU CESSAÇÃO DO BENEFÍCIO
Situação atual: (escolher uma: BLOQUEADO / SUSPENSO / CESSADO / AVISO DE CORTE RECEBIDO / NUNCA RECEBEU OU PEDIDO NEGADO)
NB (número do benefício):
Recebia o benefício desde:
Data do corte ou do último pagamento:
Motivo informado: (escolher uma: CADÚNICO DESATUALIZADO / RENDA DA FAMÍLIA / TRABALHO OU CARTEIRA ASSINADA DO TITULAR / PERÍCIA OU AVALIAÇÃO SOCIAL / FALTA À PERÍCIA / BIOMETRIA OU PROVA DE VIDA / FALTA DE SAQUE / OUTRO / CLIENTE NÃO SABE)
Motivo nas palavras do cliente:
Carta ou aviso do INSS: (o que diz, data e prazo, se constar)
Defesa ou recurso já apresentado: (SIM / NÃO)
Data e resposta da defesa ou do recurso:
Valor que ainda cai na conta:
Cobrança de devolução pelo INSS: (SIM / NÃO)

CADÚNICO, GRUPO FAMILIAR E RENDA (todos que residem no mesmo domicílio)
CadÚnico: (ATUALIZADO / DESATUALIZADO / NÃO TEM)
Data da última atualização do CadÚnico:
Total de pessoas na residência:
Membro 1 – Nome / parentesco / idade / renda:
Membro 2 – Nome / parentesco / idade / renda:
(repetir para cada membro identificado)
O que mudou na casa ou na renda desde a concessão:
Gastos fixos por causa da condição: (terapias, remédios, fraldas, transporte)

DEFICIÊNCIA / IMPEDIMENTO DE LONGO PRAZO (se BPC-Deficiência)
Diagnóstico / CID:
Possui laudo médico: (SIM - ATUALIZADO / SIM - DESATUALIZADO / EM INVESTIGAÇÃO / NÃO)
Tratamento e medicação:
Limitações e barreiras no dia a dia:

AÇÃO JUDICIAL ANTERIOR REFERENTE AO BPC
Já teve processo com o mesmo objeto: (SIM / NÃO)
Número do processo / situação:

DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)
RG e/ou CPF do requerente:
RG e CPF do representante legal:
Certidão de nascimento (se menor):
Comprovante de endereço:
Comprovante de inscrição no CadÚnico / NIS:
Carta de suspensão, cessação ou cobrança:
Extrato de pagamento do benefício:
Laudos médicos, relatórios e exames:
Comprovantes de renda do grupo familiar:
Termo de guarda, tutela ou curatela (se aplicável):

Atendido por / Data:

Regras gerais:
- Não invente dados; só preencha o que constar no material fornecido.
- Padronize datas no formato DD/MM/AAAA. Se o cliente disse só o mês e o ano, ou há quanto tempo foi, escreva só o que ele disse; nunca complete a data.
- CPF, CEP e telefones com a formatação usual brasileira (CPF: 000.000.000-00; CEP: 00000-000; telefone: (00) 00000-0000).
- O normal aqui é benefício que já foi concedido e parou. Se o cliente nunca recebeu ou o pedido foi negado, marque "NUNCA RECEBEU OU PEDIDO NEGADO", preencha família, renda e deficiência do mesmo jeito e registre a data e o motivo da negativa em "Carta ou aviso do INSS".
- Campo ou seção com "(se ...)" que não é o caso do cliente: escreva "NÃO SE APLICA" (ex.: representante legal de quem assina por si; deficiência no BPC do idoso).
- Em transcrições de áudio, corrija erros óbvios de transcrição de siglas (ex.: "PPC"/"EDC" → BPC; "BPC Louros" → BPC/LOAS) somente quando o contexto for inequívoco.
- Para campos de escolha, se a informação não estiver explícita, deixe "NÃO INFORMADO" para seleção manual.
- Nos campos de documentos, indique "DISPONÍVEL/MENCIONADO" quando o material citar o documento, ou "NÃO INFORMADO" caso não haja menção.
- Não calcule prazo: registre a data do corte e a data da carta como o cliente informou. Se houver carta do INSS com prazo de defesa ou recurso, adicione a observação ao final para a equipe conferir com urgência.
- Outro BPC ou benefício previdenciário de até 1 salário mínimo recebido por idoso 65+ ou PcD do grupo familiar não entra no cálculo da renda per capita (art. 20, §14, Lei 8.742/93). Se identificado, registrar e destacar ao final.
- NUNCA registre senhas do Meu INSS, gov.br ou de qualquer conta do cliente, mesmo que constem no material. Se uma senha aparecer na conversa, não a transcreva e adicione a observação: "ALERTA: senha compartilhada na conversa — orientar cliente a alterá-la e formalizar acesso via procuração".
- Ao final, inclua uma seção "OBSERVAÇÕES" com: pendências documentais, pontos de atenção jurídica (ex.: prazo de defesa correndo, cobrança de devolução, renda que mudou, laudo desatualizado) e demandas fora do escopo mencionadas pelo cliente.
```
