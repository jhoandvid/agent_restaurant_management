def main() -> None:
    import uvicorn

    uvicorn.run("agent_with_whatsapp.app:app", host="0.0.0.0", port=7400, reload=True)
