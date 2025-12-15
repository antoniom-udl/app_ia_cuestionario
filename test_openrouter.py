from ai.openrouter_client import preguntar_openrouter

if __name__ == "__main__":
    prompt = "Explícame qué es la inteligencia artificial en 2 líneas."
    respuesta = preguntar_openrouter(prompt)
    print("\n--- RESPUESTA ---\n")
    print(respuesta)
