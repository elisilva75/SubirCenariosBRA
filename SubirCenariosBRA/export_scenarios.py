import json
from pathlib import Path
from sync_scenarios_to_jira import discover_scenarios

features_root = Path("/Users/elianags/Bradesco/Velhos AUT/gacb-aut-mtoken-activation-backend/src/test/resources/feature")
scenarios = discover_scenarios(features_root)

# CSV para planilha
csv_content = "Feature,Scenario,Test Summary\n"
for s in scenarios:
    csv_content += f'"{s.feature_name}","{s.scenario_name}","{s.test_summary}"\n'

with open("cenarios_para_subir.csv", "w", encoding="utf-8") as f:
    f.write(csv_content)

# JSON estruturado
json_content = {
    "total": len(scenarios),
    "test_plan": "PLTFAT-13044",
    "scenarios": [
        {
            "test_key": f"[NOVO]",
            "test_summary": s.test_summary,
            "description": f"Feature: {s.feature_name}\nScenario: {s.scenario_name}\nArquivo: {s.feature_file}",
        }
        for s in scenarios
    ]
}

with open("cenarios_para_subir.json", "w", encoding="utf-8") as f:
    json.dump(json_content, f, indent=2, ensure_ascii=False)

print(f"✅ Gerado cenarios_para_subir.csv com {len(scenarios)} cenários")
print(f"✅ Gerado cenarios_para_subir.json com {len(scenarios)} cenários")
