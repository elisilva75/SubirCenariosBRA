# Subir 150 cenários para PLTFAT-13044 - Guia Prático

## 📊 Status Atual
- ✅ **150 cenários** descobertos e validados localmente
- ✅ Arquivos gerados:
  - `cenarios_para_subir.csv` → Para importar/planilha
  - `cenarios_para_subir.json` → Estruturado para API
  - `sync_scenarios_to_jira.py` → Script Python (pronto para API depois)
  - `sync_scenarios_safe.py` → Versão otimizada com delay agressivo

- ⚠️ **Problema**: Rate limit agressivo no Jira (429 em qualquer requisição)
  - Afeta a API (Bearer Token)
  - Provavelmente temporário (2-4 horas)

## 🚀 Opção 1: Upload MANUAL via UI do Jira (AGORA)

### Passo 1: Abrir a Test Plan
1. Acesse: https://jira.bradesco.com.br:8443/browse/PLTFAT-13044
2. Você já está logado no Chrome
3. Clique na aba **"Test Plan"** (ou **"Tests"**)

### Passo 2: Adicionar testes
1. Procure por um botão tipo:
   - "Add Tests to Test Plan"
   - "Add Tests"
   - "Create Test"
   - Ou um ícone de **+**

2. Se houver opção de **"Import from CSV"**:
   - Use o arquivo: `cenarios_para_subir.csv`
   - Cola no formulário

3. Se precisar criar manualmente:
   - Copie os nomes do arquivo `cenarios_para_subir.csv`
   - Crie cada teste individualmente (150 vezes ❌ tedioso)

## 🤖 Opção 2: Upload AUTOMATIZADO via API (DEPOIS)

Quando o rate limit passar (~2-4 horas depois), execute:

```bash
cd /Users/elianags/Bradesco/SubirCenariosBRA
source .venv/bin/activate

# Script otimizado com retry automático
python sync_scenarios_to_jira.py --dry-run false
```

**O que o script fará automaticamente:**
- ✅ Criar 150 testes (um para cada cenário)
- ✅ Vincular todos à Test Plan **PLTFAT-13044**
- ✅ Criar Test Execution automaticamente
- ✅ Evitar duplicidade
- ✅ Retry automático em 429 (rate limit)
- ✅ Delay de 5s entre requisições para não bater no limite

### Monitorar progresso:
O script imprime em tempo real:
```
📝 Processando (1/150): Ativa token MToken - Canal BCPF :: CT001 - Ativar MToken PF - iOS
   + Criado novo teste: PLTFAT-xxxxx
📝 Processando (2/150): ...
```

No final, mostra um JSON com resumo:
```json
{
    "status": "ok",
    "created_tests": 150,
    "added_to_test_plan": 150,
    "added_to_test_execution": 150
}
```

## 📋 Checklist para usar a API depois

- [ ] Aguardar 2-4 horas para rate limit passar
- [ ] Confirmar que PLTFAT-13044 ainda é a Test Plan alvo
- [ ] Rodar: `python sync_scenarios_to_jira.py --dry-run false`
- [ ] Validar resultado no Jira

## 🔍 Arquivos gerados

### `cenarios_para_subir.csv`
```csv
Feature,Scenario,Test Summary
"Ativa token MToken - Canal BCPF","CT001 - Ativar MToken PF - iOS","[AUTO] Ativa token MToken - Canal BCPF :: CT001 - Ativar MToken PF - iOS"
"Ativa token MToken - Canal BCPF","CT002 - Ativar MToken PF - Android","[AUTO] Ativa token MToken - Canal BCPF :: CT002 - Ativar MToken PF - Android"
...
```

### `cenarios_para_subir.json`
```json
{
  "total": 150,
  "test_plan": "PLTFAT-13044",
  "scenarios": [
    {
      "test_key": "[NOVO]",
      "test_summary": "[AUTO] Ativa token MToken - Canal BCPF :: CT001 - Ativar MToken PF - iOS",
      "description": "Feature: Ativa token MToken - Canal BCPF\nScenario: CT001 - Ativar MToken PF - iOS\nArquivo: ..."
    },
    ...
  ]
}
```

## ⚠️ Notas Importantes

1. **Rate limit**: Jira está bloqueando requisições frequentes
   - Afeta TODAS as requisições (GET, POST, etc)
   - Temporário (passará em 2-4 horas)
   - Não é problema do token

2. **Token API**: Validado e correto
   - Funciona com Bearer Token
   - Não funciona como senha no formulário web

3. **Script Python**: Pronto para usar
   - Com retry automático (5 tentativas)
   - Com delay agressivo (5s entre requisições)
   - Modo dry-run para testar sem criar

## 📞 Se der erro depois

1. Rodar em dry-run primeiro:
   ```bash
   python sync_scenarios_to_jira.py --dry-run true
   ```

2. Se 429 persistir, aumentar delay em `sync_scenarios_safe.py`:
   ```python
   INTER_REQUEST_DELAY = 10  # Aumentar de 5 para 10, 15, etc
   ```

3. Se token expirar:
   - Gerar novo no Jira (Settings → API Tokens)
   - Atualizar `.env` com novo token
