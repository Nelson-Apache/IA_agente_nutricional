"""Servicio de cálculo nutricional y carga de base de datos de alimentos."""
import json
from pathlib import Path
from typing import Optional


DATA_PATH = Path(__file__).parent.parent / "data" / "foods_latam.json"


def load_foods_db() -> list[dict]:
    with open(DATA_PATH, encoding="utf-8") as f:
        data = json.load(f)
    return data["foods"]


def calculate_macros(food: dict, quantity_g: float) -> dict:
    """Calcula macros para `quantity_g` gramos de `food`."""
    factor = quantity_g / 100.0
    return {
        "calories": round(food["calories"] * factor, 1),
        "protein":  round(food["protein"] * factor, 1),
        "carbs":    round(food["carbs"] * factor, 1),
        "fat":      round(food["fat"] * factor, 1),
        "fiber":    round(food["fiber"] * factor, 1),
    }


def calculate_bmr(weight_kg: float, height_cm: float, age: int, sex: str = "male") -> float:
    """Mifflin-St Jeor (más precisa que Harris-Benedict)."""
    if sex == "female":
        return (10 * weight_kg) + (6.25 * height_cm) - (5 * age) - 161
    return (10 * weight_kg) + (6.25 * height_cm) - (5 * age) + 5


ACTIVITY_FACTORS = {
    "sedentario":   1.2,
    "ligero":       1.375,
    "moderado":     1.55,
    "activo":       1.725,
    "muy_activo":   1.9,
}

GOAL_ADJUSTMENTS = {
    "perder":    -500,  # déficit calórico
    "mantener":  0,
    "ganar":     +300,  # superávit moderado
}


def calculate_daily_targets(
    weight_kg: float,
    height_cm: float,
    age: int,
    goal: str,
    activity_level: str,
    sex: str = "male",
) -> dict:
    """Calcula objetivos diarios de calorías y macros."""
    bmr = calculate_bmr(weight_kg, height_cm, age, sex)
    tdee = bmr * ACTIVITY_FACTORS.get(activity_level, 1.55)
    target_kcal = tdee + GOAL_ADJUSTMENTS.get(goal, 0)
    target_kcal = max(1200, target_kcal)  # mínimo de seguridad

    # Distribución de macros por objetivo
    if goal == "perder":
        protein_pct, fat_pct, carbs_pct = 0.35, 0.30, 0.35
    elif goal == "ganar":
        protein_pct, fat_pct, carbs_pct = 0.30, 0.25, 0.45
    else:
        protein_pct, fat_pct, carbs_pct = 0.25, 0.30, 0.45

    return {
        "daily_calories": round(target_kcal, 0),
        "protein_g":      round((target_kcal * protein_pct) / 4, 1),  # 4 kcal/g
        "carbs_g":        round((target_kcal * carbs_pct) / 4, 1),
        "fat_g":          round((target_kcal * fat_pct) / 9, 1),       # 9 kcal/g
        "fiber_g":        25.0,
    }


def sum_meal_totals(items: list[dict]) -> dict:
    """Suma los macros de todos los items de una comida."""
    totals = {"calories": 0.0, "protein": 0.0, "carbs": 0.0, "fat": 0.0, "fiber": 0.0}
    for item in items:
        macros = calculate_macros(item["food"], item["quantity_g"])
        for key in totals:
            totals[key] += macros[key]
    return {k: round(v, 1) for k, v in totals.items()}


def compute_daily_progress(logs: list, targets: dict) -> dict:
    """Calcula el progreso del día vs objetivos."""
    totals = {"calories": 0.0, "protein": 0.0, "carbs": 0.0, "fat": 0.0, "fiber": 0.0}
    for log in logs:
        totals["calories"] += log.total_calories or 0
        totals["protein"]  += log.total_protein or 0
        totals["carbs"]    += log.total_carbs or 0
        totals["fat"]      += log.total_fat or 0
        totals["fiber"]    += log.total_fiber or 0

    cal_goal = targets["daily_calories"]
    return {
        "consumed":   {k: round(v, 1) for k, v in totals.items()},
        "remaining":  round(max(0, cal_goal - totals["calories"]), 1),
        "pct_calories": round((totals["calories"] / cal_goal * 100) if cal_goal else 0, 1),
        "pct_protein":  round((totals["protein"] / targets["protein_g"] * 100) if targets["protein_g"] else 0, 1),
        "pct_carbs":    round((totals["carbs"] / targets["carbs_g"] * 100) if targets["carbs_g"] else 0, 1),
        "pct_fat":      round((totals["fat"] / targets["fat_g"] * 100) if targets["fat_g"] else 0, 1),
    }
