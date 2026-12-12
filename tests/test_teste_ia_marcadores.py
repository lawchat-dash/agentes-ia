"""Testar IA: "[[audio:]]" sem nome é texto de regra, não ponto de mídia sem gravação (auditoria dos migrados, 12/12)."""
from app.gestao import teste_ia


def test_marcador_sem_nome_nao_conta_como_midia_faltando():
    agente = {"config": {}, "etapas": [{"codigo": "closer", "instrucao":
              "Em outra língua, as frases com @ e os [[audio:]] ficam como estão. [[audio:Explicando Grupo Familiar]]"}]}
    assert teste_ia.marcadores_sem_gravacao(agente) == ["[[audio:Explicando Grupo Familiar]] (etapa closer)"]
