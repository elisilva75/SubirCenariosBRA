#!/usr/bin/env python3
"""
playwright_create_testexecution.py

Cria uma Test Execution a partir da Test Plan PLTFAT-13044:
  1. Pergunta configuracoes ao usuario
  2. Navega para a Test Plan > Create Test Execution > All Tests
  3. Preenche o formulario e clica em Criar
"""

import re
from datetime import date
from playwright.sync_api import sync_playwright

JIRA_BASE_URL = "https://jira.bradesco.com.br:8443"


# ─── Perguntas iniciais ───────────────────────────────────────────────────────

def ask_inputs() -> dict:
    print("\n" + "=" * 60)
    print("CRIAR TEST EXECUTION")
    print("=" * 60)

    print("\nQual a Test Plan que ira gerar a Test Execution?")
    print("  (Os testes vinculados a ela serao incluidos na execucao)")
    test_plan = input("Key da Test Plan [ex: PLTFAT-13044]: ").strip().upper()
    if not test_plan:
        test_plan = "PLTFAT-13044"

    print("\nSprint atual:")
    sprint = input("Sprint [ex: Tokens-RT2_Platafo-S4]: ").strip()

    print("\nTecnologia/Plataforma:")
    print("  1. Backend   (68300)")
    print("  2. Mainframe (68301)")
    print("  3. Mobile    (68302)")
    print("  4. Web       (68303)")
    print("  5. Desktop   (68304)")
    tec_choice = input("Escolha [1-5, default=1 Backend]: ").strip() or "1"
    tec_map = {
        "1": ("68300", "Backend"),
        "2": ("68301", "Mainframe"),
        "3": ("68302", "Mobile"),
        "4": ("68303", "Web"),
        "5": ("68304", "Desktop"),
    }
    tec_value, tec_label = tec_map.get(tec_choice, ("68300", "Backend"))
    print(f"  -> {tec_label}")

    print("\nAmbiente (customfield_20700):")
    print("  1. Open       (42400)")
    print("  2. Mainframe  (42401)")
    print("  3. Hibrido    (42402)")
    print("  0. Nenhum")
    amb1_choice = input("Escolha [0-3, default=1 Open]: ").strip() or "1"
    amb1_map = {
        "0": ("-1", "Nenhum"),
        "1": ("42400", "Open"),
        "2": ("42401", "Mainframe"),
        "3": ("42402", "Hibrido"),
    }
    amb1_value, amb1_label = amb1_map.get(amb1_choice, ("42400", "Open"))
    print(f"  -> {amb1_label}")

    print("\nAmbiente (customfield_20701):")
    print("  1. Open TU  (42403)")
    print("  2. Open TI  (42404)")
    print("  3. Open TH  (42405)")
    print("  0. Nenhum")
    amb2_choice = input("Escolha [0-3, default=1 Open TU]: ").strip() or "1"
    amb2_map = {
        "0": ("-1", "Nenhum"),
        "1": ("42403", "Open TU"),
        "2": ("42404", "Open TI"),
        "3": ("42405", "Open TH"),
    }
    amb2_value, amb2_label = amb2_map.get(amb2_choice, ("42403", "Open TU"))
    print(f"  -> {amb2_label}")

    today = date.today().strftime("%d/%m/%Y")
    print("\nDatas da Test Execution (formato dd/MM/yyyy H:mm):")
    begin_date = input(f"  Begin Date [padrão: {today} 0:00]: ").strip() or f"{today} 0:00"
    end_date   = input(f"  End Date   [padrão: {today} 0:00]: ").strip() or f"{today} 0:00"

    print("\n" + "=" * 60)
    print("\nQuais testes incluir na nova Test Execution?")
    print("  1. Todos os testes da Test Plan")
    print("  2. Somente os novos (a partir de uma key especifica)")
    scope_choice = input("Escolha [1-2, default=1 Todos]: ").strip() or "1"
    first_new_key = ""
    if scope_choice == "2":
        first_new_key = input("  Key do PRIMEIRO cenario novo [ex: PLTFAT-14525]: ").strip().upper()
        if not first_new_key:
            print("  [AVISO] Key nao informada. Incluindo todos os testes.")
            scope_choice = "1"
        else:
            print(f"  -> Incluindo apenas testes a partir de {first_new_key}")

    print("\n" + "=" * 60)
    return {
        "test_plan":     test_plan,
        "sprint":        sprint,
        "tec_value":     tec_value,
        "tec_label":     tec_label,
        "amb1_value":    amb1_value,
        "amb1_label":    amb1_label,
        "amb2_value":    amb2_value,
        "amb2_label":    amb2_label,
        "scope":         scope_choice,
        "first_new_key": first_new_key,
        "begin_date":    begin_date,
        "end_date":      end_date,
    }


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


# ─── Criacao da Test Execution ────────────────────────────────────────────────

def create_test_execution(page, cfg: dict) -> str:
    """
    Clica em Create Test Execution > All Tests, preenche o formulario e cria.
    Retorna a key da Test Execution criada.
    """
    test_plan = cfg["test_plan"]
    sprint    = cfg["sprint"]

    # 1. Navega para a Test Plan
    page.goto(f"{JIRA_BASE_URL}/browse/{test_plan}", wait_until="domcontentloaded")
    page.wait_for_timeout(3000)

    # 2. Clica em "Create Test Execution"
    print("  Clicando em 'Create Test Execution'...")
    page.locator(
        "span:has-text('Create Test Execution'), "
        "a:has-text('Create Test Execution'), "
        "button:has-text('Create Test Execution')"
    ).first.click(timeout=8000)
    page.wait_for_timeout(1500)

    # 3. Seleciona "All tests"
    print("  Selecionando 'All tests'...")
    page.locator(
        "a[role='menuitem']:has-text('All tests'), "
        "li:has-text('All tests') a, "
        ".aui-list-item a:has-text('All tests')"
    ).first.click(timeout=6000)
    page.wait_for_timeout(3000)

    # 4. Nivel / Fase de testes → Aceite - UAT - Homologação (value=15830)
    print("  Nivel: Aceite - UAT - Homologacao")
    try:
        page.locator("#customfield_13402").select_option(value="15830", timeout=4000)
    except Exception as e:
        print(f"  [AVISO] Nivel: {e}")

    # 5. Tecnologia e Plataforma
    print(f"  Tecnologia: {cfg['tec_label']}")
    try:
        page.locator("#customfield_20401").select_option(value=cfg["tec_value"], timeout=4000)
    except Exception as e:
        print(f"  [AVISO] Tecnologia: {e}")

    # 6. Sprint
    if sprint:
        print(f"  Sprint: {sprint}")
        try:
            sp = page.locator("#customfield_10100-field").first
            if sp.is_visible(timeout=3000):
                sp.click()
                sp.fill(sprint)
                page.wait_for_timeout(2000)
                sp.press("ArrowDown")
                page.wait_for_timeout(400)
                sp.press("Enter")
        except Exception as e:
            print(f"  [AVISO] Sprint: {e}")

    # 7. Team → Tokens
    print("  Team: Tokens")
    try:
        team = page.locator("#customfield_10401-field").first
        if team.is_visible(timeout=3000):
            team.click()
            team.fill("Tokens")
            page.wait_for_timeout(2000)
            team.press("ArrowDown")
            page.wait_for_timeout(400)
            team.press("Enter")
    except Exception as e:
        print(f"  [AVISO] Team: {e}")

    # 8. Abre aba Test Execution Details
    print("  Abrindo aba 'Test Execution Details'...")
    try:
        page.locator(
            "strong:has-text('Test Execution Details'), "
            "a:has-text('Test Execution Details'), "
            "label:has-text('Test Execution Details')"
        ).first.click(timeout=5000)
        page.wait_for_timeout(2000)  # aguarda os campos da aba carregarem
    except Exception as e:
        print(f"  [AVISO] Aba Test Execution Details: {e}")

    # 9. Begin Date e End Date via picker de calendário
    def _fill_date_via_picker(field_id: str, date_str: str, label: str):
        """Clica no ícone de calendário do campo e seleciona o dia/mês/ano."""
        try:
            parts = date_str.split(" ")[0].split("/")  # "dd/MM/yyyy H:mm" → ["dd","MM","yyyy"]
            target_day   = int(parts[0])
            target_month = int(parts[1])
            target_year  = int(parts[2])
        except Exception:
            print(f"  [AVISO] {label}: data inválida '{date_str}'")
            return

        print(f"  {label}: {date_str}")
        try:
            # Clica no ícone de calendário próximo ao input
            page.evaluate(f"""
                () => {{
                    const inp = document.getElementById('{field_id}');
                    if (!inp) return;
                    const parent = inp.closest('.field-group, .field-body, .aui-field-date') || inp.parentElement;
                    const icon = parent && parent.querySelector('.aui-iconfont-calendar');
                    if (icon) icon.click();
                    else {{
                        // Tenta o próximo irmão
                        let sib = inp.nextElementSibling;
                        while (sib) {{
                            if (sib.querySelector('.aui-iconfont-calendar') || sib.classList.contains('aui-iconfont-calendar')) {{
                                sib.click(); break;
                            }}
                            sib = sib.nextElementSibling;
                        }}
                    }}
                }}
            """)
            page.wait_for_timeout(800)

            # Navega para o mês/ano correto
            for _ in range(24):  # até 24 cliques de navegação
                header = page.locator(".calendar-month-year, .ui-datepicker-title, .datepicker-title").first
                if not header.is_visible(timeout=1000):
                    break
                header_text = header.inner_text()
                # Tenta extrair mês e ano do cabeçalho (ex: "maio 2026" ou "May 2026")
                months_pt = ["janeiro","fevereiro","março","abril","maio","junho",
                             "julho","agosto","setembro","outubro","novembro","dezembro"]
                months_en = ["january","february","march","april","may","june",
                             "july","august","september","october","november","december"]
                current_month = current_year = None
                text_lower = header_text.lower()
                for i, m in enumerate(months_pt + months_en):
                    if m in text_lower:
                        current_month = (i % 12) + 1
                        break
                import re as _re
                yr = _re.search(r'\d{4}', header_text)
                if yr:
                    current_year = int(yr.group())
                if current_month and current_year:
                    if current_year == target_year and current_month == target_month:
                        break
                    if (current_year, current_month) < (target_year, target_month):
                        page.locator(".calendar-next-month, .ui-datepicker-next, a.next").first.click(timeout=2000)
                    else:
                        page.locator(".calendar-prev-month, .ui-datepicker-prev, a.prev").first.click(timeout=2000)
                    page.wait_for_timeout(400)
                else:
                    break  # não conseguiu ler o cabeçalho, tenta clicar direto

            # Clica no dia
            page.locator(f"td.day.day-{target_day}, td.day-{target_day}").first.click(timeout=4000)
            page.wait_for_timeout(500)
        except Exception as e:
            print(f"  [AVISO] {label}: {e}")

    _fill_date_via_picker("customfield_19215", cfg["begin_date"], "Begin Date")
    _fill_date_via_picker("customfield_19216", cfg["end_date"],   "End Date")

    # 10. Ambiente customfield_20700
    print(f"  Ambiente (20700): {cfg['amb1_label']}")
    try:
        page.locator("#customfield_20700").select_option(value=cfg["amb1_value"], timeout=4000)
    except Exception as e:
        print(f"  [AVISO] Ambiente 20700: {e}")

    # 10. Ambiente customfield_20701
    print(f"  Ambiente (20701): {cfg['amb2_label']}")
    try:
        page.locator("#customfield_20701").select_option(value=cfg["amb2_value"], timeout=4000)
    except Exception as e:
        print(f"  [AVISO] Ambiente 20701: {e}")

    # 11. Clica em Criar
    print("  Clicando em Criar...")
    page.locator("#create-issue-submit").click(timeout=8000)

    # Aguarda o dialog fechar (sinal de que a issue foi criada)
    dialog_closed = False
    try:
        page.wait_for_selector(
            "#create-issue-dialog, form#issue-create",
            state="hidden",
            timeout=20000,
        )
        dialog_closed = True
        print("  Dialog fechado com sucesso.")
    except Exception:
        pass

    if not dialog_closed:
        # Dialog ainda visível — extrai erros de validação do formulário
        print("  [AVISO] Dialog ainda aberto após 20s. Verificando erros no formulário...")
        try:
            error_msgs = page.evaluate("""
                () => {
                    const errs = [];
                    document.querySelectorAll(
                        '.error, .aui-message.error, span.error, div.error, ' +
                        '.field-group .error, [class*="error-message"]'
                    ).forEach(el => {
                        const t = el.textContent.trim();
                        if (t) errs.push(t);
                    });
                    return [...new Set(errs)];
                }
            """)
            if error_msgs:
                print(f"  [ERRO] Campos com erro no formulário:")
                for e in error_msgs:
                    print(f"    ✗ {e}")
            else:
                print("  [AVISO] Nenhum erro detectado. Aguardando mais 10s...")
                page.wait_for_timeout(10000)
        except Exception as e:
            print(f"  [AVISO] Não foi possível ler erros: {e}")

    page.wait_for_timeout(3000)

    # 12. Captura a key criada
    test_plan_key = cfg["test_plan"]
    key_re = re.compile(r'(PLTFAT-(\d+))')
    new_key = ""

    # Estratégia 1: notificação aui-flag (link direto para a issue criada)
    for sel in [
        "#aui-flag-container a[href*='/browse/PLTFAT-']",
        ".aui-flag a[href*='/browse/PLTFAT-']",
        ".aui-message a[href*='/browse/PLTFAT-']",
        "a.issue-created-key",
        "[data-issue-key]",
    ]:
        try:
            els = page.locator(sel).all()
            for el in els:
                href = el.get_attribute("href") or el.get_attribute("data-issue-key") or ""
                m = key_re.search(href)
                if m and m.group(1) != test_plan_key:
                    new_key = m.group(1)
                    break
            if new_key:
                break
        except Exception:
            continue

    # Estratégia 2: Xray API — lista execuções da Test Plan, pega a de maior key
    # (confiável: retorna somente Test Executions, não cenários de teste)
    if not new_key:
        print("  [INFO] Buscando key via Xray API da Test Plan...")
        for attempt in range(1, 4):  # tenta até 3x com espera crescente
            try:
                page.wait_for_timeout(attempt * 3000)
                result = page.evaluate(f"""
                    async () => {{
                        const resp = await fetch(
                            '/rest/raven/1.0/api/testplan/{test_plan_key}/testexecution?limit=50&page=1',
                            {{credentials: 'include', headers: {{'Accept': 'application/json'}}}}
                        );
                        if (!resp.ok) return null;
                        const data = await resp.json();
                        if (!data || !data.length) return null;
                        let best = null, bestNum = 0;
                        for (const ex of data) {{
                            const m = (ex.key || '').match(/-(\\d+)$/);
                            if (m) {{
                                const n = parseInt(m[1]);
                                if (n > bestNum) {{ bestNum = n; best = ex.key; }}
                            }}
                        }}
                        return best;
                    }}
                """)
                if result and result != test_plan_key:
                    new_key = result
                    print(f"  [INFO] Key encontrada via Xray API (tentativa {attempt}): {new_key}")
                    break
            except Exception as e:
                print(f"  [AVISO] Xray API tentativa {attempt} falhou: {e}")

    # Estratégia 3: pede ao usuario
    if not new_key:
        print("  [AVISO] Nao foi possivel detectar a key automaticamente.")
        new_key = input("  Informe a key da Test Execution criada [ex: PLTFAT-14553]: ").strip().upper()

    return new_key


# ─── Filtragem de testes na Test Execution ──────────────────────────────────────

def _key_number(key: str) -> int:
    """Extrai o numero de uma key Jira (ex: PLTFAT-14525 -> 14525)."""
    m = re.search(r'-(\d+)$', key)
    return int(m.group(1)) if m else 0


def filter_execution_tests(page, exec_key: str, first_new_key: str):
    """
    Remove da Test Execution todos os testes com key < first_new_key.
    Usa a Xray REST API para buscar e remover em lote.
    """
    threshold = _key_number(first_new_key)
    if threshold == 0:
        print("  [AVISO] Key invalida para filtragem. Nenhum teste removido.")
        return

    print(f"\n[INFO] Buscando testes na Test Execution {exec_key}...")

    # Coleta todos os testes da execucao (paginacao com page=1,2,...)
    all_tests = []
    page_num = 1
    while True:
        result = page.evaluate(f"""
            async () => {{
                const resp = await fetch(
                    '/rest/raven/1.0/api/testexec/{exec_key}/test?limit=100&page={page_num}',
                    {{credentials: 'include', headers: {{'Accept': 'application/json'}}}}
                );
                if (!resp.ok) return {{ok: false, status: resp.status}};
                const data = await resp.json();
                return {{ok: true, items: (data || []).map(t => t.key).filter(Boolean)}};
            }}
        """)
        if not isinstance(result, dict) or not result.get('ok'):
            status = result.get('status') if isinstance(result, dict) else '?'
            print(f"  [AVISO] API retornou status {status} na pagina {page_num}.")
            break
        items = result.get('items', [])
        all_tests.extend(items)
        print(f"  Pagina {page_num}: {len(items)} testes (total {len(all_tests)})")
        if len(items) < 100:
            break
        page_num += 1

    to_remove = [k for k in all_tests if _key_number(k) < threshold]
    to_keep   = [k for k in all_tests if _key_number(k) >= threshold]

    print(f"[INFO] Total na execucao : {len(all_tests)}")
    print(f"[INFO] Manter (novos)    : {len(to_keep)}")
    print(f"[INFO] Remover (antigos) : {len(to_remove)}")

    if not to_remove:
        print("[INFO] Nenhum teste antigo para remover.")
        return

    # Remove em lotes de 50
    BATCH = 50
    removed = 0
    for i in range(0, len(to_remove), BATCH):
        batch = to_remove[i:i + BATCH]
        result = page.evaluate(f"""
            async () => {{
                const resp = await fetch('/rest/raven/1.0/api/testexec/{exec_key}/test', {{
                    method: 'POST',
                    credentials: 'include',
                    headers: {{'Content-Type': 'application/json', 'Accept': 'application/json'}},
                    body: JSON.stringify({{remove: {batch}}})
                }});
                return {{ok: resp.ok, status: resp.status}};
            }}
        """)
        ok = isinstance(result, dict) and result.get('ok', False)
        if ok:
            removed += len(batch)
            print(f"  Removidos {removed}/{len(to_remove)}...")
        else:
            status = result.get('status') if isinstance(result, dict) else '?'
            print(f"  [AVISO] Falha ao remover lote (status {status}). Tentando um por um...")
            for key in batch:
                r2 = page.evaluate(f"""
                    async () => {{
                        const resp = await fetch('/rest/raven/1.0/api/testexec/{exec_key}/test', {{
                            method: 'POST',
                            credentials: 'include',
                            headers: {{'Content-Type': 'application/json', 'Accept': 'application/json'}},
                            body: JSON.stringify({{remove: ["{key}"]}})
                        }});
                        return {{ok: resp.ok, status: resp.status}};
                    }}
                """)
                if isinstance(r2, dict) and r2.get('ok'):
                    removed += 1
                else:
                    print(f"    [ERRO] Nao foi possivel remover {key}")

    print(f"[OK] Filtragem concluida: {removed} testes antigos removidos, {len(to_keep)} novos mantidos.")


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    cfg = ask_inputs()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        context = browser.new_context(ignore_https_errors=True)
        page    = context.new_page()

        page.goto(f"{JIRA_BASE_URL}/browse/{cfg['test_plan']}", wait_until="domcontentloaded")
        wait_for_login(page)
        page.wait_for_timeout(2000)

        new_key = create_test_execution(page, cfg)

        # Filtra testes se o usuario escolheu "somente os novos"
        if cfg["scope"] == "2" and cfg["first_new_key"] and new_key:
            filter_execution_tests(page, new_key, cfg["first_new_key"])

        print(f"\n{'='*60}")
        print("CONCLUIDO!")
        print(f"  Test Execution criada : {new_key}")
        print(f"  Test Plan             : {cfg['test_plan']}")
        if cfg["scope"] == "2":
            print(f"  Testes incluidos      : somente a partir de {cfg['first_new_key']}")
        print(f"  URL: {JIRA_BASE_URL}/browse/{new_key}")
        print(f"{'='*60}")

        input("\nPressione Enter para fechar o browser...")
        browser.close()


if __name__ == "__main__":
    main()
