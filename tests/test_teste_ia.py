"""Testar IA sem tokens (app/gestao/teste_ia.py): variáveis, gravações, links e o replay das respostas já dadas."""
from app.gestao import teste_ia

AGENTE = {
    "id": "a1", "nome": "Bia",
    "config": {"variables": {"OAB": "SP 1"}, "catalogo": {"papeis": {"closer": {
        "mensagem_troca": "Maravilha! O {{NOME ESCRITORIO}} pode te ajudar.", "boas_vindas": ""}}},
        "conhecimento": {"honorarios": "30%"}},
    "etapas": [{"codigo": "sdr", "instrucao": "Você é {{NOME AGENTE}}. OAB {{OAB}}. CNPJ {{CNPJ}}.\n"
                                             "Mande [[audio:Como funciona]] e o vídeo https://x.com/v/inicio.mp4"}],
}


def test_variaveis_sem_valor_e_marcadores_e_links():
    assert teste_ia.variaveis_sem_valor(AGENTE, "Escritório X") == ["CNPJ"]
    assert teste_ia.marcadores_sem_gravacao(AGENTE) == ["[[audio:Como funciona]] (etapa sdr)"]
    assert teste_ia.links_de_midia(AGENTE) == ["https://x.com/v/inicio.mp4"]


def test_replay_acusa_o_que_o_motor_de_hoje_barra():
    raw = {"mensagens": [{"texto": "Já te enviei o áudio explicando."}, {"texto": "Faz sentido? Podemos seguir?"}],
           "transferir_para": ""}
    achados = teste_ia.conferir_resposta(raw, "closer", "", {})
    assert "duas perguntas juntas" in achados and "disse que enviou algo que não foi enviado" in achados
    raw = {"mensagens": [{"texto": "Infelizmente não vamos conseguir seguir com o seu pedido."}], "transferir_para": ""}
    assert "disse que não dá para seguir sem encerrar" in teste_ia.conferir_resposta(raw, "sdr", "", {})
    assert teste_ia.conferir_resposta({"mensagens": [{"texto": "Qual o seu nome completo?"}]}, "contratos", "", {}) == []


async def test_links_quebrados_sem_rede_nao_quebra():
    import httpx

    def resposta(pedido):
        return httpx.Response(404 if "quebrado" in str(pedido.url) else 200)
    async with httpx.AsyncClient(transport=httpx.MockTransport(resposta)) as http:
        quebrados = await teste_ia.links_quebrados(["https://x.com/ok.mp4", "https://x.com/quebrado.ogg"], http)
    assert quebrados == ["https://x.com/quebrado.ogg (HTTP 404)"]
