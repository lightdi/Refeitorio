"""Erros de regra. O texto de cada um aparece na tela do aluno."""


class ErroDeRegra(Exception):
    mensagem = "Não deu certo. Tente de novo."
    # O que a resposta leva além da mensagem.
    detalhes = {}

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


class DataNaoConfirmada(ErroDeRegra):
    mensagem = "A data do terminal ainda não foi confirmada. Fale com a equipe do refeitório."


class DataJaConfirmada(ErroDeRegra):
    mensagem = "A data já foi confirmada. Para mudar, desligue e ligue o aparelho."


class DataNaoPodeSerConfirmada(ErroDeRegra):
    mensagem = "Esta data não pode estar certa. Aperte Ajustar para corrigir."


class DataForaDosLimites(ErroDeRegra):
    def __init__(self, minima, maxima):
        self.mensagem = f"Escolha uma data entre {minima:%d/%m/%Y} e {maxima:%d/%m/%Y}."
        super().__init__()


class VoltaPrecisaConfirmar(ErroDeRegra):
    mensagem = "Este terminal já foi usado depois dessa data. Confirme se ela está certa."

    def __init__(self, ate):
        super().__init__()
        self.detalhes = {"precisa_confirmar": True, "motivo": "volta", "ate": ate}


class ParadaPrecisaConfirmar(ErroDeRegra):
    mensagem = "Este terminal ficou muito tempo parado. Confirme se a data está certa."

    def __init__(self, ate):
        super().__init__()
        self.detalhes = {"precisa_confirmar": True, "motivo": "parada_longa", "ate": ate}


class AparelhoNaoReconhecido(ErroDeRegra):
    mensagem = "Não foi possível confirmar a data. Desligue e ligue o aparelho."


class AjusteFalhou(ErroDeRegra):
    mensagem = "Não foi possível mudar a data do aparelho. Tente de novo."
