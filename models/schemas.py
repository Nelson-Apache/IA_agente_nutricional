from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime


class UserCreate(BaseModel):
    name: str
    age: int = Field(ge=10, le=100)
    weight_kg: float = Field(ge=30, le=300)
    height_cm: float = Field(ge=100, le=250)
    goal: str = Field(default="mantener", pattern="^(perder|ganar|mantener)$")
    activity_level: str = Field(default="moderado", pattern="^(sedentario|ligero|moderado|activo|muy_activo)$")


class UserResponse(BaseModel):
    id: int
    name: str
    age: int
    weight_kg: float
    height_cm: float
    goal: str
    activity_level: str
    daily_calories: float
    protein_g: float
    carbs_g: float
    fat_g: float

    model_config = {"from_attributes": True}


class FoodItem(BaseModel):
    name: str
    matched_food: str
    confidence: float
    quantity_g: float
    calories: float
    protein: float
    carbs: float
    fat: float
    fiber: float


class MealAnalysis(BaseModel):
    raw_input: str
    meal_type: str
    items: List[FoodItem]
    total_calories: float
    total_protein: float
    total_carbs: float
    total_fat: float
    total_fiber: float
    feedback: str
    recommendations: List[str]
    daily_progress: Optional[dict] = None


class MealLogCreate(BaseModel):
    user_id: int
    raw_input: str
    meal_type: str = "comida"


class DailySummary(BaseModel):
    date: str
    user_id: int
    total_calories: float
    total_protein: float
    total_carbs: float
    total_fat: float
    total_fiber: float
    calorie_goal: float
    calorie_pct: float
    protein_pct: float
    carbs_pct: float
    fat_pct: float
    status: str
    recommendations: List[str]
