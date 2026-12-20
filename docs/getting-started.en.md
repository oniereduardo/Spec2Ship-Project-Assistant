# Getting Started · Spec2Ship Project Assistant

> [Leer esta guía en español](getting-started.es.md)

This guide takes you from zero to registering your projects, connecting your AI agents, and approving your first task plan from the web dashboard.

---

## 1. Requirements

- **Git**
- **Python 3.11 or higher** (on Debian/Ubuntu: `sudo apt install python3-venv`)
- **Node.js 18 or higher** (includes `npm`)
- **Optional:** Google Chrome, Chromium, or Microsoft Edge (for exporting documents to PDF)

---

## 2. Installation

### macOS and Linux

```bash
curl -fsSL https://raw.githubusercontent.com/oniereduardo/Spec2Ship-Project-Assistant/main/install.sh | bash
```

### Windows (PowerShell 5.1+)

```powershell
irm https://raw.githubusercontent.com/oniereduardo/Spec2Ship-Project-Assistant/main/install.ps1 | iex
```

If something fails, the installer shows a link to report the error and another to the [step-by-step manual install](windows-install.md#instalación-manual) (in Spanish), which you can also choose from the start.

### What gets installed and where

| Folder | Contents |
| :--- | :--- |
| `~/.ai-orchestrator/app` | Application code (git repository, Python virtualenv, and built frontend). |
| `~/.ai-orchestrator/` | **Your data:** `config.json`, SQLite database, projects, artifacts, custom rules, skills, MCP registry, and backups. |

The installer adds `orch` to your `PATH`, starts the local backend on `http://127.0.0.1:8000` (loopback only, no login needed), and opens the web dashboard with the first-run wizard.

> **Useful options:** `ORCH_ROOT=/custom/path`, `ORCH_PORT=8080`, `--branch dev`, `--no-start`, `--no-path`.

---

## 3. First run with the onboarding wizard

When you open `http://127.0.0.1:8000` for the first time, a 6-step wizard walks you through setup (switch between **Español** and **English** on step 1 or anytime using the `ES | EN` toggle in the header):

1. **Language & workspace folder:** choose your language and point to the folder containing your repositories (e.g. `~/Projects` or `~/workspace`).
2. **Register projects:** the wizard scans the folder, detects each stack and analyzer (Flutter, Spring Boot, JS/TS, Python, Go, Rust, .NET, Laravel, Django, etc.), and assigns project colors.
   - After registration, Spec2Ship builds the **Use-Case Network** showing modules and cross-module dependencies.
   - If your language isn't listed, you can add a declarative analyzer in **Settings › Analyzers** without writing code.
3. **Configure agents:** pick the tools you use (**Claude Code**, **Antigravity**, **OpenCode**, Cursor, Codex, Gemini CLI, or a custom agent).
   - **Automatic delivery** (Claude Code, Antigravity, and OpenCode): installs a hook/plugin in the agent's config so dashboard messages and plan approvals reach it automatically at the start of each turn. You always get a diff preview first, and a `.orch-bak` backup is saved before modifying any file.
   - **Spec2Ship instructions:** adds a fenced block to the agent's global instructions file (`~/.claude/CLAUDE.md`, `~/.gemini/GEMINI.md`, or `~/.config/opencode/AGENTS.md`) telling it where the rules live and how to report via `orch`. Existing instructions are never overwritten.
4. **Integrations (optional):** connect GitLab, GitHub, or Basecamp. Credentials are stored in your OS keychain (macOS Keychain, Linux Secret Service, or Windows Credential Manager).
5. **Starter rules:** apply a base rule pack (Neutral, Flutter, Web, or Python) without overwriting existing files.
6. **Summary & autostart (optional):** optionally enable starting the backend automatically on login.

---

## 4. Connecting integrations

Configure or test integrations anytime from **Settings › Integrations**:

- **GitLab:** your instance URL (e.g. `https://gitlab.com`) and a read-only Personal Access Token (`read_api`). Enables remote branches, open merge requests, and pipelines in **Repository**. If the token lacks a permission, the test says so and links to the page to create a correct one. If your company uses a proxy that inspects HTTPS and its certificate is not installed on the computer, “Test route” lets you trust it for that connection (see `docs/git-egress.md`).
- **GitHub:** API URL (`https://api.github.com`) and a read-only Personal Access Token (`repo` / `actions:read`). Shows open pull requests and GitHub Actions runs in **Repository**.
- **Basecamp:** OAuth credentials (`client_id`, `client_secret`, `refresh_token`) and account ID. Lets you publish monthly reports as sprint to-dos from **Artifacts** (always with preview and explicit confirmation).

**Projects on different servers or accounts.** Use “+ Another GitLab/GitHub connection” to add as many connections as you need, each with its own name, URL, and token (e.g. `gitlab.com` and your company's GitLab, or two GitHub accounts). Each project automatically uses the connection whose server matches its remote. If it needs another one (two accounts on the same server, an SSH alias…), pick it in **Repository › Connection**. Each token is only sent to its own connection's server.

---

## 5. Task workflow with plan approval

The recommended workflow to coordinate agents while keeping control over changes:

1. **Create a task** from **Task board** (or CLI: `orch task new "Add pagination" --priority high --agent "Claude Code"`).
2. **Technical plan:** the agent submits its plan with:
   ```bash
   orch plan <code> -f plan.md
   ```
   The task enters `pending_review` and shows up under **Needs your attention** on the Dashboard.
3. **Review and approve in the dashboard:** open the task drawer, review the plan, and choose:
   - **Approve plan:** moves the task to **Implementation** and sends an approval message to the agent's inbox (delivered automatically if automatic delivery is enabled).
   - **Request changes:** leave feedback; the task returns to planning and the agent receives your comments.
4. **Implementation, tests, and handoffs:**
   - Agents log progress (`orch log`), report test runs (`orch test`), and hand off work to another agent (`orch handoff`).
   - Message any agent directly from **Agents** or from the **Chat** tab inside any task.
5. **Artifacts:** plans, QA reports, project maps, or documents saved by agents (`orch artifact save`) appear in **Artifacts**, ready to preview and export to **PDF**, **Word (DOCX)**, or **Markdown**.

---

## 6. Daily commands

| Command | Description |
| :--- | :--- |
| `orch open [folder]` | Starts the backend if stopped and opens the dashboard (scoped to the folder's project). |
| `orch status` | Shows active tasks and unread messages. |
| `orch tasks` | Lists tasks for the current project (`--all` for all projects). |
| `orch inbox` | Reads unread messages for the active agent (`ORCH_AGENT`). |
| `orch version` | Prints the installed version and running backend version. |
| `orch update` | Pulls the latest release, updates dependencies, rebuilds the UI, and restarts. |
| `~/.ai-orchestrator/start.sh` / `stop.sh` | Starts or stops the backend on macOS/Linux (`start.ps1` / `stop.ps1` on Windows). |
| `orch-test` | Runs all backend and frontend tests in an isolated temp folder without touching your data. |

---

## 7. Backups and trash

- **Trash (**Settings › Trash**):** deleted tasks and artifacts are kept for 30 days and can be restored with one click.
- **Backups (**Settings › Backups**):** an automatic backup is made once a day in `~/.ai-orchestrator/backups` and the last 14 are kept.

---

## 8. Troubleshooting

- **`orch: command not found`:** open a new terminal so the updated `PATH` loads (or run `~/.ai-orchestrator/bin/orch`).
- **Port 8000 is already in use:** set `"port": 8080` in `~/.ai-orchestrator/config.json` (or install with `ORCH_PORT=8080`) and restart with `stop.sh && start.sh`.
- **PDF export unavailable:** check **Settings › System** to verify Chrome, Chromium, or Edge is installed and detected.
- **Agent doesn't receive messages automatically:** check hook status in **Settings › System** and click **Install** or **Repair** (or read manually with `orch inbox`).
