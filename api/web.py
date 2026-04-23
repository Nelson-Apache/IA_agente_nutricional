"""
Rutas web: login, registro y chat con UI.
"""
from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from typing import Optional
import jinja2

from models.database import get_db, SessionLocal
from models.schemas import UserCreate
from services.user_service import create_user, get_user
from agent.conversational_agent import ConversationalAgent

web = APIRouter()

# Fix: Jinja2 3.1.6 + Python 3.14 — el LRUCache falla porque incluye un dict
# en la clave del caché (unhashable). Solución: crear el env con cache_size=0.
_jinja_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader("templates"),
    autoescape=True,
    cache_size=0,        # deshabilita el caché problemático
)
templates = Jinja2Templates(env=_jinja_env)
conv_agent = ConversationalAgent()


def get_session_user(request: Request):
    return request.session.get("user_id"), request.session.get("user_name")


# ── Inicio ────────────────────────────────────────────────────────────────────

@web.get("/", response_class=HTMLResponse)
def index(request: Request):
    user_id, _ = get_session_user(request)
    if user_id:
        return RedirectResponse("/chat", status_code=302)
    return RedirectResponse("/login", status_code=302)


# ── Login / Registro ─────────────────────────────────────────────────────────

@web.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: str = ""):
    user_id, _ = get_session_user(request)
    if user_id:
        return RedirectResponse("/chat", status_code=302)
    # Starlette 1.0+: TemplateResponse(request, name, context)
    return templates.TemplateResponse(request, "login.html", {"error": error})


@web.post("/login", response_class=HTMLResponse)
def login_post(
    request: Request,
    action: str = Form(...),
    name: str = Form(...),
    age: Optional[int] = Form(None),
    weight_kg: Optional[float] = Form(None),
    height_cm: Optional[float] = Form(None),
    sex: str = Form("male"),
    goal: str = Form("mantener"),
    activity_level: str = Form("moderado"),
    db: Session = Depends(get_db),
):
    name = name.strip()
    if not name:
        return templates.TemplateResponse(request, "login.html", {
            "error": "El nombre no puede estar vacío."
        })

    if action == "login":
        from sqlalchemy import func
        from models.database import User
        user = db.query(User).filter(func.lower(User.name) == name.lower()).first()
        if not user:
            return templates.TemplateResponse(request, "login.html", {
                "error": f'No encontré a "{name}". ¿Quieres registrarte?',
                "prefill_name": name,
                "show_register": True,
            })
        request.session["user_id"] = user.id
        request.session["user_name"] = user.name
        return RedirectResponse("/chat", status_code=302)

    elif action == "register":
        if not all([age, weight_kg, height_cm]):
            return templates.TemplateResponse(request, "login.html", {
                "error": "Completa todos los campos para registrarte.",
                "show_register": True,
                "prefill_name": name,
            })
        try:
            user_data = UserCreate(
                name=name, age=age, weight_kg=weight_kg,
                height_cm=height_cm, goal=goal, activity_level=activity_level,
            )
            user = create_user(db, user_data, sex=sex)
            request.session["user_id"] = user.id
            request.session["user_name"] = user.name
            return RedirectResponse("/chat", status_code=302)
        except Exception as e:
            return templates.TemplateResponse(request, "login.html", {
                "error": f"Error al crear usuario: {e}",
                "show_register": True,
                "prefill_name": name,
            })

    return RedirectResponse("/login", status_code=302)


@web.get("/logout")
def logout(request: Request):
    user_id, _ = get_session_user(request)
    if user_id:
        conv_agent.clear_history(user_id)
    request.session.clear()
    return RedirectResponse("/login", status_code=302)


# ── Chat ──────────────────────────────────────────────────────────────────────

@web.get("/chat", response_class=HTMLResponse)
def chat_page(request: Request, db: Session = Depends(get_db)):
    user_id, user_name = get_session_user(request)
    if not user_id:
        return RedirectResponse("/login", status_code=302)

    user = get_user(db, user_id)
    if not user:
        request.session.clear()
        return RedirectResponse("/login", status_code=302)

    return templates.TemplateResponse(request, "chat.html", {
        "user": user,
        "llm_available": conv_agent.is_llm_available(),
        "llm_backend": conv_agent.get_backend_info(),
    })


# ── API del chat (llamada desde JS) ──────────────────────────────────────────

@web.post("/chat/send")
async def chat_send(request: Request):
    user_id, _ = get_session_user(request)
    if not user_id:
        return {"error": "No autorizado", "reply": ""}

    body = await request.json()
    message = body.get("message", "").strip()
    if not message:
        return {"reply": "Escribe algo primero."}

    db = SessionLocal()
    try:
        if conv_agent.is_llm_available():
            reply = conv_agent.chat(db, user_id, message)
        else:
            from agent.diet_agent import DietAgent
            agent = DietAgent()
            result = agent.chat(db, user_id, message)
            intent = result.get("intent", "unknown")
            if intent == "log_meal":
                d = result["data"]
                reply = (
                    f"Registré tu {d['meal_type']}: {d['total_calories']:.0f} kcal | "
                    f"Prot: {d['total_protein']:.1f}g | Carbs: {d['total_carbs']:.1f}g\n\n"
                    + d.get("feedback", "")
                )
            else:
                reply = result.get("message", str(result))
        return {"reply": reply}
    except Exception as e:
        return {"reply": f"Error: {str(e)}"}
    finally:
        db.close()


@web.get("/chat/summary")
def chat_summary(request: Request, db: Session = Depends(get_db)):
    user_id, _ = get_session_user(request)
    if not user_id:
        return {"error": "No autorizado"}

    user = get_user(db, user_id)
    if not user:
        return {"error": "Usuario no encontrado"}

    from services.user_service import get_today_logs
    from services.nutrition_service import compute_daily_progress

    today_logs = get_today_logs(db, user_id)
    targets = {
        "daily_calories": user.daily_calories,
        "protein_g": user.protein_g,
        "carbs_g": user.carbs_g,
        "fat_g": user.fat_g,
    }
    progress = compute_daily_progress(today_logs, targets)

    return {
        "calories_consumed": round(progress["consumed"]["calories"]),
        "calories_goal": round(user.daily_calories),
        "pct_calories": round(progress["pct_calories"]),
        "protein_consumed": round(progress["consumed"]["protein"], 1),
        "protein_goal": round(user.protein_g, 1),
        "pct_protein": round(progress["pct_protein"]),
        "meals_today": len(today_logs),
        "remaining": round(progress["remaining"]),
    }
