"""
Agente principal de dietas.
Orquesta NLP → nutrición → decisiones → respuesta.
Soporta dos modos: loggear comidas y planificar desde ingredientes.
"""
import json
from sqlalchemy.orm import Session

from services.nlp_processor import NLPProcessor
from services.nutrition_service import load_foods_db, calculate_macros, sum_meal_totals, compute_daily_progress
from services.user_service import get_user, get_today_logs, save_meal_log
from services.conversation import parse_context, Intent, ConversationContext
from services.meal_planner import MealPlanner, DayPlan
from agent.decision_engine import DecisionEngine
from models.schemas import FoodItem, MealAnalysis


class DietAgent:
    def __init__(self):
        self.foods_db = load_foods_db()
        self.nlp = NLPProcessor(self.foods_db)
        self.engine = DecisionEngine()
        self.planner = MealPlanner(self.foods_db)
        # Índice plano de todos los aliases para detección de ingredientes
        self._all_aliases = [
            alias for food in self.foods_db for alias in food.get("aliases", []) + [food["name"]]
        ]

    # ── Punto de entrada conversacional ─────────────────────────────────────

    def chat(self, db: Session, user_id: int, text: str) -> dict:
        """
        Responde a cualquier mensaje del usuario.
        Detecta intención automáticamente y enruta al handler correcto.
        """
        ctx = parse_context(text, self._all_aliases)

        if ctx.intent == Intent.PLAN_MEALS:
            return self._handle_plan(db, user_id, ctx)
        elif ctx.intent == Intent.LOG_MEAL:
            analysis = self.analyze_meal(db, user_id, text)
            return {"intent": "log_meal", "data": analysis.model_dump()}
        elif ctx.intent == Intent.DAILY_SUMMARY:
            return {"intent": "daily_summary", "data": self.get_daily_summary(db, user_id)}
        elif ctx.intent == Intent.SUGGESTION:
            return {"intent": "suggestion", "data": self._handle_suggestion(db, user_id)}
        else:
            return {
                "intent": "unknown",
                "message": (
                    "No entendí bien. Puedes decirme:\n"
                    "• Qué comiste: 'almorcé arroz con pollo'\n"
                    "• Planificar desde tu nevera: 'en mi nevera tengo pollo, arroz y aguacate. "
                    "Arma una dieta mediterránea'\n"
                    "• Ver tu progreso: '¿cómo voy hoy?'"
                )
            }

    # ── Handler: planificación de comidas ───────────────────────────────────

    def _handle_plan(self, db: Session, user_id: int, ctx: ConversationContext) -> dict:
        user = get_user(db, user_id)
        if not user:
            raise ValueError(f"Usuario {user_id} no encontrado.")

        plan = self.planner.generate_day_plan(
            daily_kcal=user.daily_calories,
            available_ingredients=ctx.available_ingredients,
            diet_style=ctx.diet_style,
            diet_config=ctx.diet_config,
        )

        return {
            "intent": "plan_meals",
            "diet_style": ctx.diet_style,
            "available_detected": ctx.available_ingredients,
            "plan": self._serialize_plan(plan),
            "user_goal": user.goal,
            "user_daily_kcal": user.daily_calories,
        }

    def _serialize_plan(self, plan: DayPlan) -> dict:
        return {
            "diet_style": plan.diet_style,
            "total_calories": plan.total_calories,
            "total_protein": plan.total_protein,
            "total_carbs": plan.total_carbs,
            "total_fat": plan.total_fat,
            "total_fiber": plan.total_fiber,
            "meals": [
                {
                    "meal_type": m.meal_type,
                    "label": m.label,
                    "total_calories": m.total_calories,
                    "total_protein": m.total_protein,
                    "total_carbs": m.total_carbs,
                    "total_fat": m.total_fat,
                    "total_fiber": m.total_fiber,
                    "preparation_tip": m.preparation_tip,
                    "foods": [
                        {
                            "name": pf.food["name"],
                            "quantity_g": pf.quantity_g,
                            "role": pf.role,
                            "calories": pf.calories,
                            "protein": pf.protein,
                            "carbs": pf.carbs,
                            "fat": pf.fat,
                        }
                        for pf in m.foods
                    ],
                }
                for m in plan.meals
            ],
            "notes": plan.notes,
        }

    # ── Handler: sugerencia de qué comer ────────────────────────────────────

    def _handle_suggestion(self, db: Session, user_id: int) -> dict:
        user = get_user(db, user_id)
        if not user:
            raise ValueError(f"Usuario {user_id} no encontrado.")
        today_logs = get_today_logs(db, user_id)
        targets = {
            "daily_calories": user.daily_calories,
            "protein_g": user.protein_g,
            "carbs_g": user.carbs_g,
            "fat_g": user.fat_g,
        }
        progress = compute_daily_progress(today_logs, targets)
        suggestion = self.engine.generate_meal_suggestion(user, progress, "próxima comida")
        return {
            "suggestion": suggestion,
            "remaining_kcal": progress["remaining"],
            "pct_calories": progress["pct_calories"],
        }

    # ── Loggeo de comida ─────────────────────────────────────────────────────

    def analyze_meal(self, db: Session, user_id: int, raw_input: str) -> MealAnalysis:
        user = get_user(db, user_id)
        if not user:
            raise ValueError(f"Usuario {user_id} no encontrado.")

        parsed_items, meal_type = self.nlp.parse_meal(raw_input)

        food_items: list[FoodItem] = []
        for item in parsed_items:
            food = item["food"]
            qty = item["quantity_g"]
            macros = calculate_macros(food, qty)
            food_items.append(FoodItem(
                name=item["raw"],
                matched_food=food["name"],
                confidence=round(item["confidence"], 1),
                quantity_g=qty,
                **macros,
            ))

        totals = sum_meal_totals(parsed_items) if parsed_items else {
            "calories": 0.0, "protein": 0.0, "carbs": 0.0, "fat": 0.0, "fiber": 0.0
        }

        feedback, meal_recs = self.engine.evaluate_meal(totals, meal_type)

        today_logs = get_today_logs(db, user_id)
        targets = {
            "daily_calories": user.daily_calories,
            "protein_g": user.protein_g,
            "carbs_g": user.carbs_g,
            "fat_g": user.fat_g,
        }
        progress = compute_daily_progress(today_logs, targets)
        progress["consumed"]["calories"] += totals["calories"]
        progress["consumed"]["protein"]  += totals["protein"]
        progress["pct_calories"] = round(
            progress["consumed"]["calories"] / user.daily_calories * 100, 1
        ) if user.daily_calories else 0
        progress["pct_protein"] = round(
            progress["consumed"]["protein"] / user.protein_g * 100, 1
        ) if user.protein_g else 0
        progress["remaining"] = max(0, user.daily_calories - progress["consumed"]["calories"])

        daily_status, daily_recs = self.engine.evaluate_daily_progress(progress, user)
        recommendations = meal_recs + daily_recs

        if progress["pct_calories"] < 70:
            suggestions = self.engine.generate_meal_suggestion(user, progress, "próxima comida")
            recommendations.append(suggestions)

        items_json = json.dumps([i.model_dump() for i in food_items], ensure_ascii=False)
        full_feedback = f"{feedback} | Día: {daily_status}"
        save_meal_log(db, user_id, raw_input, meal_type, totals, items_json, full_feedback)

        return MealAnalysis(
            raw_input=raw_input,
            meal_type=meal_type,
            items=food_items,
            total_calories=totals["calories"],
            total_protein=totals["protein"],
            total_carbs=totals["carbs"],
            total_fat=totals["fat"],
            total_fiber=totals["fiber"],
            feedback=full_feedback,
            recommendations=recommendations,
            daily_progress=progress,
        )

    # ── Resumen del día ──────────────────────────────────────────────────────

    def get_daily_summary(self, db: Session, user_id: int) -> dict:
        user = get_user(db, user_id)
        if not user:
            raise ValueError(f"Usuario {user_id} no encontrado.")

        today_logs = get_today_logs(db, user_id)
        targets = {
            "daily_calories": user.daily_calories,
            "protein_g": user.protein_g,
            "carbs_g": user.carbs_g,
            "fat_g": user.fat_g,
        }
        progress = compute_daily_progress(today_logs, targets)
        status, recs = self.engine.evaluate_daily_progress(progress, user)

        return {
            "user": user.name,
            "goal": user.goal,
            "consumed": progress["consumed"],
            "targets": targets,
            "pct_calories": progress["pct_calories"],
            "pct_protein":  progress["pct_protein"],
            "remaining_kcal": progress["remaining"],
            "status": status,
            "recommendations": recs,
            "meals_logged": len(today_logs),
        }
