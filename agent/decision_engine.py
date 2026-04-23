"""
Motor de decisiones nutricionales.
Evalúa la ingesta y genera feedback + recomendaciones personalizadas.
"""
from models.database import User


THRESHOLDS = {
    "calorie_low":    0.60,   # < 60% del objetivo = muy bajo
    "calorie_high":   1.20,   # > 120% = exceso
    "protein_low":    0.70,
    "protein_high":   1.50,
    "carbs_low":      0.50,
    "carbs_high":     1.40,
    "fat_low":        0.50,
    "fat_high":       1.50,
    "fiber_low":      0.60,
}

CALORIE_MEAL_LIMITS = {
    "desayuno":  600,
    "almuerzo":  900,
    "cena":      700,
    "merienda":  300,
    "comida":    800,
}


class DecisionEngine:
    def evaluate_meal(self, totals: dict, meal_type: str) -> tuple[str, list[str]]:
        """Evalúa una sola comida y genera feedback inmediato."""
        feedback_parts = []
        recommendations = []

        cal = totals["calories"]
        limit = CALORIE_MEAL_LIMITS.get(meal_type, 800)

        if cal == 0:
            return "No pude calcular las calorías de esta comida.", []

        if cal > limit:
            excess = cal - limit
            feedback_parts.append(
                f"Esta {meal_type} tiene {cal:.0f} kcal, {excess:.0f} kcal sobre el límite sugerido ({limit} kcal)."
            )
            recommendations.append("Considera reducir el tamaño de la porción o elegir alternativas más ligeras.")
        else:
            feedback_parts.append(f"Esta {meal_type} tiene {cal:.0f} kcal. Dentro del rango.")

        if totals["protein"] < 10:
            feedback_parts.append("Baja en proteína.")
            recommendations.append("Añade una fuente de proteína: pollo, huevo, legumbres o queso.")

        if totals["fiber"] < 3:
            recommendations.append("Poca fibra. Agrega verduras, legumbres o frutas.")

        if totals["fat"] > 30:
            feedback_parts.append("Alta en grasas.")
            recommendations.append("Modera el aceite, queso o frituras en la próxima comida.")

        feedback = " ".join(feedback_parts) if feedback_parts else "Comida registrada correctamente."
        return feedback, recommendations

    def evaluate_daily_progress(self, progress: dict, user: User) -> tuple[str, list[str]]:
        """Evalúa el progreso del día completo vs los objetivos del usuario."""
        consumed = progress["consumed"]
        cal_pct = progress["pct_calories"] / 100
        protein_pct = progress["pct_protein"] / 100
        carbs_pct = progress["pct_carbs"] / 100
        fat_pct = progress["pct_fat"] / 100

        issues = []
        recommendations = []

        # Calorías
        if cal_pct < THRESHOLDS["calorie_low"]:
            remaining = progress["remaining"]
            issues.append(f"Solo llevas el {progress['pct_calories']}% de tus calorías diarias.")
            recommendations.append(
                f"Te faltan aprox. {remaining:.0f} kcal. Considera una merienda o una cena completa."
            )
        elif cal_pct > THRESHOLDS["calorie_high"]:
            excess = consumed["calories"] - user.daily_calories
            issues.append(f"Superaste tu objetivo calórico en {excess:.0f} kcal ({progress['pct_calories']}%).")
            recommendations.append("Mañana compensa con una alimentación más ligera y ejercicio.")

        # Proteína
        if protein_pct < THRESHOLDS["protein_low"]:
            issues.append(f"Proteína baja: {progress['pct_protein']}% del objetivo.")
            recommendations.append(
                f"Necesitas {round(user.protein_g - consumed['protein'], 1)}g más de proteína hoy. "
                "Prueba con pollo, atún, huevos o legumbres."
            )

        # Fibra
        if consumed.get("fiber", 0) < 15:
            recommendations.append("Fibra insuficiente hoy. Agrega frutas, verduras o legumbres.")

        if not issues:
            status = "En camino. Sigue así."
        else:
            status = " | ".join(issues)

        return status, recommendations

    def generate_meal_suggestion(self, user: User, progress: dict, meal_type: str) -> str:
        """Sugiere qué comer basándose en lo que falta."""
        remaining_cal = progress["remaining"]
        consumed = progress["consumed"]
        remaining_protein = max(0, user.protein_g - consumed["protein"])

        suggestions = []

        if remaining_cal < 200:
            suggestions.append("Llevas casi todas tus calorías. Agua o una fruta pequeña es suficiente.")
        elif remaining_protein > 30 and remaining_cal > 400:
            suggestions.append(
                f"Para {meal_type} te recomiendo: pechuga de pollo (150g) + ensalada + arroz integral (1 taza). "
                f"Aproximadamente 450 kcal y {round(remaining_protein * 0.8, 0):.0f}g de proteína."
            )
        elif remaining_cal > 600:
            suggestions.append(
                f"Para {meal_type} puedes incluir: arroz con pollo y vegetales o lentejas con verduras."
            )
        else:
            suggestions.append(
                f"Una merienda ligera: yogur natural + fruta, o 2 huevos revueltos."
            )

        return " ".join(suggestions)
