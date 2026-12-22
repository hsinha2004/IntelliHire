"""IntelliHire API: wires the route modules together. Run: uvicorn main:app --port 8001"""
from fastapi import APIRouter, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from routes import applications, auth, digest, jobs, learning, live_jobs, resumes

app = FastAPI(title="IntelliHire API", version="1.0.0")

api = APIRouter(prefix="/api")


@app.exception_handler(RequestValidationError)
def refused_input(request, error: RequestValidationError):
    """FastAPI's own answer repeats the refused text, and crashed (500) when that held half an emoji."""
    return JSONResponse({"detail": [{k: e[k] for k in ("type", "loc", "msg")} for e in error.errors()]}, status_code=422)


@api.get("/")
def read_root():
    return {"message": "IntelliHire API"}  # the uptime check greps for "IntelliHire"; no versions for attackers


for module in (auth, resumes, jobs, live_jobs, applications, learning, digest):
    api.include_router(module.router)
app.include_router(api)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
