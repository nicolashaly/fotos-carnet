"""Limpieza y formato del RUT chileno para el letrero (sin validar el digito
verificador: se imprime tal cual lo escribe el usuario)."""


def limpiar_texto_rut(texto: str) -> str:
    """
    Deja solo lo que puede tener un RUT mientras se escribe: numeros (y puntos)
    antes del guion y, despues, un unico caracter que es un numero o K.
    Sin guion, la K solo se acepta al final ('12345678K').
    Ej: '12.345.a678-kx' -> '12.345.678-K'.
    """
    texto = texto.upper()
    cuerpo, guion, resto = texto.partition("-")
    numeros = "".join(c for c in cuerpo if c.isdigit() or c == ".")
    if guion:
        digito = next((c for c in resto if c.isdigit() or c == "K"), "")
        return f"{numeros}-{digito}"
    if cuerpo.rstrip().endswith("K"):
        numeros += "K"
    return numeros


def formatear_rut(rut_crudo: str) -> str:
    """Convierte '123456789' o '12.345.678-9' en '12.345.678-9' (la k en K).
    Si no tiene forma de RUT (por ejemplo, esta vacio o no es numerico), devuelve
    el texto original sin tocar, para no inventar datos."""
    limpio = rut_crudo.upper()
    for separador in ".,- ":
        limpio = limpio.replace(separador, "")
    if len(limpio) < 2 or not limpio[:-1].isdigit():
        return rut_crudo.strip()
    cuerpo, dv = limpio[:-1], limpio[-1]
    cuerpo_con_puntos = f"{int(cuerpo):,}".replace(",", ".")
    return f"{cuerpo_con_puntos}-{dv}"
