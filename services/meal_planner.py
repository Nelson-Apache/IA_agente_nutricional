"""
Generador de planes de comida.
Dado un conjunto de ingredientes disponibles y un estilo de dieta,
construye desayuno + almuerzo + cena que cumplen los objetivos del usuario.
Sin APIs pagas — lógica de combinación + scoring.
"""
from dataclasses import dataclass, field
from services.nutrition_service import calculate_macros


# ── Distribución calórica por comida ─────────────────────────────────────────
MEAL_CALORIE_SPLIT = {
    "desayuno": 0.25,
    "almuerzo": 0.40,
    "cena":     0.30,
    "merienda": 0.05,
}

# ── Roles de alimentos dentro de una comida ───────────────────────────────────
FOOD_ROLES = {
    "base":      ["arroz blanco cocido", "arroz integral cocido", "pasta cocida",
                  "papa cocida", "yuca cocida", "arepa de maiz", "tortilla de maiz",
                  "pan blanco", "pan integral", "avena cocida"],
    "proteina":  ["pollo pechuga cocida", "pollo muslo cocido", "carne de res bistec",
                  "carne de res molida", "atun en lata", "salmon cocido",
                  "sardinas en lata", "huevo entero", "lentejas cocidas",
                  "frijoles negros cocidos", "frijoles rojos cocidos",
                  "garbanzo cocido", "yogur natural"],
    "vegetal":   ["tomate", "cebolla", "zanahoria cocida", "brocoli cocido",
                  "espinaca", "lechuga", "maiz cocido"],
    "grasa":     ["aguacate", "aceite de oliva", "aceite vegetal", "mantequilla",
                  "queso blanco"],
    "fruta":     ["banana", "manzana", "naranja", "platano maduro"],
    "extra":     ["frijoles negros cocidos", "frijoles rojos cocidos",
                  "garbanzo cocido", "lentejas cocidas"],
}

# ── Plantillas de comidas (qué roles incluir) ─────────────────────────────────
MEAL_TEMPLATES = {
    "desayuno": [
        {"roles": ["proteina", "grasa", "fruta"],          "label": "Ligero proteico"},
        {"roles": ["base", "proteina", "vegetal"],          "label": "Completo"},
        {"roles": ["base", "grasa", "fruta"],               "label": "Energético"},
        {"roles": ["proteina", "base", "vegetal", "grasa"], "label": "Mediterráneo"},
    ],
    "almuerzo": [
        {"roles": ["base", "proteina", "vegetal", "grasa"], "label": "Completo"},
        {"roles": ["base", "proteina", "vegetal", "extra"], "label": "Con legumbres"},
        {"roles": ["proteina", "vegetal", "grasa"],         "label": "Low-carb"},
    ],
    "cena": [
        {"roles": ["proteina", "vegetal", "grasa"],         "label": "Ligero"},
        {"roles": ["base", "proteina", "vegetal"],          "label": "Moderado"},
        {"roles": ["extra", "vegetal", "grasa"],            "label": "Vegetariano"},
    ],
}


@dataclass
class PlannedFood:
    food: dict
    quantity_g: float
    role: str
    calories: float
    protein: float
    carbs: float
    fat: float
    fiber: float


@dataclass
class PlannedMeal:
    meal_type: str
    label: str
    foods: list[PlannedFood] = field(default_factory=list)
    total_calories: float = 0
    total_protein: float = 0
    total_carbs: float = 0
    total_fat: float = 0
    total_fiber: float = 0
    preparation_tip: str = ""

    def compute_totals(self):
        self.total_calories = round(sum(f.calories for f in self.foods), 1)
        self.total_protein  = round(sum(f.protein for f in self.foods), 1)
        self.total_carbs    = round(sum(f.carbs for f in self.foods), 1)
        self.total_fat      = round(sum(f.fat for f in self.foods), 1)
        self.total_fiber    = round(sum(f.fiber for f in self.foods), 1)


@dataclass
class DayPlan:
    diet_style: str
    meals: list[PlannedMeal] = field(default_factory=list)
    total_calories: float = 0
    total_protein: float = 0
    total_carbs: float = 0
    total_fat: float = 0
    total_fiber: float = 0
    notes: list[str] = field(default_factory=list)

    def compute_totals(self):
        self.total_calories = round(sum(m.total_calories for m in self.meals), 1)
        self.total_protein  = round(sum(m.total_protein for m in self.meals), 1)
        self.total_carbs    = round(sum(m.total_carbs for m in self.meals), 1)
        self.total_fat      = round(sum(m.total_fat for m in self.meals), 1)
        self.total_fiber    = round(sum(m.total_fiber for m in self.meals), 1)


PREP_TIPS = {
    "desayuno": {
        "huevo entero":        "Revuelve los huevos a fuego bajo con unas gotas de aceite de oliva.",
        "avena cocida":        "Cocina con leche o agua, añade fruta encima.",
        "pan integral":        "Tuesta ligeramente y combina con aguacate o huevo.",
        "default":             "Prepara todo con anticipación para ahorrar tiempo.",
    },
    "almuerzo": {
        "pollo pechuga cocida": "Cocina a la plancha con limón, ajo y hierbas.",
        "carne de res bistec":  "Sella 3-4 min por lado a fuego alto.",
        "atun en lata":         "Mezcla con limón, cebolla y tomate.",
        "default":              "Usa métodos de cocción saludables: plancha, vapor u horno.",
    },
    "cena": {
        "salmon cocido":       "Al horno a 180°C por 15-18 min con limón y eneldo.",
        "huevo entero":        "Huevos pochados o a la plancha son ideales para la cena.",
        "default":             "Cena ligera: prioriza vegetales y proteína magra.",
    },
}


class MealPlanner:
    def __init__(self, foods_db: list[dict]):
        self.foods_db = foods_db
        self._build_role_index()

    def _build_role_index(self):
        """Mapea cada alimento de la DB a su(s) rol(es)."""
        self.food_by_role: dict[str, list[dict]] = {role: [] for role in FOOD_ROLES}
        for food in self.foods_db:
            for role, names in FOOD_ROLES.items():
                if food["name"] in names:
                    self.food_by_role[role].append(food)
                    break

    def _filter_by_available(self, candidates: list[dict], available: list[str]) -> list[dict]:
        """Filtra alimentos al subconjunto disponible. Si no hay match, devuelve todos."""
        if not available:
            return candidates
        filtered = [f for f in candidates if any(
            alias in available for alias in f.get("aliases", []) + [f["name"]]
        )]
        return filtered if filtered else candidates

    def _filter_by_diet(self, candidates: list[dict], diet_config: dict) -> list[dict]:
        """Penaliza/elimina alimentos no compatibles con el estilo de dieta."""
        avoid = diet_config.get("avoid", [])
        if not avoid:
            return candidates
        filtered = [
            f for f in candidates
            if not any(av.lower() in f["name"].lower() for av in avoid)
        ]
        return filtered if filtered else candidates

    def _score_food_for_diet(self, food: dict, diet_config: dict) -> float:
        """Puntaje 0-1 de qué tan bien encaja un alimento en el estilo de dieta."""
        preferred = diet_config.get("preferred", [])
        if not preferred:
            return 0.5
        for pref in preferred:
            if pref.lower() in food["name"].lower():
                return 1.0
            if any(pref.lower() in alias.lower() for alias in food.get("aliases", [])):
                return 0.9
        return 0.3

    def _pick_best_food(self, role: str, available: list[str], diet_config: dict,
                        used_ids: set) -> dict | None:
        candidates = self.food_by_role.get(role, [])
        candidates = [f for f in candidates if f["id"] not in used_ids]
        candidates = self._filter_by_available(candidates, available)
        candidates = self._filter_by_diet(candidates, diet_config)
        if not candidates:
            return None
        candidates.sort(key=lambda f: self._score_food_for_diet(f, diet_config), reverse=True)
        return candidates[0]

    def _build_planned_food(self, food: dict, role: str, target_calories: float,
                            role_weight: float) -> PlannedFood:
        """Calcula la cantidad en gramos para alcanzar las calorías objetivo del rol."""
        role_kcal = target_calories * role_weight
        cal_per_100g = food["calories"]
        if cal_per_100g == 0:
            qty = food.get("typical_portion", 100)
        else:
            qty = (role_kcal / cal_per_100g) * 100
        # Clamp para porciones realistas
        min_qty = food.get("typical_portion", 80) * 0.5
        max_qty = food.get("typical_portion", 150) * 2.5
        qty = max(min_qty, min(qty, max_qty))
        qty = round(qty / 5) * 5  # redondear a múltiplos de 5g

        macros = calculate_macros(food, qty)
        return PlannedFood(
            food=food, quantity_g=qty, role=role, **macros
        )

    def _get_prep_tip(self, meal_type: str, foods: list[PlannedFood]) -> str:
        tips = PREP_TIPS.get(meal_type, {})
        for pf in foods:
            if pf.food["name"] in tips:
                return tips[pf.food["name"]]
        return tips.get("default", "")

    def _build_meal(self, meal_type: str, template: dict, target_kcal: float,
                    available: list[str], diet_config: dict, used_ids: set) -> PlannedMeal:
        roles = template["roles"]
        # Distribución de calorías entre roles
        role_weights = {
            "base":     0.35,
            "proteina": 0.35,
            "vegetal":  0.10,
            "grasa":    0.12,
            "fruta":    0.10,
            "extra":    0.15,
        }
        # Normalizar pesos según los roles presentes
        total_w = sum(role_weights.get(r, 0.1) for r in roles)
        norm_weights = {r: role_weights.get(r, 0.1) / total_w for r in roles}

        planned_foods = []
        for role in roles:
            food = self._pick_best_food(role, available, diet_config, used_ids)
            if food is None:
                continue
            used_ids.add(food["id"])
            pf = self._build_planned_food(food, role, target_kcal, norm_weights[role])
            planned_foods.append(pf)

        meal = PlannedMeal(
            meal_type=meal_type,
            label=template["label"],
            foods=planned_foods,
            preparation_tip=self._get_prep_tip(meal_type, planned_foods),
        )
        meal.compute_totals()
        return meal

    def generate_day_plan(
        self,
        daily_kcal: float,
        available_ingredients: list[str],
        diet_style: str,
        diet_config: dict,
        include_snack: bool = False,
    ) -> DayPlan:
        """
        Genera un plan completo para el día.
        """
        used_ids: set[int] = set()
        meals = []
        meal_types = ["desayuno", "almuerzo", "cena"]
        if include_snack:
            meal_types.append("merienda")

        for meal_type in meal_types:
            split = MEAL_CALORIE_SPLIT.get(meal_type, 0.25)
            target_kcal = daily_kcal * split
            templates = MEAL_TEMPLATES.get(meal_type, MEAL_TEMPLATES["almuerzo"])

            # Elige la plantilla más compatible con la dieta
            best_template = templates[0]
            for t in templates:
                if any(r in t["roles"] for r in ["grasa", "extra"]):
                    macro_bias = diet_config.get("macro_bias", {})
                    if macro_bias.get("fat_healthy") or macro_bias.get("fiber_high"):
                        best_template = t
                        break

            meal = self._build_meal(
                meal_type, best_template, target_kcal,
                available_ingredients, diet_config, used_ids,
            )
            meals.append(meal)

        plan = DayPlan(diet_style=diet_style, meals=meals)
        plan.compute_totals()

        # Notas contextuales
        if plan.total_protein < daily_kcal * 0.20 / 4:
            plan.notes.append("La proteína es algo baja con estos ingredientes. Considera añadir huevos o legumbres.")
        if plan.total_fiber < 20:
            plan.notes.append("Agrega más verduras o frutas para mejorar la fibra.")
        if abs(plan.total_calories - daily_kcal) > daily_kcal * 0.15:
            diff = daily_kcal - plan.total_calories
            plan.notes.append(
                f"El plan quedó {'{:.0f}'.format(abs(diff))} kcal {'por debajo' if diff > 0 else 'por encima'} "
                f"de tu objetivo ({daily_kcal:.0f} kcal). Ajusta las porciones según tu apetito."
            )

        return plan
