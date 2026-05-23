#!/usr/bin/env python3
"""
playwright_create_testplan.py

Cria uma nova Test Plan no Jira a partir de PLTFAT-11904:
  1. Pergunta Sprint e Issue ao usuario
  2. Monta o nome: PLTFAT-13044-TP-Tokens-RT2_Platafo-S4
  3. Navega para PLTFAT-11904 > Execute > With Test Execution
  4. Preenche o formulario (tipo Test Plan, resumo, descricao, versoes, sprint, team, datas)
  5. Apos criar, adiciona todos os 148 testes via API (POST /testplan/{key}/test)
"""

import re
import time
from datetime import datetime, timedelta

from playwright.sync_api import sync_playwright

JIRA_BASE_URL  = "https://jira.bradesco.com.br:8443"
NON_FUNCTIONAL = "PLTFAT-11904"


# ─── Perguntas iniciais ───────────────────────────────────────────────────────

def ask_inputs() -> tuple:
    print("\n" + "=" * 60)
    print("CRIAR TEST PLAN")
    print("=" * 60)

    print("\nSprint atual:")
    sprint = input("Sprint [ex: Tokens-RT2_Platafo-S4]: ").strip()
    if not sprint:
        sprint = "Sprint"

    print("\nNumero da Issue destino:")
    issue_num = input("Issue [ex: PLTFAT-13044]: ").strip().upper()
    if not issue_num:
        issue_num = "PLTFAT-00000"

    tp_name = f"{issue_num}-TP-{sprint}"
    print(f"\n  -> Nome da Test Plan: {tp_name}")
    print("\n" + "=" * 60)
    return sprint, issue_num, tp_name


# ─── Login ────────────────────────────────────────────────────────────────────

def wait_for_login(page):
    page.wait_for_load_state("domcontentloaded")
    try:
        if page.locator("#login-form").is_visible(timeout=2000):
            print("Faca login no Jira e pressione Enter para continuar...")
            input()
            page.wait_for_timeout(2000)
    except Exception:
        pass


# ─── Leitura de campos da issue PLTFAT-11904 ─────────────────────────────────

def get_fix_version(page) -> str:
    """Le Versoes Corrigidas do campo #fixfor-val na pagina atual."""
    try:
        raw = page.locator("#fixfor-val").first.inner_text(timeout=4000)
        val = re.sub(r'\s+', ' ', raw).strip()
        # Remove texto do icone de edicao
        val = re.sub(r'Clique para editar', '', val).strip()
        if val and val != "Nenhum":
            return val
    except Exception:
        pass
    return ""


# ─── Coleta de testes via JQL ─────────────────────────────────────────────────

def fetch_test_keys(page) -> list:
    """Coleta todas as keys de testes vinculados a PLTFAT-11904 via JQL."""
    all_keys = []
    start_at = 0
    max_results = 100
    jql = (
        f"issue+in+linkedIssues%28%22{NON_FUNCTIONAL}%22%29"
        f"+AND+issuetype+%3D+Test"
    )

    print(f"\nColetando testes de {NON_FUNCTIONAL}...")
    while True:
        result = page.evaluate(f"""
            async () => {{
                try {{
                    const url = '/rest/api/2/search?jql={jql}'
                              + '&fields=key&maxResults={max_results}&startAt={start_at}';
                    const resp = await fetch(url, {{
                        credentials: 'include',
                        headers: {{'Accept': 'application/json'}}
                    }});
                    if (!resp.ok) return {{ok: false, status: resp.status}};
                    const data = await resp.json();
                    return {{ok: true, data: data}};
                }} catch(e) {{
                    return {{ok: false, error: e.toString()}};
                }}
            }}
        """)

        if not isinstance(result, dict) or not result.get('ok'):
            print(f"  [ERRO] JQL falhou: {result}")
            break

        data   = result.get('data', {})
        issues = data.get('issues', []) if isinstance(data, dict) else []
        if not issues:
            break

        for issue in issues:
            key = issue.get('key', '')
            if key.startswith('PLTFAT-'):
                all_keys.append(key)

        total     = data.get('total', 0)
        start_at += len(issues)
        print(f"  [JQL] {len(all_keys)}/{total} coletados")
        if start_at >= total:
            break

    return all_keys


# ─── Criacao da Test Plan via UI ──────────────────────────────────────────────

def create_test_plan_ui(page, tp_name: str, sprint: str, fix_version: str) -> str:
    """
    Executa o fluxo:
      PLTFAT-11904 > Execute > With Test Execution > preenche form > Criar
    Retorna a key da Test Plan criada (ex: PLTFAT-13100) ou '' se falhar.
    """
    today   = datetime.now()
    end_day = today + timedelta(days=7)
    today_str = today.strftime("%d/%m/%Y %H:%M")
    end_str   = end_day.strftime("%d/%m/%Y %H:%M")
    fix_to_use = fix_version if fix_version else sprint

    print(f"\n  Begin Date : {today_str}")
    print(f"  End Date   : {end_str}")
    print(f"  Fix Version: {fix_to_use}")

    # 1. Garante que estamos na pagina da issue
    page.goto(f"{JIRA_BASE_URL}/browse/{NON_FUNCTIONAL}", wait_until="domcontentloaded")
    page.wait_for_timeout(3000)

    # 2. Clica no botao Execute
    print("  Clicando em Execute...")
    page.locator("#raven-requirement-execute-button").click(timeout=8000)
    page.wait_for_timeout(1200)

    # 3. Seleciona "With Test Execution"
    print("  Selecionando 'With Test Execution'...")
    page.locator(
        "#raven-requirement-execute-dropdown a:has-text('With Test Execution'), "
        "a[role='menuitem']:has-text('With Test Execution')"
    ).first.click(timeout=6000)
    page.wait_for_timeout(2500)

    # 4. Tipo de Item → Test Plan
    print("  Tipo de Item: Test Plan")
    it = page.locator("#issuetype-field")
    it.click()
    it.press("Control+a")
    it.fill("Test Plan")
    page.wait_for_timeout(1000)
    page.locator(
        ".suggestions li:has-text('Test Plan'), "
        "[role='option']:has-text('Test Plan'), "
        ".aui-list-item:has-text('Test Plan')"
    ).first.click(timeout=6000)
    page.wait_for_timeout(2000)

    # 5. Resumo
    print(f"  Resumo: {tp_name}")
    summary = page.locator("#summary")
    summary.click()
    summary.press("Control+a")
    summary.fill(tp_name)

    # 6. Descricao (editor rico ou textarea simples)
    try:
        # TinyMCE
        page.locator("#mce_0_ifr").wait_for(timeout=2000)
        page.frame_locator("#mce_0_ifr").locator("body").click()
        page.keyboard.press("Control+a")
        page.keyboard.type("TestPlan")
    except Exception:
        try:
            desc = page.locator("#description")
            if desc.is_visible(timeout=1500):
                desc.click()
                desc.press("Control+a")
                desc.type("TestPlan")
        except Exception:
            pass

    # 7. Versoes Corrigidas
    if fix_to_use:
        try:
            fv = page.locator("#fixVersions-textarea, #fixVersions").first
            if fv.is_visible(timeout=2000):
                fv.click()
                fv.fill(fix_to_use)
                page.wait_for_timeout(1000)
                page.locator(
                    f".suggestions li:has-text('{fix_to_use}'), "
                    f"[role='option']:has-text('{fix_to_use}')"
                ).first.click(timeout=4000)
        except Exception as e:
            print(f"  [AVISO] Versoes Corrigidas: {e}")

    # 8. Sprint
    try:
        sp = page.locator(
            "#customfield_10020-field, #customfield_10020-textarea, "
            "input[id*='sprint'], textarea[id*='sprint']"
        ).first
        if sp.is_visible(timeout=2000):
            sp.click()
            sp.press("Control+a")
            sp.fill(sprint)
            page.wait_for_timeout(1000)
            page.locator(
                f".suggestions li:has-text('{sprint}'), "
                f"[role='option']:has-text('{sprint}')"
            ).first.click(timeout=4000)
    except Exception as e:
        print(f"  [AVISO] Sprint: {e}")

    # 9. Team
    try:
        team = page.locator("#customfield_10401-field").first
        if team.is_visible(timeout=2000):
            team.click()
            team.press("Control+a")
            team.fill("Tokens")
            page.wait_for_timeout(1000)
            page.locator(
                ".suggestions li:has-text('Tokens'), "
                "[role='option']:has-text('Tokens')"
            ).first.click(timeout=4000)
    except Exception as e:
        print(f"  [AVISO] Team: {e}")

    # 10. Begin Date
    try:
        bd = page.locator("#customfield_19215")
        if bd.is_visible(timeout=2000):
            bd.click()
            bd.press("Control+a")
            bd.fill(today_str)
            page.keyboard.press("Escape")  # fecha datepicker
    except Exception as e:
        print(f"  [AVISO] Begin Date: {e}")

    # 11. End Date
    try:
        ed = page.locator("#customfield_19216")
        if ed.is_visible(timeout=2000):
            ed.click()
            ed.press("Control+a")
            ed.fill(end_str)
            page.keyboard.press("Escape")
    except Exception as e:
        print(f"  [AVISO] End Date: {e}")

    # 12. Clica em Criar
    print("  Clicando em Criar...")
    page.locator("#create-issue-submit").click(timeout=8000)
    page.wait_for_timeout(5000)

    # 13. Captura a key da Test Plan criada
    new_key = ""
    try:
        # Notificacao de sucesso apos criar
        notif = page.locator(
            "a.issue-created-key, "
            ".aui-message a[href*='/browse/PLTFAT-'], "
            "#aui-flag-container a[href*='/browse/PLTFAT-']"
        ).first
        href = notif.get_attribute("href", timeout=4000) or ""
        m = re.search(r'(PLTFAT-\d+)', href)
        if m:
            new_key = m.group(1)
    except Exception:
        pass

    if not new_key:
        m = re.search(r'(PLTFAT-\d+)', page.url)
        if m:
            new_key = m.group(1)

    if not new_key:
        print("  [AVISO] Nao foi possivel detectar a key automaticamente.")
        new_key = input("  Informe a key da Test Plan criada [ex: PLTFAT-13100]: ").strip().upper()

    return new_key


# ─── Adicionar testes via API ─────────────────────────────────────────────────

def add_tests_to_plan(page, plan_key: str, keys: list):
    import json as _json
    batch_size = 50
    total_added = 0

    print(f"\nAdicionando {len(keys)} testes a {plan_key} via API...")
    for i in range(0, len(keys), batch_size):
        batch      = keys[i:i + batch_size]
        batch_json = _json.dumps(batch)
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
                        body: JSON.stringify({{"add": {batch_json}}})
                    }});
                    return {{ok: resp.ok, status: resp.status}};
                }} catch(e) {{
                    return {{ok: false, error: e.toString()}};
                }}
            }}
        """)
        ok     = isinstance(result, dict) and result.get('ok', False)
        status = result.get('status') if isinstance(result, dict) else '?'
        lote   = i // batch_size + 1
        if ok:
            total_added += len(batch)
            print(f"  Lote {lote}: {len(batch)} testes → OK")
        else:
            print(f"  Lote {lote}: FALHOU (status {status})")

    return total_added


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    sprint, issue_num, tp_name = ask_inputs()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        context = browser.new_context(ignore_https_errors=True)
        page    = context.new_page()

        page.goto(f"{JIRA_BASE_URL}/browse/{NON_FUNCTIONAL}", wait_until="domcontentloaded")
        wait_for_login(page)
        page.wait_for_timeout(2000)

        # Le fixVersions da issue
        fix_version = get_fix_version(page)
        print(f"  Versoes Corrigidas em {NON_FUNCTIONAL}: '{fix_version or 'Nenhum'}'")

        # Coleta testes
        test_keys = fetch_test_keys(page)
        print(f"  -> {len(test_keys)} testes encontrados")

        if not test_keys:
            print("[ERRO] Nenhum teste coletado. Abortando.")
            browser.close()
            return

        # Cria a Test Plan via UI
        print(f"\nCriando Test Plan '{tp_name}'...")
        new_key = create_test_plan_ui(page, tp_name, sprint, fix_version)

        if not new_key:
            print("[ERRO] Nao foi possivel criar a Test Plan.")
            browser.close()
            return

        print(f"\n  Test Plan criada: {new_key}")

        # Navega para a nova Test Plan e adiciona testes via API
        page.goto(f"{JIRA_BASE_URL}/browse/{new_key}", wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        added = add_tests_to_plan(page, new_key, test_keys)

        print(f"\n{'='*60}")
        print(f"CONCLUIDO!")
        print(f"  Test Plan criada  : {new_key}")
        print(f"  Nome              : {tp_name}")
        print(f"  Testes adicionados: {added}/{len(test_keys)}")
        print(f"  URL: {JIRA_BASE_URL}/browse/{new_key}")
        print(f"{'='*60}")

        input("\nPressione Enter para fechar o browser...")
        browser.close()


if __name__ == "__main__":
    main()
