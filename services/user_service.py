from sqlalchemy.orm import Session
from models.database import User, MealLog
from models.schemas import UserCreate
from services.nutrition_service import calculate_daily_targets
from datetime import datetime, date


def create_user(db: Session, user_data: UserCreate, sex: str = "male") -> User:
    targets = calculate_daily_targets(
        weight_kg=user_data.weight_kg,
        height_cm=user_data.height_cm,
        age=user_data.age,
        goal=user_data.goal,
        activity_level=user_data.activity_level,
        sex=sex,
    )
    db_user = User(
        name=user_data.name,
        age=user_data.age,
        weight_kg=user_data.weight_kg,
        height_cm=user_data.height_cm,
        goal=user_data.goal,
        activity_level=user_data.activity_level,
        daily_calories=targets["daily_calories"],
        protein_g=targets["protein_g"],
        carbs_g=targets["carbs_g"],
        fat_g=targets["fat_g"],
    )
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    return db_user


def get_user(db: Session, user_id: int) -> User | None:
    return db.query(User).filter(User.id == user_id).first()


def get_today_logs(db: Session, user_id: int) -> list[MealLog]:
    today = date.today()
    return (
        db.query(MealLog)
        .filter(
            MealLog.user_id == user_id,
            MealLog.logged_at >= datetime.combine(today, datetime.min.time()),
        )
        .all()
    )


def save_meal_log(db: Session, user_id: int, raw_input: str, meal_type: str,
                  totals: dict, items_json: str, feedback: str) -> MealLog:
    log = MealLog(
        user_id=user_id,
        raw_input=raw_input,
        meal_type=meal_type,
        total_calories=totals["calories"],
        total_protein=totals["protein"],
        total_carbs=totals["carbs"],
        total_fat=totals["fat"],
        total_fiber=totals["fiber"],
        items_json=items_json,
        feedback=feedback,
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log
