"""
Agent 2 – Skill Extraction

Input  : state["cv_text"]
Output : state["current_skills"], state["suggested_skills"],
         state["seniority_level"], state["candidate_name"],
         state["years_total_experience"], state["profile_summary"]
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict

from langchain_core.messages import HumanMessage, SystemMessage
from tenacity import retry, stop_after_attempt, wait_exponential

from prompts.skill_extraction import SKILL_EXTRACTION_HUMAN, SKILL_EXTRACTION_SYSTEM
from services.llm_service import get_llm
from utils.logger import logger


def _parse_llm_json(raw: str) -> dict:
    """Extract the first JSON object from an LLM response string."""
    raw = re.sub(r"```(?:json)?", "", raw).strip()
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        raise ValueError("No se encontró un objeto JSON en la respuesta del LLM.")
    return json.loads(match.group())


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    reraise=True,
)
def _call_llm(cv_text: str) -> dict:
    llm = get_llm()
    messages = [
        SystemMessage(content=SKILL_EXTRACTION_SYSTEM),
        HumanMessage(content=SKILL_EXTRACTION_HUMAN.format(cv_text=cv_text)),
    ]
    response = llm.invoke(messages)
    return _parse_llm_json(response.content)


def skill_extraction_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """LangGraph node: extract skills from CV text via LLM."""
    session_id = state.get("session_id", "?")
    logger.info(f"[SkillExtractor] Iniciando para session {session_id}")

    cv_text: str = state.get("cv_text", "")
    errors: list = list(state.get("errors", []))

    if not cv_text.strip():
        error_msg = "cv_text está vacío – no se pueden extraer habilidades."
        logger.error(f"[SkillExtractor] {error_msg}")
        errors.append(error_msg)
        return {
            "current_skills": [],
            "suggested_skills": [],
            "seniority_level": "unknown",
            "candidate_name": None,
            "years_total_experience": None,
            "profile_summary": "",
            "errors": errors,
            "current_step": "skill_extractor",
        }

    try:
        result = _call_llm(cv_text)
        n_skills = len(result.get("current_skills", []))
        n_suggested = len(result.get("suggested_skills", []))
        seniority = result.get("seniority_level", "unknown")
        logger.info(
            f"[SkillExtractor] {n_skills} habilidades actuales, "
            f"{n_suggested} sugeridas. Seniority: {seniority}"
        )
        return {
            "candidate_name": result.get("candidate_name"),
            "seniority_level": seniority,
            "years_total_experience": result.get("years_total_experience"),
            "current_skills": result.get("current_skills", []),
            "suggested_skills": result.get("suggested_skills", []),
            "profile_summary": result.get("summary", ""),
            "errors": errors,
            "current_step": "skill_extractor",
        }
    except Exception as exc:
        error_msg = f"LLM skill extraction falló: {exc}"
        logger.error(f"[SkillExtractor] {error_msg}")
        errors.append(error_msg)
        return {
            "current_skills": [],
            "suggested_skills": [],
            "seniority_level": "unknown",
            "candidate_name": None,
            "years_total_experience": None,
            "profile_summary": "",
            "errors": errors,
            "current_step": "skill_extractor",
        }
