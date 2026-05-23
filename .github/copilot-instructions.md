# Copilot Instructions - SubirCenariosBRA

## Project Overview

**SubirCenariosBRA** is a Python + Playwright automation toolkit for managing BDD test scenarios in Jira/Xray (on-premises). It reads `.feature` files (in English or Portuguese), creates `Test` issues in Jira, links them to requirement issues, and orchestrates Test Plans and Test Executions.

### Key Architecture

- **UI Automation Layer** (`playwright_*.py`): All user interactions with Jira happen via Playwright browser automation (Chrome), not API calls, to avoid Jira's aggressive rate-limiting (HTTP 429).
- **API Layer** (`sync_scenarios_*.py`): Fallback API-based syncing using Bearer tokens when UI is unavailable; handles scenarios discovery and batch operations.
- **Workflow Orchestration**: Scripts follow a strict sequence (see **Critical Workflow** below).

---

## Critical Workflow (Must-Follow Order)

The standard upload flow is strict and sequenced:

1. **`playwright_ui_create.py`** → Creates Test issues in Jira UI
   - Reads `.feature` files from local path (or loads from existing Jira issue with mode `J`)
   - Creates tests with standardized fields: Summary `[AUTO] <Feature> :: <Scenario>`, fixed fields (Tipo Teste=Funcional, Company=CI&T, etc.)
   - Saves progress to `ui_create_progress.json` for resumption after interruption
   - Links each test to a requirement issue (Non Functional Task) via "Link Issues" tab

2. **`playwright_set_construido.py`** → Transitions test status
   - Changes all tests from `Em Desenvolvimento` → `Construído` (Built)
   - Processes entire pagination on requirement issue's test listing

3. **`playwright_sync_testplan.py`** → Synchronizes Test Plan membership
   - Ensures Test Plan contains exactly the tests linked to requirement issue
   - Adds missing tests, removes excess tests
   - **Auto-creates Test Plan if missing**, copying `fixVersions` and Sprint from requirement issue

4. **`playwright_validate_and_clean.py`** → Removes duplicates & validates coverage
   - Deduplicates tests that appear multiple times
   - Validates all scenarios are covered

5. **`playwright_create_testexecution.py`** → Executes tests
   - Creates Test Execution container for all tests
   - Can create new or reuse existing Test Execution

---

## Project Structure & Key Files

```
SubirCenariosBRA/
├── playwright_*.py                    # UI automation scripts (browser-based)
│   ├── playwright_ui_create.py         # Main entry point for test creation
│   ├── playwright_set_construido.py    # Status transition
│   ├── playwright_sync_testplan.py     # Test Plan sync
│   ├── playwright_validate_and_clean.py
│   └── playwright_create_testexecution.py
│
├── sync_scenarios_to_jira.py          # API-based sync (fallback when UI unavailable)
├── sync_scenarios_safe.py             # Optimized API version with aggressive delays
├── discover_scenarios_offline.py      # Lightweight scenario discovery (no API calls)
│
├── test_auth*.py                       # Authentication validation scripts
├── inspect_*.py                        # Jira field inspection utilities
│
├── cenarios_para_subir.csv/.json      # Generated scenario exports (output)
├── ui_create_progress.json            # Progress tracking for resumable uploads
├── .env / .env.example                # Jira credentials (Bearer token, URLs)
└── requirements.txt                   # Dependencies: playwright, requests, python-dotenv
```

---

## Critical Patterns & Conventions

### 1. **Fixed Field Values** (Do Not Vary)

All tests created must have these exact field values. They are hardcoded in `playwright_ui_create.py`:

```python
FIELD_TIPO_TESTE = "Funcional"
FIELD_NIVEL_TESTER = "Aceite - UAT - Homologação Sistemas"
FIELD_TECNOLOGIA = "BackEnd"  # or others: 1-Backend, 2-Mainframe, 3-Mobile, 4-Web, 5-Desktop
FIELD_COMPANY = "CI&T"
FIELD_SOLICITANTE = "ELIANA GOMES DA SILVA"
FIELD_TEAM = "Tokens"
FIELD_TIPO_EXECUCAO = "Automatizado"
FIELD_TEST_REPOSITORY_PATH = "BToken"  # or "API", "WEB", "MOBILE"
```

**When modifying**: These values are environment/project-specific. Check `playwright_ui_create.py` lines ~40-60 before making changes.

### 2. **Test Summary Naming Convention**

Format: `[AUTO] <Feature Name> :: <Scenario Name>`

Example: `[AUTO] Ativa token MToken - Canal BCPF :: CT001 - Ativar MToken PF - iOS`

- The `[AUTO]` prefix is mandatory for filtering later
- Feature and Scenario names are parsed from `.feature` files (supports English & Portuguese keywords)

### 3. **Progress Resumption**

If `playwright_ui_create.py` is interrupted, it saves state to `ui_create_progress.json`:

```json
{
  "current_index": 42,
  "total_scenarios": 150,
  "scenarios_processed": [...],
  "timestamp": "2026-05-23T10:30:45Z"
}
```

On next run, it asks user if they want to resume. This is crucial for long uploads (150+ scenarios).

### 4. **Rate Limiting Strategy**

- **Browser UI (preferred)**: Playwright clicks buttons naturally, includes request delays. More resilient to rate limits.
- **API (fallback)**: Must include `time.sleep(5)` between requests (configurable in `sync_scenarios_safe.py`).
- **Error code 429 = Rate Limited**: Scripts can retry automatically (see `retry_with_backoff` patterns in API scripts).

### 5. **Configuration via Environment Variables** (`.env`)

```env
JIRA_BASE_URL=https://jira.bradesco.com.br:8443
JIRA_PROJECT_KEY=PLTFAT
JIRA_BEARER_TOKEN=eyJhbGc...  # OAuth Bearer token for API
```

- Always load with `from dotenv import load_dotenv; load_dotenv()`
- Use `os.getenv()` to access values

---

## Common Development Tasks

### Adding a New Script

1. **Follow naming convention**: `playwright_<action>.py` or `sync_<action>.py`
2. **Import standard utilities**:
   ```python
   from pathlib import Path
   from dotenv import load_dotenv
   import os
   import json
   import requests
   ```
3. **For UI scripts**: Use `from playwright.sync_api import sync_playwright`
4. **Include error handling**: Catch `PlaywrightTimeout`, `requests.exceptions.RequestException`
5. **Add progress file support**: Save state to JSON if interruption-prone

### Modifying Field Values

1. Edit `playwright_ui_create.py` around line 40-60 (constants section)
2. Test with one scenario first before scaling
3. Update hardcoded values in both `playwright_ui_create.py` AND `sync_scenarios_to_jira.py` if adding API support

### Debugging Jira Field Issues

Use `inspect_jira_fields.py` to dump available field names and IDs:
```bash
python inspect_jira_fields.py PLTFAT-13044  # Inspects existing issue to find field mappings
```

Output saved to `inspect_output.json` for field name → ID mapping.

---

## External Dependencies & Integration Points

- **Jira/Xray API**: `https://jira.bradesco.com.br:8443` (Bearer token auth or browser session)
- **Playwright**: Automates Chrome browser; requires `playwright install chromium` after install
- **Feature File Format**: BDD `.feature` files (Gherkin syntax, EN or PT keywords supported)
- **Authentication**: Jira login via browser (Playwright) OR Bearer token (API scripts)

---

## Performance & Constraints

- **Rate Limit**: ~1 request/second max on Jira API (enforced by 429 errors)
- **Test Creation**: ~3-5 seconds per test via UI (includes form filling + modal latency)
- **Batch Operations**: For 150+ scenarios, expect 10-15 minutes total time
- **Retry Strategy**: Automatic retry with exponential backoff (3x attempts) for transient errors

---

## Testing & Validation

- Run `test_auth.py` / `test_auth_bearer.py` to verify Jira credentials before batch operations
- Use `discover_scenarios_offline.py` to validate feature file parsing without hitting Jira
- Check `ui_create_progress.json` to verify state between script runs

