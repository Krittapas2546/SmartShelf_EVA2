# main.py (Dummy_server)
import uvicorn

if __name__ == "__main__":
    uvicorn.run("mockup_gateway:app", host="0.0.0.0", port=8080, reload=False)
