from __future__ import annotations
from typing import List
from pypdf import PdfReader


def leer_pdfs_a_texto(paths: List[str], max_chars: int = 120_000) -> str:
    """
    Lee uno o varios PDFs y devuelve un solo texto unido.
    max_chars limita el tamaño para evitar prompts gigantes.
    """
    chunks: List[str] = []

    for path in paths:
        reader = PdfReader(path)
        parts: List[str] = []

        for page in reader.pages:
            txt = page.extract_text() or ""
            txt = txt.replace("\x00", "").strip()
            if txt:
                parts.append(txt)

        doc_text = "\n\n".join(parts)
        if doc_text:
            chunks.append(f"=== PDF: {path} ===\n{doc_text}")

    full_text = "\n\n".join(chunks).strip()

    # Recorte de seguridad (para no mandar demasiado)
    if len(full_text) > max_chars:
        full_text = full_text[:max_chars] + "\n\n[...texto recortado por límite...]"

    return full_text
