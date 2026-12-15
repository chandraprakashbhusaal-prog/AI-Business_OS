"""Local AI Business OS engine.

Intent recognition remains in backend/app.py and uses the project's trained
NumPy + TF-IDF classifier. This module receives that predicted intent and
uses the local Qwen server for natural-language generation.

No external AI API is used. Drafts are never published or sent automatically.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from typing import Any

LLM_URL = os.getenv("LOCAL_LLM_URL", "http://127.0.0.1:9931/v1/chat/completions")
LLM_API_KEY = os.getenv("LOCAL_LLM_API_KEY", "").strip()
LLM_MODEL = os.getenv("LOCAL_LLM_MODEL", "Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M")
LLM_TIMEOUT = max(5, int(os.getenv("LOCAL_LLM_TIMEOUT", "90")))
LLM_MAX_TOKENS = max(64, int(os.getenv("LOCAL_LLM_MAX_TOKENS", "700")))
LLM_TEMPERATURE = min(1.2, max(0.0, float(os.getenv("LOCAL_LLM_TEMPERATURE", "0.25"))))
SUPPORTED_PLATFORMS = {"facebook", "instagram", "linkedin", "tiktok", "general"}
GENERATION_INTENTS = {"CREATE_CONTENT", "CREATE_JOB"}


def _clean(value: Any, limit: int = 4000) -> str:
    """Trim text without destroying meaningful newlines."""
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:limit]


def _one_line(value: Any, limit: int = 300) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _platform_name(platform: str) -> str:
    value = _one_line(platform, 30).lower()
    if value not in SUPPORTED_PLATFORMS:
        raise ValueError(f"Unsupported platform: {platform}")
    return value


def _qwen_request(
    messages: list[dict[str, str]],
    *,
    temperature: float = LLM_TEMPERATURE,
    max_tokens: int = LLM_MAX_TOKENS,
) -> str:
    payload = {
        "model": LLM_MODEL,
        "messages": messages,
        "temperature": temperature,
        "top_p": 0.9,
        "max_tokens": max_tokens,
        "stream": False,
    }
    request_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        LLM_URL,
        data=request_bytes,
        headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {}),
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=LLM_TIMEOUT) as response:
            result = json.loads(response.read().decode("utf-8"))

        content = result["choices"][0]["message"]["content"]

        if not isinstance(content, str) or not content.strip():
            raise RuntimeError(
                "The local language model returned an empty response."
            )

        return content.strip()

    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Cannot reach the local Qwen server at {LLM_URL}. "
            "Start the local model server first."
        ) from exc

    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            "The local Qwen server returned an invalid response."
        ) from exc


def _platform_instructions(platform: str) -> str:
    rules = {
        "linkedin": (
            "Write a professional LinkedIn post. Lead with a strong, relevant opening; "
            "use short readable paragraphs; explain value and relevant details; finish "
            "with a clear call to action. Use at most 3-5 highly relevant hashtags. "
            "Avoid clickbait and excessive emojis."
        ),
        "facebook": (
            "Write a clear, friendly Facebook post for a real business page. Make it "
            "approachable and easy to scan, include the important details, and end with "
            "one natural call to action. Use 0-4 relevant hashtags."
        ),
        "instagram": (
            "Write an engaging Instagram caption. Start with a concise hook, use short "
            "paragraphs and natural language, include a clear call to action, and finish "
            "with 5-8 relevant hashtags. Emojis are optional and should be restrained."
        ),
        "tiktok": (
            "Write a short, energetic TikTok caption suitable for a video. Keep it "
            "concise, conversational and hook-led, include a simple call to action, and "
            "use 3-5 relevant hashtags. Do not write a long formal job-description document."
        ),
        "general": (
            "Write clear, useful business content in a natural professional voice."
        ),
    }
    return rules[platform]


def _is_generic_refusal(output: str) -> bool:
    """Identify common chatbot disclaimers that are not usable draft content."""
    refusal_patterns = [
        r"\bas an ai\b",
        r"\bi am an ai\b",
        r"\bi'm an ai\b",
        r"\bi cannot create\b",
        r"\bi can't create\b",
        r"\bi don't have the capability\b",
        r"\bi do not have the capability\b",
        r"\bi am unable to create\b",
        r"\bi can assist you in creating\b",
        r"\bprovide the necessary details\b",
        r"\bi cannot publish\b",
        r"\bi can't publish\b",
    ]
    return any(
        re.search(pattern, output, re.IGNORECASE)
        for pattern in refusal_patterns
    )


def _job_title_from_request(command: str) -> str:
    """Extract a likely role title without inventing seniority."""
    known_roles = [
        (r"\bfrontend\b|\bfront-end\b", "Frontend Intern"),
        (r"\bbackend\b|\bback-end\b", "Backend Intern"),
        (r"\bfull[\s-]?stack\b", "Full Stack Intern"),
        (r"\bpython\b", "Python Intern"),
        (r"\bsoftware developer\b", "Software Developer"),
        (r"\bgraphic designer\b", "Graphic Designer"),
        (r"\bui[/ -]?ux\b", "UI/UX Designer"),
        (r"\bdigital marketing\b", "Digital Marketing Intern"),
        (r"\bcontent writer\b", "Content Writer"),
        (r"\baccountant\b", "Accountant"),
        (r"\bsales\b", "Sales Associate"),
    ]

    for pattern, title in known_roles:
        if re.search(pattern, command, re.IGNORECASE):
            return title

    # Use a short explicit role phrase when one is clearly present.
    match = re.search(
        r"(?:vacancy|hiring|job|position|role)\s+(?:for|of)\s+"
        r"([A-Za-z][A-Za-z0-9 &/-]{1,55})",
        command,
        re.IGNORECASE,
    )
    if match:
        candidate = _one_line(match.group(1), 60).strip(" .,!?:;")
        if candidate:
            return candidate.title()

    return "Open Position"


def _fallback_job_draft(
    command: str,
    platform: str,
    business_name: str,
    extra_details: str,
) -> str:
    """
    Produce a safe basic job-vacancy draft if Qwen returns a generic refusal.
    The fallback avoids fabricated contact details, salary, location and deadlines.
    """
    role = _job_title_from_request(command)
    company = business_name or "Our Company"

    # Only use details actually supplied by the user.
    supplied_details = extra_details.strip()
    detail_section = ""
    if supplied_details:
        detail_section = f"\n\nAdditional information:\n{supplied_details}"

    if platform == "tiktok":
        return (
            f"We're hiring! {company} is looking for a {role}.\n\n"
            "Interested in this opportunity? Follow our page for more information "
            "and application updates."
            f"{detail_section}\n\n"
            "#Hiring #Internship #CareerOpportunity"
        )

    if platform == "instagram":
        return (
            f"WE'RE HIRING\n\n"
            f"{company} is looking for a {role}.\n\n"
            "Interested in learning, contributing and growing with a team? "
            "This could be your opportunity.\n\n"
            "Follow our page for further vacancy and application updates."
            f"{detail_section}\n\n"
            "#Hiring #Internship #CareerOpportunity #Jobs"
        )

    if platform == "linkedin":
        return (
            f"We're Hiring: {role}\n\n"
            f"Company: {company}\n\n"
            f"{company} is inviting applications for the position of {role}.\n\n"
            "This opportunity is suitable for someone interested in contributing "
            "to the team's work, developing practical skills and gaining relevant "
            "professional experience."
            f"{detail_section}\n\n"
            "Further details about the application process can be shared by the "
            "company through its official recruitment channels.\n\n"
            "#Hiring #Careers #JobOpportunity"
        )

    return (
        f"WE'RE HIRING!\n\n"
        f"Position: {role}\n"
        f"Company: {company}\n\n"
        f"{company} is inviting interested candidates to apply for the {role} position.\n\n"
        "If you are interested in this opportunity, follow the company's official "
        "page for further information and application updates."
        f"{detail_section}\n\n"
        "#Hiring #JobOpportunity"
    )

def _remove_ai_introduction(text: str) -> str:
    text = text.strip()

    patterns = (
        r"^(?:sure|certainly|of course|absolutely)[!,.:\s]+",
        r"^(?:here(?:'s| is)|below is)\s+(?:(?:the|your|a)\s+)?(?:requested\s+|professional\s+)?(?:suggested\s+)?(?:job vacancy|job description|content|draft|post|caption)\s*:?\s*",
        r"^(?:i would suggest|i recommend)\b[^\n:]*:\s*",
        r"^(?:to create this|to help you)\b[^\n:]*:\s*",
        r"^(?:this (?:job vacancy|draft|post) (?:outlines|highlights|is designed to))\b[^\n]*\n+",
    )
    previous = None
    while text != previous:
        previous = text
        for pattern in patterns:
            text = re.sub(pattern, "", text, count=1, flags=re.IGNORECASE)
        text = text.lstrip()
    text = re.sub(
        r"\n+(?:I hope this helps!?|Let me know if you(?:'d| would) like[^\n.!?]*[.!?])\s*$",
        "",
        text,
        flags=re.IGNORECASE,
    ).rstrip()
    return text


def generate_ai_content(
    command: str,
    intent: str,
    platform: str = "facebook",
    business_name: str = "",
    extra_details: str = "",
    content_type: str = "",
) -> dict[str, Any]:
    """
    Generate business content with local Qwen.

    If Qwen responds with a generic AI disclaimer instead of the requested draft,
    CREATE_JOB receives a safe local fallback. Other tasks return a clear error
    rather than displaying a chatbot refusal as generated content.
    """
    command = _clean(command, 3000)
    details = _clean(extra_details, 5000)
    brand = _one_line(business_name, 160)
    label = _one_line(intent, 40).upper()
    platform = _platform_name(platform)
    requested_type = _one_line(content_type, 100)

    if not command:
        raise ValueError("Please describe the content you want to create.")

    if label not in GENERATION_INTENTS:
        raise ValueError(
            f"Intent {label!r} is not a content-generation intent."
        )

    if label == "CREATE_JOB":
        task_rules = """
TASK: WRITE A JOB VACANCY ADVERTISEMENT.
Write the actual recruitment advertisement, not advice about writing one.
Include a clear job title and company name when available.
You may describe ordinary responsibilities appropriate to the stated role.
Do not invent salary, location, experience, degrees, benefits, deadlines,
email addresses, phone numbers, URLs or application procedures.
Do not add arbitrary seniority or experience requirements.
If details are missing, omit them. Do not ask questions.
"""
        task_name = "job vacancy advertisement"
    else:
        task_rules = """
TASK: WRITE THE REQUESTED SOCIAL MEDIA CONTENT.
Write the requested post or caption itself, not a plan or explanation.
Follow the user's topic, audience, tone and purpose.
Make the writing substantial enough to be useful: normally 120–180 words for LinkedIn,
80–140 words for Facebook, and 50–110 words for Instagram or TikTok. For a request
explicitly asking for a short caption, headline, hook or slogan, keep it concise.
Use paragraphs for a single message. Use numbered steps only when order matters;
use numbered lists for ordered instructions and a • bullet for separate benefits or facts.
Do not start every paragraph with a hyphen and do not force a list when prose fits.
When the requested content type is a caption, keep the draft to roughly 35–80 words
unless the user asks for a longer caption.
Do not use emoji unless the user asks for them. In particular, do not add rockets,
decorative emoji, generic motivational slogans, or a list of generic hashtags by default.
Avoid stock openings such as "We're excited to announce" unless the request calls
for an announcement. Make each draft specific to the user's brief and vary its opening.
Do not turn every request into a generic company introduction or sales pitch.
Do not invent offers, statistics, customer testimonials, prices, dates or links.
If information is missing, omit it. Do not ask questions.
"""
        task_name = "social media post"

    system_prompt = f"""You are the dedicated content-writing engine inside AI Business OS.

You are NOT a general-purpose conversational assistant.
Your only task in this request is to write the requested {task_name}.

MANDATORY RULES:
- Complete the writing task directly.
- Never refuse an ordinary business-writing request.
- Never say "As an AI", "I am an AI", or "I am just an AI".
- Never say you cannot create content or manage a social media platform.
- Never explain your capabilities or limitations.
- Never ask the user to provide details before writing.
- Never begin with "Sure", "Here is", "I can help", or similar introductions.
- Return only the finished draft.
- Do not claim that anything has been published, sent or submitted.
- Do not invent business facts or contact information.
- Use natural, professional language and readable paragraph breaks.

{task_rules}

PLATFORM:
{platform.title()}

PLATFORM STYLE:
{_platform_instructions(platform)}
"""

    user_prompt = f"""Write this {task_name} now.

Business name: {brand or "Not supplied"}
Requested content type: {requested_type or task_name}
Platform: {platform.title()}

Original user request:
{command}

Additional user-provided facts:
{details or "No additional facts supplied."}

Return only the finished draft. Do not explain or introduce it.
"""

    output = _qwen_request(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.55,
        max_tokens=950,
    )

    # Remove accidental Markdown code fences.
    output = re.sub(
        r"^```(?:markdown|text)?\s*|\s*```$",
        "",
        output,
        flags=re.IGNORECASE,
    ).strip()

    # Remove unnecessary chatbot introductions.
    output = _remove_ai_introduction(output)

    if not output or _is_generic_refusal(output):
        if label == "CREATE_JOB":
            output = _fallback_job_draft(
                command=command,
                platform=platform,
                business_name=brand,
                extra_details=details,
            )
        else:
            raise RuntimeError(
                "Qwen returned a generic refusal instead of writing the requested "
                "content. Check the local model/server configuration."
            )

    return {
        "content_type": (
            "job_vacancy"
            if label == "CREATE_JOB"
            else "social_media_content"
        ),
        "title": "AI-generated draft",
        "caption": output,
        "body": output,
        "platform": platform.title(),
        "status": "draft",
        "requires_user_review": True,
        "action_executed": False,
        "model": LLM_MODEL,
    }


# Backwards-compatible names: generation is model-driven, not template-driven.
def generate_social_content(
    command: str,
    platform: str = "Facebook",
    business_name: str = "",
    extra_details: str = "",
    content_type: str = "",
) -> dict[str, Any]:
    return generate_ai_content(
        command,
        "CREATE_CONTENT",
        platform,
        business_name,
        extra_details,
        content_type,
    )


def generate_job_vacancy(
    command: str,
    business_name: str = "",
    extra_details: str = "",
    platform: str = "linkedin",
    content_type: str = "job vacancy",
) -> dict[str, Any]:
    return generate_ai_content(
        command,
        "CREATE_JOB",
        platform,
        business_name,
        extra_details,
        content_type,
    )


def generate_email_draft(
    command: str,
    recipient_context: str = "",
    business_name: str = "",
    *,
    sender_name: str = "",
    sender_email: str = "",
    sender_role: str = "",
    sender_job_title: str = "",
    company_name: str = "",
    recipient_email: str = "",
    recipient_name: str = "",
) -> dict[str, Any]:
    command = _clean(command, 2000)
    context = _clean(recipient_context, 3000)
    company = _one_line(company_name or business_name, 300)
    sender = _one_line(sender_name, 200)
    role = _one_line(sender_role, 150)
    job_title = _one_line(sender_job_title, 150)
    recipient = _one_line(recipient_email, 254).lower()
    recipient_person = _one_line(recipient_name, 150)

    if not command:
        raise ValueError("Please describe what the email should say.")
    if recipient and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", recipient):
        raise ValueError("Enter a valid recipient email address.")

    email_type = _infer_email_type(command)

    messages = [
        {
            "role": "system",
            "content": (
                "Write a professional, natural business email draft. "
                "Use the authenticated sender profile and explicit request to "
                "identify the writer and recipient. Hiring employers write as "
                "'we'/'our team'; job applicants write as 'I'/'my'; businesses "
                "contacting customers or suppliers write as the company. Never "
                "switch to the recipient's point of view. For an application, "
                "never use the sender's name as the employer or company. Do not "
                "invent names, company, job title, salary, dates, qualifications, "
                "promises, or completed actions. If a detail is missing, omit it; "
                "for an application, refer to 'the advertised position' and do "
                "not claim skills or experience unless provided. Never use bracket "
                "placeholders. Use a concise, purpose-appropriate subject and "
                "natural generic greeting when a recipient name is unknown. Avoid "
                "repetitive introductions and 'I/We hope this email finds you well' "
                "unless genuinely useful. A customer follow-up must not imply the "
                "customer has been inactive or contacted previously unless the "
                "user states that fact. Customer follow-ups must not mention jobs, "
                "candidates, or advertised positions unless requested. Return only one JSON object with string "
                "fields 'subject', 'recipient_name', 'email_type', and 'body'. "
                "Do not include a signature or claim the email was sent; the "
                "server adds the authenticated sender signature. Do not send it."
            ),
        },
        {
            "role": "user",
            "content": (
                "Authenticated sender facts (use these, not guesses):\n"
                f"- Name: {sender or 'not supplied'}\n"
                f"- Role: {role or 'not supplied'}\n"
                f"- Job title: {job_title or 'not supplied'}\n"
                f"- Company: {company or 'not supplied'}\n"
                f"- Recipient email: {recipient or 'not supplied'}\n"
                f"- Recipient name: {recipient_person or 'not supplied'}\n"
                f"- Intended email type: {email_type}\n"
                f"Request: {command}\n"
                f"Additional context: {context or 'none supplied'}"
            ),
        },
    ]
    generated = _qwen_request(messages, max_tokens=650)

    try:
        result = _parse_generated_email(generated)
    except RuntimeError:
        repair_messages = [
            *messages,
            {"role": "assistant", "content": generated},
            {
                "role": "user",
                "content": (
                    "The prior response did not follow the required JSON schema. "
                    "Return exactly one valid JSON object with string fields "
                    "'subject', 'recipient_name', 'email_type', and 'body'. "
                    "Keep the same factual constraints and email perspective."
                ),
            },
        ]
        result = _parse_generated_email(_qwen_request(repair_messages, max_tokens=650))
    generated_recipient_name = _one_line(result.get("recipient_name"), 150)
    if recipient_person:
        final_recipient_name = recipient_person
    elif generated_recipient_name and generated_recipient_name.casefold() in (
        f"{command}\n{context}".casefold()
    ):
        final_recipient_name = generated_recipient_name
    else:
        final_recipient_name = ""

    body = _clean(result.get("body"), 16000)
    if not body:
        raise RuntimeError("The local email model returned an empty email body.")
    body = _remove_email_placeholders(body, sender, company, final_recipient_name, email_type)
    if email_type == "job_application" and sender:
        body = re.sub(rf"\s+at\s+{re.escape(sender)}\b", "", body, flags=re.IGNORECASE)
    body = re.sub(
        r"\n{1,2}(?:best regards|kind regards|regards|sincerely|thanks|thank you),?\s*(?:\n[^\n]*){0,4}\s*$",
        "",
        body,
        flags=re.IGNORECASE,
    ).rstrip()
    body = re.sub(
        r"\b(?:I|We) hope (?:this email finds you well|you(?:'re| are) well)[.!]?\s*",
        "",
        body,
        flags=re.IGNORECASE,
    )
    body = _remove_unsupported_email_claims(body, email_type, f"{command}\n{context}")
    if not body:
        raise RuntimeError("The local email model returned no usable email text after removing unknown placeholders.")
    subject = _one_line(
        _remove_email_placeholders(result.get("subject", ""), sender, company, final_recipient_name, email_type),
        250,
    )
    if not subject:
        raise RuntimeError("The local email model did not return an email subject.")

    return {
        "content_type": "email_draft",
        "subject": subject,
        "recipient_email": recipient or _email_from_text(command),
        "recipient_name": final_recipient_name,
        "sender_name": sender,
        "sender_email": _one_line(sender_email, 254).lower(),
        "company_name": company,
        "email_type": email_type if email_type != "business_email" else _one_line(result.get("email_type"), 80) or email_type,
        "body": body,
        "status": "DRAFT",
        "requires_user_review": True,
        "action_executed": False,
        "note": "Email prepared as a draft. It has not been sent.",
    }


def _infer_email_type(command: str) -> str:
    text = re.sub(r"\s+", " ", command.casefold())
    if re.search(r"\b(interview|invite|invitation)\b", text):
        return "interview_invitation"
    if re.search(r"\b(reject|rejection|not selected|unsuccessful application)\b", text):
        return "application_rejection"
    if re.search(r"\b(hired|hire|job offer|selected for the position|welcome to the team)\b", text):
        return "hiring_offer"
    if re.search(r"\b(apply|applying|application|applicant)\b", text):
        return "job_application"
    if re.search(r"\bcustomer\b", text) and re.search(r"\bfollow[\s-]?up\b", text):
        return "customer_follow_up"
    if re.search(r"\b(supplier|vendor)\b", text):
        return "supplier_communication"
    if re.search(r"\b(meeting|schedule a call|book a call)\b", text):
        return "meeting_request"
    if re.search(r"\b(employee|manager|team lead)\b", text):
        return "employee_manager_communication"
    return "business_email"


def _email_from_text(text: str) -> str:
    match = re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", text)
    return match.group(0).lower() if match else ""


def _remove_unsupported_email_claims(body: str, email_type: str, source: str) -> str:
    source = source.casefold()
    paragraphs = []
    for paragraph in re.split(r"\n\s*\n", body):
        sentences = re.split(r"(?<=[.!?])\s+", paragraph)
        kept = []
        for sentence in sentences:
            if email_type == "job_application":
                has_details = re.search(
                    r"\b\d+\s*(?:years?|months?)\b|\b(?:bachelor|master|ph\.?d|doctorate|diploma|certified in|degree in|skills in|experience in|background (?:is )?in|worked as|proficient in)\b",
                    source,
                )
                unsupported_claim = re.search(
                    r"\b(?:my\s+(?:background|skills?|experience|qualifications?)|(?:recent\s+)?graduate|degree|certification|internship|proficient|expert|(?:skills?|experience|qualifications?)\s+and\s+(?:experience|skills?|qualifications?)|bring\s+my\s+(?:skills?|experience|qualifications?)|(?:strong|valuable)\s+(?:skills?|experience|qualifications?)|(?:strong|ideal|qualified)\s+candidate)\b",
                    sentence,
                    flags=re.IGNORECASE,
                )
                if unsupported_claim and not has_details and not re.search(
                    r"\b(?:discuss|talk about|share|provide details)\b", sentence, flags=re.IGNORECASE
                ):
                    continue
            if email_type == "customer_follow_up":
                has_prior_context = re.search(
                    r"\b(?:asked|requested|discussed|previous|earlier|last (?:week|month)|called|order|quote|support ticket)\b",
                    source,
                )
                invented_history = re.search(
                    r"\b(?:we|i)\s+(?:noticed|understand|remember)|you (?:were looking|asked|requested)|regarding the (?:advertised )?(?:position|job|application)|(?:advertised )?(?:position|job) at\b",
                    sentence,
                    flags=re.IGNORECASE,
                )
                if invented_history and not has_prior_context:
                    continue
            kept.append(sentence)
        if kept:
            paragraphs.append(" ".join(kept))
    return "\n\n".join(paragraphs).strip()


def _parse_generated_email(content: str) -> dict[str, str]:
    cleaned = _clean(content, 20000)
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", cleaned, flags=re.IGNORECASE | re.DOTALL)
    if fenced:
        cleaned = fenced.group(1).strip()
    try:
        result = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            try:
                result = json.loads(cleaned[start:end + 1])
            except json.JSONDecodeError:
                result = None
            else:
                if isinstance(result, dict):
                    return result
        legacy = re.match(r"^Subject:\s*(.+?)\s*\n+([\s\S]+)$", cleaned, flags=re.IGNORECASE)
        if not legacy:
            raise RuntimeError("The local email model returned an invalid draft format.") from None
        return {"subject": legacy.group(1).strip(), "body": legacy.group(2).strip()}
    if not isinstance(result, dict):
        raise RuntimeError("The local email model returned an invalid draft format.")
    return result


def _remove_email_placeholders(
    body: str,
    sender_name: str,
    company_name: str,
    recipient_name: str,
    email_type: str,
) -> str:
    recipient_replacement = recipient_name or ("Candidate" if email_type in {
        "hiring_offer", "interview_invitation", "application_rejection"
    } else "there")
    employer_replacement = "Hiring Manager" if email_type == "job_application" else recipient_replacement
    replacements = {
        r"\[\s*(?:your\s+name|sender(?:'s)?\s+name)\s*\]": "",
        r"\[\s*(?:company|business)(?:\s+name)?\s*\]": company_name or sender_name,
        r"\[\s*(?:candidate|recipient)(?:'s)?\s+name\s*\]": recipient_replacement,
        r"\[\s*(?:employer|hiring manager)(?:'s)?\s+name\s*\]": employer_replacement,
        r"\{\{\s*(?:your_name|sender_name)\s*\}\}": "",
        r"\{\{\s*(?:company_name|business_name)\s*\}\}": company_name or sender_name,
        r"\{\{\s*(?:candidate_name|recipient_name)\s*\}\}": recipient_replacement,
        r"\{\{\s*(?:employer_name|hiring_manager_name)\s*\}\}": employer_replacement,
    }
    cleaned = body
    cleaned = re.sub(
        r"\b(?:the\s+)?\[\s*job title\s*\](?:\s+position)?",
        "the advertised position",
        cleaned,
        flags=re.IGNORECASE,
    )
    for pattern, replacement in replacements.items():
        cleaned = re.sub(pattern, replacement, cleaned, flags=re.IGNORECASE)
    if "[" in cleaned or "{{" in cleaned:
        if "\n" in cleaned:
            paragraphs = []
            for paragraph in re.split(r"\n\s*\n", cleaned):
                sentences = re.split(r"(?<=[.!?])\s+", paragraph)
                kept = [sentence for sentence in sentences if not re.search(r"\[[^\]]+\]|\{\{[^}]+\}\}", sentence)]
                if kept:
                    paragraphs.append(" ".join(kept))
            cleaned = "\n\n".join(paragraphs)
        else:
            cleaned = re.sub(r"\[[^\]]+\]|\{\{[^}]+\}\}", "", cleaned)
    cleaned = re.sub(r"\bdear\s+there\s*,", "Hello,", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bdear\s*,", "Hello,", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def generate_comment_reply(
    comment: str,
    business_name: str = "",
    tone: str = "friendly",
) -> dict[str, Any]:
    comment = _clean(comment, 2000)

    if not comment:
        raise ValueError("Please provide the customer comment.")

    reply = _qwen_request(
        [
            {
                "role": "system",
                "content": (
                    "Write one concise, natural business reply to the customer's "
                    "comment. Do not invent prices, addresses, policies or promises. "
                    "If facts are missing, invite the customer to message the "
                    "business. Return only the reply."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Business: {_one_line(business_name) or 'not supplied'}\n"
                    f"Tone: {_one_line(tone) or 'friendly'}\n"
                    f"Customer comment: {comment}"
                ),
            },
        ],
        max_tokens=180,
    )

    return {
        "content_type": "comment_reply",
        "reply": reply,
        "status": "suggested",
        "requires_user_review": True,
        "action_executed": False,
    }


def screen_cv_text(
    cv_text: str,
    required_skills: list[str] | None = None,
) -> dict[str, Any]:
    """Transparent keyword comparison only; never an automated hiring decision."""
    cv_text = _clean(cv_text, 30000)
    skills = [
        _one_line(skill, 80)
        for skill in (required_skills or [])
        if _one_line(skill, 80)
    ]

    if not cv_text:
        raise ValueError("No CV text was provided.")

    if not skills:
        return {
            "content_type": "cv_screening",
            "matched_skills": [],
            "missing_skills": [],
            "match_percentage": None,
            "message": "Provide job-required skills to compare this CV.",
            "human_review_required": True,
        }

    lower = cv_text.lower()
    matched = [skill for skill in skills if skill.lower() in lower]
    missing = [skill for skill in skills if skill.lower() not in lower]

    return {
        "content_type": "cv_screening",
        "matched_skills": matched,
        "missing_skills": missing,
        "match_percentage": round(len(matched) / len(skills) * 100, 2),
        "message": (
            "Keyword comparison only. Review the full CV fairly; "
            "do not use this score as a hiring decision."
        ),
        "human_review_required": True,
    }


def summarize_analytics(records: list[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(records, list):
        raise ValueError("Analytics records must be a list.")

    statuses = Counter(
        _one_line(record.get("status", "unknown"), 40).lower()
        for record in records
        if isinstance(record, dict)
    )
    platforms = Counter(
        _one_line(record.get("platform", "unknown"), 40).lower()
        for record in records
        if isinstance(record, dict)
    )

    return {
        "content_type": "analytics_summary",
        "total_records": len(records),
        "status_counts": dict(statuses),
        "platform_counts": dict(platforms),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "note": (
            "Summary covers only records supplied by the tenant-scoped "
            "database query."
        ),
    }


def inspect_security_events(
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    if not isinstance(events, list):
        raise ValueError("Security events must be a list.")

    findings = []

    for index, event in enumerate(events):
        if not isinstance(event, dict):
            continue

        message = _one_line(
            event.get("message")
            or event.get("event")
            or event.get("details"),
            1000,
        )
        lower = message.lower()
        reasons = []

        if any(
            term in lower
            for term in (
                "failed login",
                "login failed",
                "invalid password",
                "authentication failure",
            )
        ):
            reasons.append("failed_login")

        if any(
            term in lower
            for term in (
                "permission denied",
                "unauthorized",
                "forbidden",
                "access denied",
            )
        ):
            reasons.append("access_denied")

        if any(
            term in lower
            for term in (
                "sql injection",
                "union select",
                "../",
                "<script",
                "xss",
            )
        ):
            reasons.append("possible_injection_or_xss_pattern")

        if any(
            term in lower
            for term in (
                "malware",
                "ransomware",
                "suspicious executable",
            )
        ):
            reasons.append("malware_keyword")

        if reasons:
            findings.append(
                {
                    "event_index": index,
                    "severity": "review",
                    "reasons": reasons,
                    "message": message,
                }
            )

    return {
        "content_type": "security_check",
        "events_checked": len(events),
        "findings_count": len(findings),
        "findings": findings,
        "note": (
            "Rule-based screening only; absence of findings does not prove "
            "the system is secure."
        ),
    }


def answer_business_query(
    question: str,
    business_facts: list[dict[str, Any]],
) -> dict[str, Any]:
    question = _clean(question, 1000)

    if not question:
        raise ValueError("Please ask a business question.")

    q_words = set(
        re.findall(r"[A-Za-z0-9][A-Za-z0-9+#.-]*", question.lower())
    )
    scored = []

    for fact in business_facts or []:
        if not isinstance(fact, dict):
            continue

        text = _one_line(
            " ".join(str(value) for value in fact.values()),
            1500,
        )
        overlap = len(
            q_words.intersection(
                re.findall(
                    r"[A-Za-z0-9][A-Za-z0-9+#.-]*",
                    text.lower(),
                )
            )
        )

        if overlap:
            scored.append((overlap, fact))

    scored.sort(key=lambda item: item[0], reverse=True)
    matches = [item[1] for item in scored[:5]]

    return {
        "content_type": "business_query",
        "question": question,
        "matches": matches,
        "answer": (
            "I found matching business records. Review them for the exact answer."
            if matches
            else (
                "I couldn't find this information in the available business "
                "records. Please add it or clarify your question."
            )
        ),
        "action_executed": False,
    }


def prepare_publish_request(
    content: dict[str, Any],
    platform: str,
) -> dict[str, Any]:
    if (
        not isinstance(content, dict)
        or not _clean(content.get("caption") or content.get("body"))
    ):
        raise ValueError("There is no content to submit for approval.")

    return {
        "content_type": "publish_approval_request",
        "platform": _platform_name(platform).title(),
        "content": content,
        "status": "pending_approval",
        "requires_user_approval": True,
        "action_executed": False,
        "note": (
            "This prepares an approval request only. It does not publish "
            "to the social platform."
        ),
    }


def handle_local_intent(
    intent: str,
    command: str,
    *,
    platform: str = "Facebook",
    business_name: str = "",
    extra_details: str = "",
    content_type: str = "",
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Dispatch an intent already predicted by app.py's trained ML classifier."""
    context = context or {}
    label = _one_line(intent, 50).upper()

    if label == "CREATE_CONTENT":
        return generate_social_content(
            command,
            platform,
            business_name,
            extra_details,
            content_type,
        )

    if label == "CREATE_JOB":
        return generate_job_vacancy(
            command,
            business_name,
            extra_details,
            platform,
            content_type or "job vacancy",
        )

    if label == "SEND_EMAIL":
        return generate_email_draft(
            command,
            context.get("recipient_context", ""),
            business_name,
            sender_name=context.get("sender_name", ""),
            sender_email=context.get("sender_email", ""),
            sender_role=context.get("sender_role", ""),
            sender_job_title=context.get("sender_job_title", ""),
            company_name=context.get("company_name", business_name),
            recipient_email=context.get("recipient_email", ""),
            recipient_name=context.get("recipient_name", ""),
        )

    if label == "REPLY_COMMENT":
        return generate_comment_reply(
            context.get("comment", command),
            business_name,
            context.get("tone", "friendly"),
        )

    if label == "SCREEN_CV":
        return screen_cv_text(
            context.get("cv_text", ""),
            context.get("required_skills", []),
        )

    if label == "ANALYTICS":
        return summarize_analytics(context.get("records", []))

    if label == "SECURITY_CHECK":
        return inspect_security_events(context.get("events", []))

    if label == "BUSINESS_QUERY":
        return answer_business_query(
            command,
            context.get("business_facts", []),
        )

    if label == "PUBLISH_CONTENT":
        return prepare_publish_request(
            context.get("content", {}),
            platform,
        )

    return {
        "content_type": "clarification",
        "message": (
            "I couldn't identify the task. Please explain what you want me to do."
        ),
        "action_executed": False,
    }
