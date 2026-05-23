import os
import requests
from dotenv import load_dotenv
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

load_dotenv()

jira_url = os.getenv("JIRA_BASE_URL")
jira_user = os.getenv("JIRA_USER")
jira_token = os.getenv("JIRA_API_TOKEN")

print(f"URL: {jira_url}")
print(f"User: {jira_user}")
print(f"Token: {jira_token[:20]}...")

session = requests.Session()
session.auth = (jira_user, jira_token)
session.verify = False
session.headers.update({"Content-Type": "application/json"})

resp = session.get(f"{jira_url}/rest/api/2/issue/PLTFAT-13044?fields=key")
print(f"\nStatus Code: {resp.status_code}")
if resp.status_code == 200:
    print("✅ Autenticação OK! Test Plan encontrada.")
    print(f"Response: {resp.json()}")
else:
    print(f"❌ Erro: {resp.status_code}")
    print(f"Response: {resp.text[:500]}")
