import argparse
import datetime as dt
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import requests
import urllib3
from dotenv import load_dotenv

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class JiraApiError(RuntimeError):
    pass


@dataclass(frozen=True)
class Scenario:
    feature_file: str
    feature_name: str
    scenario_name: str

    @property
    def normalized_name(self) -> str:
        return normalize_text(f"{self.feature_name} :: {self.scenario_name}")

    @property
    def test_summary(self) -> str:
        return f"[AUTO] {self.feature_name} :: {self.scenario_name}"


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


def parse_feature_file(path: Path) -> List[Scenario]:
    scenarios: List[Scenario] = []
    feature_name = path.stem

    scenario_pattern = re.compile(r"^\s*Scenario(?: Outline)?:\s*(.+)$", re.IGNORECASE)
    feature_pattern = re.compile(r"^\s*Feature:\s*(.+)$", re.IGNORECASE)

    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        feature_match = feature_pattern.match(line)
        if feature_match:
            feature_name = feature_match.group(1).strip()
            continue

        scenario_match = scenario_pattern.match(line)
        if scenario_match:
            scenario_name = scenario_match.group(1).strip()
            scenarios.append(
                Scenario(
                    feature_file=str(path),
                    feature_name=feature_name,
                    scenario_name=scenario_name,
                )
            )

    return scenarios


def discover_scenarios(features_root: Path) -> List[Scenario]:
    all_scenarios: List[Scenario] = []
    for feature_path in sorted(features_root.rglob("*.feature")):
        all_scenarios.extend(parse_feature_file(feature_path))
    return all_scenarios


class JiraXrayClient:
    def __init__(self, base_url: str, user: str, token: str, timeout: int = 30, verify_ssl: bool = False, use_bearer_token: bool = True):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.verify_ssl = verify_ssl
        self.session = requests.Session()
        self.session.verify = verify_ssl
        self.session.headers.update({"Content-Type": "application/json"})
        
        # Usa Bearer Token se habilitado, senão autenticação básica
        if use_bearer_token:
            self.session.headers.update({"Authorization": f"Bearer {token}"})
        else:
            self.session.auth = (user, token)

    def _request(self, method: str, endpoint: str, *, expected: Tuple[int, ...] = (200,), max_retries: int = 5, **kwargs):
        url = f"{self.base_url}{endpoint}"
        
        for attempt in range(1, max_retries + 1):
            try:
                response = self.session.request(method, url, timeout=self.timeout, **kwargs)
                
                # Retry em 429 (rate limit)
                if response.status_code == 429:
                    if attempt < max_retries:
                        wait_time = min(2 ** (attempt - 1), 60)  # Exponential backoff, max 60s
                        print(f"⏳ Rate limited (429). Aguardando {wait_time}s antes de tentar novamente ({attempt}/{max_retries})...")
                        time.sleep(wait_time)
                        continue
                    else:
                        raise JiraApiError(
                            f"Rate limit persistente após {max_retries} tentativas: HTTP 429"
                        )
                
                if response.status_code not in expected:
                    raise JiraApiError(
                        f"Erro na API {method} {endpoint}: HTTP {response.status_code} - {response.text[:500]}"
                    )
                
                if response.text.strip():
                    ctype = response.headers.get("Content-Type", "")
                    if "application/json" in ctype:
                        return response.json()
                    return response.text
                return None
                
            except requests.exceptions.Timeout:
                if attempt < max_retries:
                    wait_time = min(2 ** (attempt - 1), 60)
                    print(f"⏳ Timeout na requisição. Aguardando {wait_time}s ({attempt}/{max_retries})...")
                    time.sleep(wait_time)
                    continue
                else:
                    raise
        
        raise JiraApiError(f"Falha na requisição após {max_retries} tentativas")

    def issue_exists(self, issue_key: str) -> bool:
        endpoint = f"/rest/api/2/issue/{issue_key}?fields=key"
        try:
            self._request("GET", endpoint, expected=(200,))
            return True
        except JiraApiError:
            return False

    def create_issue(self, project_key: str, issue_type: str, summary: str, description: str = "") -> str:
        payload = {
            "fields": {
                "project": {"key": project_key},
                "summary": summary,
                "description": description,
                "issuetype": {"name": issue_type},
            }
        }
        data = self._request("POST", "/rest/api/2/issue", json=payload, expected=(201,))
        return data["key"]

    def find_test_by_summary(self, project_key: str, summary: str) -> Optional[str]:
        jql = (
            f'project = "{project_key}" '
            f'AND issuetype = "Test" '
            f'AND summary ~ "{summary.replace("\"", "\\\"")}" '
            "ORDER BY created DESC"
        )
        params = {
            "jql": jql,
            "fields": "key,summary",
            "maxResults": 25,
        }
        data = self._request("GET", "/rest/api/2/search", params=params)

        target = normalize_text(summary)
        for issue in data.get("issues", []):
            current = normalize_text(issue.get("fields", {}).get("summary", ""))
            if current == target:
                return issue["key"]
        return None

    def get_tests_in_test_plan(self, test_plan_key: str) -> Set[str]:
        endpoint = f"/rest/raven/1.0/api/testplan/{test_plan_key}/test"
        data = self._request("GET", endpoint, expected=(200,))
        keys: Set[str] = set()

        if isinstance(data, list):
            for item in data:
                if isinstance(item, str):
                    keys.add(item)
                elif isinstance(item, dict) and "key" in item:
                    keys.add(item["key"])
        return keys

    def add_tests_to_test_plan(self, test_plan_key: str, test_keys: List[str]) -> None:
        endpoint = f"/rest/raven/1.0/api/testplan/{test_plan_key}/test"
        self._request("POST", endpoint, json=test_keys, expected=(200, 204))

    def get_tests_in_test_execution(self, test_exec_key: str) -> Set[str]:
        endpoint = f"/rest/raven/1.0/api/testexec/{test_exec_key}/test"
        data = self._request("GET", endpoint, expected=(200,))
        keys: Set[str] = set()

        if isinstance(data, list):
            for item in data:
                if isinstance(item, str):
                    keys.add(item)
                elif isinstance(item, dict) and "key" in item:
                    keys.add(item["key"])
        return keys

    def add_tests_to_test_execution(self, test_exec_key: str, test_keys: List[str]) -> None:
        endpoint = f"/rest/raven/1.0/api/testexec/{test_exec_key}/test"
        self._request("POST", endpoint, json=test_keys, expected=(200, 204))


@dataclass
class SyncConfig:
    jira_base_url: str
    jira_user: str
    jira_api_token: str
    jira_project_key: str
    features_path: str
    test_plan_key: Optional[str]
    test_execution_key: Optional[str]
    auto_create_test_plan: bool
    auto_create_test_execution: bool
    test_plan_summary_prefix: str
    test_execution_summary_prefix: str
    dry_run: bool


class ScenarioSyncService:
    def __init__(self, config: SyncConfig):
        self.config = config
        self.client = JiraXrayClient(
            base_url=config.jira_base_url,
            user=config.jira_user,
            token=config.jira_api_token,
            verify_ssl=False,
            use_bearer_token=True,
        )

    def _ensure_test_plan(self) -> str:
        if self.config.test_plan_key and self.client.issue_exists(self.config.test_plan_key):
            return self.config.test_plan_key

        if not self.config.auto_create_test_plan:
            raise RuntimeError(
                "Test Plan nao existe ou nao foi informada e AUTO_CREATE_TEST_PLAN=false."
            )

        summary = f"{self.config.test_plan_summary_prefix} {dt.datetime.now():%Y-%m-%d %H:%M}"
        if self.config.dry_run:
            return f"{self.config.jira_project_key}-DRYPLAN"

        return self.client.create_issue(
            project_key=self.config.jira_project_key,
            issue_type="Test Plan",
            summary=summary,
            description="Criada automaticamente para sincronizacao de cenarios de automacao.",
        )

    def _ensure_test_execution(self) -> str:
        if self.config.test_execution_key and self.client.issue_exists(self.config.test_execution_key):
            return self.config.test_execution_key

        if not self.config.auto_create_test_execution:
            raise RuntimeError(
                "Test Execution nao existe ou nao foi informada e AUTO_CREATE_TEST_EXECUTION=false."
            )

        summary = f"{self.config.test_execution_summary_prefix} {dt.datetime.now():%Y-%m-%d %H:%M}"
        if self.config.dry_run:
            return f"{self.config.jira_project_key}-DRYEXEC"

        return self.client.create_issue(
            project_key=self.config.jira_project_key,
            issue_type="Test Execution",
            summary=summary,
            description="Criada automaticamente para receber cenarios de automacao.",
        )

    def run(self) -> Dict[str, object]:
        features_root = Path(self.config.features_path).expanduser().resolve()
        if not features_root.exists():
            raise FileNotFoundError(f"Pasta de features nao encontrada: {features_root}")

        scenarios = discover_scenarios(features_root)
        if not scenarios:
            return {
                "status": "ok",
                "message": "Nenhum scenario encontrado.",
                "features_root": str(features_root),
                "total_scenarios": 0,
            }

        test_plan_key = self._ensure_test_plan()
        test_exec_key = self._ensure_test_execution()

        existing_plan_tests: Set[str] = set()
        existing_exec_tests: Set[str] = set()
        if not self.config.dry_run:
            existing_plan_tests = self.client.get_tests_in_test_plan(test_plan_key)
            existing_exec_tests = self.client.get_tests_in_test_execution(test_exec_key)

        created_tests: List[str] = []
        reused_tests: List[str] = []
        skipped_duplicates: List[str] = []
        to_add_plan: List[str] = []
        to_add_exec: List[str] = []

        # Evita subir cenario repetido na mesma coleta local
        local_seen: Set[str] = set()

        for scenario in scenarios:
            scenario_id = scenario.normalized_name
            if scenario_id in local_seen:
                skipped_duplicates.append(scenario.scenario_name)
                continue
            local_seen.add(scenario_id)

            existing_test_key = None
            if not self.config.dry_run:
                existing_test_key = self.client.find_test_by_summary(
                    self.config.jira_project_key,
                    scenario.test_summary,
                )

            if existing_test_key:
                test_key = existing_test_key
                reused_tests.append(test_key)
            else:
                if self.config.dry_run:
                    test_key = f"{self.config.jira_project_key}-DRYTEST-{len(created_tests) + 1}"
                else:
                    test_key = self.client.create_issue(
                        project_key=self.config.jira_project_key,
                        issue_type="Test",
                        summary=scenario.test_summary,
                        description=(
                            f"Scenario sincronizado automaticamente.\\n"
                            f"Arquivo: {scenario.feature_file}"
                        ),
                    )
                    time.sleep(0.5)  # Pequeno delay para evitar rate limit
                created_tests.append(test_key)

            if test_key not in existing_plan_tests:
                to_add_plan.append(test_key)
            if test_key not in existing_exec_tests:
                to_add_exec.append(test_key)

        if not self.config.dry_run:
            if to_add_plan:
                self.client.add_tests_to_test_plan(test_plan_key, sorted(set(to_add_plan)))
            if to_add_exec:
                self.client.add_tests_to_test_execution(test_exec_key, sorted(set(to_add_exec)))

        return {
            "status": "ok",
            "features_root": str(features_root),
            "test_plan_key": test_plan_key,
            "test_execution_key": test_exec_key,
            "total_scenarios_discovered": len(scenarios),
            "created_tests": sorted(set(created_tests)),
            "reused_existing_tests": sorted(set(reused_tests)),
            "skipped_local_duplicates": sorted(set(skipped_duplicates)),
            "added_to_test_plan": sorted(set(to_add_plan)),
            "added_to_test_execution": sorted(set(to_add_exec)),
            "dry_run": self.config.dry_run,
        }


def parse_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def load_config(cli_args: argparse.Namespace) -> SyncConfig:
    load_dotenv(override=False)

    def get(name: str, default: Optional[str] = None) -> Optional[str]:
        return cli_args.__dict__.get(name.lower()) or os.getenv(name, default)

    jira_base_url = get("JIRA_BASE_URL")
    jira_user = get("JIRA_USER")
    jira_api_token = get("JIRA_API_TOKEN")
    jira_project_key = get("JIRA_PROJECT_KEY")

    if not all([jira_base_url, jira_user, jira_api_token, jira_project_key]):
        raise ValueError(
            "Defina JIRA_BASE_URL, JIRA_USER, JIRA_API_TOKEN e JIRA_PROJECT_KEY via .env ou argumentos."
        )

    return SyncConfig(
        jira_base_url=jira_base_url,
        jira_user=jira_user,
        jira_api_token=jira_api_token,
        jira_project_key=jira_project_key,
        features_path=get("FEATURES_PATH", "./features") or "./features",
        test_plan_key=get("JIRA_TEST_PLAN_KEY"),
        test_execution_key=get("JIRA_TEST_EXECUTION_KEY"),
        auto_create_test_plan=parse_bool(get("AUTO_CREATE_TEST_PLAN", "true") or "true"),
        auto_create_test_execution=parse_bool(get("AUTO_CREATE_TEST_EXECUTION", "true") or "true"),
        test_plan_summary_prefix=get("TEST_PLAN_SUMMARY_PREFIX", "Plano de Testes Automacao")
        or "Plano de Testes Automacao",
        test_execution_summary_prefix=get(
            "TEST_EXECUTION_SUMMARY_PREFIX", "Execucao de Testes Automacao"
        )
        or "Execucao de Testes Automacao",
        dry_run=parse_bool(get("DRY_RUN", "true") or "true"),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Sincroniza cenarios .feature com Jira/Xray: cria Tests, adiciona em Test Plan e Test Execution, "
            "e evita duplicados."
        )
    )

    parser.add_argument("--jira-base-url")
    parser.add_argument("--jira-user")
    parser.add_argument("--jira-api-token")
    parser.add_argument("--jira-project-key")
    parser.add_argument("--features-path")
    parser.add_argument("--jira-test-plan-key")
    parser.add_argument("--jira-test-execution-key")
    parser.add_argument("--auto-create-test-plan")
    parser.add_argument("--auto-create-test-execution")
    parser.add_argument("--dry-run")

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    config = load_config(args)
    service = ScenarioSyncService(config)
    result = service.run()

    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
