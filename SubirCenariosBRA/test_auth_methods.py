import os
import requests
import urllib3
import base64
from dotenv import load_dotenv

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

load_dotenv()

jira_url = os.getenv("JIRA_BASE_URL")
jira_user = os.getenv("JIRA_USER")
jira_token = os.getenv("JIRA_API_TOKEN")

print(f"URL: {jira_url}")
print(f"User: {jira_user}")
print(f"Token: {jira_token[:30]}...")

# Teste 1: Autenticação básica (user:token)
print("\n=== Teste 1: Autenticação básica ===")
session1 = requests.Session()
session1.auth = (jira_user, jira_token)
session1.verify = False
session1.headers.update({"Content-Type": "application/json"})

resp1 = session1.get(f"{jira_url}/rest/api/2/issue/PLTFAT-13044?fields=key")
print(f"Status Code: {resp1.status_code}")

# Teste 2: Bearer Token
print("\n=== Teste 2: Bearer Token ===")
session2 = requests.Session()
session2.verify = False
session2.headers.update({
    "Content-Type": "application/json",
    "Authorization": f"Bearer {jira_token}"
})

resp2 = session2.get(f"{jira_url}/rest/api/2/issue/PLTFAT-13044?fields=key")
print(f"Status Code: {resp2.status_code}")

# Teste 3: Header customizado (compatibilidade Atlassian)
print("\n=== Teste 3: Header X-Atlassian-Token ===")
session3 = requests.Session()
session3.verify = False
session3.headers.update({
    "Content-Type": "application/json",
    "Authorization": f"Bearer {jira_token}",
    "X-Atlassian-Token": "no-check"
})

resp3 = session3.get(f"{jira_url}/rest/api/2/issue/PLTFAT-13044?fields=key")
print(f"Status Code: {resp3.status_code}")

if resp3.status_code == 200:
    print("✅ Método 3 funcionou!")
    print(f"Issue: {resp3.json()}")
