import json
import asyncio
from typing import Any, Optional, List
from fastapi import FastAPI, HTTPException, Header, Depends, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from scraper_engine import run_scraper
from storage.db_store import (
    load_valid_leads,
    load_rejected_leads,
    load_run_logs,
    load_all_time_unique_leads,
    clear_all_data,
    update_lead_status,
)
from storage.db import get_connection
from storage.auth import (
    hash_password,
    verify_password,
    create_session,
    get_session,
    delete_session,
)
from storage.settings_store import get_setting, set_setting

app = FastAPI(title="EnergyCenterUSA Scraper API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "https://energycenter.scalecarepros.com"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ────────────────────────────────────────────────────────────
# Pydantic Request Models
# ────────────────────────────────────────────────────────────

class ScrapeRequest(BaseModel):
    business_type: str
    zip_code: str
    required_leads: int

class StatusUpdate(BaseModel):
    status: str

class LoginRequest(BaseModel):
    username: str
    password: str

class UserCreate(BaseModel):
    username: str
    password: str
    email: str
    role: str # 'admin', 'manager', 'sales_rep'

class SettingsUpdate(BaseModel):
    serper_api_key: Optional[str] = None
    bouncer_api_key: Optional[str] = None

# ────────────────────────────────────────────────────────────
# Authentication & Role Dependencies
# ────────────────────────────────────────────────────────────

async def get_current_user(authorization: Optional[str] = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated"
        )
    token = authorization.split(" ")[1]
    user = get_session(token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or invalid"
        )
    return user

def require_role(allowed_roles: List[str]):
    def dependency(user: dict = Depends(get_current_user)):
        if user["role"] not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Operation not permitted for this role"
            )
        return user
    return dependency

# ────────────────────────────────────────────────────────────
# Authentication Endpoints
# ────────────────────────────────────────────────────────────

@app.post("/auth/login")
async def login(req: LoginRequest):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, password_hash, email, role FROM users WHERE username = %s",
                (req.username,)
            )
            from typing import cast, Dict, Any
            user_row_dict = cast(Dict[str, Any], cur.fetchone())
            if not user_row_dict:
                raise HTTPException(status_code=401, detail="Invalid username or password")
            
            if not verify_password(req.password, user_row_dict["password_hash"]):
                raise HTTPException(status_code=401, detail="Invalid username or password")
            
            token = create_session(user_row_dict["id"], user_row_dict["username"], user_row_dict["role"])
            return {
                "token": token,
                "user": {
                    "id": user_row_dict["id"],
                    "username": user_row_dict["username"],
                    "email": user_row_dict["email"],
                    "role": user_row_dict["role"]
                }
            }
    finally:
        conn.close()

@app.post("/auth/logout")
async def logout(authorization: Optional[str] = Header(None)):
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ")[1]
        delete_session(token)
    return {"success": True}

@app.get("/auth/me")
async def me(current_user: dict = Depends(get_current_user)):
    return current_user

# ────────────────────────────────────────────────────────────
# User Management Endpoints (Admin Only)
# ────────────────────────────────────────────────────────────

@app.get("/users")
async def get_users(user: dict = Depends(require_role(["admin"]))):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, username, email, role, created_at FROM users ORDER BY created_at DESC")
            users = cur.fetchall()
            return [dict(u) for u in users]
    finally:
        conn.close()

@app.post("/users")
async def create_user(req: UserCreate, user: dict = Depends(require_role(["admin"]))):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE username = %s", (req.username,))
            if cur.fetchone():
                raise HTTPException(status_code=400, detail="Username already exists")
            
            hashed_pass = hash_password(req.password)
            cur.execute(
                "INSERT INTO users (username, password_hash, email, role) VALUES (%s, %s, %s, %s) RETURNING id",
                (req.username, hashed_pass, req.email, req.role)
            )
            from typing import cast, Dict, Any
            new_id = cast(Dict[str, Any], cur.fetchone())["id"]
            conn.commit()
            return {
                "success": True,
                "user": {
                    "id": new_id,
                    "username": req.username,
                    "email": req.email,
                    "role": req.role
                }
            }
    finally:
        conn.close()

@app.delete("/users/{user_id}")
async def delete_user(user_id: int, user: dict = Depends(require_role(["admin"]))):
    if user["id"] == user_id:
        raise HTTPException(status_code=400, detail="Cannot delete your own account")
    
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM users WHERE id = %s RETURNING id", (user_id,))
            deleted = cur.fetchone()
            if not deleted:
                raise HTTPException(status_code=404, detail="User not found")
            conn.commit()
            return {"success": True, "message": "User deleted successfully"}
    finally:
        conn.close()

# ────────────────────────────────────────────────────────────
# Application Settings Endpoints (Admin Only)
# ────────────────────────────────────────────────────────────

@app.get("/settings")
async def get_settings_route(user: dict = Depends(require_role(["admin"]))):
    serper = get_setting("SERPER_API_KEY")
    bouncer = get_setting("BOUNCER_API_KEY")
    
    # Mask keys for frontend display
    masked_serper = f"sk-...{serper[-4:]}" if serper and len(serper) > 4 else ("" if not serper else "***")
    masked_bouncer = f"sk-...{bouncer[-4:]}" if bouncer and len(bouncer) > 4 else ("" if not bouncer else "***")
    
    return {
        "serper_api_key": masked_serper,
        "bouncer_api_key": masked_bouncer,
    }

@app.post("/settings")
async def update_settings_route(req: SettingsUpdate, user: dict = Depends(require_role(["admin"]))):
    if req.serper_api_key is not None and not req.serper_api_key.startswith("sk-..."):
        set_setting("SERPER_API_KEY", req.serper_api_key)
    
    if req.bouncer_api_key is not None and not req.bouncer_api_key.startswith("sk-..."):
        set_setting("BOUNCER_API_KEY", req.bouncer_api_key)
        
    return {"success": True, "message": "Settings updated successfully"}


# ────────────────────────────────────────────────────────────
# Scraper & Leads Endpoints (Protected by RBAC)
# ────────────────────────────────────────────────────────────

def sse_format(data: Any) -> str:
    return f"data: {json.dumps(data)}\n\n"

async def scrape_stream(business_type: str, zip_code: str, required_leads: int):
    try:
        gen = run_scraper(business_type, zip_code, required_leads)
        loop = asyncio.get_event_loop()

        while True:
            chunk = await loop.run_in_executor(None, _safe_next, gen)
            if chunk is None:
                break
            yield sse_format(chunk)
            await asyncio.sleep(0)

    except Exception as e:
        yield sse_format({"error": str(e), "done": True})

def _safe_next(gen):
    try:
        return next(gen)
    except StopIteration:
        return None

@app.post("/scrape")
async def scrape(req: ScrapeRequest, user: dict = Depends(require_role(["admin"]))):
    return StreamingResponse(
        scrape_stream(req.business_type, req.zip_code, req.required_leads),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

@app.get("/leads")
async def get_all_leads(user: dict = Depends(get_current_user)):
    return load_all_time_unique_leads().to_dict(orient="records")

@app.get("/leads/valid")
async def get_valid_leads(user: dict = Depends(get_current_user)):
    return load_valid_leads().to_dict(orient="records")

@app.get("/leads/rejected")
async def get_rejected_leads(user: dict = Depends(require_role(["admin", "manager"]))):
    return load_rejected_leads().to_dict(orient="records")

@app.get("/leads/logs")
async def get_run_logs(user: dict = Depends(require_role(["admin", "manager"]))):
    return load_run_logs().to_dict(orient="records")

@app.delete("/leads")
async def delete_all_leads(user: dict = Depends(require_role(["admin"]))):
    try:
        clear_all_data()
        return {"success": True, "message": "All data cleared."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.patch("/leads/{lead_id}/status")
async def update_status(lead_id: int, body: StatusUpdate, user: dict = Depends(get_current_user)):
    """Update the CRM status for a single lead."""
    success = update_lead_status(lead_id, body.status)
    if not success:
        raise HTTPException(status_code=400, detail=f"Invalid status: {body.status}")
    return {"success": True, "lead_id": lead_id, "status": body.status}