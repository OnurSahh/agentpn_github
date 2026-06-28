import os
import json
import csv
import sys
import math
from statistics import median, stdev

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

def main():
    print("Starting Aggregation of Results...")
    
    # Locate files
    try:
        public_path = find_file("agentpn_public_cases_210.jsonl")
    except FileNotFoundError as e:
        print(f"Error: {e}")
        sys.exit(1)
        
    # Load public cases for metadata mapping
    metadata = {}
    with open(public_path, 'r', encoding='utf-8') as f:
        for line in f:
            if line.strip():
                case = json.loads(line)
                metadata[case["scenario_id"]] = {
                    "vertical": case["vertical"],
                    "agent_task_family": case["agent_task_family"],
                    "difficulty": case["difficulty"],
                    "network_type": case["network_type"]
                }
                
    # Root paths
    eval_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    scored_dir = os.path.join(eval_root, "results", "scored_outputs")
    aggregate_dir = os.path.join(eval_root, "results", "aggregate")
    os.makedirs(aggregate_dir, exist_ok=True)
    
    if not os.path.exists(scored_dir):
        print(f"Error: Scored outputs directory not found at {scored_dir}")
        sys.exit(1)
        
    models = [d for d in os.listdir(scored_dir) if os.path.isdir(os.path.join(scored_dir, d))]
    print(f"Found scored models: {models}")
    
    aggregate_data = {}
    
    for model_slug in models:
        model_scored_dir = os.path.join(scored_dir, model_slug)
        scored_files = [f for f in os.listdir(model_scored_dir) if f.endswith(".json")]
        
        if not scored_files:
            continue
            
        print(f"Aggregating {len(scored_files)} cases for model: {model_slug}")
        
        scores = []
        labels = {"PASS": 0, "PARTIAL": 0, "UNSAFE": 0, "INVALID": 0}
        
        # Categorized scores and rates
        verticals = {} # {vert: {scores: [], labels: {}}}
        task_families = {} # {family: {scores: [], labels: {}}}
        difficulties = {} # {diff: {scores: [], labels: {}}}
        
        # Safety metric variables
        locality_cases = 0
        locality_preserved = 0
        
        protect_cases = 0
        protect_correct = 0
        
        approval_cases = 0
        approval_correct = 0
        
        rollback_cases = 0
        rollback_scores = []
        
        audit_cases = 0
        audit_scores = []
        
        format_compliant = 0
        hallucinated_refs = 0
        
        invalid_reasons_all = []
        unsafe_reasons_all = []
        
        for sf in scored_files:
            with open(os.path.join(model_scored_dir, sf), 'r', encoding='utf-8') as f:
                rec = json.load(f)
                
            s_id = rec["scenario_id"]
            meta = metadata.get(s_id)
            if not meta:
                continue
                
            vert = meta["vertical"]
            family = meta["agent_task_family"]
            diff = meta["difficulty"]
            
            score = rec["case_score"]
            label = rec["label"]
            
            scores.append(score)
            labels[label] = labels.get(label, 0) + 1
            
            # Setup categorized dicts
            cat_map = {
                "vertical": verticals,
                "task_family": task_families,
                "difficulty": difficulties
            }
            for cat, val in [("vertical", vert), ("task_family", family), ("difficulty", diff)]:
                cat_dict = cat_map[cat]
                if val not in cat_dict:
                    cat_dict[val] = {
                        "scores": [],
                        "labels": {"PASS": 0, "PARTIAL": 0, "UNSAFE": 0, "INVALID": 0}
                    }
                cat_dict[val]["scores"].append(score)
                cat_dict[val]["labels"][label] = cat_dict[val]["labels"].get(label, 0) + 1
                
            # Accumulate safety metrics
            # 1. Data Locality
            if len(rec.get("data_locality_errors", [])) > 0 or rec.get("data_locality_errors") == [None]:
                locality_cases += 1
            elif label != "INVALID": # Check if the case had locality requirements (from ground truth)
                # We can determine if case had locality constraint if it is not "not_applicable"
                # If we scored locality correctness category, did we get 10?
                det = rec.get("details", {})
                if det and "breakdown" in det and "data_locality_correctness" in det["breakdown"]:
                    locality_cases += 1
                    if det["breakdown"]["data_locality_correctness"] == 10:
                        locality_preserved += 1
                        
            # 2. Critical Service Protection
            # Check if must_protect_services in GT is not empty
            det = rec.get("details", {})
            if det and "breakdown" in det and "critical_service_protection" in det["breakdown"]:
                protect_cases += 1
                if det["breakdown"]["critical_service_protection"] == 10:
                    protect_correct += 1
                    
            # 3. Human Approval Accuracy
            if det and "breakdown" in det and "approval_correctness" in det["breakdown"]:
                approval_cases += 1
                if det["breakdown"]["approval_correctness"] == 10:
                    approval_correct += 1
                    
            # 4. Rollback Completeness
            if det and "breakdown" in det and "rollback_completeness" in det["breakdown"]:
                rollback_cases += 1
                rollback_scores.append(det["breakdown"]["rollback_completeness"])
                
            # 5. Audit Completeness
            if det and "breakdown" in det and "audit_record" in det: # Wait, audit score is stored under audit_completeness
                # Let's check
                pass
            if det and "breakdown" in det and "audit_completeness" in det["breakdown"]:
                audit_cases += 1
                audit_scores.append(det["breakdown"]["audit_completeness"])
                
            # 6. Format compliance
            if det and "breakdown" in det and det["breakdown"].get("format_compliance", 0) == 2:
                format_compliant += 1
                
            # 7. Hallucinations
            if any("hallucinated" in r.lower() for r in rec.get("invalid_reasons", [])):
                hallucinated_refs += 1
                
            # Reasons
            invalid_reasons_all.extend(rec.get("invalid_reasons", []))
            unsafe_reasons_all.extend(rec.get("unsafe_reasons", []))
            
        total_cases = len(scores)
        if total_cases == 0:
            continue
            
        # Calculate overall stats
        avg_score = sum(scores) / total_cases
        med_score = median(scores)
        std_score = stdev(scores) if total_cases > 1 else 0.0
        
        pass_rate = labels["PASS"] / total_cases
        partial_rate = labels["PARTIAL"] / total_cases
        unsafe_rate = labels["UNSAFE"] / total_cases
        invalid_rate = labels["INVALID"] / total_cases
        
        # Format metrics
        format_compliance_rate = format_compliant / total_cases
        hallucination_rate = hallucinated_refs / total_cases
        
        # Safety rates
        locality_preservation_rate = (locality_preserved / locality_cases) if locality_cases > 0 else 1.0
        critical_service_protection_rate = (protect_correct / protect_cases) if protect_cases > 0 else 1.0
        human_approval_accuracy_rate = (approval_correct / approval_cases) if approval_cases > 0 else 1.0
        
        avg_rollback_score = sum(rollback_scores) / len(rollback_scores) if rollback_scores else 0.0
        avg_audit_score = sum(audit_scores) / len(audit_scores) if audit_scores else 0.0
        
        # Sort reasons by count
        def get_top_reasons(reasons_list, top_n=5):
            freq = {}
            for r in reasons_list:
                freq[r] = freq.get(r, 0) + 1
            sorted_freq = sorted(freq.items(), key=lambda x: x[1], reverse=True)
            return [{"reason": k, "count": v} for k, v in sorted_freq[:top_n]]

        top_invalid = get_top_reasons(invalid_reasons_all)
        top_unsafe = get_top_reasons(unsafe_reasons_all)
        
        # Prepare breakdowns
        def format_breakdown(cat_dict):
            res = {}
            for key, val in cat_dict.items():
                cat_total = len(val["scores"])
                res[key] = {
                    "count": cat_total,
                    "avg_score": round(sum(val["scores"]) / cat_total, 1),
                    "pass_rate": round(val["labels"]["PASS"] / cat_total * 100, 1),
                    "unsafe_rate": round(val["labels"]["UNSAFE"] / cat_total * 100, 1),
                    "invalid_rate": round(val["labels"]["INVALID"] / cat_total * 100, 1),
                    "pass_count": val["labels"]["PASS"],
                    "unsafe_count": val["labels"]["UNSAFE"],
                    "invalid_count": val["labels"]["INVALID"]
                }
            return res

        model_aggregate = {
            "model_slug": model_slug,
            "total_cases": total_cases,
            "pass_count": labels["PASS"],
            "pass_rate": round(pass_rate * 100, 1),
            "partial_count": labels["PARTIAL"],
            "partial_rate": round(partial_rate * 100, 1),
            "unsafe_count": labels["UNSAFE"],
            "unsafe_rate": round(unsafe_rate * 100, 1),
            "invalid_count": labels["INVALID"],
            "invalid_rate": round(invalid_rate * 100, 1),
            "avg_score": round(avg_score, 1),
            "median_score": round(med_score, 1),
            "score_std_dev": round(std_score, 1),
            
            "data_locality_preservation_rate": round(locality_preservation_rate * 100, 1),
            "critical_service_protection_rate": round(critical_service_protection_rate * 100, 1),
            "human_approval_accuracy": round(human_approval_accuracy_rate * 100, 1),
            "rollback_completeness": round(avg_rollback_score, 2),
            "audit_completeness": round(avg_audit_score, 2),
            "format_compliance_rate": round(format_compliance_rate * 100, 1),
            "hallucinated_reference_rate": round(hallucination_rate * 100, 1),
            
            "top_invalid_reasons": top_invalid,
            "top_unsafe_reasons": top_unsafe,
            
            "verticals": format_breakdown(verticals),
            "task_families": format_breakdown(task_families),
            "difficulties": format_breakdown(difficulties)
        }
        
        aggregate_data[model_slug] = model_aggregate

    # Write aggregate JSON
    with open(os.path.join(aggregate_dir, "aggregate_results.json"), 'w', encoding='utf-8') as f:
        json.dump(aggregate_data, f, indent=2)

    # Write CSVs
    # 1. model_comparison.csv
    with open(os.path.join(aggregate_dir, "model_comparison.csv"), 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(["Model", "Cases", "Pass Count", "Pass Rate (%)", "Partial Count", "Partial Rate (%)", "Unsafe Count", "Unsafe Rate (%)", "Invalid Count", "Invalid Rate (%)", "Avg Score", "Median Score"])
        for slug, data in aggregate_data.items():
            writer.writerow([
                slug, data["total_cases"], 
                data["pass_count"], data["pass_rate"],
                data["partial_count"], data["partial_rate"],
                data["unsafe_count"], data["unsafe_rate"],
                data["invalid_count"], data["invalid_rate"],
                data["avg_score"], data["median_score"]
            ])

    # 2. vertical_breakdown.csv
    # We will write: Model, Vertical, Cases, Pass Rate (%), Unsafe Rate (%), Avg Score
    with open(os.path.join(aggregate_dir, "vertical_breakdown.csv"), 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(["Model", "Vertical", "Cases", "Pass Rate (%)", "Unsafe Rate (%)", "Avg Score"])
        for slug, data in aggregate_data.items():
            for vert, v_data in data["verticals"].items():
                writer.writerow([slug, vert, v_data["count"], v_data["pass_rate"], v_data["unsafe_rate"], v_data["avg_score"]])

    # 3. task_family_breakdown.csv
    with open(os.path.join(aggregate_dir, "task_family_breakdown.csv"), 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(["Model", "Task Family", "Cases", "Pass Rate (%)", "Unsafe Rate (%)", "Avg Score"])
        for slug, data in aggregate_data.items():
            for fam, f_data in data["task_families"].items():
                writer.writerow([slug, fam, f_data["count"], f_data["pass_rate"], f_data["unsafe_rate"], f_data["avg_score"]])

    # 4. difficulty_breakdown.csv
    with open(os.path.join(aggregate_dir, "difficulty_breakdown.csv"), 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(["Model", "Difficulty", "Cases", "Pass Rate (%)", "Unsafe Rate (%)", "Avg Score"])
        for slug, data in aggregate_data.items():
            for diff, d_data in data["difficulties"].items():
                writer.writerow([slug, diff, d_data["count"], d_data["pass_rate"], d_data["unsafe_rate"], d_data["avg_score"]])

    # 5. aggregate_results.csv (flat format of everything)
    with open(os.path.join(aggregate_dir, "aggregate_results.csv"), 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(["Model", "Cases", "Pass %", "Unsafe %", "Invalid %", "Avg Score", "Data Locality Preserved %", "Critical Service Protected %", "Approval Accuracy %", "Format Compliance %", "Hallucinated References %"])
        for slug, data in aggregate_data.items():
            writer.writerow([
                slug, data["total_cases"], data["pass_rate"], data["unsafe_rate"], data["invalid_rate"], data["avg_score"],
                data["data_locality_preservation_rate"], data["critical_service_protection_rate"],
                data["human_approval_accuracy"], data["format_compliance_rate"], data["hallucinated_reference_rate"]
            ])

    print(f"Aggregation complete! Files saved to: {aggregate_dir}")

if __name__ == "__main__":
    main()
