from datetime import date

from flask import request, url_for

POR_PAGINA = 100

def parse_fecha(valor: str | None) -> date:
    try:
        return date.fromisoformat(valor) if valor else date.today()
    except ValueError:
        return date.today()


def paginar(total: int, por_pagina: int = POR_PAGINA) -> dict:
    """Página pedida en ?pagina= (acotada) con lo necesario para la plantilla."""
    paginas = max(1, -(-total // por_pagina))
    try:
        pagina = min(max(1, int(request.args.get("pagina", 1))), paginas)
    except ValueError:
        pagina = 1
    return {"pagina": pagina, "paginas": paginas, "total": total, "por_pagina": por_pagina,
            "offset": (pagina - 1) * por_pagina}


def url_con(**cambios) -> str:
    """URL de la vista actual conservando sus filtros, con los cambios dados (None quita el parámetro)."""
    args = {k: v for k, v in request.args.items() if v != ""}
    args.update(cambios)
    return url_for(request.endpoint, **{k: v for k, v in args.items() if v is not None})
