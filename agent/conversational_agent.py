"""
Agente conversacional con LLM real (Ollama o Groq, ambos gratis).
Arquitectura: LLM como cerebro + herramientas nutricionales propias.

Flujo por turno:
  1. Construir contexto (perfil usuario + día actual)
  2. Enviar al LLM con tools disponibles
  3. Si el LLM pide llamar una tool → ejecutarla → devolver resultado al LLM
  4. LLM genera respuesta final en lenguaje natural
"""
import json
import re
from sqlalchemy.orm import Session

from services.llm_service import LLMService
from services.nutrition_service import load_foods_db, calculate_macros
from services.nlp_processor import NLPProcessor
from services.meal_planner import MealPlanner
from services.conversation import parse_context, Intent
from services.user_service import get_user, get_today_logs, save_meal_log
from services.nutrition_service import sum_meal_totals, compute_daily_progress
from agent.decision_engine import DecisionEngine


# ── Definición de herramientas para el LLM ───────────────────────────────────

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "registrar_comida",
            "description": (
                "Registra lo que el usuario acaba de comer, calcula calorías y macros, "
                "y compara con sus objetivos del día."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "descripcion": {
                        "type": "string",
                        "description": "Descripción exacta de la comida tal como la dijo el usuario",
                    }
                },
                "required": ["descripcion"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "crear_plan_de_comidas",
            "description": (
                "Crea un plan de desayuno, almuerzo y cena basado en los ingredientes "
                "disponibles del usuario y su estilo de dieta preferido."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ingredientes": {
                        "type": "string",
                        "description": "Lista de ingredientes que el usuario tiene disponibles",
                    },
                    "estilo": {
                        "type": "string",
                        "description": "Estilo de dieta: mediterránea, keto, alta proteína, vegetariana, balanceada, hipocalórica",
                        "default": "balanceada",
                    },
                },
                "required": ["ingredientes"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "resumen_del_dia",
            "description": "Muestra el progreso nutricional del usuario durante el día de hoy.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "info_nutricional",
            "description": "Devuelve las calorías y macros de un alimento específico.",
            "parameters": {
                "type": "object",
                "properties": {
                    "alimento": {
                        "type": "string",
                        "description": "Nombre del alimento a consultar",
                    },
                    "cantidad_gramos": {
                        "type": "number",
                        "description": "Cantidad en gramos (por defecto 100g)",
                        "default": 100,
                    },
                },
                "required": ["alimento"],
            },
        },
    },
]


class ConversationalAgent:
    def __init__(self):
        self.llm = LLMService()
        self.foods_db = load_foods_db()
        self.nlp = NLPProcessor(self.foods_db)
        self.planner = MealPlanner(self.foods_db)
        self.engine = DecisionEngine()
        self._all_aliases = [
            alias for food in self.foods_db
            for alias in food.get("aliases", []) + [food["name"]]
        ]
        # Historial de conversación por usuario {user_id: [messages]}
        self._history: dict[int, list[dict]] = {}

    # ── Sistema de prompt ────────────────────────────────────────────────────

    def _build_system_prompt(self, db: Session, user_id: int) -> str:
        user = get_user(db, user_id)
        if not user:
            return "Eres un asistente de nutrición."

        today_logs = get_today_logs(db, user_id)
        targets = {
            "daily_calories": user.daily_calories,
            "protein_g": user.protein_g,
            "carbs_g": user.carbs_g,
            "fat_g": user.fat_g,
        }
        progress = compute_daily_progress(today_logs, targets)
        consumed = progress["consumed"]

        return f"""Eres NutriBot, nutricionista experto y amigable especializado en cocina latinoamericana.

PERFIL DEL USUARIO:
- Nombre: {user.name}
- Objetivo: {user.goal} peso
- Calorías diarias: {user.daily_calories:.0f} kcal
- Proteína: {user.protein_g:.0f}g | Carbs: {user.carbs_g:.0f}g | Grasas: {user.fat_g:.0f}g

PROGRESO HOY:
- Consumido: {consumed['calories']:.0f} kcal ({progress['pct_calories']:.0f}% del objetivo)
- Proteína: {consumed['protein']:.1f}g ({progress['pct_protein']:.0f}% del objetivo)
- Comidas registradas: {len(today_logs)}

REGLAS DE COMPORTAMIENTO — SÍGUELAS SIEMPRE:

1. INGREDIENTES PRIMERO — OBLIGATORIO: Si el usuario pide una sugerencia, receta o plan de comidas y NO ha mencionado qué ingredientes tiene disponibles, tu ÚNICA respuesta debe ser preguntarle qué tiene en casa. Nada más. No sugieras nada hasta saber esto. Ejemplo correcto: "¡Claro! Para sugerirte algo ideal para tu objetivo, dime: ¿qué ingredientes tienes disponibles en casa ahora?"

2. PROHIBIDO INVENTAR: NUNCA menciones ingredientes, alimentos o recetas que el usuario NO haya escrito explícitamente en este chat. Si el usuario no mencionó "pescado", no lo menciones. Si no mencionó "arroz", no lo menciones. SOLO trabaja con lo que el usuario escribió.

3. SIN CONTEXTO FALSO: No references nada que no esté en los mensajes de este chat. No inventes conversaciones previas ni datos que el usuario no dio.

4. USA LAS HERRAMIENTAS CORRECTAMENTE: Llama `crear_plan_de_comidas` SOLO cuando el usuario ya escribió explícitamente sus ingredientes (ej: "tengo arroz, pollo y huevos"). Si el campo `ingredientes` estaría vacío o genérico, NO uses la herramienta — en cambio pregunta primero. La herramienta `registrar_comida` SOLO cuando el usuario dice lo que ya comió.

5. DATOS NUTRICIONALES EXACTOS: Nunca inventes calorías ni macros. Usa `info_nutricional` para consultas de nutrición.

6. IDIOMA Y TONO: Siempre en español. Directo, cercano, motivador. Emojis con moderación.

7. COCINA LATINA: Sugiere ingredientes reales de cocina latinoamericana (arroz, frijoles, yuca, plátano, arepa, pollo, huevo, lentejas, etc.).
"""

    # ── Ejecución de herramientas ─────────────────────────────────────────────

    def _execute_tool(self, tool_name: str, arguments: dict, db: Session, user_id: int) -> str:
        try:
            if tool_name == "registrar_comida":
                return self._tool_registrar_comida(arguments["descripcion"], db, user_id)
            elif tool_name == "crear_plan_de_comidas":
                return self._tool_crear_plan(
                    arguments.get("ingredientes", ""),
                    arguments.get("estilo", "balanceada"),
                    db, user_id,
                )
            elif tool_name == "resumen_del_dia":
                return self._tool_resumen_dia(db, user_id)
            elif tool_name == "info_nutricional":
                return self._tool_info_nutricional(
                    arguments["alimento"],
                    float(arguments.get("cantidad_gramos", 100)),
                )
            else:
                return f"Herramienta '{tool_name}' no reconocida."
        except Exception as e:
            return f"Error al ejecutar {tool_name}: {str(e)}"

    def _tool_registrar_comida(self, descripcion: str, db: Session, user_id: int) -> str:
        parsed_items, meal_type = self.nlp.parse_meal(descripcion)

        if not parsed_items:
            return "No pude identificar alimentos en esa descripción. ¿Puedes ser más específico?"

        totals = sum_meal_totals(parsed_items)
        feedback, recs = self.engine.evaluate_meal(totals, meal_type)

        items_detail = []
        for item in parsed_items:
            macros = calculate_macros(item["food"], item["quantity_g"])
            items_detail.append(
                f"- {item['food']['name']} ({item['quantity_g']:.0f}g): "
                f"{macros['calories']:.0f} kcal, {macros['protein']:.1f}g prot"
            )

        user = get_user(db, user_id)
        today_logs = get_today_logs(db, user_id)
        targets = {
            "daily_calories": user.daily_calories,
            "protein_g": user.protein_g,
            "carbs_g": user.carbs_g,
            "fat_g": user.fat_g,
        }
        progress = compute_daily_progress(today_logs, targets)
        total_kcal_hoy = progress["consumed"]["calories"] + totals["calories"]
        pct_dia = round(total_kcal_hoy / user.daily_calories * 100, 1) if user.daily_calories else 0

        items_json = json.dumps(
            [{"name": i["food"]["name"], "qty": i["quantity_g"]} for i in parsed_items],
            ensure_ascii=False,
        )
        save_meal_log(db, user_id, descripcion, meal_type, totals, items_json, feedback)

        result = {
            "comida_registrada": meal_type,
            "alimentos_detectados": [i["food"]["name"] for i in parsed_items],
            "detalles": items_detail,
            "totales": {
                "calorias": totals["calories"],
                "proteina": totals["protein"],
                "carbohidratos": totals["carbs"],
                "grasas": totals["fat"],
                "fibra": totals["fiber"],
            },
            "progreso_del_dia": f"{total_kcal_hoy:.0f} kcal consumidas ({pct_dia}% del objetivo diario)",
            "evaluacion": feedback,
            "recomendaciones": recs,
        }
        return json.dumps(result, ensure_ascii=False, indent=2)

    def _tool_crear_plan(self, ingredientes: str, estilo: str, db: Session, user_id: int) -> str:
        from services.conversation import detect_diet_style, extract_available_ingredients, DIET_STYLES

        # Guardia: no generar plan sin ingredientes reales del usuario
        if not ingredientes or not ingredientes.strip() or ingredientes.strip().lower() in (
            "ninguno", "no especificado", "no mencionado", "desconocido", "n/a", "-"
        ):
            return json.dumps({
                "error": "INGREDIENTES_REQUERIDOS",
                "instruccion": (
                    "El usuario NO ha dicho qué ingredientes tiene. "
                    "NO generes un plan. Responde SOLO con esta pregunta: "
                    "'¿Qué ingredientes tienes disponibles en casa ahora mismo?'"
                ),
            }, ensure_ascii=False)

        user = get_user(db, user_id)
        diet_style, diet_config = detect_diet_style(estilo)
        if diet_style == "balanceada" and estilo not in ("balanceada", ""):
            diet_style = estilo
            diet_config = DIET_STYLES.get(estilo, DIET_STYLES["balanceada"])

        available = extract_available_ingredients(ingredientes, self._all_aliases)

        plan = self.planner.generate_day_plan(
            daily_kcal=user.daily_calories,
            available_ingredients=available,
            diet_style=diet_style,
            diet_config=diet_config,
        )

        meals_summary = []
        for meal in plan.meals:
            foods_list = [
                f"{pf.food['name']} ({pf.quantity_g:.0f}g) — {pf.calories:.0f} kcal"
                for pf in meal.foods
            ]
            meals_summary.append({
                "comida": meal.meal_type,
                "calorias": meal.total_calories,
                "proteina": meal.total_protein,
                "carbohidratos": meal.total_carbs,
                "grasas": meal.total_fat,
                "alimentos": foods_list,
                "tip_preparacion": meal.preparation_tip,
            })

        result = {
            "estilo_dieta": diet_style,
            "ingredientes_detectados": available,
            "objetivo_calorico": user.daily_calories,
            "total_plan": {
                "calorias": plan.total_calories,
                "proteina": plan.total_protein,
                "carbohidratos": plan.total_carbs,
                "grasas": plan.total_fat,
            },
            "plan": meals_summary,
            "notas": plan.notes,
        }
        return json.dumps(result, ensure_ascii=False, indent=2)

    def _tool_resumen_dia(self, db: Session, user_id: int) -> str:
        user = get_user(db, user_id)
        today_logs = get_today_logs(db, user_id)
        targets = {
            "daily_calories": user.daily_calories,
            "protein_g": user.protein_g,
            "carbs_g": user.carbs_g,
            "fat_g": user.fat_g,
        }
        progress = compute_daily_progress(today_logs, targets)
        consumed = progress["consumed"]
        status, recs = self.engine.evaluate_daily_progress(progress, user)

        result = {
            "usuario": user.name,
            "objetivo": user.goal,
            "comidas_registradas": len(today_logs),
            "consumido_hoy": {
                "calorias": f"{consumed['calories']:.0f} kcal ({progress['pct_calories']:.0f}%)",
                "proteina": f"{consumed['protein']:.1f}g ({progress['pct_protein']:.0f}%)",
                "carbohidratos": f"{consumed['carbs']:.1f}g",
                "grasas": f"{consumed['fat']:.1f}g",
                "fibra": f"{consumed['fiber']:.1f}g",
            },
            "calorias_restantes": f"{progress['remaining']:.0f} kcal",
            "estado": status,
            "recomendaciones": recs,
        }
        return json.dumps(result, ensure_ascii=False, indent=2)

    def _tool_info_nutricional(self, alimento: str, cantidad_g: float) -> str:
        from rapidfuzz import process, fuzz

        result = process.extractOne(
            alimento.lower(), self._all_aliases, scorer=fuzz.token_set_ratio, score_cutoff=60
        )
        if not result:
            return json.dumps({"error": f"No encontré '{alimento}' en la base de datos."})

        alias, score, _ = result
        food = next((f for f in self.foods_db if alias in f.get("aliases", []) + [f["name"]]), None)
        if not food:
            return json.dumps({"error": "Alimento no encontrado."})

        macros = calculate_macros(food, cantidad_g)
        return json.dumps({
            "alimento": food["name"],
            "cantidad": f"{cantidad_g:.0f}g",
            "calorias": macros["calories"],
            "proteina": f"{macros['protein']}g",
            "carbohidratos": f"{macros['carbs']}g",
            "grasas": f"{macros['fat']}g",
            "fibra": f"{macros['fiber']}g",
            "porcion_tipica": f"{food.get('typical_portion', 100)}g",
        }, ensure_ascii=False)

    # ── Agentic loop ─────────────────────────────────────────────────────────

    # ── Pre-procesamiento determinista ───────────────────────────────────────

    _SUGGESTION_TRIGGERS = re.compile(
        r'(qu[eé]\s+(como|ceno|desayuno|almuerzo|puedo\s+(comer|hacer|cocinar|preparar))'
        r'|sugier[eé]|recomiend[ae]|qu[eé]\s+me\s+(conviene|recomiendas|sugieres)'
        r'|idea[s]?\s+(para|de)\s+(comer|cena|almuerzo|desayuno)'
        r'|sugerencia|qu[eé]\s+hago\s+de|qu[eé]\s+puedo\s+hacer'
        r'|crea[r]?\s+(un\s+)?plan|crees\s+(un\s+)?plan|arma[r]?\s+(un\s+)?plan|haz(me)?\s+(un\s+)?plan'
        r'|plan\s+de\s+comidas|plan\s+alimenticio|plan\s+nutricional'
        r'|quiero\s+(un\s+)?plan|necesito\s+(un\s+)?plan|me\s+gustar[íi]a\s+(que\s+me\s+)?(crees?|armes?|hagas?|prepares?|des?)\s+(un\s+)?plan)',
        re.IGNORECASE,
    )

    # Señales de que el usuario LISTÓ ingredientes reales (no solo pregunta por ellos)
    _INGREDIENT_SIGNALS = re.compile(
        r'(tengo\s+\w|hay\s+\w|cuento\s+con|en\s+(mi\s+)?nevera\s+(tengo|hay)|en\s+(mi\s+)?casa\s+(tengo|hay)'
        r'|ingredientes\s*:\s*\w|puedo\s+usar\s+\w|disponibles?\s*:\s*\w)',
        re.IGNORECASE,
    )

    # Preguntas que el usuario dirige al bot preguntando qué tiene (no listado)
    _ASKING_WHAT_I_HAVE = re.compile(
        r'(qu[eé]\s+(tengo|hay|tiene|puedo|debo)\s+(en\s+(mi\s+)?(casa|nevera|cocina)|disponible)'
        r'|qu[eé]\s+ingredientes\s+(me\s+)?recomiendas\s+tener'
        r'|qu[eé]\s+me\s+falta)',
        re.IGNORECASE,
    )

    def _user_mentioned_ingredients(self, history: list[dict], current_msg: str) -> bool:
        """True solo si el usuario LISTÓ ingredientes concretos (no solo preguntó por ellos)."""
        all_user_text = current_msg + " " + " ".join(
            m["content"] for m in history if m.get("role") == "user"
        )
        if self._ASKING_WHAT_I_HAVE.search(all_user_text):
            return False
        return bool(self._INGREDIENT_SIGNALS.search(all_user_text))

    def _asking_for_suggestion(self, message: str) -> bool:
        return bool(self._SUGGESTION_TRIGGERS.search(message))

    def chat(self, db: Session, user_id: int, user_message: str) -> str:
        """
        Un turno de conversación completo.
        Retorna el texto de respuesta final del agente.
        """
        # Inicializar historial si es primera vez
        if user_id not in self._history:
            self._history[user_id] = []

        history = self._history[user_id]
        conversation_words = self._collect_conversation_words(history, user_message)

        # ── Intercepción determinista: usuario pregunta qué tiene en casa ──────
        if self._ASKING_WHAT_I_HAVE.search(user_message):
            user = get_user(db, user_id)
            name = user.name if user else ""
            reply = (
                f"{'¡' + name + ',' if name else '¡Ojo,'} eso lo sabes tú mejor que yo! 😄 "
                f"Yo no tengo acceso a tu nevera ni a tu despensa.\n\n"
                f"Lo que sí puedo hacer es ayudarte a armar un plan con lo que **tú me digas** que tienes. "
                f"¿Qué alimentos o ingredientes tienes disponibles en casa ahora mismo?"
            )
            history.append({"role": "user", "content": user_message})
            history.append({"role": "assistant", "content": reply})
            return reply

        # ── Intercepción determinista: pide ingredientes si no los mencionó ──
        if (self._asking_for_suggestion(user_message)
                and not self._user_mentioned_ingredients(history, user_message)):
            user = get_user(db, user_id)
            name = user.name if user else ""
            goal_text = {
                "perder": "perder peso",
                "ganar": "ganar masa muscular",
                "mantener": "mantener tu peso",
            }.get(getattr(user, "goal", ""), "mejorar tu salud")
            reply = (
                f"¡Con gusto{', ' + name if name else ''}! 🍽️ Para armar un plan realmente útil "
                f"para tu objetivo de **{goal_text}**, primero necesito saber con qué cuentas.\n\n"
                f"Dime: **¿qué ingredientes o alimentos tienes disponibles en casa ahora?**\n"
                f"_(Por ejemplo: arroz, pollo, huevos, lentejas, verduras…)_"
            )
            history.append({"role": "user", "content": user_message})
            history.append({"role": "assistant", "content": reply})
            return reply

        # Reconstruir system prompt en cada turno (actualiza progreso del día)
        system_prompt = self._build_system_prompt(db, user_id)

        messages = (
            [{"role": "system", "content": system_prompt}]
            + history[-20:]  # últimos 20 mensajes para no exceder contexto
            + [{"role": "user", "content": user_message}]
        )

        # ── Agentic loop: el LLM puede llamar tools múltiples veces ──────────
        max_iterations = 5
        for _ in range(max_iterations):
            response = self.llm.chat(messages, tools=TOOLS)

            if not response.has_tool_calls:
                # Respuesta final en lenguaje natural
                break

            # Ejecutar cada tool call y agregar resultados al contexto
            # Groq exige arguments como JSON string; Ollama acepta dict — usamos string para ambos
            messages.append({"role": "assistant", "content": response.content or "", "tool_calls": [
                {
                    "id": tc.get("id", f"call_{i}"),
                    "type": "function",
                    "function": {
                        "name": tc["name"],
                        "arguments": json.dumps(tc["arguments"], ensure_ascii=False)
                        if isinstance(tc["arguments"], dict) else tc["arguments"],
                    },
                }
                for i, tc in enumerate(response.tool_calls)
            ]})

            for i, tc in enumerate(response.tool_calls):
                tool_result = self._execute_tool(tc["name"], tc["arguments"], db, user_id)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id", f"call_{i}"),
                    "name": tc["name"],
                    "content": tool_result,
                })

        final_reply = response.content.strip()
        final_reply = self._sanitize_reply(final_reply, conversation_words)

        # Guardar en historial solo user + assistant (sin system ni tool results)
        history.append({"role": "user", "content": user_message})
        history.append({"role": "assistant", "content": final_reply})

        return final_reply

    def _collect_conversation_words(self, history: list[dict], current_msg: str) -> set[str]:
        """Palabras que el usuario realmente mencionó en esta sesión."""
        words = set()
        for msg in history:
            if msg.get("role") == "user":
                words.update(msg["content"].lower().split())
        words.update(current_msg.lower().split())
        return words

    def _sanitize_reply(self, reply: str, user_words: set[str]) -> str:
        """
        Detecta si el LLM menciona comidas que el usuario nunca mencionó
        al inicio de la respuesta (patrón típico de alucinación) y lo elimina.
        """
        # Frases de alucinación más comunes en modelos pequeños
        hallucination_patterns = [
            r"no pude encontrar.*que coincida con [\"']([^\"']+)[\"']",
            r"no encontré.*[\"']([^\"']+)[\"'].*en.*base de datos",
            r"lamentablemente.*[\"']([^\"']+)[\"'].*no está",
            r"disculpa.*no.*encontrar.*[\"']([^\"']+)[\"']",
        ]
        cleaned = reply
        for pattern in hallucination_patterns:
            match = re.search(pattern, cleaned, re.IGNORECASE)
            if match:
                invented_food = match.group(1).lower()
                # Si esa comida nunca fue mencionada por el usuario, eliminar esa oración
                food_words = set(invented_food.split())
                if not food_words.intersection(user_words):
                    # Quitar solo la primera oración donde aparece la alucinación
                    sentences = re.split(r'(?<=[.!?])\s+', cleaned)
                    sentences = [s for s in sentences
                                 if invented_food not in s.lower()]
                    cleaned = " ".join(sentences).strip()

        return cleaned if cleaned else reply

    def clear_history(self, user_id: int):
        self._history.pop(user_id, None)

    def get_backend_info(self) -> str:
        return self.llm.get_model_info()

    def is_llm_available(self) -> bool:
        return self.llm.is_available()
