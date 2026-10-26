"""Main server entrypoint for SOC Copilot Application (Component C)."""
from app.backend.application import create_app

app = create_app()

if __name__ == "__main__":
    import uvicorn
    from app.backend.core.config import settings

    uvicorn.run("app.backend.main:app", host=settings.host, port=settings.port, reload=True)
