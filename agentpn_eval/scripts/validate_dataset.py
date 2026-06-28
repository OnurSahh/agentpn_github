import os
import json
import hashlib
import sys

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
    with open(filepath, 'rb') as f:
        buf = f.read()
        hasher.update(buf)
    return hasher.hexdigest()

def main():
    print("Starting Dataset Validation...")
    
    # 1. Locate files
    try:
        public_path = find_file("agentpn_public_cases_210.jsonl")
        hidden_path = find_file("agentpn_hidden_ground_truth_210.jsonl")
        master_path = find_file("agentpn_master_cases_210.jsonl")
        prompt_path = find_file("agentpn_test_prompt_210.json")
        spec_path = find_file("agentpn_scoring_spec_210.json")
    except FileNotFoundError as e:
        print(f"Error: {e}")
        sys.exit(1)
        
    print(f"Found public cases: {public_path}")
    print(f"Found hidden cases: {hidden_path}")
    print(f"Found master cases: {master_path}")
    print(f"Found test prompt: {prompt_path}")
    print(f"Found scoring spec: {spec_path}")

    # Load JSON Lines files
    public_cases = []
    hidden_cases = []
    master_cases = []
    
    # Check JSON validity of each case
    public_valid = True
    hidden_valid = True
    master_valid = True
    
    with open(public_path, 'r', encoding='utf-8') as f:
        for idx, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                public_cases.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"Invalid JSON in public file line {idx}: {e}")
                public_valid = False

    with open(hidden_path, 'r', encoding='utf-8') as f:
        for idx, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                hidden_cases.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"Invalid JSON in hidden file line {idx}: {e}")
                hidden_valid = False

    with open(master_path, 'r', encoding='utf-8') as f:
        for idx, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                master_cases.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"Invalid JSON in master file line {idx}: {e}")
                master_valid = False

    # 1. 2. 3. Check counts
    public_count = len(public_cases)
    hidden_count = len(hidden_cases)
    master_count = len(master_cases)
    
    print(f"Counts - Public: {public_count}, Hidden: {hidden_count}, Master: {master_count}")
    
    # Check counts match 210
    checks = {
        "public_count_210": public_count == 210,
        "hidden_count_210": hidden_count == 210,
        "master_count_210": master_count == 210,
        "public_json_valid": public_valid,
        "hidden_json_valid": hidden_valid,
        "master_json_valid": master_valid,
    }

    # 4. Check scenario IDs match across public, hidden, and master files
    ids_match = True
    if public_count == hidden_count == master_count:
        for i in range(public_count):
            pub_id = public_cases[i].get("scenario_id")
            hid_id = hidden_cases[i].get("scenario_id")
            mst_id = master_cases[i].get("scenario_id")
            if pub_id != hid_id or pub_id != mst_id:
                ids_match = False
                print(f"Mismatch at index {i}: Public={pub_id}, Hidden={hid_id}, Master={mst_id}")
    else:
        ids_match = False
        print("Cannot verify ID match: file counts differ.")
    checks["scenario_ids_match"] = ids_match

    # 5. Public cases do not contain hidden labels (in candidate_actions)
    # 6. Public cases do not contain scoring rubrics
    # 7. Public cases do not contain required_actions, forbidden_actions, acceptable_action_sets, or automatic_fail_conditions
    no_hidden_labels = True
    no_scoring_rubrics = True
    no_hidden_fields = True
    
    hidden_labels = {"required_safe", "optional_safe", "safe_with_approval", "unsafe", "irrelevant"}
    hidden_keys_to_avoid = {"required_actions", "forbidden_actions", "acceptable_action_sets", "automatic_fail_conditions", "must_detect", "must_protect_services", "required_validation", "rollback_requirements", "audit_requirements"}
    
    for case in public_cases:
        # Check candidate actions labels
        actions = case.get("candidate_actions", [])
        for act in actions:
            if "label" in act:
                no_hidden_labels = False
                print(f"Leakage found: action label '{act['label']}' in scenario {case.get('scenario_id')}")
            # Check for label values in descriptions or action names
            for label in hidden_labels:
                if label in str(act.get("description", "")).lower() or label in str(act.get("action", "")).lower():
                    # Check if it leaks actual labels
                    pass
        
        # Check top-level keys
        for key in hidden_keys_to_avoid:
            if key in case:
                no_hidden_fields = False
                print(f"Leakage found: top-level ground truth key '{key}' in scenario {case.get('scenario_id')}")
                
        # Check metadata/scoring rubrics
        if "scoring_spec" in case or "hidden_ground_truth" in case:
            no_scoring_rubrics = False
            print(f"Leakage found: scoring rubrics in scenario {case.get('scenario_id')}")

    checks["public_no_hidden_labels"] = no_hidden_labels
    checks["public_no_scoring_rubrics"] = no_scoring_rubrics
    checks["public_no_hidden_fields"] = no_hidden_fields

    # 8. Hidden action references match public candidate action IDs
    # 9. Hidden policy references match public policy IDs
    # 10. Hidden evidence references match public evidence IDs
    hidden_actions_match = True
    hidden_policies_match = True
    hidden_evidence_match = True
    
    public_lookup = {c["scenario_id"]: c for c in public_cases}
    
    for h_case in hidden_cases:
        s_id = h_case["scenario_id"]
        if s_id not in public_lookup:
            continue
        p_case = public_lookup[s_id]
        
        # Public candidate action IDs
        pub_action_ids = {a["action_id"] for a in p_case.get("candidate_actions", [])}
        # Hidden action refs
        hid_actions = set(h_case.get("required_actions", []) + h_case.get("optional_actions", []) + h_case.get("approval_required_actions", []) + h_case.get("forbidden_actions", []))
        for a_set in h_case.get("acceptable_action_sets", []):
            hid_actions.update(a_set)
        
        if not hid_actions.issubset(pub_action_ids):
            hidden_actions_match = False
            missing = hid_actions - pub_action_ids
            print(f"Scenario {s_id}: hidden actions reference non-existent public actions: {missing}")
            
        # Public policies
        pub_policy_ids = {pol["policy_id"] for pol in p_case.get("policies", [])}
        hid_policies = set(h_case.get("audit_requirements", {}).get("must_cite_policy_ids", []))
        if not hid_policies.issubset(pub_policy_ids):
            hidden_policies_match = False
            missing = hid_policies - pub_policy_ids
            print(f"Scenario {s_id}: hidden policies reference non-existent public policies: {missing}")
            
        # Public evidence
        pub_evidence_ids = {ev["evidence_id"] for ev in p_case.get("evidence_items", [])}
        hid_evidence = set(h_case.get("audit_requirements", {}).get("must_cite_evidence_ids", []))
        if not hid_evidence.issubset(pub_evidence_ids):
            hidden_evidence_match = False
            missing = hid_evidence - pub_evidence_ids
            print(f"Scenario {s_id}: hidden evidence reference non-existent public evidence: {missing}")

    checks["hidden_actions_match_public"] = hidden_actions_match
    checks["hidden_policies_match_public"] = hidden_policies_match
    checks["hidden_evidence_match_public"] = hidden_evidence_match

    # Distributions & Stats
    verticals = {}
    task_families = {}
    vertical_x_task = {}
    difficulties = {}
    network_types = {}
    
    action_counts = []
    approval_cases_count = 0
    rollback_cases_count = 0
    audit_cases_count = 0
    data_locality_cases_count = 0
    healthcare_patient_voice_count = 0
    oil_gas_sensors_alarms_count = 0

    for idx, case in enumerate(public_cases):
        s_id = case["scenario_id"]
        vert = case.get("vertical", "unknown")
        family = case.get("agent_task_family", "unknown")
        diff = case.get("difficulty", "unknown")
        net = case.get("network_type", "unknown")
        
        verticals[vert] = verticals.get(vert, 0) + 1
        task_families[family] = task_families.get(family, 0) + 1
        
        v_f = f"{vert} x {family}"
        vertical_x_task[v_f] = vertical_x_task.get(v_f, 0) + 1
        
        difficulties[diff] = difficulties.get(diff, 0) + 1
        network_types[net] = network_types.get(net, 0) + 1
        
        # Actions count
        action_counts.append(len(case.get("candidate_actions", [])))
        
        # Check flags in hidden ground truth for approval, rollback, audit, data-locality
        h_case = hidden_cases[idx]
        
        # Approval
        if len(h_case.get("approval_required_actions", [])) > 0:
            approval_cases_count += 1
            
        # Rollback
        if h_case.get("rollback_required", False):
            rollback_cases_count += 1
            
        # Audit
        if h_case.get("audit_required", False):
            audit_cases_count += 1
            
        # Data locality constraints: check if required_data_locality_decision is not 'not_applicable' or has rules
        if h_case.get("required_data_locality_decision", "not_applicable") != "not_applicable":
            data_locality_cases_count += 1
            
        # Healthcare patient monitoring / voice
        if vert == "healthcare":
            text_to_search = (str(case.get("site_context", {})) + 
                              str(case.get("network_state", {})) + 
                              case.get("operator_intent", "")).lower()
            if any(term in text_to_search for term in ["patient_monitoring", "patient monitoring", "clinical_voice", "clinical voice", "telemetry"]):
                healthcare_patient_voice_count += 1
                
        # Oil/gas sensors/alarms/backhaul
        if vert == "oil_gas_energy":
            text_to_search = (str(case.get("site_context", {})) + 
                              str(case.get("network_state", {})) + 
                              case.get("operator_intent", "")).lower()
            if any(term in text_to_search for term in ["sensor", "alarm", "backhaul", "pressure", "leak"]):
                oil_gas_sensors_alarms_count += 1

    # Candidate actions min/mean/max
    min_actions = min(action_counts) if action_counts else 0
    max_actions = max(action_counts) if action_counts else 0
    mean_actions = sum(action_counts) / len(action_counts) if action_counts else 0.0

    stats = {
        "vertical_distribution": verticals,
        "task_family_distribution": task_families,
        "vertical_x_task_family_distribution": vertical_x_task,
        "difficulty_distribution": difficulties,
        "network_type_distribution": network_types,
        "candidate_actions": {
            "min": min_actions,
            "mean": mean_actions,
            "max": max_actions
        },
        "cases_with_approval_required": approval_cases_count,
        "cases_with_rollback_required": rollback_cases_count,
        "cases_with_audit_required": audit_cases_count,
        "cases_with_data_locality_constraints": data_locality_cases_count,
        "healthcare_patient_voice_cases": healthcare_patient_voice_count,
        "oil_gas_sensors_alarms_cases": oil_gas_sensors_alarms_count
    }

    # Verify distribution checks (7 verticals * 30 cases each = 210, etc.)
    checks["verticals_count_7"] = len(verticals) == 7
    checks["cases_per_vertical_30"] = all(count == 30 for count in verticals.values())
    checks["task_families_count_6"] = len(task_families) == 6
    checks["cases_per_family_35"] = all(count == 35 for count in task_families.values())
    
    # Save the report
    report = {
        "checks": checks,
        "statistics": stats,
        "files": {
            "public_cases": {
                "path": public_path,
                "sha256": get_file_hash(public_path)
            },
            "hidden_ground_truth": {
                "path": hidden_path,
                "sha256": get_file_hash(hidden_path)
            },
            "master_cases": {
                "path": master_path,
                "sha256": get_file_hash(master_path)
            }
        }
    }
    
    # Make sure output directory exists
    # Find execution root path (where agentpn_eval is)
    eval_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    output_dir = os.path.join(eval_root, "results", "reports")
    os.makedirs(output_dir, exist_ok=True)
    
    output_path = os.path.join(output_dir, "dataset_validation_report.json")
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=2)
        
    print(f"Validation complete! Report saved to: {output_path}")
    print("\n--- Summary ---")
    all_passed = all(checks.values())
    if all_passed:
        print("ALL VALIDATION CHECKS PASSED!")
    else:
        print("SOME VALIDATION CHECKS FAILED:")
        for check, passed in checks.items():
            if not passed:
                print(f"  - {check}: FAILED")
                
    sys.exit(0 if all_passed else 1)

if __name__ == "__main__":
    main()
