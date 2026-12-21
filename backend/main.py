"""IntelliHire API: wires the route modules together. Run: uvicorn main:app --port 8001"""
from fastapi import APIRouter, FastAPI

from routes import applications, auth, digest, jobs, learning, live_jobs, resumes

app = FastAPI(title="IntelliHire API", version="1.0.0")

api = APIRouter(prefix="/api")


@api.get("/")
def read_root():
    return {"message": "IntelliHire API"}  # the uptime check greps for "IntelliHire"; no versions for attackers


for module in (auth, resumes, jobs, live_jobs, applications, learning, digest):
    api.include_router(module.router)
app.include_router(api)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
