from fastapi import FastAPI

async def lifespan(app: FastAPI):
    yield

app = FastAPI()



@app.get("/")
async def root():
    return {"message": "hello from the root of the reconciliation."}