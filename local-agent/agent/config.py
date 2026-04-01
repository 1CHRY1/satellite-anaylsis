import json
import os


class AgentConfig:
    def __init__(self, config_path="config.json"):
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        full_path = os.path.join(base_dir, config_path)
        with open(full_path, "r", encoding="utf-8") as f:
            self._config = json.load(f)

    @property
    def ws_url(self):
        host = self._config["platform"]["ws_host"]
        port = self._config["platform"]["ws_port"]
        user_id = self._config["user"]["id"]
        return f"ws://{host}:{port}/agent/{user_id}"

    @property
    def api_base(self):
        return self._config["platform"]["api_base"]

    @property
    def user_id(self):
        return self._config["user"]["id"]

    @property
    def token(self):
        return self._config["user"]["token"]

