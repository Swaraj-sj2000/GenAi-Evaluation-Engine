#app/api/routes/runs.py

from fastapi import APIRouter,HTTPException,Depends,Query,Request
from sqlalchemy.orm import Session

from app.schemas.run import RunCreate,RunResponse,RunUpdate
from app.repositories import run_repo
from app.database import get_db
from app.utils.auth_utils import get_current_user
from app.services.run_queue_service import enqueue_evaluation, EvaluationQueueError
from app.redis_client import get_redis
from app.tasks import evaluate_run_task
from app.utils.errors import ErrorResponse

router=APIRouter(prefix="/runs",tags=['runs'])

@router.post("/",response_model=RunResponse,status_code=201)
def submit_run(run:RunCreate,db:Session=Depends(get_db),current_user=Depends(get_current_user)):
    return run_repo.create_run(db,run,current_user.id)

@router.get("/",response_model=list[RunResponse])
def list_runs(skip:int=Query(0, ge=0),limit:int=Query(100, ge=1, le=100),db:Session=Depends(get_db),current_user=Depends(get_current_user)):
    runs=run_repo.get_runs(db,skip=skip,limit=limit,user_id=current_user.id)
    return runs

@router.get("/{run_id}",response_model=RunResponse)
def get_run(request:Request,run_id:int,db:Session=Depends(get_db),current_user=Depends(get_current_user)):
    run=run_repo.get_run_for_user(db,run_id,current_user.id)
    if run is None:
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                error='not_found',
                message=f'Run with ID {run_id} does not exist',
                request_id=request.state.request_id,
                status_code=404).model_dump()
                                 )
    return run

@router.patch("/{run_id}",response_model=RunResponse,status_code=200)
def update_run(request:Request,run_id:int,run_data:RunUpdate,db:Session=Depends(get_db),current_user=Depends(get_current_user),redis_client=Depends(get_redis)):
    
    try:
        run=run_repo.update_run(db,run_id,run_data,redis_client,current_user.id)
    except run_repo.RunBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if run is None:
        raise HTTPException(
                    status_code=404,
                    detail=ErrorResponse(
                        error='not_found',
                        message=f'Run with ID {run_id} does not exist',
                        request_id=request.state.request_id,
                        status_code=404).model_dump()
                                        )    
    return run

@router.delete("/{run_id}",status_code=204)
def delete_run(request:Request,run_id:int,db:Session=Depends(get_db),current_user=Depends(get_current_user)):
    try:
        deleted = run_repo.delete_run(db,run_id,current_user.id)
    except run_repo.RunBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(
                    status_code=404,
                    detail=ErrorResponse(
                        error='not_found',
                        message=f'Run with ID {run_id} does not exist',
                        request_id=request.state.request_id,
                        status_code=404).model_dump()
                                        )
    return

@router.post("/{run_id}/evaluate", status_code=202)
def evaluate_run(request:Request,run_id: int, db: Session = Depends(get_db),
                 current_user = Depends(get_current_user)):
    try:
        run = enqueue_evaluation(db, run_id, evaluate_run_task.delay, current_user.id)
    except run_repo.RunBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except EvaluationQueueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if run is None:
        raise HTTPException(
            status_code=404,
            detail=ErrorResponse(
                error='not_found',
                message=f'Run with ID {run_id} does not exist',
                request_id=request.state.request_id,
                status_code=404).model_dump()
                                        )
    return {"message": "Evaluation queued", "run_id": run_id, "status": "queued"}
    
    
    

 
 
