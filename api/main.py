from fastapi import FastAPI
from pydantic import BaseModel
app = FastAPI()
class Item(BaseModel):
    name:str
    price:float
@app.get("/health")
def health():
    return {"status": "ok"}
@app.get("/hello/{name}")
def hello(name:str):
    return {"message": f"Hello, {name}!"}
@app.post("/Items")
def create_product(item: Item):
    return {
        "message":"product created",
        "product": item
    }
@app.get("/getItems")
def get_product():
    return {
        "message":"product retrieved",
        "product": {"name": "Sample Product", "price": 9.99}
    }