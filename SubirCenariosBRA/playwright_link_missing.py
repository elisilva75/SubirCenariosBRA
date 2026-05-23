#!/usr/bin/env python3
"""
Vincula testes já existentes no Jira à PLTFAT-11904.
- Lê o progresso (ui_create_progress.json) para obter as keys
- Coleta quais já estão em PLTFAT-11904 (tabela Test Coverage)
- Para cada key ausente: usa Add Tests → busca por key → adiciona
"""

import json
import re
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

JIRA_BASE_URL  = "https://jira.bradesco.com.br:8443"
NON_FUNCTIONAL = "PLTFAT-11904"
PROGRESS_FILE  = "ui_create_progress.json"
FEATURES_PATH  = (
    "/Users/elianags/Bradesco/Velhos AUT/"
    "gacb-aut-mtoken-activation-backend/src/test/resources/feature"
)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower().strip())


# ──────────────────────────────────────────────
# Parsing de .feature
# ──────────────────────────────────────────────

def discover_expected_norms() -> set:
    root = Path(FEATURES_PATH).expanduser().resolve()
    seen = set()
    scenario_re = re.compile(r"^\s*Scenario(?: Outline)?:\s*(.+)$", re.IGNORECASE)
    for f in sorted(root.rglob("*.feature")):
        for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = scenario_re.match(line)
            if m:
                k = norm(m.group(1).strip())
                seen.add(k)
    return seen


# ──────────────────────────────────────────────
# Progresso
# ──────────────────────────────────────────────

def load_progress() -> dict:
    p = Path(PROGRESS_FILE)
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    return data.get("created", {})  # {norm_summary: key}


# ──────────────────────────────────────────────
# Playwright helpers
# ──────────────────────────────────────────────

def wait_for_login(page):
    page.wait_for_load_state("domcontentloaded")
    try:
        if page.locator("#login-form").is_visible(timeout=3000):
            print("Faça login no Jira e pressione Enter para continuar...")
            input()
            page.wait_for_timeout(2000)
    except Exception:
        pass


def set_max_page_size(page):
    try:
        selects = page.locator("select[name*='DataTables_Table']").all()
        for sel in selects:
            try:
                options = sel.evaluate("el => Array.from(el.options).map(o => o.value)")
                target = "-1" if "-1" in options else options[-1]
                sel.select_option(target)
                page.wait_for_timeout(2000)
            except Exception:
                pass
    except Exception:
        pass


def collect_present_keys(page) -> set:
    """Coleta todas as keys já presentes na tabela Test Coverage (com paginação)."""
    present = set()
    page_num = 0
    while True:
        page_num += 1
        keys = page.evaluate("""
            () => {
                const keys = [];
                document.querySelectorAll('input.bulkEdit').forEach(inp => {
                    if (inp.id) keys.push(inp.id);
                });
                return keys;
            }
        """)
        new_keys = [k for k in keys if k not in present]
        present.update(new_keys)
        print(f"  Página {page_num}: {len(keys)} linhas / {len(new_keys)} novas (total {len(present)})")
        try:
            next_btn = page.locator(
                "a.paginate_button.next:not(.paginate_button_disabled), "
                "a[id$='_next']:not(.disabled)"
            ).first
            cls = next_btn.get_attribute("class") or ""
            if "disabled" in cls or next_btn.count() == 0:
                break
            next_btn.click()
            page.wait_for_timeout(2000)
        except Exception:
            break
    return present


def add_existing_test(page, key: str, url: str) -> bool:
    """
    Abre o painel de Add Tests na PLTFAT-11904,
    busca pelo key e adiciona à listagem.
    """
    # Volta para a página da issue
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(3000)

    # Clica no botão Add Tests
    try:
        add_btn = page.locator("#raven-requirement-add-tests-button").first
        if not add_btn.is_visible(timeout=5000):
            raise Exception("Botão Add Tests não visível")
        add_btn.click()
        page.wait_for_timeout(1000)
    except Exception as e:
        print(f"FALHOU (Add Tests button): {e}")
        return False

    # Clica em "Existing Test" ou opção equivalente no dropdown
    try:
        existing_option = page.locator(
            "a[role='menuitem']:has-text('Existing'), "
            "a:has-text('Existing Test'), "
            "li:has-text('Existing') a"
        ).first
        if existing_option.count() == 0 or not existing_option.is_visible(timeout=3000):
            # Tenta qualquer item do menu que não seja "New Test"
            items = page.locator("a[role='menuitem']").all()
            existing_option = None
            for item in items:
                txt = (item.inner_text() or "").strip().lower()
                if "existing" in txt or ("new" not in txt and "test" in txt):
                    existing_option = item
                    break
            if existing_option is None:
                raise Exception("Opção Existing Test não encontrada no dropdown")
        existing_option.click()
        page.wait_for_timeout(2000)
    except Exception as e:
        print(f"FALHOU (Existing Test menu): {e}")
        # Fecha dropdown pressionando Escape
        page.keyboard.press("Escape")
        return False

    # No dialog de busca, digita o key
    try:
        # Campo de busca do dialog Xray
        search_input = page.locator(
            "input[placeholder*='Search'], "
            "input[placeholder*='search'], "
            "input[placeholder*='Issue'], "
            "input.raven-search-input, "
            ".raven-add-tests-dialog input[type='text']"
        ).first
        search_input.wait_for(timeout=5000)
        search_input.click()
        search_input.fill(key)
        page.wait_for_timeout(2000)
    except Exception as e:
        print(f"FALHOU (campo busca): {e}")
        page.keyboard.press("Escape")
        return False

    # Seleciona o checkbox do resultado
    try:
        checkbox = page.locator(
            f"input[type='checkbox'][id='{key}'], "
            f"input.bulkEdit[id='{key}'], "
            f"tr:has-text('{key}') input[type='checkbox']"
        ).first
        checkbox.wait_for(timeout=5000)
        if not checkbox.is_checked():
            checkbox.click()
        page.wait_for_timeout(800)
    except Exception as e:
        print(f"FALHOU (checkbox {key}): {e}")
        page.keyboard.press("Escape")
        return False

    # Confirma / clica em Add / Save
    confirmed = False
    for btn_text in ["Add", "Save", "Confirm", "OK", "Adicionar"]:
        try:
            btn = page.locator(
                f"button:has-text('{btn_text}'), "
                f".aui-button:has-text('{btn_text}')"
            ).first
            if btn.count() > 0 and btn.is_visible(timeout=1500):
                btn.click()
                page.wait_for_timeout(2000)
                confirmed = True
                break
        except Exception:
            pass

    if not confirmed:
        # Tenta via JS
        confirmed = page.evaluate("""
            () => {
                for (const el of document.querySelectorAll('button, .aui-button')) {
                    const t = el.innerText.trim().toLowerCase();
                    if (['add','save','confirm','ok','adicionar'].includes(t) && el.offsetParent) {
                        el.click(); return true;
                    }
                }
                return false;
            }
        """)
        page.wait_for_timeout(2000)

    return confirmed


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────

def main():
    # 1. Quais summaries são esperados
    expected_norms = discover_expected_norms()
    print(f"Cenários esperados (.feature): {len(expected_norms)}")

    # 2. Progresso: norm_summary → key
    progress = load_progress()
    print(f"Entradas no progresso        : {len(progress)}")

    # Keys esperadas que estão no progresso
    expected_in_progress = {n: k for n, k in progress.items() if n in expected_norms}
    not_in_progress = expected_norms - set(progress.keys())
    print(f"Mapeados no progresso        : {len(expected_in_progress)}")
    if not_in_progress:
        print(f"\n⚠️  Sem key no progresso ({len(not_in_progress)}) — precisam ser criados via playwright_ui_create.py:")
        for n in sorted(not_in_progress):
            print(f"  • {n}")

    if not expected_in_progress:
        print("\nNada a vincular.")
        return

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        context = browser.new_context(ignore_https_errors=True)
        page = context.new_page()

        url = f"{JIRA_BASE_URL}/browse/{NON_FUNCTIONAL}"
        page.goto(url, wait_until="domcontentloaded")
        wait_for_login(page)

        print(f"\nAguardando carregamento de {NON_FUNCTIONAL}...")
        page.wait_for_timeout(4000)
        set_max_page_size(page)
        page.wait_for_timeout(1000)

        print("\nColetando keys já presentes em PLTFAT-11904...")
        present_keys = collect_present_keys(page)
        print(f"Total presente: {len(present_keys)}")

        # Determina quais vincular
        to_link = {n: k for n, k in expected_in_progress.items() if k not in present_keys}
        already_linked = len(expected_in_progress) - len(to_link)

        print(f"\nJá vinculados : {already_linked}")
        print(f"Faltando      : {len(to_link)}")

        if not to_link:
            print("\nTodos os cenários já estão vinculados!")
            input("Pressione Enter para fechar...")
            browser.close()
            return

        print("\nKeys a vincular:")
        for n, k in sorted(to_link.items(), key=lambda x: x[1]):
            print(f"  {k}  {n[:70]}")

        ans = input(f"\nVincular {len(to_link)} testes à PLTFAT-11904? [s/N]: ").strip().lower()
        if ans != "s":
            print("Cancelado.")
            browser.close()
            return

        linked = 0
        failed = []
        to_link_sorted = sorted(to_link.items(), key=lambda x: x[1])

        for i, (n, key) in enumerate(to_link_sorted, 1):
            print(f"[{i}/{len(to_link_sorted)}] Vinculando {key}...", end=" ", flush=True)
            ok = add_existing_test(page, key, url)
            if ok:
                print("OK")
                linked += 1
            else:
                print("FALHOU")
                failed.append((key, n))

        print(f"\n{'='*65}")
        print(f"Concluído!  Vinculados: {linked}  |  Falhas: {len(failed)}")
        if failed:
            print("\nFalhas:")
            for key, n in failed:
                print(f"  {key}  {n[:60]}")
        print(f"{'='*65}")

        input("\nPressione Enter para fechar o browser...")
        browser.close()


if __name__ == "__main__":
    main()
