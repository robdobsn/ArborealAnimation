import subprocess
import sys
from pathlib import Path

def main():
    base_dir = Path(__file__).parent.resolve()
    frontend_dir = base_dir / "frontend"

    # Build frontend
    subprocess.run(["npm", "install"], cwd=frontend_dir, check=True, shell=True)
    subprocess.run(["npm", "run", "build"], cwd=frontend_dir, check=True, shell=True)

    # Run server
    subprocess.run(
        ["uv", "run", "python", "-m", "uvicorn", "ledcontrolserver.main:app", "--host", "0.0.0.0", "--port", "8000"],
        cwd=base_dir,
        check=True,
        shell=True,
    )

if __name__ == "__main__":
    main()
