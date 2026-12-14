# MYSTERYBOT AI 3.0 — DÉMARRAGE GRATUIT SUR iPHONE

## Ce que permet ce mode gratuit
- GitHub Actions lance une génération à 12 h, 17 h et 21 h (heure de Paris).
- Les MP4 sont conservés comme artefacts téléchargeables pendant 7 jours.
- L'iPhone sert à lancer manuellement un workflow et télécharger les vidéos depuis GitHub.
- `STORY_MODE=template` n'utilise aucune API LLM payante : il choisit parmi des scripts fictifs intégrés.
- Edge TTS et Pexels peuvent dépendre de services externes et de leurs conditions/quotas. Pexels est facultatif.

## Limites importantes
- Le planning GitHub Actions peut être retardé et n'est pas garanti à la minute.
- Les workflows planifiés nécessitent le dépôt sur la branche par défaut et l'activation d'Actions.
- Pour les dépôts privés, GitHub applique des quotas de minutes et de stockage selon le forfait. Les dépôts publics utilisent les runners standard hébergés sans frais selon la documentation GitHub.
- Les histoires du mode `template` sont des récits pré-écrits et sélectionnés automatiquement, pas une génération IA originale à chaque exécution.
- Pour des histoires générées par IA, ajoute une clé OpenAI dans les secrets GitHub et passe la variable de dépôt `STORY_MODE` à `openai`. L'API est facturée séparément de ChatGPT.
- Le tableau de bord FastAPI du pack précédent n'est pas utilisé dans cette voie gratuite. Une API persistante et un stockage durable pour un tableau de bord interactif demandent un hébergement adapté. Render Free s'endort après 15 minutes et ne fournit pas de disque persistant ni de tâches planifiées gratuites.

## Installation depuis un iPhone
1. Télécharge et décompresse le ZIP avec l'app Fichiers.
2. Dans Safari, ouvre https://github.com et crée un compte gratuit si nécessaire.
3. Crée un dépôt nommé `mysterybot-ai`. Pour cette première version, choisis **Public** afin de bénéficier des runners GitHub Actions standard sans frais. Ne mets jamais de clé API dans le code.
4. Dans le dépôt, utilise **Add file > Upload files**. Téléverse tous les fichiers du dossier du projet, y compris le dossier `.github/workflows/` et son fichier `generate.yml`. Si l'interface mobile ne permet pas de téléverser le dossier caché `.github`, utilise GitHub Codespaces ou un ordinateur pour cette étape.
5. Ouvre l'onglet **Actions** du dépôt et active les workflows si GitHub le demande.
6. Ouvre **MysteryBot - génération des vidéos**, puis **Run workflow** pour lancer un premier test.
7. À la fin, ouvre l'exécution terminée, puis télécharge l'artefact `mysterybot-videos-...`.
8. Pour le planning, garde le workflow sur la branche par défaut. Les exécutions apparaîtront dans Actions.

## Passer aux scripts IA (facultatif, payant)
1. Dans GitHub : Settings > Secrets and variables > Actions > New repository secret.
2. Nom : `OPENAI_API_KEY`; valeur : ta clé API OpenAI.
3. Dans Settings > Secrets and variables > Actions > Variables, crée `STORY_MODE` avec la valeur `openai`.
4. Vérifie ton budget API sur la plateforme OpenAI. Ne partage jamais la clé.

## Utilisation Pexels (facultatif)
Ajoute le secret `PEXELS_API_KEY` dans les paramètres GitHub pour télécharger des séquences d'ambiance. Sans clé, le programme génère des fonds graphiques de secours.
