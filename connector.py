"""Connecteur communautaire Odoo <-> RylnaOS — exemple de reference.

Ecoute le webhook sortant RylnaOS "facture.paid", verifie sa signature,
recupere la facture + le patient via l'API REST RylnaOS (cle API), puis
pousse la facture vers Odoo (account.move) via XML-RPC, avec le patient
cree/retrouve comme contact (res.partner).

Module autonome : ne fait pas partie du code source de RylnaOS, ne
necessite aucun acces privilegie — uniquement l'API publique deja
documentee (cle API REST + webhooks sortants signes). Voir README.md.
"""
from __future__ import annotations
import hashlib
import hmac
import os
import xmlrpc.client

import requests
from flask import Flask, request, jsonify

RYLNAOS_API_URL = os.environ.get("RYLNAOS_API_URL", "").rstrip("/")
RYLNAOS_API_KEY = os.environ.get("RYLNAOS_API_KEY", "")
RYLNAOS_WEBHOOK_SECRET = os.environ.get("RYLNAOS_WEBHOOK_SECRET", "")

ODOO_URL = os.environ.get("ODOO_URL", "").rstrip("/")
ODOO_DB = os.environ.get("ODOO_DB", "")
ODOO_LOGIN = os.environ.get("ODOO_LOGIN", "")
ODOO_API_KEY = os.environ.get("ODOO_API_KEY", "")

app = Flask(__name__)


def _verifier_signature(body: bytes, signature_header: str) -> bool:
    """Le header X-RylnaOS-Signature est de la forme "sha256=<hex>",
    calcule par RylnaOS avec HMAC-SHA256(secret_du_webhook, corps_json)."""
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    attendu = hmac.new(RYLNAOS_WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    recu = signature_header.split("=", 1)[1]
    return hmac.compare_digest(attendu, recu)


def _rylnaos_get(path: str) -> dict:
    r = requests.get(
        f"{RYLNAOS_API_URL}/api/v1{path}",
        headers={"Authorization": f"Bearer {RYLNAOS_API_KEY}"},
        timeout=10,
    )
    r.raise_for_status()
    return r.json()


def _connexion_odoo():
    common = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/common")
    uid = common.authenticate(ODOO_DB, ODOO_LOGIN, ODOO_API_KEY, {})
    if not uid:
        raise RuntimeError("Authentification Odoo refusee — verifiez ODOO_* dans .env")
    models = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/object")
    return uid, models


def _trouver_ou_creer_partenaire(models, uid: int, patient: dict) -> int:
    # NB: le endpoint public GET /patients/{pid} ne renvoie ni "email" ni
    # "nom_complet" (voir openapi.json) -- uniquement nom/prenom separes et
    # tel. Le matching/dedoublonnage se fait donc uniquement par telephone.
    tel = patient.get("tel") or ""
    nom = f"{patient.get('prenom', '')} {patient.get('nom', '')}".strip()
    domaine = [["phone", "=", tel]] if tel else []
    if domaine:
        trouves = models.execute_kw(ODOO_DB, uid, ODOO_API_KEY, "res.partner", "search", [domaine], {"limit": 1})
        if trouves:
            return trouves[0]
    valeurs = {
        "name": nom or "Patient RylnaOS",
        "phone": tel or False,
        "company_type": "person",
    }
    return models.execute_kw(ODOO_DB, uid, ODOO_API_KEY, "res.partner", "create", [valeurs])


def synchroniser_facture(facture_id: str) -> dict:
    """Recupere la facture (+ patient) via l'API REST RylnaOS et la pousse
    vers Odoo comme facture client. Retourne un resume pour le log/debug."""
    factures = _rylnaos_get("/factures").get("data", [])
    facture = next((f for f in factures if f.get("id") == facture_id), None)
    if not facture:
        return {"ok": False, "erreur": f"Facture {facture_id} introuvable via l'API REST"}

    patient = {}
    if facture.get("patient_id"):
        try:
            patient = _rylnaos_get(f"/patients/{facture['patient_id']}").get("data", {})
        except Exception:
            patient = {}

    uid, models = _connexion_odoo()
    partner_id = _trouver_ou_creer_partenaire(models, uid, patient)

    ligne = (0, 0, {
        "name": f"Facture RylnaOS {facture.get('numero', facture_id)}",
        "quantity": 1,
        "price_unit": float(facture.get("total") or 0),
    })
    move_vals = {
        "move_type": "out_invoice",
        "partner_id": partner_id,
        "invoice_origin": facture.get("numero", facture_id),
        "ref": facture.get("numero", facture_id),
        "invoice_line_ids": [ligne],
    }
    move_id = models.execute_kw(ODOO_DB, uid, ODOO_API_KEY, "account.move", "create", [move_vals])
    models.execute_kw(ODOO_DB, uid, ODOO_API_KEY, "account.move", "action_post", [[move_id]])

    return {"ok": True, "facture_id": facture_id, "odoo_move_id": move_id, "odoo_partner_id": partner_id}


@app.route("/webhooks/rylnaos", methods=["POST"])
def webhook_rylnaos():
    body = request.get_data()
    signature = request.headers.get("X-RylnaOS-Signature", "")
    if not _verifier_signature(body, signature):
        return jsonify({"ok": False, "erreur": "Signature invalide"}), 401

    payload = request.get_json(silent=True) or {}
    evenement = payload.get("event", "")
    if evenement != "facture.paid":
        # On ne traite que facture.paid ici — les autres evenements
        # souscrits (le cas echeant) seraient geres a part.
        return jsonify({"ok": True, "ignore": evenement}), 200

    facture_id = (payload.get("data") or {}).get("id", "")
    if not facture_id:
        return jsonify({"ok": False, "erreur": "id de facture manquant dans le payload"}), 400

    try:
        resultat = synchroniser_facture(facture_id)
        code = 200 if resultat.get("ok") else 502
        return jsonify(resultat), code
    except Exception as e:
        return jsonify({"ok": False, "erreur": str(e)[:300]}), 502


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"ok": True, "service": "odoo-rylnaos-connector"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8090"))
    app.run(host="0.0.0.0", port=port)
