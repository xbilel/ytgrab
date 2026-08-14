# ytgrab

Colle un lien vidéo, récupère le fichier en mp4 ou mp3. Marche avec n'importe quel site pris en charge par [yt-dlp](https://github.com/yt-dlp/yt-dlp) (YouTube, Vimeo, Twitter/X, Twitch, SoundCloud…), supporte les playlists complètes (téléchargement en `.zip`).

## Déployer gratuitement (aucune installation locale)

1. **Mets ce dossier sur GitHub** — crée un nouveau repo et pousse ces fichiers (`app.py`, `requirements.txt`, `Dockerfile`, `render.yaml`, `.dockerignore`, `.gitignore`).

   Si tu ne l'as jamais fait :
   ```bash
   cd ytgrab
   git init
   git add .
   git commit -m "ytgrab"
   git branch -M main
   git remote add origin https://github.com/TON-PSEUDO/ytgrab.git
   git push -u origin main
   ```
   (crée d'abord le repo vide sur github.com, sans README, avant le push)

2. **Va sur [render.com](https://render.com)** et crée un compte gratuit (tu peux te connecter directement avec GitHub).

3. **New +** → **Web Service** → connecte ton repo `ytgrab`.

4. Render détecte automatiquement le `Dockerfile` (grâce à `render.yaml`) et propose le plan **Free**. Clique **Create Web Service**.

5. Attends la fin du build (quelques minutes la première fois — il installe ffmpeg + les dépendances Python). Une fois prêt, Render te donne une URL du style `https://ytgrab-xxxx.onrender.com` — c'est ton app, en ligne, accessible depuis n'importe quel appareil.

## Limites du plan gratuit Render à connaître

- **Mise en veille après inactivité** : si personne n'utilise l'app pendant ~15 min, elle s'endort. La prochaine visite prend 30-60 secondes le temps qu'elle redémarre (normal, pas un bug).
- **Ressources limitées** (RAM/CPU) : suffisant pour un usage perso occasionnel, pas pour des dizaines de téléchargements simultanés.
- **Stockage éphémère** : les fichiers téléchargés temporairement sont perdus à chaque redéploiement — sans impact ici puisque `app.py` les supprime déjà juste après l'envoi au navigateur.

## Mettre à jour l'app

Modifie `app.py` (tout le HTML/CSS/JS est dans la variable `HTML_PAGE`), puis :
```bash
git add .
git commit -m "description du changement"
git push
```
Render redéploie automatiquement à chaque push sur `main` (grâce à `autoDeploy: true` dans `render.yaml`).

## Tester en local avant de pousser (optionnel)

```bash
pip install -r requirements.txt
python app.py
```
→ http://127.0.0.1:8000 (nécessite [ffmpeg](https://ffmpeg.org/) installé localement).

## Avertissement

Usage personnel. Télécharger du contenu protégé par le droit d'auteur sans autorisation peut violer les CGU des plateformes et, selon le contexte, la loi applicable.
