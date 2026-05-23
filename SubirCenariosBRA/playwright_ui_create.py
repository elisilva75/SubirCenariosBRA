#!/usr/bin/env python3
"""
playwright_ui_create.py

Cria cenarios de automacao no Jira/Xray via interface grafica (Playwright).
Segue o fluxo manual exato:
  1. Acessa o TestPlan PLTFAT-13044
  2. Clica em "Add Tests" -> "New Test"
  3. Preenche todos os campos no modal "Criar Item":
       - Resumo: [AUTO] <Feature> :: <Scenario>
       - Tipo de teste: Funcional
       - Nivel de Tester: Aceite - UAT - Homologacao Sistemas
       - Tecnologia/Plataforma: BackEnd
       - Company: CI&T
       - Solicitante: ELIANA GOMES DA SILVA
       - Team: Tokens
       - Tipo de Execucao: Automatizado
       - Test Repository Path: BToken
       - Test Plans: PLTFAT-13044 (pre-preenchido pelo fluxo Add Tests)
  4. Aba "Link Issues": vincula a PLTFAT-11904 como tipo "tests"
  5. Salva progresso em ui_create_progress.json (retomavel)
"""

import json
import re
import time
from pathlib import Path
from typing import Optional

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout, sync_playwright

# ─── Configuracao ─────────────────────────────────────────────────────────────

JIRA_BASE_URL = "https://jira.bradesco.com.br:8443"
PROJECT_KEY = "PLTFAT"
TEST_PLAN_KEY = "PLTFAT-13044"   # vinculado no campo Test Plans do formulario
NON_FUNCTIONAL_TASK = "PLTFAT-11904"  # pagina onde fica o painel Test Coverage (configuravel)
LINK_TO_ISSUE = "PLTFAT-11904"   # vinculado na aba Link Issues (configuravel)
FEATURES_PATH = (
    "/Users/elianags/Bradesco/Velhos AUT/"
    "gacb-aut-mtoken-activation-backend/src/test/resources/feature"
)
PROGRESS_FILE = "ui_create_progress.json"

# Segundos de espera entre cada criacao
DELAY_BETWEEN_CREATES = 3

# Campos fixos (iguais para todos os cenarios)
FIELD_TIPO_TESTE = "Funcional"
FIELD_NIVEL_TESTER = "Aceite - UAT - Homologação Sistemas"
FIELD_COMPANY = "CI&T"
FIELD_TEAM = "Tokens"

# Campos configurados interativamente no inicio da execucao
CONFIG_TECNOLOGIA = "BackEnd"      # perguntado ao usuario
CONFIG_TEST_PLANS = ""             # perguntado ao usuario (pode ficar em branco)
CONFIG_TEST_REPOSITORY = ""        # perguntado ao usuario
CONFIG_TEST_EXECUTION = ""         # perguntado ao usuario (pode ficar em branco)
CONFIG_SOURCE_JIRA_ISSUE = ""      # se preenchido, usa testes de uma Issue Jira existente (Historia)

# ─── Parsing de .feature ──────────────────────────────────────────────────────


def parse_feature_file(path: Path):
    scenarios = []
    feature_name = path.stem
    feature_re = re.compile(r"^\s*(?:Feature|Funcionalidade):\s*(.+)$", re.IGNORECASE)
    scenario_re = re.compile(
        r"^\s*(?:Scenario(?: Outline)?|Cen[aá]rio|Esquema do Cen[aá]rio|Delineamento do Cen[aá]rio):\s*(.+)$",
        re.IGNORECASE,
    )
    step_re = re.compile(
        r"^\s*(Given|When|Then|And|But|Dado|Quando|Ent[aã]o|E\b|Mas|\*)\s+(.+)$",
        re.IGNORECASE,
    )

    current = None
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = feature_re.match(line)
        if m:
            if current:
                scenarios.append(current)
            feature_name = m.group(1).strip()
            current = None
            continue
        m = scenario_re.match(line)
        if m:
            if current:
                scenarios.append(current)
            title = m.group(1).strip()
            current = {
                "feature": feature_name,
                "scenario": title,
                "summary": title,   # apenas o titulo, sem prefixo
                "steps": [],
            }
            continue
        if current:
            m = step_re.match(line)
            if m:
                current["steps"].append(f"{m.group(1).capitalize()} {m.group(2).strip()}")
    if current:
        scenarios.append(current)
    return scenarios


def split_steps(steps: list) -> tuple:
    """
    Divide os steps em Action / Data / Expected Result.
      Action          = primeiro step (Given)
      Data            = steps intermediarios (2o ate penultimo)
      Expected Result = ultimo step (Then)
    """
    if not steps:
        return "", "", ""
    if len(steps) == 1:
        return steps[0], "", ""
    if len(steps) == 2:
        return steps[0], "", steps[1]
    return steps[0], "\n".join(steps[1:-1]), steps[-1]


def discover_scenarios():
    root = Path(FEATURES_PATH).expanduser().resolve()
    seen, all_s = set(), []
    for f in sorted(root.rglob("*.feature")):
        for s in parse_feature_file(f):
            k = s["summary"].lower()
            if k not in seen:
                seen.add(k)
                all_s.append(s)
    return all_s


# ─── Progresso ────────────────────────────────────────────────────────────────


def load_progress():
    p = Path(PROGRESS_FILE)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"created": {}, "errors": []}


def save_progress(progress):
    Path(PROGRESS_FILE).write_text(
        json.dumps(progress, indent=2, ensure_ascii=False), encoding="utf-8"
    )


# ─── Busca de testes existentes via UI (sem REST API) ────────────────────────


def fetch_existing_auto_tests_via_ui(page: Page) -> dict:
    """
    Navega pela pagina de busca do Jira para encontrar testes ja existentes.
    Retorna dict {summary_normalizado: issue_key}.
    Pagina em blocos de 50 ate nao haver mais resultados.
    """
    import urllib.parse
    existing: dict = {}
    start_index = 0
    page_size = 50

    print("[INFO] Buscando testes existentes no Jira (via browser)...")

    while True:
        jql = f'project = "{PROJECT_KEY}" AND issuetype = "Test" ORDER BY created ASC'
        params = urllib.parse.urlencode({
            "jql": jql,
            "startIndex": start_index,
        })
        search_url = f"{JIRA_BASE_URL}/issues/?{params}"
        page.goto(search_url, wait_until="domcontentloaded")
        time.sleep(2.5)

        try:
            page.wait_for_selector(
                ".issue-list, .navigator-results, #issuetable, .issue-row",
                timeout=12000,
            )
        except PlaywrightTimeout:
            break

        rows = page.evaluate("""
            () => {
                const results = [];
                document.querySelectorAll('tr.issuerow, .issue-row, .list-view-row').forEach(row => {
                    const keyEl = row.querySelector('.issuekey a, [data-field-id="issuekey"] a, .issue-link');
                    const sumEl = row.querySelector('.summary a, [data-field-id="summary"] a, .issue-summary');
                    if (keyEl && sumEl) {
                        results.push({
                            key: keyEl.textContent.trim(),
                            summary: sumEl.textContent.trim(),
                        });
                    }
                });
                return results;
            }
        """)

        if not rows:
            # Tenta extrair total de resultados para saber se ha mais paginas
            break

        for row in rows:
            key = row.get("key", "").strip()
            summary = row.get("summary", "").strip()
            if key and summary:
                existing[re.sub(r"\s+", " ", summary.lower())] = key

        print(f"[INFO]   pagina startIndex={start_index}: {len(rows)} resultados, total acumulado: {len(existing)}")

        if len(rows) < page_size:
            break
        start_index += page_size
        time.sleep(1.0)

    print(f"[INFO] Total de testes existentes encontrados no Jira: {len(existing)}")
    return existing


def search_issue_by_summary(page: Page, summary: str) -> Optional[str]:
    """Busca no Jira um Test com o summary exato. Retorna a key ou None."""
    import urllib.parse
    key_re = re.compile(rf"{re.escape(PROJECT_KEY)}-\d+")
    # Escapa aspas para JQL
    safe_summary = summary.replace('"', '\\"')
    jql = f'project = "{PROJECT_KEY}" AND issuetype = "Test" AND summary = "{safe_summary}"'
    params = urllib.parse.urlencode({"jql": jql})
    search_url = f"{JIRA_BASE_URL}/issues/?{params}"
    try:
        page.goto(search_url, wait_until="domcontentloaded")
        time.sleep(2.0)
        rows = page.evaluate("""
            () => {
                const results = [];
                document.querySelectorAll('tr.issuerow, .issue-row, .list-view-row').forEach(row => {
                    const keyEl = row.querySelector('.issuekey a, [data-field-id="issuekey"] a, .issue-link');
                    if (keyEl) results.push(keyEl.textContent.trim());
                });
                return results;
            }
        """)
        for k in (rows or []):
            if key_re.match(k.strip()):
                return k.strip()
    except Exception:
        pass
    return None


# ─── Login ────────────────────────────────────────────────────────────────────


def wait_for_login(page: Page):
    print("\n[ACAO NECESSARIA] Faca login no Jira na janela aberta.")
    print("O script continuara automaticamente apos detectar o login.\n")
    start = time.time()
    for _ in range(600):
        time.sleep(1)
        url = page.url.lower()
        try:
            has_pwd = page.locator('input[type="password"]').first.is_visible(timeout=300)
        except Exception:
            has_pwd = False
        if (time.time() - start) >= 15 and "login" not in url and not has_pwd:
            try:
                page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass
            print("[OK] Login detectado!\n")
            return
    raise RuntimeError("Timeout aguardando login (10 minutos).")


# ─── Helpers de interacao com formulario Jira ────────────────────────────────


def wait_modal(page: Page):
    """Aguarda o modal de criacao de issue estar visivel."""
    page.wait_for_selector(
        "#create-issue-dialog, #issue-create, form#issue-create, #summary",
        timeout=15000,
    )
    time.sleep(0.8)


def fill_text_field(page: Page, field_id: str, value: str):
    """Preenche campo de texto simples pelo id."""
    try:
        f = page.locator(f"#{field_id}").first
        f.wait_for(state="visible", timeout=5000)
        f.click()
        f.press("Control+a")
        f.fill(value)
    except Exception:
        pass


def select_dropdown_option(page: Page, field_id: str, value: str, timeout: int = 4000):
    """Seleciona uma opcao em dropdown select nativo."""
    try:
        page.locator(f"#{field_id}").select_option(label=value, timeout=timeout)
    except Exception:
        # Tenta select2
        try:
            container = page.locator(
                f'#{field_id}-container, [id="{field_id}"] ~ .select2-container, '
                f'[id*="{field_id}"].select2-container'
            ).first
            container.click(timeout=2000)
            time.sleep(0.5)
            inp = page.locator(".select2-input:visible, .select2-search__field:visible").first
            inp.fill(value)
            time.sleep(1.2)
            page.locator(
                f'.select2-result:has-text("{value}"), '
                f'.select2-results__option:has-text("{value}")'
            ).first.click(timeout=timeout)
        except Exception:
            pass


def select_radio(page: Page, label_text: str):
    """Seleciona radio button pelo label visivel."""
    try:
        page.locator(f"label:has-text('{label_text}')").first.click(timeout=3000)
    except Exception:
        pass


def fill_select2_multivalue(page: Page, container_selector: str, value: str, timeout: int = 5000):
    """Preenche campo select2 multi-value (como Test Plans, Solicitante, etc.)."""
    try:
        container = page.locator(container_selector).first
        if not container.is_visible(timeout=2000):
            return False
        # Clica na area de input do select2
        inp_area = container.locator(".select2-choices, .select2-search").first
        inp_area.click(timeout=2000)
        time.sleep(0.3)
        inp = page.locator(".select2-input:visible, .select2-search__field:visible").first
        inp.fill(value)
        time.sleep(1.5)
        page.locator(
            f'.select2-result:has-text("{value}"), '
            f'.select2-results li:has-text("{value}"), '
            f'.select2-results__option:has-text("{value}")'
        ).first.click(timeout=timeout)
        return True
    except Exception:
        return False


# ─── Abertura do dialog via TestPlan ─────────────────────────────────────────


def open_new_test_from_testplan(page: Page):
    """
    Navega a Non Functional Task (PLTFAT-11904) onde fica o painel
    'Test Coverage' com o botao 'Add Tests -> New Test'.
    """
    url = f"{JIRA_BASE_URL}/browse/{NON_FUNCTIONAL_TASK}"
    page.goto(url, wait_until="domcontentloaded")
    time.sleep(3)

    # Clica em "Add Tests" usando o ID real confirmado pelo usuario
    add_tests = page.locator("#raven-requirement-add-tests-button")
    add_tests.wait_for(state="visible", timeout=15000)
    add_tests.click()
    time.sleep(1.0)

    # Clica em "New Test": <a role="menuitem"> com texto "New Test"
    try:
        page.locator('a[role="menuitem"]:has-text("New Test")').first.click(timeout=5000)
    except Exception:
        # Fallback: itera todos os menuitem visiveis
        items = page.locator('[role="menuitem"]').all()
        clicked = False
        for item in items:
            try:
                if item.is_visible(timeout=300) and "New Test" in (item.text_content() or ""):
                    item.click(timeout=3000)
                    clicked = True
                    break
            except Exception:
                continue
        if not clicked:
            texts = [(el.text_content() or "").strip() for el in items]
            raise RuntimeError(
                f"'New Test' nao encontrado. Itens no menu: {texts}."
            )

    wait_modal(page)


# ─── Preenchimento de cada campo do formulario ───────────────────────────────


def fill_tinymce_editors(page: Page, action_text: str, data_text: str, expected_text: str):
    """Preenche os editores TinyMCE Action/Data/Expected Result via JS API."""
    def to_html(text: str) -> str:
        if not text:
            return ""
        escaped = (
            text.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
        )
        return "<p>" + escaped.replace("\n", "</p><p>") + "</p>"

    # Aguarda os iframes dos editores aparecerem na pagina
    try:
        page.wait_for_selector(
            "#create-issue-dialog iframe[id$='_ifr'], "
            "[role='dialog'] iframe[id$='_ifr']",
            timeout=8000,
        )
        time.sleep(0.8)
    except Exception:
        pass

    try:
        page.evaluate(
            """
            (args) => {
                const [action, data, expected] = args;
                const dialog = document.getElementById('create-issue-dialog') ||
                               document.querySelector('[role="dialog"]') ||
                               document.body;

                // Descobre os IDs dos editors pelos iframes dentro do dialog
                // ex: iframe#mce_0_ifr -> editor id = "mce_0"
                const iframes = Array.from(
                    dialog.querySelectorAll('iframe[id$="_ifr"]')
                );
                const editorIds = iframes.map(ifr => ifr.id.replace('_ifr', ''));
                const editors = editorIds
                    .map(id => (typeof tinymce !== 'undefined' ? tinymce.get(id) : null))
                    .filter(Boolean);

                const contents = [action, data, expected];
                editors.forEach((ed, i) => {
                    if (contents[i]) {
                        ed.setContent(contents[i]);
                        ed.fire('change');
                    }
                });
            }
            """,
            [to_html(action_text), to_html(data_text), to_html(expected_text)],
        )
    except Exception:
        pass


def fill_general_tab(page: Page, scenario: dict):
    """Preenche a aba General com os IDs reais confirmados pelo usuario."""
    summary = scenario["summary"]
    steps = scenario.get("steps", [])
    action, data, expected = split_steps(steps)

    # Resumo: INPUT#summary — apenas o titulo do cenario
    field = page.locator("#summary").first
    field.wait_for(state="visible", timeout=12000)
    field.click()
    field.press("Control+a")
    field.fill(summary)

    # Descricao: limpa via JS (pode ser TinyMCE) e tambem via textarea nativo
    try:
        # Tenta limpar via TinyMCE se existir
        page.evaluate("""
            () => {
                if (typeof tinymce !== 'undefined') {
                    const ed = tinymce.get('description');
                    if (ed) { ed.setContent(''); ed.fire('change'); }
                }
            }
        """)
    except Exception:
        pass
    try:
        desc = page.locator("#description").first
        if desc.is_visible(timeout=2000):
            desc.click()
            desc.press("Control+a")
            desc.fill("")
    except Exception:
        pass

    # Pronto para automacao: radio #customfield_22800-1 com label "Sim"
    # Tenta check() no input e clique no label como fallback
    try:
        radio = page.locator("#customfield_22800-1")
        radio.wait_for(state="attached", timeout=5000)
        radio.scroll_into_view_if_needed()
        try:
            radio.check(timeout=3000)
        except Exception:
            # Fallback: clica no label do radio
            page.locator("label[for='customfield_22800-1']").first.click(timeout=3000)
    except Exception:
        pass

    # Tipo de teste: SELECT#customfield_20300 -> "Funcional"
    try:
        page.locator("#customfield_20300").select_option(label=FIELD_TIPO_TESTE, timeout=4000)
    except Exception:
        pass

    # Nivel de Teste: SELECT#customfield_19800
    try:
        page.locator("#customfield_19800").select_option(label=FIELD_NIVEL_TESTER, timeout=4000)
    except Exception:
        pass

    # Tecnologia/Plataforma: SELECT#customfield_19401 (valor configurado pelo usuario)
    try:
        page.locator("#customfield_19401").select_option(label=CONFIG_TECNOLOGIA, timeout=4000)
    except Exception:
        pass

    # Company: SELECT#customfield_13401 -> "CI&T"
    try:
        page.locator("#customfield_13401").select_option(label=FIELD_COMPANY, timeout=4000)
    except Exception:
        pass

    # Responsavel: "Delegar para mim" (#assign-to-me-trigger)
    try:
        page.locator("#assign-to-me-trigger").first.click(timeout=3000)
    except Exception:
        pass

    # Tipo de Execucao: Automatizado (customfield_20601-1)
    try:
        radio_exec = page.locator("#customfield_20601-1")
        radio_exec.wait_for(state="attached", timeout=4000)
        radio_exec.scroll_into_view_if_needed()
        try:
            radio_exec.check(timeout=3000)
        except Exception:
            page.locator("label[for='customfield_20601-1']").first.click(timeout=3000)
    except Exception:
        pass

    # Test Plans: TEXTAREA#customfield_19207-textarea (combobox)
    # Preenche somente se o usuario informou um valor
    if CONFIG_TEST_PLANS:
        try:
            tp_input = page.locator("#customfield_19207-textarea").first
            if tp_input.is_visible(timeout=3000):
                tp_input.click()
                tp_input.fill(CONFIG_TEST_PLANS)
                time.sleep(1.5)
                page.locator(
                    f'.suggestions li:has-text("{CONFIG_TEST_PLANS}"), '
                    f'[role="option"]:has-text("{CONFIG_TEST_PLANS}"), '
                    f'.aui-list-item:has-text("{CONFIG_TEST_PLANS}")'
                ).first.click(timeout=5000)
        except Exception:
            pass

    # Team: INPUT#customfield_10401-field (autocomplete)
    try:
        team_input = page.locator("#customfield_10401-field").first
        if team_input.is_visible(timeout=3000):
            team_input.click()
            team_input.press("Control+a")
            team_input.fill(FIELD_TEAM)
            time.sleep(1.2)
            page.locator(
                f'.suggestions li:has-text("{FIELD_TEAM}"), '
                f'[role="option"]:has-text("{FIELD_TEAM}"), '
                f'.aui-list-item:has-text("{FIELD_TEAM}")'
            ).first.click(timeout=4000)
    except Exception:
        pass

    # Test Repository Path: input readonly — clicar abre picker de arvore
    # Todos os itens ja aparecem visiveis ao abrir (AtivToken, API, WEB, MOBILE, BToken)
    if CONFIG_TEST_REPOSITORY:
        try:
            repo_input = page.locator('[name*="test-repository-cf-picker"]').first
            if repo_input.is_visible(timeout=3000):
                repo_input.click()
                time.sleep(2.0)

                # Clica diretamente no item desejado (sem expandir nada antes)
                item = page.locator(
                    f'span.raven-folder-caption:text-is("{CONFIG_TEST_REPOSITORY}"), '
                    f'span.raven-folder-name:text-is("{CONFIG_TEST_REPOSITORY}")'
                ).first
                item.wait_for(state="visible", timeout=6000)
                item.click()
                time.sleep(0.5)

                # Confirma selecao se houver botao
                try:
                    page.locator(
                        'button:has-text("Select"), button:has-text("OK"), '
                        'button:has-text("Selecionar"), button:has-text("Confirmar")'
                    ).first.click(timeout=3000)
                except Exception:
                    pass
        except Exception:
            pass

    # Action / Data / Expected Result
    if steps:
        # Navega para aba Test Details via JS (mais confiavel que click Playwright)
        try:
            page.evaluate("""
                () => {
                    const dialog = document.getElementById('create-issue-dialog') ||
                                   document.querySelector('[role="dialog"]') ||
                                   document.body;
                    // Procura qualquer elemento clicavel com texto "Test Details"
                    const all = dialog.querySelectorAll('a, li, [role="tab"], button');
                    for (const el of all) {
                        if (el.textContent.trim().toLowerCase().includes('test details')) {
                            el.click();
                            break;
                        }
                    }
                }
            """)
            time.sleep(1.5)
        except Exception:
            pass

        fill_tinymce_editors(page, action, data, expected)
        time.sleep(0.5)

        # Clica no botao Add via JS (span.css-t5emrf ou qualquer elemento com texto "Add")
        try:
            page.evaluate("""
                () => {
                    const dialog = document.getElementById('create-issue-dialog') ||
                                   document.querySelector('[role="dialog"]') ||
                                   document.body;
                    const all = dialog.querySelectorAll(
                        'button, span, [role="button"], input[type="button"]'
                    );
                    for (const el of all) {
                        const txt = el.textContent.trim();
                        if (txt === 'Add' && el.offsetParent !== null) {
                            el.click();
                            break;
                        }
                    }
                }
            """)
            time.sleep(0.8)
        except Exception:
            pass

        # Screenshot de diagnostico apos preencher Test Details
        try:
            page.screenshot(path="debug_test_details.png", full_page=False)
        except Exception:
            pass


def fill_link_issues_tab(page: Page):
    """Clica na aba Link Issues e vincula a PLTFAT-11904 como tipo 'tests'."""
    try:
        page.locator(
            "a:has-text('Link Issues'), li:has-text('Link Issues'), "
            "[data-module='link-issues'], #link-issue-tab"
        ).first.click(timeout=5000)
        time.sleep(0.8)

        # Tipo do link: SELECT#issuelinks-linktype
        # "tests" ja eh o valor padrao (selected), mas garante
        try:
            page.locator("#issuelinks-linktype").select_option(value="tests", timeout=3000)
        except Exception:
            pass

        # Issue a vincular: TEXTAREA#issuelinks-issues-textarea (combobox)
        issue_area = page.locator("#issuelinks-issues-textarea").first
        issue_area.wait_for(state="visible", timeout=5000)
        issue_area.click()
        issue_area.press("Control+a")
        issue_area.fill(LINK_TO_ISSUE)
        time.sleep(1.2)
        # Seleciona sugestao autocomplete
        try:
            page.locator(
                f'.suggestions li:has-text("{LINK_TO_ISSUE}"), '
                f'[role="option"]:has-text("{LINK_TO_ISSUE}")'
            ).first.click(timeout=3000)
        except Exception:
            pass
    except Exception:
        pass


_first_submit = True  # flag global para screenshot de diagnostico


def submit_and_capture(page: Page) -> Optional[str]:
    """Clica em Criar e captura a chave da issue criada."""
    global _first_submit

    # Screenshot antes de submeter (apenas na primeira vez)
    if _first_submit:
        try:
            page.screenshot(path="debug_before_submit.png", full_page=False)
            print("[DEBUG] Screenshot salva: debug_before_submit.png")
        except Exception:
            pass
        _first_submit = False

    btn = page.locator("#create-issue-submit").first
    btn.wait_for(state="visible", timeout=8000)
    btn.scroll_into_view_if_needed()
    # Tenta click normal primeiro, fallback JS click
    try:
        btn.click(timeout=5000)
    except Exception:
        try:
            page.evaluate("document.getElementById('create-issue-submit').click()")
        except Exception:
            pass

    # Aguarda o dialog fechar OU erros de validacao aparecerem
    try:
        page.wait_for_selector(
            "#create-issue-dialog, form#issue-create",
            state="hidden",
            timeout=20000,
        )
    except PlaywrightTimeout:
        # Verifica erros de validacao no formulario
        try:
            errors = page.locator(
                ".error, .aui-message-error, .field-error, "
                "[data-field-id] .error, .form-errors"
            ).all()
            err_texts = [e.text_content() for e in errors if e.is_visible()]
            if err_texts:
                print(f"[ERRO VALIDACAO] Campos com erro: {err_texts}")
                page.screenshot(path="debug_validation_error.png", full_page=False)
                print("[DEBUG] Screenshot de erro salva: debug_validation_error.png")
        except Exception:
            pass

    time.sleep(2.0)

    key_re = re.compile(rf"{re.escape(PROJECT_KEY)}-(\d+)")
    excluded = {NON_FUNCTIONAL_TASK, TEST_PLAN_KEY}  # nao retornar essas keys

    def valid_key(k: str) -> bool:
        return bool(k) and k not in excluded

    # Tenta 1: notificacao/flag do Jira (aui-flag, aui-message, etc.)
    try:
        flag_el = page.locator(
            ".aui-flag, .aui-message-success, .issue-created-notice"
        ).first
        flag_text = flag_el.text_content(timeout=4000) or ""
        for m in key_re.finditer(flag_text):
            k = m.group(0)
            if valid_key(k):
                return k
    except Exception:
        pass

    # Tenta 2: qualquer link /browse/PLTFAT-XXXXX visivelmente novo na pagina
    try:
        links = page.locator("a[href*='/browse/PLTFAT-']").all()
        for link in links:
            href = link.get_attribute("href") or ""
            m = key_re.search(href)
            if m and valid_key(m.group(0)):
                return m.group(0)
    except Exception:
        pass

    # Se nao capturou a key, busca no Jira pelo summary exato
    if True:  # sempre tenta buscar para garantir
        pass

    return None


def find_or_create_key(page: Page, summary: str, captured_key: Optional[str]) -> Optional[str]:
    """Se captured_key eh invalida, busca no Jira pelo summary exato."""
    excluded = {NON_FUNCTIONAL_TASK, TEST_PLAN_KEY}
    if captured_key and captured_key not in excluded:
        return captured_key
    # Busca pelo summary exato no Jira
    found = search_issue_by_summary(page, summary)
    if found and found not in excluded:
        print(f"           -> Key encontrada por busca: {found}")
        return found
    return None


# ─── Criacao completa de um Test ─────────────────────────────────────────────


def create_test_via_ui(page: Page, scenario: dict) -> Optional[str]:
    """
    Fluxo completo:
      1. Acessa PLTFAT-11904 -> Add Tests -> New Test
      2. Preenche aba General (resumo + campos + steps)
      3. Preenche aba Link Issues (PLTFAT-11904)
      4. Clica Criar -> retorna chave criada
    """
    open_new_test_from_testplan(page)
    fill_general_tab(page, scenario)
    fill_link_issues_tab(page)
    captured = submit_and_capture(page)
    return find_or_create_key(page, scenario["summary"], captured)


# ─── Main ─────────────────────────────────────────────────────────────────────


def _add_to_execution(page, exec_key: str, test_key: str):
    """Adiciona um teste a uma Test Execution via Xray REST API."""
    import json as _json
    try:
        result = page.evaluate(f"""
            async () => {{
                try {{
                    const resp = await fetch('/rest/raven/1.0/api/testexec/{exec_key}/test', {{
                        method: 'POST',
                        credentials: 'include',
                        headers: {{
                            'Content-Type': 'application/json',
                            'Accept': 'application/json'
                        }},
                        body: JSON.stringify({{"add": ["{test_key}"]}})
                    }});
                    return {{ok: resp.ok, status: resp.status}};
                }} catch(e) {{
                    return {{ok: false, error: e.toString()}};
                }}
            }}
        """)
        ok = isinstance(result, dict) and result.get('ok', False)
        if not ok:
            status = result.get('status') if isinstance(result, dict) else '?'
            print(f"           -> [AVISO] Exec vinculation falhou (status {status})")
    except Exception as e:
        print(f"           -> [AVISO] Exec vinculation erro: {e}")


def fetch_tests_from_issue(page: Page, issue_key: str) -> list:
    """
    Busca Tests vinculados a uma Issue (Historia) via Xray REST API.
    Retorna lista de dicts {key, summary}.
    """
    result = page.evaluate(f"""
        async () => {{
            try {{
                const resp = await fetch('/rest/raven/1.0/api/requirement/{issue_key}/tests?limit=1000', {{
                    credentials: 'include',
                    headers: {{'Accept': 'application/json'}}
                }});
                if (!resp.ok) return [];
                const data = await resp.json();
                return (data || []).map(t => ({{
                    key: t.key || '',
                    summary: (t.fields && t.fields.summary) ? t.fields.summary : ''
                }}));
            }} catch(e) {{
                return [];
            }}
        }}
    """)
    return result if isinstance(result, list) else []


def _add_to_testplan(page: Page, plan_key: str, test_key: str):
    """Adiciona um teste a um Test Plan via Xray REST API."""
    try:
        result = page.evaluate(f"""
            async () => {{
                try {{
                    const resp = await fetch('/rest/raven/1.0/api/testplan/{plan_key}/test', {{
                        method: 'POST',
                        credentials: 'include',
                        headers: {{
                            'Content-Type': 'application/json',
                            'Accept': 'application/json'
                        }},
                        body: JSON.stringify({{"add": ["{test_key}"]}})
                    }});
                    return {{ok: resp.ok, status: resp.status}};
                }} catch(e) {{
                    return {{ok: false, error: e.toString()}};
                }}
            }}
        """)
        ok = isinstance(result, dict) and result.get('ok', False)
        if not ok:
            status = result.get('status') if isinstance(result, dict) else '?'
            print(f"           -> [AVISO] TestPlan vinculation falhou (status {status})")
    except Exception as e:
        print(f"           -> [AVISO] TestPlan vinculation erro: {e}")


def is_construido(page: Page) -> bool:
    """Verifica se o status atual da issue e Construido."""
    try:
        lozenge = page.locator(
            "#status-val span.jira-issue-status-lozenge, "
            "#status-val .aui-lozenge"
        )
        if lozenge.count() > 0 and lozenge.first.is_visible(timeout=1500):
            text = (lozenge.first.inner_text() or "").strip().lower()
            return "constru" in text
        done = page.locator(
            "span.jira-issue-status-lozenge.jira-issue-status-lozenge-done"
        )
        return done.count() > 0 and done.first.is_visible(timeout=1000)
    except Exception:
        return False


def click_construido(page: Page) -> bool:
    """Clica no botao de transicao Construido na barra de acoes da issue."""
    for selector in [
        "#opsbar-transitions a:has-text('Construído')",
        "#opsbar-transitions span.trigger-label:has-text('Construído')",
        "ul.ops-menus a:has-text('Construído')",
        "a.issueaction-workflow-transition:has-text('Construído')",
    ]:
        try:
            btn = page.locator(selector).first
            if btn.count() > 0 and btn.is_visible(timeout=2000):
                btn.click()
                time.sleep(2)
                submit = page.locator(
                    "#issue-workflow-transition-submit, "
                    "input[name='transition'][type='submit']"
                )
                if submit.count() > 0 and submit.first.is_visible(timeout=1500):
                    submit.first.click()
                    time.sleep(2)
                return True
        except Exception:
            continue
    # Fallback via JS
    clicked = page.evaluate("""
        () => {
            const containers = [
                document.querySelector('#opsbar-transitions'),
                document.querySelector('.ops-menus'),
                document.querySelector('#opsbar-operations'),
            ];
            for (const container of containers) {
                if (!container) continue;
                for (const el of container.querySelectorAll('a, button')) {
                    const text = el.textContent || '';
                    if (text.includes('Constru') && el.offsetParent !== null) {
                        el.click();
                        return true;
                    }
                }
            }
            return false;
        }
    """)
    if clicked:
        time.sleep(2)
        try:
            submit = page.locator("#issue-workflow-transition-submit")
            if submit.count() > 0 and submit.first.is_visible(timeout=1500):
                submit.first.click()
                time.sleep(2)
        except Exception:
            pass
        return True
    return False


def create_test_plan_via_api(page, summary: str) -> str:
    """
    Cria uma nova issue do tipo 'Test Plan' no Jira via REST API.
    Retorna a key criada (ex: PLTFAT-99999) ou '' em caso de falha.
    """
    import json as _json
    payload = _json.dumps({
        "fields": {
            "project": {"key": PROJECT_KEY},
            "summary": summary,
            "issuetype": {"name": "Test Plan"}
        }
    })
    result = page.evaluate(f"""
        async () => {{
            try {{
                const resp = await fetch('/rest/api/2/issue', {{
                    method: 'POST',
                    credentials: 'include',
                    headers: {{
                        'Content-Type': 'application/json',
                        'Accept': 'application/json'
                    }},
                    body: {_json.dumps(payload)}
                }});
                const data = await resp.json();
                return {{ok: resp.ok, status: resp.status, key: data.key || '', errors: JSON.stringify(data.errors || data.errorMessages || '')}};
            }} catch(e) {{
                return {{ok: false, error: e.toString()}};
            }}
        }}
    """)
    if isinstance(result, dict) and result.get('ok') and result.get('key'):
        return result['key']
    err = result.get('errors') or result.get('error', '?') if isinstance(result, dict) else '?'
    print(f"  [ERRO] Falha ao criar Test Plan: {err}")
    return ''


def create_test_execution_via_api(page, summary: str) -> str:
    """
    Cria uma nova issue do tipo 'Test Execution' no Jira via REST API.
    Retorna a key criada (ex: PLTFAT-99999) ou '' em caso de falha.
    """
    import json as _json
    payload = _json.dumps({
        "fields": {
            "project": {"key": PROJECT_KEY},
            "summary": summary,
            "issuetype": {"name": "Test Execution"}
        }
    })
    result = page.evaluate(f"""
        async () => {{
            try {{
                const resp = await fetch('/rest/api/2/issue', {{
                    method: 'POST',
                    credentials: 'include',
                    headers: {{
                        'Content-Type': 'application/json',
                        'Accept': 'application/json'
                    }},
                    body: {_json.dumps(payload)}
                }});
                const data = await resp.json();
                return {{ok: resp.ok, status: resp.status, key: data.key || '', errors: JSON.stringify(data.errors || data.errorMessages || '')}};
            }} catch(e) {{
                return {{ok: false, error: e.toString()}};
            }}
        }}
    """)
    if isinstance(result, dict) and result.get('ok') and result.get('key'):
        return result['key']
    err = result.get('errors') or result.get('error', '?') if isinstance(result, dict) else '?'
    print(f"  [ERRO] Falha ao criar Test Execution: {err}")
    return ''


def ask_configs():
    """Pergunta ao usuario as configuracoes variaveis antes de comecar."""
    global CONFIG_TECNOLOGIA, CONFIG_TEST_PLANS, CONFIG_TEST_REPOSITORY, CONFIG_TEST_EXECUTION
    global NON_FUNCTIONAL_TASK, LINK_TO_ISSUE, TEST_PLAN_KEY, FEATURES_PATH, CONFIG_SOURCE_JIRA_ISSUE

    print("\n" + "=" * 60)
    print("CONFIGURACAO INICIAL — responda antes de comecar")
    print("=" * 60)

    print("\nCaminho dos arquivos .feature:")
    print("  J = Ja possuo cenarios criados em uma Issue Jira (Historia)")
    print(f"  (Enter para usar o padrao: {FEATURES_PATH})")
    fp = input("Caminho [ou J para Issue Jira]: ").strip()
    if fp.upper() == "J":
        issue_src = input("  Key da Issue (Historia) [ex: PLTFAT-11904]: ").strip().upper()
        CONFIG_SOURCE_JIRA_ISSUE = issue_src
        FEATURES_PATH = ""
        print(f"  -> Usando testes da issue: {CONFIG_SOURCE_JIRA_ISSUE}")
    else:
        FEATURES_PATH = fp or FEATURES_PATH
        print(f"  -> {FEATURES_PATH}")

    print("\nIssue de destino (onde os cenarios serao incluidos):")
    print(f"  (Enter para usar o padrao: {NON_FUNCTIONAL_TASK})")
    dest = input("Issue [ex: PLTFAT-11904]: ").strip().upper() or NON_FUNCTIONAL_TASK
    NON_FUNCTIONAL_TASK = dest
    LINK_TO_ISSUE = dest
    print(f"  -> {NON_FUNCTIONAL_TASK}")

    print("\nTecnologia/Plataforma:")
    print("  1. BackEnd")
    print("  2. Mainframe")
    print("  3. Mobile")
    print("  4. Web")
    print("  5. Desktop")
    choice = input("Escolha [1-5, default=1 BackEnd]: ").strip() or "1"
    tecnologia_map = {"1": "BackEnd", "2": "Mainframe", "3": "Mobile", "4": "Web", "5": "Desktop"}
    CONFIG_TECNOLOGIA = tecnologia_map.get(choice, "BackEnd")
    print(f"  -> {CONFIG_TECNOLOGIA}")

    print("\nTest Plans associated with a Test:")
    print("  S = Ja possuo uma Test Plan")
    print("  N = Nao possuo, criar uma nova")
    tp_choice = input("Voce ja possui uma Test Plan? [S/N, default=S]: ").strip().upper() or "S"

    if tp_choice == "S":
        print(f"  (Enter para usar o padrao: {TEST_PLAN_KEY})")
        tp_key = input("Informe a key da Test Plan [ex: PLTFAT-13044]: ").strip().upper() or TEST_PLAN_KEY
        TEST_PLAN_KEY = tp_key
        CONFIG_TEST_PLANS = tp_key
        print(f"  -> Usando Test Plan existente: {CONFIG_TEST_PLANS}")
    else:
        tp_summary = input("Nome da nova Test Plan [ex: Minha Test Plan]: ").strip()
        if not tp_summary:
            tp_summary = f"Test Plan - {NON_FUNCTIONAL_TASK}"
        print(f"  -> A Test Plan '{tp_summary}' sera criada ao iniciar o browser.")
        CONFIG_TEST_PLANS = f"__CREATE__{tp_summary}"  # sinaliza criacao posterior
        TEST_PLAN_KEY = ""  # sera preenchido apos criacao
    print(f"  -> {'(em branco)' if not CONFIG_TEST_PLANS else CONFIG_TEST_PLANS}")

    print("\nTest Repository Path:")
    print("  Opcoes: AtivToken / API / WEB / MOBILE / BToken")
    print("  (Enter para deixar em branco)")
    CONFIG_TEST_REPOSITORY = input("Repository Path: ").strip()
    print(f"  -> {'(em branco)' if not CONFIG_TEST_REPOSITORY else CONFIG_TEST_REPOSITORY}")

    print("\nTest Execution (vincular cada teste criado a uma execucao):")
    print("  N = Criar uma nova Test Execution automaticamente")
    print("  (ex: PLTFAT-14519 | Enter para deixar em branco)")
    te_input = input("Test Execution [ou N para criar nova]: ").strip().upper()
    if te_input == "N":
        from datetime import date
        te_summary = input(f"  Nome da Test Execution [Enter para padrao]: ").strip()
        if not te_summary:
            te_summary = f"Test Execution - {NON_FUNCTIONAL_TASK} - {date.today().strftime('%d/%m/%Y')}"
        CONFIG_TEST_EXECUTION = f"__CREATE__{te_summary}"
        print(f"  -> A Test Execution '{te_summary}' sera criada ao iniciar o browser.")
    else:
        CONFIG_TEST_EXECUTION = te_input
        print(f"  -> {'(em branco)' if not CONFIG_TEST_EXECUTION else CONFIG_TEST_EXECUTION}")

    print("\n" + "=" * 60 + "\n")
    return False  # nao eh retomada rapida


def ask_resume() -> bool:
    """Pergunta se quer retomar de onde parou (modo rapido) ou fazer nova busca completa."""
    p = Path(PROGRESS_FILE)
    if not p.exists():
        return False
    d = json.loads(p.read_text(encoding="utf-8"))
    n = len(d.get("created", {}))
    if n == 0:
        return False
    print(f"\n[INFO] Progresso salvo encontrado: {n} cenarios ja criados.")
    print("  R = Retomar de onde parou (rapido, pula busca em lote no Jira)")
    print("  N = Nova execucao com busca completa no Jira")
    ans = input("Escolha [R/N, default=R]: ").strip().upper() or "R"
    return ans == "R"


def main():
    global CONFIG_TEST_PLANS, TEST_PLAN_KEY, CONFIG_TEST_EXECUTION, FEATURES_PATH, CONFIG_SOURCE_JIRA_ISSUE

    ask_configs()
    resuming = ask_resume()
    scenarios = discover_scenarios()
    if not CONFIG_SOURCE_JIRA_ISSUE:
        print(f"Total de cenarios nos .feature: {len(scenarios)}")

    progress = load_progress()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        context = browser.new_context(ignore_https_errors=True)
        page = context.new_page()
        page.goto(JIRA_BASE_URL, wait_until="domcontentloaded")
        wait_for_login(page)

        # ── Modo: cenarios ja existem em uma Issue Jira (Historia) ───────────
        if CONFIG_SOURCE_JIRA_ISSUE:
            print(f"\n[INFO] Modo Issue Jira: buscando testes de {CONFIG_SOURCE_JIRA_ISSUE}...")

            # Cria Test Plan nova se necessario
            if CONFIG_TEST_PLANS.startswith("__CREATE__"):
                tp_summary = CONFIG_TEST_PLANS[len("__CREATE__"):]
                print(f"[INFO] Criando nova Test Plan: '{tp_summary}'...")
                new_key = create_test_plan_via_api(page, tp_summary)
                if new_key:
                    CONFIG_TEST_PLANS = new_key
                    TEST_PLAN_KEY = new_key
                    print(f"[INFO] Test Plan criada: {new_key}")
                else:
                    print("[AVISO] Nao foi possivel criar a Test Plan.")
                    CONFIG_TEST_PLANS = ""
                    TEST_PLAN_KEY = ""

            # Cria Test Execution nova se necessario
            if CONFIG_TEST_EXECUTION.startswith("__CREATE__"):
                te_summary = CONFIG_TEST_EXECUTION[len("__CREATE__"):]
                print(f"[INFO] Criando nova Test Execution: '{te_summary}'...")
                new_te = create_test_execution_via_api(page, te_summary)
                if new_te:
                    CONFIG_TEST_EXECUTION = new_te
                    print(f"[INFO] Test Execution criada: {new_te}")
                else:
                    print("[AVISO] Nao foi possivel criar a Test Execution.")
                    CONFIG_TEST_EXECUTION = ""

            jira_tests = fetch_tests_from_issue(page, CONFIG_SOURCE_JIRA_ISSUE)
            print(f"[INFO] {len(jira_tests)} testes encontrados em {CONFIG_SOURCE_JIRA_ISSUE}.")

            if not jira_tests:
                print("[AVISO] Nenhum teste encontrado. Verifique a key e as permissoes.")
                browser.close()
                return

            updated_status = 0
            linked_exec = 0
            linked_plan = 0

            for i, t in enumerate(jira_tests, start=1):
                key = (t.get("key") or "").strip()
                summary = (t.get("summary") or "").strip()
                if not key:
                    continue

                print(f"[{i:>3}/{len(jira_tests)}] {key}  {summary[:70]}")

                # Navega ate a issue e verifica/muda status
                page.goto(f"{JIRA_BASE_URL}/browse/{key}", wait_until="domcontentloaded")
                time.sleep(2.5)

                if is_construido(page):
                    print(f"           -> ja esta Construido")
                else:
                    if click_construido(page):
                        time.sleep(1.5)
                        status_ok = is_construido(page)
                        print(f"           -> Construido {'confirmado' if status_ok else '(clicou, aguarde confirmacao)'}")
                        updated_status += 1
                    else:
                        print(f"           -> [AVISO] botao Construido nao encontrado")

                # Vincula ao Test Plan se configurado
                if CONFIG_TEST_PLANS and not CONFIG_TEST_PLANS.startswith("__CREATE__"):
                    _add_to_testplan(page, CONFIG_TEST_PLANS, key)
                    linked_plan += 1

                # Vincula ao Test Execution se configurado
                if CONFIG_TEST_EXECUTION:
                    _add_to_execution(page, CONFIG_TEST_EXECUTION, key)
                    linked_exec += 1

                # Salva progresso
                norm = re.sub(r"\s+", " ", summary.lower())
                progress["created"][norm] = key
                save_progress(progress)

                time.sleep(0.8)

            print(f"\n{'='*60}")
            print(f"Testes processados         : {len(jira_tests)}")
            print(f"Atualizados p/ Construido  : {updated_status}")
            if CONFIG_TEST_PLANS:
                print(f"Vinculados ao Test Plan    : {linked_plan}")
            if CONFIG_TEST_EXECUTION:
                print(f"Vinculados a Test Execution: {linked_exec}")
            print(f"Progresso salvo em         : {PROGRESS_FILE}")
            browser.close()
            return
        # ─────────────────────────────────────────────────────────────────────

        # Cria Test Plan se o usuario pediu uma nova
        if CONFIG_TEST_PLANS.startswith("__CREATE__"):
            tp_summary = CONFIG_TEST_PLANS[len("__CREATE__"):]
            print(f"\n[INFO] Criando nova Test Plan: '{tp_summary}'...")
            new_key = create_test_plan_via_api(page, tp_summary)
            if new_key:
                CONFIG_TEST_PLANS = new_key
                TEST_PLAN_KEY = new_key
                print(f"[INFO] Test Plan criada: {new_key}")
            else:
                print("[AVISO] Nao foi possivel criar a Test Plan. Cenarios serao criados sem vinculo a Test Plan.")
                CONFIG_TEST_PLANS = ""
                TEST_PLAN_KEY = ""

        # Cria Test Execution se o usuario pediu uma nova
        if CONFIG_TEST_EXECUTION.startswith("__CREATE__"):
            te_summary = CONFIG_TEST_EXECUTION[len("__CREATE__"):]
            print(f"[INFO] Criando nova Test Execution: '{te_summary}'...")
            new_te = create_test_execution_via_api(page, te_summary)
            if new_te:
                CONFIG_TEST_EXECUTION = new_te
                print(f"[INFO] Test Execution criada: {new_te}")
            else:
                print("[AVISO] Nao foi possivel criar a Test Execution. Cenarios serao criados sem vinculo a execucao.")
                CONFIG_TEST_EXECUTION = ""

        # Monta already_done a partir do progresso salvo
        already_done: set = set()
        for s in progress["created"]:
            already_done.add(re.sub(r"\s+", " ", s.lower()))

        if not resuming:
            # Busca completa no Jira (pode demorar varios minutos)
            existing_in_jira = fetch_existing_auto_tests_via_ui(page)
            for summary_norm, key in existing_in_jira.items():
                already_done.add(summary_norm)
                if summary_norm not in progress["created"]:
                    progress["created"][summary_norm] = key
            save_progress(progress)
        else:
            print("[INFO] Modo retomada rapida: usando progresso salvo (sem busca em lote no Jira).")
            print(f"[INFO] {len(already_done)} cenarios no progresso serao pulados.")

        # Filtra pendentes por summary normalizado
        pending = []
        for s in scenarios:
            norm = re.sub(r"\s+", " ", s["summary"].lower())
            if norm not in already_done:
                pending.append(s)

        skipped = len(scenarios) - len(pending)
        print(f"Ja existem no Jira        : {skipped}")
        print(f"Pendentes nesta execucao  : {len(pending)}")

        if not pending:
            print("\nTodos os cenarios ja existem no Jira!")
            browser.close()
            return

        created_this_run = 0
        errors_this_run = []

        for i, scenario in enumerate(pending, start=1):
            summary = scenario["summary"]
            norm = re.sub(r"\s+", " ", summary.lower())
            print(f"[{i:>3}/{len(pending)}] {summary[:90]}")

            # Verificacao individual: confirma no Jira se ja existe antes de criar
            pre_check = search_issue_by_summary(page, summary)
            if pre_check:
                print(f"           -> JA EXISTE no Jira: {pre_check} (pulando)")
                progress["created"][norm] = pre_check
                already_done.add(norm)
                save_progress(progress)
                continue

            try:
                key = create_test_via_ui(page, scenario)
                if key:
                    progress["created"][norm] = key
                    already_done.add(norm)
                    save_progress(progress)
                    created_this_run += 1
                    print(f"           -> {key}")
                    # Vincula a Test Execution se informada
                    if CONFIG_TEST_EXECUTION:
                        _add_to_execution(page, CONFIG_TEST_EXECUTION, key)
                else:
                    # Ultima tentativa: busca no Jira pelo summary exato
                    fallback = search_issue_by_summary(page, summary)
                    if fallback:
                        print(f"           -> Capturado por busca: {fallback}")
                        progress["created"][norm] = fallback
                        already_done.add(norm)
                        save_progress(progress)
                        created_this_run += 1
                    else:
                        print("           -> AVISO: chave nao capturada")
                        progress["errors"].append(summary)
                        save_progress(progress)
                        errors_this_run.append(summary)
            except Exception as e:
                print(f"           -> ERRO: {e}")
                # Mesmo com erro, verifica se o Jira criou
                fallback = search_issue_by_summary(page, summary)
                if fallback:
                    print(f"           -> Encontrado no Jira apos erro: {fallback}")
                    progress["created"][norm] = fallback
                    already_done.add(norm)
                    save_progress(progress)
                    created_this_run += 1
                else:
                    progress["errors"].append(summary)
                    save_progress(progress)
                    errors_this_run.append(summary)
                try:
                    page.goto(JIRA_BASE_URL, wait_until="domcontentloaded")
                    time.sleep(2)
                except Exception:
                    pass

            time.sleep(DELAY_BETWEEN_CREATES)

        browser.close()

    print("\n" + "=" * 60)
    print(f"Criados nesta execucao    : {created_this_run}")
    print(f"Erros nesta execucao      : {len(errors_this_run)}")
    print(f"Total acumulado no Jira   : {len(progress['created'])}")
    print(f"Progresso salvo em        : {PROGRESS_FILE}")

    if errors_this_run:
        print(f"\nCenarios com erro ({len(errors_this_run)}):")
        for e in errors_this_run[:10]:
            print(f"  - {e}")


if __name__ == "__main__":
    main()
