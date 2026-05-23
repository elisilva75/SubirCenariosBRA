# Automacao Jira/Xray — Cenarios BDD

Conjunto de scripts Playwright para gerenciar cenarios de testes BDD no Jira/Xray (on-prem).  
Lê arquivos `.feature` (em inglês ou português), cria issues do tipo `Test`, vincula a uma issue de requisito (Non Functional Task/História) e sincroniza com Test Plans e Test Executions.

---

## Requisitos

- Python 3.10+
- Playwright (`pip install playwright && playwright install chromium`)
- Acesso ao Jira `https://jira.bradesco.com.br:8443` com login via browser

## Instalacao

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

---

## Fluxo completo recomendado

```
1. playwright_ui_create.py            → Cria testes no Jira a partir dos .feature
2. playwright_set_construido.py       → Muda status: Em Desenvolvimento → Construído
3. playwright_sync_testplan.py        → Sincroniza Issue ↔ Test Plan (cria Test Plan se necessário)
4. playwright_validate_and_clean.py   → Remove duplicatas e valida cobertura
5. playwright_create_testexecution.py → Cria Test Execution (todos ou somente novos)
```

---

## Scripts disponíveis

### 1. `playwright_ui_create.py` — Criar cenarios de teste

Lê todos os arquivos `.feature` (suporta palavras-chave em inglês e português: `Feature`/`Funcionalidade`, `Scenario`/`Cenário`, `Esquema do Cenário`) e cria issues do tipo `Test` no Jira.

Também suporta o modo **Issue Jira (História)**: ao digitar `J` no campo de caminho, o script busca os testes já criados diretamente de uma issue existente, muda o status para `Construído` e vincula à Test Plan/Test Execution configuradas.

```bash
python playwright_ui_create.py
```

**Perguntas feitas ao iniciar:**

| Campo | Exemplo | Observacao |
|---|---|---|
| Caminho dos `.feature` | `/caminho/para/features` | Ou `J` para carregar de uma Issue Jira |
| Issue de destino | `PLTFAT-11904` | Onde os testes serao vinculados |
| Tecnologia/Plataforma | `1` (BackEnd) | 1-Backend, 2-Mainframe, 3-Mobile, 4-Web, 5-Desktop |
| Test Plan | `S` ou `N` | `S` = informa key existente; `N` = cria nova |
| Test Repository Path | `API` | AtivToken / API / WEB / MOBILE / BToken |
| Test Execution | `PLTFAT-14519` ou `N` | Key existente, `N` = cria nova, Enter = sem execucao |

**Modo J (Historia existente):**
Ao digitar `J` no campo de caminho e informar a key da issue:
1. Busca os testes vinculados a essa issue via Xray API
2. Para cada teste: verifica e muda status para `Construído`
3. Vincula ao Test Plan e Test Execution configurados

**Retomada automatica:** se o script for interrompido, ao reexecutar pergunta se deseja retomar de onde parou (usa `ui_create_progress.json`).

---

### 2. `playwright_set_construido.py` — Mudar status para Construido

Muda o status de todos os testes de `Em Desenvolvimento` para `Construído` na listagem de uma issue de requisito.

```bash
python playwright_set_construido.py
```

**Pergunta ao iniciar:**

| Campo | Exemplo | Observacao |
|---|---|---|
| ISSUE de referência | `PLTFAT-11904` | Enter = usa o padrão |

Percorre todas as paginas da listagem, coleta as keys com status `Em Desenvolvimento` e aplica a transicao em cada uma.

---

### 3. `playwright_sync_testplan.py` — Sincronizar Test Plan

Garante que a Test Plan contenha exatamente os mesmos testes da issue de requisito.  
Adiciona os que faltam e remove os que estao a mais.  
**Se não existir Test Plan, cria uma nova automaticamente** copiando `fixVersions` e Sprint da issue de referência.

```bash
python playwright_sync_testplan.py
```

**Perguntas ao iniciar:**

| Campo | Exemplo | Observacao |
|---|---|---|
| ISSUE de referência | `PLTFAT-11904` | Enter = usa o padrão |
| ISSUE do Test Plan | `PLTFAT-13044` | Enter em branco = cria nova Test Plan |

**Criação automática de Test Plan:**
- Copia `fixVersions` e Sprint da issue de referência
- Se o Sprint estiver fechado, pergunta o nome de um sprint ativo e busca o ID via API
- Título gerado automaticamente: `Test Plan - {ISSUE}`

**Fontes de coleta:**
- Issue requisito: JQL `linkedIssues` → fallback tela paginada → fallback `ui_create_progress.json`
- Test Plan: Xray REST API (`/rest/raven/1.0/api/testplan/{key}/test`)

**Operacoes via API:**
- Adicionar: `POST /rest/raven/1.0/api/testplan/{key}/test` com `{"add": [...]}`
- Remover:   `POST /rest/raven/1.0/api/testplan/{key}/test` com `{"remove": [...]}`

---

### 4. `playwright_validate_and_clean.py` — Validar e limpar duplicatas

Compara os testes presentes na listagem do Jira com os cenarios dos arquivos `.feature`, relata divergencias e remove duplicatas (apenas desvincula da issue — nao deleta do Jira).

```bash
python playwright_validate_and_clean.py
```

**Relatorio gerado:**
- Presentes e unicos
- Duplicados (mantem o mais antigo/manual, remove o automatizado)
- Faltando (existem no `.feature` mas nao no Jira)
- Extra (existem no Jira mas nao no `.feature`)

---

### 5. `playwright_create_testexecution.py` — Criar Test Execution

Cria uma Test Execution a partir de uma Test Plan existente. Permite incluir **todos os testes** ou **somente os novos** (a partir de uma key especifica), removendo os antigos via Xray API apos a criacao.

```bash
python playwright_create_testexecution.py
```

**Perguntas feitas ao iniciar:**

| Campo | Exemplo | Observacao |
|---|---|---|
| Key da Test Plan | `PLTFAT-13044` | |
| Sprint | `Tokens-RT2_Platafo-S4` | Selecionado via autocomplete (ArrowDown + Enter) |
| Tecnologia/Plataforma | `1` (Backend) | 1-Backend, 2-Mainframe, 3-Mobile, 4-Web, 5-Desktop |
| Ambiente (campo 1) | `1` (Open) | Open, Mainframe, Hibrido |
| Ambiente (campo 2) | `3` (Open TH) | Open TU, Open TI, Open TH |
| Begin Date | `15/05/2026` | Enter = data de hoje. Selecionado via calendário |
| End Date | `22/05/2026` | Enter = data de hoje. Selecionado via calendário |
| Escopo de testes | `1` Todos / `2` Somente novos | Se `2`, informa a key do primeiro teste novo |

**Campos preenchidos automaticamente:**
- Nivel/Fase: `Aceite - UAT - Homologacao`
- Team: `Tokens` (via autocomplete)

**Preenchimento de datas:**  
Clica no ícone de calendário (`aui-iconfont-calendar`) e navega automaticamente até o mês/ano correto antes de clicar no dia.

**Captura da key criada** (estratégias em ordem):
1. Notificacao aui-flag na pagina
2. Xray API da Test Plan (`/testplan/{key}/testexecution`) com retry de até 3 tentativas — retorna apenas Test Executions, nunca cenários de teste
3. Input manual como fallback

---

### 6. `playwright_create_testplan.py` — Criar nova Test Plan

Cria uma nova issue do tipo `Test Plan` a partir da issue de requisito, preenchendo todos os campos obrigatorios e vinculando todos os testes automaticamente.

```bash
python playwright_create_testplan.py
```

**Perguntas ao iniciar:**
- Sprint atual — ex: `Tokens-RT2_Platafo-S4`
- Issue de destino — ex: `PLTFAT-13044`

---

### 7. `playwright_link_missing.py` — Vincular testes ausentes

Vincula testes já existentes no Jira a uma issue de requisito. Lê as keys do `ui_create_progress.json`, coleta quais já estão presentes na tabela Test Coverage da issue e adiciona as que estão faltando.

```bash
python playwright_link_missing.py
```

Útil quando os testes foram criados mas não foram vinculados à issue (por exemplo, após uma interrupção do `playwright_ui_create.py`).

---

### 8. `playwright_remove_duplicates.py` — Remover duplicatas (legado)

Remove testes duplicados da listagem de uma issue. Mantém os criados manualmente e remove os automatizados duplicados.

```bash
python playwright_remove_duplicates.py
```

---

## Arquivos de suporte

| Arquivo | Descricao |
|---|---|
| `ui_create_progress.json` | Progresso de criacao dos testes. Usado para retomada e como fallback de coleta. |
| `cenarios_para_subir.csv` | Cenários exportados em formato CSV para referência ou importação manual. |
| `cenarios_para_subir.json` | Cenários exportados em formato JSON estruturado. |
| `requirements.txt` | Dependencias Python |

---

## Endpoints Xray/Jira utilizados

| Operacao | Endpoint |
|---|---|
| Listar testes de Test Plan | `GET /rest/raven/1.0/api/testplan/{key}/test?limit=50&page=1` |
| Adicionar/remover testes de Test Plan | `POST /rest/raven/1.0/api/testplan/{key}/test` |
| Listar execucoes de Test Plan | `GET /rest/raven/1.0/api/testplan/{key}/testexecution` |
| Listar testes de Test Execution | `GET /rest/raven/1.0/api/testexec/{key}/test?limit=100&page=1` |
| Adicionar/remover testes de Test Execution | `POST /rest/raven/1.0/api/testexec/{key}/test` |
| Listar testes de requisito (Xray) | `GET /rest/raven/1.0/api/requirement/{key}/tests` |
| Buscar testes por JQL | `GET /rest/api/2/search?jql=issue in linkedIssues("{key}") AND issuetype = Test` |
| Criar issue (Test Plan / Test Execution) | `POST /rest/api/2/issue` |
| Buscar campos de uma issue | `GET /rest/api/2/issue/{key}?fields=fixVersions,customfield_10100` |
| Buscar sprint por nome | `GET /rest/greenhopper/1.0/sprint/picker?query={name}` |

---

## Observacoes

- **Arquivos `.feature`:** suporte a palavras-chave em inglês (`Feature`, `Scenario`, `Scenario Outline`) e português (`Funcionalidade`, `Cenário`, `Esquema do Cenário`). Steps: `Given/When/Then/And/But` e `Dado/Quando/Então/E/Mas`.
- **TLS self-signed:** todos os scripts usam `ignore_https_errors=True`
- **Autenticacao:** feita via browser (headless=False) — o usuario faz login manualmente na primeira execucao
- **Rate limit:** a API Xray pode retornar 429 em requests muito rapidos; os scripts usam batches de 50
- **Test Executions** nunca sao removidas pelo sync (apenas testes do tipo `Test` presentes no `ui_create_progress.json`)
- **Sprint fechado:** ao criar Test Plan, se o sprint da referência estiver fechado, o script pergunta o nome de um sprint ativo e busca o ID automaticamente
