#!/usr/bin/env python3
"""
Script otimizado para upload com rate limit agressivo
Estratégia: Delay MUITO grande entre requisições para não bater no rate limit
"""
import os
import sys
import time
from pathlib import Path
from dotenv import load_dotenv

# Importa a configuração base
from sync_scenarios_to_jira import (
    SyncConfig, ScenarioSyncService, discover_scenarios, 
    parse_bool, load_config, build_parser
)

# Aumenta delay global entre requisições
INTER_REQUEST_DELAY = 5  # 5 segundos entre cada requisição

class RateLimitSafeScenarioSyncService(ScenarioSyncService):
    """Wrapper que adiciona delay agressivo entre requisições"""
    
    def __init__(self, config: SyncConfig):
        super().__init__(config)
        # Sobrescreve delay no client
        self._request_count = 0
    
    def run(self):
        # Antes de rodar, aumenta delay no cliente
        self.client.timeout = 60  # Aumenta timeout para requisições longas
        
        features_root = Path(self.config.features_path).expanduser().resolve()
        if not features_root.exists():
            raise FileNotFoundError(f"Pasta de features não encontrada: {features_root}")

        scenarios = discover_scenarios(features_root)
        if not scenarios:
            return {
                "status": "ok",
                "message": "Nenhum scenario encontrado.",
                "features_root": str(features_root),
                "total_scenarios": 0,
            }

        print(f"🚀 Iniciando upload de {len(scenarios)} cenários")
        print(f"⏱️  Usando delay de {INTER_REQUEST_DELAY}s entre requisições para evitar rate limit\n")

        test_plan_key = self._ensure_test_plan()
        test_exec_key = self._ensure_test_execution()

        existing_plan_tests = set()
        existing_exec_tests = set()
        if not self.config.dry_run:
            existing_plan_tests = self.client.get_tests_in_test_plan(test_plan_key)
            time.sleep(INTER_REQUEST_DELAY)
            existing_exec_tests = self.client.get_tests_in_test_execution(test_exec_key)
            time.sleep(INTER_REQUEST_DELAY)

        created_tests = []
        reused_tests = []
        skipped_duplicates = []
        to_add_plan = []
        to_add_exec = []
        local_seen = set()

        for i, scenario in enumerate(scenarios):
            scenario_id = scenario.normalized_name
            if scenario_id in local_seen:
                skipped_duplicates.append(scenario.scenario_name)
                continue
            local_seen.add(scenario_id)

            # Progress indicator
            progress = f"({i+1}/{len(scenarios)})"
            print(f"📝 Processando {progress}: {scenario.feature_name} :: {scenario.scenario_name[:40]}")

            existing_test_key = None
            if not self.config.dry_run:
                existing_test_key = self.client.find_test_by_summary(
                    self.config.jira_project_key,
                    scenario.test_summary,
                )
                time.sleep(INTER_REQUEST_DELAY)

            if existing_test_key:
                test_key = existing_test_key
                reused_tests.append(test_key)
                print(f"   ✓ Reusando teste existente: {test_key}")
            else:
                if self.config.dry_run:
                    test_key = f"{self.config.jira_project_key}-DRYTEST-{len(created_tests) + 1}"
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
                    print(f"   + Criado novo teste: {test_key}")
                    time.sleep(INTER_REQUEST_DELAY)
                
                created_tests.append(test_key)

            if test_key not in existing_plan_tests:
                to_add_plan.append(test_key)
            if test_key not in existing_exec_tests:
                to_add_exec.append(test_key)

        print(f"\n📦 Adicionando {len(to_add_plan)} testes à Test Plan...")
        if not self.config.dry_run:
            if to_add_plan:
                self.client.add_tests_to_test_plan(test_plan_key, sorted(set(to_add_plan)))
                time.sleep(INTER_REQUEST_DELAY)
            
            print(f"📦 Adicionando {len(to_add_exec)} testes à Test Execution...")
            if to_add_exec:
                self.client.add_tests_to_test_execution(test_exec_key, sorted(set(to_add_exec)))
                time.sleep(INTER_REQUEST_DELAY)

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


if __name__ == "__main__":
    parser = build_parser()
    args = parser.parse_args()
    config = load_config(args)
    service = RateLimitSafeScenarioSyncService(config)
    result = service.run()
    
    import json
    print("\n" + "="*80)
    print("✅ RESULTADO FINAL:")
    print("="*80)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    
    sys.exit(0)
