from enum import Enum


class JobState(str, Enum):
    IDLE = "ocioso"
    PREPARING = "preparando"
    ANALYZING = "analisando"
    EDITING = "editando"
    PREVIEW = "gerando prévia"
    EXPORTING = "exportando"
    DONE = "concluído"
    CANCELLED = "cancelado"
    ERROR = "erro"
