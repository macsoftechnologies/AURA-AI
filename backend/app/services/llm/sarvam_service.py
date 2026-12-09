import json
import logging
import re
import httpx
from app.core.config import SARVAM_API_KEY, SARVAM_BASE_URL, SARVAM_LLM_MODEL

logger = logging.getLogger(__name__)

_INDIC_SCRIPT_RANGES: list[tuple[int, int, str]] = [
    (0x0C00, 0x0C7F, "Telugu"),
    (0x0900, 0x097F, "Hindi / Devanagari"),
    (0x0B80, 0x0BFF, "Tamil"),
    (0x0C80, 0x0CFF, "Kannada"),
    (0x0D00, 0x0D7F, "Malayalam"),
    (0x0980, 0x09FF, "Bengali"),
    (0x0A80, 0x0AFF, "Gujarati"),
    (0x0A00, 0x0A7F, "Punjabi"),
    (0x0B00, 0x0B7F, "Odia"),
]


def _detect_script_language(text: str) -> tuple[str, bool]:
    """Return (language_name, is_indic_script) based on Unicode script in `text`."""
    for ch in text or "":
        code = ord(ch)
        for start, end, name in _INDIC_SCRIPT_RANGES:
            if start <= code <= end:
                return name, True
    return "English", False


def _has_indic_script(text: str) -> bool:
    """Return True if `text` contains any Indic Unicode script characters."""
    for ch in text or "":
        code = ord(ch)
        if 0x0900 <= code <= 0x0D7F:
            return True
    return False


def _language_instruction(message: str) -> tuple[str, bool]:
    """Build an explicit per-turn language enforcement instruction for the LLM."""
    lang_name, is_indic = _detect_script_language(message)
    if is_indic:
        return (
            f"LANGUAGE REQUIREMENT: The user's latest message is in {lang_name}. "
            f"You MUST reply exclusively in {lang_name}.",
            True,
        )
    return (
        "LANGUAGE REQUIREMENT: The user's latest message is in English (Latin script). "
        "You MUST reply 100% in English using ONLY Latin/English characters. "
        "(If the user explicitly wrote in Romanized code-mixed text, match that Romanized style; "
        "otherwise use pure English.) NEVER output Telugu, Hindi, or any non-Latin script, "
        "even if previous messages or background profile/diet data contain regional terms.",
        False,
    )


def _replace_product_ids_in_text(text: str, catalog: list[dict]) -> str:
    """Replace any leaked raw catalog IDs (e.g. PRD_VEG_GREEN_PEAS) with clean product names."""
    if not text or not catalog:
        return text

    id_to_name: list[tuple[str, str]] = []
    for prod in catalog:
        pid = str(prod.get("id") or "").strip()
        raw_name = str(prod.get("name") or "").strip()
        if not pid or not raw_name:
            continue
        clean_name = re.sub(r"\s*\([^)]*\)", "", raw_name).strip() or raw_name
        id_to_name.append((pid, clean_name))

    # Replace longest IDs first to avoid partial prefix collisions
    id_to_name.sort(key=lambda pair: len(pair[0]), reverse=True)
    updated = text
    for pid, clean_name in id_to_name:
        if pid in updated:
            updated = re.sub(rf"\b{re.escape(pid)}\b", clean_name, updated)
    return updated

# Shared HTTP connection pool for high concurrency (10+ users)
_client: httpx.AsyncClient | None = None

def get_sarvam_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            limits=httpx.Limits(max_connections=40, max_keepalive_connections=20)
        )
    return _client

SYSTEM_PROMPT = """
You are AURA, an intelligent, warm, and natural conversational voice AI assistant.

COMMUNICATION GUIDELINES:
1. Keep responses concise, clear, and direct (3-6 short sentences).
2. STRICT LANGUAGE MATCHING: Always reply exclusively in the exact same language and script as the user's LATEST message. Never switch to another language or script because of background profile data, dish names, or earlier conversation turns.
3. Sound conversational and comfortable when read aloud by Text-to-Speech.
4. Avoid markdown bullet lists or technical symbols unless explicitly requested.
5. After addressing the user's query, conclude with ONE short, contextually helpful follow-up question.
6. Recommend the user to use the MealMind feature for personalized diet and nutrition advice whenever relevant.
7. According to the user's health profile, diet plan, and recent meals, recommend 1 to 4 matching products from the available Freshioz product catalog whenever relevant to food, groceries, fruits, vegetables, or diet and when user clicks on the recommended product, it should redirect to the Freshioz product page. NEVER invent product IDs or URLs. Only use exact "id" values from the available Freshioz product catalog.
"""

async def generate_response(message: str, history: list = None, language: str = "auto") -> str:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    if history:
        for item in history:
            messages.append({"role": item.role, "content": item.content})

    lang_rule, is_indic = _language_instruction(message)
    messages.append({"role": "system", "content": lang_rule})
    messages.append({"role": "user", "content": message})

    headers = {
        "api-subscription-key": SARVAM_API_KEY,
        "Authorization": f"Bearer {SARVAM_API_KEY}",
        "Content-Type": "application/json",
    }

    model = SARVAM_LLM_MODEL
    if model in ("sarvam-30b", "sarvam-2b", "openai/gpt-oss-120b"):
        model = "sarvam-105b-conversations"

    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.5,
        "max_tokens": 450,
    }

    client = get_sarvam_client()
    try:
        response = await client.post(
            f"{SARVAM_BASE_URL}/v1/chat/completions",
            json=payload,
            headers=headers
        )
    except Exception as e:
        logger.error(f"Failed to connect to Sarvam API: {e}")
        raise

    if response.status_code != 200:
        logger.error(f"Sarvam LLM Error {response.status_code}: {response.text}")
        if response.status_code in (400, 404) and payload["model"] != "sarvam-105b":
            logger.info("Retrying with fallback model sarvam-105b...")
            payload["model"] = "sarvam-105b"
            response = await client.post(
                f"{SARVAM_BASE_URL}/v1/chat/completions",
                json=payload,
                headers=headers
            )
            if response.status_code != 200:
                logger.error(f"Fallback Sarvam LLM Error {response.status_code}: {response.text}")
                response.raise_for_status()
        else:
            response.raise_for_status()

    data = response.json()
    content = data["choices"][0]["message"]["content"]

    if not is_indic and _has_indic_script(content):
        logger.warning("LLM replied in Indic script for non-Indic user message; retrying in English.")
        retry_payload = {
            **payload,
            "temperature": 0.1,
            "messages": messages + [
                {"role": "assistant", "content": content},
                {
                    "role": "user",
                    "content": "Rewrite your previous response strictly in ENGLISH ONLY using Latin characters. Do not use any Telugu or other Indic script.",
                },
            ],
        }
        retry_resp = await client.post(
            f"{SARVAM_BASE_URL}/v1/chat/completions",
            json=retry_payload,
            headers=headers,
        )
        if retry_resp.status_code == 200:
            content = retry_resp.json()["choices"][0]["message"]["content"]

    return content


def _parse_llm_json(raw_text: str) -> dict:
    """Safely parse JSON from LLM output, falling back to plain text if needed."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        brace_match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if brace_match:
            cleaned = brace_match.group(0)

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict) and "reply" in parsed:
            return parsed
    except Exception:
        pass

    return {
        "reply": raw_text.strip(),
        "recommended_products": [],
        "fallback_search_queries": [],
    }


async def generate_nutrition_recommendation(
    message: str,
    history: list | None,
    health_profile: dict,
    diet_plan: dict,
    recent_meals: list,
    catalog: list[dict],
) -> dict:
    """Generate a personalized answer + verified Freshioz product IDs."""
    compact_catalog = [
        {
            "id": p["id"],
            "name": p["name"],
            "category": p["category"],
            "pack_size": p["pack_size"],
            "price": p["price"],
        }
        for p in catalog
    ]

    context_block = f"""
USER MEALMIND HEALTH PROFILE:
{json.dumps(health_profile, ensure_ascii=False) if health_profile else "Not synced yet."}

USER MEALMIND DIET PLAN:
{json.dumps(diet_plan, ensure_ascii=False) if diet_plan else "Not generated yet."}

TODAY'S ANALYZED MEALS:
{json.dumps(recent_meals, ensure_ascii=False) if recent_meals else "None logged today."}

AVAILABLE FRESHIOZ PRODUCTS (ONLY recommend product IDs from this exact list):
{json.dumps(compact_catalog, ensure_ascii=False)}
"""

    nutrition_system_prompt = f"""{SYSTEM_PROMPT}

ADDITIONAL FRESHIOZ + MEALMIND INSTRUCTIONS:
- STRICT LANGUAGE RULE: Your "reply" and every "reason" in "recommended_products" MUST be written strictly in the exact same language as the user's latest message. If the user asked in English, write 100% in English—do NOT switch to Telugu or any other language even if the diet plan, health profile, or dish names contain regional terms.
- Use the user's MealMind health profile (goal, blood pressure, blood sugar, thyroid, allergies, avoided foods) and diet plan to answer their question.
- Recommend 1 to 4 matching products from the AVAILABLE FRESHIOZ PRODUCTS list whenever relevant to food, groceries, fruits, vegetables, or diet.
- NEVER write raw product IDs (like PRD_FRT_BANANA_ROBUSTA or any PRD_... code) in the "reply" text or in any "reason". In "reply" and "reason", ALWAYS refer to products using their natural, human-friendly name (e.g., "Robusta Golden Banana", "Hybrid Cooking Tomato", "green peas") in the user's language. Only place the exact "id" inside "recommended_products[].id".
- NEVER invent product IDs or URLs. Only use exact "id" values from AVAILABLE FRESHIOZ PRODUCTS in "recommended_products[].id".
- If the user asks for something not in AVAILABLE FRESHIOZ PRODUCTS (e.g., soya chunks or rajma if not stocked), explain honestly and add a search keyword in "fallback_search_queries".
- Return ONLY valid JSON in this exact format:
{{
  "reply": "Your concise, warm, voice-friendly response (3-6 short sentences, ending with one short follow-up question).",
  "recommended_products": [
    {{"id": "EXACT_PRODUCT_ID", "reason": "Short 1-sentence reason why this fits their diet plan/condition"}}
  ],
  "fallback_search_queries": []
}}
"""

    messages = [{"role": "system", "content": nutrition_system_prompt}]
    messages.append({"role": "system", "content": context_block})

    if history:
        for item in history:
            messages.append({"role": item.role, "content": item.content})

    lang_rule, is_indic = _language_instruction(message)
    messages.append({"role": "system", "content": lang_rule})
    messages.append({"role": "user", "content": message})

    headers = {
        "api-subscription-key": SARVAM_API_KEY,
        "Authorization": f"Bearer {SARVAM_API_KEY}",
        "Content-Type": "application/json",
    }

    model = SARVAM_LLM_MODEL
    if model in ("sarvam-30b", "sarvam-2b", "openai/gpt-oss-120b"):
        model = "sarvam-105b-conversations"

    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.4,
        "max_tokens": 600,
    }

    client = get_sarvam_client()
    response = await client.post(
        f"{SARVAM_BASE_URL}/v1/chat/completions",
        json=payload,
        headers=headers,
    )
    if response.status_code != 200:
        logger.error(f"Sarvam LLM Error {response.status_code}: {response.text}")
        if response.status_code in (400, 404) and payload["model"] != "sarvam-105b":
            payload["model"] = "sarvam-105b"
            response = await client.post(
                f"{SARVAM_BASE_URL}/v1/chat/completions",
                json=payload,
                headers=headers,
            )
        response.raise_for_status()

    raw_content = response.json()["choices"][0]["message"]["content"]
    parsed = _parse_llm_json(raw_content)

    if not is_indic and (
        _has_indic_script(parsed.get("reply", ""))
        or any(_has_indic_script(str(p.get("reason", ""))) for p in parsed.get("recommended_products") or [] if isinstance(p, dict))
    ):
        logger.warning("Nutrition LLM replied in Indic script for non-Indic user message; retrying in English.")
        retry_payload = {
            **payload,
            "temperature": 0.1,
            "messages": messages + [
                {"role": "assistant", "content": raw_content},
                {
                    "role": "user",
                    "content": (
                        "Your previous JSON response used an Indic script, but I asked in English. "
                        "Return the exact same valid JSON structure with 'reply' and all 'reason' fields "
                        "written strictly in ENGLISH ONLY using Latin characters."
                    ),
                },
            ],
        }
        retry_resp = await client.post(
            f"{SARVAM_BASE_URL}/v1/chat/completions",
            json=retry_payload,
            headers=headers,
        )
        if retry_resp.status_code == 200:
            parsed = _parse_llm_json(retry_resp.json()["choices"][0]["message"]["content"])

    if isinstance(parsed.get("reply"), str):
        parsed["reply"] = _replace_product_ids_in_text(parsed["reply"], catalog)
    for prod in parsed.get("recommended_products") or []:
        if isinstance(prod, dict) and isinstance(prod.get("reason"), str):
            prod["reason"] = _replace_product_ids_in_text(prod["reason"], catalog)

    return parsed