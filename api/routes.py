from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from models.database import get_db
from models.schemas import UserCreate, UserResponse, MealLogCreate, MealAnalysis
from services.user_service import create_user, get_user
from agent.diet_agent import DietAgent
from agent.conversational_agent import ConversationalAgent

router = APIRouter()
agent = DietAgent()          # agente de reglas (fallback)
conv_agent = ConversationalAgent()  # agente con LLM


class ChatMessage(BaseModel):
    user_id: int
    message: str


# ── Usuarios ────────────────────────────────────────────────────────────────

@router.post("/users", response_model=UserResponse, status_code=201)
def register_user(user_data: UserCreate, sex: str = "male", db: Session = Depends(get_db)):
    """Registra un nuevo usuario y calcula sus objetivos nutricionales."""
    return create_user(db, user_data, sex)


@router.get("/users/{user_id}", response_model=UserResponse)
def get_user_info(user_id: int, db: Session = Depends(get_db)):
    user = get_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    return user


# ── Chat conversacional (entrada principal) ──────────────────────────────────

@router.post("/chat")
def chat(payload: ChatMessage, db: Session = Depends(get_db)):
    """
    Chat inteligente con LLM (Ollama/Groq).
    Mantiene historial de conversación por usuario.

    Ejemplos de message:
      'En mi nevera tengo pollo, arroz y aguacate. Arma una dieta mediterránea.'
      'Almorcé arroz con pollo y ensalada.'
      '¿Cuántas calorías tiene el aguacate?'
      '¿Cómo voy hoy?'
    """
    try:
        if conv_agent.is_llm_available():
            reply = conv_agent.chat(db, payload.user_id, payload.message)
            return {
                "reply": reply,
                "backend": conv_agent.get_backend_info(),
                "llm_active": True,
            }
        else:
            # Fallback a agente de reglas
            result = agent.chat(db, payload.user_id, payload.message)
            return {**result, "llm_active": False, "backend": "rule-based"}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.delete("/chat/{user_id}/history")
def clear_chat_history(user_id: int):
    """Reinicia el historial de conversación del usuario."""
    conv_agent.clear_history(user_id)
    return {"status": "ok", "message": "Historial borrado"}


@router.get("/llm/status")
def llm_status():
    """Verifica si el LLM está disponible y qué backend está activo."""
    return {
        "available": conv_agent.is_llm_available(),
        "backend": conv_agent.get_backend_info(),
    }


# ── Registro de comidas (endpoint directo) ────────────────────────────────────

@router.post("/meals/analyze", response_model=MealAnalysis)
def analyze_meal(payload: MealLogCreate, db: Session = Depends(get_db)):
    """Analiza y registra una comida directamente (sin detección de intención)."""
    try:
        return agent.analyze_meal(db, payload.user_id, payload.raw_input)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ── Resumen diario ───────────────────────────────────────────────────────────

@router.get("/users/{user_id}/summary")
def daily_summary(user_id: int, db: Session = Depends(get_db)):
    """Resumen del progreso nutricional del día actual."""
    try:
        return agent.get_daily_summary(db, user_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ── Health check ─────────────────────────────────────────────────────────────

@router.get("/health")
def health():
    return {"status": "ok", "version": "2.0.0"}
