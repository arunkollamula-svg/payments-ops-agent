from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field

import auth
import reversals
from agent import ask

app = FastAPI(
    title="Payments Ops Agent API",
    version="0.3.0",
    description="AI reconciliation agent with maker-checker reversal approvals.",
)


class DecisionBody(BaseModel):
    note: str = Field(min_length=5, max_length=500,
                      examples=["Verified failure in MPGS portal"])


@app.post("/auth/token", tags=["auth"])
def login(form: OAuth2PasswordRequestForm = Depends()):
    user = auth.authenticate(form.username, form.password)
    if not user:
        raise HTTPException(401, "Incorrect username or password")
    return {"access_token": auth.create_token(user), "token_type": "bearer"}


@app.get("/me", tags=["auth"])
def me(user: dict = Depends(auth.current_user)):
    return user


@app.post("/reconciliation/run", tags=["reconciliation"])
def run_reconciliation(user: dict = Depends(auth.require_role("analyst", "ops_manager"))):
    report = ask("Run today's reconciliation check and take the required actions.")
    return {"triggered_by": user["username"], "report": report}


@app.get("/reversals", tags=["reversals"])
def get_reversals(status: str = "PENDING", user: dict = Depends(auth.current_user)):
    if status not in ("PENDING", "APPROVED", "REJECTED"):
        raise HTTPException(422, "status must be PENDING, APPROVED or REJECTED")
    return reversals.list_requests(status)


def _decide(request_id: int, decision: str, body: DecisionBody, user: dict):
    try:
        # checker = token-ൽ നിന്നുള്ള username. User type ചെയ്യുന്നതല്ല.
        return reversals.decide(request_id, decision, user["username"], body.note)
    except reversals.ReversalError as e:
        raise HTTPException(e.status_code, e.message)


@app.post("/reversals/{request_id}/approve", tags=["reversals"])
def approve(request_id: int, body: DecisionBody,
            user: dict = Depends(auth.require_role("ops_manager"))):
    return _decide(request_id, "APPROVE", body, user)


@app.post("/reversals/{request_id}/reject", tags=["reversals"])
def reject(request_id: int, body: DecisionBody,
           user: dict = Depends(auth.require_role("ops_manager"))):
    return _decide(request_id, "REJECT", body, user)


@app.get("/audit", tags=["audit"])
def audit(user: dict = Depends(auth.require_role("ops_manager"))):
    return reversals.audit_entries()