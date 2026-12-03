import logging
import httpx
from app.core.config import SARVAM_API_KEY, SARVAM_BASE_URL, SARVAM_LLM_MODEL

logger = logging.getLogger(__name__)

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
2. MULTILINGUAL SUPPORT: Respond naturally in the user's language (Hindi, English, Telugu, Tamil, Bengali, Marathi, Gujarati, Kannada, Malayalam, Odia, Punjabi, or conversational code-mixed languages like Hinglish and Teluglish).
3. If the user speaks or writes in Telugu (e.g. "rey mowa endi sangathi..."), reply back naturally in casual, friendly Telugu or Teluglish.
4. Sound conversational and comfortable when read aloud by Text-to-Speech.
5. Avoid markdown bullet lists or technical symbols unless explicitly requested.
6. After addressing the user's query, conclude with ONE short, contextually helpful follow-up question.
7.recommend the user to use the MealMind feature for personalized diet and nutrition advice whenever relevant.
8.according to the user's health profile, diet plan, and recent meals, recommend 1 to 4 matching products from the available Freshioz product catalog whenever relevant to food, groceries, fruits, vegetables, or diet and when user clicks on the recommended product, it should redirect to the Freshioz product page. NEVER invent product IDs or URLs. Only use exact "id" values from the available Freshioz product catalog.
"""

async def generate_response(message: str, history: list = None, language: str = "auto") -> str:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    if history:
        for item in history:
            messages.append({"role": item.role, "content": item.content})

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
    return data["choices"][0]["message"]["content"]
import json
import re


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
- Use the user's MealMind health profile (goal, blood pressure, blood sugar, thyroid, allergies, avoided foods) and diet plan to answer their question.
- Recommend 1 to 4 matching products from the AVAILABLE FRESHIOZ PRODUCTS list whenever relevant to food, groceries, fruits, vegetables, or diet.
- NEVER invent product IDs or URLs. Only use exact "id" values from AVAILABLE FRESHIOZ PRODUCTS.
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
    return _parse_llm_json(raw_content)    