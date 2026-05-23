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
from playwright.sync_api import sync_playwright

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class JiraApiError(RuntimeError):
    pass


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


@dataclass(frozen=True)
class Scenario:
    feature_file: str
    feature_name: str
    scenario_name: str

    @property
    def test_summary(self) -> str:
        return f"[AUTO] {self.feature_name} :: {self.scenario_name}"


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


@dataclass
class RpaConfig:
    jira_base_url: str
    jira_project_key: str
    jira_user: Optional[str]
    jira_api_token: Optional[str]
    features_path: str
    test_plan_key: Optional[str]
    test_execution_key: Optional[str]
    auto_create_test_plan: bool
    auto_create_test_execution: bool
    test_plan_summary_prefix: str
    test_execution_summary_prefix: str
    verify_ssl: bool
    request_delay_seconds: float
    max_retries: int
    dry_run: bool
    skip_existing_check: bool


class BrowserSessionAuth:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def login_and_get_cookies(self) -> List[Dict[str, object]]:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            context = browser.new_context(ignore_https_errors=True)
            page = context.new_page()
            page.goto(self.base_url, wait_until="domcontentloaded")

            print("\n[ACAO NECESSARIA] Faca login no Jira na janela aberta.")
            print("O script ira continuar automaticamente apos detectar o login.")
            print("A janela ficara aberta por tempo suficiente para preencher usuario/senha.")

            # Aguarda ate 10 minutos. So considera login concluido apos um tempo
            # minimo para evitar fechar a janela antes do preenchimento manual.
            start_ts = time.time()
            min_interaction_seconds = 20
            for _ in range(600):
                time.sleep(1)
                current_url = page.url.lower()

                has_password_input = False
                try:
                    has_password_input = page.locator(
                        'input[type="password"], input[name="os_password"], #login-form-password'
                    ).first.is_visible(timeout=300)
                except Exception:
                    has_password_input = False

                enough_time = (time.time() - start_ts) >= min_interaction_seconds

                # Login concluido quando nao estiver em URL de login e nao houver campo de senha.
                if enough_time and "login.jsp" not in current_url and "login" not in current_url and not has_password_input:
                    # Garante que carregou algo apos o login
                    try:
                        page.wait_for_load_state("networkidle", timeout=5000)
                    except Exception:
                        pass
                    print("[OK] Login detectado! Capturando sessao...")
                    break
            else:
                raise RuntimeError("Timeout esperando login no Jira (10 minutos).")

            cookies = context.cookies()
            browser.close()
            if not cookies:
                raise RuntimeError("Nao foi possivel capturar cookies de sessao do Jira.")
            return cookies


class JiraCookieClient:
    def __init__(
        self,
        base_url: str,
        cookies: List[Dict[str, object]],
        jira_api_token: Optional[str],
        verify_ssl: bool,
        request_delay_seconds: float,
        max_retries: int,
    ):
        self.base_url = base_url.rstrip("/")
        self.verify_ssl = verify_ssl
        self.request_delay_seconds = request_delay_seconds
        self.max_retries = max_retries
        self.session = requests.Session()
        self.session.verify = verify_ssl
        self.session.headers.update({"Content-Type": "application/json", "X-Atlassian-Token": "no-check"})

        # Fallback robusto: usa token de API quando disponível.
        if jira_api_token:
            self.session.headers.update({"Authorization": f"Bearer {jira_api_token}"})

        for c in cookies:
            name = c.get("name")
            value = c.get("value")
            domain = c.get("domain")
            path = c.get("path", "/")
            if name and value:
                self.session.cookies.set(name, value, domain=domain, path=path)

    def _request(self, method: str, endpoint: str, *, expected: Tuple[int, ...] = (200,), **kwargs):
        url = f"{self.base_url}{endpoint}"
        last_err = None

        for attempt in range(1, self.max_retries + 1):
            if self.request_delay_seconds > 0:
                time.sleep(self.request_delay_seconds)

            response = self.session.request(method, url, timeout=60, **kwargs)

            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After", "")
                try:
                    suggested = int(retry_after)
                except (ValueError, TypeError):
                    suggested = 0
                wait_time = max(1, min(suggested if suggested > 0 else 2 ** attempt, 90))
                print(f"[429] Rate limit. Esperando {wait_time}s (tentativa {attempt}/{self.max_retries})")
                time.sleep(wait_time)
                last_err = JiraApiError("Rate limit")
                continue

            if response.status_code in (401, 403):
                raise JiraApiError(
                    f"Sessao invalida/expirada na API {method} {endpoint}: HTTP {response.status_code}"
                )

            if response.status_code not in expected:
                msg = response.text[:500] if response.text else ""
                last_err = JiraApiError(f"Erro API {method} {endpoint}: HTTP {response.status_code} - {msg}")
                if attempt == self.max_retries:
                    raise last_err
                time.sleep(min(2 ** attempt, 30))
                continue

            if response.text.strip():
                ctype = response.headers.get("Content-Type", "")
                if "application/json" in ctype:
                    return response.json()
                return response.text
            return None

        if last_err:
            raise last_err
        raise JiraApiError(f"Falha sem resposta valida: {method} {endpoint}")

    def issue_exists(self, issue_key: str) -> bool:
        endpoint = f"{self.base_url}/rest/api/2/issue/{issue_key}?fields=key"
        for attempt in range(1, self.max_retries + 1):
            if self.request_delay_seconds > 0:
                time.sleep(self.request_delay_seconds)

            response = self.session.request("GET", endpoint, timeout=60)
            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After", "")
                try:
                    suggested = int(retry_after)
                except (ValueError, TypeError):
                    suggested = 0
                wait_time = max(1, min(suggested if suggested > 0 else 2 ** attempt, 90))
                print(f"[429] Rate limit. Esperando {wait_time}s (tentativa {attempt}/{self.max_retries})")
                time.sleep(wait_time)
                continue

            if response.status_code in (401, 403):
                raise JiraApiError(
                    f"Sessao invalida/expirada na API GET /rest/api/2/issue/{issue_key}: HTTP {response.status_code}"
                )

            if response.status_code == 200:
                return True
            if response.status_code == 404:
                return False

            msg = response.text[:500] if response.text else ""
            raise JiraApiError(f"Erro API GET /rest/api/2/issue/{issue_key}: HTTP {response.status_code} - {msg}")

        raise JiraApiError(f"Rate limit persistente ao verificar issue {issue_key}")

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

    def fetch_existing_auto_tests(self, project_key: str) -> Dict[str, str]:
        by_summary: Dict[str, str] = {}
        start_at = 0
        max_results = 100

        while True:
            jql = (
                f'project = "{project_key}" AND issuetype = "Test" '
                f'AND summary ~ "[AUTO]" ORDER BY created DESC'
            )
            params = {
                "jql": jql,
                "fields": "key,summary",
                "maxResults": max_results,
                "startAt": start_at,
            }
            data = self._request("GET", "/rest/api/2/search", params=params, expected=(200,))
            issues = data.get("issues", [])

            for issue in issues:
                summary = issue.get("fields", {}).get("summary", "")
                key = issue.get("key")
                if summary and key:
                    by_summary[normalize_text(summary)] = key

            total = data.get("total", 0)
            start_at += len(issues)
            if start_at >= total or not issues:
                break

        return by_summary

    def get_tests_in_test_plan(self, test_plan_key: str) -> Set[str]:
        data = self._request("GET", f"/rest/raven/1.0/api/testplan/{test_plan_key}/test", expected=(200,))
        keys: Set[str] = set()
        if isinstance(data, list):
            for item in data:
                if isinstance(item, str):
                    keys.add(item)
                elif isinstance(item, dict) and item.get("key"):
                    keys.add(item["key"])
        return keys

    def add_tests_to_test_plan(self, test_plan_key: str, test_keys: List[str]) -> None:
        self._request("POST", f"/rest/raven/1.0/api/testplan/{test_plan_key}/test", json=test_keys, expected=(200, 204))

    def get_tests_in_test_execution(self, test_exec_key: str) -> Set[str]:
        data = self._request("GET", f"/rest/raven/1.0/api/testexec/{test_exec_key}/test", expected=(200,))
        keys: Set[str] = set()
        if isinstance(data, list):
            for item in data:
                if isinstance(item, str):
                    keys.add(item)
                elif isinstance(item, dict) and item.get("key"):
                    keys.add(item["key"])
        return keys

    def add_tests_to_test_execution(self, test_exec_key: str, test_keys: List[str]) -> None:
        self._request("POST", f"/rest/raven/1.0/api/testexec/{test_exec_key}/test", json=test_keys, expected=(200, 204))


class RpaScenarioSync:
    def __init__(self, config: RpaConfig, client: JiraCookieClient):
        self.config = config
        self.client = client

    def _ensure_test_plan(self) -> str:
        # Confiar na chave configurada diretamente — evita requisicao desnecessaria
        if self.config.test_plan_key:
            return self.config.test_plan_key

        if not self.config.auto_create_test_plan:
            raise RuntimeError("Test Plan nao existe e auto_create_test_plan=false")

        summary = f"{self.config.test_plan_summary_prefix} {dt.datetime.now():%Y-%m-%d %H:%M}"
        if self.config.dry_run:
            return f"{self.config.jira_project_key}-DRYPLAN"

        return self.client.create_issue(
            project_key=self.config.jira_project_key,
            issue_type="Test Plan",
            summary=summary,
            description="Criada automaticamente pelo RPA de cenarios.",
        )

    def _ensure_test_execution(self) -> Optional[str]:
        if self.config.test_execution_key:
            return self.config.test_execution_key

        if not self.config.auto_create_test_execution:
            print("[INFO] Test Execution nao configurada e auto_create_test_execution=false. Testes serao vinculados apenas ao Test Plan.")
            return None

        summary = f"{self.config.test_execution_summary_prefix} {dt.datetime.now():%Y-%m-%d %H:%M}"
        if self.config.dry_run:
            return f"{self.config.jira_project_key}-DRYEXEC"

        return self.client.create_issue(
            project_key=self.config.jira_project_key,
            issue_type="Test Execution",
            summary=summary,
            description="Criada automaticamente pelo RPA de cenarios.",
        )

    def run(self) -> Dict[str, object]:
        features_root = Path(self.config.features_path).expanduser().resolve()
        if not features_root.exists():
            raise FileNotFoundError(f"Pasta de features nao encontrada: {features_root}")

        scenarios = discover_scenarios(features_root)
        if not scenarios:
            return {"status": "ok", "message": "Nenhum scenario encontrado.", "total_scenarios": 0}

        print(f"Cenarios descobertos: {len(scenarios)}")

        test_plan_key = self._ensure_test_plan()
        test_exec_key = self._ensure_test_execution()

        existing_plan_tests: Set[str] = set()
        existing_exec_tests: Set[str] = set()
        existing_auto_tests: Dict[str, str] = {}

        if self.config.skip_existing_check:
            print("[INFO] Modo skip_existing_check=true: criando todos os testes sem verificar duplicatas iniciais.")
            existing_auto_tests = {}
            existing_plan_tests = set()
            existing_exec_tests = set()
        elif not self.config.dry_run:
            existing_plan_tests = self.client.get_tests_in_test_plan(test_plan_key)
            if test_exec_key:
                existing_exec_tests = self.client.get_tests_in_test_execution(test_exec_key)
            existing_auto_tests = self.client.fetch_existing_auto_tests(self.config.jira_project_key)

        created_tests: List[str] = []
        reused_tests: List[str] = []
        skipped_local_duplicates: List[str] = []
        to_add_plan: List[str] = []
        to_add_exec: List[str] = []
        local_seen: Set[str] = set()

        for idx, scenario in enumerate(scenarios, start=1):
            local_key = normalize_text(f"{scenario.feature_name}::{scenario.scenario_name}")
            if local_key in local_seen:
                skipped_local_duplicates.append(scenario.scenario_name)
                continue
            local_seen.add(local_key)

            summary_norm = normalize_text(scenario.test_summary)
            existing_key = existing_auto_tests.get(summary_norm)

            if existing_key:
                test_key = existing_key
                reused_tests.append(test_key)
            else:
                if self.config.dry_run:
                    test_key = f"{self.config.jira_project_key}-DRYTEST-{idx}"
                else:
                    test_key = self.client.create_issue(
                        project_key=self.config.jira_project_key,
                        issue_type="Test",
                        summary=scenario.test_summary,
                        description=(
                            f"Scenario sincronizado automaticamente.\n"
                            f"Arquivo: {scenario.feature_file}"
                        ),
                    )
                    existing_auto_tests[summary_norm] = test_key
                created_tests.append(test_key)

            if test_key not in existing_plan_tests:
                to_add_plan.append(test_key)
            if test_key not in existing_exec_tests:
                to_add_exec.append(test_key)

        if not self.config.dry_run:
            if to_add_plan:
                self.client.add_tests_to_test_plan(test_plan_key, sorted(set(to_add_plan)))
            if to_add_exec and test_exec_key:
                self.client.add_tests_to_test_execution(test_exec_key, sorted(set(to_add_exec)))

        return {
            "status": "ok",
            "features_root": str(features_root),
            "test_plan_key": test_plan_key,
            "test_execution_key": test_exec_key,
            "total_scenarios_discovered": len(scenarios),
            "created_tests": sorted(set(created_tests)),
            "reused_existing_tests": sorted(set(reused_tests)),
            "skipped_local_duplicates": sorted(set(skipped_local_duplicates)),
            "added_to_test_plan": sorted(set(to_add_plan)),
            "added_to_test_execution": sorted(set(to_add_exec)),
            "dry_run": self.config.dry_run,
        }


def parse_bool(v: Optional[str], default: bool) -> bool:
    if v is None:
        return default
    return str(v).strip().lower() in {"1", "true", "yes", "y", "on"}


def load_config(args: argparse.Namespace) -> RpaConfig:
    load_dotenv(override=False)

    def pick(name: str, fallback: Optional[str] = None) -> Optional[str]:
        return args.__dict__.get(name.lower()) or os.getenv(name, fallback)

    jira_base_url = pick("JIRA_BASE_URL")
    jira_project_key = pick("JIRA_PROJECT_KEY")
    features_path = pick("FEATURES_PATH", "./features")

    if not jira_base_url or not jira_project_key:
        raise ValueError("Defina JIRA_BASE_URL e JIRA_PROJECT_KEY no .env ou argumentos.")

    return RpaConfig(
        jira_base_url=jira_base_url,
        jira_project_key=jira_project_key,
        jira_user=pick("JIRA_USER"),
        jira_api_token=pick("JIRA_API_TOKEN"),
        features_path=features_path or "./features",
        test_plan_key=pick("JIRA_TEST_PLAN_KEY"),
        test_execution_key=pick("JIRA_TEST_EXECUTION_KEY"),
        auto_create_test_plan=parse_bool(pick("AUTO_CREATE_TEST_PLAN"), True),
        auto_create_test_execution=parse_bool(pick("AUTO_CREATE_TEST_EXECUTION"), True),
        test_plan_summary_prefix=pick("TEST_PLAN_SUMMARY_PREFIX", "Plano de Testes Automacao") or "Plano de Testes Automacao",
        test_execution_summary_prefix=pick("TEST_EXECUTION_SUMMARY_PREFIX", "Execucao de Testes Automacao") or "Execucao de Testes Automacao",
        verify_ssl=parse_bool(pick("VERIFY_SSL"), False),
        request_delay_seconds=float(pick("REQUEST_DELAY_SECONDS", "0.8") or "0.8"),
        max_retries=int(pick("MAX_RETRIES", "8") or "8"),
        dry_run=parse_bool(pick("DRY_RUN"), False),
        skip_existing_check=parse_bool(pick("SKIP_EXISTING_CHECK"), False),
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="RPA para criar e vincular cenarios .feature no Jira/Xray em massa")
    p.add_argument("--jira-base-url")
    p.add_argument("--jira-project-key")
    p.add_argument("--features-path")
    p.add_argument("--jira-test-plan-key")
    p.add_argument("--jira-test-execution-key")
    p.add_argument("--auto-create-test-plan")
    p.add_argument("--auto-create-test-execution")
    p.add_argument("--verify-ssl")
    p.add_argument("--request-delay-seconds")
    p.add_argument("--max-retries")
    p.add_argument("--dry-run")
    p.add_argument("--skip-existing-check")
    return p


def main() -> int:
    args = build_parser().parse_args()
    config = load_config(args)

    auth = BrowserSessionAuth(config.jira_base_url)
    cookies = auth.login_and_get_cookies()

    client = JiraCookieClient(
        base_url=config.jira_base_url,
        cookies=cookies,
        jira_api_token=config.jira_api_token,
        verify_ssl=config.verify_ssl,
        request_delay_seconds=config.request_delay_seconds,
        max_retries=config.max_retries,
    )
    if not config.dry_run:
        print("[INFO] Aguardando 20s antes de iniciar chamadas a API para evitar rate limit...")
        time.sleep(20)
    service = RpaScenarioSync(config, client)
    result = service.run()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
