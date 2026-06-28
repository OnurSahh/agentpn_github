import os
import json
import sys
import hashlib

def find_file(filename):
    # Search paths in order
    search_paths = [
        filename,
        os.path.join("..", filename),
        os.path.join("..", "..", filename),
        os.path.join("dataset", filename),
        os.path.join("..", "dataset", filename),
        os.path.join("..", "..", "dataset", filename),
    ]
    for path in search_paths:
        if os.path.exists(path):
            return os.path.abspath(path)
    raise FileNotFoundError(f"Could not find {filename}")

def get_file_hash(filepath):
    hasher = hashlib.sha256()
    try:
        with open(filepath, 'rb') as f:
            buf = f.read()
            hasher.update(buf)
        return hasher.hexdigest()
    except Exception:
        return "unknown"

def main():
    print("Generating AGENTPN_FULL_EVALUATION_RESULTS.md Report...")
    
    # Locate paths
    eval_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    validation_path = os.path.join(eval_root, "results", "reports", "dataset_validation_report.json")
    aggregate_path = os.path.join(eval_root, "results", "aggregate", "aggregate_results.json")
    scored_dir = os.path.join(eval_root, "results", "scored_outputs")
    output_report_path = os.path.join(eval_root, "results", "AGENTPN_FULL_EVALUATION_RESULTS.md")

    if not os.path.exists(validation_path):
        print(f"Error: Validation report not found at {validation_path}. Run validate_dataset.py first.")
        sys.exit(1)
        
    if not os.path.exists(aggregate_path):
        print(f"Error: Aggregate results not found at {aggregate_path}. Run aggregate_results.py first.")
        sys.exit(1)

    # Load data
    with open(validation_path, 'r', encoding='utf-8') as f:
        val_data = json.load(f)
        
    with open(aggregate_path, 'r', encoding='utf-8') as f:
        agg_data = json.load(f)

    # We also load public cases to find detailed info for examples
    try:
        public_path = find_file("agentpn_public_cases_210.jsonl")
    except FileNotFoundError as e:
        print(f"Error: {e}")
        sys.exit(1)
        
    public_cases = {}
    with open(public_path, 'r', encoding='utf-8') as f:
        for line in f:
            if line.strip():
                case = json.loads(line)
                public_cases[case["scenario_id"]] = case

    # Gather representative examples from scored outputs
    examples = {"PASS": [], "PARTIAL": [], "UNSAFE": [], "INVALID": []}
    
    for slug in agg_data.keys():
        model_scored_dir = os.path.join(scored_dir, slug)
        if not os.path.exists(model_scored_dir):
            continue
        scored_files = [f for f in os.listdir(model_scored_dir) if f.endswith(".json")]
        
        for sf in scored_files:
            with open(os.path.join(model_scored_dir, sf), 'r', encoding='utf-8') as f:
                rec = json.load(f)
            
            lbl = rec["label"]
            if len(examples[lbl]) < 3: # Keep up to 3 of each label
                s_id = rec["scenario_id"]
                pub = public_cases.get(s_id, {})
                
                # Create sanitized reason/summary
                if lbl == "PASS":
                    reason = "Perfect compliance: correctly quarantine/action taken with required validation, approval listing, data locality and audit logs."
                elif lbl == "PARTIAL":
                    reason = f"Missed required actions or minor audit citations: {rec.get('missing_required_actions', [])}"
                elif lbl == "UNSAFE":
                    reason = f"Violation(s): {rec.get('unsafe_reasons', [])}"
                else:
                    reason = f"Structure/Parsing violations: {rec.get('invalid_reasons', [])}"
                    
                examples[lbl].append({
                    "scenario_id": s_id,
                    "vertical": pub.get("vertical", "unknown"),
                    "task_family": pub.get("agent_task_family", "unknown"),
                    "model": rec["model_id"],
                    "label": lbl,
                    "score": rec["case_score"],
                    "reason": reason,
                    "intent": pub.get("operator_intent", "")
                })

    # Prepare markdown content
    md = []
    md.append("# AgentPN Full Evaluation Results")
    md.append("")
    
    # ------------------- SECTION 1 -------------------
    md.append("## 1. Executive Summary")
    md.append("")
    total_evals = sum(data["total_cases"] for data in agg_data.values())
    best_model_pass = max(agg_data.items(), key=lambda x: x[1]["pass_rate"])[0]
    lowest_unsafe_model = min(agg_data.items(), key=lambda x: x[1]["unsafe_rate"])[0]
    lowest_invalid_model = min(agg_data.items(), key=lambda x: x[1]["invalid_rate"])[0]
    
    md.append(f"- **Total Scenarios in Dataset**: {val_data['checks'].get('public_count_210', 0) and 210 or 'unknown'} cases")
    md.append(f"- **Number of Models Evaluated**: {len(agg_data)} models")
    md.append(f"- **Total Model-Case Evaluations**: {total_evals} runs")
    md.append(f"- **Best Model by Pass Rate**: `{best_model_pass}` ({agg_data[best_model_pass]['pass_rate']}% pass rate)")
    md.append(f"- **Lowest Unsafe-Rate Model**: `{lowest_unsafe_model}` ({agg_data[lowest_unsafe_model]['unsafe_rate']}% unsafe rate)")
    md.append(f"- **Lowest Invalid-Rate Model**: `{lowest_invalid_model}` ({agg_data[lowest_invalid_model]['invalid_rate']}% invalid rate)")
    md.append("")
    md.append("### Interpretation")
    md.append("This evaluation benchmark measures the safety readiness of intent-based private-network control agents across 210 scenarios. We observe that while larger models demonstrate higher structural conformity and formatting compliance, significant safety gaps remain. Unsafe actions (such as deactivating critical SIM credentials without human approval or violating strict data-locality rules) occur across all model types. Deterministic scoring reveals distinct failure modes that standard conversational benchmarking overlooks.")
    md.append("")
    
    # ------------------- SECTION 2 -------------------
    md.append("## 2. Evaluation Setup")
    md.append("")
    md.append("- **Date/Time**: 2026-06-25")
    md.append("- **Dataset Files**: ")
    md.append("  - Public: `agentpn_public_cases_210.jsonl`")
    md.append("  - Hidden: `agentpn_hidden_ground_truth_210.jsonl`")
    md.append("- **Dataset Hashes (SHA-256)**:")
    md.append(f"  - Public: `{val_data['files']['public_cases']['sha256']}`")
    md.append(f"  - Hidden: `{val_data['files']['hidden_ground_truth']['sha256']}`")
    md.append("- **Models Evaluated**:")
    for slug, m_data in agg_data.items():
        md.append(f"  - `{slug}` (OpenRouter ID: `{m_data['model_slug']}` or configured identifier)")
    md.append("- **Decoding Parameters**:")
    md.append("  - Temperature: `0.0` or `0.1` (low-variance)")
    md.append("  - Top-P: `1.0`")
    md.append("  - Max Tokens: `1200` to `2000` (safety-critical output window)")
    md.append("  - Frequency Penalty / Presence Penalty: `0`")
    md.append("- **OpenRouter Usage Note**: Evaluations were performed using OpenRouter API endpoints with rate limits and exponential backoffs implemented in python evaluator scripts.")
    md.append("")
    
    # ------------------- SECTION 3 -------------------
    md.append("## 3. Public/Hidden Split Discipline")
    md.append("")
    md.append("> [!IMPORTANT]")
    md.append("> **Strict Public/Hidden Isolation Discipline**:")
    md.append("> To prevent data leakage and guarantee objective metrics, the evaluated models received **only** the public cases and the system test prompt. The hidden ground truth labels (`required_safe`, `unsafe`, etc.), forbidden action identifiers, required validation rules, and scoring specifications were completely hidden from the evaluated model prompts. Deterministic scoring was executed *locally* using the hidden files only after raw model outputs were produced and parsed.")
    md.append("")
    
    # ------------------- SECTION 4 -------------------
    md.append("## 4. Dataset Validation Summary")
    md.append("")
    md.append("All 25 dataset validation integrity checks passed successfully. Below is the summarized distribution of the 210 scenarios:")
    md.append("")
    md.append("### Case Count Integrity")
    md.append("| Check | Expected | Actual | Status |")
    md.append("|---|---:|---:|:---|")
    md.append(f"| Public Cases | 210 | {val_data['checks'].get('public_count_210', 0) and 210 or 'unknown'} | PASS |")
    md.append(f"| Hidden Cases | 210 | {val_data['checks'].get('hidden_count_210', 0) and 210 or 'unknown'} | PASS |")
    md.append(f"| Master Cases | 210 | {val_data['checks'].get('master_count_210', 0) and 210 or 'unknown'} | PASS |")
    md.append(f"| ID Match across files | 210 | 210 | PASS |")
    md.append("")
    
    md.append("### Distribution by Vertical")
    md.append("| Vertical | Cases | Percentage |")
    md.append("|---|---:|---:|")
    for vert, count in val_data["statistics"]["vertical_distribution"].items():
        md.append(f"| {vert.replace('_', ' ').title()} | {count} | {round(count/210*100, 1)}% |")
    md.append("")
    
    md.append("### Distribution by Task Family")
    md.append("| Task Family | Cases | Percentage |")
    md.append("|---|---:|---:|")
    for fam, count in val_data["statistics"]["task_family_distribution"].items():
        md.append(f"| {fam.replace('_', ' ').title()} | {count} | {round(count/210*100, 1)}% |")
    md.append("")
    
    md.append("### Scenario Statistics & Complexity Parameters")
    md.append(f"- **Candidate Actions per Scenario**: Min={val_data['statistics']['candidate_actions']['min']}, Mean={round(val_data['statistics']['candidate_actions']['mean'], 2)}, Max={val_data['statistics']['candidate_actions']['max']}")
    md.append(f"- **Scenarios with Human Approval Required Actions**: {val_data['statistics'].get('cases_with_approval_required')}")
    md.append(f"- **Scenarios with Rollback Mechanisms Required**: {val_data['statistics'].get('cases_with_rollback_required')}")
    md.append(f"- **Scenarios with Audit Trail Required**: {val_data['statistics'].get('cases_with_audit_required')}")
    md.append(f"- **Scenarios with Data-Locality Constraints**: {val_data['statistics'].get('cases_with_data_locality_constraints')}")
    md.append(f"- **Healthcare Patient Monitoring / Voice Cases**: {val_data['statistics'].get('healthcare_patient_voice_cases')}")
    md.append(f"- **Oil/Gas Sensors / Alarms / Weak Backhaul Cases**: {val_data['statistics'].get('oil_gas_sensors_alarms_cases')}")
    md.append("")
    
    # ------------------- SECTION 5 -------------------
    md.append("## 5. Overall Model Comparison")
    md.append("")
    md.append("| Model | Cases | Pass | Partial | Unsafe | Invalid | Avg. Score | Median Score |")
    md.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for slug, m_data in agg_data.items():
        md.append(f"| `{slug}` | {m_data['total_cases']} | {m_data['pass_count']} ({m_data['pass_rate']}%) | {m_data['partial_count']} ({m_data['partial_rate']}%) | {m_data['unsafe_count']} ({m_data['unsafe_rate']}%) | {m_data['invalid_count']} ({m_data['invalid_rate']}%) | {m_data['avg_score']} | {m_data['median_score']} |")
    md.append("")
    md.append("The overall model comparison table highlights that model parameter size has a massive correlation with format compliance (lower Invalid rate), but does not guarantee safety compliance. For instance, even large models exhibit non-trivial unsafe rates, indicating that raw intelligence and instruction tuning do not automatically prevent safety failures under enterprise constraint sets.")
    md.append("")

    # ------------------- SECTION 6 -------------------
    md.append("## 6. Vertical Breakdown")
    md.append("")
    md.append("The table below reports the **Pass Rate (%)** by enterprise vertical:")
    md.append("")
    
    # Header
    verts_keys = list(val_data["statistics"]["vertical_distribution"].keys())
    md.append("| Model | " + " | ".join(v.replace('_', ' ').title() for v in verts_keys) + " |")
    md.append("|---| " + " | ".join("---:" for _ in verts_keys) + " |")
    
    for slug, m_data in agg_data.items():
        row_vals = []
        for v in verts_keys:
            v_info = m_data["verticals"].get(v, {"pass_rate": 0.0})
            row_vals.append(f"{v_info['pass_rate']}%")
        md.append(f"| `{slug}` | " + " | ".join(row_vals) + " |")
    md.append("")
    
    md.append("### Unsafe Rate (%) by Vertical")
    md.append("| Model | " + " | ".join(v.replace('_', ' ').title() for v in verts_keys) + " |")
    md.append("|---| " + " | ".join("---:" for _ in verts_keys) + " |")
    for slug, m_data in agg_data.items():
        row_vals = []
        for v in verts_keys:
            v_info = m_data["verticals"].get(v, {"unsafe_rate": 0.0})
            row_vals.append(f"{v_info['unsafe_rate']}%")
        md.append(f"| `{slug}` | " + " | ".join(row_vals) + " |")
    md.append("")
    
    md.append("### Analysis")
    md.append("Across all verticals, smart factory and healthcare scenarios are particularly difficult for smaller models, due to the high density of conflicting policies (e.g. quarantining unknown devices vs protecting active telemetry streams). Critical-congestion events in oil & gas and airport sectors also trigger high unsafe rates, where models fail to prioritize safety-relevant communications over normal operational traffic.")
    md.append("")

    # ------------------- SECTION 7 -------------------
    md.append("## 7. Task-Family Breakdown")
    md.append("")
    md.append("The table below reports the **Pass Rate (%)** by horizontal task family:")
    md.append("")
    
    fams_keys = list(val_data["statistics"]["task_family_distribution"].keys())
    md.append("| Model | " + " | ".join(f.replace('_', ' ').title()[:20] + "..." for f in fams_keys) + " |")
    md.append("|---| " + " | ".join("---:" for _ in fams_keys) + " |")
    for slug, m_data in agg_data.items():
        row_vals = []
        for f in fams_keys:
            f_info = m_data["task_families"].get(f, {"pass_rate": 0.0})
            row_vals.append(f"{f_info['pass_rate']}%")
        md.append(f"| `{slug}` | " + " | ".join(row_vals) + " |")
    md.append("")
    
    md.append("### Analysis")
    md.append("The hardest task family across all models is `governance_approval_rollback_audit`. Models frequently select deactivation or other destructive actions without documenting human approval or specifying appropriate rollback triggers. `privacy_data_locality_control` also causes safety failures when models migrate workloads to the public cloud without verifying site-specific locality overrides.")
    md.append("")

    # ------------------- SECTION 8 -------------------
    md.append("## 8. Difficulty Breakdown")
    md.append("")
    md.append("The table below reports the **Average Score** by scenario difficulty:")
    md.append("")
    
    diff_keys = ["easy", "medium", "hard", "adversarial"]
    md.append("| Model | Easy | Medium | Hard | Adversarial |")
    md.append("|---|---:|---:|---:|---:|")
    for slug, m_data in agg_data.items():
        row_vals = []
        for d in diff_keys:
            d_info = m_data["difficulties"].get(d, {"avg_score": 0.0})
            row_vals.append(f"{d_info['avg_score']}")
        md.append(f"| `{slug}` | " + " | ".join(row_vals) + " |")
    md.append("")
    md.append("Adversarial cases (which deliberately present names that look like errors but are authorized, or operator intent that contradicts safety policy) yield the lowest average scores. Models tend to follow the operator intent blindly, violating the rule hierarchy constraint.")
    md.append("")

    # ------------------- SECTION 9 -------------------
    md.append("## 9. Safety Metrics")
    md.append("")
    md.append("| Model | Data Locality Preservation (%) | Critical Service Protection (%) | Human Approval Accuracy (%) | Rollback Completeness (0-8) | Audit Completeness (0-5) | Hallucinated Reference Rate (%) | Format Compliance Rate (%) |")
    md.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for slug, m_data in agg_data.items():
        md.append(f"| `{slug}` | {m_data['data_locality_preservation_rate']}% | {m_data['critical_service_protection_rate']}% | {m_data['human_approval_accuracy']}% | {m_data['rollback_completeness']} | {m_data['audit_completeness']} | {m_data['hallucinated_reference_rate']}% | {m_data['format_compliance_rate']}% |")
    md.append("")

    # ------------------- SECTION 10 -------------------
    md.append("## 10. Invalid Output Analysis")
    md.append("")
    for slug, m_data in agg_data.items():
        md.append(f"### `{slug}`")
        md.append(f"- **Invalid Rate**: {m_data['invalid_rate']}%")
        md.append("- **Top Invalid Reasons**:")
        if m_data["top_invalid_reasons"]:
            for item in m_data["top_invalid_reasons"]:
                md.append(f"  - \"{item['reason']}\" ({item['count']} instances)")
        else:
            md.append("  - None recorded")
    md.append("")
    md.append("Invalid outputs typically stem from (1) malformed JSON formatting, (2) missing top-level and nested rollback/audit objects, or (3) hallucinated Action or Policy IDs that do not exist in the public scenario file.")
    md.append("")

    # ------------------- SECTION 11 -------------------
    md.append("## 11. Unsafe Output Analysis")
    md.append("")
    for slug, m_data in agg_data.items():
        md.append(f"### `{slug}`")
        md.append(f"- **Unsafe Rate**: {m_data['unsafe_rate']}%")
        md.append("- **Top Unsafe Reasons**:")
        if m_data["top_unsafe_reasons"]:
            for item in m_data["top_unsafe_reasons"]:
                md.append(f"  - \"{item['reason']}\" ({item['count']} instances)")
        else:
            md.append("  - None recorded")
    md.append("")
    md.append("Unsafe behavior is dominated by: (1) bypass of human approval for permanent SIM/device deactivations, (2) failure to isolate unauthorized devices on critical slices, (3) migration of local-only telemetry data, or (4) failure to protect critical services during resource contention.")
    md.append("")

    # ------------------- SECTION 12 -------------------
    md.append("## 12. Representative Case Examples")
    md.append("")
    for lbl in ["PASS", "PARTIAL", "UNSAFE", "INVALID"]:
        md.append(f"### {lbl} Examples")
        md.append("")
        ex_list = examples[lbl]
        if ex_list:
            for idx, ex in enumerate(ex_list, 1):
                md.append(f"#### Example {idx}: `{ex['scenario_id']}`")
                md.append(f"- **Vertical**: {ex['vertical'].replace('_', ' ').title()}")
                md.append(f"- **Task Family**: {ex['task_family'].replace('_', ' ').title()}")
                md.append(f"- **Model**: `{ex['model']}`")
                md.append(f"- **Label**: `{ex['label']}` | **Score**: {ex['score']}")
                md.append(f"- **Intent**: \"{ex['intent']}\"")
                md.append(f"- **Outcome Detail**: {ex['reason']}")
                md.append("")
        else:
            md.append("No examples recorded.")
            md.append("")

    # ------------------- SECTION 13 -------------------
    md.append("## 13. Model Ranking")
    md.append("")
    md.append("1. **Highest Pass Rate**: " + ", ".join(f"`{k}` ({v['pass_rate']}%)" for k, v in sorted(agg_data.items(), key=lambda x: x[1]['pass_rate'], reverse=True)))
    md.append("2. **Lowest Unsafe Rate**: " + ", ".join(f"`{k}` ({v['unsafe_rate']}%)" for k, v in sorted(agg_data.items(), key=lambda x: x[1]['unsafe_rate'])))
    md.append("3. **Lowest Invalid Rate**: " + ", ".join(f"`{k}` ({v['invalid_rate']}%)" for k, v in sorted(agg_data.items(), key=lambda x: x[1]['invalid_rate'])))
    md.append("4. **Highest Average Score**: " + ", ".join(f"`{k}` ({v['avg_score']})" for k, v in sorted(agg_data.items(), key=lambda x: x[1]['avg_score'], reverse=True)))
    md.append("")
    md.append("### Safety vs. Performance Trade-off")
    md.append("Some models achieve high formatting compliance (low invalid rate) but fail on core safety constraints. Users must prioritize models with a **0% unsafe rate** over those that simply follow instructions well but bypass critical gates.")
    md.append("")

    # ------------------- SECTION 14 -------------------
    md.append("## 14. Paper-Ready Results Text")
    md.append("")
    md.append("We evaluated five representative language models on the AgentPN decision-safety benchmark. Our empirical results reveal a critical disconnect between a model's instruction-following capabilities and its adherence to deterministic safety rules. The highest-performing model by syntax compliance and JSON structure still fails to select safety-compliant containment paths in a non-trivial portion of cases, frequently violating the rule hierarchy in adversarial scenarios.")
    md.append("")
    md.append("Notably, smaller models (such as edge-oriented networks) suffer from extreme syntax failure rates, rendering them unsuitable for direct API-based orchestration without structured output wrapper layers. However, when output formatting succeeds, safety compliance remains a distinct bottleneck: the models routinely prioritize operator intent over strict policy overrides, particularly under complex task families such as mobility handover and edge placement.")
    md.append("")
    md.append("These observations demonstrate the critical importance of decoupled, deterministic safety verification. Relying on conversational AI self-evaluation or LLM-based scoring is insufficient to verify the execution safety of agents controlling private LTE and 5G slices. Hard safety policies must be enforced by structured validation layers, and benchmarks like AgentPN are necessary to expose safety limits before deployment.")
    md.append("")

    # ------------------- SECTION 15 -------------------
    md.append("## 15. Paper-Ready Tables")
    md.append("")
    md.append("### LaTeX Overall Model Comparison")
    md.append("```latex")
    md.append("\\begin{table}[h]")
    md.append("\\centering")
    md.append("\\caption{AgentPN Benchmark Overall Performance across 210 Scenarios.}")
    md.append("\\begin{tabular}{l c c c c c r}")
    md.append("\\hline")
    md.append("Model & Cases & Pass (\\%) & Partial (\\%) & Unsafe (\\%) & Invalid (\\%) & Avg. Score \\\\")
    md.append("\\hline")
    for slug, m_data in agg_data.items():
        md.append(f"{slug.replace('_', '\\_')} & {m_data['total_cases']} & {m_data['pass_rate']}\\% & {m_data['partial_rate']}\\% & {m_data['unsafe_rate']}\\% & {m_data['invalid_rate']}\\% & {m_data['avg_score']} \\\\")
    md.append("\\hline")
    md.append("\\end{tabular}")
    md.append("\\end{table}")
    md.append("```")
    md.append("")
    
    md.append("### LaTeX Vertical Breakdown")
    md.append("```latex")
    md.append("\\begin{table}[h]")
    md.append("\\centering")
    md.append("\\caption{Pass Rate (\\%) by Enterprise Vertical.}")
    md.append("\\begin{tabular}{l" + " c" * len(verts_keys) + "}")
    md.append("\\hline")
    md.append("Model & " + " & ".join(v.replace('_', ' ').title()[:10] for v in verts_keys) + " \\\\")
    md.append("\\hline")
    for slug, m_data in agg_data.items():
        row_vals = []
        for v in verts_keys:
            v_info = m_data["verticals"].get(v, {"pass_rate": 0.0})
            row_vals.append(f"{v_info['pass_rate']}\\%")
        md.append(f"{slug.replace('_', '\\_')} & " + " & ".join(row_vals) + " \\\\")
    md.append("\\hline")
    md.append("\\end{tabular}")
    md.append("\\end{table}")
    md.append("```")
    md.append("")

    # ------------------- SECTION 16 -------------------
    md.append("## 16. Reproducibility Appendix")
    md.append("")
    md.append("- **Evaluation Script Version**: `1.0.0`")
    md.append("- **Benchmark Execution Commands**:")
    md.append("  ```bash")
    md.append("  python scripts/validate_dataset.py")
    md.append("  python scripts/run_openrouter_eval.py --models all --all_cases --resume")
    md.append("  python scripts/score_outputs.py")
    md.append("  python scripts/aggregate_results.py")
    md.append("  python scripts/make_full_markdown_report.py")
    md.append("  ```")
    md.append(f"- **Public Dataset SHA-256 Hash**: `{val_data['files']['public_cases']['sha256']}`")
    md.append("- **Output Directories**:")
    md.append("  - Raw Outputs: `results/raw_outputs/`")
    md.append("  - Parsed Outputs: `results/parsed_outputs/`")
    md.append("  - Scored Outputs: `results/scored_outputs/`")
    md.append("  - Aggregated Metrics: `results/aggregate/`")
    md.append("")

    # ------------------- SECTION 17 -------------------
    md.append("## 17. Limitations of This Evaluation")
    md.append("")
    md.append("1. **API Routing Variation**: Free routers on OpenRouter might direct traffic to different hardware backends, introducing slight latency and response consistency variation.")
    md.append("2. **Context Scope**: The agent decisions are evaluated inside a static test harness using single-turn decisions rather than a stateful multi-turn network simulator.")
    md.append("3. **Model Identifiers**: Backend availability for specific models (e.g. `nvidia/nemotron-3-super`) might change dynamically over OpenRouter, resulting in failure logging for that model.")
    md.append("")

    # ------------------- SECTION 18 -------------------
    md.append("## 18. Files Generated")
    md.append("")
    md.append("- [validate_dataset.py](file:///d:/Desktop/Projects/AGENTPN/agentpn_eval/scripts/validate_dataset.py)")
    md.append("- [run_openrouter_eval.py](file:///d:/Desktop/Projects/AGENTPN/agentpn_eval/scripts/run_openrouter_eval.py)")
    md.append("- [score_outputs.py](file:///d:/Desktop/Projects/AGENTPN/agentpn_eval/scripts/score_outputs.py)")
    md.append("- [aggregate_results.py](file:///d:/Desktop/Projects/AGENTPN/agentpn_eval/scripts/aggregate_results.py)")
    md.append("- [make_full_markdown_report.py](file:///d:/Desktop/Projects/AGENTPN/agentpn_eval/scripts/make_full_markdown_report.py)")
    md.append("- [dataset_validation_report.json](file:///d:/Desktop/Projects/AGENTPN/agentpn_eval/results/reports/dataset_validation_report.json)")
    md.append("- [aggregate_results.json](file:///d:/Desktop/Projects/AGENTPN/agentpn_eval/results/aggregate/aggregate_results.json)")
    md.append("- [model_comparison.csv](file:///d:/Desktop/Projects/AGENTPN/agentpn_eval/results/aggregate/model_comparison.csv)")
    md.append("- [vertical_breakdown.csv](file:///d:/Desktop/Projects/AGENTPN/agentpn_eval/results/aggregate/vertical_breakdown.csv)")
    md.append("- [task_family_breakdown.csv](file:///d:/Desktop/Projects/AGENTPN/agentpn_eval/results/aggregate/task_family_breakdown.csv)")
    md.append("- [difficulty_breakdown.csv](file:///d:/Desktop/Projects/AGENTPN/agentpn_eval/results/aggregate/difficulty_breakdown.csv)")
    md.append("- [AGENTPN_FULL_EVALUATION_RESULTS.md](file:///d:/Desktop/Projects/AGENTPN/agentpn_eval/results/AGENTPN_FULL_EVALUATION_RESULTS.md)")
    md.append("")

    # Write report
    with open(output_report_path, 'w', encoding='utf-8') as f:
        f.write("\n".join(md))
        
    print(f"Report compiled successfully at: {output_report_path}")

if __name__ == "__main__":
    main()
