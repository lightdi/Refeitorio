"""Erros de regra. O texto de cada um aparece na tela do aluno."""


class ErroDeRegra(Exception):
    mensagem = "Não deu certo. Tente de novo."

    def __init__(self):
        super().__init__(self.mensagem)


class PedidoInvalido(ErroDeRegra):
    mensagem = "Não entendemos o pedido. Tente de novo."


class AlunoDesconhecido(ErroDeRegra):
    mensagem = "Não encontramos você na lista. Fale com a equipe do refeitório."


class TurmaDesconhecida(ErroDeRegra):
    mensagem = "Não encontramos essa turma. Escolha outra."


class SemRegistroHoje(ErroDeRegra):
    mensagem = "Você ainda não registrou hoje. Não há o que desfazer."
