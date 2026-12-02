# FANIX AI CORE V1.3 — Guide d'utilisation (version « vieux PC » + agents + compagnon)

FANIX est une application Windows avec sa propre interface de chat. Elle lance **KoboldCpp**
en arrière-plan (tu n'ouvres jamais KoboldCpp toi-même), charge ton modèle `.gguf` et te laisse
discuter en streaming, comme dans ChatGPT. Pensée pour : **RX 580 8 Go · i3 · 16 Go DDR3**.

## 1. Installation (une seule fois)

1. Installe **Python 3.12** depuis python.org (coche « Add python.exe to PATH »).
2. Décompresse le ZIP (ex. `C:\FANIX`) et double-clique **`INSTALLER.bat`**.
   Il installe PySide6 et propose de télécharger KoboldCpp. Tu peux refuser : FANIX sait aussi
   le télécharger lui-même (bouton **Télécharger KoboldCpp**).
3. Mets à jour ton pilote graphique AMD (le plus récent disponible pour la RX 580), nécessaire à Vulkan.

## 2. Premier démarrage

1. Double-clique **`LANCER.bat`**.
2. **Moteur** : tu n'as rien à faire — au premier **DÉMARRER**, si KoboldCpp est introuvable, FANIX le télécharge tout seul. Sinon clique **Détecter** (cherche KoboldCpp sur le PC) ; si rien n'est trouvé,
   **Télécharger KoboldCpp** (~70 Mo, depuis la page officielle GitHub).
3. **Cerveau** : **Choisir un modèle…** → ton `.gguf` (Qwen2.5-7B-Instruct Q4_K_M, Qwen3.5-9B, etc.).
   Les modèles déjà utilisés restent dans la liste.
4. **Mon PC** : FANIX lit ta carte graphique et sa VRAM. Si la VRAM affichée te semble fausse
   (4 Go au lieu de 8 Go), choisis-la à la main dans la liste « VRAM ».
   Le **réglage automatique** calcule alors tout seul combien de couches mettre sur le GPU, la taille
   du contexte et le bon format de discussion (ChatML pour Qwen, Llama 3 pour Llama…).
   La ligne « Réglage : … » te montre le résultat ; les avertissements s'affichent en orange.
5. Clique **DÉMARRER FANIX**. Quand « CERVEAU CONNECTÉ » apparaît, le chat s'ouvre.

Les fois suivantes : `LANCER.bat` → **DÉMARRER FANIX**.

## 3. Quel modèle sur quel matériel

| Situation | Ce que FANIX fait |
|---|---|
| Qwen2.5-7B Q4_K_M, 8 Go de VRAM | Tout sur le GPU, contexte 4096 (cas idéal pour ta carte). |
| Qwen3.5-9B Q4_K_M, 8 Go de VRAM | Tient en principe, mais juste : le contexte peut être réduit. |
| Seulement 4 Go de VRAM | Une partie des couches sur le CPU : bien plus lent. Un modèle de 3 à 4 milliards de paramètres sera plus agréable. |
| Mode CPU | Fonctionne, mais très lent sur un i3 DDR3. |

**Réflexion (Qwen3 / 3.5)** : ces modèles « réfléchissent » avant de répondre, ce qui coûte beaucoup
de temps sur un vieux PC. Par défaut FANIX la **désactive**. Paramètres → Génération : tu peux la
masquer (elle tourne mais n'est pas affichée) ou l'afficher.

## 4. Utilisation

- **Entrée** envoie, **Maj+Entrée** = nouvelle ligne, **Arrêter** coupe la réponse en cours.
- **Copier** sur chaque réponse. Clic droit sur une discussion : renommer / supprimer.
- **Mémoire** : notes données à FANIX au début de chaque discussion.
- **Paramètres** (aussi depuis l'écran de démarrage) : réglage auto, VRAM, GPU/CPU, contexte, température,
  consigne système, format, réflexion, API locale.
- **Journal** : historique des opérations. **Agents** : voir section 6.

## 5. Si ça ne marche pas

| Symptôme | Piste |
|---|---|
| « Mémoire insuffisante » | Choisis une VRAM plus basse dans l'écran de démarrage, ou mode CPU. |
| Très lent | Dans le journal du moteur, cherche « offloaded … layers » : si absent, le GPU n'est pas utilisé (pilote, ou mode CPU). |
| Le moteur plante au démarrage | Essaie « CPU uniquement » pour savoir si Vulkan est en cause ; mets à jour le pilote AMD. |
| « Failed to extract VCRUNTIME140.dll » | Le fichier KoboldCpp est abîmé (copie à la main interrompue, ou antivirus). FANIX propose de le réparer : il le met de côté (`.corrupt`) et télécharge une copie neuve. Ne copie plus KoboldCpp à la main. |
| Rien ne s'ouvre | Regarde `data\fanix.log`. |

Tes données (conversations, configuration, journal) sont dans le dossier `data`.

## 6. Agents (nouveau en V1.2)

Ouvre le **Centre agents** (bouton dans la barre latérale, ou sur l'écran de démarrage : les agents
marchent même sans le cerveau). Onglets : **Agents** (état, autorisations), **Missions** (créer, modifier,
lancer maintenant, activer/désactiver), **Surveillance** (alertes, double-clic pour les détails),
**Historique**, **Réglages**.

| Agent | Ce qu'il fait | Cerveau ? |
|---|---|---|
| 🌐 WEB WATCH | Surveille flux RSS/Atom et pages : nouveautés, pages modifiées, changement de prix. | Résumé facultatif |
| 🔎 RESEARCH | Cherche sur le web, lit les pages, rédige un rapport avec sources. | Synthèse (sinon sources seules) |
| 📡 NETWORK | Coupures Internet (durée), latence, DNS, nouveaux appareils du réseau local. | Non |
| 📷 VISION | Caméras IP (image fixe http) : mouvement, image enregistrée, caméra hors ligne. | Non |
| 🖥️ DESKTOP | Ouvrir programme/dossier/site, ranger un dossier par type (annulable). **Confirmation à chaque action.** | Non |
| 📊 ANALYST | Analyse de CSV : stats, regroupements, tendance, seuils, rapport HTML. Chiffres calculés par le code. | Commentaire facultatif |
| 🩺 SYSTEM | Espace disque et RAM, alertes sans répétition. | Non |
| ⏰ RAPPEL | Rappels uniques ou quotidiens/hebdomadaires. | Non |
| ☀️ BRIEF | Briefing quotidien de tout ce que les agents ont vu. | Résumé facultatif |
| 💬 COMPAGNON | Envoie les messages spontanés de tes compagnons (voir section Compagnon). | Facultatif |

**Sécurité** : aucun agent n'a la moindre permission au départ ; tu les accordes un par un
(Autorisations). Les actions qui modifient des fichiers ou lancent des programmes demandent en plus ta
confirmation à chaque fois. VISION ne lit que l'adresse de caméra que tu indiques. Tout est dans le Journal.

**24 h/24** : les agents travaillent tant que FANIX est lancé et que le PC est allumé. Fermer la fenêtre
laisse FANIX dans la zone de notification (clic droit pour quitter). Réglages : lancement avec Windows,
démarrage automatique du cerveau, notifications, pause globale.

### Dans le chat
- **Recherche web** (liste « 🌐 Web ») : en mode *auto*, FANIX cherche sur internet quand la question
  porte sur l'actualité, un prix, la météo… et cite ses sources. Sans accès web, il doit dire qu'il ne peut
  pas vérifier au lieu d'inventer.
- Commandes : `/web question` · `/reseau` · `/systeme` · `/briefing` · `/rappel 18:30 | message` · `/agents` · `/aide`.

### Limites à connaître
- Un modèle de 7-9 Md de paramètres très compressé (ex. IQ2) se trompe plus facilement : pour les résumés
  d'agents, un Q4_K_M est nettement plus fiable. Les agents calculent eux-mêmes les chiffres et les alertes.
- VISION : pas de flux RTSP, et pas de description d'image par IA (le modèle ne voit pas les images).
- La recherche web utilise DuckDuckGo puis Wikipédia en secours ; si DuckDuckGo change sa page, la recherche
  peut se dégrader (le message d'erreur le dira).

## 6 bis. Compagnon virtuel (nouveau en V1.3)

Bouton **💬 Compagnon** (barre latérale du chat, ou écran de démarrage pour relire l'historique).

1. **Crée un personnage** : modèle prêt (Léa, Maya, Inès) ou personnalisé — prénom, ton prénom/surnom, relation
   (amie, confidente, compagne), personnalité, manière de parler, histoire, émojis, longueur des réponses, photo.
2. **Discute** : les réponses arrivent en direct. Le personnage garde le même caractère d'une fois sur l'autre.
3. **Mémoire longue** : toutes les quelques discussions, quand tu es inactif, FANIX retient automatiquement les
   faits importants (prénom, goûts, projets…) et résume les vieux échanges, pour que le personnage s'en souvienne
   malgré la petite fenêtre de contexte. Bouton **Souvenirs** : voir, ajouter, supprimer, tout oublier.
4. **Messages spontanés** (à activer dans « Personnage ») : bonjour le matin, prise de nouvelles après une
   absence, dates importantes (une par ligne : `14/02 Anniversaire de Sarah`). Horaires de silence réglables.
   **Jamais plus d'un message sans réponse** : si tu ne réponds pas, elle n'insiste pas. Notification Windows,
   même si la fenêtre est réduite. Sans cerveau allumé, elle envoie des phrases simples prévues à l'avance.

Garde-fous intégrés : le personnage ne prétend pas être humain si tu le demandes sincèrement, ne culpabilise
jamais et ne cherche pas à te retenir, pas de contenu sexuel explicite, et il t'encourage vers tes proches ou
une aide de ton pays si tu sembles aller très mal. Les données restent sur ton PC (`data\fanix.db`).
La voix et l'avatar animé sont prévus pour la version suivante.

## 7. FANIX.exe (facultatif)

`CONSTRUIRE_EXE.bat` → `dist\FANIX\FANIX.exe`. Un antivirus peut signaler un exécutable non signé.

## 8. Vérifié / non vérifié

Vérifié automatiquement (`python -m unittest discover -s tests`, 74 tests) : configuration, SQLite,
lecture des métadonnées GGUF, calcul du réglage automatique (Qwen2.5-7B, Qwen3.5-9B, Llama, 4 et 8 Go),
formats de prompt, désactivation de la réflexion, streaming réel (API native et OpenAI), annulation,
lancement/arrêt du moteur, erreurs, téléchargeur, permissions, API locale, planificateur, les 9 agents (avec serveurs web et caméra de test), commandes du chat. Ces tests utilisent un faux
serveur (`tests/fake_kobold.py`) et de faux fichiers GGUF **uniquement pour les tests** ; l'application ne
simule jamais une réponse.

**Non vérifié** : Windows avec ta vraie RX 580, le vrai KoboldCpp et tes vrais modèles ; la lecture de la
VRAM dans le registre Windows ; l'affichage Qt ; les vitesses réelles. Ton premier lancement est la vraie
validation : envoie-moi `data\fanix.log` et le journal du moteur si quelque chose coince.
