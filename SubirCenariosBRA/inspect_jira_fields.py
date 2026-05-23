#!/usr/bin/env python3
"""
inspect_jira_fields.py

Script de inspecao: abre o Jira no browser, aguarda o login e
captura os IDs/nomes/textos de todos os campos interativos visiveis.

Como usar:
  1. Execute: python inspect_jira_fields.py
  2. Faca login no Jira na janela que abrir
  3. Navegue ate o TestPlan PLTFAT-13044
  4. Clique em "Add Tests" para abrir o menu
  5. Pressione ENTER no terminal -> script captura o menu
  6. Clique em qualquer opcao que abra o formulario de criacao
  7. Pressione ENTER novamente -> script captura todos os campos do form
  8. Os resultados sao salvos em inspect_output.json e impressos no terminal
"""

import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

JIRA_BASE_URL = "https://jira.bradesco.com.br:8443"
TEST_PLAN_KEY = "PLTFAT-13044"
OUTPUT_FILE = "inspect_output.json"


def wait_for_login(page):
    print("\n[ACAO NECESSARIA] Faca login na janela aberta.\n")
    start = time.time()
    for _ in range(600):
        time.sleep(1)
        url = page.url.lower()
        try:
            has_pwd = page.locator('input[type="password"]').first.is_visible(timeout=300)
        except Exception:
            has_pwd = False
        if (time.time() - start) >= 10 and "login" not in url and not has_pwd:
            print("[OK] Login detectado!\n")
            return
    raise RuntimeError("Timeout aguardando login.")


def capture_visible_elements(page, label: str) -> dict:
    """Captura todos os elementos interativos visiveis na pagina."""
    result = {"label": label, "url": page.url, "elements": []}

    # Captura screenshot
    img_path = f"inspect_{label.replace(' ', '_')}.png"
    try:
        page.screenshot(path=img_path, full_page=False)
        print(f"  [screenshot] {img_path}")
    except Exception:
        pass

    # Script JS para extrair info de todos os elementos interativos
    elements = page.evaluate("""
        () => {
            const results = [];
            const selectors = [
                'input', 'select', 'textarea', 'button',
                'a', '[role="menuitem"]', '[role="option"]',
                '.select2-container', '[id]'
            ];
            const seen = new Set();

            selectors.forEach(sel => {
                document.querySelectorAll(sel).forEach(el => {
                    const rect = el.getBoundingClientRect();
                    const isVisible = rect.width > 0 && rect.height > 0 &&
                        window.getComputedStyle(el).display !== 'none' &&
                        window.getComputedStyle(el).visibility !== 'hidden';

                    if (!isVisible) return;

                    const cls = el.getAttribute('class') || '';
                    const key = `${el.tagName}-${el.id}-${el.name || ''}-${(el.textContent||'').trim().slice(0,50)}`;
                    if (seen.has(key)) return;
                    seen.add(key);

                    results.push({
                        tag: el.tagName,
                        id: el.id || null,
                        name: el.name || null,
                        type: el.type || null,
                        class: cls.slice(0, 100),
                        text: (el.textContent || '').trim().slice(0, 80),
                        placeholder: el.placeholder || null,
                        value: el.tagName === 'SELECT' ? el.value : null,
                        options: el.tagName === 'SELECT'
                            ? Array.from(el.options).map(o => ({value: o.value, text: o.text})).slice(0, 30)
                            : null,
                        href: el.tagName === 'A' ? (el.href || '').slice(0, 100) : null,
                        aria_label: el.getAttribute('aria-label') || null,
                        data_field: el.getAttribute('data-field-id') || null,
                    });
                });
            });
            return results;
        }
    """)

    result["elements"] = elements
    print(f"  [capturado] {len(elements)} elementos em '{label}'")
    return result


def main():
    output = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        context = browser.new_context(ignore_https_errors=True)
        page = context.new_page()
        page.goto(JIRA_BASE_URL, wait_until="domcontentloaded")
        wait_for_login(page)

        # Passo 1: navega a Non Functional Task onde fica o painel Test Coverage
        NF_TASK = "PLTFAT-11904"
        print(f"Navegando para {NF_TASK} (Non Functional Task com painel Test Coverage)...")
        page.goto(f"{JIRA_BASE_URL}/browse/{NF_TASK}", wait_until="domcontentloaded")
        time.sleep(2)

        input("\n>>> Clique no botao 'Add Tests' no Jira e pressione ENTER aqui para capturar o menu... ")
        step1 = capture_visible_elements(page, "menu_add_tests")
        output.append(step1)

        # Imprime os itens de menu capturados
        menu_items = [e for e in step1["elements"] if e["tag"] in ("A", "BUTTON", "LI") and e["text"]]
        print("\nItens de menu/botoes visiveis:")
        for el in menu_items[:30]:
            print(f"  tag={el['tag']}  id={el['id']}  text='{el['text']}'  class={el['class'][:60] if el['class'] else ''}")

        input("\n>>> Clique na opcao que ABRE o formulario de criacao (New Test / Criar Teste).\n    ATENCAO: NAO clique em 'Criar' no formulario — apenas abra-o.\n    Quando o formulario estiver aberto, pressione ENTER aqui... ")
        step2 = capture_visible_elements(page, "form_criacao")
        output.append(step2)

        # Imprime campos de formulario
        form_fields = [e for e in step2["elements"] if e["tag"] in ("INPUT", "SELECT", "TEXTAREA")]
        print("\nCampos de formulario visiveis:")
        for el in form_fields:
            opts = f" options={[o['text'] for o in el['options'][:5]]}" if el["options"] else ""
            print(f"  tag={el['tag']}  id={el['id']}  name={el['name']}  type={el['type']}  placeholder={el['placeholder']}{opts}")

        print("\n>>> O formulario esta aberto. Navegue pelas abas SEM clicar em Criar.")
        input(">>> Clique na aba 'General' (se necessario) e pressione ENTER... ")
        step3 = capture_visible_elements(page, "aba_general")
        output.append(step3)

        input(">>> Clique na aba 'Link Issues' e pressione ENTER... ")
        step4 = capture_visible_elements(page, "aba_link_issues")
        output.append(step4)

        print("\n>>> Agora clique em 'Cancelar' no formulario para fechar SEM criar nada.")
        input(">>> Pressione ENTER para finalizar a inspecao... ")

        browser.close()

    # Salva resultado completo
    Path(OUTPUT_FILE).write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n[OK] Inspecao completa! Resultado salvo em: {OUTPUT_FILE}")

    # ─── Relatorio de validacao dos campos esperados ──────────────────────────
    print("\n" + "=" * 60)
    print("RELATORIO DE VALIDACAO DOS CAMPOS")
    print("=" * 60)

    # Reune todos os elementos capturados em todas as etapas
    all_elements = []
    for step in output:
        all_elements.extend(step.get("elements", []))

    all_ids   = {e["id"] for e in all_elements if e.get("id")}
    all_texts = {(e.get("text") or "").lower() for e in all_elements}

    CAMPOS_ESPERADOS = [
        ("summary",          "id",   "Resumo (summary)"),
        ("issuetype",        "id",   "Tipo de Item (issuetype)"),
        ("Funcional",        "text", "Tipo de teste: Funcional"),
        ("Aceite",           "text", "Nivel de Tester: Aceite - UAT"),
        ("BackEnd",          "text", "Tecnologia: BackEnd"),
        ("CI&T",             "text", "Company: CI&T"),
        ("ELIANA",           "text", "Solicitante: ELIANA GOMES DA SILVA"),
        ("Tokens",           "text", "Team: Tokens"),
        ("Automatizado",     "text", "Tipo de Execucao: Automatizado"),
        ("BToken",           "text", "Test Repository Path: BToken"),
        ("PLTFAT-13044",     "text", "Test Plans: PLTFAT-13044"),
        ("link-type",        "id",   "Link Issues - tipo do link"),
        ("PLTFAT-11904",     "text", "Link Issues - issue vinculada"),
    ]

    ok_count = 0
    for value, kind, label in CAMPOS_ESPERADOS:
        if kind == "id":
            found = value in all_ids
        else:
            found = any(value.lower() in t for t in all_texts)
        status = "✅ ENCONTRADO" if found else "❌ NAO ENCONTRADO"
        if found:
            ok_count += 1
        print(f"  {status}  {label}")

    print(f"\nTotal: {ok_count}/{len(CAMPOS_ESPERADOS)} campos identificados")
    if ok_count < len(CAMPOS_ESPERADOS):
        print("\nCampos NAO encontrados precisam de ajuste manual no seletor.")
        print(f"Consulte o arquivo {OUTPUT_FILE} para ver os IDs reais da pagina.")


if __name__ == "__main__":
    main()
