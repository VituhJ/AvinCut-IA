class AutocutError(Exception):
    """Erro com mensagem em PT-BR pronta para o usuário e detalhe técnico para o log."""

    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.message = message
        self.detail = detail


class Cancelled(Exception):
    pass
