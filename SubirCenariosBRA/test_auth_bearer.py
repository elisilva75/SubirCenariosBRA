import os
import requests
import urllib3
from dotenv import load_dotenv

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

load_dotenv()

jira_url = os.getenv("JIRA_BASE_URL")
jira_token = os.getenv("JIRA_API_TOKEN")

# Tenta com Bearer Token
session = requests.Session()
session.verify = False
session.headers.update({
    "Content-Type": "application/json",
    "Authorization": f"Bearer {jira_token}"
})

resp = session.get(f"{jira_url}/rest/api/2/issue/PLTFAT-13044?fields=key,summary")
print(f"Status Code: {resp.status_code}")
if resp.status_code == 200:
    print("✅ Autenticação OK!")
    data = resp.json()
    print(f"Issue Key: {data.get('key')}")
    print(f"Summary: {data.get('fields', {}).get('summary')}")
else:
    print(f"❌ Erro: {resp.text[:200]}")
