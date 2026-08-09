# Connecteur communautaire Odoo ↔ RylnaOS

Module **externe et autonome**, à déployer séparément de RylnaOS, qui
écoute les webhooks sortants de RylnaOS (`facture.paid`) et pousse chaque
facture réglée vers une instance Odoo comme facture client
(`account.move`) — avec le patient créé/retrouvé comme contact
(`res.partner`).

Ce connecteur est un exemple de référence pour la communauté de
développeurs RylnaOS : il illustre comment interconnecter RylnaOS à un
outil tiers en utilisant **uniquement l'API publique déjà documentée**
(clé API REST + webhooks sortants signés), sans toucher au code source
de RylnaOS ni nécessiter d'accès privilégié.

> Ce module est distinct de l'intégration Odoo native intégrée
> directement dans RylnaOS (Paramètres → Intégration Odoo). Les deux
> peuvent coexister ; ce connecteur est utile si vous préférez héberger
> et faire évoluer votre propre logique d'intégration en dehors de
> RylnaOS (ex. règles de mapping comptable spécifiques, plusieurs ERP
> cibles, logique métier propre à votre organisation).

## Comment ça marche

1. Dans RylnaOS (Paramètres → Portail développeur), créez un **webhook
   sortant** sur l'événement `facture.paid`, pointant vers l'URL publique
   de ce connecteur (`https://votre-serveur/webhooks/rylnaos`). RylnaOS
   vous donne un **secret de signature** à la création — copiez-le dans
   `.env` (`RYLNAOS_WEBHOOK_SECRET`).
2. Créez également une **clé API** (Paramètres → Portail développeur,
   scope `read`) pour que le connecteur puisse relire le détail de la
   facture et du patient via l'API REST.
3. À chaque facture marquée payée, RylnaOS notifie ce connecteur (best
   effort, avec retries automatiques côté RylnaOS en cas d'échec).
4. Le connecteur vérifie la signature HMAC-SHA256 de la requête, récupère
   la facture et le patient via l'API REST RylnaOS, puis crée/valide la
   facture correspondante dans Odoo (XML-RPC, API externe standard
   d'Odoo).

## Configuration

```bash
cp .env.example .env
# éditer .env avec vos identifiants RylnaOS + Odoo
pip install -r requirements.txt
python connector.py
```

Variables d'environnement (voir `.env.example`) :

| Variable | Description |
|---|---|
| `RYLNAOS_API_URL` | Base URL de votre instance RylnaOS (ex. `https://app.rylna.fr`) |
| `RYLNAOS_API_KEY` | Clé API REST RylnaOS (Paramètres → Portail développeur) |
| `RYLNAOS_WEBHOOK_SECRET` | Secret de signature du webhook `facture.paid` |
| `ODOO_URL` | URL de l'instance Odoo |
| `ODOO_DB` | Nom de la base Odoo |
| `ODOO_LOGIN` | Identifiant Odoo (email) |
| `ODOO_API_KEY` | Clé API / mot de passe Odoo |
| `PORT` | Port d'écoute local du connecteur (défaut `8090`) |

## Sécurité

- Toute requête entrante est rejetée si la signature `X-RylnaOS-Signature`
  ne correspond pas au secret configuré (protection contre les faux
  webhooks).
- Ce connecteur ne stocke aucune donnée : il relaie facture → Odoo à la
  volée, sans base de données locale.
- Aucune donnée médicale n'est transmise à Odoo : uniquement l'identité
  de facturation du patient (nom, téléphone — l'API publique RylnaOS ne
  renvoie pas l'email du patient) et le détail des actes facturés. Le
  contact Odoo est donc retrouvé/dédoublonné par téléphone uniquement.

## Licence

Fourni à titre d'exemple de référence pour la communauté de
développeurs RylnaOS — à adapter librement à vos besoins.
