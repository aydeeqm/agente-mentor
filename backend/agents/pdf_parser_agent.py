"""
Agent 1 – PDF Parser

Input  : state["pdf_path"]
Output : state["cv_text"]
"""

from __future__ import annotations

from typing import Any, Dict

from services.pdf_service import extract_text_from_pdf
from utils.logger import logger


def pdf_parser_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """
    LangGraph node: extract raw text from a PDF file.

    Updates state with:
      - cv_text        : extracted and cleaned text
      - current_step   : "pdf_parser"
      - errors         : list (appended on failure)
    """
    session_id = state.get("session_id", "?")
    logger.info(f"[PDFParser] Iniciando extracción para session {session_id}")

    pdf_path: str = state.get("pdf_path", "")
    errors: list = list(state.get("errors", []))

    if not pdf_path:
        error_msg = "pdf_path no está presente en el estado."
        logger.error(f"[PDFParser] {error_msg}")
        errors.append(error_msg)
        return {
            "cv_text": "",
            "errors": errors,
            "current_step": "pdf_parser",
        }

    try:
        cv_text = extract_text_from_pdf(pdf_path)
        logger.info(f"[PDFParser] Extracción exitosa: {len(cv_text)} caracteres.")
        return {
            "cv_text": cv_text,
            "errors": errors,
            "current_step": "pdf_parser",
        }
    except Exception as exc:
        error_msg = f"PDF extraction failed: {exc}"
        logger.error(f"[PDFParser] {error_msg}")
        errors.append(error_msg)
        return {
            "cv_text": "",
            "errors": errors,
            "current_step": "pdf_parser",
        }
