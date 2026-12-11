# VeriClaim : notre solution

Prototype de tri et d'arbitrage de sinistres automobiles. Pour chaque dossier (formulaire, photos, devis), VeriClaim produit :

- une **décision** : `covered` / `not_covered` / `undetermined` ;
- une **orientation**, séparée de la décision : `automatic` / `human_review` / `fraud_review` ;
- un **score de fraude explicable**, où chaque signal donne son poids, sa raison et ses preuves ;
- des **citations vérifiées** : identifiants de preuves `ev-…` et clauses du contrat `C-01…C-05` ;
- un **brouillon de lettre** au client, contrôlé avant affichage.

Principe : **le système ne devine jamais.** Chaque décision renvoie à des faits extraits des pièces et à une clause du contrat. Quand il manque une preuve ou que les pièces se contredisent, le dossier part chez un humain.

---

## 1. Résultats en bref

| | Cas officiels (4) | Jeu réservé (30, jamais vus) |
|---|---|---|
| Décision + orientation correctes | **4 / 4** | **28 / 30 (93,3 %)** |
| Fraude : précision / rappel | 100 % / 100 % | **100 % / 100 %** (4 détectées, 0 fausse alerte) |
| Décisions sans citation valide | **0 %** | **0 %** |
| Montant et date du devis lus | 3 / 3 et 3 / 3 | 27 / 27 et 27 / 27 |
| Indemnités exactes | 100 % | 84,6 % (11 / 13) |
| Plantages, y compris sans modèle, sans photos ou sans documents | 0 | 0 |
| Paiements automatiques sans modèle de vision / sans photos / sans documents | 1 / 0 / 0 (le 1 : dessin SVG lu par sa légende) | **0 / 0 / 0** |
| Coût par dossier | 0 € | 0 € |

**Modèle de vision** : YOLO11x-seg affiné sur VehiDE, évalué sur 2 322 images jamais vues. mAP50 masques **0,488**, boîtes **0,520**.

Les 2 erreurs du jeu réservé sont des **erreurs prudentes** : le modèle de vision n'était pas assez sûr de lui sur une bosse (29 %) et sur un feu cassé, donc le dossier est parti en revue humaine. Aucun paiement à tort, aucune accusation à tort (détails en section 7).

---

## 2. Installation

**Le plus simple : Docker** (aucune installation de Python nécessaire).

```bash
docker build -t vericlaim .
docker run -p 8000:8000 vericlaim
```

Puis ouvrir http://localhost:8000. L'image (environ 730 Mo) contient la chaîne, l'API et l'interface, sans le modèle de vision : les dessins des cas officiels sont lus par leur légende, et les photos réelles partent en revue humaine. Les tests se lancent dans le conteneur avec `docker exec <conteneur> python -m pytest`.

**Installation locale :**

Prérequis : Python 3.11 ou plus récent (testé avec 3.13).

```bash
python -m venv .venv
# Windows : .venv\Scripts\activate    Linux / macOS : source .venv/bin/activate
pip install -r requirements.txt
```

**Optionnel : analyse de vraies photos avec le modèle de vision.** La chaîne complète fonctionne sans cette partie.

```bash
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-vision.txt
```

Placer ensuite les poids `best.pt` dans `models/best.pt`. Ce dossier n'est pas versionné, car le fichier fait 125 Mo. Les poids viennent de l'onglet Output de notre notebook Kaggle d'entraînement. Sans ce fichier, les photos réelles sont marquées « non exploitables » et le dossier part en revue humaine : jamais de paiement automatique sans preuve.

---

## 3. Exécution

| Ce que vous voulez | Commande |
|---|---|
| Décider les 4 cas officiels et comparer aux résultats attendus | `python -m vericlaim.cli check` |
| Écrire les décisions (`results/decisions.json`, `results/example-decision.json`, un EvidenceStore par dossier) | `python -m vericlaim.cli run` |
| Mesurer (cas officiels / jeu réservé) | `python scripts/evaluate.py dev` · `python scripts/evaluate.py heldout` |
| Lancer l'interface web + l'API | `uvicorn api.main:app --port 8000`, puis ouvrir http://localhost:8000 |
| Documentation interactive de l'API | http://localhost:8000/docs |
| Tests (54) | `pytest` |

Option `--no-yolo` sur la CLI et le script d'évaluation : exécution sans modèle de vision.

### Interface web (en français)

| Page | Contenu |
|---|---|
| **Dossiers** | La file des dossiers avec indicateurs, filtres par orientation, recherche, choix du jeu de test |
| **Analyse** | Le verdict et une explication simple, puis « Pourquoi ? » avec les signaux et leurs poids. Viennent ensuite, repliés : les **preuves cliquables** (un clic ouvre la pièce source et surligne la ligne exacte), le chemin de décision (pipeline, arbitre aveugle, échelle des 8 règles, citations vérifiées) et la lettre au client. Le panneau du gestionnaire permet de valider, refuser, demander des pièces ou envoyer à la fraude |
| **Déclarer un sinistre** | Un formulaire avec dépôt de photos et de devis : le dossier passe dans la vraie chaîne, en direct |
| **Évaluation** | Les métriques des deux jeux, les matrices de confusion, les scores de vision par classe et les tests de robustesse |

L'avis du gestionnaire est enregistré **à côté** de la décision automatique (`results/reviews.json`), jamais à sa place : c'est la piste d'audit.

---

## 4. Architecture

```
dossier ──► Vérification ──► Classification ──► 4 spécialistes en parallèle ──► EvidenceStore validé
            (invalid_input,   (type déclaré vs     formulaire+contrat · devis        (schéma officiel)
             low_quality)      description)        photos · clauses (BM25)                │
                                                                                          ▼
   lettre ◄── vérification ◄── ARBITRE AVEUGLE ◄── score fraude ◄── cohérence ◄── historique
   (brouillon)  des citations   (lit seulement      (signaux       (dates, zones,  (photo déjà
                                 l'EvidenceStore)    pondérés)      montants)       utilisée ?)
```

Les « agents » sont des modules Python déterministes, pas des LLM. Le coordinateur (`vericlaim/coordinator.py`) les exécute **dans un ordre fixe**, mesure le temps de chaque étape et ne s'arrête jamais sur une erreur : l'erreur est inscrite dans l'EvidenceStore et la chaîne continue.

| Module | Rôle |
|---|---|
| `ingest.py` | Charge les dossiers, les contrats et les clauses ; vérifie que les pièces existent et sont lisibles |
| `agents/classify.py` | Le type déclaré correspond-il à la description ? Mots-clés en français, anglais, arabe et **darija** (écrits par un locuteur natif). Accord, contradiction ou « inconnu » ; il ne force jamais un type |
| `agents/form_agent.py` | Faits du formulaire et de la police : dates, garanties, franchise |
| `agents/document_agent.py` | Lit le devis (.txt ou PDF) : total TTC, date, zone, lignes. Un devis scanné sans texte donne `extraction_failed` |
| `agents/image_agent.py` + `vision.py` | Dessins SVG : zone lue dans la légende. Photos réelles : YOLO11x-seg, résultats mis en cache. Calcule aussi une empreinte perceptuelle (photo réutilisée) et lit la date EXIF |
| `agents/contract_agent.py` | Recherche **BM25** dans les clauses du contrat, puis validation |
| `consistency.py` | Le formulaire, les photos et le devis concordent-ils ? Incohérences graves, à vérifier ou pour information |
| `fraud.py` | Signaux pondérés, plafonnés à 1,0 |
| `arbiter.py` | **Arbitre aveugle** : 8 règles dans l'ordre, lit uniquement l'EvidenceStore |
| `citations.py` | Rejette toute citation absente de l'EvidenceStore, ce qui déclenche `citation_invalid` puis une revue humaine |
| `letter.py` | Brouillon de lettre au client à partir d'un modèle fixe, contrôlé |
| `config.py` | **Tous** les seuils et poids au même endroit |

**États d'erreur**, tous visibles dans la sortie : `invalid_input`, `low_quality`, `extraction_failed`, `citation_invalid`, `needs_human_review`.

---

## 5. Comment la décision est prise

### 5.1 L'arbitre : 8 règles, la première qui se déclenche décide

| # | Règle | Résultat | Clause |
|---|---|---|---|
| 1 | Dossier incomplet ou illisible (police introuvable…) | indéterminé · revue humaine | C-03 |
| 2 | Sinistre hors période du contrat | non couvert · automatique | C-01 |
| 3 | Événement exclu (panne mécanique) ou garantie absente | non couvert · automatique | C-02 / C-01 |
| 4 | Score de fraude ≥ 0,50 | indéterminé · **revue fraude** | C-01, C-04 |
| 5 | Type incertain, ou événement non prévu par le contrat (incendie…) | indéterminé · revue humaine | C-03 |
| 6 | Preuve manquante ou inexploitable (pas de devis, pas de photo nette) | indéterminé · revue humaine | C-03 |
| 7 | Contradiction (zone, montant, photo sans dommage…) | indéterminé · revue humaine | C-01 |
| 8 | Tout concorde | **couvert · automatique**, indemnité = min(demandé, devis) − franchise | C-01, C-05 |

**Pourquoi les exclusions passent avant la fraude** : si rien n'est payé, il n'y a rien à protéger, et envoyer à l'équipe fraude un dossier de toute façon refusé ferait perdre du temps (cas CLM-SYN-004).

**Pourquoi la décision et l'orientation sont séparées** : la couverture est une question de contrat, l'orientation une question de risque et de confiance. Un refus clair peut donc rester automatique, et un dossier suspect n'est jamais refusé automatiquement : il part chez un humain.

### 5.2 Le score de fraude : des règles pondérées et explicables

| Signal | Poids | Type |
|---|---|---|
| Devis daté avant le sinistre | 0,40 | grave |
| Montant demandé > 1,5 × le devis | 0,40 | grave |
| La description et le devis citent des zones différentes | 0,40 | grave |
| Photo déjà utilisée dans un autre dossier (empreinte perceptuelle) | 0,30 | moyen |
| Photo prise avant le sinistre (EXIF) | 0,30 | moyen |
| Description vague (« apparemment », « pendant la nuit », « ymken »…) | 0,10 | faible |
| Contrat très récent (moins de 6 mois) | 0,10 | faible |

Le score est la somme, plafonnée à 1,0. Seuils : **≥ 0,50 → revue fraude** ; de 0,30 à 0,50, risque moyen noté sans changer l'orientation.

**Pourquoi des règles et pas un modèle entraîné** : avec 4 dossiers étiquetés, un modèle apprendrait par cœur. L'entraîner sur nos propres dossiers générés serait circulaire. Les règles sont auditables, comme les moteurs de règles des assureurs. Avec de vrais dossiers étiquetés, on apprendrait ces poids (régression logistique, XGBoost).

**Choix assumés** :
- un signal n'est **jamais** une preuve : la lettre au client ne parle jamais de fraude ;
- l'absence d'EXIF n'est pas suspecte, car WhatsApp et la plupart des messageries l'effacent ;
- une description vague seule ne déclenche pas de revue fraude (cas leurre HO-030).

### 5.3 La lettre au client

Elle est construite à partir d'un **modèle fixe**, uniquement depuis la décision et l'EvidenceStore. Avant affichage, `validate_letter` :
- extrait chaque clause citée dans le texte ;
- rejette celles que la décision ne cite pas ;
- refuse tout mot accusateur.

Si le contrôle échoue, la lettre est remplacée par une lettre neutre de secours et le problème est signalé. Avec un LLM optionnel, c'est à cette étape qu'on régénérerait le brouillon. C'est toujours un **brouillon** à valider par un gestionnaire.

---

## 6. Données et méthode d'évaluation

**Jeu de développement** : les 4 cas officiels. Ils ont servi à construire les règles.

**Jeu réservé** (`data/heldout/`), 30 dossiers jamais utilisés pour régler le système :
- **Étiquettes** : écrites à partir de règles rédigées **avant** tout passage dans le système (`LABELLING_RULES.md`), puis gelées. Les empreintes SHA-256 des entrées, des étiquettes et des règles sont dans `results/heldout-freeze.txt`.
- **Descriptions** : écrites **à la main par un locuteur natif**, comme de vrais clients : darija en lettres latines et en arabe, français avec fautes et style SMS, arabe standard, anglais.
- **Photos** : 24 vraies photos de la partie test de VehiDE, jamais vues à l'entraînement. Elles sont **anonymisées** : bandeau d'origine (e-mail d'un expert, plaque, horodatage) pixelisé, photos avec plaques ou personnes écartées ou floutées, métadonnées EXIF supprimées.
- **Devis** : PDF au format d'un vrai devis de garage français (pièces, main-d'œuvre, TVA 20 %), garages fictifs, mention « document synthétique ». Le format est volontairement différent de celui des cas officiels.
- **Composition** :
  - 12 dossiers normaux (dont 2 sous la franchise) ;
  - 9 revues humaines (pièce manquante, devis scanné, photo floue, contradiction, mauvais type, incendie, vol) ;
  - 4 non couverts ;
  - 4 revues fraude ;
  - 1 leurre (hésitant mais honnête).

**Perturbations** : chaque jeu est aussi rejoué sans modèle de vision, sans photos et sans documents. Résultat : 0 plantage, et 0 paiement automatique quand une preuve manque.

---

## 7. Analyse des erreurs (jeu réservé)

| Dossier | Attendu | Obtenu | Cause |
|---|---|---|---|
| HO-001 | couvert · automatique | revue humaine | Bosse détectée par YOLO à 29 % seulement ; il faut 50 % pour utiliser une photo |
| HO-012 | couvert · automatique | revue humaine | YOLO ne détecte rien sur la photo du feu arrière cassé |
| HO-015 | revue humaine (contradiction, C-01) | revue humaine (photo inexploitable, C-03) | Bonne orientation, mais pour une autre raison |

Ces erreurs correspondent aux points faibles mesurés sur VehiDE : enfoncements 0,294 et rayures 0,285 en mAP50. **Nous n'avons pas corrigé le seuil après coup** : le régler sur le jeu de test rendrait le score de 93,3 % malhonnête.

---

## 8. Modèle de vision

| | Valeur |
|---|---|
| Modèle | YOLO11x-seg (Ultralytics), affiné sur VehiDE, 640 px, 59 époques, 2 × T4 sur Kaggle (~10,4 h) |
| Test (2 322 images jamais vues) | mAP50 boîtes 0,520 · masques 0,488 · mAP50-95 masques 0,273 |
| Par classe (mAP50 masques) | bris de glace 0,752 · pièce manquante 0,675 · phare cassé 0,546 · perforation 0,528 · déchirure 0,334 · enfoncement 0,294 · rayure 0,285 |
| Essayé puis écarté | Version 1024 px : 0,477, et 2,8 × plus lente. Images agrandies sans réentraînement : 0,435. Augmentation au test : sans effet sur la segmentation |
| Vitesse | ~0,08 s par image sur GPU T4 ; ~15–20 s sur CPU, d'où le cache |

Correspondance avec l'assurance : enfoncement, rayure, déchirure, perforation et pièce manquante relèvent de la **collision** ; bris de glace et phare cassé, du **bris de glace**.

---

## 9. Coût et latence

- **Coût** : 0 € par dossier, car tout tourne en local (règles, BM25, YOLO sur CPU). Aucune API payante.
- **Latence** (mesurée par `scripts/evaluate.py`) : environ 22 ms par dossier sans photo réelle (cas officiels) ; environ 0,13 s par dossier avec photos réelles quand le résultat de vision est en cache (p95 0,30 s) ; 15 à 20 s par photo nouvelle sur CPU, environ 0,1 s sur GPU.

---

## 10. Réponses aux questions du jury

1. **Qu'est-ce qui est déterministe, qu'est-ce qui est probabiliste ?** Tout est déterministe sauf le modèle de vision : validation, classification par mots-clés, extraction, BM25, cohérence, fraude, arbitre, citations et lettre. La sortie de YOLO entre dans l'EvidenceStore comme un fait **avec sa confiance**. En dessous de 0,5, elle ne peut pas soutenir une décision automatique.
2. **Comment l'arbitre reste-t-il aveugle ?** `arbiter.decide()` reçoit **uniquement** l'EvidenceStore validé, jamais les fichiers. Un test supprime les pièces brutes après extraction et vérifie que la décision est identique.
3. **Comment les fausses citations sont-elles détectées ?** `citations.py` vérifie chaque `ev-…` dans l'EvidenceStore et chaque `C-..` dans les clauses récupérées. Une citation inconnue est retirée, `citation_invalid` est enregistré et le dossier passe en revue humaine. Un test injecte une fausse citation. La lettre est contrôlée de la même façon.
4. **Quels dossiers doivent aller chez un humain ?**
   - preuve manquante ou illisible ;
   - type incertain ou événement non prévu par le contrat ;
   - contradiction entre les pièces ;
   - photo peu fiable ;
   - montant légèrement supérieur au devis ;
   - et, en revue fraude, tout score ≥ 0,50.
   
   Une pièce manquante n'est **jamais** traitée comme de la fraude (C-03).
5. **Qu'est-ce qui n'est pas mesuré ?**
   - la performance sur de vrais dossiers clients ;
   - l'équité entre profils ;
   - la qualité perçue des lettres ;
   - la détection d'images générées ou retouchées ;
   - la robustesse face à un fraudeur qui connaît les règles.

---

## 11. Limites

- **Données** : uniquement des dossiers synthétiques. Le jeu réservé a été conçu et étiqueté par notre équipe, donc il reste biaisé, même avec des règles écrites avant le test.
- **Mots-clés darija** : ils ont été écrits par la même personne que les descriptions du jeu réservé, après les avoir écrites. Le score de classification sur ce jeu est donc **optimiste**.
- **Vision** : elle est faible sur les rayures et les enfoncements, les dommages les plus fréquents, et lente sur CPU.
- **Contrat** : il ne définit pas précisément « collision ». Nous nous appuyons sur le type déclaré, vérifié par la description.
- **Poids de fraude** : fixés à la main, faute de données étiquetées.
- **Hors périmètre** : la responsabilité entre conducteurs, les dossiers multi-sinistres et la couverture partielle ligne par ligne.
- **Non implémentés** : l'OCR des devis scannés (ils partent en revue humaine) et l'audio.

## 12. Améliorations possibles

- Régler le seuil de confiance des photos sur un jeu de validation séparé, et affiner le modèle sur plus de rayures, d'enfoncements et de feux.
- Apprendre les poids de fraude (régression logistique) sur de vrais dossiers étiquetés.
- Ajouter l'OCR pour les devis photographiés, une liste de garages partenaires et une vérification de prix par pièce.
- Comparer les photos aux dossiers passés à grande échelle (empreintes perceptuelles), et détecter les images générées ou retouchées.
- Capturer les photos dans l'application, avec l'heure et la position, et ajouter une déclaration audio transcrite.
- Couverture partielle : payer les lignes couvertes du devis, refuser les autres avec leur clause.

---

## 13. Licences et données

| Élément | Licence |
|---|---|
| VehiDE (entraînement et photos du jeu réservé) | Apache 2.0, indiquée sur la page Kaggle (voir [DATASETS.md](DATASETS.md)) ; photos anonymisées avant usage |
| Ultralytics YOLO11 | AGPL-3.0, partie optionnelle (`requirements-vision.txt`) |
| fpdf2 | LGPL-3.0, sert uniquement à générer le jeu réservé |
| Autres dépendances (pydantic, FastAPI, rank-bm25, pypdf, Pillow…) | MIT / BSD / Apache-2.0 |

Aucun secret, aucune clé d'API et aucune donnée personnelle ne sont versionnés. `.venv/` et `models/` sont exclus par `.gitignore`.

---

## 14. Structure du dépôt (ajouts de l'équipe)

```
vericlaim/         chaîne de décision (agents, arbitre, fraude, citations, lettre)
api/main.py        API FastAPI + service des pages web
web/               interface web en français (HTML, CSS, JS, sans build)
scripts/           evaluate.py (métriques), build_heldout.py (jeu réservé)
tests/             54 tests (cas officiels, robustesse, arbitre aveugle, citations, API, lettre)
data/heldout/      jeu réservé : règles d'étiquetage, scénarios, descriptions, photos anonymisées, devis
results/           décisions, EvidenceStores, métriques, empreintes de gel
models/            (non versionné) best.pt
```
