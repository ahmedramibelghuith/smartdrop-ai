# SmartDrop AI

**English** | [Français](README.fr.md)

SmartDrop gives your files clear names and puts them in the right folder. It reads a file, suggests a
name and one of your existing folders, and moves the file once you approve.

![Platform: Windows](https://img.shields.io/badge/platform-Windows-0f766e)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776ab)
![Chrome and Edge](https://img.shields.io/badge/extension-Chrome%20%7C%20Edge-4285f4)
[![License: AGPL v3](https://img.shields.io/badge/license-AGPL%20v3-blue)](LICENSE)

![The desktop app listing six files with suggested names and folders](docs/images/desktop.png)

## Contents

- [Features](#features)
- [Installation](#installation)
- [Usage](#usage)
- [Settings](#settings)
- [Privacy](#privacy)
- [How it works](#how-it-works)
- [Development](#development)
- [Troubleshooting](#troubleshooting)
- [Known limits](#known-limits)
- [License](#license)

## Features

**Desktop app**

- Suggests names and folders for a whole folder of files at once
- Lists new files as they arrive in your downloads folder
- Finds duplicates by content and sets the extra copies aside for you to review
- Keeps a history, and can undo a single move or a whole batch

**Browser extension**

- Suggests a name and folder when a download finishes
- Lets you save, edit the suggestion, or keep the original

**Both**

- Learn from the folders you choose and the names you correct
- Never overwrite or delete your files, and move nothing without your approval
- Work without an OpenAI key, using analysis on your computer only

<img src="docs/images/extension.png" alt="The extension popup suggesting a name and four folders for a downloaded PDF" width="400">

## Installation

You need Windows, [Python 3.12 or later](https://www.python.org/downloads/) and
[Node.js 20 or later](https://nodejs.org).

1. From the project folder, run the setup script in PowerShell:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
   ```

2. Open `chrome://extensions` or `edge://extensions` and turn on **Developer mode**.
3. Choose **Load unpacked** and select `%LOCALAPPDATA%\SmartDrop\extension`.

Everything is installed in `%LOCALAPPDATA%\SmartDrop`. To update, run the script again, then reload the
extension.

| Option | Effect |
| --- | --- |
| `-NoSemantic` | Skips the language model, a large download. Folders are then matched by words, which is less accurate. |
| `-NoExtension` | Skips the browser extension, so Node.js is not needed. |
| `-NoRegister` | Does not connect the browsers or add a Start menu shortcut. |

## Usage

### Organize existing files

1. Start **SmartDrop AI** from the Start menu.
2. Choose a folder, select **List files**, then **Analyze**.
3. Check the suggestions. Double-click a name to edit it, or pick another folder from the list.
4. Select **Apply checked**. To reverse it, open **History**.

### Organize downloads

When a download finishes, the extension opens with its suggestion. If the browser window is not active,
you get a notification instead. Choose **Save file** or **Keep original**.

## Settings

| Setting | Purpose |
| --- | --- |
| API key and model | Your OpenAI key, and the model to use (default: `gpt-5.4-mini`) |
| Style, date and language | How names are written, for example `quarterly_budget_review` |
| Your rules | Your own naming instructions, such as "Company - Invoice number" |
| Folders SmartDrop may suggest | Where destinations are looked for (default: Documents) |
| Downloads | The folder to watch while the app is open |

If the `OPENAI_API_KEY` environment variable is set, it is used instead of the saved key.

## Privacy

With an OpenAI key saved, SmartDrop sends the following for each file it analyzes:

- the file's name and type, and up to 6,000 characters of its text;
- the website it came from, for downloads;
- the names of the 15 closest folders, your naming rules, and up to 8 past name corrections.

Requests ask OpenAI not to store the response. Full paths, images and scanned pages are not sent.

**The extension analyzes every download by default**, except in private windows. You can turn this off
at the bottom of its popup. To send nothing at all, turn off OpenAI in the app's settings.

The key is kept in Windows Credential Manager.

## How it works

```mermaid
flowchart LR
    E[Browser extension] -- native messaging --> H[Native host]
    H -- local HTTP --> S[Service]
    D[Desktop app] -- local HTTP --> S
    S --> F[(Files and SQLite)]
    S -. optional .-> O[OpenAI API]
```

For each file, the service extracts the text, ranks your folders by similarity, asks OpenAI for a title
and the best folder, then applies your naming style. It reads PDF, Word, PowerPoint, Excel, HTML and
plain text files, and the file list of ZIP archives.

The app or the extension starts the service when needed, and it stops after 30 idle minutes.

**Security**

- The service listens on `127.0.0.1` only and requires a random token, renewed at each start.
- The native host accepts only this extension's ID.
- The extension can move only a file it has analyzed, and only to a folder it was offered.
- Each move is recorded before it happens, so an interrupted one is detected at the next start.

| Path | Contents |
| --- | --- |
| `backend/src/smartdrop/` | Engine, service and native host (Python, FastAPI) |
| `backend/src/smartdrop/desktop/` | Desktop app (PySide6) |
| `backend/tests/` | Tests |
| `extension/` | Browser extension (WXT, React, TypeScript) |
| `scripts/setup.ps1` | Setup and update script |

## Development

Run the backend tests in a virtual environment:

```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest -n auto
```

Check and build the extension:

```powershell
cd extension
npm ci
npm run typecheck
npm run build
```

If the project is inside WSL, work from a copy on a Windows drive: npm does not run in
`\\wsl.localhost` folders. The setup script handles this for you.

Set `SMARTDROP_HOME` to keep test data apart from your real settings and history.

## Troubleshooting

| Problem | Solution |
| --- | --- |
| The extension says the desktop app is not installed | Run the setup script again, then restart the browser. |
| The status shows "Matching by words" | The language model is still loading, or was skipped with `-NoSemantic`. |
| The service does not start | Read `%LOCALAPPDATA%\SmartDrop\service.log`. |
| You want to disconnect the browsers | Run `%LOCALAPPDATA%\SmartDrop\venv\Scripts\smartdrop-register.exe --remove`. |

## Known limits

- Only Windows is supported.
- The interface is in English.
- Images and scanned PDFs are named from their filename, because there is no text recognition (OCR).
- After a download is moved, the browser's own list shows it as deleted.

## License

Copyright (C) 2026 Ahmed Rami Belghuith

SmartDrop is free software under the [GNU Affero General Public License](LICENSE), version 3 or later.
You may use, change and share it. If you distribute it, or let others use a modified version over a
network, you must offer them its source code under the same license. It comes with no warranty.
