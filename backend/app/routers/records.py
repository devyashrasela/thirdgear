import calendar,csv,io
from datetime import date,datetime,time,timedelta
from fastapi import APIRouter,Header,Request,Response
from pydantic import BaseModel,Field
from sqlalchemy import func,select
from app.core_deps import DbSession
from app.models import Booking,Course,Enrollment,Enquiry,Entry,Instructor,Learner,Link,Notice,Vehicle,now,public
from app.schemas import Event,Ledger,Licence,Text
from app.scheduling import ACTIVE,IST,assign,available,once
from app.security import Current,channel,get,office,require

router=APIRouter(tags=["School records"])
def entries(db,kind,learner=None):
    stmt=select(Entry).where(Entry.kind==kind).order_by(Entry.created_at.desc())
    if learner:stmt=stmt.where(Entry.learner_id==learner)
    return list(db.scalars(stmt))

def record(db,user,kind,data,learner=None):
    row=Entry(kind=kind,data=data,learner_id=learner,author=user.id)
    db.add(row);db.flush()
    return row

def balance(db,learner):
    charges=entries(db,"charge",learner)
    payments=entries(db,"payment",learner)
    due=sum(c.data["amount_paise"] for c in charges)
    paid=sum(c.data["amount_paise"] for c in payments)
    return {"charges":[public(c) for c in charges],"payments":[public(p) for p in payments],"charged_paise":due,"paid_paise":paid,"due_paise":due-paid}

@router.get("/learners/{learner_id}/billing")
def billing(learner_id:str,db:DbSession,user:Current):
    office(user);get(db,Learner,learner_id)
    return balance(db,learner_id)
@router.get("/me/billing")
def my_billing(db:DbSession,user:Current):
    require(user.role=="learner" and user.learner_id);return balance(db,user.learner_id)

@router.post("/charges")
@router.post("/payments")
def ledger(body:Ledger,request:Request,db:DbSession,user:Current,idempotency_key:str=Header()):
    office(user)
    kind="payment" if request.url.path.endswith("/payments") else "charge"
    def work():
        get(db,Learner,body.learner_id,True)
        account=balance(db,body.learner_id)
        data=body.model_dump()
        require(body.government_paise+body.gst_paise<=body.amount_paise,422,"INVALID_AMOUNT","Components exceed the total.")
        if kind=="payment":
            require(body.amount_paise<=account["due_paise"],409,"OVERPAYMENT","Payment exceeds outstanding fees.")
            # Allocate to the oldest outstanding charge first, in integer paise.
            paid=account["paid_paise"];remaining=body.amount_paise;alloc=[]
            for charge in reversed(account["charges"]):
                line=charge["data"];total=line["amount_paise"]
                prior=min(total,paid);paid-=prior
                take=min(total-prior,remaining)
                if take:
                    gov=line.get("government_paise",0)
                    allocated=(prior+take)*gov//total-prior*gov//total
                    alloc.append({"charge_id":charge["id"],"course_id":line.get("course_id"),"amount_paise":take,"government_paise":allocated})
                    remaining-=take
            data["allocations"]=alloc;data["government_paise"]=sum(x["government_paise"] for x in alloc)
        return public(record(db,user,kind,data,body.learner_id))
    return once(db,user.id,idempotency_key,[kind,body.model_dump()],work)

@router.post("/learners/{learner_id}/invoices")
def invoice(learner_id:str,user:Current,db:DbSession,idempotency_key:str=Header()):
    office(user)
    def work():
        learner=get(db,Learner,learner_id,True)
        from fastapi.encoders import jsonable_encoder
        return public(record(db,user,"invoice",jsonable_encoder({"name":learner.name,**balance(db,learner_id)}),learner_id))
    return once(db,user.id,idempotency_key,["invoice",learner_id],work)

@router.get("/invoices/{identifier}")
def read_invoice(identifier:str,user:Current,db:DbSession):
    row=get(db,Entry,identifier)
    require(row.kind=="invoice" and (user.role in ("owner","receptionist") or user.role=="learner" and user.learner_id==row.learner_id))
    return public(row)

@router.get("/licences")
def licences(db:DbSession,user:Current):
    office(user);return {"items":[public(i) for i in entries(db,"licence")]}

@router.post("/licences")
def set_licence(body:Licence,db:DbSession,user:Current):
    office(user);get(db,Learner,body.learner_id,True)
    day=body.issued_on;m=day.month+6;y=day.year+(m-1)//12;m=(m-1)%12+1
    expiry=body.expires_on or date(y,m,min(day.day,calendar.monthrange(y,m)[1]))
    require(expiry>day,422,"INVALID_DATE","Expiry must follow issue date.")
    data={"issued_on":str(day),"eligible_on":str(day+timedelta(days=30)),"expires_on":str(expiry),"stage":"learner_licence"}
    existing=entries(db,"licence",body.learner_id)
    row=existing[0] if existing else record(db,user,"licence",data,body.learner_id)
    row.data=data;db.commit()
    return public(row)

class Attempt(BaseModel):
    enrollment_id:str
    slot_id:str
@router.post("/licences/{identifier}/attempts")
def book_test(identifier:str,body:Attempt,db:DbSession,user:Current,key:str=Header(alias="Idempotency-Key")):
    office(user)
    def work():
        case=get(db,Entry,identifier,True);en=get(db,Enrollment,body.enrollment_id,True)
        require(case.kind=="licence" and en.learner_id==case.learner_id)
        require(case.data["stage"] not in ("booked","passed"),409,"TEST_STATUS","This learner already has a booked or passed test.")
        car=db.scalar(select(Booking.vehicle_id).where(Booking.learner_id==en.learner_id,Booking.status=="complete").order_by(Booking.starts_at.desc()))
        row=Booking(enrollment_id=en.id,learner_id=en.learner_id,kind="test")
        assign(db,row,get(db,Course,en.course_id),body.slot_id)
        require(not car or car==row.vehicle_id,409,"PRACTICE_CAR","Choose the learner’s practice vehicle.")
        require(case.data["eligible_on"]<=str(row.starts_at.astimezone(IST).date())<=case.data["expires_on"],409,"TEST_DATE","Choose a date within the licence eligibility window.")
        case.data={**case.data,"stage":"booked"}
        return public(record(db,user,"attempt",{"licence_id":case.id,"booking_id":row.id,"result":"pending"},en.learner_id))
    return once(db,user.id,key,["test",identifier,body.model_dump()],work)

@router.patch("/attempts/{identifier}")
def test_result(identifier:str,result:str,db:DbSession,user:Current):
    office(user);entry=get(db,Entry,identifier,True);require(entry.kind=="attempt" and result in ("passed","failed") and entry.data["result"]=="pending")
    booking=get(db,Booking,entry.data["booking_id"],True)
    require(booking.starts_at<=now(),409,"NOT_STARTED","The test has not started.")
    booking.status="complete";booking.version+=1
    case=get(db,Entry,entry.data["licence_id"])
    case.data={**case.data,"stage":result};entry.data={**entry.data,"result":result}
    message="Congratulations! Leave a review or ask about another course." if result=="passed" else "Reception can arrange extra practice and a new test date."
    db.add(Notice(learner_id=entry.learner_id,dedupe="test-"+entry.id,message=message));db.commit();return public(entry)

@router.get("/me/licence")
def my_licence(db:DbSession,user:Current):
    require(user.role=="learner" and user.learner_id);return {"items":[public(i) for i in entries(db,"licence",user.learner_id)]}

@router.get("/learners/{identifier}/progress")
def progress(identifier:str,db:DbSession,user:Current):
    rows=select(Booking).where(Booking.learner_id==identifier)
    if user.role=="instructor":
        require(db.scalar(rows.join(Instructor).where(Instructor.user_id==user.id)))
    elif user.role not in ("owner","receptionist"):require(user.learner_id==identifier and user.role in ("learner","parent"))
    return {"items":[public(r) for r in db.scalars(rows.where(Booking.status=="complete").order_by(Booking.starts_at.desc()))],"practice":[public(i) for i in entries(db,"quiz",identifier)]}
@router.get("/me/progress")
def my_progress(db:DbSession,user:Current):
    require(user.learner_id);return progress(user.learner_id,db,user)

QUESTIONS=[("What should you do at a stop sign?",["Slow down","Stop fully","Sound the horn"],1),("Before changing lanes, check…",["Mirrors and blind spot","Only the dashboard","Only the road ahead"],0),("An ambulance approaches with its siren on. What should you do?",["Follow it","Speed up","Give way safely"],2),("A flashing amber light means…",["Proceed with caution","Accelerate","Park immediately"],0)]
@router.get("/quizzes/current")
def quiz(user:Current):
    require(user.role=="learner");return {"id":"road-signs","questions":[{"text":q,"options":opts} for q,opts,_ in QUESTIONS]}
@router.post("/quizzes/road-signs/attempts")
def grade(answers:list[int],db:DbSession,user:Current):
    require(user.role=="learner" and user.learner_id and len(answers)==len(QUESTIONS),422,"ANSWERS","Answer all questions.")
    score=sum(a==q[2] for a,q in zip(answers,QUESTIONS))
    row=record(db,user,"quiz",{"score":score,"total":len(QUESTIONS),"ready":score>=3},user.learner_id);db.commit();return public(row)

@router.get("/dashboard")
def dashboard(db:DbSession,user:Current):
    office(user)
    day=now().astimezone(IST).date();start=datetime.combine(day,time.min,IST)
    agenda=db.scalars(select(Booking).where(Booking.starts_at>=start,Booking.starts_at<start+timedelta(days=1),Booking.status.in_(ACTIVE)).order_by(Booking.starts_at)).all()
    from app.scheduling import describe
    return {"today":str(day),"agenda":[describe(db,b) for b in agenda],"learners":db.scalar(select(func.count()).select_from(Learner)),"enquiries":db.scalar(select(func.count()).select_from(Enquiry).where(Enquiry.stage!="converted")),"available_vehicles":db.scalar(select(func.count()).select_from(Vehicle).where(Vehicle.status=="available")),"attention":db.scalar(select(func.count()).select_from(Booking).where(Booking.status=="needs_reassignment")),"follow_ups":[public(e) for e in db.scalars(select(Enquiry).where(Enquiry.follow_up<=day,Enquiry.stage!="converted"))],"expiring_licences":[public(e) for e in entries(db,"licence") if e.data["expires_on"]<=str(day+timedelta(days=30))],"fleet_due":[public(v) for v in db.scalars(select(Vehicle)) if any(d and d<=day+timedelta(days=30) for d in (v.service_due,v.insurance_due))]}

@router.get("/reports/summary")
def report(db:DbSession,user:Current,start:date|None=None,end:date|None=None):
    require(user.role=="owner")
    today=now().astimezone(IST).date();start=start or today.replace(day=1);end=end or today
    require(start<=end,422,"INVALID_DATE","Choose a valid reporting period.")
    def within(row):return start<=row.created_at.astimezone(IST).date()<=end
    pays=[e for e in entries(db,"payment") if within(e)]
    fees=sum(e.data["amount_paise"] for e in pays);gov=sum(e.data.get("government_paise",0) for e in pays)
    enquiries=[e for e in db.scalars(select(Enquiry)) if within(e)]
    costs={};income={};hours={};first={}
    for e in entries(db,"costs"):
        if within(e):
            label=get(db,Vehicle,e.vehicle_id).label;costs[label]=costs.get(label,0)+e.data["amount_paise"]
    for e in pays:
        for a in e.data.get("allocations",[]):
            label=get(db,Course,a["course_id"]).name if a.get("course_id") else "Other fees"
            income[label]=income.get(label,0)+a["amount_paise"]-a["government_paise"]
    for b in db.scalars(select(Booking).where(Booking.status=="complete")):
        if start<=b.starts_at.astimezone(IST).date()<=end:
            label=get(db,Instructor,b.instructor_id).name;hours[label]=hours.get(label,0)+int((b.ends_at-b.starts_at).total_seconds()/60)
    for a in reversed(entries(db,"attempt")):first.setdefault(a.learner_id,a)
    results=[e.data["result"] for e in first.values() if within(e) and e.data["result"]!="pending"]
    return {"school_receipts_paise":fees-gov,"government_paise":gov,"outstanding_paise":sum(e.data["amount_paise"] for e in entries(db,"charge") if e.created_at.astimezone(IST).date()<=end)-sum(e.data["amount_paise"] for e in entries(db,"payment") if e.created_at.astimezone(IST).date()<=end),"income_by_course":income,"vehicle_costs":costs,"instructor_minutes":hours,"enquiries":len(enquiries),"converted":sum(e.stage=="converted" for e in enquiries),"first_attempts":len(results),"first_passes":results.count("passed")}

@router.get("/reports/export")
def export(db:DbSession,user:Current,start:date|None=None,end:date|None=None):
    out=io.StringIO();writer=csv.writer(out);writer.writerow(["metric","category","value"])
    for k,v in report(db,user,start,end).items():
        for label,amount in (v.items() if isinstance(v,dict) else [("",v)]):writer.writerow([k,label,amount])
    return Response(out.getvalue(),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=thirdgear-report.csv"})

@router.get("/notifications")
def notices(db:DbSession,user:Current):
    require(user.role=="learner" and user.learner_id);return {"items":[public(n) for n in db.scalars(select(Notice).where(Notice.learner_id==user.learner_id).order_by(Notice.created_at.desc()))]}

@router.get("/incidents")
def incidents(db:DbSession,user:Current):
    office(user);return {"items":[public(e) for e in entries(db,"incident")]}

@router.post("/agent/notifications/claim")
def claim(request:Request,db:DbSession,x_agent_key:str=Header()):
    require(channel(request,x_agent_key)=="telegram")
    from app.models import User
    result=[]
    for n,l in db.execute(select(Notice,Link).join(User,User.learner_id==Notice.learner_id).join(Link,Link.user_id==User.id).where(User.role=="learner",Link.channel=="telegram",Notice.status!="sent", (Notice.lease_until==None)|(Notice.lease_until<now())).limit(20).with_for_update(of=Notice,skip_locked=True)):
        n.lease_until=now()+timedelta(minutes=2);result.append({"id":n.id,"external":l.external,"message":n.message})
    db.commit();return {"items":result}

@router.post("/agent/notifications/{identifier}/ack")
def ack(identifier:str,request:Request,db:DbSession,x_agent_key:str=Header()):
    require(channel(request,x_agent_key)=="telegram");row=get(db,Notice,identifier);row.status="sent";db.commit();return {"status":"sent"}
