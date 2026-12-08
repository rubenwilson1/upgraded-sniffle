"""Listas de horas o minutos escritas con coma ("08,09,10"), para crear una regla por valor."""


def parse_two_digit_list(text, low, high, allowed=None):
    """Devuelve la lista ordenada y sin repetidos, o None si algo no es válido.
    Cada valor lleva 2 dígitos y está entre low y high (y en allowed si se da)."""
    values = []
    for part in str(text).replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue  # coma al final, al principio o doble ("12," o "08,,09")
        if len(part) != 2 or not part.isdigit():
            return None
        number = int(part)
        if not low <= number <= high or (allowed is not None and number not in allowed):
            return None
        if number not in values:
            values.append(number)
    return sorted(values) if values else None


def cartesian_pairs(hours, minutes):
    return [(h, m) for h in hours for m in minutes]
