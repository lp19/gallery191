class FotosError(Exception):
    """Erro com mensagem pronta a mostrar ao utilizador."""


class NeedPassword(FotosError):
    pass


class Cancelled(FotosError):
    pass
