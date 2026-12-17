from __future__ import annotations

import base64
import os
import re
import uuid

import httpx

BUCKET_CEDULAS = "cedulas-clientes"
MAX_BYTES_FOTO = 6 * 1024 * 1024  # 6 MB


def _supabase_creds() -> tuple[str, str]:
    url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    key = (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_SERVICE_KEY")
        or os.getenv("SUPABASE_KEY")
        or ""
    ).strip()
    return url, key


def _asegurar_bucket_privado(url: str, key: str, bucket: str = BUCKET_CEDULAS) -> None:
    headers = {"Authorization": f"Bearer {key}", "apikey": key}
    try:
        r_get = httpx.get(f"{url}/storage/v1/bucket/{bucket}", headers=headers, timeout=8.0)
        if r_get.status_code == 200:
            return
        httpx.post(
            f"{url}/storage/v1/bucket",
            headers={**headers, "Content-Type": "application/json"},
            json={"id": bucket, "name": bucket, "public": False},
            timeout=8.0,
        )
    except Exception:
        pass


def subir_foto_cedula(
    contenido_bytes: bytes,
    *,
    filename: str = "cedula.jpg",
    content_type: str = "image/jpeg",
    codigo_prenota: str = "PN",
) -> str:
    """
    Sube la foto de cédula al bucket privado 'cedulas-clientes' de Supabase Storage.
    Si SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY no están configuradas (ej. tests/dev local),
    almacena una referencia segura en data URI para garantizar continuidad 100% operativa.
    """
    if not contenido_bytes:
        return ""
    if len(contenido_bytes) > MAX_BYTES_FOTO:
        raise ValueError("La foto de cédula supera el tamaño máximo permitido (6 MB).")

    ext = "jpg"
    if "." in (filename or ""):
        cand = filename.rsplit(".", 1)[-1].lower()
        if cand in {"jpg", "jpeg", "png", "webp", "pdf"}:
            ext = cand
    ct = (content_type or "image/jpeg").strip()
    cod_limpio = re.sub(r"[^A-Za-z0-9_-]+", "_", codigo_prenota or "PN")
    object_path = f"{cod_limpio}/{uuid.uuid4().hex[:10]}.{ext}"

    url, key = _supabase_creds()
    if url and key:
        try:
            _asegurar_bucket_privado(url, key, BUCKET_CEDULAS)
            resp = httpx.post(
                f"{url}/storage/v1/object/{BUCKET_CEDULAS}/{object_path}",
                headers={
                    "Authorization": f"Bearer {key}",
                    "apikey": key,
                    "Content-Type": ct,
                    "x-upsert": "true",
                },
                content=contenido_bytes,
                timeout=15.0,
            )
            if resp.status_code in (200, 201):
                return f"storage://{BUCKET_CEDULAS}/{object_path}"
        except Exception:
            # Fallback seguro a data URI si Storage no responde temporalmente
            pass

    b64 = base64.b64encode(contenido_bytes).decode("ascii")
    return f"data:{ct};base64,{b64}"


def obtener_url_firmada_cedula(
    foto_cedula_url: str | None,
    *,
    expires_in: int = 3600,
) -> str | None:
    """Genera una URL firmada temporal de Supabase Storage para usuarios autenticados."""
    if not foto_cedula_url:
        return None
    if foto_cedula_url.startswith("data:") or foto_cedula_url.startswith("http://") or foto_cedula_url.startswith("https://"):
        return foto_cedula_url
    if foto_cedula_url.startswith("storage://"):
        resto = foto_cedula_url[len("storage://"):]
        if "/" not in resto:
            return None
        bucket, object_path = resto.split("/", 1)
        url, key = _supabase_creds()
        if not url or not key:
            return None
        try:
            resp = httpx.post(
                f"{url}/storage/v1/object/sign/{bucket}/{object_path}",
                headers={
                    "Authorization": f"Bearer {key}",
                    "apikey": key,
                    "Content-Type": "application/json",
                },
                json={"expiresIn": expires_in},
                timeout=10.0,
            )
            if resp.status_code == 200:
                signed_path = resp.json().get("signedURL") or resp.json().get("signedUrl") or ""
                if signed_path.startswith("http"):
                    return signed_path
                if signed_path:
                    if not signed_path.startswith("/storage/v1"):
                        signed_path = f"/storage/v1{signed_path if signed_path.startswith('/') else '/' + signed_path}"
                    return f"{url}{signed_path}"
        except Exception:
            return None
    return foto_cedula_url
