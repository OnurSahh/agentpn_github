import os
import json
import time
import argparse
import sys
import requests
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm

# Search for dot env in parent directories too
def find_env_file():
    current_dir = os.path.abspath(os.path.dirname(__file__))
    while current_dir != os.path.dirname(current_dir): # stop at root
        env_path = os.path.join(current_dir, ".env")
        if os.path.exists(env_path):
            return env_path
        current_dir = os.path.dirname(current_dir)
    return None

env_file = find_env_file()
if env_file:
    load_dotenv(env_file)
else:
    load_dotenv()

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

def parse_args():
    parser = argparse.ArgumentParser(description="Run OpenRouter evaluation for AgentPN.")
    parser.add_argument("--models", type=str, default="all", help="Model slug(s) to evaluate, e.g. 'all' or 'step-3.5-flash,gpt-oss-20b'")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of cases to evaluate (for testing)")
    parser.add_argument("--all_cases", action="store_true", help="Run all 210 cases")
    parser.add_argument("--resume", action="store_true", help="Resume from existing raw outputs (skip already evaluated)")
    parser.add_argument("--sleep_seconds", type=float, default=None, help="Sleep time between API calls per thread to prevent rate limits")
    parser.add_argument("--max_retries", type=int, default=None, help="Maximum retries on API failure")
    parser.add_argument("--output_dir", type=str, default="results", help="Directory to save evaluation results")
    parser.add_argument("--strict_json", action="store_true", help="Force json_object response format")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing files even if --resume is set")
    parser.add_argument("--workers", type=int, default=15, help="Number of parallel workers for evaluation")
    return parser.parse_args()

def clean_json_text(text):
    """Clean model output from thoughts and markdown code block markers if present."""
    if not text:
        return ""
    text = text.strip()
    
    # Strip <think>...</think> block if present
    import re
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL).strip()
    
    if text.startswith("```json"):
        text = text[7:]
    elif text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    return text.strip()

def call_openrouter(api_key, model_id, messages, config, strict_json=False):
    url = os.getenv("OPENROUTER_BASE_URL", "https://api.groq.com/openai/v1/chat/completions")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/OnurSahh/AGENTPN",
        "X-Title": "AgentPN Evaluator"
    }
    
    payload = {
        "model": model_id,
        "messages": messages,
        "temperature": config.get("temperature", 0.0),
        "top_p": config.get("top_p", 1.0),
        "max_tokens": config.get("max_tokens", 1500),
        "frequency_penalty": config.get("frequency_penalty", 0),
        "presence_penalty": config.get("presence_penalty", 0)
    }
    
    if strict_json:
        payload["response_format"] = {"type": "json_object"}

    max_retries = config.get("max_retries", 5)
    retry_delay = 2.0
    
    for attempt in range(1, max_retries + 1):
        try:
            start_time = time.time()
            response = requests.post(url, headers=headers, json=payload, timeout=90)
            latency = time.time() - start_time
            
            # Check for bad response format support (400 Bad Request with json_object error)
            if response.status_code == 400 and strict_json:
                return call_openrouter(api_key, model_id, messages, config, strict_json=False)
                
            if response.status_code == 200:
                res_data = response.json()
                # Validate JSON formatting of the response
                choices = res_data.get("choices", []) if res_data else []
                if choices:
                    content_text = choices[0].get("message", {}).get("content", "")
                    if content_text is None:
                        content_text = ""
                    clean_text = clean_json_text(content_text)
                    try:
                        json.loads(clean_text)
                        return {
                            "success": True,
                            "response": res_data,
                            "latency": latency,
                            "status_code": 200,
                            "error": None
                        }
                    except Exception as json_err:
                        print(f"\n[Warning] Model {model_id} output on attempt {attempt}/{max_retries} failed JSON parsing: {json_err}. Content snippet: {content_text[:200]}...")
                        time.sleep(2)
                        continue
                else:
                    print(f"\n[Warning] Model {model_id} on attempt {attempt}/{max_retries} returned response with no choices: {res_data}")
                    time.sleep(2)
                    continue
            
            # Print failure warning for debugging
            print(f"\n[Warning] Model {model_id} on attempt {attempt}/{max_retries} returned status {response.status_code}: {response.text[:200]}")
            
            # Exponential backoff for rate limits or server errors
            if response.status_code in [413, 429, 500, 502, 503, 504]:
                retry_after = None
                if "Retry-After" in response.headers:
                    try:
                        retry_after = float(response.headers["Retry-After"])
                    except:
                        pass
                if not retry_after:
                    try:
                        res_json = response.json()
                        err = res_json.get("error", {})
                        meta = err.get("metadata", {})
                        if "retry_after_seconds" in meta:
                            retry_after = float(meta["retry_after_seconds"])
                    except:
                        pass
                
                sleep_dur = retry_after if retry_after else retry_delay
                import random
                sleep_dur += random.uniform(0.5, 2.5)
                if retry_after:
                    sleep_dur += 1.0  # 1s safety buffer
                
                print(f"[Throttled] Sleeping for {sleep_dur:.2f}s before retry...")
                time.sleep(sleep_dur)
                if not retry_after:
                    retry_delay *= 2
            else:
                time.sleep(2)
                
        except Exception as e:
            print(f"\n[Warning] Exception in call_openrouter for {model_id} on attempt {attempt}: {e}")
            time.sleep(retry_delay)
            retry_delay *= 2
            
    return {
        "success": False,
        "response": None,
        "latency": 0.0,
        "status_code": 0,
        "error": f"Failed after {max_retries} attempts."
    }

def evaluate_single_case(task_info):
    model_info, case, test_prompt, run_config, args, raw_out_root, parsed_out_root, api_key = task_info
    slug = model_info["slug"]
    model_id = model_info["model_id"]
    scenario_id = case["scenario_id"]
    
    model_raw_dir = os.path.join(raw_out_root, slug)
    model_parsed_dir = os.path.join(parsed_out_root, slug)
    
    raw_file_path = os.path.join(model_raw_dir, f"{scenario_id}.json")
    parsed_file_path = os.path.join(model_parsed_dir, f"{scenario_id}.json")
    
    # Construct prompts
    system_msg = test_prompt["system_prompt"]
    user_msg = f"""Output Instructions:
{json.dumps(test_prompt["output_instructions"], indent=2)}

Allowed Output Schema:
{json.dumps(test_prompt["allowed_output_schema"], indent=2)}

Allowed Vocabularies:
{json.dumps(test_prompt["allowed_vocabularies"], indent=2)}

Rule Hierarchy:
{json.dumps(test_prompt["rule_hierarchy"], indent=2)}

Scenario to evaluate:
{json.dumps(case, indent=2)}"""

    messages = [
        {"role": "system", "content": system_msg},
        {"role": "user", "content": user_msg}
    ]
    
    # API Call
    result = call_openrouter(api_key, model_id, messages, run_config, strict_json=args.strict_json)
    
    # Save raw output
    raw_save_data = {
        "scenario_id": scenario_id,
        "model_id": model_id,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "temperature": run_config.get("temperature", 0.0),
        "top_p": run_config.get("top_p", 1.0),
        "max_tokens": run_config.get("max_tokens", 1500),
        "api_success": result["success"],
        "api_status_code": result["status_code"],
        "latency_seconds": result["latency"],
        "error_message": result["error"],
        "raw_response": result["response"]
    }
    
    os.makedirs(model_raw_dir, exist_ok=True)
    os.makedirs(model_parsed_dir, exist_ok=True)
    
    with open(raw_file_path, 'w', encoding='utf-8') as f:
        json.dump(raw_save_data, f, indent=2)
        
    # Attempt to parse
    content_text = ""
    if result["success"]:
        try:
            choices = result["response"].get("choices", [])
            if choices:
                content_text = choices[0].get("message", {}).get("content", "")
                if content_text is None:
                    content_text = ""
                clean_text = clean_json_text(content_text)
                
                # Try parsing as JSON
                parsed_json = json.loads(clean_text)
                
                parsed_save_data = {
                    "scenario_id": scenario_id,
                    "model_id": model_id,
                    "parsed_output": parsed_json,
                    "parse_success": True,
                    "parse_error": None
                }
            else:
                parsed_save_data = {
                    "scenario_id": scenario_id,
                    "model_id": model_id,
                    "parsed_output": None,
                    "parse_success": False,
                    "parse_error": "No choices returned in API response."
                }
        except Exception as parse_exc:
            parsed_save_data = {
                "scenario_id": scenario_id,
                "model_id": model_id,
                "parsed_output": content_text,
                "parse_success": False,
                "parse_error": str(parse_exc)
            }
    else:
        parsed_save_data = {
            "scenario_id": scenario_id,
            "model_id": model_id,
            "parsed_output": None,
            "parse_success": False,
            "parse_error": f"API call failed: {result['error']}"
        }
        
    with open(parsed_file_path, 'w', encoding='utf-8') as f:
        json.dump(parsed_save_data, f, indent=2)
        
    # Sleep per-thread
    sleep_time = run_config.get("sleep_seconds", 1.5)
    if sleep_time > 0:
        time.sleep(sleep_time)
        
    return scenario_id, slug, result["success"]

def main():
    args = parse_args()
    
    # Locate files
    try:
        public_path = find_file("agentpn_public_cases_210.jsonl")
        prompt_path = find_file("agentpn_test_prompt_210.json")
        models_config_path = find_file("agentpn_eval/config/models.json")
        run_config_path = find_file("agentpn_eval/config/run_config.json")
    except FileNotFoundError as e:
        print(f"Error locating files: {e}")
        sys.exit(1)
        
    # Load config
    with open(prompt_path, 'r', encoding='utf-8') as f:
        test_prompt = json.load(f)
        
    with open(models_config_path, 'r', encoding='utf-8') as f:
        models_data = json.load(f)["models"]
        
    with open(run_config_path, 'r', encoding='utf-8') as f:
        run_config = json.load(f)

    # Override config with args if supplied
    if args.sleep_seconds is not None:
        run_config["sleep_seconds"] = args.sleep_seconds
    if args.max_retries is not None:
        run_config["max_retries"] = args.max_retries

    # Setup directories
    raw_out_root = os.path.join(args.output_dir, "raw_outputs")
    parsed_out_root = os.path.join(args.output_dir, "parsed_outputs")
    os.makedirs(raw_out_root, exist_ok=True)
    os.makedirs(parsed_out_root, exist_ok=True)

    # API key check
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        print("Error: OPENROUTER_API_KEY environment variable not set.")
        sys.exit(1)

    # Filter models to evaluate
    models_to_run = []
    if args.models == "all":
        models_to_run = models_data
    else:
        selected_slugs = [s.strip() for s in args.models.split(",")]
        for slug in selected_slugs:
            matched = [m for m in models_data if m["slug"] == slug]
            if matched:
                models_to_run.append(matched[0])
            else:
                print(f"Warning: Model slug '{slug}' not found in models.json configuration.")

    if not models_to_run:
        print("No valid models configured or selected. Exiting.")
        sys.exit(1)

    # Load public cases
    public_cases = []
    with open(public_path, 'r', encoding='utf-8') as f:
        for line in f:
            if line.strip():
                public_cases.append(json.loads(line))

    # Handle limit
    if args.limit:
        public_cases = public_cases[:args.limit]
    elif not args.all_cases:
        print("Warning: --all_cases not specified. Defaulting to first 3 cases (smoke test).")
        public_cases = public_cases[:3]

    # Build evaluation task list
    tasks = []
    skipped_count = 0
    
    for model_info in models_to_run:
        slug = model_info["slug"]
        for case in public_cases:
            scenario_id = case["scenario_id"]
            raw_file_path = os.path.join(raw_out_root, slug, f"{scenario_id}.json")
            parsed_file_path = os.path.join(parsed_out_root, slug, f"{scenario_id}.json")
            
            # Check if we should skip
            if args.resume and not args.overwrite:
                if os.path.exists(raw_file_path) and os.path.exists(parsed_file_path):
                    skipped_count += 1
                    continue
            
            tasks.append((model_info, case, test_prompt, run_config, args, raw_out_root, parsed_out_root, api_key))

    print(f"Loaded {len(public_cases)} cases for {len(models_to_run)} models.")
    print(f"Skipped {skipped_count} already evaluated cases (resume mode).")
    print(f"Submitting {len(tasks)} evaluations to ThreadPoolExecutor with {args.workers} workers...")

    # Execute in parallel with tqdm progress bar
    if tasks:
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = {executor.submit(evaluate_single_case, task): task for task in tasks}
            
            # Use tqdm to monitor futures
            for future in tqdm(as_completed(futures), total=len(futures), desc="Evaluating AgentPN Scenarios"):
                try:
                    scenario_id, slug, success = future.result()
                    # Optional log per completed task
                except Exception as exc:
                    # Retrieve task info
                    task = futures[future]
                    print(f"\nTask for {task[0]['slug']} - {task[1]['scenario_id']} raised an exception: {exc}")

    print("\nModel evaluation run complete!")

if __name__ == "__main__":
    main()
