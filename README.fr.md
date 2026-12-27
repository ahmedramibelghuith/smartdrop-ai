# SmartDrop AI

[English](README.md) | **Français**

SmartDrop donne des noms clairs à vos fichiers et les range dans le bon dossier. Il lit un fichier,
propose un nom et l'un de vos dossiers existants, puis déplace le fichier après votre accord.

![Plateforme : Windows](https://img.shields.io/badge/plateforme-Windows-0f766e)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776ab)
![Chrome et Edge](https://img.shields.io/badge/extension-Chrome%20%7C%20Edge-4285f4)
[![Licence : AGPL v3](https://img.shields.io/badge/licence-AGPL%20v3-blue)](LICENSE)

![L'application de bureau affichant six fichiers avec les noms et dossiers proposés](docs/images/desktop.png)

## Sommaire

- [Fonctionnalités](#fonctionnalités)
- [Installation](#installation)
- [Utilisation](#utilisation)
- [Paramètres](#paramètres)
- [Confidentialité](#confidentialité)
- [Fonctionnement](#fonctionnement)
- [Développement](#développement)
- [Dépannage](#dépannage)
- [Limites connues](#limites-connues)
- [Licence](#licence)

## Fonctionnalités

**Application de bureau**

- Propose des noms et des dossiers pour tout un dossier de fichiers à la fois
- Affiche les nouveaux fichiers dès leur arrivée dans votre dossier de téléchargements
- Trouve les doublons d'après leur contenu et met les copies de côté pour que vous les vérifiiez
- Conserve un historique et peut annuler un déplacement ou tout un lot

**Extension de navigateur**

- Propose un nom et un dossier à la fin de chaque téléchargement
- Vous laisse enregistrer, modifier la proposition ou garder l'original

**Les deux**

- Apprennent des dossiers que vous choisissez et des noms que vous corrigez
- N'écrasent et ne suppriment jamais vos fichiers, et ne déplacent rien sans votre accord
- Fonctionnent sans clé OpenAI, avec une analyse faite uniquement sur votre ordinateur

<img src="docs/images/extension.png" alt="La fenêtre de l'extension proposant un nom et quatre dossiers pour un PDF téléchargé" width="400">

## Installation

Il vous faut Windows, [Python 3.12 ou plus récent](https://www.python.org/downloads/) et
[Node.js 20 ou plus récent](https://nodejs.org).

1. Depuis le dossier du projet, lancez le script d'installation dans PowerShell :

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
   ```

2. Ouvrez `chrome://extensions` ou `edge://extensions` et activez le **mode développeur**.
3. Choisissez de charger l'extension non empaquetée (**Load unpacked** en anglais), puis sélectionnez
   `%LOCALAPPDATA%\SmartDrop\extension`.

Tout est installé dans `%LOCALAPPDATA%\SmartDrop`. Pour mettre à jour, relancez le script, puis
rechargez l'extension.

| Option | Effet |
| --- | --- |
| `-NoSemantic` | N'installe pas le modèle de langue, un téléchargement volumineux. Les dossiers sont alors comparés par mots, ce qui est moins précis. |
| `-NoExtension` | N'installe pas l'extension ; Node.js n'est alors pas nécessaire. |
| `-NoRegister` | Ne connecte pas les navigateurs et n'ajoute pas de raccourci au menu Démarrer. |

## Utilisation

L'interface est en anglais ; les noms des boutons sont donc cités tels quels.

### Ranger des fichiers existants

1. Lancez **SmartDrop AI** depuis le menu Démarrer.
2. Choisissez un dossier, cliquez sur **List files**, puis sur **Analyze**.
3. Vérifiez les propositions. Double-cliquez sur un nom pour le modifier, ou choisissez un autre dossier
   dans la liste.
4. Cliquez sur **Apply checked**. Pour revenir en arrière, ouvrez **History**.

### Ranger les téléchargements

À la fin d'un téléchargement, l'extension s'ouvre avec sa proposition. Si la fenêtre du navigateur n'est
pas active, vous recevez une notification. Choisissez **Save file** pour enregistrer ou **Keep original**
pour garder l'original.

## Paramètres

| Paramètre | Rôle |
| --- | --- |
| Clé API et modèle | Votre clé OpenAI et le modèle à utiliser (par défaut : `gpt-5.4-mini`) |
| Style, date et langue | La façon d'écrire les noms, par exemple `budget_trimestriel` |
| Vos règles | Vos propres consignes de nommage, comme « Société - Numéro de facture » |
| Dossiers proposés | Les emplacements où chercher une destination (par défaut : Documents) |
| Téléchargements | Le dossier à surveiller lorsque l'application est ouverte |

Si la variable d'environnement `OPENAI_API_KEY` est définie, elle remplace la clé enregistrée.

## Confidentialité

Si une clé OpenAI est enregistrée, SmartDrop envoie pour chaque fichier analysé :

- le nom et le type du fichier, et jusqu'à 6 000 caractères de son texte ;
- le site d'origine, pour les téléchargements ;
- les noms des 15 dossiers les plus proches, vos règles de nommage et jusqu'à 8 corrections de noms
  passées.

Les requêtes demandent à OpenAI de ne pas conserver la réponse. Les chemins complets, les images et les
pages numérisées ne sont pas envoyés.

**L'extension analyse tous les téléchargements par défaut**, sauf en navigation privée. Vous pouvez
désactiver cette option en bas de sa fenêtre. Pour ne rien envoyer du tout, désactivez OpenAI dans les
paramètres de l'application.

La clé est conservée dans le Gestionnaire d'identification de Windows.

## Fonctionnement

```mermaid
flowchart LR
    E[Extension de navigateur] -- messagerie native --> H[Hôte natif]
    H -- HTTP local --> S[Service]
    D[Application de bureau] -- HTTP local --> S
    S --> F[(Fichiers et SQLite)]
    S -. facultatif .-> O[API OpenAI]
```

Pour chaque fichier, le service extrait le texte, classe vos dossiers par similarité, demande à OpenAI un
titre et le meilleur dossier, puis applique votre style de nommage. Il lit les fichiers PDF, Word,
PowerPoint, Excel, HTML et texte brut, ainsi que la liste des fichiers des archives ZIP.

L'application ou l'extension démarre le service au besoin ; il s'arrête après 30 minutes d'inactivité.

**Sécurité**

- Le service n'écoute que sur `127.0.0.1` et exige un jeton aléatoire, renouvelé à chaque démarrage.
- L'hôte natif n'accepte que l'identifiant de cette extension.
- L'extension ne peut déplacer qu'un fichier qu'elle a analysé, et seulement vers un dossier proposé.
- Chaque déplacement est noté avant d'avoir lieu ; une interruption est donc détectée au démarrage
  suivant.

| Chemin | Contenu |
| --- | --- |
| `backend/src/smartdrop/` | Moteur, service et hôte natif (Python, FastAPI) |
| `backend/src/smartdrop/desktop/` | Application de bureau (PySide6) |
| `backend/tests/` | Tests |
| `extension/` | Extension de navigateur (WXT, React, TypeScript) |
| `scripts/setup.ps1` | Script d'installation et de mise à jour |

## Développement

Lancez les tests du backend dans un environnement virtuel :

```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest -n auto
```

Vérifiez et construisez l'extension :

```powershell
cd extension
npm ci
npm run typecheck
npm run build
```

Si le projet se trouve dans WSL, travaillez sur une copie placée sur un disque Windows : npm ne fonctionne
pas dans les dossiers `\\wsl.localhost`. Le script d'installation s'en charge pour vous.

Définissez `SMARTDROP_HOME` pour séparer les données de test de vos paramètres et de votre historique.

## Dépannage

| Problème | Solution |
| --- | --- |
| L'extension indique que l'application n'est pas installée | Relancez le script d'installation, puis redémarrez le navigateur. |
| L'état affiche « Matching by words » | Le modèle de langue est en cours de chargement, ou n'a pas été installé (`-NoSemantic`). |
| Le service ne démarre pas | Consultez `%LOCALAPPDATA%\SmartDrop\service.log`. |
| Vous voulez déconnecter les navigateurs | Lancez `%LOCALAPPDATA%\SmartDrop\venv\Scripts\smartdrop-register.exe --remove`. |

## Limites connues

- Seul Windows est pris en charge.
- L'interface est en anglais.
- Les images et les PDF numérisés sont nommés d'après leur nom de fichier, faute de reconnaissance de
  texte (OCR).
- Après le déplacement d'un téléchargement, la liste du navigateur l'affiche comme supprimé.

## Licence

Copyright (C) 2026 Ahmed Rami Belghuith

SmartDrop est un logiciel libre distribué sous la [licence publique générale GNU Affero](LICENSE),
version 3 ou ultérieure. Vous pouvez l'utiliser, le modifier et le partager. Si vous le distribuez, ou si
vous laissez d'autres personnes utiliser une version modifiée via un réseau, vous devez leur proposer son
code source sous la même licence. Il est fourni sans aucune garantie.
