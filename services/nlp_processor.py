"""
Procesador NLP para extraer alimentos y cantidades del texto del usuario.
Estrategia: reglas + fuzzy matching + sentence-transformers como fallback.
Sin APIs pagas.
"""
import re
import json
from pathlib import Path
from typing import Optional
from rapidfuzz import fuzz, process

# sentence-transformers se carga bajo demanda (primera vez tarda ~30s)
_embedder = None
_food_embeddings = None


QUANTITY_PATTERNS = [
    (r'(\d+(?:\.\d+)?)\s*kg', lambda m: float(m.group(1)) * 1000),
    (r'(\d+(?:\.\d+)?)\s*g(?:ramos?)?', lambda m: float(m.group(1))),
    (r'(\d+(?:\.\d+)?)\s*ml', lambda m: float(m.group(1))),
    (r'(\d+(?:\.\d+)?)\s*taz(?:a|as)', lambda m: float(m.group(1)) * 240),
    (r'(\d+(?:\.\d+)?)\s*plato', lambda m: float(m.group(1)) * 300),
    (r'(\d+(?:\.\d+)?)\s*porcione?s?', lambda m: float(m.group(1)) * 200),
    (r'(\d+(?:\.\d+)?)\s*cucharad(?:a|as?)\s*soperas?', lambda m: float(m.group(1)) * 15),
    (r'(\d+(?:\.\d+)?)\s*cucharadit(?:a|as?)', lambda m: float(m.group(1)) * 5),
    (r'un(?:a)?\s+plato', lambda m: 300.0),
    (r'media\s+taza', lambda m: 120.0),
    (r'(\d+)\s+unidad(?:es)?', lambda m: float(m.group(1)) * 100),
]

MEAL_TYPE_KEYWORDS = {
    "desayuno": ["desayuno", "mañana", "morning", "breakfast"],
    "almuerzo": ["almuerzo", "almorcé", "mediodía", "lunch", "comida del día"],
    "cena": ["cena", "cenar", "noche", "dinner"],
    "merienda": ["merienda", "snack", "meriendé", "tarde", "colación"],
}

SEPARATORS = re.compile(
    r'\bcon\b|\by\b|\be\b|,|;|\bademás\b|\btambién\b|\bacompañado\b|\bde\b(?=\s)',
    re.IGNORECASE
)

NOISE_WORDS = {
    "comí", "comi", "desayuné", "desayune", "almorcé", "almorce",
    "cené", "cene", "tomé", "tome", "bebí", "bebi", "me", "hoy",
    "ayer", "anoche", "esta", "mañana", "para", "un", "una", "unos",
    "unas", "el", "la", "los", "las", "al", "del",
}


class NLPProcessor:
    def __init__(self, foods_db: list[dict]):
        self.foods_db = foods_db
        self._build_alias_index()

    def _build_alias_index(self):
        self.alias_map: dict[str, dict] = {}
        for food in self.foods_db:
            for alias in food["aliases"]:
                self.alias_map[alias.lower()] = food
            self.alias_map[food["name"].lower()] = food
        self.all_names = list(self.alias_map.keys())

    def detect_meal_type(self, text: str) -> str:
        text_lower = text.lower()
        for meal_type, keywords in MEAL_TYPE_KEYWORDS.items():
            if any(kw in text_lower for kw in keywords):
                return meal_type
        return "comida"

    def extract_quantity(self, text: str) -> tuple[float, str]:
        """Retorna (gramos_estimados, texto_sin_cantidad)."""
        text_clean = text.strip()
        for pattern, converter in QUANTITY_PATTERNS:
            match = re.search(pattern, text_clean, re.IGNORECASE)
            if match:
                try:
                    qty = converter(match)
                    text_clean = re.sub(pattern, "", text_clean, flags=re.IGNORECASE).strip()
                    return qty, text_clean
                except Exception:
                    continue
        return 0.0, text_clean  # 0 = usar porción típica

    def tokenize_foods(self, text: str) -> list[str]:
        """Separa el texto en tokens candidatos a alimentos."""
        chunks = SEPARATORS.split(text)
        tokens = []
        for chunk in chunks:
            chunk = chunk.strip()
            if not chunk:
                continue
            words = chunk.lower().split()
            filtered = [w for w in words if w not in NOISE_WORDS]
            if filtered:
                tokens.append(" ".join(filtered))
        return tokens

    def fuzzy_match(self, query: str, threshold: int = 65) -> Optional[tuple[dict, float]]:
        """Busca el alimento más parecido usando fuzzy matching."""
        query = query.lower().strip()
        if not query:
            return None

        # Coincidencia exacta primero
        if query in self.alias_map:
            return self.alias_map[query], 100.0

        # Fuzzy sobre todos los aliases
        result = process.extractOne(
            query,
            self.all_names,
            scorer=fuzz.token_set_ratio,
            score_cutoff=threshold,
        )
        if result:
            name, score, _ = result
            return self.alias_map[name], float(score)

        return None

    def semantic_match(self, query: str) -> Optional[tuple[dict, float]]:
        """Fallback: usa sentence-transformers para matching semántico."""
        global _embedder, _food_embeddings
        try:
            from sentence_transformers import SentenceTransformer
            import numpy as np

            if _embedder is None:
                print("  [NLP] Cargando modelo semántico (primera vez, ~30s)...")
                _embedder = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
                food_names = list(self.alias_map.keys())
                _food_embeddings = (food_names, _embedder.encode(food_names, normalize_embeddings=True))

            food_names, embeddings = _food_embeddings
            query_emb = _embedder.encode([query], normalize_embeddings=True)
            scores = (embeddings @ query_emb.T).flatten()
            best_idx = int(np.argmax(scores))
            best_score = float(scores[best_idx])

            if best_score > 0.55:
                return self.alias_map[food_names[best_idx]], best_score * 100
            return None
        except ImportError:
            return None

    def parse_meal(self, text: str) -> tuple[list[dict], str]:
        """
        Parsea texto libre y retorna lista de items detectados con cantidades.
        Cada item: {food: dict, quantity_g: float, confidence: float, raw: str}
        """
        meal_type = self.detect_meal_type(text)
        tokens = self.tokenize_foods(text)
        items = []

        seen_food_ids: set[int] = set()

        for token in tokens:
            quantity_g, food_text = self.extract_quantity(token)

            match = self.fuzzy_match(food_text)

            if match is None and food_text != token:
                match = self.fuzzy_match(token)

            if match is None:
                match = self.semantic_match(food_text)

            if match:
                food, confidence = match
                # Evitar duplicados del mismo alimento en la misma comida
                if food["id"] in seen_food_ids:
                    continue
                seen_food_ids.add(food["id"])
                if quantity_g == 0.0:
                    quantity_g = food.get("typical_portion", 100)
                items.append({
                    "food": food,
                    "quantity_g": quantity_g,
                    "confidence": confidence,
                    "raw": token,
                })

        return items, meal_type
