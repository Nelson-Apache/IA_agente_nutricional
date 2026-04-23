"""Script de instalación inicial. Descarga modelos necesarios."""
import subprocess
import sys


def run(cmd):
    print(f"\n$ {cmd}")
    result = subprocess.run(cmd, shell=True)
    if result.returncode != 0:
        print(f"ERROR en: {cmd}")
        sys.exit(1)


def main():
    print("=== Setup: Agente de Dietas ===\n")

    # 1. Instalar dependencias
    run(f"{sys.executable} -m pip install -r requirements.txt")

    # 2. Descargar modelo de spaCy en español
    print("\nDescargando modelo de spaCy (español)...")
    run(f"{sys.executable} -m spacy download es_core_news_sm")

    # 3. Pre-descargar sentence-transformers (opcional pero recomendado)
    print("\nDescargando modelo sentence-transformers (multilingual, ~120MB)...")
    try:
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
        print("  Modelo descargado y cacheado.")
    except Exception as e:
        print(f"  Advertencia: {e}. Se descargará la primera vez que se use.")

    # 4. Inicializar base de datos
    print("\nInicializando base de datos SQLite...")
    from models.database import init_db
    init_db()
    print("  diet_agent.db creada.")

    print("\n=== Setup completado ===")
    print("Próximos pasos:")
    print("  python main.py new-user          # Crear tu perfil")
    print("  python main.py chat --user-id 1  # Modo chat")
    print("  python main.py serve             # API REST en :8000")


if __name__ == "__main__":
    main()
