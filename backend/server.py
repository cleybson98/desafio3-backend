from fastapi import FastAPI, APIRouter, HTTPException
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from pymongo import MongoClient
from pymongo.errors import ServerSelectionTimeoutError
from types import SimpleNamespace
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field
from typing import List, Optional
import uuid
from datetime import datetime
from bson import ObjectId

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')


logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


mongo_url = os.environ.get('MONGO_URL')
if not mongo_url:
    raise RuntimeError("MONGO_URL not set. Create `backend/.env` or set the MONGO_URL environment variable.")

db_name = os.environ.get('DB_NAME')
if not db_name:
    raise RuntimeError("DB_NAME not set. Create `backend/.env` or set the DB_NAME environment variable.")


def _make_inmemory_collection():
    
    class InMemoryCollection:
        def __init__(self):
            self._data = []

        def insert_one(self, doc):
            _id = str(uuid.uuid4())
            stored = dict(doc)
            stored["_id"] = _id
            self._data.append(stored)
            return SimpleNamespace(inserted_id=_id)

        def find(self):
            for item in list(self._data):
                yield item

        def find_one(self, query):
            if "_id" in query:
                for item in self._data:
                    if str(item.get("_id")) == str(query["_id"]):
                        return item
                return None
            for item in self._data:
                ok = True
                for k, v in query.items():
                    if item.get(k) != v:
                        ok = False
                        break
                if ok:
                    return item
            return None

        def update_one(self, filter_q, update_q):
            doc = self.find_one(filter_q)
            if not doc:
                return SimpleNamespace(matched_count=0)
            if "$set" in update_q:
                for k, v in update_q["$set"].items():
                    doc[k] = v
            return SimpleNamespace(matched_count=1)

        def delete_one(self, filter_q):
            doc = self.find_one(filter_q)
            if not doc:
                return SimpleNamespace(deleted_count=0)
            self._data = [d for d in self._data if d.get("_id") != doc.get("_id")]
            return SimpleNamespace(deleted_count=1)

    return InMemoryCollection()


try:
    client = MongoClient(mongo_url, serverSelectionTimeoutMS=10000, connectTimeoutMS=10000)
    client.server_info()  
    db = client[db_name]
    produtos_collection = db.produtos
    logger.info("✅ Connected to MongoDB Atlas successfully")
except (ServerSelectionTimeoutError, Exception) as e:
    logger.warning(f"⚠️ MongoDB connection failed: {str(e)[:100]}")
    logger.warning("📋 Using in-memory fallback collection")
    produtos_collection = _make_inmemory_collection()


app = FastAPI()


api_router = APIRouter(prefix="/api")



class ProdutoBase(BaseModel):
    nome: str = Field(..., min_length=1, description="Nome do produto")
    descricao: str = Field(..., min_length=1, description="Descrição do produto")
    preco: float = Field(..., gt=0, description="Preço deve ser maior que zero")
    quantidade: int = Field(..., ge=0, description="Quantidade deve ser maior ou igual a zero")

class ProdutoCreate(ProdutoBase):
    pass

class ProdutoUpdate(ProdutoBase):
    pass

class Produto(ProdutoBase):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


def produto_helper(produto) -> dict:
    """Convert MongoDB document to Produto response"""
    return {
        "id": str(produto["_id"]),
        "nome": produto["nome"],
        "descricao": produto["descricao"],
        "preco": produto["preco"],
        "quantidade": produto["quantidade"],
        "created_at": produto.get("created_at"),
        "updated_at": produto.get("updated_at"),
    }


# CRUD Endpoints for Produtos
@api_router.post("/produtos", response_model=dict)
def create_produto(produto: ProdutoCreate):
    """
    Criar um novo produto
    """
    try:
        produto_dict = produto.dict()
        produto_dict["created_at"] = datetime.utcnow()
        produto_dict["updated_at"] = datetime.utcnow()
        result = produtos_collection.insert_one(produto_dict)
        new_produto = produtos_collection.find_one({"_id": result.inserted_id})
        return produto_helper(new_produto)
    except Exception as e:
        logger.error(f"Erro ao criar produto: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Erro ao criar produto: {str(e)}")


@api_router.get("/produtos", response_model=List[dict])
def get_produtos():
    """
    Listar todos os produtos
    """
    try:
        produtos = []
        for produto in produtos_collection.find():
            produtos.append(produto_helper(produto))
        return produtos
    except Exception as e:
        logger.error(f"Erro ao buscar produtos: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Erro ao buscar produtos: {str(e)}")


@api_router.get("/produtos/{produto_id}", response_model=dict)
def get_produto(produto_id: str):
    """
    Buscar um produto por ID
    """
    try:
        produto = produtos_collection.find_one({"_id": ObjectId(produto_id) if len(produto_id) == 24 else produto_id})
        if produto is None:
            raise HTTPException(status_code=404, detail="Produto não encontrado")
        return produto_helper(produto)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Erro ao buscar produto: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Erro ao buscar produto: {str(e)}")


@api_router.put("/produtos/{produto_id}", response_model=dict)
def update_produto(produto_id: str, produto_update: ProdutoUpdate):
    """
    Atualizar um produto existente
    """
    try:
        update_data = produto_update.dict()
        update_data["updated_at"] = datetime.utcnow()
        
        result = produtos_collection.update_one(
            {"_id": ObjectId(produto_id) if len(produto_id) == 24 else produto_id},
            {"$set": update_data}
        )
        
        if result.matched_count == 0:
            raise HTTPException(status_code=404, detail="Produto não encontrado")
        
        produto_atualizado = produtos_collection.find_one({"_id": ObjectId(produto_id) if len(produto_id) == 24 else produto_id})
        return produto_helper(produto_atualizado)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Erro ao atualizar produto: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Erro ao atualizar produto: {str(e)}")


@api_router.delete("/produtos/{produto_id}")
def delete_produto(produto_id: str):
    """
    Deletar um produto
    """
    try:
        result = produtos_collection.delete_one({"_id": ObjectId(produto_id) if len(produto_id) == 24 else produto_id})
        
        if result.deleted_count == 0:
            raise HTTPException(status_code=404, detail="Produto não encontrado")
        
        return {"message": "Produto deletado com sucesso", "id": produto_id}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Erro ao deletar produto: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Erro ao deletar produto: {str(e)}")



@api_router.get("/")
def root():
    return {"message": "API de Produtos funcionando!"}



app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


if __name__ == "__main__":
    import uvicorn as _uvicorn
    import os as _os

    _host = _os.environ.get("HOST", "0.0.0.0")
    try:
        _port = int(_os.environ.get("PORT", "8000"))
    except ValueError:
        _port = 8000

    _reload = _os.environ.get("RELOAD", "false").lower() in ("1", "true", "yes")

    if _reload:
        _uvicorn.run("server:app", host=_host, port=_port, reload=True)
    else:
        _uvicorn.run(app, host=_host, port=_port)


@app.on_event("shutdown")
def shutdown_db_client():
    if hasattr(client, 'close'):
        try:
            client.close()
            logger.info("MongoDB connection closed")
        except:
            pass


if __name__ == "__main__":
    import uvicorn as _uvicorn
    import os as _os

    _host = _os.environ.get("HOST", "0.0.0.0")
    try:
        _port = int(_os.environ.get("PORT", "8000"))
    except ValueError:
        _port = 8000

    _reload = _os.environ.get("RELOAD", "false").lower() in ("1", "true", "yes")

    if _reload:
        
        try:
            _uvicorn.run("backend.server:app", host=_host, port=_port, reload=True)
        except Exception:
            _uvicorn.run("server:app", host=_host, port=_port, reload=True)
    else:
        _uvicorn.run(app, host=_host, port=_port)
