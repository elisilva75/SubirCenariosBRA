#!/usr/bin/env python3
"""
Sincroniza os testes entre PLTFAT-11904 (Non Functional Task) e PLTFAT-13044 (Test Plan).
- Coleta keys de ambas as páginas
- Issues em 11904 mas não em 13044 → adiciona via "Add Tests > Existing Tests"
- Issues em 13044 mas não em 11904 → remove via menu "..." > "Remove"
- Nenhum duplicado tolerado em nenhuma das listas
"""

import json
import os
import re
from playwright.sync_api import sync_playwright

PROGRESS_FILE = os.path.join(os.path.dirname(__file__), "ui_create_progress.json")


def load_keys_from_progress() -> set:
    """Lê ui_create_progress.json e retorna set com todos os PLTFAT-xxxxx criados."""
    try:
        with open(PROGRESS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        created = data.get("created", {})
        keys = {v for v in created.values() if isinstance(v, str) and v.startswith("PLTFAT-")}
        print(f"  [progress.json] {len(keys)} keys carregadas de {PROGRESS_FILE}")
        return keys
    except Exception as e:
        print(f"  [progress.json] Falha ao ler arquivo: {e}")
        return set()

JIRA_BASE_URL    = "https://jira.bradesco.com.br:8443"
NON_FUNCTIONAL   = "PLTFAT-11904"
TEST_PLAN        = "PLTFAT-13044"


# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────

def wait_for_login(page):
    page.wait_for_load_state("domcontentloaded")
    try:
        if page.locator("#login-form").is_visible(timeout=2000):
            print("Faça login no Jira e pressione Enter para continuar...")
            input()
            page.wait_for_timeout(2000)
    except Exception:
        pass


def set_max_page_size(page):
    """Força DataTables a exibir todos os registros disparando o evento change."""
    page.evaluate("""
        () => {
            document.querySelectorAll(
                'select[name*="DataTables_Table"], .dataTables_length select'
            ).forEach(sel => {
                const opts = Array.from(sel.options).map(o => o.value);
                const target = opts.includes('-1') ? '-1' : opts[opts.length - 1];
                sel.value = target;
                sel.dispatchEvent(new Event('change', { bubbles: true }));
            });
        }
    """)
    page.wait_for_timeout(2000)


def fetch_keys_xray_api(page, issue_key: str, endpoint: str, label: str):
    """
    Coleta keys via Xray REST API usando a sessão autenticada do browser.
    API usa paginação 1-based. Para apenas quando retorna lista vazia.
    """
    all_keys: set = set()
    page_num = 1
    limit = 50  # Xray retorna no máximo 50 por página

    while True:
        result = page.evaluate(f"""
            async () => {{
                try {{
                    const url = '/rest/raven/1.0/api/{endpoint}?limit={limit}&page={page_num}';
                    const resp = await fetch(url, {{
                        method: 'GET',
                        credentials: 'include',
                        headers: {{'Accept': 'application/json'}}
                    }});
                    const text = await resp.text();
                    if (!resp.ok) return {{ok: false, status: resp.status, body: text.slice(0,300)}};
                    try {{
                        return {{ok: true, data: JSON.parse(text)}};
                    }} catch(e) {{
                        return {{ok: false, error: 'JSON: ' + e.message, body: text.slice(0,300)}};
                    }}
                }} catch(e) {{
                    return {{ok: false, error: e.toString()}};
                }}
            }}
        """)

        if not isinstance(result, dict) or not result.get('ok'):
            err = result.get('status') or result.get('error', '?') if isinstance(result, dict) else '?'
            body = result.get('body', '') if isinstance(result, dict) else ''
            print(f"  [{label}] API falhou (status={err}) body={body!r:.100}")
            return None

        data = result.get('data', [])
        if not isinstance(data, list) or len(data) == 0:
            break  # sem mais resultados

        for item in data:
            key = item.get('key', '')
            if key.startswith('PLTFAT-'):
                all_keys.add(key)

        print(f"  [{label}] API pág {page_num}: {len(data)} itens (total {len(all_keys)})")
        page_num += 1

    return all_keys


def collect_keys_screen(page, label: str) -> set:
    """Coleta keys pela tela usando .dataTables_info para detectar mudança de página."""
    all_keys: set = set()
    page_num = 0
    MAX_PAGES = 20

    while page_num < MAX_PAGES:
        try:
            page.wait_for_selector('input.bulkEdit', timeout=5000)
        except Exception:
            pass

        result = page.evaluate("""
            () => {
                const keys = [];
                document.querySelectorAll('tr').forEach(tr => {
                    const inp = tr.querySelector('input.bulkEdit');
                    if (!inp) return;
                    const key = inp.id || inp.value || '';
                    if (key && key.startsWith('PLTFAT-')) keys.push(key);
                });
                const infoEl = document.querySelector('.dataTables_info');
                const infoText = infoEl ? infoEl.textContent.trim() : '';
                return { keys: keys, infoText: infoText };
            }
        """)

        if not isinstance(result, dict):
            break

        keys = result.get('keys', [])
        info_text = result.get('infoText', '')

        before = len(all_keys)
        all_keys.update(keys)
        new = len(all_keys) - before
        page_num += 1
        print(f"  [{label}] Tela pág {page_num}: {len(keys)} brutas / {new} novas (total {len(all_keys)}) [{info_text}]")

        try:
            nxt = page.locator(
                "a.paginate_button.next:not(.paginate_button_disabled), "
                "a[id$='_next']:not(.disabled)"
            ).first
            if nxt.count() == 0:
                break
            cls = nxt.get_attribute("class") or ""
            if "disabled" in cls:
                break

            nxt.click()

            # Aguarda o texto do DataTables info mudar (mais confiável que detectar first_key)
            if info_text:
                escaped = info_text.replace("'", "\\'")
                try:
                    page.wait_for_function(
                        f"""() => {{
                            const el = document.querySelector('.dataTables_info');
                            const t = el ? el.textContent.trim() : '';
                            return t !== '' && t !== '{escaped}';
                        }}""",
                        timeout=8000
                    )
                except Exception:
                    page.wait_for_timeout(2000)
            else:
                page.wait_for_timeout(2000)
        except Exception:
            break

    print(f"  [{label}] Total pela tela: {len(all_keys)}")
    return all_keys


def fetch_keys_jql(page, jql: str, label: str) -> set:
    """Coleta keys via Jira REST search API (/rest/api/2/search) usando JQL."""
    all_keys: set = set()
    start_at = 0
    max_results = 100

    while True:
        result = page.evaluate(f"""
            async () => {{
                try {{
                    const url = '/rest/api/2/search?jql={jql}&fields=key&maxResults={max_results}&startAt={start_at}';
                    const resp = await fetch(url, {{
                        method: 'GET',
                        credentials: 'include',
                        headers: {{'Accept': 'application/json'}}
                    }});
                    const text = await resp.text();
                    if (!resp.ok) return {{ok: false, status: resp.status, body: text.slice(0,300)}};
                    try {{
                        return {{ok: true, data: JSON.parse(text)}};
                    }} catch(e) {{
                        return {{ok: false, error: 'JSON: ' + e.message, body: text.slice(0,300)}};
                    }}
                }} catch(e) {{
                    return {{ok: false, error: e.toString()}};
                }}
            }}
        """)

        if not isinstance(result, dict) or not result.get('ok'):
            err = result.get('status') or result.get('error', '?') if isinstance(result, dict) else '?'
            body = result.get('body', '') if isinstance(result, dict) else ''
            print(f"  [{label}] JQL API falhou (status={err}) body={body!r:.150}")
            return set()

        data = result.get('data', {})
        issues = data.get('issues', []) if isinstance(data, dict) else []
        if not issues:
            break

        for issue in issues:
            key = issue.get('key', '')
            if key.startswith('PLTFAT-'):
                all_keys.add(key)

        total = data.get('total', 0)
        start_at += len(issues)
        print(f"  [{label}] JQL: {len(all_keys)}/{total} carregados")
        if start_at >= total:
            break

    return all_keys


def collect_all_keys(page, label: str, issue_key: str) -> set:
    """Coleta keys via JQL, Xray API ou tela como fallback."""
    if issue_key == NON_FUNCTIONAL:
        # linkedIssues é o JQL correto para NonFunctional Task
        jql_queries = [
            f'issue+in+linkedIssues%28%22{issue_key}%22%29+AND+issuetype+%3D+Test',
        ]
        for jql in jql_queries:
            print(f"  [{label}] Tentando JQL: {jql[:70]}...")
            keys = fetch_keys_jql(page, jql, label)
            if len(keys) > 0:
                print(f"  [{label}] Total via JQL: {len(keys)}")
                return keys

        endpoints = [
            f"requirement/{issue_key}/test",
            f"testedissue/{issue_key}/test",
        ]
    else:
        endpoints = [
            f"testplan/{issue_key}/test",
        ]

    for endpoint in endpoints:
        print(f"  [{label}] Tentando Xray API: {endpoint}")
        result = fetch_keys_xray_api(page, issue_key, endpoint, label)
        if result is not None and len(result) > 0:
            print(f"  [{label}] Total via API: {len(result)}")
            return result

    # Fallback: coleta pela tela
    print(f"  [{label}] Usando coleta pela tela...")
    screen_keys = collect_keys_screen(page, label)

    if issue_key == NON_FUNCTIONAL and len(screen_keys) <= 50:
        print(f"  [{label}] Tela retornou apenas {len(screen_keys)} — usando progress.json")
        return load_keys_from_progress()

    return screen_keys


# ──────────────────────────────────────────────
# Operações no Test Plan (PLTFAT-13044)
# ──────────────────────────────────────────────

def add_tests_to_plan_api(page, keys: list) -> dict:
    """
    Adiciona uma lista de tests ao Test Plan via Xray REST API em lotes de 50.
    Retorna dict {key: True/False} com resultado de cada key.
    POST /rest/raven/1.0/api/testplan/{TEST_PLAN}/test
    Body: {"add": ["KEY1", "KEY2", ...]}
    """
    results = {}
    batch_size = 50

    for i in range(0, len(keys), batch_size):
        batch = keys[i:i + batch_size]
        batch_json = str(batch).replace("'", '"')
        result = page.evaluate(f"""
            async () => {{
                try {{
                    const resp = await fetch('/rest/raven/1.0/api/testplan/{TEST_PLAN}/test', {{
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
        ok = isinstance(result, dict) and result.get('ok', False)
        for key in batch:
            results[key] = ok
        status = result.get('status') if isinstance(result, dict) else '?'
        print(f"    Lote {i//batch_size + 1}: {len(batch)} keys → {'OK' if ok else f'FALHOU (status {status})'}")

    return results


def remove_tests_from_plan_api(page, keys: list) -> dict:
    """
    Remove uma lista de tests do Test Plan via Xray REST API em lotes de 50.
    DELETE /rest/raven/1.0/api/testplan/{TEST_PLAN}/test
    Body: {"remove": ["KEY1", "KEY2", ...]}
    """
    import json as _json
    results = {}
    batch_size = 50

    for i in range(0, len(keys), batch_size):
        batch = keys[i:i + batch_size]
        batch_json = _json.dumps(batch)
        result = page.evaluate(f"""
            async () => {{
                try {{
                    const resp = await fetch('/rest/raven/1.0/api/testplan/{TEST_PLAN}/test', {{
                        method: 'POST',
                        credentials: 'include',
                        headers: {{
                            'Content-Type': 'application/json',
                            'Accept': 'application/json'
                        }},
                        body: JSON.stringify({{"remove": {batch_json}}})
                    }});
                    const body = await resp.text();
                    return {{ok: resp.ok, status: resp.status, body: body.slice(0, 200)}};
                }} catch(e) {{
                    return {{ok: false, error: e.toString()}};
                }}
            }}
        """)
        ok = isinstance(result, dict) and result.get('ok', False)
        status = result.get('status') if isinstance(result, dict) else '?'
        body_txt = result.get('body', '') if isinstance(result, dict) else ''
        for key in batch:
            results[key] = ok
        print(f"    Lote {i//batch_size + 1}: {len(batch)} keys → {'OK' if ok else f'FALHOU (status {status}) {body_txt!r:.80}'}")

    return results


# ──────────────────────────────────────────────
# Criar Test Plan
# ──────────────────────────────────────────────

def fetch_required_fields(page, issue_key: str) -> dict:
    """Busca fixVersions e Sprint da issue de referência para reutilizar na criação do Test Plan."""
    result = page.evaluate(f"""
        async () => {{
            try {{
                const resp = await fetch('/rest/api/2/issue/{issue_key}?fields=fixVersions,customfield_10100', {{
                    method: 'GET',
                    credentials: 'include',
                    headers: {{'Accept': 'application/json'}}
                }});
                const text = await resp.text();
                if (!resp.ok) return {{ok: false, status: resp.status, body: text.slice(0, 200)}};
                return {{ok: true, data: JSON.parse(text)}};
            }} catch(e) {{
                return {{ok: false, error: e.toString()}};
            }}
        }}
    """)
    fields = {}
    if isinstance(result, dict) and result.get('ok'):
        data_fields = result.get('data', {}).get('fields', {})
        versions = data_fields.get('fixVersions', [])
        if versions:
            fields['fixVersions'] = [{"id": v["id"]} for v in versions if "id" in v]
        sprint = data_fields.get('customfield_10100')
        if sprint:
            if isinstance(sprint, list) and sprint:
                s = sprint[0]
                if isinstance(s, dict) and "id" in s:
                    fields['customfield_10100'] = s["id"]
                elif isinstance(s, str):
                    # Formato: "Sprint@...[id=12345,rapidViewId=...,name=...]"
                    m = re.search(r'\bid=(\d+)', s)
                    if m:
                        fields['customfield_10100'] = int(m.group(1))
            elif isinstance(sprint, dict) and "id" in sprint:
                fields['customfield_10100'] = sprint["id"]
            elif isinstance(sprint, int):
                fields['customfield_10100'] = sprint
    return fields


def create_test_plan_api(page, project_key: str, summary: str, extra_fields: dict = None) -> str | None:
    """Cria um novo Test Plan no projeto via Jira REST API e retorna a key criada.
    Trata automaticamente sprint fechado ou obrigatório pedindo o nome ao usuário.
    """
    import json as _json

    def _try_create(fields_dict: dict):
        payload = _json.dumps({"fields": fields_dict})
        return page.evaluate(f"""
            async () => {{
                try {{
                    const resp = await fetch('/rest/api/2/issue', {{
                        method: 'POST',
                        credentials: 'include',
                        headers: {{
                            'Content-Type': 'application/json',
                            'Accept': 'application/json'
                        }},
                        body: JSON.stringify({payload})
                    }});
                    const text = await resp.text();
                    if (!resp.ok) return {{ok: false, status: resp.status, body: text.slice(0, 400)}};
                    try {{
                        return {{ok: true, data: JSON.parse(text)}};
                    }} catch(e) {{
                        return {{ok: false, error: 'JSON: ' + e.message, body: text.slice(0, 400)}};
                    }}
                }} catch(e) {{
                    return {{ok: false, error: e.toString()}};
                }}
            }}
        """)

    def _find_sprint_id(sprint_name: str):
        """Busca ID do sprint pelo nome via Greenhopper picker API."""
        import urllib.parse
        q = urllib.parse.quote(sprint_name)
        return page.evaluate(f"""
            async () => {{
                const resp = await fetch('/rest/greenhopper/1.0/sprint/picker?query={q}', {{
                    credentials: 'include',
                    headers: {{'Accept': 'application/json'}}
                }});
                if (!resp.ok) return null;
                const data = await resp.json();
                const list = data.suggestions || [];
                return list.length > 0 ? list[0].id : null;
            }}
        """)

    def _sprint_error(body: str) -> bool:
        b = body.lower()
        return 'sprint' in b and ('required' in b or 'obrigat' in b or 'ativo' in b or 'futuro' in b)

    fields = {
        "project": {"key": project_key},
        "summary": summary,
        "issuetype": {"name": "Test Plan"}
    }
    if extra_fields:
        fields.update(extra_fields)

    result = _try_create(fields)

    # Retry loop: trata erros de sprint (fechado ou obrigatório)
    for _attempt in range(2):
        if isinstance(result, dict) and result.get('ok'):
            break
        body = result.get('body', '') if isinstance(result, dict) else ''
        if not _sprint_error(body):
            break  # erro não é de sprint, não adianta retry

        if 'ativo' in body.lower() or 'futuro' in body.lower():
            print(f"  [AVISO] Sprint da referência está fechado.")
        else:
            print(f"  [AVISO] Sprint é obrigatório.")

        sprint_name = input("  Nome do sprint ativo [Enter = tentar sem sprint]: ").strip()
        if sprint_name:
            sprint_id = _find_sprint_id(sprint_name)
            if sprint_id:
                print(f"  Sprint encontrado: ID={sprint_id}")
                fields['customfield_10100'] = sprint_id
            else:
                print(f"  [AVISO] Sprint '{sprint_name}' não encontrado. Tentando sem sprint...")
                fields.pop('customfield_10100', None)
        else:
            fields.pop('customfield_10100', None)

        result = _try_create(fields)

    if isinstance(result, dict) and result.get('ok'):
        key = result.get('data', {}).get('key', '')
        if key:
            return key
        print(f"  Resposta OK mas sem 'key' na resposta: {result.get('data')}")
        return None
    else:
        err = result.get('status') or result.get('error', '?') if isinstance(result, dict) else '?'
        body = result.get('body', '') if isinstance(result, dict) else ''
        print(f"  Falha ao criar Test Plan: status={err}, body={body!r:.200}")
        return None


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────

def main():
    global NON_FUNCTIONAL, TEST_PLAN

    print(f"\n{'='*65}")
    print(f"SINCRONIZAÇÃO DE TEST PLAN")
    print(f"{'='*65}")

    # ── Pergunta a ISSUE de referência ──────────
    nf_input = input(f"ISSUE de referência [padrão: {NON_FUNCTIONAL}]: ").strip().upper()
    if nf_input:
        NON_FUNCTIONAL = nf_input

    # ── Pergunta o Test Plan (ou cria novo) ─────
    tp_input = input(f"ISSUE do Test Plan [padrão: {TEST_PLAN} | Enter em branco = criar novo]: ").strip().upper()
    create_new_plan = not tp_input
    new_plan_summary = None

    if tp_input:
        TEST_PLAN = tp_input
    else:
        new_plan_summary = f"Test Plan - {NON_FUNCTIONAL}"

    print(f"\n  Referência : {NON_FUNCTIONAL}")
    if create_new_plan:
        print(f"  Test Plan  : (criar novo: \"{new_plan_summary}\")")
    else:
        print(f"  Test Plan  : {TEST_PLAN}")
    print()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        context = browser.new_context(ignore_https_errors=True)
        page = context.new_page()

        # ── Login ────────────────────────────────
        page.goto(f"{JIRA_BASE_URL}/browse/{NON_FUNCTIONAL}", wait_until="domcontentloaded")
        wait_for_login(page)

        # ── Criar Test Plan se necessário ────────
        if create_new_plan:
            project_key = NON_FUNCTIONAL.split("-")[0]
            print(f"Criando novo Test Plan no projeto {project_key}...")
            extra_fields = fetch_required_fields(page, NON_FUNCTIONAL)
            if extra_fields:
                print(f"  Campos copiados de {NON_FUNCTIONAL}: {list(extra_fields.keys())}")
            new_key = create_test_plan_api(page, project_key, new_plan_summary, extra_fields)
            if not new_key:
                print("  ❌ Falha ao criar Test Plan. Encerrando.")
                input("\nPressione Enter para fechar o browser...")
                browser.close()
                return
            TEST_PLAN = new_key
            print(f"  ✅ Test Plan criado: {TEST_PLAN}")

        # ── Coleta ISSUE de referência ───────────
        print(f"\nColetando testes de {NON_FUNCTIONAL}...")
        page.wait_for_timeout(4000)
        keys_ref = collect_all_keys(page, NON_FUNCTIONAL, NON_FUNCTIONAL)
        print(f"  → {len(keys_ref)} testes únicos em {NON_FUNCTIONAL}")

        # ── Coleta Test Plan ─────────────────────
        print(f"\nColetando testes de {TEST_PLAN}...")
        page.goto(f"{JIRA_BASE_URL}/browse/{TEST_PLAN}", wait_until="domcontentloaded")
        page.wait_for_timeout(4000)
        keys_plan = collect_all_keys(page, TEST_PLAN, TEST_PLAN)
        print(f"  → {len(keys_plan)} testes únicos em {TEST_PLAN}")

        # ── Comparação ───────────────────────────
        progress_keys = load_keys_from_progress()
        missing_in_plan = sorted(keys_ref - keys_plan)
        # Só remove itens que são testes que criamos (estão no progress.json).
        # Test Executions nunca serão removidos.
        extra_in_plan = sorted((keys_plan - keys_ref) & progress_keys)

        print(f"\n{'='*65}")
        print(f"RELATÓRIO DE SINCRONIZAÇÃO")
        print(f"{'='*65}")
        print(f"  {NON_FUNCTIONAL} (referência) : {len(keys_ref)} testes")
        print(f"  {TEST_PLAN} (Test Plan)        : {len(keys_plan)} testes")
        print(f"  Faltando no Test Plan          : {len(missing_in_plan)}")
        print(f"  Extra no Test Plan             : {len(extra_in_plan)}")

        if missing_in_plan:
            print(f"\n  ADICIONAR ao Test Plan ({len(missing_in_plan)}):")
            for k in missing_in_plan:
                print(f"    + {k}")

        if extra_in_plan:
            print(f"\n  REMOVER do Test Plan ({len(extra_in_plan)}):")
            for k in extra_in_plan:
                print(f"    - {k}")

        if not missing_in_plan and not extra_in_plan:
            print("\n  ✅ Tudo sincronizado! Nenhuma ação necessária.")
            input("\nPressione Enter para fechar...")
            browser.close()
            return

        print()
        ans = input("Confirma sincronização? [s/N]: ").strip().lower()
        if ans != "s":
            print("Cancelado.")
            browser.close()
            return

        # ── Adicionar faltantes ao Test Plan via API ─────
        added = 0
        add_failed = []
        if missing_in_plan:
            print(f"\n--- ADICIONANDO {len(missing_in_plan)} testes ao {TEST_PLAN} via API ---")
            page.goto(f"{JIRA_BASE_URL}/browse/{TEST_PLAN}", wait_until="domcontentloaded")
            page.wait_for_timeout(3000)
            results = add_tests_to_plan_api(page, missing_in_plan)
            for key, ok in results.items():
                if ok:
                    added += 1
                else:
                    add_failed.append(key)
            print(f"  Adicionados: {added} | Falhas: {len(add_failed)}")

        # ── Remover extras do Test Plan via API ──────────
        removed = 0
        remove_failed = []
        if extra_in_plan:
            print(f"\n--- REMOVENDO {len(extra_in_plan)} testes do {TEST_PLAN} via API ---")
            page.goto(f"{JIRA_BASE_URL}/browse/{TEST_PLAN}", wait_until="domcontentloaded")
            page.wait_for_timeout(3000)
            res = remove_tests_from_plan_api(page, extra_in_plan)
            for key, ok in res.items():
                if ok:
                    removed += 1
                else:
                    remove_failed.append(key)
            print(f"  Removidos: {removed} | Falhas: {len(remove_failed)}")

        # ── Resumo ───────────────────────────────
        print(f"\n{'='*65}")
        print(f"CONCLUÍDO!")
        print(f"  Adicionados : {added}/{len(missing_in_plan)}")
        print(f"  Removidos   : {removed}/{len(extra_in_plan)}")
        if add_failed:
            print(f"  Falhas add  : {', '.join(add_failed)}")
        if remove_failed:
            print(f"  Falhas rem  : {', '.join(remove_failed)}")
        print(f"{'='*65}")

        input("\nPressione Enter para fechar o browser...")
        browser.close()


if __name__ == "__main__":
    main()
