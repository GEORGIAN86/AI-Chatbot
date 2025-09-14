
import yaml
from pathlib import Path

def load_config():
    config_path = Path(__file__).parents[1] / "config.yaml"
    try:
        with open(config_path, 'r') as f:
            config = yaml.safe_load(f)
            
            # Ensure required sections exist
            if "git" not in config:
                raise ValueError("Missing 'git' section in config file")
                
            # Verify required git configuration values
            if "org" not in config["git"]:
                raise ValueError("Missing organization name in git config")
            
            # Check for required git API token (unless in local mode)
            if "general" in config and not config["general"].get("local_mode", False):
                if "api_token" not in config["git"] or not config["git"]["api_token"]:
                    raise ValueError("Missing or empty Git API token in config. Required when not in local mode.")
            
            # Ensure api_base_url has a default
            if "api_base_url" not in config["git"]:
                config["git"]["api_base_url"] = ""
                
            # Check for required OpenAI API token
            if "model" not in config:
                raise ValueError("Missing 'model' section in config file")
                
            if "api_token" not in config["model"] or not config["model"]["api_token"]:
                raise ValueError("Missing or empty OpenAI API token in config.yaml")
                    
            return config
    except Exception as e:
        print(f"Error loading config file: {e}")
        # Don't recover from config errors, exit instead
        import sys
        sys.exit(1)
