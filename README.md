# Registre des déchets vers Peltier

Application web pour suivre l'évacuation des déchets ordinaires de l'Hôpital Al Shifa (Djibouti) vers Peltier, assurée par l'entreprise ADP. Les agents et le chauffeur remplissent **un seul formulaire court** sur une tablette ou un téléphone ; l'administratrice suit la journée depuis son bureau.

*Les noms et les chiffres visibles sur les captures sont des exemples.*

## Manuel et vidéo

https://github.com/user-attachments/assets/aad38a94-67dd-467e-81a2-b19ede7951df

- **Vidéo tutoriel** (3 min 51, voix en français) : le formulaire des agents, puis le travail du bureau. [Télécharger la vidéo](https://github.com/Obelisk999/registre-peltier/raw/main/docs/tutoriel.mp4)
- **Manuel d'utilisation** (PDF) : [Télécharger le manuel](https://github.com/Obelisk999/registre-peltier/raw/main/docs/manuel-utilisation.pdf). Il montre chaque étape avec des images ; les pages des agents peuvent être imprimées et affichées près de la tablette

## Le formulaire des agents

| **Que faites-vous ?** | **Je ramasse les sacs** | **Je suis arrivé** |
|---|---|---|
| <img src="docs/captures/vide.png" alt="Que faites-vous ?" width="240"> | <img src="docs/captures/rempli.png" alt="Je ramasse les sacs" width="240"> | <img src="docs/captures/arrivee.png" alt="Je suis arrivé" width="240"> |

- Une première question, « Que faites-vous ? », puis seulement les questions utiles :
  - **Je ramasse les sacs** : nom, service, nombre de sacs, équipement
  - **Je charge le camion** : nom, nombre de bacs, équipement
  - **Je pars à Peltier** : nom, numéro du bon de sortie
  - **Je suis arrivé à Peltier** : dépôt vérifié ou non
- La date, l'heure et la tournée se remplissent toutes seules
- Les noms et les services se choisissent dans une liste
- Une question oubliée est montrée directement à l'écran
- Si le Wi-Fi coupe, un message le dit ; un envoi parti deux fois ne compte qu'une fois

## Le bureau

![La journée vue du bureau](docs/captures/jour.png)

- Voir la journée : sacs, bacs, départs, et les 3 tableaux du registre d'origine
- Compléter les champs non demandés aux agents : moyen de déplacement, visas, état des bacs…
- Rechercher, corriger, supprimer ou imprimer
- Exporter pour Excel et télécharger une sauvegarde

| **Une tournée** | **Les anciens jours** |
|---|---|
| <img src="docs/captures/tournee.png" alt="Une tournée" width="420"> | <img src="docs/captures/liste.png" alt="Les anciens jours" width="420"> |

## Règles

- 3 services sont proposés par défaut ; « Autre service » permet d'en écrire un.
- La première saisie ouvre une tournée. L'arrivée du dernier camion la termine.
- Une tournée continue après minuit tant qu'elle est en cours. Oubliée depuis plus de 6 heures, elle ne reçoit pas les sacs du lendemain.
- Les deux agents principaux sont repris de la tournée précédente. Pour la première, l'administratrice les indique dans *Modifier*.
- Une tablette peut corriger les saisies d'aujourd'hui et d'hier. Les plus anciennes sont réservées au bureau.

## Accès et sécurité

| Qui | Accès | Ce qu'il peut faire |
|---|---|---|
| Agents et chauffeur | Tablette autorisée | Remplir le formulaire ; corriger les saisies d'aujourd'hui et d'hier |
| Administratrice | Nom et mot de passe | Tout voir, corriger, supprimer, exporter, sauvegarder et gérer les tablettes |

- **Tablettes sans mot de passe** : l'administratrice autorise chaque appareil une fois, avec un QR code à usage unique valable 15 minutes. Un appareil inconnu ne voit que la page de connexion.
- **Tablette perdue ou volée** : *Retirer* coupe son accès tout de suite.
- **Mot de passe réservé au bureau** : le compte est bloqué 15 minutes après 10 essais ratés.
- **Aucun secret dans le code** : la clé du site, l'adresse de la base et le compte administrateur viennent des variables d'environnement.

## Technologies

Python 3.13 · Django 5.2 · PostgreSQL (Neon) · Gunicorn · WhiteNoise · Segno pour les QR codes · HTML, CSS et JavaScript sans autre bibliothèque.

| Dossier | Contenu |
|---|---|
| `config/` | Réglages du projet et adresses des pages |
| `registre/` | L'application : données, règles, pages et tests |
| `registre/parametres.py` | **À modifier selon tes besoins** : les services affichés. Les questions posées sont dans `registre/fiches.py` |
| `outils/exporter_mysql.php` | Reprise des données de l'ancienne version PHP |
| `render.yaml`, `build.sh` | Mise en ligne sur Render |

## Lancer sur ton ordinateur

Il faut Python 3.13. Dans PowerShell :

```powershell
git clone https://github.com/Obelisk999/registre-peltier.git
cd registre-peltier
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:DEBUG='1'
.venv\Scripts\python.exe manage.py migrate
.venv\Scripts\python.exe manage.py createsuperuser
.venv\Scripts\python.exe manage.py runserver
```

Le site s'ouvre sur http://127.0.0.1:8000, avec une base SQLite locale. `DEBUG=1` sert uniquement sur ton ordinateur, jamais en ligne.

Lancer les 42 tests automatiques :

```powershell
.venv\Scripts\python.exe manage.py test
```

## Mettre en ligne

### 1. Créer la base sur Neon
1. Crée un compte sur https://neon.com, puis un projet **réservé à ce registre**, région **Europe (Frankfurt)**.
2. Clique sur *Connect* et copie l'adresse qui commence par `postgresql://`.

Cette adresse contient le mot de passe de la base : ne la partage pas et ne la mets jamais dans le code.

### 2. Déployer sur Render
1. Crée un compte sur https://render.com avec ton compte GitHub.
2. *New > Blueprint*, puis choisis le dépôt. Render lit le fichier `render.yaml`.
3. Remplis les valeurs demandées :

   | Variable | Valeur |
   |---|---|
   | `DATABASE_URL` | L'adresse copiée depuis Neon |
   | `ADMIN_USERNAME` | Le nom de l'administratrice |
   | `ADMIN_PASSWORD` | Un mot de passe long et unique, différent du nom. S'il est trop simple, le déploiement s'arrête |

4. Attends la fin du déploiement, puis ouvre l'adresse `https://….onrender.com`.
5. Connecte-toi, puis supprime `ADMIN_PASSWORD` dans *Environment* : il ne sert plus.

Ensuite, chaque changement envoyé sur la branche `main` met le site à jour tout seul.

### 3. Reprendre l'ancien registre (facultatif)
WampServer démarré, lance dans PowerShell, sur une seule ligne, avec tes propres chemins :

```powershell
C:\wamp64\bin\php\php8.3.28\php.exe outils\exporter_mysql.php C:\wamp64\www\registre2 "$env:USERPROFILE\Desktop\export_registre_peltier.json"
```

Sur le site, connecté en administrateur, ouvre **Réglages > Importer l'ancien registre** et choisis ce fichier. Fais-le **avant** toute saisie : l'import est refusé si le registre n'est pas vide.

### 4. Autoriser les tablettes
Page **Réglages > Tablettes** : donne un nom à la tablette, puis scanne le QR code avec elle. Tablette remplacée ou cookies effacés : *Nouveau QR code*.

### 5. Sauvegarder
Page **Réglages > Sauvegarde et Excel** : télécharge la sauvegarde `.json` chaque semaine. Elle se restaure avec *Réglages > Importer l'ancien registre*, dans un registre vide.
Ces fichiers contiennent des noms : ne les mets pas sur GitHub.

### Limites de l'offre gratuite de Render
- Sans visite pendant 15 minutes, le site s'endort. La visite suivante le réveille en 15 à 60 secondes.
- Un site endormi répond « 502 » à UptimeRobot, qui l'affiche alors *Down* : ce n'est pas une panne.
- Les 750 heures gratuites par mois sont partagées entre tous les sites du compte.
