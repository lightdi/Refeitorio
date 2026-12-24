class ExclusaoProibida(Exception):
    """Aluno nunca é apagado: fica inativo e mantém o histórico."""


class RegraDeCadastro(Exception):
    """O cadastro foi recusado. A mensagem é para mostrar na tela."""
