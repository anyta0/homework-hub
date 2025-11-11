import json
import re
import datetime as dt
from typing import Dict, Any, Optional, List

import os
import ollama
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# =====================================================
#              LOAD RESUMES (EXISTING)
# =====================================================

RESUME_PATH = os.path.join(os.path.dirname(__file__), "resumes.json")

with open(RESUME_PATH, "r", encoding="utf-8") as f:
    RESUMES: List[Dict[str, Any]] = json.load(f)


def get_resume_by_name(name: str) -> Dict[str, Any]:
    """
    Look up a resume by the 'name' field (case-insensitive).
    Used by /ai-hint when the frontend passes resume_name.
    """
    for resume in RESUMES:
        if resume.get("name", "").lower() == name.lower():
            return resume
    raise ValueError(f"Name not found: {name}")


# =====================================================
#         PROMPT HELPERS FOR AI HINTS (EXISTING)
# =====================================================

FEW_SHOT_JSON = """{
  "hints": [
    "Open with a recent example that shows impact.",
    "Name the skill used (e.g., coordination, empathy).",
    "Add one number to quantify results.",
    "Link relocation to adaptability and reliability."
  ],
  "rationale": "Concise, resume-grounded nudges that keep responses short and confident."
}"""


def build_system_prompt() -> str:
    return (
        "You are an AI mentor assistant. Given a homework question, a military spouse's resume (JSON), "
        "and optional mentor notes, generate 3–5 short, specific hints (under 20 words each) that help "
        "the spouse answer the homework effectively. Do not write the full answer. Focus on their actual "
        "skills/experiences, transferable strengths, and confidence-building. "
        "Return STRICT JSON with keys 'hints' (array of strings) and 'rationale' (string). "
        "DO NOT include markdown, code fences, labels, or any extra prose—JSON ONLY."
    )


def summarize_resume_for_prompt(resume_json: Dict[str, Any]) -> str:
    name = resume_json.get("name") or "Unknown Spouse"
    summary = resume_json.get("summary", "")
    skills = ", ".join(resume_json.get("skills", []))

    exp_lines = []
    for experience in resume_json.get("experience", [])[:5]:
        role = experience.get("role") or experience.get("title") or ""
        org = experience.get("organization") or experience.get("company") or ""
        bullets = experience.get("bullets") or experience.get("highlights") or []
        bullet_one = bullets[0] if bullets else ""
        exp_lines.append(f"- {role} @ {org}: {bullet_one}")
    exp_text = "\n".join(exp_lines)

    edu_lines = []
    for education in resume_json.get("education", [])[:2]:
        school = education.get("school") or education.get("institution") or ""
        degree = education.get("degree") or education.get("degree") or ""
        edu_lines.append(f"- {degree} — {school}")
    edu_text = "\n".join(edu_lines)

    certs = ", ".join(resume_json.get("certifications", [])[:5])

    return f"""
Name: {name}
Summary: {summary}
Skills: {skills}
Recent Experience:
{exp_text}
Education:
{edu_text}
Certifications: {certs}
"""


def build_user_prompt(
    question: str,
    resume_json: Dict[str, Any],
    meeting_notes: Optional[str],
) -> str:
    resume_snippet = summarize_resume_for_prompt(resume_json)
    notes = meeting_notes or "(none)"
    return f"""
QUESTION:
{question}

RESUME (JSON summarized):
{resume_snippet}

MENTOR NOTES:
{notes}

RESPONSE SHAPE (EXAMPLE — ADAPT CONTENT, KEEP SHAPE):
{FEW_SHOT_JSON}

NOW RETURN JSON ONLY (NO MARKDOWN, NO CODE FENCES).
"""


def _extract_json(text: str) -> dict:
    """
    Try to rescue JSON if the model accidentally wraps it in code fences
    or adds extra text. Returns a dict with hints/rationale.
    """
    cleaned = re.sub(
        r"^```[a-zA-Z0-9]*\s*|\s*```$",
        "",
        text.strip(),
        flags=re.MULTILINE,
    )
    cleaned = cleaned.replace("“", '"').replace("”", '"').replace("’", "'")
    cleaned = re.sub(r"^[A-Za-z\s:;-]*\{", "{", cleaned, flags=re.DOTALL)

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidate = cleaned[start : end + 1]
        try:
            return json.loads(candidate)
        except Exception:
            pass

    try:
        return json.loads(cleaned)
    except Exception:
        return {
            "hints": [],
            "rationale": "Model returned non-JSON; used repaired raw.",
        }


def get_ai_hint(
    question: str,
    resume: Dict[str, Any],
    meeting_notes: Optional[str],
    model: str = "phi4:14b",
) -> Dict[str, Any]:
    system_prompt = build_system_prompt()
    user_prompt = build_user_prompt(question, resume, meeting_notes)

    response = ollama.chat(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        options={"temperature": 0.1, "num_predict": 400},
    )

    raw = response.get("message", {}).get("content", "{}")
    try:
        data = json.loads(raw)
    except Exception:
        data = _extract_json(raw)

    data.setdefault("hints", [])
    data.setdefault("rationale", "")
    data["used_model"] = model
    data["timestamp_utc"] = dt.datetime.now(dt.timezone.utc).isoformat()
    return data


# =====================================================
#                 FASTAPI APP SETUP
# =====================================================

app = FastAPI(title="Homework AI + Mentor Matching API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "*",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)


class HintReq(BaseModel):
    question: str
    resume_name: Optional[str] = None
    resume_json: Optional[Dict[str, Any]] = None
    meeting_notes: Optional[str] = None
    model: str = "phi4:14b"


@app.get("/resumes")
def list_resumes():
    """Return the list of available resume names."""
    return [resume.get("name", "") for resume in RESUMES]


@app.post("/ai-hint")
def ai_hint(req: HintReq):
    """
    Given a question + a resume (by name or raw JSON), return AI-generated hints.
    This is the endpoint your teammate is already using.
    """
    if req.resume_json:
        resume = req.resume_json
    elif req.resume_name:
        resume = get_resume_by_name(req.resume_name)
    else:
        return {"error": "Provide resume_name or resume_json"}

    return get_ai_hint(req.question, resume, req.meeting_notes, req.model)


# =====================================================
#               MENTOR MATCHING (NEW)
# =====================================================


class MatchProfile(BaseModel):
    backgroundTags: List[str] = []
    goals: List[str] = []
    preferredSupport: List[str] = []
    traits: Optional[str] = ""
    connectionPref: Optional[str] = ""
    milSpouseYears: Optional[str] = ""


class Mentor(BaseModel):
    id: int
    name: str
    title: str
    bio: str
    tags: List[str]
    experienceTags: List[str]
    supportedGoals: List[str]
    supportStyles: List[str]
    matchPercent: Optional[int] = None
    matchReason: Optional[str] = None


class MentorMatchReq(BaseModel):
    matchProfile: MatchProfile


class MentorMatchResp(BaseModel):
    matches: List[Mentor]


BASE_MENTORS: List[Mentor] = [
    Mentor(
        id=1,
        name="Lauren R.",
        title="Telehealth RN • Compact-State Mentor",
        bio=(
            "RN with 8+ years in telehealth and compact-licensure states. "
            "Helps spouses navigate remote nursing roles and licensing."
        ),
        tags=["Nursing", "Telehealth", "Compact License"],
        experienceTags=["nurse", "telehealth", "compact license"],
        supportedGoals=["telehealth role", "remote work", "license portability"],
        supportStyles=["quick tips", "structured guidance"],
    ),
    Mentor(
        id=2,
        name="Sam P.",
        title="Senior Project Manager • DoD & Remote Teams",
        bio=(
            "Project manager in a DoD-adjacent org. Mentors military spouses "
            "breaking into PM roles and remote-friendly organizations."
        ),
        tags=["Project Management", "DoD", "Remote Work"],
        experienceTags=["project manager", "dod contractor", "remote work"],
        supportedGoals=["project management role", "remote work", "networking"],
        supportStyles=["structured guidance", "goal-setting"],
    ),
    Mentor(
        id=3,
        name="Ms. Carter",
        title="K–5 Teacher • License Portability Guide",
        bio=(
            "Teacher who has moved across states 4+ times. Helps spouses navigate "
            "license reciprocity, subs, and tutoring options."
        ),
        tags=["Teaching", "License Reciprocity", "Public Schools"],
        experienceTags=["teacher", "license portability", "public-school"],
        supportedGoals=["teaching role", "license reciprocity", "flexible schedule"],
        supportStyles=["emotional support", "quick tips"],
    ),
    Mentor(
        id=4,
        name="Alex G.",
        title="Instructional Coach • Career Growth",
        bio=(
            "Former classroom teacher turned instructional coach. Great for "
            "experienced educators wanting leadership or coaching roles."
        ),
        tags=["Instructional Coaching", "Leadership", "Education"],
        experienceTags=["teacher", "experienced"],
        supportedGoals=["teaching role", "student impact", "career growth"],
        supportStyles=["peer mentoring", "light structure"],
    ),
]


def build_mentor_matches(user: MatchProfile, mentors: List[Mentor]) -> List[Mentor]:
    total_possible = (
        len(user.goals)
        + len(user.backgroundTags)
        + len(user.preferredSupport)
        or 1
    )

    results: List[Mentor] = []

    for mentor in mentors:
        goal_overlap = [g for g in mentor.supportedGoals if g in user.goals]
        background_overlap = [t for t in mentor.experienceTags if t in user.backgroundTags]
        style_overlap = [s for s in mentor.supportStyles if s in user.preferredSupport]

        total_matches = len(goal_overlap) + len(background_overlap) + len(style_overlap)
        match_percent = max(1, min(99, round((total_matches / total_possible) * 100)))

        reasons: List[str] = []
        if goal_overlap:
            reasons.append(
                f"Strong overlap on <strong>goals</strong> like {', '.join(goal_overlap)}."
            )
        if background_overlap:
            reasons.append(
                f"Shares experience with <strong>{', '.join(background_overlap)}</strong>."
            )
        if style_overlap:
            reasons.append(
                f"Mentorship style matches your preference for <strong>{', '.join(style_overlap)}.</strong>"
            )

        mentor_copy = mentor.model_copy()
        mentor_copy.matchPercent = match_percent
        mentor_copy.matchReason = " ".join(reasons)
        results.append(mentor_copy)

    results.sort(key=lambda m: m.matchPercent or 0, reverse=True)
    return results


@app.post("/mentor-matches", response_model=MentorMatchResp)
def mentor_matches(req: MentorMatchReq):
    matches = build_mentor_matches(req.matchProfile, BASE_MENTORS)
    return MentorMatchResp(matches=matches)


__all__ = ["app"]
