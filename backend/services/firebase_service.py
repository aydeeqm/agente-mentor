"""
Firebase Realtime Database service – REST API mode.

Usa la API REST de Firebase Realtime Database directamente con httpx.
No requiere Service Account. Solo necesita FIREBASE_DATABASE_URL en .env.

Reglas de Firebase para desarrollo (Firebase Console → Realtime Database → Reglas):
  { "rules": { ".read": true, ".write": true } }
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any, Dict, List, Optional

import httpx

from config.settings import settings
from utils.logger import logger


@lru_cache(maxsize=1)
def _get_db_url() -> str:
    url = settings.firebase_database_url.rstrip("/")
    if not url:
        raise ValueError("FIREBASE_DATABASE_URL no está configurado en .env")
    return url


def test_connection() -> bool:
    """
    Verifica la conectividad con Firebase leyendo la raíz del proyecto.
    Retorna True si la conexión es exitosa, False en caso contrario.
    """
    try:
        url = f"{_get_db_url()}/.json?shallow=true"
        resp = httpx.get(url, timeout=8)
        if resp.status_code == 200:
            logger.info(f"[Firebase] Conexión OK → {_get_db_url()}")
            return True
        elif resp.status_code == 401:
            logger.error(
                "[Firebase] Error 401 – No autorizado. "
                "Verifica las reglas de la DB: { \"rules\": { \".read\": true, \".write\": true } }"
            )
        elif resp.status_code == 403:
            logger.error(
                "[Firebase] Error 403 – Acceso denegado. "
                "Ve a Firebase Console → Realtime Database → Reglas y permite lectura/escritura."
            )
        else:
            logger.error(f"[Firebase] Respuesta inesperada HTTP {resp.status_code}: {resp.text[:200]}")
        return False
    except httpx.ConnectError:
        logger.error(f"[Firebase] No se pudo conectar a {_get_db_url()} – verifica FIREBASE_DATABASE_URL")
        return False
    except Exception as exc:
        logger.error(f"[Firebase] Error de conexión: {exc}")
        return False


def _get(path: str) -> Optional[Any]:
    """GET /{path}.json → retorna el dato o None."""
    url = f"{_get_db_url()}/{path}.json"
    try:
        resp = httpx.get(url, timeout=10)
        if resp.status_code == 401:
            logger.error(f"[Firebase] GET 401 – sin permiso de lectura en '{path}'")
            return None
        if resp.status_code == 403:
            logger.error(f"[Firebase] GET 403 – acceso denegado en '{path}'. Ajusta las reglas.")
            return None
        resp.raise_for_status()
        return resp.json()
    except httpx.HTTPStatusError as exc:
        logger.error(f"[Firebase] GET error HTTP {exc.response.status_code} [{path}]: {exc.response.text[:200]}")
        return None
    except Exception as exc:
        logger.error(f"[Firebase] GET excepción [{path}]: {exc}")
        return None


def _put(path: str, data: Any) -> bool:
    """PUT /{path}.json → escribe/reemplaza el nodo."""
    url = f"{_get_db_url()}/{path}.json"
    try:
        resp = httpx.put(
            url,
            content=json.dumps(data, ensure_ascii=False),
            timeout=10,
            headers={"Content-Type": "application/json"},
        )
        if resp.status_code == 401:
            logger.error(f"[Firebase] PUT 401 – sin permiso de escritura en '{path}'. Ajusta las reglas.")
            return False
        if resp.status_code == 403:
            logger.error(f"[Firebase] PUT 403 – acceso denegado en '{path}'. Ajusta las reglas.")
            return False
        resp.raise_for_status()
        return True
    except httpx.HTTPStatusError as exc:
        logger.error(f"[Firebase] PUT error HTTP {exc.response.status_code} [{path}]: {exc.response.text[:200]}")
        return False
    except Exception as exc:
        logger.error(f"[Firebase] PUT excepción [{path}]: {exc}")
        return False


# ── Courses ───────────────────────────────────────────────────────────────────

def get_all_courses() -> List[Dict[str, Any]]:
    """Retorna todos los cursos de Firebase como lista de dicts."""
    data = _get("courses")
    if not data or not isinstance(data, dict):
        logger.warning("[Firebase] No se encontraron cursos en la base de datos.")
        return []

    courses = []
    for course_id, course_data in data.items():
        if isinstance(course_data, dict):
            course_data["id"] = course_id
            courses.append(course_data)

    logger.info(f"[Firebase] {len(courses)} cursos obtenidos.")
    return courses


def get_course_by_id(course_id: str) -> Optional[Dict[str, Any]]:
    data = _get(f"courses/{course_id}")
    if data and isinstance(data, dict):
        data["id"] = course_id
    return data


def upsert_course(course_id: str, data: Dict[str, Any]) -> bool:
    """
    Crea o reemplaza un curso en Firebase.
    Retorna True si tuvo éxito, False si falló (sin lanzar excepción).
    """
    ok = _put(f"courses/{course_id}", data)
    if ok:
        logger.debug(f"[Firebase] Curso '{course_id}' guardado correctamente.")
    else:
        logger.warning(f"[Firebase] No se pudo guardar el curso '{course_id}'.")
    return ok


# ── Learning Paths ────────────────────────────────────────────────────────────

def save_learning_path(session_id: str, data: Dict[str, Any]) -> None:
    ok = _put(f"learning_paths/{session_id}", data)
    if ok:
        logger.info(f"[Firebase] Learning path guardado (session={session_id}).")
    else:
        raise RuntimeError(f"No se pudo guardar el learning path para session '{session_id}'.")


def get_learning_path(session_id: str) -> Optional[Dict[str, Any]]:
    return _get(f"learning_paths/{session_id}")
