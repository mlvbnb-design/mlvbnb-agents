# Brief Claude Code — Équipe d'agents IA MLVBNB

> À coller dans Claude Code (ou à enregistrer à la racine du dépôt sous `BRIEF.md`, puis demander : « Lis BRIEF.md et propose-moi un plan avant d'écrire du code »).

---

## 1. Contexte

Je suis Rom, gestionnaire de locations saisonnières à Magny-le-Hongre (77) sous la marque MLVBNB. Je veux une petite équipe d'agents IA qui pilote l'activité au quotidien, en me laissant toutes les décisions qui engagent de l'argent, des contrats ou la relation voyageur.

**Logements actuels**

| Logement | Beds24 propId | Beds24 roomId | PriceLabs listing_id |
|---|---|---|---|
| Le Petit Magny | 34690 | 80434 | 34690___80434 |
| Le Moulin Haut | 147307 | 327433 | 147307___327433 |

**Outils en place**

- **Beds24** (compte « Apparthotelmlv ») : channel manager (Airbnb, Booking.com, direct). Il envoie déjà des e-mails automatiques (« Auto Actions ») :
  - Étape 1 : e-mail de bienvenue (versions Airbnb et Booking/direct)
  - Étape 2 : « Nouveau ménage » à l'intervenante à la réservation + « Annulation ménage »
  - Étape 3 : paiement et caution automatiques
  - Étape 4 : code de boîte à clés le jour de l'arrivée
  - Étape 5 : procédure de départ (voyageur) + rappel de ménage la veille du départ à midi (intervenante)
  - Étape 6 : facture
  - Actions globales : couleurs du calendrier par canal, e-mail « Caution KO », messagerie interne
- **PriceLabs** : tarification dynamique, synchronisée avec Beds24. Fournit les réservations et les KPI (occupation, ADR, RevPAR, revenus, comparaison marché et N-1).
- **Gmail** : `mlvbnb@gmail.com`. Beds24 envoie tous ses e-mails depuis cette adresse, avec cette adresse en copie cachée : la boîte contient l'historique de toutes les automatisations.

**Ne pas reconstruire ce que Beds24 fait déjà.** Les agents complètent Beds24 : ils surveillent, planifient, analysent et préparent des brouillons.

---

## 2. Objectif de la version 1

Livrer **trois agents opérationnels**, hébergés sur mon VPS Hetzner, et l'ossature des deux autres :

1. **Agent coordination ménage** : chaque vendredi à 14h, il prépare le planning de ménage de la semaine suivante et le dépose **en brouillon Gmail** adressé à l'intervenante.
2. **Agent analyste KPI** : chaque lundi à 9h, il produit un rapport de performance des deux logements, envoyé en brouillon Gmail à Rom (ou en fichier HTML, à confirmer avec moi).
3. **Agent concierge en temps réel** : il lit les nouveaux messages des voyageurs dans Beds24 toutes les 1 à 2 minutes, prépare une réponse et me la soumet sur **Telegram**. Pendant la phase de validation, rien ne part sans mon accord. Ensuite, il répond seul aux questions pratiques (section 7).

Un **bot Telegram** privé est mon canal unique avec les agents : alertes, validation des réponses, alertes de panne (section 8).

Ossature à prévoir sans les implémenter entièrement : agent opérations et qualité (chef d'orchestre), agent propriétaires.

---

## 3. Organisation des agents (cible)

```
Rom (validation, décisions)
  └── Agent opérations et qualité (chef d'orchestre, process par logement, synthèse hebdo)
        ├── Concierge (voyageurs : exceptions, cautions refusées, messages)
        ├── Coordination ménage (planning hebdo, changements, retours)
        ├── Propriétaires (prospection, suivi des biens confiés)
        └── Analyste KPI (finances, qualité de service)
  Socle de données partagé : réservations, fiches logement, incidents, KPI
```

---

## 4. Accès aux données

### 4.1 PriceLabs (source principale en v1)

- Serveur MCP officiel : `https://mcp.pricelabs.co/mcp` (OAuth, Client ID à récupérer dans PriceLabs > Account Settings > AI Connector (MCP)). Rom fait lui-même la connexion.
- Outils utiles : `get_listings`, `get_pms_reservations` (pms = `beds24`, plage de dates de séjour), `get_listing_performance_metrics`, `get_account_review_report`.
- Les réservations exposent : listing, check_in, check_out, statut (booked/cancelled), canal (airbnb/bcom), nombre de voyageurs, revenu, commission OTA. Le nom du voyageur est masqué (« Hidden »), ce qui suffit pour le planning.
- **Lecture seule.** Aucun outil d'écriture PriceLabs (prix, overrides, customizations) ne doit être appelé.

### 4.2 Beds24 API V2 (nécessaire pour le concierge)

- Base : `https://api.beds24.com/v2`. Swagger : `https://beds24.com/api/v2`.
- Rom crée lui-même un code d'invitation (Settings > Marketplace > API), limité aux deux logements, avec **uniquement** ces droits :
  - `read:bookings`, `read:properties`, `read:inventory` (contexte des réservations) ;
  - `read:bookings-personal` et `write:bookings-personal` (lire et envoyer les messages des voyageurs).
  Aucun droit `delete`, `bookings-financial`, `accounts` ou `channels`. Restreindre si possible le code à l'adresse IP du VPS.
- Le code d'invitation expire au bout de 24 h et s'échange contre un refresh token (`/authentication/setup`). Le token d'accès dure 24 h et se renouvelle via `/authentication/token`. Le refresh token expire après 30 jours sans utilisation.
- Messages : lecture, envoi et marquage « lu » via les endpoints de messages des réservations (droit `bookings-personal`). **L'envoi ne fonctionne que pour les réservations venant d'une plateforme (Airbnb, Booking.com).** Pour une réservation directe, l'agent prévient Rom sur Telegram au lieu de répondre.
- Limite : 100 crédits par fenêtre de 5 minutes pour tout le compte, partagés par tous les tokens. Lire les en-têtes `x-five-min-limit-remaining` et `x-request-cost`, et espacer automatiquement les lectures quand le quota baisse. Le relevé des messages toutes les 1 à 2 minutes doit rester bien en dessous de la limite : le mesurer et me le montrer pendant les tests.
- Les modèles d'Auto Actions ne sont pas exposés par l'API.

### 4.3 Gmail

- Compte `mlvbnb@gmail.com`. Utiliser l'API Gmail (OAuth, portée minimale : lecture + création de brouillons) ou un serveur MCP Gmail.
- **Les agents créent des brouillons, ils n'envoient jamais.** L'envoi automatique sera activé plus tard, agent par agent, sur décision de Rom.

### 4.4 API Claude (Anthropic)

- Le concierge, et éventuellement l'analyste pour rédiger ses constats, appellent l'API Claude avec une clé créée par Rom sur console.anthropic.com. Cette facturation à l'usage est distincte de l'abonnement Claude.
- Vérifie dans la documentation à jour quel modèle choisir (bon rapport qualité/coût pour des réponses courtes à des voyageurs, en plusieurs langues).
- Rom fixe une limite de dépense mensuelle dans la console. L'agent journalise le nombre d'appels et les tokens consommés, et le rapport du lundi en fait le total.

### 4.5 Secrets et données sensibles

- Tous les identifiants (refresh token Beds24, OAuth Google, Client ID PriceLabs, clé API Anthropic, token du bot Telegram) dans un fichier `.env`, **jamais** dans le code ni dans Git. `.env` dans `.gitignore`, avec des droits `600`, et lisible seulement par l'utilisateur système des agents. Fournir un `.env.example` sans valeurs.
- Les adresses e-mail de l'équipe de ménage vont dans `.env` ou dans un fichier de configuration non versionné.
- **Aucun code d'accès (résidence, bâtiment, boîte à clés, armoire) dans le dépôt.** Ils restent dans Beds24, qui les envoie la veille de l'intervention.
- Ne stocker aucune donnée personnelle de voyageur au-delà de ce qu'exige la tâche (pas de téléphone, pas d'adresse e-mail).

---

## 5. Spécification de l'agent coordination ménage (v1)

**Mission** : garantir que chaque logement est nettoyé et prêt avant chaque arrivée.

**Exécution** : chaque vendredi à 14h (Europe/Paris).

**Étapes**

1. Récupérer les réservations au statut `booked` dont le check-out tombe entre le lundi et le dimanche de la semaine suivante, pour les deux logements.
2. Créer une intervention par départ, avec :
   - le logement et la date (= date de check-out) ;
   - le créneau : **11h-15h** (départ des voyageurs à 11h au plus tard, arrivée possible à partir de 15h) ;
   - la prochaine arrivée dans ce logement (date), si elle existe ;
   - le nombre de voyageurs du séjour qui se termine.
3. Signaler en tête du planning :
   - les **rotations serrées** (départ et arrivée le même jour) ;
   - les journées avec deux ménages (les deux logements le même jour) ;
   - les réservations annulées depuis le dernier planning, qui libèrent un créneau.
4. Rédiger le message (tutoiement, phrases courtes, une intervention par ligne, demande de confirmation « réponds OK ») et le déposer en brouillon Gmail adressé à l'intervenante, copie à `mlvbnb@gmail.com`.
5. Écrire un journal d'exécution (date, réservations lues, interventions créées, alertes).

**Ne fait jamais** : envoyer le brouillon, contacter un voyageur, inclure un code d'accès, modifier une réservation, promettre un paiement.

**Escalade vers Rom** (dans le journal + en tête du brouillon) : rotation serrée, données incohérentes (chevauchement de réservations, check-out avant check-in), échec d'accès à une source.

**Exemple de sortie attendue** (semaine du 7 au 13 décembre 2026, calculé à partir des vraies données) :

| Date | Logement | Prochaine arrivée |
|---|---|---|
| Mer. 9 déc. | Le Petit Magny | 11 déc. |
| Jeu. 10 déc. | Le Moulin Haut | 11 déc. |
| Dim. 13 déc. | Le Petit Magny | 14 déc. |

Aucune rotation serrée cette semaine.

---

## 6. Spécification de l'agent analyste KPI (v1)

**Exécution** : chaque lundi à 9h (Europe/Paris).

**Contenu du rapport, par logement puis consolidé**

- Occupation : 7 et 30 derniers jours, 30 et 90 prochains jours, avec comparaison au marché et à la même période l'an dernier.
- ADR (prix moyen par nuit), RevPAR et revenu, mêmes fenêtres.
- Rythme de réservation : réservations prises sur les 7 derniers jours, comparé à l'an dernier.
- Annulations de la semaine écoulée.
- **Trois constats au maximum**, chacun avec son chiffre, et une question à trancher par Rom si nécessaire. Exemple : « Le Petit Magny : 93 % d'occupation sur 30 jours contre 71 % pour le marché, avec un ADR d'environ 55 € : les prix sont-ils trop bas ? »

**Règles** : chaque chiffre indique sa source et sa fenêtre de temps. Aucune modification de prix : l'agent propose, Rom décide.

**Format** : brouillon Gmail en HTML simple (à confirmer), ou fichier HTML autonome dans `reports/`.

---

## 7. Spécification de l'agent concierge en temps réel (v1)

**Mission** : répondre vite et juste aux voyageurs, sans jamais engager Rom sur ce qui relève de sa décision.

**Fonctionnement**

1. Toutes les 1 à 2 minutes, relever dans Beds24 les nouveaux messages des voyageurs pour les réservations des deux logements (à venir, en cours, terminées depuis moins de 7 jours).
2. Pour chaque nouveau message, rassembler le contexte :
   - la réservation : logement, dates, nombre de voyageurs, canal ;
   - l'historique de la conversation ;
   - la **fiche logement** (`knowledge/<logement>.md`) : adresse, horaires, parking, wifi, équipements, règles de la maison, livret d'accueil, transports et commerces.
3. Classer le message dans l'une des deux listes ci-dessous, puis rédiger une réponse **dans la langue du voyageur**, courte, chaleureuse, vouvoiement, signée « Romuald ».
4. Selon la phase et la catégorie, soumettre la réponse à Rom sur Telegram ou l'envoyer directement (voir ci-dessous).
5. Journaliser : identifiant de réservation, catégorie, décision (envoyé, validé, modifié, ignoré, transmis), délai de réponse. Pas de contenu de message dans les journaux.

**Questions pratiques (réponse automatique autorisée après la phase de validation)**

Horaires d'arrivée (à partir de 15h) et de départ (11h au plus tard), parking, wifi, adresse et accès au quartier, fonctionnement des équipements, linge fourni, livret d'accueil, transports, commerces, confirmation de réception d'un message.

**Toujours transmis à Rom, jamais de réponse automatique**

Arrivée plus tôt ou départ plus tard (cela dépend du ménage), demande de remboursement ou d'annulation, réduction ou négociation, réclamation ou insatisfaction, casse, panne ou problème dans le logement, voyageur bloqué dehors, caution (refus, contestation), personnes en plus, animaux, fête, demande inhabituelle, message ambigu, ton agressif, réservation directe (l'envoi API est impossible), et tout cas où la fiche logement ne contient pas la réponse.

**Urgences** (bloqué dehors, fuite d'eau, pas d'électricité, sécurité) : alerte Telegram immédiate marquée URGENT, quelle que soit l'heure, avec le message du voyageur et son logement.

**Phases de déploiement**

- **Phase 1, validation** (au moins 2 semaines) : chaque réponse proposée est envoyée à Rom sur Telegram avec les boutons « Envoyer », « Modifier » et « Ignorer ». Rien ne part sans un clic de Rom.
- **Phase 2, réponse automatique** : activée par Rom pour la seule liste des questions pratiques, catégorie par catégorie, via un paramètre de configuration. Chaque réponse envoyée seule apparaît dans un récapitulatif Telegram.
- Un interrupteur `/pause` dans Telegram arrête toute réponse automatique immédiatement.

**Ne fait jamais** : envoyer un code d'accès (Beds24 s'en charge le jour de l'arrivée), promettre un horaire, un remboursement, une réduction ou un geste commercial, modifier une réservation, contacter l'intervenante, inventer une information absente de la fiche logement.

**Fiches logement** : Claude Code crée les deux modèles de fiche et me demande de les compléter. Elles ne contiennent **aucun code d'accès**.

---

## 8. Bot Telegram (canal entre Rom et les agents)

- Rom crée le bot avec @BotFather et met le token dans `.env`. Le bot ne répond **qu'à l'identifiant de chat de Rom** (`TELEGRAM_ALLOWED_CHAT_ID`) et ignore tout autre expéditeur.
- Mode « long polling » (pas besoin de nom de domaine ni de port ouvert sur le VPS).
- Fonctions :
  - **Réponses à valider** : le message du voyageur (logement, dates, canal), la réponse proposée et trois boutons, « Envoyer », « Modifier » et « Ignorer ». « Modifier » permet à Rom de taper sa version, qui est envoyée telle quelle.
  - **Alertes** : cas transmis, urgences, erreurs d'accès aux données.
  - **Surveillance** : message si un agent plante ou si le relevé des messages n'a pas tourné depuis 10 minutes ; message court chaque matin, « tout fonctionne », avec le nombre de messages traités la veille.
  - **Commandes** : `/statut`, `/pause`, `/reprise`, `/planning` (dernier planning de ménage), `/rapport` (dernier rapport KPI).
- Les messages Telegram contiennent le minimum de données personnelles : prénom du voyageur, pas de téléphone ni d'e-mail.

---

## 9. Hébergement sur le VPS Hetzner de Rom

Rom possède déjà un VPS Hetzner. Avant toute installation :

1. **Inventaire** : demande-moi l'accès SSH, puis liste ce qui tourne déjà sur le serveur (système, services, ports ouverts, espace disque, mémoire). Ne modifie rien d'existant sans mon accord.
2. **Isolation** : un utilisateur système dédié `mlvbnb` sans droits administrateur. Le code dans `/opt/mlvbnb-agents`, les secrets dans un `.env` en `600`.
3. **Sécurité** : connexion SSH par clé uniquement, pare-feu (ufw) n'ouvrant que le SSH, mises à jour de sécurité automatiques, fail2ban. Propose ces réglages et attends mon accord avant de toucher à la configuration SSH, pour ne pas me bloquer hors du serveur.
4. **Exécution** :
   - le concierge et le bot Telegram tournent en **services systemd** permanents, avec redémarrage automatique ;
   - le ménage (vendredi 14h) et l'analyste (lundi 9h) tournent via des **timers systemd** au fuseau Europe/Paris.
5. **Déploiement** : le code est sur un dépôt GitHub privé. Un script `deploy.sh` met à jour le serveur (`git pull`, installation des dépendances, redémarrage des services).
6. **Sauvegardes** : sauvegarde quotidienne du `.env`, des fiches logement et de la base d'état (messages déjà traités) vers un emplacement que tu me proposes.
7. **Journaux** : `journalctl` pour les services, plus des journaux applicatifs avec rotation, sans données personnelles.

---

## 10. Ossature des autres agents (à préparer, pas à implémenter)

- **Opérations et qualité** : lire les journaux des autres agents, tenir une fiche process par logement, produire une synthèse hebdomadaire avec les décisions à prendre par Rom.
- **Propriétaires** : plus tard, à partir d'un tableau de prospects.

Pour chacun : un fichier d'instructions (rôle, mission, déclencheurs, interdits, escalade) et un point d'entrée vide.

---

## 11. Exigences techniques

- Choisis et justifie l'approche la plus simple et la plus fiable entre :
  - (a) des sous-agents Claude Code (`.claude/agents/*.md`), lancés en mode non interactif (`claude -p`) par un planificateur ;
  - (b) le Claude Agent SDK (Python de préférence), avec un script par agent.
  Vérifie la documentation à jour de Claude Code et du Claude Agent SDK avant de trancher, car les commandes et options évoluent.
- Le concierge doit tourner **en continu** sur le VPS : une boucle de relevé (ou un déclencheur d'événement Beds24 s'il existe et s'il est fiable) qui appelle l'API Claude pour classer et rédiger. Pour cette partie, un service Python classique avec l'API Claude peut être plus simple et plus robuste qu'un agent Claude Code lancé à chaque message : compare et justifie.
- Accès aux données sur un serveur sans écran : la connexion OAuth du serveur MCP PriceLabs suppose un navigateur. Vérifie si elle fonctionne sur le VPS ; sinon, utilise l'API Customer de PriceLabs (clé API) pour les KPI, et l'API Beds24 pour les réservations du planning de ménage.
- Une **couche d'accès aux données** commune (Beds24, PriceLabs, Gmail, Telegram, Claude) réutilisée par tous les agents, avec cache, nouvelles tentatives et gestion des erreurs.
- Une **base d'état** légère (SQLite) : messages déjà traités, réponses en attente de validation, horodatages. Un message ne doit jamais recevoir deux réponses, même après un redémarrage.
- Un **mode simulation** (`--dry-run`) pour chaque agent : rien n'est créé ni envoyé, tout est affiché dans le terminal.
- Des tests :
  - planning de ménage : rotation serrée, double ménage, annulation, semaine vide ;
  - concierge : classement des messages (questions pratiques, sujets à transmettre, urgences) sur un jeu d'au moins 30 messages factices en français, anglais et espagnol, réponse jamais envoyée deux fois, aucun code d'accès dans une réponse ;
  - bot Telegram : refus de tout expéditeur autre que Rom.
- Journal d'exécution par agent dans `logs/` (sans données personnelles).
- Fuseau horaire : Europe/Paris partout.
- README en français : installation sur le VPS, création des accès (Beds24, PriceLabs, Gmail, Anthropic, Telegram), lancement manuel, services et timers, déploiement, que faire si un agent tombe en panne.

**Arborescence indicative**

```
mlvbnb-agents/
├── BRIEF.md
├── README.md
├── .env.example
├── agents/            # instructions de chaque agent (rôle, règles, escalade)
├── knowledge/         # fiches logement (sans codes d'accès)
├── src/
│   ├── data/          # clients Beds24, PriceLabs, Gmail, Claude
│   ├── telegram/      # bot : validations, alertes, commandes
│   ├── concierge/     # relevé des messages, classement, rédaction
│   ├── menage/        # logique du planning
│   ├── analyste/      # calcul et rendu du rapport
│   └── run.py         # point d'entrée : run.py concierge | menage | analyste [--dry-run]
├── deploy/            # unités systemd, deploy.sh, sauvegarde
├── tests/
├── logs/
└── reports/
```

---

## 12. Garde-fous non négociables

1. Ménage et analyste : uniquement des brouillons Gmail, aucun envoi.
2. Concierge : aucun message envoyé à un voyageur sans validation de Rom sur Telegram pendant la phase 1. En phase 2, envoi automatique **seulement** pour les catégories de questions pratiques activées une par une par Rom.
3. Aucune écriture dans Beds24 autre que l'envoi d'un message et son marquage comme lu. Aucune écriture dans PriceLabs (ni prix, ni paramètre).
4. Aucun secret ni code d'accès dans le code, les journaux, Telegram ou Git.
5. Aucune dépense, aucun remboursement, aucun engagement envers un voyageur, l'intervenante ou un propriétaire.
6. En cas de doute, de donnée incohérente ou d'erreur d'API : ne pas répondre, consigner, alerter Rom sur Telegram.

---

## 13. Méthode de travail attendue

1. **Commence par un plan**, sans écrire de code : architecture retenue et pourquoi, liste des fichiers, accès que je dois créer moi-même (dans l'ordre où tu en auras besoin), et questions ouvertes. Attends ma validation.
2. Construis ensuite dans cet ordre :
   1. inventaire et sécurisation du VPS (avec mon accord à chaque modification) ;
   2. couche de données Beds24 en lecture, puis agent ménage en `--dry-run` et ses tests ;
   3. bot Telegram (alertes, commandes, refus des inconnus) ;
   4. concierge en `--dry-run` sur les vrais messages récents, puis en phase 1 (validation Telegram) ;
   5. brouillons Gmail du ménage ;
   6. agent analyste ;
   7. services et timers systemd, surveillance et sauvegardes ;
   8. ossature des deux derniers agents.
3. Après chaque étape, montre-moi le résultat (sortie `--dry-run`, tests, captures Telegram) avant de passer à la suite.

**Critères d'acceptation de la v1**

- `run.py menage --dry-run` affiche le planning correct de la semaine suivante à partir des vraies réservations.
- `run.py menage` crée un brouillon Gmail conforme, sans code d'accès ni donnée personnelle superflue.
- `run.py analyste` produit le rapport avec des chiffres sourcés.
- Le concierge détecte un nouveau message de test en moins de 3 minutes et m'envoie la réponse proposée sur Telegram. « Envoyer » la transmet au voyageur via Beds24 une seule fois. Les sujets à transmettre et les urgences arrivent en alerte, sans réponse proposée au voyageur.
- Après un redémarrage du VPS, tous les services repartent seuls, et le bot me le signale.
- Un arrêt du relevé des messages pendant plus de 10 minutes déclenche une alerte Telegram.
- Aucun secret dans le dépôt (vérifié par un `git grep` documenté dans le README).

---

## Décisions prises le 5 décembre 2026 (réponses aux questions du plan)

| # | Sujet | Décision |
|---|---|---|
| 1 | Serveur | fn-vps, partagé avec Football & Nutrition (utilisateur dédié `mlvbnb`, rien de FN n'est touché) |
| 2 | Projet | `C:\Users\Admin\OneDrive\2-IMMOBILIER\02-MLV-BNB`, dépôt privé sur un nouveau compte GitHub MLVBNB |
| 3 | Rapport KPI | Fichier HTML dans `reports/` et brouillon Gmail du même contenu |
| 4 | PriceLabs | API Customer (clé API) disponible |
| 5 | Modèle Claude | Opus 5.5 (`claude-opus-5-5`), paramétrable |
| 6 | Sauvegardes | Google Drive, chiffrées sur le serveur avant envoi |
| 7 | Nuit | Notifications silencieuses de 22h à 8h, sauf URGENT |
| 8 | Ménage | Isabelle (avec sa fille et son équipe), un seul brouillon pour les deux logements |
| 9 | Ton du planning (7 déc.) | **Vouvoiement** avec Isabelle (remplace le tutoiement de la section 5) |
