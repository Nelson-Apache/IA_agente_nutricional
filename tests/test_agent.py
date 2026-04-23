"""Tests básicos sin dependencias externas. Ejecuta con: pytest tests/"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from services.nlp_processor import NLPProcessor
from services.nutrition_service import load_foods_db, calculate_macros, calculate_daily_targets, sum_meal_totals


@pytest.fixture
def foods_db():
    return load_foods_db()


@pytest.fixture
def nlp(foods_db):
    return NLPProcessor(foods_db)


class TestNLPProcessor:
    def test_detect_desayuno(self, nlp):
        _, meal_type = nlp.parse_meal("desayuné avena con leche")
        assert meal_type == "desayuno"

    def test_detect_almuerzo(self, nlp):
        _, meal_type = nlp.parse_meal("almorcé arroz con pollo")
        assert meal_type == "almuerzo"

    def test_extract_arroz(self, nlp):
        items, _ = nlp.parse_meal("comí arroz")
        assert any("arroz" in i["food"]["name"] for i in items)

    def test_extract_multiple_foods(self, nlp):
        items, _ = nlp.parse_meal("arroz, pollo y ensalada de tomate")
        assert len(items) >= 2

    def test_quantity_extraction(self, nlp):
        items, _ = nlp.parse_meal("200g de arroz")
        assert any(i["quantity_g"] == 200.0 for i in items)

    def test_latam_food_platano(self, nlp):
        items, _ = nlp.parse_meal("comí plátano maduro con arroz")
        names = [i["food"]["name"] for i in items]
        assert any("platano" in n or "plátano" in n for n in names)

    def test_fuzzy_typo(self, nlp):
        items, _ = nlp.parse_meal("comí aros y poyo")  # typos
        # Al menos uno debe matchear
        assert len(items) >= 1


class TestNutritionService:
    def test_calculate_macros_arroz(self, foods_db):
        arroz = next(f for f in foods_db if "arroz blanco" in f["name"])
        macros = calculate_macros(arroz, 200)
        assert macros["calories"] == pytest.approx(260, abs=5)
        assert macros["protein"] > 0

    def test_daily_targets_perder(self):
        targets = calculate_daily_targets(80, 175, 30, "perder", "moderado")
        assert targets["daily_calories"] < 2500
        assert targets["protein_g"] > 100

    def test_daily_targets_ganar(self):
        targets = calculate_daily_targets(60, 170, 25, "ganar", "activo")
        assert targets["daily_calories"] > 2500

    def test_sum_meal_totals(self, foods_db):
        items = [
            {"food": foods_db[0], "quantity_g": 180},  # arroz
            {"food": foods_db[5], "quantity_g": 150},  # pollo
        ]
        totals = sum_meal_totals(items)
        assert totals["calories"] > 300
        assert totals["protein"] > 30


class TestDecisionEngine:
    def test_high_calorie_meal(self):
        from agent.decision_engine import DecisionEngine
        engine = DecisionEngine()
        totals = {"calories": 1200, "protein": 30, "carbs": 100, "fat": 50, "fiber": 5}
        feedback, recs = engine.evaluate_meal(totals, "desayuno")
        assert "límite" in feedback.lower() or "sobre" in feedback.lower()
        assert len(recs) > 0

    def test_low_protein_recommendation(self):
        from agent.decision_engine import DecisionEngine
        engine = DecisionEngine()
        totals = {"calories": 400, "protein": 5, "carbs": 80, "fat": 8, "fiber": 1}
        _, recs = engine.evaluate_meal(totals, "almuerzo")
        assert any("proteína" in r.lower() for r in recs)
