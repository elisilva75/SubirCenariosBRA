#!/usr/bin/env python3
"""
Remove testes duplicados da listagem em PLTFAT-11904.
- Coleta todas as linhas da tabela (com paginação DataTables se houver)
- Agrupa por summary normalizado
- Para cada grupo duplicado:
    * Mantém o adicionado MANUALMENTE (não presente no progresso do script)
    * Se todos forem automatizados (presentes no progresso), mantém o mais antigo
- Remove os demais clicando em <span class="icon icon-delete raven-remove-command">
"""

import json
import re
from collections import defaultdict
from pathlib import Path
from playwright.sync_api import sync_playwright

JIRA_BASE_URL  = "https://jira.bradesco.com.br:8443"
NON_FUNCTIONAL = "PLTFAT-11904"
PROGRESS_FILE  = "ui_create_progress.json"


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


def key_number(key: str) -> int:
    m = re.search(r"-(\d+)$", key)
    return int(m.group(1)) if m else 0


def load_automated_keys() -> set:
    """Retorna o conjunto de keys criadas pelo script automatizado (ui_create_progress.json)."""
    p = Path(PROGRESS_FILE)
    if not p.exists():
        print(f"[AVISO] {PROGRESS_FILE} não encontrado — não será possível proteger entradas manuais.")
        return set()
    data = json.loads(p.read_text(encoding="utf-8"))
    keys = set(data.get("created", {}).values())
    print(f"[INFO] {len(keys)} keys no progresso automatizado (serão preferidas para remoção).")
    return keys


def set_max_page_size(page):
    """Tenta exibir todos os registros de uma vez (DataTables)."""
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


def collect_rows_js(page) -> list:
    """Extrai via JS todas as linhas visíveis da tabela de testes."""
    return page.evaluate("""
        () => {
            const rows = [];
            document.querySelectorAll('tr').forEach(tr => {
                const inp = tr.querySelector('input.bulkEdit');
                if (!inp) return;
                const key = inp.id || inp.value;
                // Summary: td com classe sorting_1 ou 4ª coluna
                const sumTd = tr.querySelector('td.sorting_1 a')
                            || tr.querySelector('td:nth-child(4) a');
                const summary = sumTd ? sumTd.innerText.trim() : null;
                if (key && summary) rows.push({ key, summary });
            });
            return rows;
        }
    """)


def collect_all_rows(page) -> list:
    """Navega por todas as páginas DataTables e coleta todas as linhas (sem duplicar keys)."""
    all_rows = []
    seen_keys: set = set()
    visited_pages = 0

    while True:
        rows = collect_rows_js(page)
        new_rows = [r for r in rows if r["key"] not in seen_keys]
        for r in new_rows:
            seen_keys.add(r["key"])
        all_rows.extend(new_rows)
        visited_pages += 1
        print(f"  Página {visited_pages}: {len(rows)} linhas brutas / {len(new_rows)} novas (total {len(all_rows)})")

        # Tenta clicar em "Next" se habilitado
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

    return all_rows


def try_click_delete_on_current_page(page, key: str) -> bool:
    """Tenta clicar no delete do key na página atual. Retorna True se achou e clicou."""
    return page.evaluate(f"""
        () => {{
            for (const tr of document.querySelectorAll('tr')) {{
                const inp = tr.querySelector('input.bulkEdit');
                if (!inp || inp.id !== '{key}') continue;
                const btn = tr.querySelector('span.icon-delete, span.raven-remove-command');
                if (btn) {{ btn.click(); return true; }}
                return false;
            }}
            return false;
        }}
    """)


def click_delete_for_key(page, key: str) -> bool:
    """Percorre todas as páginas de paginação até encontrar a linha e clicar no delete."""
    page_num = 0
    while True:
        page_num += 1
        if try_click_delete_on_current_page(page, key):
            return True

        # Tenta ir para a próxima página
        try:
            next_btn = page.locator(
                "a.paginate_button.next:not(.paginate_button_disabled), "
                "a[id$='_next']:not(.disabled)"
            ).first
            cls = next_btn.get_attribute("class") or ""
            if "disabled" in cls:
                break
            next_btn.click()
            page.wait_for_timeout(1500)
        except Exception:
            break

    return False


def confirm_dialog(page):
    """Confirma dialogs de remoção se aparecerem."""
    for text in ["Remove", "OK", "Yes", "Sim", "Confirmar"]:
        try:
            btn = page.locator(
                f"button:has-text('{text}'), "
                f".aui-button:has-text('{text}')"
            )
            if btn.count() > 0 and btn.first.is_visible(timeout=1500):
                btn.first.click()
                page.wait_for_timeout(800)
                return
        except Exception:
            pass


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────

def main():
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

        print("\nColetando testes na listagem...")
        rows = collect_all_rows(page)
        print(f"\nTotal de linhas encontradas: {len(rows)}")

        if not rows:
            print("[WARN] Nenhuma linha encontrada.")
            print("       Verifique se a tabela 'Test Coverage' está visível na página.")
            input("Pressione Enter para fechar...")
            browser.close()
            return

        # Agrupa por summary normalizado
        summary_map: dict = defaultdict(list)
        for r in rows:
            norm = re.sub(r"\s+", " ", r["summary"].lower().strip())
            summary_map[norm].append(r["key"])

        # Filtra duplicatas
        duplicates = {s: keys for s, keys in summary_map.items() if len(keys) > 1}

        if not duplicates:
            print("\nNenhum duplicado encontrado!")
            input("Pressione Enter para fechar...")
            browser.close()
            return

        automated_keys = load_automated_keys()

        to_delete: list = []
        print(f"\n{'='*65}")
        print(f"Duplicados encontrados: {len(duplicates)} summaries")
        print(f"{'='*65}")
        for summary, keys in sorted(duplicates.items()):
            # Deduplica keys do grupo (segurança extra)
            unique_keys = list(dict.fromkeys(keys))  # preserva ordem, remove dups

            # Separa manuais (não estão no progresso) de automatizados (criados pelo script)
            manual_keys = [k for k in unique_keys if k not in automated_keys]
            auto_keys   = [k for k in unique_keys if k in automated_keys]

            if manual_keys:
                # Existe entrada manual (cenário real adicionado à mão) → mantém o manual
                # mais antigo e remove todos os automatizados + manuais extras
                keep   = sorted(manual_keys, key=key_number)[0]
                remove = [k for k in unique_keys if k != keep]
                tag    = "MANUAL"
            else:
                # Todos automatizados → mantém o mais antigo
                sorted_keys = sorted(auto_keys, key=key_number)
                keep   = sorted_keys[0]
                remove = sorted_keys[1:]
                tag    = "AUTO"

            print(f"  MANTER : {keep} [{tag}]")
            print(f"  REMOVER: {', '.join(remove)}")
            print(f"  Summary: '{summary[:70]}'")
            print()
            to_delete.extend(remove)

        # Remove duplicatas da lista (mesmo key pode ter sido coletado em páginas diferentes)
        seen = set()
        deduped = []
        for k in to_delete:
            if k not in seen:
                seen.add(k)
                deduped.append(k)
        to_delete = deduped

        print(f"Total de issues a remover da listagem: {len(to_delete)}")
        print("(As issues NÃO serão deletadas do Jira — apenas desvinculadas de PLTFAT-11904)\n")
        ans = input("Confirma remoção? [s/N]: ").strip().lower()
        if ans != "s":
            print("Cancelado.")
            browser.close()
            return

        removed = 0
        failed  = []

        for i, key in enumerate(to_delete, 1):
            print(f"[{i}/{len(to_delete)}] Removendo {key}...", end=" ", flush=True)

            # Recarrega a página para ter DOM fresco (volta à página 1)
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(3000)
            set_max_page_size(page)
            page.wait_for_timeout(800)

            # Busca em todas as páginas de paginação
            success = click_delete_for_key(page, key)

            if success:
                page.wait_for_timeout(1000)
                confirm_dialog(page)
                print("OK")
                removed += 1
            else:
                print("FALHOU (linha não encontrada ou botão ausente)")
                failed.append(key)

        print(f"\n{'='*65}")
        print(f"Concluído!  Removidos: {removed}  |  Falhas: {len(failed)}")
        if failed:
            print(f"Issues com falha: {', '.join(failed)}")
        print(f"{'='*65}")

        input("\nPressione Enter para fechar o browser...")
        browser.close()


if __name__ == "__main__":
    main()
