"""Correo: de dónde se lee el PIN (Outlook/Graph o IMAP) y envío por Outlook (Graph)."""

import base64
import re

import requests

from . import crypto
from .msal_session import MsalConfig, SessionStore, get_access_token
from .pin_imap import LectorPinImap
from .pin_reader import PinProvider, get_latest_pin

RE_CORREO = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


def pin_provider(store: SessionStore, msal_cfg: MsalConfig, sesion_id: int, logger=print):
    s = store.get_raw(sesion_id)
    if not s:
        raise RuntimeError(f"La sesión de correo {sesion_id} no existe.")
    if s["tipo"] == "mail":
        return LectorPinImap(s["imap_host"], s["correo"], crypto.descifrar(s["imap_clave"]),
                             puerto=s["imap_puerto"], remitente=s["remitente"],
                             carpeta=s["carpeta"], logger=logger)
    return PinProvider(lambda: get_access_token(store, msal_cfg, sesion_id),
                       s["carpeta"], s["remitente"], logger=logger)


def ultimo_pin(store: SessionStore, msal_cfg: MsalConfig, sesion_id: int) -> dict | None:
    s = store.get_raw(sesion_id)
    if not s:
        raise RuntimeError("La sesión no existe.")
    if s["tipo"] == "mail":
        return pin_provider(store, msal_cfg, sesion_id).ultimo_pin()
    return get_latest_pin(get_access_token(store, msal_cfg, sesion_id), s["carpeta"], s["remitente"])


def lista_correos(texto: str | None) -> list[str]:
    return [c for c in (x.strip() for x in re.split(r"[,;\s]+", texto or "")) if c]


def validar_lista(texto: str | None, campo: str) -> str | None:
    lista = lista_correos(texto)
    malos = [d for d in lista if not RE_CORREO.match(d)]
    if malos:
        raise ValueError(f"Correos inválidos en {campo}: {', '.join(malos)}")
    return ", ".join(lista) or None


def enviar_outlook(store: SessionStore, msal_cfg: MsalConfig, sesion_id: int, asunto: str, html: str,
                   destinatarios: str, cc: str | None = None, cco: str | None = None,
                   adjuntos: list[tuple[str, bytes, str]] | None = None) -> None:
    """Graph /me/sendMail con una sesión Outlook guardada (queda en sus Elementos enviados).

    adjuntos: [(nombre, contenido, content_type)], pequeños (Graph acepta hasta ~3 MB por este medio).
    """
    s = store.get_raw(sesion_id) if sesion_id else None
    if not s or s["tipo"] != "outlook":
        raise ValueError("Elige una cuenta Outlook con sesión iniciada para enviar el correo.")
    para = lista_correos(destinatarios)
    if not para:
        raise ValueError("No hay destinatarios (Para).")
    token = get_access_token(store, msal_cfg, sesion_id)
    dirs = lambda xs: [{"emailAddress": {"address": d}} for d in xs]  # noqa: E731
    mensaje = {"subject": asunto, "body": {"contentType": "HTML", "content": html},
               "toRecipients": dirs(para), "ccRecipients": dirs(lista_correos(cc)),
               "bccRecipients": dirs(lista_correos(cco))}
    if adjuntos:
        mensaje["attachments"] = [{"@odata.type": "#microsoft.graph.fileAttachment", "name": nombre,
                                   "contentType": tipo, "contentBytes": base64.b64encode(datos).decode()}
                                  for nombre, datos, tipo in adjuntos]
    r = requests.post(
        "https://graph.microsoft.com/v1.0/me/sendMail",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": mensaje, "saveToSentItems": True},
        timeout=60,
    )
    if r.status_code != 202:
        try:
            detalle = r.json().get("error", {}).get("message", r.text)
        except ValueError:
            detalle = r.text
        raise RuntimeError(f"Outlook rechazó el envío (HTTP {r.status_code}): {detalle[:300]}")
