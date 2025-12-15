import os
import requests
from dotenv import load_dotenv

load_dotenv()  # carga .env aunque corras desde la GUI

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "openai/gpt-4o-mini" 


def preguntar_openrouter(prompt: str, model: str = DEFAULT_MODEL) -> str:
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        return "❌ No encontré OPENROUTER_API_KEY en tu archivo .env (en la raíz del proyecto)."

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        # Recomendados por OpenRouter (no obligatorios, pero ayudan)
        "HTTP-Referer": "http://localhost",
        "X-Title": "App IA Cuestionario",
    }

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Responde en español, claro y breve."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.7,
        "max_tokens": 400,
    }

    try:
        r = requests.post(OPENROUTER_URL, headers=headers, json=payload, timeout=60)
        if r.status_code != 200:
            return f" Error {r.status_code}:\n{r.text}"

        data = r.json()
        return data["choices"][0]["message"]["content"].strip()

    except requests.exceptions.Timeout:
        return " Timeout: la petición tardó demasiado. Intenta de nuevo."
    except Exception as e:
        return f" Error inesperado: {e}"
