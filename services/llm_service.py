"""
Capa de abstracción para LLMs gratuitos.
Prioridad: Ollama (local) → Groq (API free) → None (avisa al usuario)

Ambos son 100% gratuitos y soportan tool-calling.
"""
import os
import json
import re
from dotenv import load_dotenv

load_dotenv()

LLM_BACKEND   = os.getenv("LLM_BACKEND", "ollama")
OLLAMA_MODEL  = os.getenv("OLLAMA_MODEL", "llama3.2")
OLLAMA_URL    = os.getenv("OLLAMA_URL", "http://localhost:11434")
GROQ_API_KEY  = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL    = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")


class LLMResponse:
    def __init__(self, content: str, tool_calls: list[dict] | None = None):
        self.content = content
        self.tool_calls = tool_calls or []

    @property
    def has_tool_calls(self) -> bool:
        return len(self.tool_calls) > 0


class LLMService:
    def __init__(self):
        self.backend = self._detect_backend()

    def _detect_backend(self) -> str:
        backend = LLM_BACKEND.lower()
        if backend == "groq" and GROQ_API_KEY:
            return "groq"
        if backend == "ollama" or not GROQ_API_KEY:
            return "ollama"
        return "none"

    def is_available(self) -> bool:
        if self.backend == "ollama":
            return self._check_ollama()
        if self.backend == "groq":
            return bool(GROQ_API_KEY)
        return False

    def _check_ollama(self) -> bool:
        try:
            import httpx
            r = httpx.get(f"{OLLAMA_URL}/api/tags", timeout=3)
            return r.status_code == 200
        except Exception:
            return False

    def get_model_info(self) -> str:
        if self.backend == "ollama":
            return f"Ollama/{OLLAMA_MODEL} (local)"
        if self.backend == "groq":
            return f"Groq/{GROQ_MODEL} (API gratuita)"
        return "No disponible"

    def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        stream: bool = False,
    ) -> LLMResponse:
        if self.backend == "ollama":
            return self._chat_ollama(messages, tools, stream)
        if self.backend == "groq":
            return self._chat_groq(messages, tools)
        raise RuntimeError(
            "No hay LLM configurado.\n"
            "Opción A (local): instala Ollama en https://ollama.com y ejecuta 'ollama pull llama3.2'\n"
            "Opción B (API gratis): crea cuenta en https://console.groq.com y agrega GROQ_API_KEY al .env"
        )

    # ── Ollama ────────────────────────────────────────────────────────────────

    def _chat_ollama(self, messages: list[dict], tools: list[dict] | None, stream: bool) -> LLMResponse:
        try:
            import ollama as _ollama

            kwargs = dict(model=OLLAMA_MODEL, messages=messages, stream=False)
            if tools:
                kwargs["tools"] = tools

            response = _ollama.chat(**kwargs)
            msg = response["message"]

            tool_calls = []
            if raw_tc := msg.get("tool_calls"):
                for tc in raw_tc:
                    args = tc["function"].get("arguments", {})
                    # Algunos modelos devuelven arguments como string JSON
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except json.JSONDecodeError:
                            args = {}
                    tool_calls.append({
                        "name": tc["function"]["name"],
                        "arguments": args,
                    })

            content = msg.get("content", "") or ""

            # Fallback: modelos pequeños a veces embeben el tool call en el contenido
            if not tool_calls and tools and content:
                tool_calls = self._extract_tool_calls_from_content(content, tools)
                if tool_calls:
                    content = ""

            return LLMResponse(content=content, tool_calls=tool_calls)

        except ImportError:
            return self._chat_ollama_http(messages, tools)

    def _extract_tool_calls_from_content(self, content: str, tools: list[dict]) -> list[dict]:
        """
        Fallback para modelos que embeben tool calls como JSON en el texto.
        Detecta patrones como: {"name": "tool_name", "parameters": {...}}
        """
        tool_names = {t["function"]["name"] for t in tools}
        tool_calls = []

        # Busca bloques JSON en el contenido
        json_pattern = re.compile(r'\{[^{}]*"name"\s*:\s*"([^"]+)"[^{}]*\}', re.DOTALL)
        for match in json_pattern.finditer(content):
            try:
                obj = json.loads(match.group(0))
                name = obj.get("name") or obj.get("function", {}).get("name")
                if name not in tool_names:
                    continue
                args = obj.get("parameters") or obj.get("arguments") or obj.get("params") or {}
                tool_calls.append({"name": name, "arguments": args})
            except (json.JSONDecodeError, AttributeError):
                continue

        return tool_calls

    def _chat_ollama_http(self, messages: list[dict], tools: list[dict] | None) -> LLMResponse:
        """Fallback: llama a Ollama vía HTTP si la librería no está instalada."""
        import httpx

        payload = {"model": OLLAMA_MODEL, "messages": messages, "stream": False}
        if tools:
            payload["tools"] = tools

        r = httpx.post(f"{OLLAMA_URL}/api/chat", json=payload, timeout=120)
        r.raise_for_status()
        data = r.json()
        msg = data.get("message", {})

        tool_calls = []
        if raw_tc := msg.get("tool_calls"):
            for tc in raw_tc:
                tool_calls.append({
                    "name": tc["function"]["name"],
                    "arguments": tc["function"].get("arguments", {}),
                })

        return LLMResponse(content=msg.get("content", ""), tool_calls=tool_calls)

    # ── Groq ──────────────────────────────────────────────────────────────────

    def _chat_groq(self, messages: list[dict], tools: list[dict] | None) -> LLMResponse:
        from groq import Groq

        client = Groq(api_key=GROQ_API_KEY)
        kwargs = dict(model=GROQ_MODEL, messages=messages, temperature=0.7, max_tokens=1500)
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        response = client.chat.completions.create(**kwargs)
        choice = response.choices[0]
        msg = choice.message

        tool_calls = []
        if msg.tool_calls:
            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    args = {}
                tool_calls.append({"name": tc.function.name, "id": tc.id, "arguments": args})

        return LLMResponse(content=msg.content or "", tool_calls=tool_calls)
