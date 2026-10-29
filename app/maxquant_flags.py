"""MaxQuant row flags shared by primary tables and evidence details."""


def is_decoy(row) -> bool:
    """Accept either explicit flag; accession prefixes never classify a row."""
    return any(row.get(column) == "+" for column in ("Reverse", "Decoy"))
