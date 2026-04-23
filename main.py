"""
Agente Inteligente de Dietas — Punto de entrada.

CLI:  python main.py chat --user-id 1
API:  python main.py serve
"""
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))

import typer
import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from rich.console import Console
from rich.prompt import Prompt, IntPrompt, FloatPrompt
from rich.table import Table
from rich.panel import Panel
from rich import box
from rich.text import Text

from models.database import init_db, SessionLocal
from services.user_service import create_user, get_user
from models.schemas import UserCreate
from agent.diet_agent import DietAgent
from agent.conversational_agent import ConversationalAgent
from api.routes import router
from api.web import web

# ── FastAPI ──────────────────────────────────────────────────────────────────
app = FastAPI(
    title="Agente de Dietas Realistas",
    description="100% gratuito y open source.",
    version="2.0.0",
)

# Sesiones firmadas (para login)
SECRET = os.getenv("SECRET_KEY", "nutribot-secret-key-change-in-prod-2024")
app.add_middleware(SessionMiddleware, secret_key=SECRET)

# Archivos estáticos
app.mount("/static", StaticFiles(directory="static"), name="static")

# Rutas
app.include_router(web)               # web UI (login, chat)
app.include_router(router, prefix="/api/v1")  # API REST

# ── CLI ───────────────────────────────────────────────────────────────────────
cli = typer.Typer(help="Agente Inteligente de Dietas Realistas")
console = Console()
agent = DietAgent()
conv_agent = ConversationalAgent()


# ── Formatters ───────────────────────────────────────────────────────────────

def _print_plan(response: dict):
    plan = response["plan"]
    diet = response.get("diet_style", "balanceada").capitalize()
    goal_kcal = response.get("user_daily_kcal", 0)

    detected = response.get("available_detected", [])
    if detected:
        console.print(f"\n[dim]Ingredientes detectados: {', '.join(detected)}[/]")

    console.print(Panel(
        f"[bold]{diet}[/] — Objetivo: [yellow]{goal_kcal:.0f} kcal/día[/]\n"
        f"Plan total: [yellow]{plan['total_calories']:.0f} kcal[/]  |  "
        f"[green]Prot {plan['total_protein']:.0f}g[/]  |  "
        f"[blue]Carbs {plan['total_carbs']:.0f}g[/]  |  "
        f"[red]Grasas {plan['total_fat']:.0f}g[/]",
        title="[bold green]Plan de Dieta del Día[/]",
        border_style="green",
    ))

    ICONS = {"desayuno": "🌅", "almuerzo": "☀️", "cena": "🌙", "merienda": "🍎"}

    for meal in plan["meals"]:
        icon = ICONS.get(meal["meal_type"], "🍽️")
        console.print(f"\n{icon} [bold cyan]{meal['meal_type'].upper()}[/]  "
                      f"[yellow]{meal['total_calories']:.0f} kcal[/]  "
                      f"[green]P:{meal['total_protein']:.0f}g[/]  "
                      f"[blue]C:{meal['total_carbs']:.0f}g[/]  "
                      f"[red]G:{meal['total_fat']:.0f}g[/]")

        t = Table(box=box.SIMPLE, show_header=True, header_style="bold dim")
        t.add_column("Alimento",  style="white")
        t.add_column("Cantidad",  justify="right", style="cyan")
        t.add_column("Kcal",      justify="right", style="yellow")
        t.add_column("Prot",      justify="right", style="green")
        t.add_column("Carbs",     justify="right", style="blue")
        t.add_column("Grasas",    justify="right", style="red")

        for f in meal["foods"]:
            t.add_row(
                f["name"].capitalize(),
                f"{f['quantity_g']:.0f}g",
                f"{f['calories']:.0f}",
                f"{f['protein']:.1f}g",
                f"{f['carbs']:.1f}g",
                f"{f['fat']:.1f}g",
            )
        console.print(t)

        if meal.get("preparation_tip"):
            console.print(f"  [dim italic]💡 {meal['preparation_tip']}[/]")

    if plan.get("notes"):
        console.print("\n[bold magenta]Notas:[/]")
        for note in plan["notes"]:
            console.print(f"  • {note}")


def _print_meal_log(data: dict):
    console.print(Panel(
        f"[bold]{data['meal_type'].upper()}[/] — "
        f"[yellow]{data['total_calories']:.0f} kcal[/]  "
        f"[green]P:{data['total_protein']:.1f}g[/]  "
        f"[blue]C:{data['total_carbs']:.1f}g[/]  "
        f"[red]G:{data['total_fat']:.1f}g[/]",
        title="[bold]Comida Registrada[/]",
        border_style="cyan",
    ))

    if data.get("items"):
        t = Table(box=box.SIMPLE, show_header=False)
        t.add_column("", style="dim")
        t.add_column("Match", style="white")
        t.add_column("Cant", justify="right", style="cyan")
        t.add_column("Kcal", justify="right", style="yellow")
        t.add_column("Conf", justify="right", style="dim")
        for item in data["items"]:
            t.add_row(
                item["name"],
                item["matched_food"],
                f"{item['quantity_g']:.0f}g",
                f"{item['calories']:.0f}",
                f"{item['confidence']:.0f}%",
            )
        console.print(t)

    console.print(f"\n[bold]Evaluación:[/] {data['feedback']}")

    if data.get("recommendations"):
        console.print("\n[magenta]Recomendaciones:[/]")
        for r in data["recommendations"]:
            console.print(f"  • {r}")

    if prog := data.get("daily_progress"):
        bar_filled = int(prog["pct_calories"] / 5)
        bar = "█" * min(bar_filled, 20) + "░" * max(0, 20 - bar_filled)
        color = "green" if 80 <= prog["pct_calories"] <= 110 else ("red" if prog["pct_calories"] > 110 else "yellow")
        console.print(
            f"\n[bold]Progreso hoy:[/] [{color}]{bar}[/] {prog['pct_calories']:.0f}%  "
            f"[dim]({prog['remaining']:.0f} kcal restantes)[/]"
        )


def _print_summary(data: dict):
    console.print(Panel(
        f"[bold]{data['user']}[/] — Objetivo: [cyan]{data['goal']}[/]  |  "
        f"Comidas hoy: {data['meals_logged']}",
        title="[bold]Resumen del Día[/]",
        border_style="blue",
    ))
    consumed = data["consumed"]
    targets = data["targets"]
    cal_pct = data["pct_calories"]
    color = "green" if 80 <= cal_pct <= 110 else ("red" if cal_pct > 110 else "yellow")

    t = Table(box=box.ROUNDED)
    t.add_column("Nutriente")
    t.add_column("Consumido",  justify="right")
    t.add_column("Objetivo",   justify="right")
    t.add_column("%",          justify="right")
    t.add_row("Calorías", f"{consumed['calories']:.0f} kcal",
              f"{targets['daily_calories']:.0f} kcal", f"[{color}]{cal_pct}%[/]")
    t.add_row("Proteína",  f"{consumed['protein']:.1f}g",
              f"{targets['protein_g']:.1f}g", f"{data['pct_protein']:.0f}%")
    t.add_row("Carbs",     f"{consumed['carbs']:.1f}g",  f"{targets['carbs_g']:.1f}g", "")
    t.add_row("Grasas",    f"{consumed['fat']:.1f}g",   f"{targets['fat_g']:.1f}g", "")
    console.print(t)

    console.print(f"\n[bold]Estado:[/] {data['status']}")
    if data.get("recommendations"):
        for r in data["recommendations"]:
            console.print(f"  • {r}")


def _print_suggestion(data: dict):
    console.print(Panel(
        f"{data['suggestion']}\n\n"
        f"[dim]Calorías restantes: {data['remaining_kcal']:.0f} kcal "
        f"({data['pct_calories']:.0f}% del día completado)[/]",
        title="[bold magenta]Sugerencia[/]",
        border_style="magenta",
    ))


def _dispatch_response(response: dict):
    """Renderiza la respuesta según la intención detectada."""
    intent = response.get("intent")
    if intent == "plan_meals":
        _print_plan(response)
    elif intent == "log_meal":
        _print_meal_log(response["data"])
    elif intent == "daily_summary":
        _print_summary(response["data"])
    elif intent == "suggestion":
        _print_suggestion(response["data"])
    else:
        console.print(Panel(
            response.get("message", "No entendí. Intenta de nuevo."),
            border_style="dim",
        ))


# ── Comandos CLI ─────────────────────────────────────────────────────────────

@cli.command("new-user")
def new_user():
    """Registra un nuevo usuario y calcula sus objetivos nutricionales."""
    console.print("\n[bold green]Registro de nuevo usuario[/]\n")
    name     = Prompt.ask("Nombre")
    age      = IntPrompt.ask("Edad")
    weight   = FloatPrompt.ask("Peso (kg)")
    height   = FloatPrompt.ask("Altura (cm)")
    sex      = Prompt.ask("Sexo", choices=["male", "female"], default="male")
    goal     = Prompt.ask("Objetivo", choices=["perder", "mantener", "ganar"], default="mantener")
    activity = Prompt.ask(
        "Nivel de actividad",
        choices=["sedentario", "ligero", "moderado", "activo", "muy_activo"],
        default="moderado",
    )

    user_data = UserCreate(
        name=name, age=age, weight_kg=weight, height_cm=height,
        goal=goal, activity_level=activity,
    )
    db = SessionLocal()
    try:
        user = create_user(db, user_data, sex=sex)
        console.print(f"\n[bold green]✓ Usuario creado![/] Tu ID: [bold cyan]{user.id}[/]")
        console.print(f"  Calorías/día: [yellow]{user.daily_calories:.0f} kcal[/]")
        console.print(f"  Proteína: [green]{user.protein_g:.0f}g[/]  Carbs: [blue]{user.carbs_g:.0f}g[/]  Grasas: [red]{user.fat_g:.0f}g[/]")
        console.print(f"\n  Usa: [bold]python main.py chat --user-id {user.id}[/]")
    finally:
        db.close()


@cli.command("chat")
def chat_mode(user_id: int = typer.Option(..., "--user-id", "-u", help="Tu ID de usuario")):
    """
    Chat inteligente con LLM (Ollama local o Groq API gratuita).
    Habla en lenguaje natural — el agente entiende contexto y recuerda la conversación.
    """
    db = SessionLocal()
    try:
        user = get_user(db, user_id)
        if not user:
            console.print(f"[red]Usuario {user_id} no encontrado. Usa 'new-user' primero.[/]")
            raise typer.Exit(1)

        # ── Verificar LLM disponible ──────────────────────────────────────────
        if conv_agent.is_llm_available():
            backend_info = conv_agent.get_backend_info()
            console.print(Panel(
                f"[bold]Hola, {user.name}! 👋[/]\n"
                f"Objetivo: [cyan]{user.goal}[/]  |  [yellow]{user.daily_calories:.0f} kcal/día[/]\n\n"
                f"[dim]Modelo: {backend_info}[/]\n\n"
                "[dim]Escribe lo que quieras — soy tu nutricionista personal.\n"
                "Ejemplos:\n"
                "  'En mi nevera tengo pollo, arroz y aguacate. Arma una dieta mediterránea'\n"
                "  'Almorcé arroz con pollo y ensalada'\n"
                "  '¿Cuántas calorías tiene el aguacate?'\n"
                "  'Cómo voy hoy?'\n"
                "  '/limpiar' para reiniciar conversación | 'salir' para cerrar[/]",
                title="[bold green]NutriBot — Chat Inteligente[/]",
                border_style="green",
            ))
            use_llm = True
        else:
            console.print(Panel(
                "[yellow]⚠ LLM no disponible.[/]\n\n"
                "Para activar el chat inteligente:\n\n"
                "[bold]Opción A — Ollama (local, sin internet):[/]\n"
                "  1. Instala Ollama: [cyan]https://ollama.com[/]\n"
                "  2. Descarga modelo: [cyan]ollama pull llama3.2[/]\n\n"
                "[bold]Opción B — Groq (API gratuita, más rápido):[/]\n"
                "  1. Crea cuenta: [cyan]https://console.groq.com[/]\n"
                "  2. Copia tu API key al archivo [cyan].env[/]:\n"
                "     LLM_BACKEND=groq\n"
                "     GROQ_API_KEY=gsk_xxx\n\n"
                "[dim]Por ahora usaré el modo básico de reglas...[/]",
                title="[bold yellow]Configuración de LLM[/]",
                border_style="yellow",
            ))
            use_llm = False

        while True:
            try:
                text = Prompt.ask("\n[bold cyan]Tú[/]").strip()
            except (KeyboardInterrupt, EOFError):
                console.print("\n[dim]Hasta luego![/]")
                break

            if not text:
                continue
            if text.lower() in ("salir", "exit", "quit", "bye", "adiós", "chau"):
                console.print("[dim]¡Hasta luego! Sigue con tu plan. 💪[/]")
                break
            if text.lower() in ("/limpiar", "/clear", "/reset"):
                conv_agent.clear_history(user_id)
                console.print("[dim]Conversación reiniciada.[/]")
                continue

            console.print("[dim]Pensando...[/]", end="\r")

            try:
                if use_llm:
                    reply = conv_agent.chat(db, user_id, text)
                    console.print(f"\n[bold green]NutriBot[/]  {reply}")
                else:
                    # Fallback al agente de reglas
                    response = agent.chat(db, user_id, text)
                    _dispatch_response(response)
            except RuntimeError as e:
                # LLM perdió conexión después de iniciar
                console.print(f"\n[yellow]{e}[/]")
                use_llm = False
            except Exception as e:
                console.print(f"\n[red]Error: {e}[/]")
    finally:
        db.close()


@cli.command("serve")
def serve(
    host: str = "0.0.0.0",
    port: int = typer.Option(int(os.getenv("PORT", 8000)), help="Puerto"),
    reload: bool = False,
):
    """Inicia el servidor FastAPI (docs en /docs)."""
    console.print(f"\n[bold green]API iniciando en http://{host}:{port}[/]")
    console.print(f"  Swagger UI: http://localhost:{port}/docs\n")
    uvicorn.run("main:app", host=host, port=port, reload=reload)


def main():
    init_db()
    if len(sys.argv) == 1:
        console.print(Panel(
            "[bold]Agente de Dietas Realistas v2[/]\n\n"
            "  [cyan]python main.py new-user[/]              — Crear tu perfil\n"
            "  [cyan]python main.py chat --user-id 1[/]      — Modo chat conversacional\n"
            "  [cyan]python main.py serve[/]                 — API REST en :8000\n\n"
            "[dim]100% gratuito | open source | spaCy + sentence-transformers[/]",
            border_style="green",
        ))
    else:
        cli()


if __name__ == "__main__":
    main()
