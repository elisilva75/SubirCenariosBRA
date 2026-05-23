#!/usr/bin/env python3
"""
Valida se todos os cenários dos .feature estão em PLTFAT-11904
e remove duplicatas (mantém manual se houver, caso contrário mantém o mais antigo).
"""

import json
import re
from collections import defaultdict
from pathlib import Path
from playwright.sync_api import sync_playwright

JIRA_BASE_URL  = "https://jira.bradesco.com.br:8443"
NON_FUNCTIONAL = "PLTFAT-11904"
PROGRESS_FILE  = "ui_create_progress.json"
FEATURES_PATH  = (
    "/Users/elianags/Bradesco/Velhos AUT/"
    "gacb-aut-mtoken-activation-backend/src/test/resources/feature"
)


# ──────────────────────────────────────────────
# Parsing de .feature (igual ao script principal)
# ──────────────────────────────────────────────

def parse_feature_file(path: Path):
    scenarios = []
    feature_name = path.stem
    feature_re  = re.compile(r"^\s*Feature:\s*(.+)$", re.IGNORECASE)
    scenario_re = re.compile(r"^\s*Scenario(?: Outline)?:\s*(.+)$", re.IGNORECASE)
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
            current = {"summary": title}
            continue
    if current:
        scenarios.append(current)
    return scenarios


def discover_scenarios() -> list:
    root = Path(FEATURES_PATH).expanduser().resolve()
    seen, all_s = set(), []
    for f in sorted(root.rglob("*.feature")):
        for s in parse_feature_file(f):
            k = norm(s["summary"])
            if k not in seen:
                seen.add(k)
                all_s.append(s["summary"])
    return all_s


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower().strip())


# ──────────────────────────────────────────────
# Progresso do script automatizado
# ──────────────────────────────────────────────

def load_automated_keys() -> set:
    p = Path(PROGRESS_FILE)
    if not p.exists():
        print(f"[AVISO] {PROGRESS_FILE} não encontrado.")
        return set()
    data = json.loads(p.read_text(encoding="utf-8"))
    keys = set(data.get("created", {}).values())
    print(f"[INFO] {len(keys)} keys no progresso automatizado.")
    return keys


def key_number(key: str) -> int:
    m = re.search(r"-(\d+)$", key)
    return int(m.group(1)) if m else 0


# ──────────────────────────────────────────────
# Playwright helpers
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


def collect_rows_js(page) -> list:
    return page.evaluate("""
        () => {
            const rows = [];
            document.querySelectorAll('tr').forEach(tr => {
                const inp = tr.querySelector('input.bulkEdit');
                if (!inp) return;
                const key = inp.id || inp.value;
                const sumTd = tr.querySelector('td.sorting_1 a')
                            || tr.querySelector('td:nth-child(4) a');
                const summary = sumTd ? sumTd.innerText.trim() : null;
                if (key && summary) rows.push({ key, summary });
            });
            return rows;
        }
    """)


def collect_all_rows(page) -> list:
    all_rows = []
    seen_keys: set = set()
    page_num = 0
    while True:
        page_num += 1
        rows = collect_rows_js(page)
        new_rows = [r for r in rows if r["key"] not in seen_keys]
        for r in new_rows:
            seen_keys.add(r["key"])
        all_rows.extend(new_rows)
        print(f"  Página {page_num}: {len(rows)} brutas / {len(new_rows)} novas (total {len(all_rows)})")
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
    while True:
        if try_click_delete_on_current_page(page, key):
            return True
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
    for text in ["Remove", "OK", "Yes", "Sim", "Confirmar"]:
        try:
            btn = page.locator(
                f"button:has-text('{text}'), .aui-button:has-text('{text}')"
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
    # 1. Cenários esperados (dos .feature)
    expected = discover_scenarios()
    expected_norms = {norm(s): s for s in expected}
    print(f"\nCenários nos .feature       : {len(expected)}")

    # 2. Progresso do script automatizado
    automated_keys = load_automated_keys()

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
        print(f"\nTotal de linhas únicas coletadas: {len(rows)}")

        if not rows:
            print("[WARN] Nenhuma linha encontrada na tabela Test Coverage.")
            input("Pressione Enter para fechar...")
            browser.close()
            return

        # 3. Agrupa por summary normalizado
        summary_map: dict = defaultdict(list)
        for r in rows:
            n = norm(r["summary"])
            summary_map[n].append(r["key"])

        # ── Relatório de validação ──────────────────────────────
        print(f"\n{'='*65}")
        print("RELATÓRIO DE VALIDAÇÃO")
        print(f"{'='*65}")

        present_norms = set(summary_map.keys())

        missing = [s for n, s in expected_norms.items() if n not in present_norms]
        extra   = [keys[0] for n, keys in summary_map.items() if n not in expected_norms]
        dups    = {n: keys for n, keys in summary_map.items() if len(keys) > 1}

        print(f"\n✅ Presentes (únicos)  : {len(present_norms) - len(dups)}")
        print(f"⚠️  Duplicados          : {len(dups)} summaries")
        print(f"❌ Faltando             : {len(missing)}")
        print(f"ℹ️  Extra (fora do .feature): {len(extra)}")

        if missing:
            print(f"\n--- CENÁRIOS FALTANDO ({len(missing)}) ---")
            for s in missing:
                print(f"  • {s}")

        if extra:
            print(f"\n--- ISSUES EXTRA (não mapeados nos .feature) ---")
            for k in extra:
                print(f"  • {k}")

        if not dups:
            print("\nNenhum duplicado — nada a remover!")
            input("\nPressione Enter para fechar...")
            browser.close()
            return

        # ── Determina o que remover ─────────────────────────────
        to_delete: list = []
        print(f"\n{'='*65}")
        print(f"DUPLICADOS A RESOLVER ({len(dups)} summaries)")
        print(f"{'='*65}")

        for n, keys in sorted(dups.items()):
            unique_keys = list(dict.fromkeys(keys))
            manual_keys = [k for k in unique_keys if k not in automated_keys]
            auto_keys   = [k for k in unique_keys if k in automated_keys]

            if manual_keys:
                keep   = sorted(manual_keys, key=key_number)[0]
                tag    = "MANUAL"
            else:
                keep   = sorted(auto_keys, key=key_number)[0]
                tag    = "AUTO"

            remove = [k for k in unique_keys if k != keep]
            print(f"  MANTER : {keep} [{tag}]")
            print(f"  REMOVER: {', '.join(remove)}")
            print(f"  Summary: '{n[:70]}'")
            print()
            to_delete.extend(remove)

        # Deduplica fila de remoção
        seen_del: set = set()
        to_delete = [k for k in to_delete if not (k in seen_del or seen_del.add(k))]

        print(f"Total a remover da listagem: {len(to_delete)}")
        print("(Apenas desvinculados de PLTFAT-11904 — não deletados do Jira)\n")
        ans = input("Confirma remoção dos duplicados? [s/N]: ").strip().lower()
        if ans != "s":
            print("Cancelado.")
            browser.close()
            return

        # ── Remove duplicatas ───────────────────────────────────
        removed = 0
        failed  = []

        for i, key in enumerate(to_delete, 1):
            print(f"[{i}/{len(to_delete)}] Removendo {key}...", end=" ", flush=True)
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(3000)
            set_max_page_size(page)
            page.wait_for_timeout(800)

            if click_delete_for_key(page, key):
                page.wait_for_timeout(1000)
                confirm_dialog(page)
                print("OK")
                removed += 1
            else:
                print("FALHOU (linha não encontrada)")
                failed.append(key)

        print(f"\n{'='*65}")
        print(f"Concluído!  Removidos: {removed}  |  Falhas: {len(failed)}")
        if failed:
            print(f"Issues com falha: {', '.join(failed)}")
        if missing:
            print(f"\n⚠️  Atenção: {len(missing)} cenário(s) ainda faltando na listagem:")
            for s in missing:
                print(f"  • {s}")
        print(f"{'='*65}")

        input("\nPressione Enter para fechar o browser...")
        browser.close()


if __name__ == "__main__":
    main()
