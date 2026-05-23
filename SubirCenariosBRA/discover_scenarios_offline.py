#!/usr/bin/env python3
"""
Script rápido para descobrir cenários offline (sem requisições ao Jira)
"""
import json
from pathlib import Path
from sync_scenarios_to_jira import discover_scenarios

features_root = Path("/Users/elianags/Bradesco/Velhos AUT/gacb-aut-mtoken-activation-backend/src/test/resources/feature")
scenarios = discover_scenarios(features_root)

result = {
    "total_scenarios": len(scenarios),
    "features_root": str(features_root),
    "scenarios": [
        {
            "feature_name": s.feature_name,
            "scenario_name": s.scenario_name,
            "test_summary": s.test_summary,
        }
        for s in scenarios
    ]
}

print(json.dumps(result, indent=2, ensure_ascii=False))
