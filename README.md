# Registre des déchets vers Peltier – version Django

## Mettre en ligne (GitHub + Neon + Render)

### 1. Envoyer le code sur GitHub
1. Crée un compte sur https://github.com et installe **GitHub Desktop** (https://desktop.github.com).
2. Dans GitHub Desktop : *File > Add local repository*, choisis le dossier `registre_django`, puis *create a repository*.
3. Clique sur *Publish repository* et laisse **Keep this code private** coché.

N'utilise pas le glisser-déposer du site GitHub : il enverrait aussi le dossier `.venv`.

### 2. Créer la base de données sur Neon
1. Crée un compte sur https://neon.com, puis un projet **réservé à ce registre** (`registre-peltier`), région **Europe (Frankfurt)**.
2. Clique sur *Connect* et copie l'adresse qui commence par `postgresql://`.

Cette adresse contient le mot de passe de la base : ne la partage pas et ne la mets pas dans le code.

### 3. Déployer sur Render
1. Crée un compte sur https://render.com avec ton compte GitHub.
2. *New > Blueprint*, puis choisis ton dépôt. Render lit le fichier `render.yaml`.
3. Remplis les valeurs demandées :
   - `DATABASE_URL` : l'adresse copiée depuis Neon
   - `ADMIN_USERNAME` : ton nom d'administrateur
   - `ADMIN_PASSWORD` : un mot de passe long et unique (s'il est trop simple, le déploiement s'arrête)
4. Attends la fin du déploiement, puis ouvre l'adresse `https://….onrender.com`.
5. Connecte-toi, puis supprime `ADMIN_PASSWORD` dans *Environment* : il ne sert plus.

### 4. Reprendre les tournées de WampServer
1. WampServer démarré, lance dans PowerShell (sur une seule ligne) :

   ```powershell
   C:\wamp64\bin\php\php8.3.28\php.exe C:\wamp64\www\registre2\registre_django\outils\exporter_mysql.php C:\wamp64\www\registre2 "$env:USERPROFILE\Desktop\export_registre_peltier.json"
   ```

2. Sur le site, connecté en administrateur, clique sur **Importer l'ancien registre** et choisis ce fichier.

Fais l'import **avant** toute saisie en ligne : il est refusé si le registre n'est pas vide.

### 5. Autoriser les tablettes
Les agents n'ont ni compte ni mot de passe. Page **Tablettes** du site, connecté en administrateur : donne un nom à la tablette, puis scanne le QR code avec elle. Le code marche une seule fois, pendant 15 minutes.

Tablette perdue ou volée : *Retirer*, elle est bloquée tout de suite. Tablette remplacée, ou cookies effacés : *Nouveau QR code*.
Le mot de passe n'ouvre que les comptes avec « Statut équipe » ; après 10 essais ratés, le compte est bloqué 15 minutes.

- **Agents, chauffeurs et tablettes** : ils commencent, remplissent et terminent les tournées. Ils peuvent compléter celles d'aujourd'hui et d'hier.
- **Administratrice** (« Statut équipe » coché) : suivi du jour, toutes les tournées, responsables et signatures, corrections, suppressions, page « Données » et exports.

Une seule tournée est en cours à la fois : la terminer permet d'en commencer une autre. Les deux agents principaux sont repris de la tournée précédente ; pour la première, l'administratrice les indique dans « Modifier la tournée ».

### 6. Sauvegarder
Page **Données** du site : télécharge la sauvegarde `.json` chaque semaine. Elle se restaure avec *Importer*, dans un registre vide.
Ces fichiers contiennent des noms : ne les mets pas sur GitHub.

## Modifier les services
Modifie `registre/parametres.py`, puis envoie le changement avec GitHub Desktop : Render redéploie tout seul.
Les champs demandés à l'écran sont dans `registre/fiches.py`.

## Lancer sur ton ordinateur
Dans le dossier `registre_django` :

```powershell
$env:DEBUG='1'
.venv\Scripts\python.exe manage.py migrate
.venv\Scripts\python.exe manage.py createsuperuser
.venv\Scripts\python.exe manage.py runserver
```

Tests : `.venv\Scripts\python.exe manage.py test` (avec `DEBUG` à 1).
