from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any


def _qwen_json(messages: list[dict[str, str]]) -> dict[str, Any]:
    url = os.getenv("LOCAL_LLM_URL", "http://127.0.0.1:9931/v1/chat/completions")
    model = os.getenv("LOCAL_LLM_MODEL", "Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M")
    payload = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": 0.35,
        "top_p": 0.9,
        "max_tokens": 700,
        "stream": False,
    }).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=90) as response:
        result = json.loads(response.read().decode("utf-8"))
    content = result["choices"][0]["message"]["content"]
    match = re.search(r"\{.*\}", content, flags=re.DOTALL)
    if not match:
        raise RuntimeError("Local Qwen did not return a JSON poster brief.")
    return json.loads(match.group(0))


def generate_poster_content(
    category: str,
    description: str,
    company_name: str = "",
    location: str = "",
    contact: str = "",
) -> dict[str, Any]:
    category = str(category or "").strip().lower()
    description = str(description or "").strip()
    company_name = str(company_name or "").strip()
    location = str(location or "").strip()
    contact = str(contact or "").strip()
    if not description:
        raise ValueError("Describe the poster purpose.")

    system = (
        "You create validated JSON briefs for a poster designer. "
        "Never invent company names, locations, prices, dates, phone numbers, "
        "email addresses, URLs or offers. Only use supplied facts. "
        "Return exactly one JSON object."
    )
    user = (
        f"Category: {category}\n"
        f"User description: {description}\n"
        f"Company name: {company_name or 'Not supplied'}\n"
        f"Location: {location or 'Not supplied'}\n"
        f"Contact: {contact or 'Not supplied'}\n"
        "Return JSON keys: headline, subtitle, description, company_name, location, "
        "contact, call_to_action, highlights (array of strings), suggested_colors "
        "(array of 3 hex strings), layout_type (one of corporate_split, "
        "full_background, modern_hiring, grand_opening, product_promotion), "
        "background_image_description."
    )
    try:
        data = _qwen_json([
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ])
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
            KeyError, IndexError, json.JSONDecodeError, RuntimeError):
        data = {}

    def safe_text(key: str, fallback: str = "") -> str:
        value = data.get(key) if isinstance(data, dict) else None
        return str(value).strip()[:500] if isinstance(value, str) and value.strip() else fallback

    fallback_headlines = {
        "hiring": "We Are Hiring",
        "grand_opening": "Grand Opening",
        "business_advertisement": "Grow Your Business",
        "product_advertisement": "Discover Our Product",
        "service_advertisement": "Professional Services",
        "event_announcement": "You're Invited",
        "special_offer": "Special Offer",
        "company_announcement": "Company Announcement",
        "education": "Learn With Us",
    }
    highlights = data.get("highlights") if isinstance(data, dict) else None
    colors = data.get("suggested_colors") if isinstance(data, dict) else None
    layout = data.get("layout_type") if isinstance(data, dict) else None
    valid_layouts = {
        "corporate_split", "full_background", "modern_hiring",
        "grand_opening", "product_promotion",
    }
    valid_colors = [
        color for color in (colors if isinstance(colors, list) else [])
        if isinstance(color, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", color)
    ]
    return {
        "headline": safe_text("headline", fallback_headlines.get(category, "Make It Remarkable")),
        "subtitle": safe_text("subtitle"),
        "description": safe_text("description", description),
        "company_name": company_name,
        "location": location,
        "contact": contact,
        "call_to_action": safe_text("call_to_action"),
        "highlights": [str(item).strip()[:120] for item in highlights[:6]]
        if isinstance(highlights, list) else [],
        "suggested_colors": (valid_colors[:3] if len(valid_colors) >= 3
                             else ["#102A43", "#2F80ED", "#F5A623"]),
        "layout_type": layout if layout in valid_layouts else "corporate_split",
        "background_image_description": safe_text("background_image_description"),
    }
