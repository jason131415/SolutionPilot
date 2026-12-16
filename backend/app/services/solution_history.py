"""Solution history in existing durable jobs table; restoration never restores proof."""
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy import select
from app.models.background_job import BackgroundJob
from app.models.solution_blueprint import SolutionBlueprint
from app.models.solution_component import SolutionComponent
from app.models.requirement import Requirement
from app.services.context_revision import lock_project_context, touch_project_context

BP_FIELDS = ('business_goal','design_principles','solution_overview','key_integrations','security_approach','deployment_approach','ai_approach','key_assumptions','open_decisions')
C_FIELDS = ('id','name','type','description','responsibility','technology','capabilities','purpose','related_requirement_ids','status')

def state(db,pid):
    bp=db.scalar(select(SolutionBlueprint).where(SolutionBlueprint.project_id==pid))
    components=list(db.scalars(select(SolutionComponent).where(SolutionComponent.project_id==pid).order_by(SolutionComponent.id)))
    return {'blueprint': {k:getattr(bp,k) for k in BP_FIELDS} if bp else None,
            'components': [{k:getattr(c,k) for k in C_FIELDS} for c in components]}

def save(db,pid,label):
    data=state(db,pid)
    if not data['blueprint'] and not data['components']:
        return
    snapshot = BackgroundJob(id=str(uuid4()),project_id=pid,job_type='solution_snapshot',status='completed',progress=100,message=label[:200],payload={},result=data)
    db.add(snapshot)
    return snapshot.id

def history(db,pid):
    return [{'id':j.id,'created_at':j.created_at.isoformat(),'label':j.message,'snapshot':j.result} for j in db.scalars(select(BackgroundJob).where(BackgroundJob.project_id==pid,BackgroundJob.job_type=='solution_snapshot').order_by(BackgroundJob.created_at.desc()).limit(30))]

def restore(db,pid,snapshot_id):
    lock_project_context(db,pid)
    if db.scalar(select(BackgroundJob.id).where(BackgroundJob.project_id==pid, BackgroundJob.status.in_(['pending','running'])).limit(1)):
        raise HTTPException(409,'项目有执行中的任务，请等待任务结束后恢复方案，避免并发覆盖')
    job=db.get(BackgroundJob,snapshot_id)
    if not job or job.project_id!=pid or job.job_type!='solution_snapshot':
        raise HTTPException(404,'历史方案不存在')
    data=job.result
    valid=set(db.scalars(select(Requirement.id).where(Requirement.project_id==pid)))
    if any(set(c['related_requirement_ids'])-valid for c in data['components']):
        raise HTTPException(409,'历史方案关联的需求已删除，请人工修正，不能直接恢复')
    save(db,pid,'恢复前自动快照')
    bp=db.scalar(select(SolutionBlueprint).where(SolutionBlueprint.project_id==pid))
    if data['blueprint']:
        if not bp:
            bp=SolutionBlueprint(project_id=pid)
            db.add(bp)
        for k,v in data['blueprint'].items():
            setattr(bp,k,v)
        bp.human_edited=True
        bp.generation_id=None
        bp.source_run_id=None
    current={c.id:c for c in db.scalars(select(SolutionComponent).where(SolutionComponent.project_id==pid))}
    target={c['id'] for c in data['components']}
    for cid,c in current.items():
        if cid not in target:
            db.delete(c)
    for c in data['components']:
        item=current.get(c['id'])
        if not item:
            item=SolutionComponent(project_id=pid,**c)
            db.add(item)
        else:
            for k,v in c.items():
                setattr(item,k,v)
        item.generation_id=None
    epoch=touch_project_context(db,pid,'blueprint')
    if bp:
        bp.freshness_epoch=epoch
    db.commit()
    return {'restored':snapshot_id,'proof':'需重新核验；未恢复历史生成证明或正式发布资格'}
