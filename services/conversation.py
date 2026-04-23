"""
Motor conversacional: detecta la intención del usuario y extrae contexto.
Sin APIs pagas — reglas + keywords + fuzzy matching.
"""
import re
from enum import Enum
from dataclasses import dataclass, field


class Intent(Enum):
    LOG_MEAL       = "log_meal"        # "comí arroz con pollo"
    PLAN_MEALS     = "plan_meals"      # "arma un plan con lo que tengo"
    DAILY_SUMMARY  = "daily_summary"   # "¿cómo voy hoy?"
    SUGGESTION     = "suggestion"      # "¿qué debería comer ahora?"
    UNKNOWN        = "unknown"


# ── Señales de intención ──────────────────────────────────────────────────────

LOG_SIGNALS = [
    r"\bcam[íi]\b", r"\bdesayun[eé]\b", r"\balmorc[eé]\b", r"\bcen[eé]\b",
    r"\bcom[íi]\b", r"\btom[eé]\b", r"\bbeb[íi]\b", r"\bmeren[dé]\b",
    r"\bme com[íi]\b", r"\bme tom[eé]\b", r"\bacab[oó] de comer\b",
    r"\bestoy comiendo\b", r"\bcomer\b.*\bhoy\b",
]

PLAN_SIGNALS = [
    r"\barm[ae]\b", r"\bcre[ae]\b", r"\bhaz(?:me)?\b", r"\bdis[eé]ña\b",
    r"\bprepara\b", r"\bsugiere\b.*\bplan\b", r"\bgen[eé]ra\b",
    r"\bnevera\b", r"\bfrigor[íi]fico\b", r"\btengo\b.*\bingrediente",
    r"\bingredientes disponibles\b", r"\blo que tengo\b", r"\bmis ingredientes\b",
    r"\bdieta\b.*\bmed", r"\bplan\b.*\bcomida", r"\bmen[úu]\b",
    r"\bpara el d[íi]a\b", r"\bdesayuno.*almuerzo.*cena\b",
]

SUMMARY_SIGNALS = [
    r"\bc[oó]mo voy\b", r"\bmi progreso\b", r"\bqu[eé] com[íi]\b.*\bhoy\b",
    r"\bresumen\b", r"\bcuantas calor[íi]as\b", r"\bbalance\b",
    r"\bcu[aá]nto me falta\b",
]

SUGGESTION_SIGNALS = [
    r"\bqu[eé]\b.*\bcomer\b", r"\bqu[eé]\b.*\bcomer[íi]a\b",
    r"\bme recomiendas\b", r"\bsu[giere|gerencia]\b",
    r"\btengo hambre\b", r"\bno s[eé]\b.*\bcomer\b",
    r"\bqu[eé] me conviene\b",
]

DIET_STYLES = {
    "mediterránea": {
        "description": "Dieta mediterránea",
        "preferred": ["aceite de oliva", "pescado", "legumbres", "verduras", "frutas", "pan integral"],
        "avoid":     ["frituras", "azúcar", "procesados"],
        "macro_bias": {"fat_healthy": True, "fiber_high": True},
    },
    "mediterranea": "mediterránea",  # alias sin tilde
    "keto": {
        "description": "Dieta cetogénica (keto)",
        "preferred": ["carne", "huevo", "aguacate", "queso", "aceite"],
        "avoid":     ["arroz", "papa", "pan", "azúcar", "frutas"],
        "macro_bias": {"carbs_max_pct": 0.05, "fat_pct": 0.70, "protein_pct": 0.25},
    },
    "alta proteína": {
        "description": "Alta proteína",
        "preferred": ["pollo", "huevo", "atún", "yogur", "legumbres", "carne"],
        "avoid":     [],
        "macro_bias": {"protein_pct": 0.40},
    },
    "alta proteina": "alta proteína",
    "balanceada": {
        "description": "Dieta balanceada",
        "preferred": [],
        "avoid":     [],
        "macro_bias": {},
    },
    "vegetariana": {
        "description": "Vegetariana",
        "preferred": ["huevo", "legumbres", "verduras", "frutas", "lácteos", "granos"],
        "avoid":     ["pollo", "carne", "atún", "sardinas", "salmon"],
        "macro_bias": {"fiber_high": True},
    },
    "hipocalórica": {
        "description": "Hipocalórica (déficit)",
        "preferred": ["verduras", "pollo", "huevo", "legumbres"],
        "avoid":     ["aceite", "mantequilla", "frituras"],
        "macro_bias": {"calorie_reduction": 0.80},
    },
}


@dataclass
class ConversationContext:
    intent: Intent = Intent.UNKNOWN
    raw_text: str = ""
    diet_style: str = "balanceada"
    diet_config: dict = field(default_factory=dict)
    available_ingredients: list[str] = field(default_factory=list)
    meal_type: str | None = None  # si el intent es LOG_MEAL


def detect_intent(text: str) -> Intent:
    text_lower = text.lower()

    # Prioridad: PLAN > LOG > SUMMARY > SUGGESTION
    for pattern in PLAN_SIGNALS:
        if re.search(pattern, text_lower):
            return Intent.PLAN_MEALS

    for pattern in LOG_SIGNALS:
        if re.search(pattern, text_lower):
            return Intent.LOG_MEAL

    for pattern in SUMMARY_SIGNALS:
        if re.search(pattern, text_lower):
            return Intent.DAILY_SUMMARY

    for pattern in SUGGESTION_SIGNALS:
        if re.search(pattern, text_lower):
            return Intent.SUGGESTION

    # Heurística: si menciona alimentos sin verbos de acción → probablemente LOG
    food_words = ["arroz", "pollo", "carne", "papa", "arepa", "huevo", "pasta",
                  "frijoles", "lentejas", "atún", "pan", "avena", "yuca"]
    if any(w in text_lower for w in food_words):
        return Intent.LOG_MEAL

    return Intent.UNKNOWN


def detect_diet_style(text: str) -> tuple[str, dict]:
    text_lower = text.lower()
    for key, config in DIET_STYLES.items():
        if key in text_lower:
            if isinstance(config, str):  # alias
                real_config = DIET_STYLES[config]
                return config, real_config
            return key, config
    return "balanceada", DIET_STYLES["balanceada"]


def extract_available_ingredients(text: str, all_aliases: list[str]) -> list[str]:
    """
    Extrae ingredientes mencionados en texto como:
    'tengo pollo, arroz, tomate y aguacate'
    """
    from rapidfuzz import process, fuzz

    # Eliminar frases de contexto antes de buscar ingredientes
    cleaned = re.sub(
        r"(en mi nevera|tengo|disponible[s]?|ingredientes?|para hacer|para preparar|"
        r"con lo que tengo|cuento con|hay|existe[n]?)",
        " ", text, flags=re.IGNORECASE
    )
    # Separar por comas, "y", "e"
    parts = re.split(r",|;|\by\b|\be\b", cleaned, flags=re.IGNORECASE)
    found = []
    for part in parts:
        part = part.strip()
        if len(part) < 3:
            continue
        result = process.extractOne(part, all_aliases, scorer=fuzz.token_set_ratio, score_cutoff=65)
        if result:
            found.append(result[0])

    return list(set(found))


def parse_context(text: str, all_aliases: list[str]) -> ConversationContext:
    intent = detect_intent(text)
    diet_style, diet_config = detect_diet_style(text)

    ctx = ConversationContext(
        intent=intent,
        raw_text=text,
        diet_style=diet_style,
        diet_config=diet_config,
    )

    if intent == Intent.PLAN_MEALS:
        ctx.available_ingredients = extract_available_ingredients(text, all_aliases)

    return ctx
