# Como subir os 150 cenários para a Test Plan PLTFAT-13044

## ✅ Situação atual
- **150 cenários descobertos** dos arquivos .feature
- **Token API**: Validado como Bearer Token (formato correto)
- **Rate limit**: Ativo na conta M586317 (Jira bloqueando requisições frequentes)

## 🚀 Próximos passos

### Opção 1: Rodar o upload depois (RECOMENDADO)
Quando o rate limit passar (em ~30min a 1h), execute:

```bash
cd /Users/elianags/Bradesco/SubirCenariosBRA
source .venv/bin/activate
python sync_scenarios_to_jira.py --dry-run false
```

O script:
- ✅ Tentará 5 vezes com delay exponencial se receber 429 (rate limit)
- ✅ Criará 150 testes (um para cada cenário)
- ✅ Adicionará todos à Test Plan **PLTFAT-13044**
- ✅ Criará Test Execution automaticamente (se não existir)
- ✅ Evitará duplicidade (não recria testes que já existem)

### Opção 2: Usar o Chrome que você já está logado
Se quiser fazer manualmente:

1. No seu Chrome (onde você está logado), abra: https://jira.bradesco.com.br:8443/projects/PLTFAT/issues/PLTFAT-13044

2. Vá em **Test Plan** → **Add Tests to Test Plan**

3. Crie manualmente (ou cole os nomes dos 150 cenários do arquivo `discover_scenarios_offline.py`)

### Opção 3: Usar Python direto do Chrome
Se você quiser usar a sessão autenticada do Chrome:

```bash
cd /Users/elianags/Bradesco/SubirCenariosBRA
source .venv/bin/activate

# Usar Selenium para logar via Chrome e extrair cookies
# (script será fornecido se necessário)
```

## 📋 Checklist antes de rodar
- [ ] Aguardar ~30-60 minutos para rate limit passar
- [ ] Confirmar que ainda quer usar PLTFAT-13044 como Test Plan
- [ ] Backup de qualquer Test Plan/Execution anterior (se necessário)

## ⚠️ Notas importantes
- O token é válido (Bearer Token funciona)
- O rate limit é do Jira, não do token
- Delay entre requisições: 0.5s (será ajustado conforme necessário)
- Retry automático: 5 tentativas com backoff exponencial
