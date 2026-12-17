# MLVBNB — équipe d'agents

Agents qui assistent Rom dans la gestion de deux studios en location courte durée
(Le Petit Magny, Le Moulin Haut). Ils tournent sur le serveur `fn-vps`
(dossier `/opt/mlvbnb-agents`, utilisateur système `mlvbnb`). Le cahier des charges
complet se trouve dans `BRIEF.md`.

## Les agents

| Agent | Quand | Ce qu'il fait | Ce qu'il ne fait jamais |
|---|---|---|---|
| Concierge | en continu (relevé toutes les 90 s) | lit les messages voyageurs Beds24 et propose une réponse sur Telegram | envoyer sans votre validation (phase 1) ; donner un code d'accès ; promettre un remboursement ou un geste |
| Bot Telegram | en continu | boutons ✅ / ✏️ / 🗑, commandes, alertes, message du matin (8h), surveillance du concierge | répondre à quelqu'un d'autre que vous |
| Ménage | vendredi 14h | brouillon Gmail du planning de la semaine suivante pour Isabelle (vouvoiement) | envoyer le mail |
| Analyste | lundi 9h | rapport KPI (brouillon Gmail + fichier HTML), résumé sur Telegram | modifier les prix PriceLabs |
| Rapport financier | le 1er du mois, 9h | mois écoulé façon tableau 2025 : revenus par canal (au mois d'encaissement), charges, net, trésorerie cumulée ; brouillon Gmail + HTML + résumé Telegram | payer ou engager quoi que ce soit |
| Sauvegarde | chaque nuit 3h30 | archive chiffrée (age) vers Google Drive, 30 dernières conservées | garder la clé de déchiffrement (elle est chez vous) |
| Opérations, propriétaires | — | étape 8 (à venir) | — |

## Commandes Telegram

`/statut`, `/planning`, `/rapport`, `/pause` (coupe toute réponse automatique), `/reprise`, `/annuler` (abandonne une modification en cours), `/aide`.

## Mettre à jour une fiche logement

1. Modifiez `knowledge/le-petit-magny.md` ou `knowledge/le-moulin-haut.md`.
   N'y écrivez **jamais** de code d'accès ni de mot de passe wifi : le wifi reste `{{WIFI_MOT_DE_PASSE}}`.
2. Envoyez la modification sur GitHub, puis mettez le serveur à jour (voir ci-dessous).
3. Pour refaire la réponse à un message déjà transmis :
   ```
   ssh -t fn-vps "sudo -u mlvbnb /opt/mlvbnb-agents/.venv/bin/python /opt/mlvbnb-agents/src/run.py concierge-retraiter <numéro du message>"
   ```

## Charges du rapport financier

Le fichier `finances/charges-AAAA.csv` (un par année, s'ouvre dans Excel) liste vos charges mois par mois :
une ligne par poste, type `fixe` ou `variable`, case vide = 0. Créez celui de l'année suivante en
décembre (copie du précédent). Ménage (25 € par départ) et blanchisserie (10 € Petit Magny, 15 € Moulin
Haut par départ) sont estimés automatiquement : tarifs dans `src/finances/calcul.py`.
Essai sans rien créer : `run.py finances --dry-run --mois 2026-11`.

## Mettre à jour le serveur

Depuis le PC, après un `git push` :

```
ssh fn-vps "sudo bash /opt/mlvbnb-agents/deploy/deploy.sh"
```

Le script récupère la dernière version, lance les tests et, **seulement s'ils passent**,
redémarre le concierge et le bot. Si un test échoue, il revient à la version précédente.
Il ne touche à rien d'autre sur le serveur (Football & Nutrition, Caddy).

## Secrets

- Tous les secrets sont dans `/opt/mlvbnb-agents/.env` (droits 600, lisible seulement par `mlvbnb`).
  Ce fichier n'est **jamais** dans Git (voir `.gitignore`). Modèle sans valeurs : `.env.example`.
- Pour saisir un secret sans qu'il s'affiche ni passe par une conversation :
  ```
  ssh -t fn-vps "sudo -u mlvbnb /opt/mlvbnb-agents/.venv/bin/python /opt/mlvbnb-agents/src/run.py secret-init NOM"
  ```
- **Vérification avant chaque envoi sur GitHub** (doit ne rien afficher, à part les lignes de test factices) :
  ```
  git grep -nIE "sk-ant-|GOCSPX-|ya29\.|AGE-SECRET-KEY-1|[0-9]{8,10}:[A-Za-z0-9_-]{30,}|BEGIN [A-Z ]*PRIVATE KEY"
  git ls-files | grep -E "(^|/)\.env$|\.db$"
  ```

## Restaurer une sauvegarde

1. Téléchargez le dernier fichier `.age` du dossier Drive « MLVBNB-sauvegardes ».
2. Déchiffrez-le avec la clé privée rangée dans votre gestionnaire de mots de passe :
   `age -d -i cle.txt mlvbnb-AAAA-MM-JJ.tar.gz.age > sauvegarde.tar.gz`
   (supprimez `cle.txt` ensuite).
3. L'archive contient `.env`, `knowledge/`, `reports/` et les bases `state/*.db`.

## Diagnostic

```
ssh fn-vps "systemctl status mlvbnb-concierge mlvbnb-bot --no-pager"
ssh fn-vps "systemctl list-timers 'mlvbnb-*' --no-pager"
ssh fn-vps "journalctl -u mlvbnb-concierge -n 50 --no-pager"
ssh fn-vps "tail -n 20 /opt/mlvbnb-agents/logs/concierge.log"
```

## Accès Google expiré

Le message du matin signale « Accès Gmail en panne », ou la sauvegarde échoue (`invalid_grant`) :
vérifier que l'application Google est « En production » (console Google Cloud → Google Auth Platform →
Audience), puis relancer, terminal ouvert jusqu'au OK :
```
ssh -t -L 8765:127.0.0.1:8765 fn-vps "sudo -u mlvbnb /opt/mlvbnb-agents/.venv/bin/python /opt/mlvbnb-agents/src/run.py gmail-init"
ssh -t -L 8765:127.0.0.1:8765 fn-vps "sudo -u mlvbnb /opt/mlvbnb-agents/.venv/bin/python /opt/mlvbnb-agents/src/run.py drive-init"
```

## Développement

```
python -m pytest -q tests
python src/run.py menage --dry-run
python src/run.py analyste --dry-run
```
