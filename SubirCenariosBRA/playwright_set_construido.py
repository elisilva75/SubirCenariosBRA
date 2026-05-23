#!/usr/bin/env python3
"""
Muda status de "Em Desenvolvimento" para "Construído" em todos os testes
da listagem de PLTFAT-11904 que ainda estejam com situação EM DESENVOLVIMENTO.

Fluxo por issue:
  1. Coleta keys com status "Em Desenvolvimento" na tabela de PLTFAT-11904
  2. Abre cada issue (/browse/KEY)
  3. Clica no botão de transição "Construído"
  4. Volta para PLTFAT-11904 e passa para o próximo
"""

import re
from playwright.sync_api import sync_playwright

JIRA_BASE_URL  = "https://jira.bradesco.com.br:8443"
NON_FUNCTIONAL = "PLTFAT-11904"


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


def collect_em_desenvolvimento(page) -> list:
    """Coleta keys cujo status contém 'Em Desenvolvimento' na tabela."""
    return page.evaluate("""
        () => {
            const keys = [];
            document.querySelectorAll('tr').forEach(tr => {
                const inp = tr.querySelector('input.bulkEdit');
                if (!inp) return;
                const key = inp.id || inp.value;
                // Verifica lozenge de status na linha
                const status = tr.querySelector('[data-tooltip*="Em Desenvolvimento"], [original-title*="Em Desenvolvimento"]');
                if (key && status) keys.push(key);
            });
            return keys;
        }
    """)


def collect_all_em_desenvolvimento(page) -> list:
    """Percorre todas as páginas e coleta todas as keys com status Em Desenvolvimento."""
    all_keys = []
    seen: set = set()
    page_num = 0

    while True:
        page_num += 1
        keys = collect_em_desenvolvimento(page)
        new_keys = [k for k in keys if k not in seen]
        for k in new_keys:
            seen.add(k)
        all_keys.extend(new_keys)
        print(f"  Página {page_num}: {len(keys)} total / {len(new_keys)} Em Desenvolvimento (acum. {len(all_keys)})")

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

    return all_keys


def click_construido(page) -> bool:
    """Clica no botão de transição 'Construído' na barra de ações da issue."""

    # Estratégia 1: link de transição dentro da barra de ações (#opsbar-transitions)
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
                page.wait_for_timeout(2000)
                # Se abriu dialog de transição, submete
                submit = page.locator(
                    "#issue-workflow-transition-submit, "
                    "input[name='transition'][type='submit'], "
                    "button[type='submit']:near(#issue-workflow-transition-submit)"
                )
                if submit.count() > 0 and submit.first.is_visible(timeout=1500):
                    submit.first.click()
                    page.wait_for_timeout(2000)
                return True
        except Exception:
            continue

    # Estratégia 2: via JS — busca especificamente na barra de ações
    clicked = page.evaluate("""
        () => {
            // Só procura dentro da barra de transições, não em qualquer lugar da página
            const containers = [
                document.querySelector('#opsbar-transitions'),
                document.querySelector('.ops-menus'),
                document.querySelector('#opsbar-operations'),
            ];
            for (const container of containers) {
                if (!container) continue;
                for (const el of container.querySelectorAll('a, button')) {
                    const text = el.textContent || '';
                    if (text.includes('Construído') && el.offsetParent !== null) {
                        el.click();
                        return true;
                    }
                }
            }
            return false;
        }
    """)
    if clicked:
        page.wait_for_timeout(2000)
        try:
            submit = page.locator("#issue-workflow-transition-submit")
            if submit.count() > 0 and submit.first.is_visible(timeout=1500):
                submit.first.click()
                page.wait_for_timeout(2000)
        except Exception:
            pass
        return True

    return False


def is_construido(page) -> bool:
    """Verifica se o status ATUAL da issue é Construído (checa só o lozenge de status, não botões)."""
    try:
        # O lozenge de status fica dentro de #status-val ou tem classe -done E -green juntas
        # Nunca confundir com o botão de transição '→ Construído'
        lozenge = page.locator(
            "#status-val span.jira-issue-status-lozenge, "
            "#status-val .aui-lozenge"
        )
        if lozenge.count() > 0 and lozenge.first.is_visible(timeout=1500):
            text = (lozenge.first.inner_text() or "").strip().lower()
            return "constru" in text
        # Fallback: lozenge com classe -done (verde)
        done = page.locator(
            "span.jira-issue-status-lozenge.jira-issue-status-lozenge-done"
        )
        return done.count() > 0 and done.first.is_visible(timeout=1000)
    except Exception:
        return False


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────

def main():
    global NON_FUNCTIONAL

    print(f"\n{'='*60}")
    print("MOVER PARA CONSTRUÍDO")
    print(f"{'='*60}")
    nf_input = input(f"ISSUE de referência [padrão: {NON_FUNCTIONAL}]: ").strip().upper()
    if nf_input:
        NON_FUNCTIONAL = nf_input
    print(f"  Referência: {NON_FUNCTIONAL}\n")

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

        print("\nColetando issues com status 'Em Desenvolvimento'...")
        keys = collect_all_em_desenvolvimento(page)
        print(f"\nTotal de issues a atualizar: {len(keys)}")

        if not keys:
            print("Nenhuma issue com status 'Em Desenvolvimento' encontrada!")
            input("Pressione Enter para fechar...")
            browser.close()
            return

        print(f"Issues: {', '.join(keys[:10])}{'...' if len(keys) > 10 else ''}\n")
        ans = input("Confirma transição para 'Construído'? [s/N]: ").strip().lower()
        if ans != "s":
            print("Cancelado.")
            browser.close()
            return

        updated = 0
        skipped = 0
        failed  = []

        for i, key in enumerate(keys, 1):
            print(f"[{i}/{len(keys)}] {key}...", end=" ", flush=True)
            issue_url = f"{JIRA_BASE_URL}/browse/{key}"
            page.goto(issue_url, wait_until="domcontentloaded")
            page.wait_for_timeout(2500)

            # Verifica se já está Construído
            if is_construido(page):
                print("já está Construído, pulando")
                skipped += 1
                continue

            if click_construido(page):
                page.wait_for_timeout(1500)
                if is_construido(page):
                    print("OK ✓")
                    updated += 1
                else:
                    print("clicou mas status não confirmado")
                    updated += 1  # assume OK, pode ter demorado para atualizar
            else:
                print("FALHOU (botão não encontrado)")
                failed.append(key)

        print(f"\n{'='*60}")
        print(f"Concluído! Atualizados: {updated} | Já Construído: {skipped} | Falhas: {len(failed)}")
        if failed:
            print(f"Falhas: {', '.join(failed)}")
        print(f"{'='*60}")

        input("\nPressione Enter para fechar o browser...")
        browser.close()


if __name__ == "__main__":
    main()
