from datetime import date, datetime
from typing import Literal
from pydantic import BaseModel, Field, StringConstraints
from typing_extensions import Annotated
Text=Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=250)]
Phone=Annotated[str,StringConstraints(pattern=r"^\+[1-9]\d{7,14}$")]
class Login(BaseModel):
    email:Text
    password:str
class Account(Login):
    name:Text
    role:Literal["learner","instructor","owner","parent","receptionist"]
    learner_id:str|None=None
    password: str=Field(min_length=10,max_length=200)
class Lead(BaseModel):
    name:Text
    phone:Phone
    course_id:str
    pickup:str=Field(default="",max_length=250)
    notes:str=Field(default="",max_length=1000)
    source:Literal["phone","telegram","walk-in","whatsapp","web"]="walk-in"
    licence_holder:bool=False
    consent:Literal[True]
class Follow(BaseModel):
    notes:Text
    due:date
class Book(BaseModel):
    enrollment_id:str
    slot_id:str
    pickup_requested:bool=False
class Change(BaseModel):
    expected_version:int
    slot_id:str|None=None
    accepted_credit_cost:int=0
class Completion(BaseModel):
    notes:Text
    skill:str=Field(min_length=1,max_length=100)
    level:int=Field(ge=1,le=5)
class Asset(BaseModel):
    label:Text
    vehicle_class:Literal["car","scooter"]
    insurance_due:date|None=None
    service_due:date|None=None
class Teacher(BaseModel):
    name:Text
    qualification:Literal["car","scooter","both"]="both"
    gender:Text="unspecified"
    user_id:str|None=None
class Ledger(BaseModel):
    learner_id:str
    amount_paise:int=Field(gt=0,le=100000000)
    government_paise:int=Field(default=0,ge=0)
    gst_paise:int=Field(default=0,ge=0)
    description:Text
    method:Literal["cash","card","upi"]="cash"
class Incident(BaseModel):
    reason:Text
class Licence(BaseModel):
    learner_id:str
    issued_on:date
    expires_on:date|None=None
class Event(BaseModel):
    note:Text
    amount_paise:int=Field(default=0,ge=0)
    occurred_at:datetime|None=None
class LinkRequest(BaseModel):
    channel:Literal["telegram","voice"]
class Exchange(BaseModel):
    external:Text
    code:str|None=None
