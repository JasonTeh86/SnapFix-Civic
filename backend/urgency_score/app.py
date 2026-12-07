"""SnapFix Civic: Urgency Score (Bedrock Converse). Standard library and boto3 only."""
import base64
import binascii
import json
import logging
import os
import re

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

MODEL_ID = os.environ["MODEL_ID"]
ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "")

MAX_CHARS = 4000
MAX_IMAGE_BYTES = 3 * 1024 * 1024
IMAGE_FORMATS = {"jpeg", "png", "gif", "webp"}
ACCEPTS_IMAGE = True
DEFAULT_ICON = "alert"
DEFAULT_LABEL = "Urgency"
# Added to the card if the model leaves it out (empty = not needed for this widget).
REQUIRED_NOTICE = """"""

# input key -> label shown to the model
FIELDS = [
    ("description", "Describe the Issue"),
    ("location_type", "Issue Location Type"),
    ("issue_category", "Issue Category"),
]

# The widget's prompt.
SYSTEM_PROMPT = """Rate the issue from 1 (Low) to 5 (Critical) based on its safety risk and severity. Consider the photo, description, location type, and category. Explain the assigned score briefly."""

# How the answer is laid out on the dashboard card. It does not change the task.
OUTPUT_RULES = """Present your answer by calling the present_result tool. It is shown as a dashboard card, so keep it short.
- headline: the single most important finding, at most 8 words.
- key_points: 3 or 4 points, one per line, at most 15 words each. Only the most important reasons. Do not repeat the headline.
- action fields: the next recommended action, its priority and the expected response timeframe. Leave them empty if this task has no action.
- details: everything else, as markdown. Start each section with a line "### <section title>" and use short bullet lists. Under 250 words in total.
- Keep every finding, risk factor, piece of evidence, caveat and recommended action from your assessment. If it is not in the headline, key points or action, put it in details.
- Use only the information provided. Do not invent facts, dates or timeframes that do not follow from your assessment. Leave a field empty instead.

Layout for this task:
- headline_label: "Urgency". headline: the score and its name from the scale, e.g. "2 - Low".
- score: the rating, score_max: 5, score_label: "Urgency".
- status_level: green for 1-2, yellow for 3, red for 4-5. status_label: VERY LOW RISK, LOW RISK, MODERATE RISK, HIGH RISK or CRITICAL.
- icon: alert. key_points: the evidence that decided the score, including what lowers it (e.g. still partly visible, no injuries reported).
- Cross-check the photo against the written description. photo_match: Consistent, Partly consistent or Inconsistent. Judge severity from what the photo actually shows. If the description claims more or less damage than the photo shows, add a key point starting "Photo check:" and score the visible evidence, not the claim.
- action: the next recommended action, proportionate to the score (e.g. for 2: schedule inspection and repair during routine maintenance).
- details: sections "View Risk Assessment" (all risk factors) and "View Detailed Rationale"."""

ICONS = [
    "road", "light", "graffiti", "trash", "sign", "water", "park", "building",
    "department", "search", "alert", "check", "clock", "report", "wrench", "location",
]
LEVELS = ["green", "yellow", "red", "neutral", "blue"]
PRIORITIES = ["Critical", "High", "Medium", "Normal", "Low"]
PHOTO_MATCH = ["Consistent", "Partly consistent", "Inconsistent"]

# One urgency table for every module. The badge, priority and timeframe always follow the score.
URGENCY = {
    1: {"name": "Very Low", "level": "green", "label": "VERY LOW RISK", "priority": "Low", "timeframe": "Routine maintenance"},
    2: {"name": "Low", "level": "green", "label": "LOW RISK", "priority": "Normal", "timeframe": "Next scheduled maintenance"},
    3: {"name": "Moderate", "level": "yellow", "label": "MODERATE RISK", "priority": "Medium", "timeframe": "Inspect within 1-2 weeks"},
    4: {"name": "High", "level": "red", "label": "HIGH RISK", "priority": "High", "timeframe": "Within 24-72 hours"},
    5: {"name": "Critical", "level": "red", "label": "CRITICAL", "priority": "Critical", "timeframe": "Immediate emergency response"},
}
# "score": this module assigns the urgency. "follow": it uses the upstream score for its badge and action.
# "action": it uses the upstream score for its action only. "": urgency does not apply.
URGENCY_MODE = "score"
URGENCY_GUIDE = """Urgency scale. Use it the same way for every category.
1 - Very Low: minor cosmetic defects or small aesthetic damage. No meaningful impact on public safety or access. Routine maintenance only.
2 - Low: minor deterioration, such as a faded road sign that is still partly visible, or a minor sidewalk crack without significant obstruction. No immediate safety hazard. Can wait for scheduled maintenance.
3 - Moderate: noticeable damage, reduced function or accessibility, or a potential safety concern if left unattended. Needs timely inspection and maintenance.
4 - High: significant damage, a clear risk of accidents or injuries, or a major obstruction to pedestrians or motorists. Needs prompt intervention.
5 - Critical: immediate danger to life or public safety, such as a road collapse, exposed electrical hazards or severely dangerous structural damage. Needs an immediate emergency response.

How to score:
- Weigh: the severity of the actual damage; how likely it is to cause an accident or injury; any immediate danger to pedestrians or motorists; whether it blocks or disrupts public access; how large the affected area is; whether alternative routes or safety measures exist; whether injuries or accidents have been reported.
- Score the condition actually described, not the worst case. Separate potential risks from confirmed hazards.
- Do not assume injuries, accidents or immediate danger without evidence. A statement that no accidents or injuries were reported is evidence.
- Consider whether the item still partly works.
- Public safety infrastructure is not automatically urgent. Keep 4 and 5 for conditions that are genuinely dangerous, and use them when they are.
- In the explanation, do not exaggerate possible consequences."""
URGENCY_TEXT = re.compile(r"\b([1-5])\s*(?:/\s*5\b|[-\u2013]\s*(?:very low|low|moderate|high|critical)\b)", re.I)

# Lists are plain text (one item per line) because some model replies garble JSON arrays.
RESULT_TOOL = {
    "toolSpec": {
        "name": "present_result",
        "description": "Show the assessment as a concise dashboard card.",
        "inputSchema": {
            "json": {
                "type": "object",
                "properties": {
                    "headline_label": {"type": "string", "description": "Short label for the headline, e.g. Recommended department."},
                    "headline": {"type": "string", "description": "The key finding, at most 8 words."},
                    "icon": {"type": "string", "enum": ICONS},
                    "status_level": {"type": "string", "enum": LEVELS, "description": "green = low risk / no duplicate / complete, yellow = moderate / possible / needs evidence, red = high risk / likely duplicate / urgent / incomplete, blue = in progress, neutral = informational."},
                    "status_label": {"type": "string", "description": "Badge text, 1-3 words, upper case."},
                    "score": {"type": "number", "description": "Numeric score if the task has one, otherwise 0."},
                    "score_max": {"type": "number", "description": "Maximum of the score scale, otherwise 0."},
                    "score_label": {"type": "string"},
                    "key_points": {"type": "string", "description": "3-4 short points, one per line."},
                    "action_primary": {"type": "string", "description": "Next recommended action, one sentence, or empty."},
                    "action_priority": {"type": "string", "enum": PRIORITIES + [""]},
                    "action_timeframe": {"type": "string", "description": "Expected response timeframe, or empty."},
                    "action_secondary": {"type": "string", "description": "Other recommendations, one per line, at most 4, or empty."},
                    "details": {"type": "string", "description": "Markdown. Each section starts with a line '### <section title>'."},
                    "photo_match": {"type": "string", "enum": PHOTO_MATCH + ([] if ACCEPTS_IMAGE else [""]), "description": "Does the photo match the written description? Always fill this in when a photo is provided."},
                },
                "required": ["headline_label", "headline", "icon", "status_level", "status_label", "key_points", "details"]
                + (["photo_match"] if ACCEPTS_IMAGE else []),
            }
        },
    }
}

# Short timeout so the Lambda (25 s) answers before API Gateway gives up (29 s).
bedrock = boto3.client(
    "bedrock-runtime",
    config=Config(read_timeout=22, connect_timeout=5, retries={"max_attempts": 1}),
)


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": ALLOWED_ORIGIN,
        },
        "body": json.dumps(body),
    }


def parse_body(event):
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("body must be a JSON object")
    return data


def build_content(data):
    """Return (content blocks, error message). Error message is None when valid."""
    inputs = data.get("inputs")
    if not isinstance(inputs, dict):
        return None, "Missing inputs."

    parts = []
    for key, label in FIELDS:
        value = inputs.get(key)
        if value is None or value == "":
            continue
        if not isinstance(value, str):
            return None, f"{label} must be text."
        if len(value) > MAX_CHARS:
            return None, f"{label} is too long (maximum {MAX_CHARS} characters)."
        if value.strip():
            parts.append(f"{label}:\n{value.strip()}")

    content = []
    image = data.get("image") if ACCEPTS_IMAGE else None
    if image:
        if not isinstance(image, dict):
            return None, "Invalid image."
        fmt = image.get("format")
        if fmt == "jpg":
            fmt = "jpeg"
        if fmt not in IMAGE_FORMATS:
            return None, "Image must be JPEG, PNG, GIF or WebP."
        try:
            raw = base64.b64decode(image.get("data") or "", validate=True)
        except (binascii.Error, ValueError, TypeError):
            return None, "Invalid image data."
        if not raw:
            return None, "Invalid image data."
        if len(raw) > MAX_IMAGE_BYTES:
            return None, "Image is too large (maximum 3 MB)."
        content.append({"image": {"format": fmt, "source": {"bytes": raw}}})

    if ACCEPTS_IMAGE and not content:
        return None, "Please upload a photo of the issue."
    if not parts and not content:
        return None, "Please provide some input."

    text = "\n\n".join(parts) if parts else "No text details were provided."
    content.insert(0, {"text": text})
    return content, None


def clip(value, limit):
    return value.strip()[:limit] if isinstance(value, str) else ""


def to_number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


BULLET = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s*")
HEADING = re.compile(r"^\s*#{2,4}\s+(.+?)\s*#*\s*$")


def to_lines(value, count, limit):
    """Accept text with one item per line, or a list (also a list sent as a JSON string)."""
    if isinstance(value, str) and value.lstrip().startswith("["):
        try:
            value = json.loads(value)
        except ValueError:
            pass
    if isinstance(value, list):
        items = [x for x in value if isinstance(x, str)]
    elif isinstance(value, str):
        items = [BULLET.sub("", line) for line in value.splitlines()]
    else:
        items = []
    return [v for v in (clip_words(x, limit) for x in items) if v][:count]


def clip_words(value, limit):
    """Shorten at a word boundary and mark the cut, so points never stop mid-word."""
    text = clip(value, 100000)
    if len(text) <= limit:
        return text
    cut = text[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return cut + "\u2026"


def to_sections(value):
    """Split markdown into collapsible sections at '### Title' lines."""
    if isinstance(value, list):  # older list-of-objects shape
        value = "\n".join(
            f"### {x.get('title', 'Details')}\n{x.get('markdown', '')}" for x in value if isinstance(x, dict)
        )
    text = value if isinstance(value, str) else ""
    sections, title, body = [], None, []

    def flush():
        if title and "\n".join(body).strip():
            sections.append({"title": clip(title, 80), "markdown": clip("\n".join(body), 3000)})

    for line in text.splitlines():
        match = HEADING.match(line)
        if match:
            flush()
            title, body = match.group(1), []
        else:
            body.append(line)
    flush()
    if not sections and text.strip():
        sections.append({"title": "View Details", "markdown": clip(text, 3000)})
    return sections[:5]


def normalize(raw):
    """Validate the model's card. Returns None if it is unusable."""
    if not isinstance(raw, dict):
        return None
    headline = clip(raw.get("headline"), 160)
    if not headline:
        return None
    card = {
        "headline_label": clip(raw.get("headline_label"), 60) or DEFAULT_LABEL,
        "headline": headline,
        "icon": raw.get("icon") if raw.get("icon") in ICONS else DEFAULT_ICON,
        "status_level": raw.get("status_level") if raw.get("status_level") in LEVELS else "neutral",
        "status_label": clip(raw.get("status_label"), 60),
        "key_points": to_lines(raw.get("key_points"), 4, 240),
        "action_primary": clip(raw.get("action_primary"), 300),
        "action_priority": raw.get("action_priority") if raw.get("action_priority") in PRIORITIES else "",
        "action_timeframe": clip(raw.get("action_timeframe"), 80),
        "action_secondary": to_lines(raw.get("action_secondary"), 4, 240),
        "details": to_sections(raw.get("details")),
        "photo_match": raw.get("photo_match") if ACCEPTS_IMAGE and raw.get("photo_match") in PHOTO_MATCH else "",
    }
    score, score_max = to_number(raw.get("score")), to_number(raw.get("score_max"))
    if 0 < score_max <= 10 and 0 < score <= score_max:
        card["score"] = int(score) if score.is_integer() else round(score, 1)
        card["score_max"] = int(score_max)
        card["score_label"] = clip(raw.get("score_label"), 40)
    return card


def parse_urgency(text):
    """Find an urgency score such as '2 - Low' or '2/5' in text."""
    if not isinstance(text, str):
        return None
    match = URGENCY_TEXT.search(text)
    return int(match.group(1)) if match else None


def apply_urgency(card, inputs):
    """Make the badge, priority and timeframe match the urgency score, so all modules agree."""
    if URGENCY_MODE == "score":
        n = card.get("score")
        n = int(round(n)) if isinstance(n, (int, float)) else parse_urgency(card["headline"])
        if not n or not 1 <= n <= 5:
            return card
        u = URGENCY[n]
        card.update({"headline": f"{n} - {u['name']}", "score": n, "score_max": 5, "score_label": "Urgency",
                     "status_level": u["level"], "status_label": u["label"]})
    elif URGENCY_MODE in ("follow", "action"):
        n = parse_urgency(inputs.get("urgency_score"))
        if not n:
            return card
        u = URGENCY[n]
        if URGENCY_MODE == "follow":
            card["status_level"], card["status_label"] = u["level"], u["label"]
            if "score" in card:
                card.update({"score": n, "score_max": 5, "score_label": "Urgency"})
    else:
        return card
    if card["action_primary"]:
        card["action_priority"], card["action_timeframe"] = u["priority"], u["timeframe"]
    return card


def card_to_text(card):
    """Plain markdown version, used for Copy and as input to other widgets."""
    lines = [f"**{card['headline_label']}:** {card['headline']}"]
    if card["status_label"]:
        lines.append(f"**Status:** {card['status_label']}")
    if card.get("photo_match"):
        lines.append(f"**Photo vs description:** {card['photo_match']}")
    if "score" in card:
        lines.append(f"**{card.get('score_label') or 'Score'}:** {card['score']}/{card['score_max']}")
    if card["key_points"]:
        lines.append("")
        lines += [f"- {p}" for p in card["key_points"]]
    if card["action_primary"]:
        extra = ", ".join(x for x in (
            card["action_priority"] and f"Priority: {card['action_priority']}",
            card["action_timeframe"] and f"Timeframe: {card['action_timeframe']}",
        ) if x)
        lines += ["", f"**Next action:** {card['action_primary']}" + (f" ({extra})" if extra else "")]
        lines += [f"- {s}" for s in card["action_secondary"]]
    for d in card["details"]:
        lines += ["", f"### {d['title']}", d["markdown"]]
    return "\n".join(lines)


def ask_model(content):
    response = bedrock.converse(
        modelId=MODEL_ID,
        system=[{"text": SYSTEM_PROMPT + ("\n\n" + URGENCY_GUIDE if URGENCY_GUIDE else "") + "\n\n" + OUTPUT_RULES}],
        messages=[{"role": "user", "content": content}],
        inferenceConfig={"maxTokens": 1024},
        toolConfig={"tools": [RESULT_TOOL], "toolChoice": {"tool": {"name": "present_result"}}},
    )
    blocks = response["output"]["message"]["content"]
    raw, plain = None, []
    for block in blocks:
        if "toolUse" in block and raw is None:
            raw = block["toolUse"].get("input")
        elif "text" in block:
            plain.append(block["text"])
    return raw, "".join(plain).strip(), response.get("stopReason")


def handler(event, context):
    try:
        data = parse_body(event)
    except Exception:
        logger.warning("Invalid request body", exc_info=True)
        return respond(400, {"message": "Invalid request."})

    content, error = build_content(data)
    if error:
        return respond(400, {"message": error})

    try:
        # Retry once if the card has no key points and there is time left.
        for attempt in range(2):
            raw, text, stop_reason = ask_model(content)
            card = normalize(raw)
            if (card and card["key_points"]) or attempt == 1 or context.get_remaining_time_in_millis() < 12000:
                break
            logger.warning("Incomplete card, retrying. stopReason=%s field types=%s", stop_reason,
                           {k: type(v).__name__ for k, v in raw.items()} if isinstance(raw, dict) else type(raw).__name__)
        if card:
            card = apply_urgency(card, data.get("inputs") or {})
        if card and REQUIRED_NOTICE and not any("demo" in d["title"].lower() for d in card["details"]):
            card["details"].append({"title": "About This Demo", "markdown": REQUIRED_NOTICE})
        if card:
            return respond(200, {"text": card_to_text(card), "card": card})
        if text:
            return respond(200, {"text": text})
        logger.error("No usable model output, stopReason=%s", stop_reason)
        return respond(502, {"message": "The AI answer was incomplete. Please try again."})
    except ClientError as err:
        code = err.response.get("Error", {}).get("Code", "")
        logger.error("Bedrock ClientError: %s", err, exc_info=True)
        if code == "ThrottlingException":
            return respond(429, {"message": "The AI service is busy. Please try again shortly."})
        return respond(502, {"message": "The AI request failed. Please try again."})
    except Exception:
        logger.exception("Unexpected error")
        return respond(500, {"message": "Something went wrong. Please try again."})
