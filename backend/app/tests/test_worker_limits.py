import os
import subprocess
import sys


def test_workers_share_one_ip_limit(tmp_path):
    env = dict(os.environ, DERSHANE_LIMIT_DIR=str(tmp_path))
    worker = """
import asyncio
import httpx
from backend.app.main import app

async def run():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
        for i in range(6):
            res = await client.get("/", headers={"X-Forwarded-For": f"192.0.2.{i}"})
            print(res.status_code)

asyncio.run(run())
"""
    workers = [subprocess.Popen([sys.executable, "-c", worker], env=env, stdout=subprocess.PIPE,
                                text=True) for _ in range(2)]
    results = []
    for process in workers:
        output, _ = process.communicate(timeout=45)
        assert process.returncode == 0
        results.extend(output.splitlines())
    assert results.count("200") == 10
    assert results.count("429") == 2
