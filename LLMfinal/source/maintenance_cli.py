"""Validate external JSON before converting into typed maintenance requests."""
import argparse
from datetime import date
import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker, validators
from maintenance_engine import History,MaintenanceEngine,Point,Request,Vehicle


def is_integer(_checker, value):
    return type(value) is int


SCHEMA_FILE=Path(__file__).with_name("maintenance_request.schema.json")
SCHEMA=json.loads(SCHEMA_FILE.read_text("utf-8-sig"))
Draft202012Validator.check_schema(SCHEMA)
ExactValidator=validators.extend(Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine("integer",is_integer))
VALIDATOR=ExactValidator(SCHEMA,format_checker=FormatChecker())


class InvalidRequest(ValueError):
    def __init__(self, error):
        self.path=list(error.absolute_path)
        self.constraint=error.validator
        super().__init__(error.message)


def parse_date(value):
    if value is None:
        return None
    parsed=date.fromisoformat(value)
    if parsed.isoformat()!=value:
        raise ValueError("Expected YYYY-MM-DD")
    return parsed


def point(values=None):
    values={} if values is None else dict(values)
    return Point(**{**values,"on":parse_date(values.get("on"))})


def request(data):
    error=next(VALIDATOR.iter_errors(data),None)
    if error is not None:
        raise InvalidRequest(error)
    data=dict(data)
    data["vehicle"]=Vehicle(**data["vehicle"])
    data["current"]=point(data["current"])
    data["baseline"]=point(data.get("baseline"))
    history=dict(data.get("history",{}))
    if history.get("last_periodic") is not None:
        history["last_periodic"]=point(history["last_periodic"])
    data["history"]=History(**history)
    data["conditions"]={int(k):v for k,v in data.get("conditions",{}).items()}
    data["tire_manufacture_date"]=parse_date(data.get("tire_manufacture_date"))
    return Request(**data)


def evaluate_payload(engine, data):
    """Service and CLI use the same schema and subsequent semantic engine checks."""
    try:
        return engine.evaluate(request(data))
    except InvalidRequest as error:
        return {"status":"invalid","reason":"schema_validation_failed",
                "path":error.path,"constraint":error.constraint,"detail":str(error)}
    except (ValueError,TypeError,OverflowError,KeyError) as error:
        return {"status":"invalid","reason":"input_or_dataset_error","detail":str(error)}


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--data",type=Path,required=True,help="Original Phase 2-B outputs folder")
    cli.add_argument("input",type=Path)
    args=cli.parse_args()
    try:
        data=json.loads(args.input.read_text("utf-8-sig"))
        output=evaluate_payload(MaintenanceEngine(args.data),data)
    except json.JSONDecodeError as error:
        output={"status":"invalid","reason":"invalid_json","line":error.lineno,"column":error.colno}
    except (ValueError,OSError) as error:
        output={"status":"invalid","reason":"input_or_dataset_error","detail":str(error)}
    print(json.dumps(output,ensure_ascii=False,indent=2))
