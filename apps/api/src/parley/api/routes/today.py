"""Today's plan, scenario generation and background jobs."""

from typing import Optional

from fastapi import APIRouter, Depends

from parley.core.errors import ApiError
from parley.core.settings import load_config
from parley.schemas.today import CustomScenario, TodayGenerate
from parley.services import catalog, plan, scenarios

from ..deps import require_user
from ..usage import capture_usage

router = APIRouter(tags=['today'])


def _job(job_id: str) -> dict:
    job = scenarios.find_generation_job(job_id)
    if not job:
        raise ApiError('生成任务不存在', 404)
    return job


@router.get('/api/jobs/active')
def active_job(user: dict = Depends(require_user)):
    return {'job': scenarios.find_active_generation_job()}


@router.get('/api/jobs/{job_id}')
def generation_job(job_id: str, user: dict = Depends(require_user)):
    return _job(job_id)


@router.get('/api/today')
def today(user: dict = Depends(require_user)):
    return catalog.today_page(load_config())


@router.get('/api/today/plan')
def today_plan(minutes: int = 20, user: dict = Depends(require_user)):
    return plan.build_plan(minutes)


@router.post('/api/today/generate')
def generate_today(payload: Optional[TodayGenerate] = None, user: dict = Depends(require_user)):
    replace = bool(payload and payload.replace)
    with capture_usage('/api/today/generate'):
        ids = scenarios.generate_scenarios(load_config(), replace=replace)
    return {'created': len(ids)}


@router.post('/api/today/generate/async')
def generate_today_async(payload: Optional[TodayGenerate] = None, user: dict = Depends(require_user)):
    replace = bool(payload and payload.replace)
    return scenarios.start_generation_job(load_config(), replace=replace)


@router.post('/api/scenarios/custom')
def custom_scenario(payload: Optional[CustomScenario] = None, user: dict = Depends(require_user)):
    description = ((payload.description if payload else '') or '').strip()
    if not description:
        raise ApiError('description 不能为空')
    with capture_usage('/api/scenarios/custom'):
        ids = scenarios.generate_scenarios(load_config(), custom=description[:1000])
    return {'scenario_id': ids[0]}
