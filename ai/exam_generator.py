from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Dict, List

from ai.openrouter_client import preguntar_openrouter


@dataclass
class Question:
    text: str
    options: Dict[str, str]
    correct: str
    explanation: str = ""


def _build_prompt(pdf_text: str) -> str:
    return f"""
Eres un generador de exámenes. Con base en el texto dado, crea EXACTAMENTE 10 preguntas de opción múltiple.

REGLAS:
- Cada pregunta debe tener 4 opciones: A, B, C, D.
- Debe haber SOLO 1 respuesta correcta.
- Las preguntas deben poder responderse usando ÚNICAMENTE el texto.
- Devuelve ÚNICAMENTE JSON válido, sin markdown, sin texto extra.

FORMATO JSON EXACTO:
{{
  "questions": [
    {{
      "text": "Pregunta...",
      "options": {{"A":"...","B":"...","C":"...","D":"..."}},
      "correct": "A",
      "explanation": "Breve explicación (1-2 líneas) citando idea del texto"
    }}
  ]
}}

TEXTO:
\"\"\"{pdf_text}\"\"\"
""".strip()


def generate_exam_from_text(pdf_text: str) -> List[Question]:
    # Para no reventar tokens: recortamos
    pdf_text = pdf_text.strip()
    if not pdf_text:
        raise ValueError("Texto vacío. No hay contenido para generar preguntas.")

    # Ajusta el recorte si tus PDFs son largos (esto ayuda a no pasar límites)
    max_chars = 12000
    if len(pdf_text) > max_chars:
        pdf_text = pdf_text[:max_chars]

    prompt = _build_prompt(pdf_text)
    raw = preguntar_openrouter(prompt)

    # Intenta extraer JSON (por si el modelo agrega algo)
    raw = raw.strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("La IA no devolvió JSON. Respuesta:\n" + raw[:400])

    data = json.loads(raw[start:end + 1])

    if "questions" not in data or not isinstance(data["questions"], list):
        raise ValueError("JSON inválido: falta 'questions'.")

    questions: List[Question] = []
    for q in data["questions"]:
        text = q.get("text", "").strip()
        options = q.get("options", {})
        correct = q.get("correct", "").strip().upper()
        explanation = q.get("explanation", "").strip()

        if not text or not isinstance(options, dict) or correct not in {"A", "B", "C", "D"}:
            raise ValueError("Una pregunta vino mal formada en el JSON.")

        # asegura A-D
        for k in ["A", "B", "C", "D"]:
            if k not in options:
                raise ValueError("Faltan opciones A-D en una pregunta.")

        questions.append(Question(text=text, options=options, correct=correct, explanation=explanation))

    if len(questions) != 10:
        raise ValueError(f"Se esperaban 10 preguntas y llegaron {len(questions)}.")

    return questions
