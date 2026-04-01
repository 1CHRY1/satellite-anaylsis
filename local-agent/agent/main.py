import asyncio
import json
import sys
import os

# Add parent dir to path so agent package can be imported
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent.config import AgentConfig
from agent.ws_client import AgentWebSocketClient


def main():
    config = AgentConfig()

    if not config.user_id or not config.token:
        print("Error: user.id and user.token must be set in config.json")
        print("You can get your token by logging into the platform.")
        sys.exit(1)

    print(f"Satellite Local Agent")
    print(f"  User ID: {config.user_id}")
    print(f"  WebSocket: {config.ws_url}")
    print()

    client = AgentWebSocketClient(config)
    asyncio.run(client.run())


if __name__ == "__main__":
    main()
